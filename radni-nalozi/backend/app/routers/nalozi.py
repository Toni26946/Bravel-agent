"""Radni nalozi — kreiranje (voditelj), dodjele, statusi, sati, dijelovi, fotografije."""
import re
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, joinedload, object_session, selectinload

from ..auth import trenutni_korisnik, zahtijevaj_uloge
from ..database import get_db
from ..models import (
    Dio,
    Dodjela,
    Fotografija,
    Izdatnica,
    Korisnik,
    Nalog,
    Operacija,
    PovijestRada,
    PovijestStatusa,
    Prijava,
    Prioritet,
    RadniSat,
    RegistarVozila,
    StatusNaloga,
    StatusPrijave,
    StatusVozila,
    TipFotografije,
    Uloga,
    Vozilo,
    Zadatak,
    ZadatakRadnikVrijeme,
)
from ..ai import ai_dostupan, normaliziraj_gb, parsiraj
from .. import flota, sporost
from ..push import obavijesti_korisnika, obavijesti_ulogu
from ..schemas import (
    DioCreate,
    DioOut,
    DodjelaUpdate,
    FotografijaOut,
    ParkingLokacijaUpdate,
    GlasovnaOperacija,
    GlasovniOdgovor,
    GlasovniZadatak,
    GlasovniZahtjev,
    NalogCreate,
    NalogCreateOut,
    NalogListItem,
    NalogOut,
    NalogStatusUpdate,
    NalogUpdate,
    OperacijaCreate,
    OperacijaOut,
    OperacijaUpdate,
    RadniSatCreate,
    RadniSatOut,
    ZadatakDodaj,
    ZadatakMjerac,
    ZadatakOut,
    ZadatakUpdate,
)
from ..storage import spremi_sliku

router = APIRouter(prefix="/nalozi", tags=["nalozi"])

samo_voditelj = zahtijevaj_uloge(Uloga.voditelj)
# Poslovođa: ograničeni voditelj — smije kreirati i uređivati naloge (ne i brisati cijeli nalog).
voditelj_ili_poslovodja = zahtijevaj_uloge(Uloga.voditelj, Uloga.poslovodja)
_UREDNICI = (Uloga.voditelj, Uloga.poslovodja)
# Uloge koje se mogu prijaviti na operacije (rade rukama): SAMO mehaničari (radnik).
# Poslovođe/voditelji dispečiraju, ne rade na nalozima.
_SERVISERI = (Uloga.radnik,)


def je_serviser(k) -> bool:
    """Smije li korisnik raditi na nalogu kao mehaničar: radnik, ILI ne-mehaničar
    kojem je voditelj uključio „radi na nalozima" (npr. skladištar Akshay)."""
    return bool(k) and (k.uloga in _SERVISERI or bool(getattr(k, "radi_na_nalozima", False)))


# --- pomoćne funkcije --------------------------------------------------------
def _sljedeci_broj(db: Session) -> str:
    """Sljedeći broj naloga = najveći postojeći + 1 (otporno na brisanja).

    COUNT bi se ponovio nakon brisanja naloga i izazvao UNIQUE prekršaj.
    """
    godina = datetime.now(timezone.utc).year
    prefiks = f"RN-{godina}-"
    maks = 0
    for (broj,) in db.query(Nalog.broj).filter(Nalog.broj.like(f"{prefiks}%")).all():
        try:
            maks = max(maks, int(broj.rsplit("-", 1)[1]))
        except (ValueError, IndexError):
            continue
    return f"{prefiks}{maks + 1:04d}"


def _zadatak_unos(z) -> tuple[str, int | None]:
    """Normaliziraj stavku zadatka (string ili {opis, zaduzeni_id}) → (opis, zaduzeni_id)."""
    if isinstance(z, str):
        return z.strip(), None
    return (z.opis or "").strip(), z.zaduzeni_id


def _valjani_zaduzeni(db: Session, zad_id: int | None) -> int | None:
    if zad_id is None:
        return None
    r = db.get(Korisnik, zad_id)
    return zad_id if je_serviser(r) else None


# Odvajač za spajanje više opisa u jedan (unutar operacije je samo jedan opis).
_SPOJ = " • "


def _spoji_u_zadatak(
    db: Session, op: Operacija, opisi: list[str], zaduzeni_id: int | None = None
) -> Zadatak | None:
    """Osiguraj da operacija ima točno JEDAN zadatak; nove opise spoji u njegov tekst.

    Ako zadatak već postoji, novi (nepostojeći) opisi se pripoje u isti redak;
    inače se kreira jedan zadatak sa spojenim opisom.
    """
    novi = [o.strip() for o in opisi if o and o.strip()]
    z = op.zadaci[0] if op.zadaci else None
    if z is None:
        if not novi:
            return None
        z = Zadatak(operacija_id=op.id, opis=_SPOJ.join(novi), redoslijed=0)
        db.add(z)
    else:
        postojeci = [d.strip() for d in (z.opis or "").split(_SPOJ) if d.strip()]
        for o in novi:
            if o not in postojeci:
                postojeci.append(o)
        z.opis = _SPOJ.join(postojeci)
    # Dodijeljeni radnik (iz AI/glasovnog unosa) — dodaj u popis radnika zadatka.
    vid = _valjani_zaduzeni(db, zaduzeni_id)
    if vid is not None:
        r = db.get(Korisnik, vid)
        if r and r not in z.radnici:
            z.radnici.append(r)
    return z


def _postavi_radnike(db: Session, z: Zadatak, ids: list[int], dozvoli_start: bool = True) -> None:
    """Postavi popis radnika na zadatku i po potrebi pokreni/zaustavi mjerač.

    Dodjela bar jednog radnika (ako zadatak nije gotov) automatski pokreće
    mjerač; uklanjanje svih radnika zaustavlja mjerenje. Kad je nalog u statusu
    "čeka dijelove" (dozvoli_start=False) mjerač se ne pokreće.
    """
    valjani: list[Korisnik] = []
    for rid in dict.fromkeys(ids):  # ukloni duplikate, zadrži redoslijed
        r = db.get(Korisnik, rid)
        if not je_serviser(r):
            raise HTTPException(status_code=400, detail=f"Korisnik {rid} nije mehaničar")
        valjani.append(r)
    z.radnici = valjani
    if z.gotovo:
        _uskladi_radnicke_mjerace(z)
        return
    if not valjani:
        _zaustavi_mjerac(z)
        return
    # Radnici ovog zadatka odjavljuju se s drugih operacija (jedna operacija po radniku).
    _odjavi_iz_drugih(db, z)
    if not z.zapoceto and dozvoli_start:
        z.zapoceto = datetime.now(timezone.utc)
    _uskladi_radnicke_mjerace(z)
    # Izravna dodjela u nalogu = tim kreće odmah → pokreni sve dodijeljene.
    if z.zapoceto:
        _pokreni_radnicke_mjerace(z, None)


# --- razdvajanje operacija po osovini ----------------------------------------
_ASCII = str.maketrans({"č": "c", "ć": "c", "š": "s", "ž": "z", "đ": "d"})

# Kategorije koje se dijele po osovinama (ključne riječi, bez kvačica, mala slova).
_OSOVINSKE_KLJUCNE = (
    "kocnic", "blatobran", "kotac", "glavcin", "ovjes", "gibnj",
    "diferencijal", "jastuc", "stic", "amortiz", "celjust",
)


def _osovina_iz_teksta(t: str) -> int | None:
    """Prepoznaj broj osovine iz teksta ('prva osovina', '1. osovina', 'druga'…)."""
    s = t.lower().translate(_ASCII)
    if "osovin" not in s:
        return None
    m = re.search(r"(\d)\s*\.?\s*osovin", s)
    if m:
        return int(m.group(1))
    for korijen, n in (("prv", 1), ("predn", 1), ("drug", 2), ("trec", 3), ("cetvrt", 4), ("straznj", 3)):
        if re.search(korijen + r"\w*\s+\w*\s*osovin", s) or re.search(korijen + r"\w*\s+osovin", s):
            return n
    return None


def _baza_osovina(kat: str) -> tuple[str, int | None, bool]:
    """(osnovni naziv bez oznake osovine, broj osovine iz kategorije, dijeli li se po osovini)."""
    s = kat.strip()
    su = s.upper().translate(str.maketrans({"Č": "C", "Ć": "C", "Š": "S", "Ž": "Z", "Đ": "D"})).lower()
    dijeli = any(k in su for k in _OSOVINSKE_KLJUCNE)
    m = re.search(r"(\d)\s*\.?\s*osovina\s*$", su) or re.search(r"\s(\d)\s*$", su)
    cat_ax = int(m.group(1)) if m else None
    baza = re.sub(r"\s*\d\s*\.?\s*OSOVINA\s*$", "", s, flags=re.IGNORECASE).strip()
    baza = re.sub(r"\s+\d\s*$", "", baza).strip()  # "KOČNICE 2" -> "KOČNICE"
    return baza or s, cat_ax, dijeli


