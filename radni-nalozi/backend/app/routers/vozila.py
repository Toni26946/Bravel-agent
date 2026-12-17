"""Vozila (kamioni). Svi prijavljeni mogu vidjeti; uređuje samo voditelj."""
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

import re

from ..storage import obrisi_sliku, spremi_sliku

from .. import flota, michelin, zadnji_vozaci
from ..config import settings
from ..auth import trenutni_korisnik, zahtijevaj_uloge
from ..database import get_db
from ..models import (
    DnevnikPrikapcanja,
    Korisnik,
    MichelinUgovor,
    Nalog,
    Parking,
    PovijestPregleda,
    PovijestRada,
    RegistarVozila,
    StatusNaloga,
    StatusVozila,
    Uloga,
    Vozilo,
    VrstaDogadaja,
    ZamjenaDijela,
    je_prikljucno_vozilo,
)
from ..schemas import (
    DogadajCreate,
    DogadajOut,
    ParkingCreate,
    OdjavaUpdate,
    ParkingOut,
    PovijestPregledaOut,
    PovijestRadaOut,
    PregledUpdate,
    RegistarPodaciUpdate,
    RegistarStatusUpdate,
    RegistarUvozRezultat,
    RegistarVozilaOut,
    ServisKmUvozStavka,
    ServisUpdate,
    ServisUvozStavka,
    VoziloCreate,
    VoziloOut,
    VoziloUpdate,
    VoziloUvoz,
    VoziloUvozRezultat,
    ZamjenaDijelaCreate,
    ZamjenaDijelaOut,
)

router = APIRouter(prefix="/vozila", tags=["vozila"])

# Za normalizaciju zaglavlja pri uvozu (bez kvačica).
_ASCII = str.maketrans({"č": "c", "ć": "c", "š": "s", "ž": "z", "đ": "d"})

samo_voditelj = zahtijevaj_uloge(Uloga.voditelj)
# Povijest vozila (servisna + dijelovi): i poslovođa (Bahal 24.11.2026. nije vidio povijest).
voditelj_ili_radnik = zahtijevaj_uloge(Uloga.voditelj, Uloga.poslovodja, Uloga.radnik)
voditelj_ili_poslovodja = zahtijevaj_uloge(Uloga.voditelj, Uloga.poslovodja)
# Prikapčanje (dnevnik) smije i skladištar (npr. Akshay) — ne samo voditelj/poslovođa.
prikapcanje_pristup = zahtijevaj_uloge(Uloga.voditelj, Uloga.poslovodja, Uloga.skladistar)

# Nalozi koji drže vozilo "u radionici" (za poveznicu na aktivan nalog).
_AKTIVNI_STATUSI = (StatusNaloga.otvoren, StatusNaloga.u_radu, StatusNaloga.ceka_dijelove)


def _status_iz_mobilisisa(sirovi: str | None) -> StatusVozila | None:
    """Mapiraj sirovi Mobilisis status (Status_vozila.xlsx) u naš operativni status.
    Vrati None ako nema podatka (tada ne diramo status)."""
    s = (sirovi or "").strip().lower()
    if not s:
        return None
    # Izašlo iz flote (prodano/odjava/rashod/razbijeno/neaktivno/pasivno…)
    if any(k in s for k in ("prodan", "prodaj", "odjav", "rashod", "razbij",
                            "neaktiv", "pasiv", "ne koristi")):
        return StatusVozila.prodano
    if any(k in s for k in ("radioni", "servis", "popravak", "popravk")):
        return StatusVozila.u_radionici
    if any(k in s for k in ("neisprav", "pokvar", "kvar")):
        return StatusVozila.pokvareno
    return StatusVozila.aktivno


# Matična polja koja Flota OS šalje iz šifrarnika Garažni brojevi (polje → max duljina stupca).
_MATICNA_POLJA = {"vozilo": 80, "vrsta": 40, "prva_registracija": 10, "firma": 60,
                  "iznos_registracije": 20, "norma": 20, "broj_sasije": 40}


def cisti_gb(gb) -> str:
    """Garažni broj je JEDNA riječ (npr. „498"). U Flotu su 25.11.2026. upisani GB-ovi
    s cijelim opisom („498 YV2R… VOLVO FH64R  2019.", „498  VOLVO FH64R") pa je isti
    kamion u programu bio dvaput. Uzmi samo prvu riječ."""
    s = str(gb or "").strip()
    return s.split()[0] if s else ""


def popravi_gb_s_razmakom(db: Session) -> int:
    """Jednokratno/samoiscjeljivo: zapise s GB-om „broj + opis" spoji na čisti GB.

    Registar: ako čisti GB već postoji, prazna polja mu se dopune iz lošeg zapisa,
    a loši se briše; inače se loši preimenuje (novi redak, jer je GB ključ).
    Vozila: nalozi/prijave/štete/povijest se prebace na čisto vozilo, duplikat se briše.
    Vraća broj popravljenih zapisa."""
    from sqlalchemy import inspect as sa_inspect
    from ..models import (Izdatnica, NarudzbaDio, PovijestRada, Prijava, Steta,
                          ZamjenaDijela, Zaduzenje)

    popravljeno = 0
    stupci = [c.key for c in sa_inspect(RegistarVozila).mapper.column_attrs if c.key != "gb"]
    for los in db.query(RegistarVozila).filter(RegistarVozila.gb.like("% %")).all():
        cisti = cisti_gb(los.gb)
        if not cisti or cisti == los.gb:
            continue
        dobar = db.get(RegistarVozila, cisti)
        if dobar is None:
            dobar = RegistarVozila(gb=cisti)
            for k in stupci:
                setattr(dobar, k, getattr(los, k))
            db.add(dobar)
        else:
            for k in stupci:
                if getattr(dobar, k) in (None, "") and getattr(los, k) not in (None, ""):
                    setattr(dobar, k, getattr(los, k))
        db.delete(los)
        db.flush()
        popravljeno += 1

    for los in db.query(Vozilo).filter(Vozilo.gb.like("% %")).order_by(Vozilo.id).all():
        cisti = cisti_gb(los.gb)
        if not cisti or cisti == los.gb:
            continue
        dobar = db.query(Vozilo).filter(Vozilo.gb == cisti).first()
        if dobar is None:
            los.gb = cisti
            db.flush()
            popravljeno += 1
            continue
        for model in (Nalog, Prijava, Steta, ZamjenaDijela, PovijestRada):
            db.query(model).filter(model.vozilo_id == los.id).update(
                {model.vozilo_id: dobar.id}, synchronize_session=False)
        dobar.registracija = dobar.registracija or los.registracija
        dobar.marka = dobar.marka or los.marka
        dobar.model = dobar.model or los.model
        dobar.slika = dobar.slika or los.slika
        db.delete(los)
        db.flush()
        popravljeno += 1

    # GB upisan kao tekst (snimke) — isti popravak.
    for model, polja in ((DnevnikPrikapcanja, ("prikolica_gb", "kamion_gb")),
                         (Izdatnica, ("vozilo_gb",)), (NarudzbaDio, ("vozilo_gb",)),
                         (Zaduzenje, ("kamion_gb", "prikolica_gb"))):
        for polje in polja:
            stupac = getattr(model, polje)
            for z in db.query(model).filter(stupac.like("% %")).all():
                setattr(z, polje, cisti_gb(getattr(z, polje)))
                popravljeno += 1
    if popravljeno:
        db.commit()
    return popravljeno


async def _sync_registar(db: Session) -> bool:
    """Osvježi popisna polja (gb/reg/tip/kategorija) iz Flota OS-a i predloži status
    iz Mobilisisa. RUČNO postavljen status (rucno=True) se NE dira. Best-effort;
    vraća True ako je Flota odgovorila."""
    vozila = await flota.vozila_flota()
    if vozila is None:
        return False
    # u niti — sinkroni upiti u async ruti zaustave cijeli RN (09.12.2026., noćni test)
    await run_in_threadpool(_primijeni_registar, db, vozila)
    await _posalji_cekajuce_u_flotu(db, {cisti_gb(v.get("gb")) for v in vozila})
    return True


def _primijeni_registar(db: Session, vozila: list) -> None:
    """Sinkroni dio `_sync_registar` (upiti + commit) — zove se u niti."""
    popravi_gb_s_razmakom(db)
    postojeci = {r.gb: r for r in db.query(RegistarVozila).all()}
    sad = datetime.now(timezone.utc)
    for v in vozila:
        gb = cisti_gb(v.get("gb"))
        if not gb:
            continue
        mob = _status_iz_mobilisisa(v.get("status"))
        r = postojeci.get(gb)
        if r is None:
            r = RegistarVozila(gb=gb, status=(mob or StatusVozila.aktivno))
            db.add(r)
            postojeci[gb] = r
        # Prazno iz Flote ne briše ono što RN već ima (novo vozilo zna kasniti s reg.).
        r.registracija = v.get("reg") or r.registracija
        r.tip = v.get("tip") or r.tip
        r.kategorija = v.get("kategorija") or r.kategorija
        r.mobilisis_status = v.get("status")
        # Matični podaci: Flota OS (šifrarnik Garažni brojevi) je GLAVNI izvor od 24.11.2026.
        # Što Flota ima — prepiše; što nema — ostaje kako je bilo u RN-u.
        for polje, duljina in _MATICNA_POLJA.items():
            val = str(v.get(polje) or "").strip()
            if val:
                setattr(r, polje, val[:duljina])
        # Živi vozač iz Flota OS kompozicija (kad ga endpoint počne slati).
        # Dok Flota ne vraća „vozac", zadrži postojeće ime (ne gazi s None).
        vz = (v.get("vozac") or "").strip()
        if vz:
            r.vozac = vz
        # Prijedlog iz Mobilisisa vrijedi dok ga netko ručno ne promijeni.
        if not r.rucno and mob is not None:
            r.status = mob
        r.sinkroniziran = sad
    db.commit()


def _nalog_po_gb(db: Session) -> dict:
    """{gb: Nalog} za vozila trenutno u radu (za poveznicu s registra)."""
    aktivni = (
        db.query(Nalog).filter(Nalog.status.in_(_AKTIVNI_STATUSI))
        .order_by(Nalog.azuriran.desc()).all()
    )
    mapa: dict = {}
    for n in aktivni:
        gb = n.vozilo.gb if n.vozilo else None
        if gb:
            mapa.setdefault(str(gb), n)
            mapa.setdefault(str(gb).lstrip("0") or str(gb), n)
    return mapa


def _prikolice_na_kamionu(db: Session, kamion_gb: str) -> list[str]:
    """GB-ovi prikolica čiji je ZADNJI događaj 'prikaceno' na dani kamion.

    Kamion normalno vuče jednu prikolicu; ovo služi da pri novom prikačivanju
    automatski otkačimo prethodnu prikolicu tog kamiona."""
    svi = (
        db.query(DnevnikPrikapcanja)
        .order_by(
            DnevnikPrikapcanja.prikolica_gb,
            DnevnikPrikapcanja.vrijeme.desc(),
            DnevnikPrikapcanja.id.desc(),
        )
        .all()
    )
    zadnji: dict = {}
    for e in svi:
        zadnji.setdefault(e.prikolica_gb, e)
    return [
        p for p, e in zadnji.items()
        if e.vrsta == VrstaDogadaja.prikaceno and (e.kamion_gb or "") == kamion_gb
    ]