def _rasporedi_po_osovini(operacije) -> list[tuple[str, list[tuple[str, int | None]]]]:
    """Preraspodijeli zadatke po osovinama u zasebne operacije 'BAZA N. OSOVINA'.

    Ako zadatak spominje osovinu (ili je kategorija vezana uz osovinu), ide pod
    odgovarajuću osovinsku operaciju; inače ostaje pod izvornom kategorijom.
    """
    grupe: dict[str, list[tuple[str, int | None]]] = {}
    redoslijed: list[str] = []

    def _dodaj(kat: str, opis: str, zid: int | None) -> None:
        if kat not in grupe:
            grupe[kat] = []
            redoslijed.append(kat)
        if opis:
            grupe[kat].append((opis, zid))

    for op in operacije:
        baza, cat_ax, dijeli = _baza_osovina(op.kategorija)
        prazna = True
        for z in op.zadaci:
            opis, zid = _zadatak_unos(z)
            if not opis:
                continue
            prazna = False
            n = _osovina_iz_teksta(opis) if dijeli else None
            n = n or (cat_ax if dijeli else None)
            kat = f"{baza} {n}. OSOVINA" if (dijeli and n) else op.kategorija.strip()
            _dodaj(kat, opis, zid)
        if prazna:  # operacija bez zadataka — zadrži kategoriju
            kat = f"{baza} {cat_ax}. OSOVINA" if (dijeli and cat_ax) else op.kategorija.strip()
            if kat not in grupe:
                grupe[kat] = []
                redoslijed.append(kat)
    return [(k, grupe[k]) for k in redoslijed]


def _planirani_radnici(operacije) -> dict[str, int]:
    """Kategorija (mala slova, nakon razdvajanja po osovini) → radnik odabran kod
    kreiranja naloga (WhatsApp #513)."""
    mapa: dict[str, int] = {}
    for op in operacije:
        rid = getattr(op, "radnik_id", None)
        if not rid:
            continue
        for kat, _z in _rasporedi_po_osovini([op]):
            mapa.setdefault(kat.lower(), rid)
    return mapa


def _dodijeli_planirane(db: Session, zadaci: list[Zadatak], mapa: dict[str, int]) -> None:
    """Dodijeli radnike odabrane kod kreiranja naloga — isto kao dodjela u Planu:
    radnik se samo upiše na operaciju, mjerač NE kreće i ne odjavljuje ga se s
    drugih operacija (kreće tek kad mu se pošalje i on potvrdi)."""
    if not mapa:
        return
    for z in zadaci:
        rid = mapa.get((z.operacija.kategorija or "").lower()) if z.operacija else None
        if not rid:
            continue
        r = db.get(Korisnik, rid)
        if not je_serviser(r):
            raise HTTPException(status_code=400, detail=f"Korisnik {rid} nije mehaničar")
        if r not in z.radnici:
            z.radnici.append(r)
        z.prijedlog_radnik_id = None   # ručno dodijeljen → automatski prijedlog više ne vrijedi


def _je_dodijeljen(db: Session, nalog_id: int, radnik_id: int) -> bool:
    return (
        db.query(Dodjela)
        .filter(Dodjela.nalog_id == nalog_id, Dodjela.radnik_id == radnik_id)
        .first()
        is not None
    )


def _dohvati_ovlasten(db: Session, nalog_id: int, korisnik: Korisnik) -> Nalog:
    nalog = db.get(Nalog, nalog_id)
    if not nalog:
        raise HTTPException(status_code=404, detail="Nalog ne postoji")
    # Voditelj, poslovođa i radnik (mehaničar) rade na svim nalozima; vozač nema pristup.
    if korisnik.uloga in (Uloga.voditelj, Uloga.poslovodja, Uloga.radnik):
        return nalog
    # Ostali (npr. skladištar) samo ako im je modul "/nalozi" izričito dodijeljen.
    if "/nalozi" in (korisnik.moduli or []):
        return nalog
    raise HTTPException(status_code=403, detail="Nemate ovlasti za ovaj nalog")


def _postavi_dodjele(db: Session, nalog: Nalog, radnici_ids: list[int]) -> None:
    trazeni = set(radnici_ids)
    for rid in trazeni:
        r = db.get(Korisnik, rid)
        if not je_serviser(r):
            raise HTTPException(status_code=400, detail=f"Korisnik {rid} nije radnik")
    postojeci = {d.radnik_id: d for d in nalog.dodjele}
    # dodaj nove
    for rid in trazeni - set(postojeci):
        db.add(Dodjela(nalog_id=nalog.id, radnik_id=rid))
    # ukloni maknute
    for rid, d in postojeci.items():
        if rid not in trazeni:
            db.delete(d)


# --- AI glasovni unos --------------------------------------------------------
@router.post("/glasovni-parse", response_model=GlasovniOdgovor)
def glasovni_parse(z: GlasovniZahtjev, _: Korisnik = Depends(voditelj_ili_poslovodja),
                   db: Session = Depends(get_db)):
    if not ai_dostupan():
        raise HTTPException(status_code=503, detail="Glasovni unos nije konfiguriran (nedostaje ANTHROPIC_API_KEY).")
    if not z.tekst.strip():
        raise HTTPException(status_code=400, detail="Nema izgovorenog teksta.")
    try:
        podaci = parsiraj(z.tekst, z.kategorije, z.voditelji, z.vozaci, z.radnici)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"AI nije uspio obraditi govor: {e}")
    operacije = []
    for o in (podaci.get("operacije") or []):
        kat = (o.get("kategorija") or "").strip()
        if not kat:
            continue
        zadaci = []
        for zd in (o.get("zadaci") or []):
            if isinstance(zd, str):
                opis, radnik = zd.strip(), None
            else:
                opis, radnik = (zd.get("opis") or "").strip(), (zd.get("radnik") or None)
            if opis:
                zadaci.append(GlasovniZadatak(opis=opis, radnik=radnik))
        operacije.append(GlasovnaOperacija(kategorija=kat, zadaci=zadaci))
    return GlasovniOdgovor(
        vozilo_gb=normaliziraj_gb(podaci.get("vozilo_gb"), {str(g) for (g,) in db.query(Vozilo.gb).all()}),
        voditelj=podaci.get("voditelj") or None,
        vozac=podaci.get("vozac") or None,
        operacije=operacije,
    )


# --- popis / detalj ----------------------------------------------------------
def nalog_eager():
    """Eager-loading za teške popise (bez N+1): operacije→zadaci→radnici/vremena,
    dodjele→radnik i to-one FK-ovi. KLJUČNO na Postgresu — inače svaki lazy podupit
    ide zasebno preko mreže pa se popis od 200+ naloga vuče sekundama / visi."""
    return (
        joinedload(Nalog.vozilo),
        joinedload(Nalog.vozac),
        joinedload(Nalog.voditelj),
        joinedload(Nalog.kreirao),
        selectinload(Nalog.dodjele).joinedload(Dodjela.radnik),
        selectinload(Nalog.operacije).selectinload(Operacija.zadaci).selectinload(Zadatak.radnici),
        selectinload(Nalog.operacije).selectinload(Operacija.zadaci).selectinload(Zadatak.vremena),
    )


@router.get("", response_model=list[NalogListItem])
def popis(
    status: StatusNaloga | None = Query(default=None),
    korisnik: Korisnik = Depends(trenutni_korisnik),
    db: Session = Depends(get_db),
):
    if korisnik.uloga == Uloga.vozac:
        raise HTTPException(status_code=403, detail="Vozači nemaju pristup nalozima")
    q = db.query(Nalog).options(*nalog_eager())  # voditelj i radnik vide sve naloge
    if status:
        q = q.filter(Nalog.status == status)
    nalozi = q.order_by(Nalog.kreiran.desc()).all()
    # ⚠ upozorenje za spore naloge (#760) — samo za aktivne, ništa se ne mijenja u bazi
    aktivni = [n for n in nalozi if n.status in sporost.AKTIVNI]
    dodatno = sporost.zadnje_aktivnosti(db, [n.id for n in aktivni])
    for n in aktivni:
        r = sporost.procijeni(n, dodatno.get(n.id))
        n.zadnja_aktivnost = r["zadnja_aktivnost"]
        n.sporo = r["sporo"]
    return nalozi


# Statusi u kojima je nalog još "aktivan" (nije završen) — za spajanje.
AKTIVNI_STATUSI = (StatusNaloga.otvoren, StatusNaloga.u_radu, StatusNaloga.ceka_dijelove)
# Novi unos se spaja u postojeći nalog ako je aktivan (otvoren, u radu ili čeka
# dijelove). Gotov/zatvoren → stvara se novi nalog.
SPOJIVI_STATUSI = (StatusNaloga.otvoren, StatusNaloga.u_radu, StatusNaloga.ceka_dijelove)