def _prikacene_prikolice(db: Session) -> set[str]:
    """GB-ovi svih prikolica čiji je ZADNJI događaj 'prikaceno' (trenutno na kamionu)."""
    svi = (
        db.query(DnevnikPrikapcanja)
        .order_by(
            DnevnikPrikapcanja.prikolica_gb,
            DnevnikPrikapcanja.vrijeme.desc(),
            DnevnikPrikapcanja.id.desc(),
        )
        .all()
    )
    zadnji: dict = {}
    for e in svi:
        zadnji.setdefault(e.prikolica_gb, e)
    out: set[str] = set()
    for p, e in zadnji.items():
        if e.vrsta == VrstaDogadaja.prikaceno and p:
            out.add(p)
            out.add(p.lstrip("0") or p)  # i bez vodećih nula (uskladi s registrom)
    return out


@router.post("/prikapcanje", response_model=DogadajOut, status_code=201)
def dodaj_dogadaj(
    podaci: DogadajCreate,
    korisnik: Korisnik = Depends(prikapcanje_pristup), db: Session = Depends(get_db),
    pozadina: BackgroundTasks = None,
):
    """Zabilježi događaj prikačenja/otkačenja prikolice (naš dnevnik = evidencija).

    Kad se prikolica PRIKAČI na kamion, automatski se otkači prethodna prikolica
    tog kamiona (kamion vuče samo jednu). Upisani vozač ODMAH postaje vozač kamiona u Flota OS-u
    (Toni 08.12.2026.: „u Prikapčanju se ne mogu mijenjati vozači” — prije je to čekalo Flotinu
    sinkronizaciju svakih 5 min, a popis je dotad pokazivao starog vozača iz Flote)."""
    gb = (podaci.prikolica_gb or "").strip()
    if not gb:
        raise HTTPException(status_code=400, detail="Garažni broj prikolice je obavezan")
    try:
        vrsta = VrstaDogadaja(podaci.vrsta)
    except ValueError:
        raise HTTPException(status_code=400, detail="Nepoznata vrsta događaja")
    kamion = (podaci.kamion_gb or "").strip() or None

    # Auto-otkači prethodnu prikolicu tog kamiona (osim ako je to baš ova).
    if vrsta == VrstaDogadaja.prikaceno and kamion:
        for stara in _prikolice_na_kamionu(db, kamion):
            if stara != gb:
                db.add(DnevnikPrikapcanja(
                    prikolica_gb=stara,
                    kamion_gb=kamion,
                    vrsta=VrstaDogadaja.otkaceno,
                    kreirao_id=korisnik.id,
                    napomena=f"Automatski otkačeno — kamion {kamion} preuzeo prikolicu {gb}",
                ))

    d = DnevnikPrikapcanja(
        prikolica_gb=gb,
        kamion_gb=kamion,
        vozac=(podaci.vozac or "").strip() or None,
        vrsta=vrsta,
        lokacija=(podaci.lokacija or "").strip() or None,
        napomena=(podaci.napomena or "").strip() or None,
        kreirao_id=korisnik.id,
    )
    db.add(d)
    # Otkačena prikolica ostavljena na parkingu → zapamti gdje je (registar vozila),
    # da se i na drugim ekranima (Spremna priključna vozila) zna gdje stoji.
    if vrsta == VrstaDogadaja.otkaceno and d.lokacija:
        r = db.get(RegistarVozila, gb) or db.query(RegistarVozila).filter(
            RegistarVozila.gb == (gb.lstrip("0") or gb)).first()
        if r is not None:
            r.lokacija = d.lokacija
            r.azurirao_id = korisnik.id
    db.commit()
    db.refresh(d)
    if vrsta == VrstaDogadaja.prikaceno and kamion and d.vozac and pozadina is not None:
        pozadina.add_task(flota.spremi_zaduzenje, {
            "kamion_gb": kamion, "vrsta": "stalno", "vozac": d.vozac, "potvrdi": True,
            "premjesti": True, "razrijesi": True,
            "autor": f"Radni nalozi · {korisnik.ime} (prikapčanje)",
            "napomena": f"prikapčanje prikolice {gb}"})
    return d


@router.get("/prikapcanje", response_model=list[DogadajOut])
def dnevnik(
    gb: str | None = None, vrsta: str | None = None, dana: int = 90, limit: int = 500,
    korisnik: Korisnik = Depends(prikapcanje_pristup), db: Session = Depends(get_db),
):
    """Dnevnik prikapčanja/otkapčanja (evidencija) — najnoviji prvi. Filtri gb/vrsta/dana."""
    q = db.query(DnevnikPrikapcanja)
    if gb:
        g = gb.strip()
        q = q.filter((DnevnikPrikapcanja.prikolica_gb == g) | (DnevnikPrikapcanja.kamion_gb == g))
    if vrsta:
        try:
            q = q.filter(DnevnikPrikapcanja.vrsta == VrstaDogadaja(vrsta))
        except ValueError:
            raise HTTPException(status_code=400, detail="Nepoznata vrsta")
    if dana and dana > 0:
        granica = datetime.now(timezone.utc) - timedelta(days=dana)
        q = q.filter(DnevnikPrikapcanja.vrijeme >= granica)
    return q.order_by(DnevnikPrikapcanja.vrijeme.desc(), DnevnikPrikapcanja.id.desc()).limit(min(limit, 2000)).all()


@router.get("/prikapcanje/trenutno")
async def prikapcanje_trenutno(
    korisnik: Korisnik = Depends(prikapcanje_pristup), db: Session = Depends(get_db),
):
    """Trenutno stanje — tko vozi koju prikolicu.

    Za svaku prikolicu gleda ZADNJI događaj; vraća samo one čiji je zadnji
    događaj `prikaceno` (dakle još prikačene). Obogaćeno reg/tip iz matičnog popisa.

    VOZAČ = zaduženje kamiona u Flota OS-u (Toni 08.12.2026.: „RN uvijek pokazuje isto što
    Flota”); ime upisano pri prikapčanju je samo `vozac_upisan` (povijest). Kad Flota ne
    odgovara i nema keša, ostaje upisano ime (`vozac_izvor` = "dnevnik")."""
    zad = await flota.vozaci_zaduzenja()
    # u niti — sinkroni upiti u async ruti zaustave cijeli RN (09.12.2026.)
    return await run_in_threadpool(_trenutno, db, zad)


class VozacKamionaUnos(BaseModel):
    kamion_gb: str
    vrsta: str = "stalno"          # stalno | bez (nema privremenih vozača — Toni 08.12.2026.)
    vozac: str | None = None
    potvrdi: bool = False          # vozač je već na drugom kamionu — spremi svejedno
    premjesti: bool = True         # uz potvrdu: makni ga s drugog kamiona (False = vozi oba)
    razrijesi: bool = False        # kartica 🔎 Provjeri zaduženja: ime iz Mobilisisa → Flota prepozna puno ime


@router.get("/vozaci-izbor")
async def vozaci_izbor(_: Korisnik = Depends(prikapcanje_pristup)) -> dict:
    """Ponuda za padajući izbornik vozača na popisu prikapčanja (Toni 08.12.2026.): aktivni
    vozači iz Flotine evidencije djelatnika, uz svakoga kamion na kojem je."""
    v = await flota.vozaci_izbor()
    if v is None:
        raise HTTPException(status_code=503, detail="Flota OS se trenutno ne javlja — probaj za minutu")
    return {"vozaci": v}


@router.put("/vozac-kamiona")
async def vozac_kamiona(podaci: VozacKamionaUnos, korisnik: Korisnik = Depends(prikapcanje_pristup)) -> dict:
    """Odabir vozača kamiona iz padajućeg izbornika → zaduženje u Flota OS-u (jedini izvor vozač ↔
    kamion), s poviješću i autorom. Smije svatko tko radi prikapčanje (Toni 08.12.2026.: „uglavnom
    bude Karthick upisivao koji vozač je na kojem kamionu”). Novi vozač zamjenjuje dosadašnjeg — privremenih nema (Toni
    08.12.2026.). 409 = vozač je već na drugom kamionu (treba potvrda: premjesti ili vozi oba)."""
    if podaci.vrsta not in ("stalno", "bez"):
        raise HTTPException(status_code=400, detail="Vrsta mora biti stalno ili bez")
    if podaci.vrsta == "stalno" and not (podaci.vozac or "").strip():
        raise HTTPException(status_code=400, detail="Odaberi vozača")
    kod, tijelo = await flota.spremi_zaduzenje({
        "kamion_gb": podaci.kamion_gb, "vrsta": podaci.vrsta,
        "vozac": (podaci.vozac or "").strip() or None, "potvrdi": podaci.potvrdi,
        "premjesti": podaci.premjesti, "autor": f"Radni nalozi · {korisnik.ime}",
        **({"razrijesi": True} if podaci.razrijesi else {})})
    if kod == 200:
        return tijelo
    det = tijelo.get("detail")
    if kod == 409 and isinstance(det, dict):
        raise HTTPException(status_code=409, detail={"poruka": det.get("poruka"), "sukobi": det.get("sukobi") or []})
    if kod == 503:
        raise HTTPException(status_code=503, detail="Flota OS se trenutno ne javlja — probaj za minutu")
    raise HTTPException(status_code=400, detail=str(det or "Spremanje u Flota OS nije uspjelo"))


class ProvjeraIshodUnos(BaseModel):
    kamion_gb: str
    ishod: str = "ostavio"         # prikazano | uzeo | upisao | ostavio
    potpis: str | None = None      # iz stavke popisa — koji slučaj (Flota ga pamti kod „ostavio”)


@router.get("/provjeri-zaduzenja")
async def provjeri_zaduzenja(_: Korisnik = Depends(prikapcanje_pristup)) -> dict:
    """🔎 Provjeri zaduženja (Toni 16.12.2026.): kamioni gdje se zaduženje u Floti ne slaže s
    Mobilisisom — kartica na vrhu Prikapčanja, jedan po jedan, ništa ne blokira."""
    v = await flota.provjeri_zaduzenja()
    if v is None:
        raise HTTPException(status_code=503, detail="Flota OS se trenutno ne javlja — probaj za minutu")
    return {"kamioni": v}


@router.post("/provjeri-zaduzenja/ishod")
async def provjeri_zaduzenja_ishod(podaci: ProvjeraIshodUnos, korisnik: Korisnik = Depends(prikapcanje_pristup)) -> dict:
    """Dnevnik kartice u Floti (prikazano / uzeo / upisao); „ostavio” = „Ostavi kako je” — taj
    slučaj se više ne nudi. Autor je prijavljeni korisnik RN-a."""
    if not (podaci.kamion_gb or "").strip():
        raise HTTPException(status_code=400, detail="Odaberi kamion")
    if podaci.ishod not in flota.PROVJERA_ISHODI:
        raise HTTPException(status_code=400, detail="Spremanje u Flota OS nije uspjelo")
    kod = await flota.provjeri_zaduzenja_ishod(podaci.kamion_gb.strip(), podaci.ishod, podaci.potpis,
                                               korisnik.ime)
    if kod == 503:
        raise HTTPException(status_code=503, detail="Flota OS se trenutno ne javlja — probaj za minutu")
    if kod >= 400:
        raise HTTPException(status_code=400, detail="Spremanje u Flota OS nije uspjelo")
    return {"ok": True}


class PitajBrojUnos(BaseModel):
    kamion_gb: str
    broj: str


@router.get("/pitaj-broj")
def pitaj_broj_popis(_: Korisnik = Depends(prikapcanje_pristup), db: Session = Depends(get_db)) -> dict:
    """📱 Kartica na Prikapčanju: vozači koje treba pitati za broj na kojem imaju WhatsApp."""
    from .. import pitaj_broj
    pitanja = []
    for p in pitaj_broj.otvorena(db):
        _, vozac = flota.vozac_po_zaduzenju(p["gb"])
        if p.get("vrsta") == "vozac":
            if vozac:          # kamion je u međuvremenu dobio vozača → pitanje više ne stoji
                continue
        else:                  # ime kako ga trenutno vodi Flota (zaduženje), inače zapisano
            p["vozac"] = vozac or p.get("vozac")
        pitanja.append(p)
    return {"pitanja": pitanja}