@router.get("/nadzor", response_model=list[NalogOut])
def nadzor(korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    """Nadzorna ploča — svi aktivni nalozi s operacijama, zadacima i mjeračima."""
    if korisnik.uloga == Uloga.vozac:
        raise HTTPException(status_code=403, detail="Vozači nemaju pristup")
    return (
        db.query(Nalog)
        .options(*nalog_eager())
        .filter(Nalog.status.in_(AKTIVNI_STATUSI))
        .order_by(Nalog.azuriran.desc())
        .all()
    )


@router.get("/izasli")
async def izasli_iz_radione(korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    """Kamioni koji su napustili radionu (GPS), a nalog je još u radu — s nazivom
    lokacije na kojoj se vozilo trenutno nalazi (po GPS-u)."""
    if korisnik.uloga == Uloga.vozac:
        raise HTTPException(status_code=403, detail="Vozači nemaju pristup")
    # u niti — sinkroni upiti u async ruti zaustave cijeli RN (09.12.2026., noćni test)
    redovi = await run_in_threadpool(_izasli_redovi, db)
    out = []
    for r in redovi:
        lok = await flota.lokacija_vozila(r["vozilo"]["gb"] if r["vozilo"] else None)
        out.append({
            **r,
            "lat": lok["lat"], "lon": lok["lon"],
            "udaljenost_m": lok["udaljenost_m"], "mjesto": lok["mjesto"],
        })
    return out


def _izasli_redovi(db: Session) -> list[dict]:
    """Nalozi u radu čije je vozilo izašlo iz radione — bez lokacije (sinkrono, u niti)."""
    nalozi = (
        db.query(Nalog)
        .options(joinedload(Nalog.vozilo), joinedload(Nalog.voditelj), joinedload(Nalog.kreirao))
        .filter(Nalog.status == StatusNaloga.u_radu, Nalog.izvan_radione_javljeno.is_(True))
        .order_by(Nalog.azuriran.desc())
        .all()
    )
    return [{
        "id": n.id,
        "broj": n.broj,
        "vozilo": ({"gb": n.vozilo.gb, "registracija": n.vozilo.registracija} if n.vozilo else None),
        "voditelj": (n.voditelj.ime if n.voditelj else (n.kreirao.ime if n.kreirao else None)),
    } for n in nalozi]


@router.post("/izasli/obavijesti")
def posalji_izasli_obavijest(
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)
):
    """Ručno pošalji push podsjetnik (voditeljima i poslovođama) za kamione koji
    su izašli iz radione, a nalog je još u radu. Koristi se kad treba odmah
    podsjetiti, neovisno o automatskoj GPS obavijesti."""
    izasli = (
        db.query(Nalog)
        .filter(Nalog.status == StatusNaloga.u_radu, Nalog.izvan_radione_javljeno.is_(True))
        .order_by(Nalog.azuriran.desc())
        .all()
    )
    if not izasli:
        return {"poslano": False, "broj": 0}
    gbovi = [n.vozilo.gb for n in izasli if n.vozilo and n.vozilo.gb]
    if len(izasli) == 1:
        n = izasli[0]
        gb = n.vozilo.gb if n.vozilo else "?"
        obavijesti_ulogu(
            db, [Uloga.voditelj, Uloga.poslovodja], "Vozilo izvan radione — nalog nije završen",
            f"{gb}: nalog je još u radu, a vozilo je izvan radione.",
            url=f"/nalozi/{n.id}",
        )
    else:
        popis = ", ".join(gbovi[:8]) + ("…" if len(gbovi) > 8 else "")
        obavijesti_ulogu(
            db, [Uloga.voditelj, Uloga.poslovodja], "Vozila izvan radione — nalozi nisu završeni",
            f"{len(izasli)} vozila izvan radione s otvorenim nalogom: {popis}",
            url="/izasli",
        )
    return {"poslano": True, "broj": len(izasli)}


@router.get("/nezaduzena")
# 🐢 #705 (11.12.2026.): sinkrona baza u async ruti je blokirala cijeli RN → ruta radi u niti.
def nezaduzena_vozila(
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)
):
    """Nezadužena vozila — ona kojima je u matičnom popisu RUČNO postavljen status
    „nezaduzeno" (mjerodavno). Svako je označeno ima li trenutno aktivan nalog u
    radionici (za poveznicu).
    """
    # Priključna vozila = sve osim kamiona (prikolica, šlepa i ostalo vučeno).
    # `!= "kamion"` u SQL-u izostavlja i neklasificirano (NULL), pa kamion ne upada.
    redovi = (
        db.query(RegistarVozila)
        .filter(RegistarVozila.status == StatusVozila.nezaduzeno,
                RegistarVozila.kategorija != "kamion")
        .all()
    )
    redovi.sort(key=lambda r: (len(r.gb), r.gb))
    # aktivni nalozi po garažnom broju (za poveznicu na nalog)
    aktivni = db.query(Nalog).filter(Nalog.status.in_(AKTIVNI_STATUSI)).all()
    nalog_po_gb: dict = {}
    for n in aktivni:
        gb = n.vozilo.gb if n.vozilo else None
        if gb:
            nalog_po_gb.setdefault(str(gb), n)
            nalog_po_gb.setdefault(str(gb).lstrip("0") or str(gb), n)
    stavke = []
    for r in redovi:
        n = nalog_po_gb.get(r.gb) or nalog_po_gb.get(r.gb.lstrip("0") or r.gb)
        stavke.append({
            "gb": r.gb, "tip": r.tip, "reg": r.registracija,
            "napomena": r.napomena,
            "lokacija": r.lokacija,
            "nalog_id": n.id if n else None,
            "broj": n.broj if n else None,
            "status": n.status.value if n else None,
        })
    return {"dostupno": True, "prikolice": stavke}


@router.get("/nezaduzena/dijagnostika")
async def nezaduzena_dijagnostika(
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)
):
    """Zašto je kartica 'Nezadužena' prazna: što Flota OS vraća za svako vozilo u radu."""
    nalozi = (
        db.query(Nalog).filter(Nalog.status.in_(AKTIVNI_STATUSI))
        .order_by(Nalog.azuriran.desc()).all()
    )
    stavke = []
    for n in nalozi:
        gb = n.vozilo.gb if n.vozilo else None
        z = await flota.zaduzenje(gb) if gb else None
        stavke.append({
            "nalog_id": n.id, "broj": n.broj, "gb": gb, "status": n.status.value,
            "zaduzenje": z,
            "nezaduzena_slepa": flota.je_nezaduzena_slepa(z),
        })
    # Sirova proba ruta — točan HTTP status i poruka Flote (401/403/500/timeout).
    probe = {
        "nezaduzene": await flota.probaj_rutu("/api/flota/nezaduzene-prikolice"),
        "zaduzenje": await flota.probaj_rutu(
            "/api/flota/zaduzenje", {"gb": (nalozi[0].vozilo.gb if nalozi and nalozi[0].vozilo else "1")}
        ),
    }
    return {
        "flota_konfigurirano": flota.konfigurirano(),
        "broj_aktivnih": len(nalozi),
        "stavke": stavke,
        "bulk": await flota.nezaduzene_prikolice_raw(),
        "probe": probe,
    }


@router.get("/parkiranje", response_model=list[NalogListItem])
def parkiranje_popis(
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)
):
    """Evidencija parkiranja nezaduženih šlepa: poslana obavijest / otvoreno / riješeno + lokacija."""
    return (
        db.query(Nalog).filter(Nalog.parking_obavijest_poslano.isnot(None))
        .order_by(Nalog.parking_obavijest_poslano.desc()).all()
    )


@router.post("/{nalog_id}/parking/otvoreno", response_model=NalogOut)
def parking_otvoreno(
    nalog_id: int, korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)
):
    """Zabilježi da je voditelj otvorio/primio obavijest o parkiranju (jednom)."""
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    if nalog.parking_obavijest_poslano and not nalog.parking_otvoreno:
        nalog.parking_otvoreno = datetime.now(timezone.utc)
        db.commit()
        db.refresh(nalog)
    return nalog