@router.post("/pitaj-broj")
async def pitaj_broj_upis(podaci: PitajBrojUnos, korisnik: Korisnik = Depends(prikapcanje_pristup),
                          db: Session = Depends(get_db)) -> dict:
    """Upis broja → Flotin Imenik (vozači). Vozaču se iz sustava ne šalje ništa."""
    from .. import pitaj_broj
    broj = pitaj_broj.normaliziraj_broj(podaci.broj)
    if not broj:
        raise HTTPException(status_code=400, detail="Upiši cijeli broj s pozivnim brojem, npr. 091 123 4567 ili +385 91 123 4567")
    try:
        return await pitaj_broj.upisi(db, podaci.kamion_gb, broj, korisnik.ime)
    except ValueError:
        raise HTTPException(status_code=404, detail="Ovo pitanje je već riješeno")
    except PermissionError:
        raise HTTPException(status_code=400, detail="Upiši cijeli broj s pozivnim brojem, npr. 091 123 4567 ili +385 91 123 4567")


class PitajVozacaUnos(BaseModel):
    kamion_gb: str
    vozac: str | None = None
    ne_znam: bool = False


@router.post("/pitaj-vozaca")
async def pitaj_vozaca_odgovor(podaci: PitajVozacaUnos, korisnik: Korisnik = Depends(prikapcanje_pristup),
                               db: Session = Depends(get_db)) -> dict:
    """🚚 „Tko vozi GB …?" — ime s popisa vozača ili „Ne znam". Odgovor se samo zapiše (zaduženje se
    ne mijenja i nikome se ništa ne šalje)."""
    from .. import pitaj_broj
    ime = None
    if not podaci.ne_znam:
        trazi = " ".join((podaci.vozac or "").split()).lower()
        if not trazi:
            raise HTTPException(status_code=400, detail="Odaberi vozača")
        popis = await flota.vozaci_izbor()
        if popis is None:
            raise HTTPException(status_code=503, detail="Flota OS se trenutno ne javlja — probaj za minutu")
        ime = next((v["ime"] for v in popis if isinstance(v, dict) and v.get("ime")
                    and " ".join(str(v["ime"]).split()).lower() == trazi), None)
        if not ime:
            raise HTTPException(status_code=400, detail="Odaberi vozača")
    try:
        return pitaj_broj.odgovori(db, podaci.kamion_gb, ime, korisnik.ime)
    except ValueError:
        raise HTTPException(status_code=404, detail="Ovo pitanje je već riješeno")


@router.get("/pitaj-broj/stanje")
def pitaj_broj_stanje(_: Korisnik = Depends(zahtijevaj_uloge(Uloga.voditelj)), db: Session = Depends(get_db)) -> dict:
    """Pregled za voditelja: što je upisano (broj samo zadnje 3 znamenke)."""
    from .. import pitaj_broj
    return {"pitanja": pitaj_broj.stanje(db)}


def _trenutno(db: Session, zad: dict | None) -> list[dict]:
    svi = (
        db.query(DnevnikPrikapcanja)
        .order_by(
            DnevnikPrikapcanja.prikolica_gb,
            DnevnikPrikapcanja.vrijeme.desc(),
            DnevnikPrikapcanja.id.desc(),
        )
        .all()
    )
    zadnji: dict = {}
    for d in svi:
        zadnji.setdefault(d.prikolica_gb, d)  # prvi viđeni = najnoviji (zbog poretka)
    aktivni = [d for d in zadnji.values() if d.vrsta == VrstaDogadaja.prikaceno]
    regmap = {r.gb: r for r in db.query(RegistarVozila).all()}
    out = []
    for d in aktivni:
        r = regmap.get(d.prikolica_gb)
        rk = regmap.get(d.kamion_gb) if d.kamion_gb else None
        fl = (zad or {}).get(flota._gb_kljuc(d.kamion_gb)) if d.kamion_gb else None
        if fl is not None:
            vozac, izvor = fl.get("vozac"), "flota"          # i prazno: Flota kaže „bez vozača”
        else:
            vozac, izvor = d.vozac, "dnevnik"                # Flota ne zna taj kamion / nedostupna
        out.append({
            "prikolica_gb": d.prikolica_gb,
            "reg": r.registracija if r else None,
            "tip": r.tip if r else None,
            "kamion_gb": d.kamion_gb,
            "kamion_reg": rk.registracija if rk else None,
            "vozac": vozac,
            "vozac_izvor": izvor,
            "vozac_vrsta": fl.get("vrsta") if fl else None,
            "vozac_promijenio": fl.get("promijenio") if fl else None,
            "vozac_promijenjeno": fl.get("promijenjeno") if fl else None,
            "vozac_upisan": d.vozac,
            "vrijeme": d.vrijeme,
        })
    def _num(g):
        try:
            return (0, int(g))
        except (TypeError, ValueError):
            return (1, 0)
    # Poredaj po kamionu (koji vuče) pa po prikolici.
    out.sort(key=lambda x: (_num(x["kamion_gb"]), _num(x["prikolica_gb"])))
    return out


# --- Servisi (rok idućeg servisa: vrijeme sad, km u Fazi 2) -------------------
def _servis_prag(tip: str | None) -> int:
    """Pretpostavljeni prag km do servisa po tipu vozila."""
    t = (tip or "").lower()
    if "dizal" in t or "šumar" in t or "sumar" in t:
        return 40000  # šumari / dizaličari
    return 45000      # tegljači (serija 75k = ručna iznimka)


_INT_MJ = 12  # zadani vremenski interval servisa (mjeseci)


def _plus_mj(d: date, mj: int) -> date:
    """Datum + mj mjeseci (dan se skrati na zadnji dan mjeseca kad ga nema, npr. 31.1. + 1 = 28.2.)."""
    import calendar
    m0 = d.month - 1 + mj
    god, mjesec = d.year + m0 // 12, m0 % 12 + 1
    dan = min(d.day, calendar.monthrange(god, mjesec)[1])
    return date(god, mjesec, dan)


_KM_USKORO = 3000  # km: koliko prije praga se pali "uskoro"
_RANG = {"dospjelo": 0, "nepoznato": 1, "uskoro": 2, "ok": 3}


def _status_vrijeme(preostalo: int | None, ima_datum: bool) -> str:
    if not ima_datum:
        return "nepoznato"
    if preostalo is not None and preostalo <= 0:
        return "dospjelo"
    if preostalo is not None and preostalo <= 30:
        return "uskoro"
    return "ok"


def _status_km(km_preostalo: int | None) -> str:
    if km_preostalo is None:
        return "nepoznato"
    if km_preostalo <= 0:
        return "dospjelo"
    if km_preostalo <= _KM_USKORO:
        return "uskoro"
    return "ok"


def _servis_info(r: RegistarVozila, danas: date) -> dict:
    """Sračunaj servisni status jednog kamiona (vrijeme + km, ukupno = prvi koji istekne)."""
    prag = r.servis_prag_km or _servis_prag(r.tip)
    int_mj = r.servis_int_mj or _INT_MJ
    zadnji = r.servis_zadnji
    iduci = _plus_mj(zadnji, int_mj) if zadnji else None
    preostalo = (iduci - danas).days if iduci else None
    st_vrijeme = _status_vrijeme(preostalo, zadnji is not None)

    # Km uvjet (Faza 2)
    km_proslo = None
    km_preostalo = None
    if r.servis_km is not None and r.km_trenutni is not None:
        km_proslo = max(0, r.km_trenutni - r.servis_km)
        km_preostalo = prag - km_proslo
    st_km = _status_km(km_preostalo)

    # Ukupni status = najhitniji od poznatih uvjeta
    poznati = [s for s in (st_vrijeme, st_km) if s != "nepoznato"]
    status = min(poznati, key=lambda s: _RANG[s]) if poznati else "nepoznato"

    return {
        "gb": r.gb, "reg": r.registracija, "tip": r.tip,
        "servis_zadnji": zadnji.isoformat() if zadnji else None,
        "prag_km": prag,
        "int_mj": int_mj,
        "iduci_datum": iduci.isoformat() if iduci else None,
        "preostalo_dana": preostalo,
        "status_vrijeme": st_vrijeme,
        "servis_km": r.servis_km,
        "km_trenutni": r.km_trenutni,
        "km_azuriran": r.km_azuriran.isoformat() if r.km_azuriran else None,
        "km_proslo": km_proslo,
        "km_preostalo": km_preostalo,
        "status_km": st_km,
        "status": status,
    }


@router.get("/servisi")
def servisi(korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)):
    """Pregled servisa po kamionu: zadnji servis, idući rok po vremenu (12 mj) I po km.

    Uvjeti (servis kad istekne PRVI): vrijeme = zadnji + 12 mj; km = prag − (km_sad − km_na_servisu).
    Ukupni status je najhitniji od poznatih (vrijeme/km); 'nepoznato' ako nijedan nije poznat."""
    danas = date.today()
    redovi = (
        db.query(RegistarVozila)
        .filter(RegistarVozila.kategorija == "kamion")
        .all()
    )
    out = [_servis_info(r, danas) for r in redovi]
    # Poredak: dospjelo prvo, pa nepoznato, uskoro, ok; sekundarno po preostalo (vrijeme/km).
    def _sec(x):
        kandidati = [v for v in (x["preostalo_dana"], x["km_preostalo"]) if v is not None]
        return min(kandidati) if kandidati else 10**9
    out.sort(key=lambda x: (_RANG.get(x["status"], 9), _sec(x)))
    return out


@router.get("/servisi/vozilo/{gb}")
def servis_vozila(
    gb: str, korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    """Servisni status jednog vozila (za prikaz u radnom nalogu). None ako nije kamion."""
    r = db.get(RegistarVozila, gb)
    if r is None or r.kategorija != "kamion":
        return None
    return _servis_info(r, date.today())


@router.post("/servisi/uvoz")
def servisi_uvoz(
    stavke: list[ServisUvozStavka],
    _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db),
):
    """Uvezi datume zadnjeg servisa (iz razduženja dijelova). Postavlja i prag po tipu ako fali."""
    n = 0
    for s in stavke:
        gb = (s.gb or "").strip()
        if not gb:
            continue
        r = db.get(RegistarVozila, gb)
        if r is None:
            r = RegistarVozila(gb=gb)
            db.add(r)
        r.servis_zadnji = s.datum
        if not r.servis_prag_km:
            r.servis_prag_km = _servis_prag(r.tip)
        n += 1
    db.commit()
    return {"uvezeno": n}


@router.post("/servisi/km-uvoz")
def servisi_km_uvoz(
    stavke: list[ServisKmUvozStavka],
    _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db),
):
    """Uvezi km podatke iz Mobilisisa (Popis vožnji): trenutni brojčanik i,
    ako je poznato, brojčanik na datum zadnjeg servisa."""
    n = 0
    for s in stavke:
        gb = (s.gb or "").strip()
        if not gb:
            continue
        r = db.get(RegistarVozila, gb)
        if r is None:
            r = RegistarVozila(gb=gb)
            db.add(r)
        if s.km_trenutni is not None:
            r.km_trenutni = s.km_trenutni
        if s.km_azuriran is not None:
            r.km_azuriran = s.km_azuriran
        if s.servis_km is not None:
            r.servis_km = s.servis_km
        if not r.servis_prag_km:
            r.servis_prag_km = _servis_prag(r.tip)
        n += 1
    db.commit()
    return {"uvezeno": n}


@router.patch("/servisi/{gb}")
def servisi_uredi(
    gb: str, podaci: ServisUpdate,
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    """Ručno postavi datum zadnjeg servisa i/ili servisni interval (prag km, mjeseci) za kamion."""
    r = db.get(RegistarVozila, gb)
    if r is None:
        r = RegistarVozila(gb=gb)
        db.add(r)
    if podaci.servis_zadnji is not None:
        r.servis_zadnji = podaci.servis_zadnji
    if podaci.servis_prag_km is not None:
        r.servis_prag_km = podaci.servis_prag_km
    if podaci.servis_int_mj is not None:
        r.servis_int_mj = podaci.servis_int_mj
    if not r.servis_prag_km:
        r.servis_prag_km = _servis_prag(r.tip)
    r.azurirao_id = korisnik.id
    db.commit()
    return {"ok": True}


def _pregledi_ovlast(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
    """Pregledi vozila: voditelj/poslovođa, ili korisnik kojem je modul /pregledi dodijeljen."""
    if korisnik.uloga in (Uloga.voditelj, Uloga.poslovodja):
        return korisnik
    if "/pregledi" in (korisnik.moduli or []):
        return korisnik
    raise HTTPException(status_code=403, detail="Nemate pristup pregledima vozila")


@router.get("/pregledi", response_model=list[RegistarVozilaOut])
def pregledi(
    odjavljena: bool = False,
    korisnik: Korisnik = Depends(_pregledi_ovlast), db: Session = Depends(get_db),
):
    """Popis vozila s periodičnim provjerama (periodički, baždar taho, PP, registracija).
    `odjavljena=true` → SAMO odjavljena/izašla iz flote (da se mogu vratiti)."""
    q = db.query(RegistarVozila)
    q = q.filter(RegistarVozila.status == StatusVozila.prodano) if odjavljena \
        else q.filter(RegistarVozila.status != StatusVozila.prodano)
    redovi = q.all()
    # Vozač uz vozilo = živi zadnji vozač iz Flote (isti kao na ostalim ekranima), NE stari
    # jednokratni uvoz iz GS-a u registru — ondje su bili vozači koji više ne rade (#463).
    zivi = zadnji_vozaci.za_gbove(db, [r.gb for r in redovi], {r.gb: r for r in redovi})
    mich = michelin.mapa(db)
    out = []
    for r in redovi:
        o = RegistarVozilaOut.model_validate(r)
        o.vozac = zivi.get(r.gb)
        o.michelin = michelin.za_gb(mich, r.gb)
        out.append(o)
    return out


@router.post("/pregledi/{gb}/odjava", response_model=RegistarVozilaOut)
def pregledi_odjava(
    gb: str, podaci: OdjavaUpdate,
    korisnik: Korisnik = Depends(_pregledi_ovlast), db: Session = Depends(get_db),
):
    """Vozilo odjavljeno (Toni 26.11.2026.): makni ga iz pregleda i podsjetnika (status
    „izašlo iz flote", ručno — Mobilisis ga više ne vraća). `odjavljeno=false` = vrati u flotu."""
    r = db.get(RegistarVozila, gb)
    if r is None:
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    if podaci.odjavljeno:
        r.status = StatusVozila.prodano
        r.napomena = f"Odjavljeno {date.today().strftime('%d.%m.%Y.')}"
    else:
        r.status = StatusVozila.aktivno
        if (r.napomena or "").startswith("Odjavljeno"):
            r.napomena = None
    r.rucno = True
    r.podsjetnik_zadnji = None
    r.azurirao_id = korisnik.id
    db.commit()
    db.refresh(r)
    return RegistarVozilaOut.model_validate(r)


@router.get("/pregledi/vozilo/{gb}", response_model=RegistarVozilaOut | None)
def pregledi_vozila(
    gb: str, _: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    """Periodične provjere jednog vozila (za banner u radnom nalogu). None ako ne postoji."""
    r = db.get(RegistarVozila, gb)
    if r is None:
        return None
    o = RegistarVozilaOut.model_validate(r)
    o.michelin = michelin.za_gb(michelin.mapa(db), r.gb)   # 🛞 Michelin ugovor (RN je izvor)
    return o


@router.patch("/pregledi/{gb}", response_model=RegistarVozilaOut)
def pregledi_uredi(
    gb: str, podaci: PregledUpdate,
    korisnik: Korisnik = Depends(_pregledi_ovlast), db: Session = Depends(get_db),
):
    """Uredi datume/intervale periodičnih provjera za vozilo. Svaka promjena ide u
    povijest (PovijestPregleda) — od 08.12.2026. ovo je jedino mjesto unosa."""
    r = db.get(RegistarVozila, gb)
    if r is None:
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    for polje in podaci.model_fields_set:
        staro, novo = getattr(r, polje), getattr(podaci, polje)
        if staro != novo and polje != "vozac":
            db.add(PovijestPregleda(
                gb=r.gb, polje=polje, izvor="ekran", korisnik_id=korisnik.id,
                staro=None if staro is None else str(staro),
                novo=None if novo is None else str(novo),
            ))
        setattr(r, polje, novo)
    r.azurirao_id = korisnik.id
    db.commit()
    db.refresh(r)
    return RegistarVozilaOut.model_validate(r)


@router.get("/pregledi/{gb}/povijest", response_model=list[PovijestPregledaOut])
def pregledi_povijest(
    gb: str, _: Korisnik = Depends(_pregledi_ovlast), db: Session = Depends(get_db),
):
    """Povijest promjena datuma pregleda jednog vozila (najnovije prvo)."""
    redovi = (db.query(PovijestPregleda, Korisnik.ime)
              .outerjoin(Korisnik, Korisnik.id == PovijestPregleda.korisnik_id)
              .filter(PovijestPregleda.gb == gb)
              .order_by(PovijestPregleda.kreiran.desc(), PovijestPregleda.id.desc())
              .limit(200).all())
    return [PovijestPregledaOut(polje=p.polje, staro=p.staro, novo=p.novo, izvor=p.izvor,
                                korisnik=ime, kreiran=p.kreiran) for p, ime in redovi]


# ── 🛞 Michelin ugovor (od 08.12.2026. glavni izvor = Radni nalozi, Vozila → Michelin ugovor) ──

def _michelin_ovlast(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
    """Voditelj/poslovođa, ili korisnik kojem je dodijeljen modul /michelin."""
    if korisnik.uloga in (Uloga.voditelj, Uloga.poslovodja):
        return korisnik
    if "/michelin" in (korisnik.moduli or []):
        return korisnik
    raise HTTPException(status_code=403, detail="Nemate pristup Michelin ugovoru")


class MichelinUnos(BaseModel):
    ugovor: bool | None = None
    broj: str | None = None
    od: date | None = None
    do: date | None = None
    napomena: str | None = None


class MichelinUvoz(BaseModel):
    zapisi: list[dict] = []
    dnevnik: list[dict] = []


@router.get("/michelin")
def michelin_popis(_: Korisnik = Depends(_michelin_ovlast), db: Session = Depends(get_db)):
    """Kamioni i priključna vozila iz registra s Michelin zapisom (+ vozila koja imaju zapis, a
    nisu u registru). Osobni/službeni auti se ne prikazuju."""
    m = michelin.mapa(db)
    sve = {z.gb: z for z in db.query(MichelinUgovor).all()}
    vozila, vidjeni = [], set()
    for r in db.query(RegistarVozila).all():
        g = michelin.norm_gb(r.gb)
        if g in vidjeni:
            continue
        kat = (r.kategorija or "").lower()
        if kat not in ("kamion", "prikolica") and g not in sve:
            continue
        vidjeni.add(g)
        vozila.append({"gb": g, "kategorija": kat or None, "vrsta": r.vrsta, "vozilo": r.vozilo,
                       "reg": r.registracija, "status": r.status.value if r.status else None,
                       "michelin": michelin.zapis(sve.get(g))})
    for g, z in sve.items():
        if g not in vidjeni:
            vozila.append({"gb": g, "kategorija": None, "vrsta": None, "vozilo": None, "reg": None,
                           "status": None, "michelin": michelin.zapis(z)})
    vozila.sort(key=lambda v: (len(v["gb"]), v["gb"]))
    return {"vozila": vozila,
            "da": sum(1 for z in m.values() if z["ugovor"] is True),
            "ne": sum(1 for z in m.values() if z["ugovor"] is False)}


@router.get("/michelin/mapa")
def michelin_mapa(_: Korisnik = Depends(_michelin_ovlast), db: Session = Depends(get_db)):
    """{GB: {ugovor, broj, od, do, …}} označenih vozila — za Flota OS (servisni ključ)."""
    return michelin.mapa(db)


@router.put("/michelin/{gb}")
def michelin_uredi(gb: str, podaci: MichelinUnos,
                   korisnik: Korisnik = Depends(_michelin_ovlast), db: Session = Depends(get_db)):
    try:
        z, promijenjeno = michelin.postavi(db, gb, podaci.ugovor, podaci.broj, podaci.od, podaci.do,
                                           podaci.napomena, autor=korisnik.ime)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"gb": michelin.norm_gb(gb), **z, "promijenjeno": promijenjeno}


@router.get("/michelin/{gb}/povijest")
def michelin_povijest(gb: str, _: Korisnik = Depends(_michelin_ovlast), db: Session = Depends(get_db)):
    return michelin.povijest(db, gb)


class MichelinOznakaUnos(BaseModel):
    ugovor: bool | None = None


@router.patch("/pregledi/{gb}/michelin")
def pregledi_michelin(gb: str, podaci: MichelinOznakaUnos,
                      korisnik: Korisnik = Depends(_pregledi_ovlast), db: Session = Depends(get_db)):
    """🛞 Michelin DA/NE izravno iz Pregleda vozila (Toni 08.12.2026.: „stavi u Pregled vozila da
    se vidi gdje je i da se može mijenjati"). Isti zapis kao kartica Michelin ugovor (jedan izvor);
    mijenja se SAMO oznaka — broj ugovora, od–do i napomena ostaju kakvi jesu."""
    g = michelin.norm_gb(gb)
    st = michelin.zapis(db.get(MichelinUgovor, g)) or {}
    try:
        z, promijenjeno = michelin.postavi(db, g, podaci.ugovor, st.get("broj"), st.get("od"), st.get("do"),
                                           st.get("napomena"), autor=korisnik.ime)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"gb": g, **z, "promijenjeno": promijenjeno}


@router.post("/michelin/uvoz")
def michelin_uvoz(podaci: MichelinUvoz, _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)):
    """Jednokratni prijenos iz Flota OS-a (zapisi + dnevnik); postojeće u RN-u se ne gazi."""
    return michelin.uvezi(db, podaci.zapisi, podaci.dnevnik)


@router.get("/parkinzi", response_model=list[ParkingOut])
def parkinzi(korisnik: Korisnik = Depends(prikapcanje_pristup), db: Session = Depends(get_db)):
    """Fiksni popis parkinga (aktivni) — za odabir lokacije spremne šlepe i
    otkačene prikolice (Prikapčanje, smije i skladištar)."""
    return db.query(Parking).filter(Parking.aktivan.is_(True)).order_by(Parking.naziv).all()


@router.post("/parkinzi", response_model=ParkingOut, status_code=201)
def dodaj_parking(podaci: ParkingCreate, _: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)):
    # Dodaje i poslovođa — odmah iz odabira parkinga (Toni 26.11.2026.); brisanje ostaje voditelju.
    naziv = " ".join((podaci.naziv or "").split())[:100]
    if not naziv:
        raise HTTPException(status_code=400, detail="Naziv parkinga je obavezan")
    # „bad soden" = „Bad Soden" — ne dupliraj zbog velikih/malih slova.
    p = db.query(Parking).filter(func.lower(Parking.naziv) == naziv.lower()).first()
    if p:
        if not p.aktivan:
            p.aktivan = True
            db.commit(); db.refresh(p)
        return p
    p = Parking(naziv=naziv)
    db.add(p); db.commit(); db.refresh(p)
    return p