@router.post("/{nalog_id}/parking", response_model=NalogOut)
def parking_lokacija(
    nalog_id: int, podaci: ParkingLokacijaUpdate,
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    """Voditelj upiše gdje je nezadužena šlepa parkirana → riješeno (prestaju podsjetnici)."""
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    lok = (podaci.lokacija or "").strip()
    if not lok:
        raise HTTPException(status_code=400, detail="Upišite lokaciju parkiranja")
    sada = datetime.now(timezone.utc)
    nalog.parking_lokacija = lok
    nalog.parking_rijeseno = sada
    if not nalog.parking_otvoreno:
        nalog.parking_otvoreno = sada
    db.commit()
    db.refresh(nalog)
    return nalog


def _primijeni_maticni_naziv(db: Session, n: Nalog) -> None:
    """Prikaži naziv/registraciju vozila iz matičnog popisa (RegistarVozila — ono što se
    uređuje na stranici „Vozila") ako postoji; tako nalog pokazuje isto što i Vozila/Plan.
    Mijenja SAMO u memoriji (za serijalizaciju) — endpoint ne radi commit, pa se ne sprema."""
    voz = getattr(n, "vozilo", None)
    gb = (voz.gb if voz else None)
    if not voz or not gb:
        return
    rv = db.get(RegistarVozila, gb) or db.get(RegistarVozila, (gb.lstrip("0") or gb))
    if not rv:
        return
    ime = (rv.vozilo or "").strip()
    reg = (rv.registracija or "").strip()
    if ime:
        voz.marka = ime
        voz.model = None
    if reg:
        voz.registracija = reg


@router.get("/kategorije")
def kategorije_koristene(korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    """Nazivi operacija koje su već korištene na nalozima (WhatsApp #1016).

    Vlastita operacija dodana preko „+ Dodaj …" (npr. GIBNJEVI) inače se u
    pretrazi više ne nudi jer je popis u sučelju fiksan. Ruta MORA biti prije
    `/{nalog_id}`. Samo čita; najčešće korištene prve.
    """
    if korisnik.uloga == Uloga.vozac:
        raise HTTPException(status_code=403, detail="Vozači nemaju pristup nalozima")
    redovi = db.query(Operacija.kategorija).filter(Operacija.kategorija.isnot(None)).all()
    broj: dict[str, int] = {}
    naziv: dict[str, str] = {}
    for (k,) in redovi:
        k = (k or "").strip()
        if not k:
            continue
        kl = k.lower()
        broj[kl] = broj.get(kl, 0) + 1
        naziv.setdefault(kl, k)
    poredak = sorted(broj, key=lambda kl: (-broj[kl], kl))
    return {"kategorije": [naziv[kl] for kl in poredak[:500]]}


@router.get("/{nalog_id}", response_model=NalogOut)
def detalj(nalog_id: int, korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    n = _dohvati_ovlasten(db, nalog_id, korisnik)
    _primijeni_maticni_naziv(db, n)
    return n


@router.get("/{nalog_id}/lokacija")
async def nalog_lokacija(nalog_id: int, korisnik: Korisnik = Depends(trenutni_korisnik),
                         db: Session = Depends(get_db)):
    """Trenutna lokacija vozila ovog naloga po GPS-u: {lat, lon, udaljenost_m, mjesto}.
    `mjesto` je naziv mjesta (reverse-geocode); prazno ako nema svježe pozicije."""
    def _gb():   # baza u niti (#705) — ne blokira ostale zahtjeve
        _dohvati_ovlasten(db, nalog_id, korisnik)   # provjera ovlasti (baci ako nema pristup)
        n = db.get(Nalog, nalog_id)
        return n.vozilo.gb if (n and n.vozilo) else None
    return await flota.lokacija_vozila(await run_in_threadpool(_gb))


def _spoji_operacije(db: Session, nalog: Nalog, operacije) -> list[Zadatak]:
    """Pridodaj operacije/zadatke u postojeći nalog; iste kategorije se spoje.

    Vraća popis dirnutih (dodanih/dopunjenih) zadataka.
    """
    po_kat = {o.kategorija.lower(): o for o in nalog.operacije}
    sljedeci_red = len(nalog.operacije)
    dirnuti: list[Zadatak] = []
    for kat, zadaci in _rasporedi_po_osovini(operacije):
        if not kat:
            continue
        cilj = po_kat.get(kat.lower())
        if cilj is None:
            cilj = Operacija(nalog_id=nalog.id, kategorija=kat, redoslijed=sljedeci_red)
            sljedeci_red += 1
            db.add(cilj)
            db.flush()
            po_kat[kat.lower()] = cilj
        opisi = [opis for (opis, _zid) in zadaci]
        zid = next((zid for (_o, zid) in zadaci if zid is not None), None)
        z = _spoji_u_zadatak(db, cilj, opisi, zid)
        if z is not None:
            dirnuti.append(z)
    return dirnuti


# --- kreiranje (voditelj) ----------------------------------------------------
@router.post("", response_model=NalogCreateOut, status_code=201)
def kreiraj(podaci: NalogCreate, voditelj: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)):
    vozilo = db.get(Vozilo, podaci.vozilo_id)
    if not vozilo:
        raise HTTPException(status_code=404, detail="Vozilo (kamion) ne postoji")

    odabrani_voditelj = db.get(Korisnik, podaci.voditelj_id)
    if not odabrani_voditelj or odabrani_voditelj.uloga != Uloga.voditelj:
        raise HTTPException(status_code=400, detail="Odabrani voditelj nije valjan")

    if podaci.vozac_id is not None:
        vozac = db.get(Korisnik, podaci.vozac_id)
        if not vozac or vozac.uloga != Uloga.vozac:
            raise HTTPException(status_code=400, detail="Odabrani vozač nije valjan")

    prijava = None
    if podaci.prijava_id:
        prijava = db.get(Prijava, podaci.prijava_id)
        if not prijava:
            raise HTTPException(status_code=404, detail="Prijava ne postoji")

    # Ako za isti kamion već postoji aktivan (nezatvoren) nalog — spoji u njega.
    postojeci = (
        db.query(Nalog)
        .filter(Nalog.vozilo_id == vozilo.id, Nalog.status.in_(SPOJIVI_STATUSI))
        .order_by(Nalog.kreiran.desc())
        .first()
    )
    if postojeci:
        stari_status = postojeci.status
        # Tko je već bio na postojećim operacijama (npr. dodijeljen u Planu) — njima
        # dopuna opisa NE smije pokrenuti mjerač (#513).
        prije = {z.id: {r.id for r in z.radnici} for op in postojeci.operacije for z in op.zadaci}
        dirnuti = _spoji_operacije(db, postojeci, podaci.operacije)
        db.flush()
        # Čim se spoji, radnicima NOVO dodijeljenim na (novu) operaciju kreni mjeriti
        # vrijeme — osim ako nalog čeka dijelove.
        if postojeci.status != StatusNaloga.ceka_dijelove:
            for z in dirnuti:
                if z.radnici and not z.gotovo and {r.id for r in z.radnici} != prije.get(z.id, set()):
                    _pokreni_mjerac(db, z)
            if postojeci.status == StatusNaloga.otvoren and any(z.zapoceto for z in dirnuti):
                postojeci.status = StatusNaloga.u_radu
        _dodijeli_planirane(db, dirnuti, _planirani_radnici(podaci.operacije))
        if prijava:
            prijava.status = StatusPrijave.u_obradi
            prijava.nalog_id = postojeci.id
        db.add(PovijestStatusa(
            nalog_id=postojeci.id, stari_status=stari_status.value, novi_status=postojeci.status.value,
            napomena=f"Spojen novi unos ({len(podaci.operacije)} operacija) za kamion {vozilo.gb}",
            promijenio_id=voditelj.id,
        ))
        postojeci.azuriran = datetime.now(timezone.utc)
        db.commit()
        db.refresh(postojeci)
        obavijesti_ulogu(
            db, Uloga.radnik, "Dopuna radnog naloga",
            f"{postojeci.broj}: {vozilo.gb} — dodane operacije", url=f"/nalozi/{postojeci.id}",
        )
        return {"nalog": postojeci, "spojeno": True}

    nalog = Nalog(
        broj=_sljedeci_broj(db),
        vozilo_id=podaci.vozilo_id,
        prijava_id=podaci.prijava_id,
        naslov=(podaci.naslov or "").strip() or vozilo.gb,
        opis=podaci.opis,
        prioritet=podaci.prioritet,
        rok=podaci.rok,
        kreirao_id=voditelj.id,
        voditelj_id=podaci.voditelj_id,
        vozac_id=podaci.vozac_id,
    )
    db.add(nalog)
    db.flush()
    _postavi_dodjele(db, nalog, podaci.radnici_ids)
    # Operacije (kategorije) i zadaci — razdvojeni po osovini gdje se to spominje
    stvoreni: list[Zadatak] = []
    for i, (kat, zadaci) in enumerate(_rasporedi_po_osovini(podaci.operacije)):
        operacija = Operacija(nalog_id=nalog.id, kategorija=kat, redoslijed=i)
        db.add(operacija)
        db.flush()
        opisi = [opis for (opis, _zid) in zadaci]
        zid = next((zid for (_o, zid) in zadaci if zid is not None), None)
        z = _spoji_u_zadatak(db, operacija, opisi, zid)
        if z is not None:
            stvoreni.append(z)
    db.flush()
    # Čim je nalog kreiran, radnicima dodijeljenim na operaciju kreni mjeriti
    # vrijeme (jedan aktivan zadatak po radniku).
    for z in stvoreni:
        if z.radnici and not z.gotovo:
            _pokreni_mjerac(db, z)
    if any(z.zapoceto for z in stvoreni):
        nalog.status = StatusNaloga.u_radu
    _dodijeli_planirane(db, stvoreni, _planirani_radnici(podaci.operacije))
    db.add(PovijestStatusa(
        nalog_id=nalog.id, stari_status=None, novi_status=nalog.status.value,
        napomena="Nalog kreiran", promijenio_id=voditelj.id,
    ))
    if prijava:
        prijava.status = StatusPrijave.u_obradi
        prijava.nalog_id = nalog.id
    db.commit()
    db.refresh(nalog)
    obavijesti_ulogu(
        db, Uloga.radnik, "Novi radni nalog",
        f"{nalog.broj}: {vozilo.gb} — {nalog.naslov}", url=f"/nalozi/{nalog.id}",
    )
    return {"nalog": nalog, "spojeno": False}


# --- uređivanje osnovnih polja (voditelj) ------------------------------------
@router.patch("/{nalog_id}", response_model=NalogOut)
def azuriraj(
    nalog_id: int, podaci: NalogUpdate, _: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)
):
    nalog = db.get(Nalog, nalog_id)
    if not nalog:
        raise HTTPException(status_code=404, detail="Nalog ne postoji")
    for polje, vrijednost in podaci.model_dump(exclude_unset=True).items():
        setattr(nalog, polje, vrijednost)
    db.commit()
    db.refresh(nalog)
    return nalog


@router.delete("/{nalog_id}", status_code=204)
def obrisi_nalog(nalog_id: int, _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)):
    nalog = db.get(Nalog, nalog_id)
    if not nalog:
        raise HTTPException(status_code=404, detail="Nalog ne postoji")
    # Ako je nalog nastao iz prijave kvara, odveži je i vrati na "nova"
    if nalog.prijava_id:
        prijava = db.get(Prijava, nalog.prijava_id)
        if prijava and prijava.nalog_id == nalog.id:
            prijava.nalog_id = None
            prijava.status = StatusPrijave.nova
    db.delete(nalog)  # kaskadno briše operacije, zadatke, sate, dijelove, povijest, dodjele
    db.commit()


# --- dodjele (voditelj) ------------------------------------------------------
@router.put("/{nalog_id}/dodjele", response_model=NalogOut)
def azuriraj_dodjele(
    nalog_id: int, podaci: DodjelaUpdate, _: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db)
):
    nalog = db.get(Nalog, nalog_id)
    if not nalog:
        raise HTTPException(status_code=404, detail="Nalog ne postoji")
    stari = {d.radnik_id for d in nalog.dodjele}
    _postavi_dodjele(db, nalog, podaci.radnici_ids)
    db.commit()
    db.refresh(nalog)
    for rid in set(podaci.radnici_ids) - stari:
        from ..poruke import jezik_od, tekst as poruka_tekst
        obavijesti_korisnika(
            db, rid, poruka_tekst(jezik_od(db.get(Korisnik, rid)), "push_dodijeljen_nalog"),
            f"{nalog.broj}: {nalog.naslov}", url=f"/nalozi/{nalog.id}",
        )
    return nalog


def _obrisi_povijest_naloga(db: Session, nalog_id: int) -> None:
    db.query(PovijestRada).filter(PovijestRada.nalog_id == nalog_id).delete()