@router.delete("/parkinzi/{parking_id}", status_code=204)
def obrisi_parking(parking_id: int, _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)):
    p = db.get(Parking, parking_id)
    if p:
        p.aktivan = False  # deaktiviraj (ne briši — povijest lokacija ostaje smislena)
        db.commit()


@router.get("/registar", response_model=list[RegistarVozilaOut])
async def registar(
    kategorija: str | None = None,
    status: str | None = None,
    korisnik: Korisnik = Depends(prikapcanje_pristup),
    db: Session = Depends(get_db),
):
    """Matični popis svih vozila sa statusom (mjerodavno). Popis se osvježava iz
    Flota OS-a (best-effort), a status je ručni. Opcijski filtri kategorija/status.
    ČITATI smije i skladištar (Toni 16.12.2026.) — bez popisa su mu na Prikapčanju → „Nova
    promjena" izbornici Kamion i Priključno vozilo prazni. Mijenjati i dalje samo voditelj/poslovođa."""
    await _sync_registar(db)
    return await run_in_threadpool(_registar_popis, db, kategorija, status)


def _registar_popis(db: Session, kategorija: str | None, status: str | None) -> list:
    """Sinkroni dio rute /registar (upiti) — zove se u niti."""
    q = db.query(RegistarVozila)
    if kategorija:
        q = q.filter(RegistarVozila.kategorija == kategorija)
    if status:
        try:
            q = q.filter(RegistarVozila.status == StatusVozila(status))
        except ValueError:
            raise HTTPException(status_code=400, detail="Nepoznat status")
    redovi = q.all()
    # stabilan poredak: po duljini GB pa GB (kao u Floti)
    redovi.sort(key=lambda r: (len(r.gb), r.gb))
    nalozi = _nalog_po_gb(db)
    mich = michelin.mapa(db)   # 🛞 Michelin ugovor (RN je glavni izvor od 08.12.2026.)
    out = []
    for r in redovi:
        n = nalozi.get(r.gb) or nalozi.get(r.gb.lstrip("0") or r.gb)
        stavka = RegistarVozilaOut.model_validate(r)
        stavka.michelin = michelin.za_gb(mich, r.gb)
        stavka.nalog_id = n.id if n else None
        stavka.broj = n.broj if n else None
        # Izvedeno „u radionici": ručni/Mobilisis status, ILI oba uvjeta zajedno —
        # GPS u krugu radione I ima otvoren nalog.
        stavka.u_radionici = (
            r.status == StatusVozila.u_radionici
            or (n is not None and flota.je_u_krugu_radione(r.gb))
        )
        out.append(stavka)
    return out


@router.get("/zadnji-vozaci")
def zadnji_vozaci_svi(_: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)) -> dict:
    """{gb: ime zadnjeg vozača} za sva vozila — ime uz GB na svim ekranima
    (Veljko 26.11.2026., #436). Bez čekanja mreže: kamioni iz keša Flote."""
    return zadnji_vozaci.svi(db)


def _povijest_prikolice(db: Session, gb: str) -> list[dict]:
    """Priključno vozilo: razdoblja iz dnevnika prikapčanja (prikačeno → do sljedećeg događaja)."""
    kljuc = {gb, gb.lstrip("0") or gb}
    dog = (db.query(DnevnikPrikapcanja).filter(DnevnikPrikapcanja.prikolica_gb.in_(kljuc))
           .order_by(DnevnikPrikapcanja.vrijeme, DnevnikPrikapcanja.id).all())
    out = []
    for i, e in enumerate(dog):
        if e.vrsta != VrstaDogadaja.prikaceno:
            continue
        sljedeci = dog[i + 1].vrijeme if i + 1 < len(dog) else None
        od = e.vrijeme.date().isoformat() if e.vrijeme else None
        do = sljedeci.date().isoformat() if sljedeci else date.today().isoformat()
        ime = (e.vozac or "").strip() or (flota.zadnji_vozac(e.kamion_gb) if e.kamion_gb else None)
        dana = (date.fromisoformat(do) - date.fromisoformat(od)).days + 1 if od else 1
        out.append({"gb": gb, "vozac": ime or "(vozač nije upisan)", "kamion_gb": e.kamion_gb,
                    "od": od, "do": do, "dana": dana, "km": 0, "traje": sljedeci is None})
    out.reverse()
    return out


@router.get("/povijest-vozaca")
async def povijest_vozaca(gb: str | None = None, vozac: str | None = None,
                          _: Korisnik = Depends(voditelj_ili_poslovodja),
                          db: Session = Depends(get_db)) -> dict:
    """Koji je vozač vozio koje vozilo (od–do), po GB-u ili po vozaču — iz Flota OS-a
    (Veljko 26.11.2026., #437); za prikolice iz dnevnika prikapčanja. Samo čitanje."""
    gb = (gb or "").strip() or None
    vozac = (vozac or "").strip() or None
    if not gb and not vozac:
        raise HTTPException(status_code=400, detail="Upiši garažni broj ili ime vozača")
    def _prikolica():   # baza u niti (#705)
        rv = db.get(RegistarVozila, gb) or db.get(RegistarVozila, gb.lstrip("0") or gb)
        if rv is not None and je_prikljucno_vozilo(rv.kategorija):
            return {"gb": gb, "vozac": None, "od": None, "prikolica": True,
                    "razdoblja": _povijest_prikolice(db, gb)}
        return None
    if gb and db is not None:
        if (pr := await run_in_threadpool(_prikolica)) is not None:
            return pr
    d = await flota.povijest_vozaca(gb=gb, vozac=vozac)
    if d is None:
        raise HTTPException(status_code=503, detail="Flota OS se trenutno ne javlja — probaj za minutu")
    return {"gb": gb, "vozac": vozac, "od": d.get("od"), "razdoblja": d.get("razdoblja") or []}


def _imena_radnika(db: Session) -> list[str]:
    """Imena za odabir: aktivni radnici/poslovođe + imena iz servisne povijesti."""
    imena = {k.ime.strip() for k in db.query(Korisnik).filter(
        Korisnik.aktivan.is_(True), Korisnik.uloga.in_([Uloga.radnik, Uloga.poslovodja])).all()
        if (k.ime or "").strip()}
    for (r,) in db.query(PovijestRada.radnik).filter(PovijestRada.radnik.isnot(None)).distinct().all():
        for ime in (r or "").split(","):
            if ime.strip():
                imena.add(ime.strip())
    return sorted(imena, key=lambda x: x.lower())


@router.get("/povijest-radnika")
def povijest_radnika(radnik: str | None = None, dana: int | None = None,
                     _: Korisnik = Depends(voditelj_ili_poslovodja),
                     db: Session = Depends(get_db)) -> dict:
    """Tko je što radio: gotovi poslovi jednog radnika (datum, vozilo, nalog, operacija,
    opis, trajanje) iz servisne povijesti (Veljko 26.11.2026., #438). Samo čitanje.
    Bez `radnik` vraća samo popis imena za odabir."""
    radnik = (radnik or "").strip()
    if not radnik:
        return {"radnik": None, "radnici": _imena_radnika(db), "poslovi": []}
    trazi = radnik.lower()
    q = (db.query(PovijestRada, Vozilo.gb, Nalog.broj)
         .join(Vozilo, Vozilo.id == PovijestRada.vozilo_id)
         .outerjoin(Nalog, Nalog.id == PovijestRada.nalog_id)
         .filter(PovijestRada.radnik.ilike(f"%{radnik}%")))
    if dana and dana > 0:
        q = q.filter(PovijestRada.datum >= date.today() - timedelta(days=dana))
    redovi = q.order_by(PovijestRada.datum.desc(), PovijestRada.id.desc()).limit(2000).all()
    poslovi = []
    for p, gb, broj in redovi:
        # Dodatna provjera (npr. „_" ili „%" u upisu su u LIKE-u zamjenski znakovi).
        if trazi not in (p.radnik or "").lower():
            continue
        poslovi.append({
            "id": p.id, "datum": p.datum.isoformat() if p.datum else None, "gb": gb,
            "vozilo_id": p.vozilo_id, "nalog_id": p.nalog_id, "nalog_broj": broj,
            "radnik": p.radnik, "operacija": p.operacija, "opis": p.opis, "minute": p.minute,
        })
    return {
        "radnik": radnik,
        "poslovi": poslovi,
        "ukupno_poslova": len(poslovi),
        "ukupno_minuta": sum(x["minute"] or 0 for x in poslovi),
        "vozila": len({x["gb"] for x in poslovi}),
        "skraceno": len(redovi) >= 2000,
    }


@router.patch("/registar/{gb}", response_model=RegistarVozilaOut)
def registar_status(
    gb: str,
    podaci: RegistarStatusUpdate,
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja),
    db: Session = Depends(get_db),
):
    """Postavi ručni status (i napomenu) vozila — mjerodavno („sveto pismo").

    `rucno=False` (bez statusa) = poništi ručno i vrati na Mobilisis prijedlog."""
    r = db.get(RegistarVozila, gb)
    if r is None:
        # vozilo možda još nije sinkronizirano — kreiraj minimalni zapis
        r = RegistarVozila(gb=gb)
        db.add(r)
    if podaci.rucno is False and not podaci.status:
        # Vrati na Mobilisis: makni ručnu zastavicu i primijeni prijedlog.
        r.rucno = False
        mob = _status_iz_mobilisisa(r.mobilisis_status)
        if mob is not None:
            r.status = mob
    else:
        try:
            novi = StatusVozila(podaci.status)
        except ValueError:
            raise HTTPException(status_code=400, detail="Nepoznat status")
        # „Spremno" (šlepa spremna za kamion) ne može bez lokacije parkinga —
        # baš to ih tjeramo da upišu da se zna GDJE je spremna šlepa.
        lok_nova = (podaci.lokacija if podaci.lokacija is not None else r.lokacija) or ""
        if novi == StatusVozila.spremno and not lok_nova.strip():
            raise HTTPException(
                status_code=400,
                detail="Za status Spremno upišite gdje je šlepa parkirana (lokacija).",
            )
        if novi == StatusVozila.spremno and r.status != StatusVozila.spremno:
            r.spreman_od = date.today()
            # Spremna (popravljena, na parkingu) = otkačena/slobodna → zabilježi u dnevnik.
            db.add(DnevnikPrikapcanja(
                prikolica_gb=r.gb, vrsta=VrstaDogadaja.otkaceno,
                lokacija=lok_nova.strip() or None, kreirao_id=korisnik.id,
                napomena="Spremno (radionica)",
            ))
        r.status = novi
        r.rucno = True  # od sada ručno pobjeđuje nad Mobilisis prijedlogom
    if podaci.lokacija is not None:
        r.lokacija = podaci.lokacija.strip() or None
    if podaci.napomena is not None:
        r.napomena = podaci.napomena.strip() or None
    r.podsjetnik_zadnji = None  # upisali su nešto → prekini eskalaciju podsjetnika
    r.azurirao_id = korisnik.id
    db.commit()
    db.refresh(r)
    return RegistarVozilaOut.model_validate(r)


# --- Matični podaci o vozilu (uređivanje + skupni uvoz) ----------------------
_PODACI_POLJA = (
    "registracija", "vrsta", "vozilo", "tip", "kategorija",
    "prva_registracija", "firma", "iznos_registracije", "norma",
    "broj_sasije", "opis",
)


@router.patch("/registar/{gb}/podaci", response_model=RegistarVozilaOut)
def registar_podaci(
    gb: str, podaci: RegistarPodaciUpdate,
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    """Uredi matične podatke vozila (vrsta, broj šasije, norma, opis…). Ne dira status.
    Napomena: registracija/tip/kategorija se za vozila iz Flote mogu prepisati
    pri idućoj sinkronizaciji; ostala polja (vrsta/šasija/opis…) su trajna."""
    r = db.get(RegistarVozila, gb)
    if r is None:
        r = RegistarVozila(gb=gb)
        db.add(r)
    for polje, vrijednost in podaci.model_dump(exclude_unset=True).items():
        if isinstance(vrijednost, str):
            vrijednost = vrijednost.strip() or None
        setattr(r, polje, vrijednost)
    r.azurirao_id = korisnik.id
    db.commit()
    db.refresh(r)
    return RegistarVozilaOut.model_validate(r)


def _kategorija_iz_tipa(tip: str | None) -> str | None:
    """Sheet 'TIP' (KAMION / PRIKLJUČNO VOZILO) → naša kategorija (kamion/prikolica)."""
    t = (tip or "").strip().lower()
    if not t:
        return None
    if "kamion" in t:
        return "kamion"
    if "priklj" in t or "prikolic" in t or "slep" in t or "šlep" in t or "poluprik" in t:
        return "prikolica"
    return None


# Zaglavlje (bez kvačica, mala slova) → naše polje. Prvo pojavljivanje pobjeđuje.
_UVOZ_ZAGLAVLJE = {
    "gb": "gb", "garazni broj": "gb", "garažni broj": "gb",
    "vozilo": "vozilo", "marka": "vozilo",
    "reg oznaka": "registracija", "registracija": "registracija", "reg": "registracija",
    "vrsta": "vrsta",
    "prva registracija": "prva_registracija", "prva reg": "prva_registracija",
    "tip": "tip",
    "firma": "firma",
    "iznos registracije": "iznos_registracije", "iznos": "iznos_registracije",
    "norma": "norma",
    "broj sasije": "broj_sasije", "broj šasije": "broj_sasije",
    "sasija": "broj_sasije", "šasija": "broj_sasije",
    "opis": "opis", "napomena": "opis",
}
# Zadani redoslijed stupaca (ako nema zaglavlja) — kao u "GARAŽNI BROJEVI".
_UVOZ_REDOSLIJED = [
    "gb", "vozilo", "registracija", "vrsta", "prva_registracija",
    "tip", "firma", "iznos_registracije", "norma", "broj_sasije", "opis",
]


@router.post("/registar/uvoz", response_model=RegistarUvozRezultat)
def registar_uvoz(
    podaci: VoziloUvoz, _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db),
):
    """Skupni uvoz/ažuriranje vozila iz zalijepljene tablice "GARAŽNI BROJEVI".

    Stupci (tab/zarez/točka-zarez): GB, VOZILO, REG OZNAKA, VRSTA, PRVA REGISTRACIJA,
    TIP, FIRMA, IZNOS REGISTRACIJE, NORMA, BROJ ŠASIJE (+ opcionalno OPIS). Ako prvi
    redak sadrži nazive stupaca, mapiranje se radi po njima; inače po gornjem redoslijedu.
    Postojeća vozila (po GB) se AŽURIRAJU (prazne vrijednosti ne brišu postojeće)."""
    retci = [r for r in podaci.tekst.splitlines() if r.strip()]
    if not retci:
        return RegistarUvozRezultat(dodano=0, azurirano=0, ukupno=0)

    mapa = dict(enumerate(_UVOZ_REDOSLIJED))  # pozicija → polje (zadano)
    prvi = [c.strip() for c in re.split(r"[\t,;]", retci[0])]
    ascii_prvi = [c.translate(_ASCII).lower() for c in prvi]
    je_zaglavlje = any(_UVOZ_ZAGLAVLJE.get(c) == "gb" for c in ascii_prvi)
    if je_zaglavlje:
        mapa = {}
        zauzeto = set()
        for i, naziv in enumerate(ascii_prvi):
            polje = _UVOZ_ZAGLAVLJE.get(naziv)
            if polje and polje not in zauzeto:  # prvo pojavljivanje pobjeđuje
                mapa[i] = polje
                zauzeto.add(polje)
        retci = retci[1:]

    def _vrij(s: str | None) -> str | None:
        s = (s or "").strip()
        return None if s in ("", "0") else s

    dodano = azurirano = ukupno = 0
    for redak in retci:
        celije = [c.strip() for c in re.split(r"[\t,;]", redak)]
        vrijednosti: dict[str, str | None] = {}
        for i, c in enumerate(celije):
            polje = mapa.get(i)
            if polje:
                vrijednosti[polje] = _vrij(c)
        gb = (vrijednosti.get("gb") or "").strip()
        if not gb:
            continue
        ukupno += 1
        r = db.get(RegistarVozila, gb)
        nov = r is None
        if nov:
            r = RegistarVozila(gb=gb, status=StatusVozila.aktivno)
            db.add(r)
        for polje in _PODACI_POLJA:
            if polje in vrijednosti and vrijednosti[polje]:
                setattr(r, polje, vrijednosti[polje])
        # kategorija iz TIP-a (za filtre) — samo ako je prazna
        if not r.kategorija:
            kat = _kategorija_iz_tipa(vrijednosti.get("tip"))
            if kat:
                r.kategorija = kat
        if nov:
            r.flota_ceka = True   # novo vozilo ide i u Flotu (pri idućoj sinkronizaciji)
            dodano += 1
        else:
            azurirano += 1
    db.commit()
    return RegistarUvozRezultat(dodano=dodano, azurirano=azurirano, ukupno=ukupno)


# ---------------------------------------------------------------------------
# Novo vozilo — obrazac u Radnim nalozima (Toni 26.11.2026.: „složi da se lakše mogu
# unašati vozila, a ne da se mora uvažati datoteka … taj popis treba biti sinkroniziran
# sa flotom, nebitno gdje se upiše; za sad je najpotrebnije u app radni nalozi jer se
# tamo sazna za vozilo"). Upiše se u registar ODMAH i pošalje u Flotin šifrarnik
# Garažni brojevi; ako Flota ne odgovori, šalje se ponovno pri svakoj sinkronizaciji.
# ---------------------------------------------------------------------------
class NovoVoziloIn(BaseModel):
    gb: str
    vrsta: str = ""
    vozilo: str = ""
    registracija: str = ""
    broj_sasije: str = ""
    prva_registracija: str = ""
    firma: str = "BRAVEL"


def _tip_iz_vrste(vrsta: str) -> str | None:
    v = (vrsta or "").upper()
    if any(k in v for k in ("TEGLJA", "DIZAL", "KAMION", "KIPER", "MIKSER")):
        return "KAMION"
    if any(k in v for k in ("ŠLEP", "SLEP", "PRIKOL", "POLUPRIK", "PRIKLJ")):
        return "PRIKLJUČNO VOZILO"
    if "KOMBI" in v:
        return "KOMBI"
    if any(k in v for k in ("AUTO", "OSOBN")):
        return "OSOBNO VOZILO"
    return None


def _za_flotu(r: RegistarVozila, autor: str = "") -> dict:
    # Flota piše firmu kao „BRAVEL" / „BRAVEL LOGS" (ne „BRAVEL d.o.o.").
    firma = (r.firma or "").upper()
    if "LOGS" in firma:
        firma = "BRAVEL LOGS"
    elif firma.startswith("BRAVEL"):
        firma = "BRAVEL"
    return {"gb": r.gb, "vrsta": r.vrsta or "", "vozilo": r.vozilo or "", "reg": r.registracija or "",
            "broj_sasije": r.broj_sasije or "", "prva_registracija": r.prva_registracija or "",
            "firma": firma, "autor": autor}


def _postoji_gb(db: Session, gb: str) -> RegistarVozila | None:
    r = db.get(RegistarVozila, gb)
    if r is not None:
        return r
    bez_nula = gb.lstrip("0") or gb
    for x in db.query(RegistarVozila).all():
        if (x.gb.lstrip("0") or x.gb) == bez_nula:
            return x
    return None


@router.get("/novo/provjera")
def novo_provjera(gb: str, _: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)):
    """Dok se upisuje GB: postoji li već (da se isto vozilo ne upiše dvaput)."""
    r = _postoji_gb(db, cisti_gb(gb)) if cisti_gb(gb) else None
    return {"postoji": r is not None, "gb": r.gb if r else None,
            "opis": " · ".join(x for x in (r.vozilo, r.registracija, r.vrsta) if x) if r else None}


@router.post("/novo", status_code=201)
async def novo_vozilo(podaci: NovoVoziloIn, korisnik: Korisnik = Depends(voditelj_ili_poslovodja),
                      db: Session = Depends(get_db)):
    r = await run_in_threadpool(_novo_vozilo_upis, podaci, korisnik, db)   # baza u niti (#705)
    rez = await flota.dodaj_vozilo(_za_flotu(r, korisnik.ime or korisnik.korisnicko_ime))
    u_floti = bool(rez and rez.get("ok"))
    if u_floti:
        r.flota_ceka = False
        await run_in_threadpool(db.commit)
    return {"gb": r.gb, "u_floti": u_floti}


def _novo_vozilo_upis(podaci: NovoVoziloIn, korisnik: Korisnik, db: Session) -> RegistarVozila:
    gb = (podaci.gb or "").strip()
    if not gb or len(gb.split()) != 1:
        raise HTTPException(status_code=400, detail="Garažni broj je samo broj (npr. 498) — opis upiši u „Vozilo”.")
    if len(gb) > 20:
        raise HTTPException(status_code=400, detail="Garažni broj je predug.")
    staro = _postoji_gb(db, gb)
    if staro is not None:
        raise HTTPException(status_code=409, detail=f"GB {staro.gb} već postoji"
                            + (f" ({staro.vozilo})" if staro.vozilo else "") + ".")
    vrsta = (podaci.vrsta or "").strip().upper() or None
    tip = _tip_iz_vrste(vrsta or "")
    kat = _kategorija_iz_tipa(tip) or ("auto" if tip in ("OSOBNO VOZILO", "KOMBI") else None)
    r = RegistarVozila(
        gb=gb, status=StatusVozila.aktivno, vrsta=vrsta, tip=tip, kategorija=kat,
        vozilo=(podaci.vozilo or "").strip().upper()[:80] or None,
        registracija=(podaci.registracija or "").replace("-", "").replace(" ", "").upper()[:40] or None,
        broj_sasije=(podaci.broj_sasije or "").replace(" ", "").upper()[:40] or None,
        prva_registracija=(podaci.prva_registracija or "").strip()[:10] or None,
        firma=(podaci.firma or "").strip().upper()[:60] or None,
        azurirao_id=korisnik.id, flota_ceka=True,
    )
    db.add(r)
    db.commit()
    _osiguraj_vozila_iz_registra(db)
    return r


async def _posalji_cekajuce_u_flotu(db: Session, flota_gb: set) -> None:
    """Vozila upisana u RN koja Flota još nema → pošalji (ponavlja se dok ne uspije).

    Osim označenih (flota_ceka) šalju se i vozila koja NIKAD nisu došla iz Flote
    (sinkroniziran prazan) — npr. 492–499, 503, 504 upisani u RN 25.11.2026. prije ovog
    obrasca. Vozilo koje je Flota jednom imala pa ga više nema (prodano) se NE vraća."""
    cekaju = await run_in_threadpool(_cekaju_za_flotu, db, flota_gb)
    for r in cekaju[:20]:
        if r.gb in flota_gb:
            r.flota_ceka = False
            continue
        rez = await flota.dodaj_vozilo(_za_flotu(r))
        if rez and rez.get("ok"):
            r.flota_ceka = False
    if cekaju:
        await run_in_threadpool(db.commit)