def _upisi_nalog_u_povijest(db: Session, nalog: Nalog, sve: bool = False) -> None:
    """Prepiši zadatke naloga u servisnu povijest vozila.

    Idempotentno: prvo makne ranije zapise ovog naloga, pa upiše aktualne.
    Svaki zadatak → jedan zapis (datum, radnik, operacija=kategorija, opis, minute).

    Bilježe se SAMO gotove operacije (z.gotovo) — tako se svaki dovršeni posao
    evidentira čim je označen gotovim, neovisno o statusu cijelog naloga.
    Uz `sve=True` (npr. ručno označen 'gotov'/'zatvoren') bilježe se svi zadaci.
    """
    _obrisi_povijest_naloga(db, nalog.id)
    sada = datetime.now(timezone.utc)
    for op in nalog.operacije:
        for z in op.zadaci:
            if not sve and not z.gotovo:
                continue
            opis = (z.opis or "").strip()
            if not opis:
                continue
            dat = z.zavrseno or sada
            if dat.tzinfo is None:
                dat = dat.replace(tzinfo=timezone.utc)
            imena = ", ".join(r.ime for r in z.radnici) or (z.zaduzeni.ime if z.zaduzeni else None)
            db.add(PovijestRada(
                vozilo_id=nalog.vozilo_id,
                nalog_id=nalog.id,
                datum=dat.date(),
                radnik=(imena or None),
                operacija=op.kategorija or None,
                opis=opis,
                minute=(int((z.utroseno_sek or 0) / 60) or None),
                izvor="nalog",
            ))


def _sync_povijest(db: Session, nalog: Nalog) -> None:
    """Uskladi servisnu povijest s trenutnim stanjem zadataka.

    Povijest uvijek odražava gotove operacije; kad je nalog gotov/zatvoren
    upisuju se svi zadaci (npr. ručno zaključivanje bez pojedinačnog gotovo).
    """
    sve = nalog.status in (StatusNaloga.gotov, StatusNaloga.zatvoren)
    _upisi_nalog_u_povijest(db, nalog, sve=sve)


def _auto_status_naloga(db: Session, nalog: Nalog, korisnik: Korisnik) -> None:
    """Automatski uskladi status naloga prema stanju zadataka.

    - čim mehaničar krene raditi (pokrenut mjerač / započet ili gotov zadatak)
      nalog prelazi u 'u_radu';
    - kad su SVI zadaci označeni gotovima → nalog prelazi u 'gotov'
      (i upisuje se u servisnu povijest vozila).

    Ne dira ručno 'zatvoren' (konačno zatvoren) niti automatski gasi
    'ceka_dijelove' dok se ne dovrši; završetak svih zadataka ima prednost.
    """
    zadaci = [z for op in nalog.operacije for z in op.zadaci]
    if not zadaci:
        return
    if nalog.status == StatusNaloga.zatvoren:
        return  # ručno zatvoren — ne diramo automatski

    svi_gotovi = all(z.gotovo for z in zadaci)
    aktivnost = any(z.zapoceto or z.gotovo or (z.utroseno_sek or 0) for z in zadaci)

    if svi_gotovi:
        novi = StatusNaloga.gotov
    elif aktivnost and nalog.status not in (StatusNaloga.u_radu, StatusNaloga.ceka_dijelove):
        novi = StatusNaloga.u_radu
    else:
        novi = nalog.status

    if novi != nalog.status:
        stari = nalog.status
        nalog.status = novi
        nalog.zatvoren = datetime.now(timezone.utc) if novi == StatusNaloga.gotov else None
        nalog.azuriran = datetime.now(timezone.utc)
        db.add(PovijestStatusa(
            nalog_id=nalog.id, stari_status=stari.value, novi_status=novi.value,
            napomena="Automatski status prema stanju zadataka", promijenio_id=korisnik.id,
        ))
        if korisnik.uloga == Uloga.radnik and novi == StatusNaloga.gotov:
            obavijesti_ulogu(
                db, Uloga.voditelj, "Nalog završen",
                f"{nalog.broj} — svi zadaci gotovi", url=f"/nalozi/{nalog.id}",
            )

    # Uvijek uskladi servisnu povijest s trenutno gotovim operacijama —
    # dovršena operacija se evidentira i kad cijeli nalog još nije 'gotov'.
    _sync_povijest(db, nalog)