def _cekaju_za_flotu(db: Session, flota_gb: set) -> list:
    """Vozila iz RN-a koja treba poslati u Flotu (sinkroni upit — zove se u niti)."""
    from sqlalchemy import or_
    return [
        r for r in db.query(RegistarVozila).filter(
            or_(RegistarVozila.flota_ceka.is_(True), RegistarVozila.sinkroniziran.is_(None))).all()
        if r.gb and len(r.gb.split()) == 1 and (r.flota_ceka or (r.gb not in flota_gb
                                                                and (r.gb.lstrip("0") or r.gb) not in flota_gb))
    ]


def je_prikolica(r: RegistarVozila | None) -> bool:
    """Pravo priključno vozilo = prikolica ili šlepa (25.11.2026.: osobna auta, RADIONA,
    UPRAVA i sl. imaju kategoriju 'auto'/'ostalo' i NE smiju na ploče priključnih)."""
    if r is None:
        return False
    if (r.kategorija or "") == "prikolica":
        return True
    oznake = f"{r.vrsta or ''} {r.tip or ''}".upper()
    return any(k in oznake for k in ("ŠLEP", "SLEP", "PRIKOL", "POLUPRIK", "PRIKLJ"))


def _bez_tz(t: datetime) -> datetime:
    """Usporedba vremena iz SQLite (bez zone) i Postgresa (sa zonom) — sve u UTC bez zone."""
    return t.astimezone(timezone.utc).replace(tzinfo=None) if t.tzinfo else t


def _prikolice_za_upisati(db: Session) -> list[RegistarVozila]:
    """Šlepe (prikolice) čiji je nalog nedavno završen, a još nisu dobile ishod:
    nisu označene Spremno(+lokacija) ni Pokvareno. Njih moramo natjerati na upis.

    Prikazuju se SAMO nezadužene šlepe — one koje su po dnevniku prikapčanja
    trenutno prikačene na kamion se preskaču (vuku se, nisu za parking/upis)."""
    zavrseni = (StatusNaloga.gotov, StatusNaloga.zatvoren)
    nalozi = (
        db.query(Nalog).filter(Nalog.status.in_(zavrseni))
        .order_by(Nalog.azuriran.desc()).all()
    )
    prikacene = _prikacene_prikolice(db)
    gbs: list[str] = []
    vidjeno: set = set()
    kraj_naloga: dict = {}
    for n in nalozi:
        gb = str(n.vozilo.gb) if n.vozilo else None
        if gb and gb not in vidjeno:
            vidjeno.add(gb)
            gbs.append(gb)
            kraj_naloga[gb] = n.azuriran
    # Zadnji zapis u dnevniku prikapčanja po prikolici. Ako je NAKON završetka naloga
    # netko upisao parking („Nije spremna" / „Na parkingu", Toni 26.11.2026.), šlepa
    # je upisana — samo nije potvrđeno da je spremna — pa ne smije opet u „Za upisati".
    zadnji_zapis: dict = {}
    for gb_e, t in (db.query(DnevnikPrikapcanja.prikolica_gb, func.max(DnevnikPrikapcanja.vrijeme))
                    .group_by(DnevnikPrikapcanja.prikolica_gb).all()):
        if gb_e and t:
            k = gb_e.lstrip("0") or gb_e
            zadnji_zapis[k] = max(t, zadnji_zapis[k], key=_bez_tz) if k in zadnji_zapis else t
    out = []
    for gb in gbs:
        r = db.get(RegistarVozila, gb) or db.query(RegistarVozila).filter(
            RegistarVozila.gb == (gb.lstrip("0") or gb)).first()
        if not je_prikolica(r):
            continue
        # Preskoči šlepe koje su trenutno zadužene (prikačene) na kamion.
        if r.gb in prikacene or (r.gb.lstrip("0") or r.gb) in prikacene:
            continue
        rijeseno = (r.status == StatusVozila.spremno and (r.lokacija or "").strip()) \
            or r.status in (StatusVozila.pokvareno, StatusVozila.prodano, StatusVozila.u_najmu)
        if not rijeseno and r.status == StatusVozila.nezaduzeno and (r.lokacija or "").strip():
            t = zadnji_zapis.get(r.gb.lstrip("0") or r.gb)
            kraj = kraj_naloga.get(gb)
            rijeseno = bool(t and kraj and _bez_tz(t) >= _bez_tz(kraj))
        if not rijeseno:
            out.append(r)
    return out


def _gotovi_kamioni(db: Session, pozicije: dict) -> list[dict]:
    """Kamioni čiji je nalog gotov/zatvoren, a JOŠ su u krugu radione (nisu otišli).

    Kamioni imaju GPS (Flota OS), pa izlaze s popisa kad napuste krug od
    `spremni_radius_m` (default 5 km). Bez upisanih koordinata radione ili bez
    GPS-a → prikaži ih (pretpostavi da su tu)."""
    zavrseni = (StatusNaloga.gotov, StatusNaloga.zatvoren)
    nalozi = (
        db.query(Nalog).filter(Nalog.status.in_(zavrseni))
        .order_by(Nalog.azuriran.desc()).all()
    )
    ima_radionu = bool(settings.radiona_lat) and bool(settings.radiona_lon)
    radius = settings.spremni_radius_m
    out = []
    vidjeno: set = set()
    for n in nalozi:
        gb = str(n.vozilo.gb) if n.vozilo else None
        if not gb or gb in vidjeno:
            continue
        vidjeno.add(gb)
        r = db.get(RegistarVozila, gb) or db.query(RegistarVozila).filter(
            RegistarVozila.gb == (gb.lstrip("0") or gb)).first()
        if not r or r.kategorija != "kamion" or r.status == StatusVozila.prodano:
            continue
        p = pozicije.get(gb) or pozicije.get(gb.lstrip("0") or gb)
        udalj = None
        if ima_radionu and p and p.get("lat") is not None and p.get("lon") is not None:
            udalj = int(flota.udaljenost_m(p["lat"], p["lon"],
                                           settings.radiona_lat, settings.radiona_lon))
            if udalj > radius:
                continue  # napustio krug radione → više nije „spreman u radioni"
        out.append({
            "gb": gb, "reg": r.registracija, "tip": r.tip,
            "nalog_id": n.id, "broj": n.broj,
            "udaljenost_m": udalj, "ima_gps": bool(p),
            "lat": (p.get("lat") if p else None),
            "lon": (p.get("lon") if p else None),
            "vrijeme": (p.get("vrijeme") if p else None),
        })
    return out


@router.get("/spremne")
async def spremne_slepe(
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)
):
    """Ploča spremnih šlepa: što imamo i gdje.

    - `spremne`: šlepe sa statusom „Spremno", grupirane po parkingu (lokaciji).
    - `za_upisati`: šlepe s nedavno završenim nalogom koje čekaju upis spremnosti+lokacije.
    - `lokacije`: nedavno korišteni parkinzi (za prijedloge pri upisu).
    """
    await _sync_registar(db)
    dio = await run_in_threadpool(_spremne_popis, db)
    # Gotovi kamioni — u krugu radione (GPS). Best-effort dohvat pozicija.
    try:
        pozicije = await flota.dohvati_pozicije()
    except Exception:
        pozicije = None
    if not pozicije:
        pozicije = flota.zadnje_pozicije()
    kamioni = await run_in_threadpool(_gotovi_kamioni, db, pozicije or {})
    return {**dio, "kamioni": kamioni,
            "kamion_radius_km": round(settings.spremni_radius_m / 1000, 1)}


def _spremne_popis(db: Session) -> dict:
    """Sinkroni dio rute /spremne (upiti) — zove se u niti."""
    nalozi = _nalog_po_gb(db)

    def _stavka(r: RegistarVozila) -> dict:
        n = nalozi.get(r.gb) or nalozi.get(r.gb.lstrip("0") or r.gb)
        return {
            "gb": r.gb, "reg": r.registracija, "tip": r.tip,
            "lokacija": r.lokacija, "napomena": r.napomena,
            "spreman_od": r.spreman_od.isoformat() if r.spreman_od else None,
            "nalog_id": n.id if n else None, "broj": n.broj if n else None,
        }

    spremne = (
        db.query(RegistarVozila).filter(RegistarVozila.status == StatusVozila.spremno).all()
    )
    spremne.sort(key=lambda r: ((r.lokacija or "~"), len(r.gb), r.gb))
    grupe: dict = {}
    for r in spremne:
        grupe.setdefault(r.lokacija or "—", []).append(_stavka(r))

    za_upisati = [_stavka(r) for r in _prikolice_za_upisati(db)]

    lokacije = sorted({
        (r.lokacija or "").strip()
        for r in db.query(RegistarVozila).filter(RegistarVozila.lokacija.isnot(None)).all()
        if (r.lokacija or "").strip()
    })
    return {
        "broj_spremnih": len(spremne),
        "grupe": [{"lokacija": k, "slepe": v} for k, v in grupe.items()],
        "za_upisati": za_upisati,
        "lokacije": lokacije,
    }


# --- Priključna vozila — gdje je što (Toni 25.11.2026.) ----------------------
# Jedna ploča umjesto „Slobodna" + „Spremna": svaka prikolica/šlepa ima TOČNO jedno
# stanje, redom važnosti: u radioni (otvoren nalog) → prikačena (dnevnik) → pokvarena
# → spremna → za upisati (nalog gotov, nije upisano) → slobodna → nepoznato.
# „U najmu" (Toni 08.12.2026.): iznajmljena vozila (status u RN registru, sinkroniziran
# s Flotom) NE traže se na parkingu — nisu ni „Za upisati" ni „Ne zna se gdje je";
# prikazuju se u zasebnoj grupi bez gumba. Otvoren nalog (radiona) i dalje ima prednost.
# Prodana (= i odjavljena/rashodovana/neaktivna iz Mobilisisa) se uopće ne prikazuju.
STANJA_PRIKLJUCNIH = ("radiona", "prikacena", "pokvarena", "za_upisati", "spremna",
                      "slobodna", "nepoznato", "u_najmu")