# --- promjena statusa (voditelj ili dodijeljeni radnik) ----------------------
@router.patch("/{nalog_id}/status", response_model=NalogOut)
def promijeni_status(
    nalog_id: int, podaci: NalogStatusUpdate,
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    stari = nalog.status
    if stari == podaci.status:
        return nalog
    if podaci.status == StatusNaloga.zatvoren:
        # Test kočnica bez vozila (Cartec) koji bi mogao biti ovog naloga → prvo ga veži.
        from .cartec import blokira_zatvaranje
        t = blokira_zatvaranje(db, nalog.id)
        if t is not None:
            raise HTTPException(
                status_code=409,
                detail="Nalog se ne može zatvoriti: test kočnica nije razvrstan — "
                       "otvori „Testovi kočnica” i odaberi vozilo.")
    nalog.status = podaci.status
    if podaci.status in (StatusNaloga.gotov, StatusNaloga.zatvoren):
        nalog.zatvoren = datetime.now(timezone.utc)
    else:
        nalog.zatvoren = None
    # Servisna povijest vozila: uskladi s trenutnim stanjem (gotove operacije
    # ostaju evidentirane i nakon ponovnog otvaranja; 'gotov'/'zatvoren' upiše sve).
    _sync_povijest(db, nalog)
    # "Čeka dijelove": pauziraj sve mjerače (vrijeme radnika staje).
    if podaci.status == StatusNaloga.ceka_dijelove:
        for op in nalog.operacije:
            for z in op.zadaci:
                _zaustavi_mjerac(z)
    # Povratak iz "čeka dijelove" u "u radu": nastavi mjerenje za zadatke s
    # dodijeljenim radnicima koji još nisu gotovi.
    elif stari == StatusNaloga.ceka_dijelove and podaci.status == StatusNaloga.u_radu:
        for op in nalog.operacije:
            for z in op.zadaci:
                if z.radnici and not z.gotovo and not z.zapoceto:
                    z.zapoceto = datetime.now(timezone.utc)
    db.add(PovijestStatusa(
        nalog_id=nalog.id, stari_status=stari.value, novi_status=podaci.status.value,
        napomena=podaci.napomena, promijenio_id=korisnik.id,
    ))
    db.commit()
    db.refresh(nalog)
    # Obavijesti voditelje kad radnik završi
    if korisnik.uloga == Uloga.radnik and podaci.status == StatusNaloga.gotov:
        obavijesti_ulogu(
            db, Uloga.voditelj, "Nalog završen",
            f"{nalog.broj} — {korisnik.ime} označio gotovo", url=f"/nalozi/{nalog.id}",
        )
    return nalog


# --- radni sati --------------------------------------------------------------
@router.post("/{nalog_id}/sati", response_model=RadniSatOut, status_code=201)
def dodaj_sate(
    nalog_id: int, podaci: RadniSatCreate,
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    rs = RadniSat(
        nalog_id=nalog_id, radnik_id=korisnik.id, opis=podaci.opis,
        sati=podaci.sati, datum=podaci.datum or date.today(),
    )
    db.add(rs)
    db.commit()
    db.refresh(rs)
    return rs


@router.delete("/{nalog_id}/sati/{sat_id}", status_code=204)
def obrisi_sat(
    nalog_id: int, sat_id: int,
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    rs = db.get(RadniSat, sat_id)
    if not rs or rs.nalog_id != nalog_id:
        raise HTTPException(status_code=404, detail="Zapis ne postoji")
    if korisnik.uloga == Uloga.radnik and rs.radnik_id != korisnik.id:
        raise HTTPException(status_code=403, detail="Možete brisati samo svoje unose")
    db.delete(rs)
    db.commit()


# --- dijelovi ----------------------------------------------------------------
@router.post("/{nalog_id}/dijelovi", response_model=DioOut, status_code=201)
def dodaj_dio(
    nalog_id: int, podaci: DioCreate,
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    d = Dio(nalog_id=nalog_id, **podaci.model_dump())
    db.add(d)
    db.commit()
    db.refresh(d)
    return d


@router.delete("/{nalog_id}/dijelovi/{dio_id}", status_code=204)
def obrisi_dio(
    nalog_id: int, dio_id: int,
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    d = db.get(Dio, dio_id)
    if not d or d.nalog_id != nalog_id:
        raise HTTPException(status_code=404, detail="Dio ne postoji")
    db.delete(d)
    db.commit()


# --- fotografije -------------------------------------------------------------
@router.post("/{nalog_id}/fotografije", response_model=FotografijaOut, status_code=201)
def dodaj_foto(
    nalog_id: int,
    tip: TipFotografije = Form(TipFotografije.ostalo),
    opis: str | None = Form(None),
    slika: UploadFile = File(...),
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    putanja = spremi_sliku(slika)
    opis = (opis or "").strip()[:300] or None
    f = Fotografija(nalog_id=nalog_id, putanja=putanja, tip=tip, opis=opis, postavio_id=korisnik.id)
    db.add(f)
    db.commit()
    db.refresh(f)
    return f


@router.delete("/{nalog_id}/fotografije/{foto_id}", status_code=204)
def obrisi_foto(
    nalog_id: int, foto_id: int,
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    """Makni sliku vozila s naloga — onaj tko ju je slikao, voditelj ili poslovođa (#757)."""
    _dohvati_ovlasten(db, nalog_id, korisnik)
    f = db.get(Fotografija, foto_id)
    if not f or f.nalog_id != nalog_id:
        raise HTTPException(status_code=404, detail="Fotografija ne postoji")
    if f.postavio_id != korisnik.id and korisnik.uloga not in (Uloga.voditelj, Uloga.poslovodja):
        raise HTTPException(status_code=403, detail="Sliku može maknuti samo onaj tko ju je slikao ili voditelj")
    db.delete(f)
    db.commit()


# --- operacije (kategorije) --------------------------------------------------
@router.post("/{nalog_id}/operacije", response_model=OperacijaOut, status_code=201)
def dodaj_operaciju(
    nalog_id: int, podaci: OperacijaCreate,
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    redoslijed = len(nalog.operacije)
    op = Operacija(nalog_id=nalog_id, kategorija=podaci.kategorija.strip(), redoslijed=redoslijed)
    db.add(op)
    db.flush()
    opisi, zid = [], None
    for z in podaci.zadaci:
        opis, zad_id = _zadatak_unos(z)
        if opis:
            opisi.append(opis)
        if zad_id is not None and zid is None:
            zid = zad_id
    _spoji_u_zadatak(db, op, opisi, zid)  # unutar operacije samo jedan (spojeni) opis
    db.commit()
    db.refresh(op)
    return op


@router.patch("/{nalog_id}/operacije/{op_id}", response_model=OperacijaOut)
def azuriraj_operaciju(
    nalog_id: int, op_id: int, podaci: OperacijaUpdate,
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    """Preimenuj operaciju (kategoriju). Voditelj/poslovođa."""
    _dohvati_ovlasten(db, nalog_id, korisnik)
    op = db.get(Operacija, op_id)
    if not op or op.nalog_id != nalog_id:
        raise HTTPException(status_code=404, detail="Operacija ne postoji")
    if podaci.kategorija is not None:
        naziv = podaci.kategorija.strip()
        if not naziv:
            raise HTTPException(status_code=400, detail="Naziv operacije ne može biti prazan")
        op.kategorija = naziv
    db.commit()
    db.refresh(op)
    return op


@router.delete("/{nalog_id}/operacije/{op_id}", status_code=204)
def obrisi_operaciju(
    nalog_id: int, op_id: int,
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    op = db.get(Operacija, op_id)
    if not op or op.nalog_id != nalog_id:
        raise HTTPException(status_code=404, detail="Operacija ne postoji")
    db.delete(op)
    db.commit()


# --- zadaci ------------------------------------------------------------------
def _dohvati_zadatak(db: Session, nalog_id: int, zadatak_id: int) -> Zadatak:
    z = db.get(Zadatak, zadatak_id)
    if not z or z.operacija.nalog_id != nalog_id:
        raise HTTPException(status_code=404, detail="Zadatak ne postoji")
    return z


def _provjeri_radnik(db: Session, rid: int) -> None:
    r = db.get(Korisnik, rid)
    if not je_serviser(r):
        raise HTTPException(status_code=400, detail="Zaduženi nije valjan mehaničar")


def _aware(dt: datetime) -> datetime:
    """Osiguraj vremensku zonu (SQLite vraća naivne datume — tretiraj kao UTC)."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _uskladi_radnicke_mjerace(z: Zadatak) -> None:
    """Uskladi (ZAUSTAVI/RECONCILE) per-radnik mjerače sa stanjem zadatka: osigura
    zapis za svakog dodijeljenog radnika i zaustavi mjerač onome tko je otišao ili
    kad se zadatak zaustavi/završi. NE pokreće mjerač sam — pokretanje je izričito
    (po radniku) preko `_pokreni_radnicke_mjerace`, da pokretanje JEDNOG radnika ne
    pokrene i ostale (svaki stisne svoj „Počinjem")."""
    sess = object_session(z)
    if sess is None:
        return
    if z.id is None:
        sess.flush()  # treba nam id zadatka za vezane zapise
    sad = datetime.now(timezone.utc)
    radi = bool(z.zapoceto) and not z.gotovo
    aktivni = {r.id for r in z.radnici}
    zapisi = {zr.radnik_id: zr for zr in z.vremena}

    def _stani(zr):
        if zr.zapoceto:
            zr.utroseno_sek = int(zr.utroseno_sek or 0) + max(
                0, int((sad - _aware(zr.zapoceto)).total_seconds()))
            zr.zapoceto = None

    for rid in aktivni:
        zr = zapisi.get(rid)
        if zr is None:
            zr = ZadatakRadnikVrijeme(radnik_id=rid)
            z.vremena.append(zr)   # back_populates postavi zadatak_id
            zapisi[rid] = zr
        if not radi:
            _stani(zr)              # zadatak stao/gotov → zaustavi i radnika
        # NE pokrećemo automatski: radnik kreće tek kad SAM stisne Počinjem.
    # radnici koji više nisu dodijeljeni → zaustavi (povijest ostaje)
    for rid, zr in zapisi.items():
        if rid not in aktivni:
            _stani(zr)


def _pokreni_radnicke_mjerace(z: Zadatak, rids=None) -> None:
    """Pokreni per-radnik mjerač za zadane radnike (ili SVE dodijeljene ako rids=None).
    Zadatak mora već teći (z.zapoceto). Ostale radnike ne dira."""
    if z.gotovo or not z.zapoceto:
        return
    sad = datetime.now(timezone.utc)
    zapisi = {zr.radnik_id: zr for zr in z.vremena}
    aktivni = {r.id for r in z.radnici}
    cilj = aktivni if rids is None else (set(rids) & aktivni)
    for rid in cilj:
        zr = zapisi.get(rid)
        if zr is None:
            zr = ZadatakRadnikVrijeme(radnik_id=rid)
            z.vremena.append(zr)
            zapisi[rid] = zr
        if not zr.zapoceto:
            zr.zapoceto = sad


def zaustavi_samo_radnike(z: Zadatak, rids) -> None:
    """Zaustavi mjerač SAMO zadanim radnicima na zadatku (čuva vrijeme). Ako nakon toga
    nikome od dodijeljenih mjerač više ne teče, zaustavi i cijeli zadatak. Kolegi koji
    i dalje radi mjerač NE staje (Ankudy + Antony, GB 499, 08.12.2026.: Antony krenuo
    drugi posao → Ankudyju je stao mjerač, plan „Čeka potvrdu", a on je i dalje radio)."""
    rids = set(rids)
    sad = datetime.now(timezone.utc)
    for zr in z.vremena:
        if zr.radnik_id in rids and zr.zapoceto:
            zr.utroseno_sek = int(zr.utroseno_sek or 0) + max(
                0, int((sad - _aware(zr.zapoceto)).total_seconds()))
            zr.zapoceto = None
    aktivni = {r.id for r in z.radnici}
    if not any(zr.zapoceto and zr.radnik_id in aktivni for zr in z.vremena):
        _zaustavi_mjerac(z)


def _zaustavi_mjerac(z: Zadatak) -> None:
    """Ako mjerač radi, pribroji proteklo vrijeme i zaustavi ga (+ po radniku)."""
    if z.zapoceto:
        proteklo = (datetime.now(timezone.utc) - _aware(z.zapoceto)).total_seconds()
        z.utroseno_sek = int(z.utroseno_sek or 0) + max(0, int(proteklo))
        z.zapoceto = None
    _uskladi_radnicke_mjerace(z)


def _zavrsi_radnika(z: Zadatak, rid: int) -> None:
    """Označi JEDNOG radnika gotovim na zadatku: zaustavi njegov mjerač (čuva vrijeme)
    i upiši da je svoj dio završio. Ne dira ostale radnike."""
    sad = datetime.now(timezone.utc)
    zr = next((v for v in z.vremena if v.radnik_id == rid), None)
    if zr is None:
        zr = ZadatakRadnikVrijeme(radnik_id=rid)
        z.vremena.append(zr)
    if zr.zapoceto:
        zr.utroseno_sek = int(zr.utroseno_sek or 0) + max(
            0, int((sad - _aware(zr.zapoceto)).total_seconds()))
        zr.zapoceto = None
    zr.gotovo = True


def _svi_radnici_gotovi(z: Zadatak) -> bool:
    """Jesu li SVI dodijeljeni radnici označili svoj dio gotovim (za operaciju s 2+ radnika).
    Broje se samo mehaničari — voditelj (vanjski servis) nema gumb Gotovo pa ne blokira."""
    aktivni = [r.id for r in z.radnici if je_serviser(r)]
    if not aktivni:
        return True
    zapisi = {v.radnik_id: v for v in z.vremena}
    return all(zapisi.get(rid) is not None and zapisi[rid].gotovo for rid in aktivni)


def dio_zavrsen(z: Zadatak, rid: int) -> bool:
    """Je li radnik SVOJ dio operacije već završio pa čeka KOLEGU (operacija s 2+ radnika)?
    Samo tada se zadatak skriva iz njegovog reda. Ako nijedan drugi dodijeljeni mehaničar
    više nije u poslu (kolega maknut, zadatak premješten/vraćen njemu), oznaka „gotov"
    je zastarjela — zadatak je opet njegov i mora mu doći kao sljedeći (Baček, 08.12.2026.:
    u Radnicima dodijeljeno, a nakon Gotovo stranica „nema više zadataka" / „Doviđenja")."""
    zr = next((v for v in z.vremena if v.radnik_id == rid), None)
    if zr is None or not zr.gotovo:
        return False
    zapisi = {v.radnik_id: v for v in z.vremena}
    drugi = [r.id for r in z.radnici if r.id != rid and je_serviser(r)]
    return any(not (zapisi.get(x) is not None and zapisi[x].gotovo) for x in drugi)


def _ponisti_gotovo_radnika(z: Zadatak) -> None:
    """Pri ponovnom otvaranju zadatka — makni oznaku 'gotovo' sa svih radnika."""
    for zr in z.vremena:
        zr.gotovo = False


def _zatvori_kao_nije_gotovo(z: Zadatak) -> None:
    """Zatvori zadatak kao NEDOVRŠEN: zaustavi mjerač (čuva utrošeno vrijeme) i
    makni oznake čekanja/prekida — zadatak ostaje u pauzi (NIJE gotov)."""
    _zaustavi_mjerac(z)
    z.ceka_potvrdu = False
    z.razlog_prekida = None
    z.prekid_vrijeme = None


def servis_odradjen(db: Session, z: Zadatak) -> None:
    """Kad se SERVIS operacija ZAVRŠI → upiši datum (i trenutni km) kao zadnji servis
    vozila, da brojač do idućeg servisa krene ispočetka. Tiho ako nije servis/nema vozila."""
    op = getattr(z, "operacija", None)
    if op is None or (op.kategorija or "").upper() != "SERVIS":
        return
    nalog = getattr(op, "nalog", None)
    gb = (nalog.vozilo.gb if (nalog and nalog.vozilo) else None)
    if not gb:
        return
    from ..models import RegistarVozila
    r = db.get(RegistarVozila, gb) or db.get(RegistarVozila, (gb.lstrip("0") or gb))
    if r is None:
        return
    r.servis_zadnji = date.today()
    if r.km_trenutni is not None:
        r.servis_km = r.km_trenutni   # km na servisu = trenutni → km-brojač ispočetka


def _odjavi_iz_drugih(db: Session, z: Zadatak) -> None:
    """Radnici ovog zadatka se odjavljuju sa svih DRUGIH zadataka (jedan radnik
    radi istovremeno na samo jednoj operaciji). Ako zadatak ostane bez ijednog
    radnika, mjerač mu se zaustavlja."""
    rids = {r.id for r in z.radnici}
    if not rids:
        return
    # NAPOMENA: bez SQL `DISTINCT` — Zadatak ima JSON stupac (dijelovi_foto), a Postgres
    # ne zna usporediti `json` tip pa `SELECT DISTINCT *` puca. Join preko radnika može
    # vratiti isti zadatak više puta (više dodijeljenih radnika) → dedupliciramo po id-u.
    rows = (
        db.query(Zadatak)
        .join(Zadatak.radnici)
        .filter(Korisnik.id.in_(rids), Zadatak.id != z.id)
        .all()
    )
    drugi = list({d.id: d for d in rows}.values())
    for d in drugi:
        if d.gotovo:
            continue
        d.radnici = [r for r in d.radnici if r.id not in rids]
        if not d.radnici:
            _zaustavi_mjerac(d)          # zaustavi zadatak (reconcilea i radnike)
        else:
            _uskladi_radnicke_mjerace(d)  # zadatak i dalje radi — zaustavi samo otišle radnike


def _zaustavi_druge_mjerace(db: Session, z: Zadatak, samo_rids=None) -> None:
    """Zaustavi SAMO pokrenute mjerače radnika ovog zadatka na DRUGIM zadacima,
    ali IM ZADRŽI dodjelu (red čekanja ostaje). Radnik fizički radi jedno, no
    zadaci koji ga čekaju ostaju dodijeljeni (dispečerov red).
    `samo_rids` → samo ti radnici (onaj tko je stisnuo Počinjem), ne i kolege."""
    rids = {r.id for r in z.radnici}
    if samo_rids is not None:
        rids &= set(samo_rids)
    if not rids:
        return
    # Bez SQL `DISTINCT` (Postgres ne zna usporediti JSON stupac dijelovi_foto) →
    # dedupliciramo po id-u u Pythonu.
    rows = (
        db.query(Zadatak)
        .join(Zadatak.radnici)
        .filter(Korisnik.id.in_(rids), Zadatak.id != z.id,
                Zadatak.gotovo.is_(False), Zadatak.zapoceto.isnot(None))
        .all()
    )
    drugi = list({d.id: d for d in rows}.values())
    for d in drugi:
        # Zaustavi samo NJIHOVE mjerače (zadrži dodjelu); kolega koji na tom zadatku
        # i dalje radi nastavlja — cijeli zadatak staje tek kad nikome ne teče.
        zaustavi_samo_radnike(d, rids)


def _pokreni_mjerac(db: Session, z: Zadatak, odjavi_druge: bool = True,
                    radnik_id: int | None = None) -> None:
    """Pokreni mjerač zadatka. `odjavi_druge=True` (zadano, obična radiona) radnike
    odjavi s drugih zadataka; `False` (dispečerov red) im zadrži dodjelu, samo
    zaustavi njihove druge pokrenute mjerače.

    `radnik_id` → pokreni mjerač SAMO tom radniku (ostali čekaju da svaki sam stisne
    Počinjem). `None` → pokreni sve dodijeljene (npr. nastavak tima iz naloga)."""
    if z.gotovo:
        return
    if not z.zapoceto:
        if odjavi_druge:
            _odjavi_iz_drugih(db, z)
        else:
            _zaustavi_druge_mjerace(db, z, None if radnik_id is None else [radnik_id])
        z.zapoceto = datetime.now(timezone.utc)
    elif radnik_id is not None and not odjavi_druge:
        # Pridružuje se kolegi na zadatku koji već teče → i njemu stanu drugi mjerači.
        _zaustavi_druge_mjerace(db, z, [radnik_id])
    _uskladi_radnicke_mjerace(z)   # osigura zapise + reconcilea (bez auto-starta)
    _pokreni_radnicke_mjerace(z, None if radnik_id is None else [radnik_id])


@router.post("/{nalog_id}/operacije/{op_id}/zadaci", response_model=ZadatakOut, status_code=201)
def dodaj_zadatak(
    nalog_id: int, op_id: int, podaci: ZadatakDodaj,
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    op = db.get(Operacija, op_id)
    if not op or op.nalog_id != nalog_id:
        raise HTTPException(status_code=404, detail="Operacija ne postoji")
    if podaci.zaduzeni_id is not None:
        _provjeri_radnik(db, podaci.zaduzeni_id)
    # Unutar operacije je samo jedan opis — novi se pripoji postojećem.
    z = _spoji_u_zadatak(db, op, [podaci.opis], podaci.zaduzeni_id)
    db.commit()
    db.refresh(z)
    return z


@router.patch("/{nalog_id}/zadaci/{zadatak_id}", response_model=ZadatakOut)
def azuriraj_zadatak(
    nalog_id: int, zadatak_id: int, podaci: ZadatakUpdate,
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    z = _dohvati_zadatak(db, nalog_id, zadatak_id)
    if podaci.opis is not None:
        z.opis = podaci.opis.strip()
    if podaci.gotovo is not None and podaci.gotovo != z.gotovo:
        z.gotovo = podaci.gotovo
        if podaci.gotovo:
            _zaustavi_mjerac(z)  # zaustavi mjerenje i zabilježi vrijeme završetka
            z.zavrseno = datetime.now(timezone.utc)
            z.zavrsio_id = korisnik.id   # tko je kliknuo gotovo
            for zr in z.vremena:          # voditelj zatvara cijelu operaciju → svi radnici gotovi
                zr.gotovo = True
            servis_odradjen(db, z)   # servis gotov → upiši zadnji servis vozila
        else:
            z.zavrseno = None   # ponovno otvoren — makni oznaku završetka
            z.zavrsio_id = None
            _ponisti_gotovo_radnika(z)   # više nitko nije „gotov" na njemu
            # Ako operacija ima dodijeljene radnike, nastavi mjerenje s njima
            # (osim ako nalog čeka dijelove) — da se ista operacija lako nastavi.
            if z.radnici and nalog.status != StatusNaloga.ceka_dijelove:
                _pokreni_mjerac(db, z)
    # Dodjela radnika — više radnika po zadatku (voditelj ili poslovođa).
    dozvoli_start = nalog.status != StatusNaloga.ceka_dijelove
    if "radnici_ids" in podaci.model_fields_set:
        if korisnik.uloga not in _UREDNICI:
            raise HTTPException(status_code=403, detail="Samo voditelj/poslovođa može dodjeljivati radnike na zadatke")
        _postavi_radnike(db, z, podaci.radnici_ids or [], dozvoli_start)
    elif "zaduzeni_id" in podaci.model_fields_set:  # kompatibilnost sa starim klijentom
        if korisnik.uloga not in _UREDNICI:
            raise HTTPException(status_code=403, detail="Samo voditelj/poslovođa može dodjeljivati radnike na zadatke")
        ids = [podaci.zaduzeni_id] if podaci.zaduzeni_id is not None else []
        _postavi_radnike(db, z, ids, dozvoli_start)
    db.flush()
    _auto_status_naloga(db, nalog, korisnik)
    db.commit()
    db.refresh(z)
    return z


@router.post("/{nalog_id}/zadaci/{zadatak_id}/mjerac", response_model=ZadatakOut)
def mjerac_zadatka(
    nalog_id: int, zadatak_id: int, podaci: ZadatakMjerac,
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    """Pokreni ('start') ili zaustavi/pauziraj ('stop') mjerač vremena za zadatak."""
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    z = _dohvati_zadatak(db, nalog_id, zadatak_id)
    if podaci.akcija == "start":
        # Prijava (početak rada) ide ISKLJUČIVO preko WhatsApp poveznice (dispečer) —
        # pokretanje mehaničara preko naloga je onemogućeno.
        raise HTTPException(status_code=403,
                            detail="Prijava (početak rada) ide isključivo preko WhatsApp poveznice.")
    elif podaci.akcija == "stop":
        _zaustavi_mjerac(z)
    else:
        raise HTTPException(status_code=400, detail="Nepoznata akcija (start/stop).")
    db.flush()
    _auto_status_naloga(db, nalog, korisnik)
    db.commit()
    db.refresh(z)
    return z


@router.post("/{nalog_id}/zadaci/{zadatak_id}/odjava", response_model=ZadatakOut)
def odjava_radnika(
    nalog_id: int, zadatak_id: int, radnik_id: int | None = None,
    korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db),
):
    """Odjavi radnike s operacije: zaustavi mjerač (operacija NIJE gotova).
    Radnici OSTAJU dodijeljeni — zadatak ostaje u njihovom redu u planu radione
    (kartica Radnici), samo više nije „u tijeku". Prije su se brisali pa je nalog
    nestajao iz reda kad bi poslovođa odjavio radnika koji je otišao doma (#285).
    `radnik_id` (opcijski) = odjavi SAMO tog radnika; kolegi mjerač teče dalje
    (Veljko #855: na operaciji Baranov + Borovyk odjaviti samo Borovyka)."""
    _dohvati_ovlasten(db, nalog_id, korisnik)
    z = _dohvati_zadatak(db, nalog_id, zadatak_id)
    if radnik_id is not None:
        zaustavi_samo_radnike(z, [radnik_id])
    else:
        _zaustavi_mjerac(z)
    db.commit()
    db.refresh(z)
    return z


@router.delete("/{nalog_id}/zadaci/{zadatak_id}", status_code=204)
def obrisi_zadatak(
    nalog_id: int, zadatak_id: int,
    korisnik: Korisnik = Depends(voditelj_ili_poslovodja), db: Session = Depends(get_db),
):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    z = _dohvati_zadatak(db, nalog_id, zadatak_id)
    db.delete(z)
    db.commit()


# --- Izdatnice (utrošeni dijelovi na nalogu → vozilo/mjesto troška) -----------
class IzdatnicaIn(BaseModel):
    artikl_sifra: int | None = None
    artikl_naziv: str
    kataloski: str | None = None
    jmj: str = "kom"
    kolicina: float = 1
    cijena: float | None = None
    tip: str = "dijelovi"          # dijelovi | osnovno (osnovno sredstvo)


class IzdatnicaTipIn(BaseModel):
    tip: str


# Cijene dijelova vide samo voditelj, poslovođa i skladištar. Mehaničar NE vidi cijenu (Toni 15.12.2026.):
# u „Utrošenim dijelovima" mu se ne šalju ni cijena ni iznos, a cijenu ne može ni upisati.
_VIDI_CIJENE = (Uloga.voditelj, Uloga.poslovodja, Uloga.skladistar)


def _vidi_cijene(korisnik: Korisnik | None) -> bool:
    return korisnik is None or korisnik.uloga in _VIDI_CIJENE


def _smije_uredjivati_utrosene(korisnik: Korisnik) -> None:
    """Brisanje utrošenog dijela i promjena tipa: samo voditelj, poslovođa i skladištar.
    Mehaničar to ne radi (Toni 15.12.2026.) — u 90 dana nijedan nije upisao ni jedan utrošeni dio."""
    if korisnik.uloga not in _VIDI_CIJENE:
        raise HTTPException(status_code=403, detail="Nemate ovlasti za ovu radnju")


def _izd_out(i: Izdatnica, korisnik: Korisnik | None = None) -> dict:
    vidi = _vidi_cijene(korisnik)
    iznos = round((i.kolicina or 0) * i.cijena, 2) if (vidi and i.cijena is not None) else None
    return {
        "id": i.id, "artikl_sifra": i.artikl_sifra, "artikl_naziv": i.artikl_naziv,
        "kataloski": i.kataloski, "jmj": i.jmj, "kolicina": i.kolicina,
        "cijena": i.cijena if vidi else None, "cijena_izvor": i.cijena_izvor if vidi else None,
        "iznos": iznos, "vozilo_gb": i.vozilo_gb,
        "apross_broj": i.apross_broj, "apross_greska": i.apross_greska,
        "s_primke": bool(i.primka_id), "tip": i.tip or "dijelovi",
        "kreiran": i.kreiran.isoformat() if i.kreiran else None,
        "kreirao": (i.kreirao.ime if i.kreirao else None),
    }


@router.get("/{nalog_id}/izdatnice")
def izdatnice_popis(nalog_id: int, korisnik: Korisnik = Depends(trenutni_korisnik),
                    db: Session = Depends(get_db)):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    red = (db.query(Izdatnica).filter(Izdatnica.nalog_id == nalog_id)
           .order_by(Izdatnica.kreiran.desc()).all())
    return [_izd_out(i, korisnik) for i in red]


@router.post("/{nalog_id}/izdatnice", status_code=201)
def izdatnica_dodaj(nalog_id: int, p: IzdatnicaIn, korisnik: Korisnik = Depends(trenutni_korisnik),
                    db: Session = Depends(get_db)):
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    naziv = (p.artikl_naziv or "").strip()
    if not naziv:
        raise HTTPException(status_code=400, detail="Naziv artikla je obavezan.")
    if (p.kolicina or 0) <= 0:
        raise HTTPException(status_code=400, detail="Količina mora biti veća od 0.")
    from ..izdatnice_auto import TIPOVI
    if p.tip not in TIPOVI:
        raise HTTPException(status_code=400, detail="Nepoznat tip izdatnice.")
    gb = (nalog.vozilo.gb if nalog.vozilo else "") or ""
    i = Izdatnica(nalog_id=nalog_id, vozilo_gb=gb, artikl_sifra=p.artikl_sifra,
                  artikl_naziv=naziv, kataloski=p.kataloski, jmj=(p.jmj or "kom"),
                  kolicina=float(p.kolicina), cijena=p.cijena if _vidi_cijene(korisnik) else None,
                  kreirao_id=korisnik.id, tip=p.tip)
    db.add(i)
    db.commit()
    db.refresh(i)
    return _izd_out(i, korisnik)


@router.patch("/{nalog_id}/izdatnice/{izd_id}")
def izdatnica_tip(nalog_id: int, izd_id: int, p: IzdatnicaTipIn,
                  korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    """Promjena tipa izdatnice (utrošeni rezervni dijelovi / osnovno sredstvo) dok nije u Aprossu."""
    from ..izdatnice_auto import TIPOVI
    _dohvati_ovlasten(db, nalog_id, korisnik)
    _smije_uredjivati_utrosene(korisnik)
    i = db.get(Izdatnica, izd_id)
    if not i or i.nalog_id != nalog_id:
        raise HTTPException(status_code=404, detail="Izdatnica ne postoji")
    if p.tip not in TIPOVI:
        raise HTTPException(status_code=400, detail="Nepoznat tip izdatnice.")
    if i.apross_broj:
        raise HTTPException(status_code=409, detail=f"Već poslano u Apross (izdatnica #{i.apross_broj}) — tip se ne može mijenjati.")
    i.tip = p.tip
    db.commit()
    db.refresh(i)
    return _izd_out(i, korisnik)


@router.delete("/{nalog_id}/izdatnice/{izd_id}", status_code=204)
def izdatnica_obrisi(nalog_id: int, izd_id: int, korisnik: Korisnik = Depends(trenutni_korisnik),
                     db: Session = Depends(get_db)):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    _smije_uredjivati_utrosene(korisnik)
    i = db.get(Izdatnica, izd_id)
    if not i or i.nalog_id != nalog_id:
        raise HTTPException(status_code=404, detail="Izdatnica ne postoji")
    if i.apross_broj:
        raise HTTPException(status_code=409, detail=f"Već poslano u Apross (izdatnica #{i.apross_broj}) — ne može se obrisati.")
    from ..izdatnice_auto import ukloni_razduzenje
    ukloni_razduzenje(db, i)   # dio s primke opet „čeka ugradnju"
    # Dio izdan sa skladišta (tok dijelova) opet „čeka izdavanje".
    from ..models import NarudzbaDio
    for nar in db.query(NarudzbaDio).filter(NarudzbaDio.izdatnica_id == i.id).all():
        nar.status, nar.izdatnica_id = "za_izdati", None
    db.delete(i)
    db.commit()


# Dijelovi naručeni na primki za GB ovog naloga → skladištar „✓ Ugrađeno" (Toni 02.12.2026.)
_skladiste = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)


class UgradiIn(BaseModel):
    primka_id: int
    idx: int
    kolicina: float | None = None   # prazno = sve što je preostalo za ovo vozilo
    sa_skladista: bool = False      # dio s popisa „📦 Sa skladišta"


@router.get("/{nalog_id}/predvideni-dijelovi")
def predvideni_dijelovi(nalog_id: int, korisnik: Korisnik = Depends(_skladiste),
                        db: Session = Depends(get_db)):
    from ..izdatnice_auto import predvideni_dijelovi as _pred
    return _pred(db, _dohvati_ovlasten(db, nalog_id, korisnik))


@router.get("/{nalog_id}/skladisni-dijelovi")
def skladisni_dijelovi(nalog_id: int, korisnik: Korisnik = Depends(_skladiste),
                       db: Session = Depends(get_db)):
    """Dijelovi koji su primkama ušli na skladište i još nisu razduženi (Toni 02.12.2026.)."""
    from ..izdatnice_auto import skladisni_dijelovi as _sk
    _dohvati_ovlasten(db, nalog_id, korisnik)
    return _sk(db)


@router.post("/{nalog_id}/ugradi", status_code=201)
def ugradi_dio(nalog_id: int, p: UgradiIn, korisnik: Korisnik = Depends(_skladiste),
               db: Session = Depends(get_db)):
    from ..izdatnice_auto import ugradi
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    try:
        i = ugradi(db, nalog, p.primka_id, p.idx, p.kolicina, korisnik, sa_skladista=p.sa_skladista)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _izd_out(i, korisnik)