@router.get("/prikljucna")
async def prikljucna_vozila(
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    await _sync_registar(db)
    return await run_in_threadpool(_prikljucna_popis, db)


def _prikljucna_popis(db: Session) -> dict:
    """Sinkroni dio rute /prikljucna (upiti) — zove se u niti."""
    nalozi = _nalog_po_gb(db)
    # Zadnji događaj prikapčanja po prikolici (najnoviji prvi).
    zadnji: dict = {}
    for e in (db.query(DnevnikPrikapcanja)
              .order_by(DnevnikPrikapcanja.vrijeme.desc(), DnevnikPrikapcanja.id.desc()).all()):
        if e.prikolica_gb:
            zadnji.setdefault(e.prikolica_gb, e)
            zadnji.setdefault(e.prikolica_gb.lstrip("0") or e.prikolica_gb, e)
    za_upisati = {r.gb for r in _prikolice_za_upisati(db)}
    svi = db.query(RegistarVozila).all()
    regmap = {r.gb: r for r in svi}

    def _iso(x):
        return x.isoformat() if x else None

    out = []
    for r in svi:
        if not je_prikolica(r) or r.status == StatusVozila.prodano:
            continue
        g0 = r.gb.lstrip("0") or r.gb
        n = nalozi.get(r.gb) or nalozi.get(g0)
        e = zadnji.get(r.gb) or zadnji.get(g0)
        s = {
            "gb": r.gb, "reg": r.registracija, "vrsta": r.vrsta or r.tip, "vozilo": r.vozilo,
            "napomena": r.napomena, "lokacija": r.lokacija,
            "nalog_id": None, "broj": None, "kamion_gb": None, "kamion_reg": None,
            "vozac": None, "od": None,
        }
        if n is not None:
            s.update(stanje="radiona", nalog_id=n.id, broj=n.broj, od=_iso(n.kreiran))
        elif r.status == StatusVozila.u_najmu:
            # Iznajmljeno — ne tražimo ga na parkingu. Ako dnevnik kaže da je prikačeno,
            # pokaži na koji kamion (samo informacija, bez gumba).
            s.update(stanje="u_najmu")
            if e is not None and e.vrsta == VrstaDogadaja.prikaceno:
                rk = regmap.get(e.kamion_gb) if e.kamion_gb else None
                s.update(kamion_gb=e.kamion_gb, kamion_reg=(rk.registracija if rk else None))
        elif e is not None and e.vrsta == VrstaDogadaja.prikaceno:
            rk = regmap.get(e.kamion_gb) if e.kamion_gb else None
            s.update(stanje="prikacena", kamion_gb=e.kamion_gb,
                     kamion_reg=(rk.registracija if rk else None), vozac=e.vozac, od=_iso(e.vrijeme))
        elif r.status == StatusVozila.pokvareno:
            s.update(stanje="pokvarena", od=_iso(r.azuriran))
        elif r.status == StatusVozila.spremno:
            s.update(stanje="spremna", od=_iso(r.spreman_od))
        elif r.gb in za_upisati:
            s.update(stanje="za_upisati")
        elif r.status == StatusVozila.nezaduzeno or (e is not None and e.vrsta == VrstaDogadaja.otkaceno):
            s.update(stanje="slobodna", od=_iso(e.vrijeme) if e is not None else None,
                     lokacija=r.lokacija or (e.lokacija if e is not None else None))
        else:
            s.update(stanje="nepoznato")
        out.append(s)

    def _num(g):
        try:
            return (0, int(g))
        except (TypeError, ValueError):
            return (1, 0)
    out.sort(key=lambda x: (STANJA_PRIKLJUCNIH.index(x["stanje"]), _num(x["gb"]), x["gb"]))
    brojevi = {k: sum(1 for x in out if x["stanje"] == k) for k in STANJA_PRIKLJUCNIH}
    lokacije = sorted({(x.lokacija or "").strip() for x in svi if (x.lokacija or "").strip()})
    return {"stavke": out, "brojevi": brojevi, "ukupno": len(out), "lokacije": lokacije}


def _osiguraj_vozila_iz_registra(db: Session) -> int:
    """Za svako vozilo iz matičnog popisa (RegistarVozila) koje još nema zapis u
    tablici `vozila`, kreiraj ga — da se na svaki registrirani kamion/prikolicu
    mogu pisati radni nalozi. Garažni broj je ključ (neovisno o malim/velikim
    slovima i vodećim nulama). Vraća broj novododanih."""
    postojeci = set()
    for (gb,) in db.query(Vozilo.gb).all():
        if gb:
            postojeci.add(gb.strip().lower())
            postojeci.add(gb.strip().lower().lstrip("0"))
    novo = 0
    for r in db.query(RegistarVozila).all():
        if not r.gb:
            continue
        kljuc = r.gb.strip().lower()
        if kljuc in postojeci or (kljuc.lstrip("0") in postojeci):
            continue
        db.add(Vozilo(gb=r.gb, registracija=r.registracija, marka=r.tip))
        postojeci.add(kljuc)
        postojeci.add(kljuc.lstrip("0"))
        novo += 1
    if novo:
        try:
            db.commit()
        except Exception:
            db.rollback()
            novo = 0
    return novo


@router.get("", response_model=list[VoziloOut])
def popis(_: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    popravi_gb_s_razmakom(db)
    _osiguraj_vozila_iz_registra(db)
    return db.query(Vozilo).filter(Vozilo.aktivan.is_(True)).order_by(Vozilo.gb).all()


@router.post("", response_model=VoziloOut, status_code=201)
def kreiraj(podaci: VoziloCreate, _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)):
    if len((podaci.gb or "").split()) != 1:
        raise HTTPException(status_code=400, detail="Garažni broj je jedna riječ (npr. 498) — opis vozila upiši u Marka/Model")
    podaci.gb = podaci.gb.strip()
    if db.query(Vozilo).filter(Vozilo.gb == podaci.gb).first():
        raise HTTPException(status_code=409, detail="Vozilo s tim GB već postoji")
    v = Vozilo(**podaci.model_dump())
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


def _je_registracija(t: str) -> bool:
    """Grubo prepoznavanje registarske oznake (npr. ZG3495FR, DQB2425):
    bez razmaka/točke, kratka, ima i slova i brojke."""
    return (
        " " not in t and "." not in t
        and 4 <= len(t) <= 9
        and any(c.isdigit() for c in t)
        and any(c.isalpha() for c in t)
    )


@router.post("/uvoz", response_model=VoziloUvozRezultat)
def uvoz(podaci: VoziloUvoz, _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)):
    """Skupni uvoz kamiona iz zalijepljenog popisa.

    Svaki redak počinje garažnim brojem (GB). Ostali stupci (razdvojeni tabom,
    zarezom ili točka-zarezom) prepoznaju se automatski: registracija po obliku
    (npr. ZG1234AB), a ostalo je naziv vozila (marka). Redoslijed stupaca nije
    bitan — može se lijepiti direktno iz Excela (GB, VOZILO, REG OZNAKA).
    Postojeći GB i redak zaglavlja se preskaču.
    """
    postojeci = {v.gb.lower() for v in db.query(Vozilo).all()}
    dodano = 0
    ukupno = 0
    for redak in podaci.tekst.splitlines():
        redak = redak.strip()
        if not redak:
            continue
        dijelovi = [d.strip() for d in re.split(r"[\t,;]", redak)]
        # „498 VOLVO FH64R" (razmak umjesto taba): GB je samo prva riječ, ostalo je opis.
        if dijelovi and len(dijelovi[0].split()) > 1:
            prva, ostatak = dijelovi[0].split(None, 1)
            dijelovi = [prva, ostatak] + dijelovi[1:]
        gb = dijelovi[0] if dijelovi else ""
        if not gb:
            continue
        # Preskoči vjerojatni redak zaglavlja ("GB", "Garažni broj"…)
        if gb.lower() in ("gb", "garažni broj", "garazni broj", "gb kamiona", "gb vozila"):
            continue
        ukupno += 1
        if gb.lower() in postojeci:
            continue
        ostali = [d for d in dijelovi[1:] if d and d != "0"]
        reg = next((d for d in ostali if _je_registracija(d)), None)
        marka = next((d for d in ostali if d != reg and not _je_registracija(d)), None)
        db.add(Vozilo(gb=gb, registracija=reg, marka=marka))
        postojeci.add(gb.lower())
        dodano += 1
    db.commit()
    return VoziloUvozRezultat(dodano=dodano, preskoceno=ukupno - dodano, ukupno=ukupno)


@router.get("/{vozilo_id}", response_model=VoziloOut)
def detalj(vozilo_id: int, _: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    v = db.get(Vozilo, vozilo_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    return v


@router.post("/{vozilo_id}/slika", response_model=VoziloOut)
def postavi_sliku(
    vozilo_id: int,
    slika: UploadFile = File(...),
    _: Korisnik = Depends(samo_voditelj),
    db: Session = Depends(get_db),
):
    v = db.get(Vozilo, vozilo_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    nova = spremi_sliku(slika)
    if v.slika:
        obrisi_sliku(v.slika)  # ukloni staru datoteku
    v.slika = nova
    db.commit()
    db.refresh(v)
    return v


@router.delete("/{vozilo_id}/slika", response_model=VoziloOut)
def obrisi_sliku_vozila(
    vozilo_id: int, _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)
):
    v = db.get(Vozilo, vozilo_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    if v.slika:
        obrisi_sliku(v.slika)
        v.slika = None
        db.commit()
        db.refresh(v)
    return v


@router.patch("/{vozilo_id}", response_model=VoziloOut)
def azuriraj(
    vozilo_id: int,
    podaci: VoziloUpdate,
    _: Korisnik = Depends(samo_voditelj),
    db: Session = Depends(get_db),
):
    v = db.get(Vozilo, vozilo_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    for polje, vrijednost in podaci.model_dump(exclude_unset=True).items():
        setattr(v, polje, vrijednost)
    db.commit()
    db.refresh(v)
    return v


# --- Servisna povijest (uvezena evidencija; voditelj + radnik) ---------------
@router.get("/{vozilo_id}/povijest-rada", response_model=list[PovijestRadaOut])
def povijest_rada(
    vozilo_id: int, _: Korisnik = Depends(voditelj_ili_radnik), db: Session = Depends(get_db)
):
    if not db.get(Vozilo, vozilo_id):
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    return (
        db.query(PovijestRada)
        .filter(PovijestRada.vozilo_id == vozilo_id)
        .order_by(PovijestRada.datum.desc(), PovijestRada.id.desc())
        .all()
    )


# --- Povijest zamjene dijelova (voditelj + radnik) ---------------------------
@router.get("/{vozilo_id}/dijelovi", response_model=list[ZamjenaDijelaOut])
def povijest_dijelova(
    vozilo_id: int, _: Korisnik = Depends(voditelj_ili_radnik), db: Session = Depends(get_db)
):
    if not db.get(Vozilo, vozilo_id):
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    return (
        db.query(ZamjenaDijela)
        .filter(ZamjenaDijela.vozilo_id == vozilo_id)
        .order_by(ZamjenaDijela.datum.desc(), ZamjenaDijela.id.desc())
        .all()
    )


@router.post("/{vozilo_id}/dijelovi", response_model=ZamjenaDijelaOut, status_code=201)
def dodaj_zamjenu(
    vozilo_id: int, podaci: ZamjenaDijelaCreate,
    korisnik: Korisnik = Depends(voditelj_ili_radnik), db: Session = Depends(get_db),
):
    if not db.get(Vozilo, vozilo_id):
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    if not podaci.naziv.strip():
        raise HTTPException(status_code=400, detail="Upišite naziv dijela.")
    if podaci.nalog_id is not None and not db.get(Nalog, podaci.nalog_id):
        raise HTTPException(status_code=404, detail="Nalog ne postoji")
    z = ZamjenaDijela(
        vozilo_id=vozilo_id,
        nalog_id=podaci.nalog_id,
        naziv=podaci.naziv.strip(),
        razlog=(podaci.razlog or "").strip() or None,
        datum=podaci.datum or date.today(),
        kilometraza=podaci.kilometraza,
        promijenio_id=korisnik.id,
    )
    db.add(z)
    db.commit()
    db.refresh(z)
    return z


@router.delete("/{vozilo_id}/dijelovi/{zamjena_id}", status_code=204)
def obrisi_zamjenu(
    vozilo_id: int, zamjena_id: int,
    korisnik: Korisnik = Depends(voditelj_ili_radnik), db: Session = Depends(get_db),
):
    z = db.get(ZamjenaDijela, zamjena_id)
    if not z or z.vozilo_id != vozilo_id:
        raise HTTPException(status_code=404, detail="Zapis ne postoji")
    if korisnik.uloga == Uloga.radnik and z.promijenio_id != korisnik.id:
        raise HTTPException(status_code=403, detail="Možete brisati samo svoje unose")
    db.delete(z)
    db.commit()
