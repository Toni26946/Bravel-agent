"""Narudžbe dijelova — iz radnog naloga se upiše što treba naručiti (može i slika
dijela). Skladištar ih vidi skupno u kartici „Narudžbe" i označava naručeno/stiglo.

status: trazeno → naruceno → stiglo

Tok dijelova (Toni 15.12.2026.): kad se dio upiše u nalog, PRVO se po kataloškom broju gleda
skladište. Što postoji na stanju ne ide na popis za narudžbu nego čeka izdavanje
(status „za_izdati"); skladištar ga jednim klikom izda (izdatnica na nalogu → „izdano").
"""
import re
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import trenutni_korisnik, zahtijevaj_uloge
from ..database import get_db
from ..models import Korisnik, NarudzbaDio, Uloga
from ..storage import spremi_sliku
from .nalozi import _dohvati_ovlasten

router = APIRouter(prefix="/narudzbe", tags=["narudzbe"])

# Skupni popis i obrada (naručeno/stiglo): skladištar + voditelj/poslovođa.
skladiste = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)

_STATUSI = ("trazeno", "naruceno", "djelomicno", "stiglo")
_NACINI = ("tel", "mail", "wa", "web")
# Dio koji već postoji na skladištu: čeka izdavanje → izdan (izdatnica na nalogu).
_SKLADISNI = ("za_izdati", "izdano")
# Ured: za njih vrijedi „skladište prvo" i obavezna slika skupog dijela. Mehaničar se ne mijenja.
_URED = (Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)


def _faza(n: NarudzbaDio) -> dict:
    """Gdje je dio u lancu: trazeno → naruceno → stiglo (primka) → ugradjeno (izdatnica na
    nalogu, „✓ Ugrađeno") → apross (izdatnica poslana u Apross). (Toni 02.12.2026.)"""
    out = {"faza": n.status, "ugradjeno": 0.0, "apross_broj": None, "ugradjeno_kad": None}
    from sqlalchemy.orm import object_session
    from ..models import Izdatnica
    db = object_session(n)
    if n.status in _SKLADISNI:
        # Izdano sa skladišta: izdatnica je vezana izravno (bez primke).
        i = db.get(Izdatnica, n.izdatnica_id) if (db is not None and n.izdatnica_id) else None
        if i is not None:
            out["ugradjeno"] = round(i.kolicina or 0, 4)
            out["ugradjeno_kad"] = i.kreiran.isoformat() if i.kreiran else None
            out["apross_broj"] = i.apross_broj
        return out
    if not (n.primka_id is not None and n.primka_idx is not None):
        return out
    if db is None:
        return out
    red = (db.query(Izdatnica)
           .filter(Izdatnica.primka_id == n.primka_id, Izdatnica.primka_idx == n.primka_idx,
                   Izdatnica.nalog_id == n.nalog_id).all())
    if not red:
        return out
    out["ugradjeno"] = round(sum(i.kolicina or 0 for i in red), 4)
    out["ugradjeno_kad"] = max((i.kreiran for i in red if i.kreiran), default=None)
    out["ugradjeno_kad"] = out["ugradjeno_kad"].isoformat() if out["ugradjeno_kad"] else None
    poslane = [i.apross_broj for i in red if i.apross_broj]
    if len(poslane) == len(red):
        out["faza"], out["apross_broj"] = "apross", poslane[-1]
    else:
        out["faza"] = "ugradjeno"
    return out


def _posao(n: NarudzbaDio) -> dict:
    """Posao na nalogu koji čeka ovaj dio (ako je dio upisan s kartice „⏸ Posao čeka dio")."""
    out = {"zadatak_id": n.zadatak_id, "zadatak_ceka": False, "zadatak_opis": None}
    if not n.zadatak_id:
        return out
    from sqlalchemy.orm import object_session
    from ..models import Zadatak
    db = object_session(n)
    z = db.get(Zadatak, n.zadatak_id) if db is not None else None
    if z is None:
        return out
    opis = re.sub(r"\s*\[naručen dio:[^\]]*\]\s*", " ", z.opis or "", flags=re.I).strip()
    kat = z.operacija.kategorija if z.operacija else None
    out["zadatak_ceka"] = z.razlog_prekida == "dijelovi"
    out["zadatak_opis"] = f"{kat} — {opis}" if kat else opis
    return out


def _kasni_dana(n: NarudzbaDio, danas: date | None = None) -> int | None:
    """Koliko dana je prošao rok isporuke (None = nema roka / nije zakasnilo / stiglo)."""
    if not n.rok or n.status not in ("naruceno", "djelomicno"):
        return None
    d = (danas or _danas_hr()) - n.rok
    return d.days if d.days > 0 else None


def _danas_hr() -> date:
    from .plan import _hr_now
    return _hr_now().date()


def _reg_mapa(db: Session | None) -> dict:
    """{GB (ključ): (broj šasije, marka/model)} iz registra vozila (podaci stižu iz Flote)."""
    if db is None:
        return {}
    from ..models import RegistarVozila
    return {_gb_kljuc(g): (s, v) for g, s, v in
            db.query(RegistarVozila.gb, RegistarVozila.broj_sasije, RegistarVozila.vozilo).all()}


def _out(n: NarudzbaDio, reg: dict | None = None) -> dict:
    if reg is None:
        from sqlalchemy.orm import object_session
        reg = _reg_mapa(object_session(n)) if n.vozilo_gb else {}
    sasija, vozilo_naziv = reg.get(_gb_kljuc(n.vozilo_gb), (None, None)) if n.vozilo_gb else (None, None)
    return {
        **_faza(n),
        **_posao(n),
        # Uz dio za naručiti: broj šasije i model vozila (dobavljač po njima traži točan dio).
        "sasija": sasija or None, "vozilo_naziv": vozilo_naziv or None,
        "izdatnica_id": n.izdatnica_id,
        "dobavljac": n.dobavljac, "dobavljac_sifra": n.dobavljac_sifra, "nacin": n.nacin,
        "rok": n.rok.isoformat() if n.rok else None, "kasni_dana": _kasni_dana(n),
        "sifra": n.sifra, "za_skladiste": bool(n.skladiste),
        "kolicina_stiglo": n.kolicina_stiglo,
        "id": n.id, "nalog_id": n.nalog_id, "vozilo_gb": n.vozilo_gb,
        "naziv": n.naziv, "kataloski": n.kataloski, "kolicina": n.kolicina,
        "jmj": n.jmj, "napomena": n.napomena, "fotografije": n.fotografije or [],
        "status": n.status,
        "trazio": (n.trazio.ime if n.trazio else None),
        "trazeno": n.trazeno.isoformat() if n.trazeno else None,
        "naruceno": n.naruceno.isoformat() if n.naruceno else None,
        "stiglo": n.stiglo.isoformat() if n.stiglo else None,
        "obradio": (n.obradio.ime if n.obradio else None),
        "broj_naloga": (n.nalog.broj if n.nalog else None),
        "primka_id": n.primka_id,
    }


def _stiglo_po_primkama(db: Session) -> dict[int, list[tuple[int, int, float]]]:
    """{narudzba_id: [(primka_id, idx, kolicina), …]} iz rasporeda svih primki.
    Narudžba može stići u više dijelova (djelomično) — zbraja se sve što je zaprimljeno."""
    from ..models import Primka
    out: dict[int, list[tuple[int, int, float]]] = {}
    for pid, stavke in db.query(Primka.id, Primka.stavke).all():
        for idx, s in enumerate(stavke or []):
            if not isinstance(s, dict):
                continue
            for z in (s.get("za") or []):
                nid = z.get("narudzba_id") if isinstance(z, dict) else None
                if nid:
                    try:
                        kol = float(z.get("kolicina") or 0)
                    except (TypeError, ValueError):
                        kol = 0.0
                    out.setdefault(int(nid), []).append((pid, idx, kol))
    return out


def _postavi_dolazak(n: NarudzbaDio, dolasci: list[tuple[int, int, float]], sad: datetime) -> None:
    """Status narudžbe prema zaprimljenoj količini: sve → stiglo, dio → djelomicno."""
    if not dolasci:
        n.primka_id = n.primka_idx = None
        n.stiglo = None
        n.kolicina_stiglo = None
        n.status = "naruceno" if n.naruceno else "trazeno"
        return
    ukupno = round(sum(k for _p, _i, k in dolasci), 4)
    n.primka_id, n.primka_idx = dolasci[-1][0], dolasci[-1][1]   # zadnja primka (lanac → izdatnica)
    n.naruceno = n.naruceno or sad
    n.kolicina_stiglo = ukupno
    if ukupno + 1e-9 >= (n.kolicina or 0):
        n.status = "stiglo"
        n.stiglo = n.stiglo or sad
    else:
        n.status = "djelomicno"
        n.stiglo = None


def uskladi_s_primkom(db: Session, p) -> None:
    """Primka spremljena/izmijenjena → narudžbe navedene u rasporedu stavki („za" s
    `narudzba_id`) se vežu na primku; GB retka = GB narudžbe (ili skladište).
    Zaprimljena količina (zbroj svih primki) određuje status: stiglo / djelomično stiglo.
    Narudžba koja je maknuta s primke vraća se na „naručeno". (Toni 02.12. i 07.12.2026.)"""
    sad = datetime.now(timezone.utc)
    vezane: set[int] = set()
    stavke = [dict(s) if isinstance(s, dict) else s for s in (p.stavke or [])]
    mijenjano = False
    for idx, s in enumerate(stavke):
        if not isinstance(s, dict):
            continue
        nova, promjena = [], False
        for z in (s.get("za") or []):
            nid = z.get("narudzba_id") if isinstance(z, dict) else None
            if nid:
                n = db.get(NarudzbaDio, int(nid))
                if n is None:
                    z = {k: v for k, v in z.items() if k != "narudzba_id"}
                    promjena = True
                else:
                    vezane.add(n.id)
                    gb = None if n.skladiste else (n.vozilo_gb or None)
                    skl = bool(n.skladiste) or not gb
                    if z.get("gb") != gb or bool(z.get("skladiste")) != skl:
                        z = {**z, "gb": gb, "skladiste": skl}
                        promjena = True
            nova.append(z)
        if promjena:
            stavke[idx] = {**s, "za": nova}
            mijenjano = True
    if mijenjano:
        p.stavke = stavke
    db.flush()
    dolasci = _stiglo_po_primkama(db)
    if p.id is not None:
        # Ova primka je možda u bazi još sa STARIM rasporedom (prije flush-a) — uzmi novi.
        for nid in list(dolasci):
            dolasci[nid] = [d for d in dolasci[nid] if d[0] != p.id]
        for idx, s in enumerate(stavke):
            for z in (s.get("za") or []) if isinstance(s, dict) else []:
                nid = z.get("narudzba_id") if isinstance(z, dict) else None
                if nid and int(nid) in vezane:
                    try:
                        kol = float(z.get("kolicina") or 0)
                    except (TypeError, ValueError):
                        kol = 0.0
                    dolasci.setdefault(int(nid), []).append((p.id, idx, kol))
    # Preračunaj sve narudžbe koje imaju dolazak s bilo koje primke (npr. obrisana je jedna
    # od dvije primke djelomične narudžbe) + one vezane na ovu primku.
    pogodjene = set(vezane) | set(dolasci)
    if p.id is not None:
        pogodjene |= {n.id for n in db.query(NarudzbaDio).filter(NarudzbaDio.primka_id == p.id).all()}
    for nid in pogodjene:
        n = db.get(NarudzbaDio, nid)
        if n is not None:
            _postavi_dolazak(n, dolasci.get(nid, []), sad)


class NarudzbaIn(BaseModel):
    naziv: str | None = None   # neobavezno — dio se može zadati i samo slikom/kataloškim brojem
    kataloski: str | None = None
    kolicina: float = 1
    jmj: str = "kom"
    napomena: str | None = None
    fotografije: list[str] = []
    sifra: int | None = None           # Apross šifra artikla (ako je poznata)
    # Koliko komada izdati SA SKLADIŠTA umjesto narudžbe (ured; ostatak ide na popis za narudžbu).
    sa_skladista: float | None = None
    # „📦 Uzmi sa skladišta" na nalogu (Toni 17.12.2026.; skladištar / poslovođa / voditelj):
    # `sa_skladista` komada odmah postaje izdatnica na nalogu, ostatak ide na popis za naručiti.
    uzmi: bool = False
    zadatak_id: int | None = None      # posao na OVOM nalogu uz koji dio ide


class StatusIn(BaseModel):
    status: str


# --- slika dijela (iz naloga) -----------------------------------------------
@router.post("/foto")
def upload_foto(slika: UploadFile = File(...), _: Korisnik = Depends(trenutni_korisnik)):
    """Spremi sliku dijela i vrati web putanju (uključuje se u 'fotografije')."""
    return {"foto": spremi_sliku(slika)}


# --- unos iz radnog naloga ---------------------------------------------------
@router.get("/nalog/{nalog_id}")
def popis_naloga(nalog_id: int, korisnik: Korisnik = Depends(trenutni_korisnik),
                 db: Session = Depends(get_db)):
    _dohvati_ovlasten(db, nalog_id, korisnik)
    red = (db.query(NarudzbaDio).filter(NarudzbaDio.nalog_id == nalog_id)
           .order_by(NarudzbaDio.trazeno.desc()).all())
    reg = _reg_mapa(db)
    out = [_out(x, reg) for x in red]
    if korisnik.uloga not in _URED:
        # Mehaničar ne vidi stanje skladišta, policu ni cijenu (Toni 15.12.2026.). Za dio koji mu
        # skladištar izdaje sa skladišta vidi samo oznaku „Sa skladišta" (umjesto „Traženo"),
        # ostatak koji se naručuje ostaje „Traženo".
        for x in out:
            if x.get("status") == "za_izdati":
                x["status"] = "sa_skladista"
                if "faza" in x:
                    x["faza"] = "sa_skladista"
    return out


@router.post("/nalog/{nalog_id}", status_code=201)
def dodaj(nalog_id: int, p: NarudzbaIn, korisnik: Korisnik = Depends(trenutni_korisnik),
          db: Session = Depends(get_db)):
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    # Mehaničar: samo upis dijela + obavezna slika skupog dijela; o skladištu ne vidi i ne odlučuje
    # ništa (Toni 15.12.2026.) → sve što upiše ide na popis „Za naručiti".
    # Skladištar / poslovođa / voditelj (Toni 17.12.2026.): uz prijedlog ili upisani dio vide stanje;
    # „📦 Uzmi sa skladišta" (`uzmi`) odmah radi izdatnicu na ovaj nalog, „🛒 Naruči" ide na popis.
    ured = korisnik.uloga in _URED
    uzmi = bool(p.uzmi) and ured
    if not uzmi:
        p.sa_skladista = None
    zadatak_id = None
    if ured and p.zadatak_id:
        from ..models import Zadatak
        zad = db.get(Zadatak, p.zadatak_id)
        if zad is not None and zad.operacija is not None and zad.operacija.nalog_id == nalog.id:
            zadatak_id = zad.id
    return _kreiraj(db, nalog, p, korisnik, zadatak_id, tok=True, izdaj=uzmi)


class NovaNarudzbaIn(NarudzbaIn):
    gb: str | None = None          # vozilo → dio ide na otvoreni nalog tog GB-a
    zadatak_id: int | None = None  # ili: posao koji čeka dio → njegov nalog


@router.post("", status_code=201)
def dodaj_s_nabave(p: NovaNarudzbaIn, korisnik: Korisnik = Depends(skladiste),
                   db: Session = Depends(get_db)):
    """„+ Dio za naručiti" na kartici Nabava dijelova (Toni 03.12.2026.): bez otvaranja
    naloga — upiše se GB (dio ide na otvoreni nalog tog vozila) ili se dio upiše s
    kartice posla koji čeka dio (veže se na taj posao)."""
    from ..models import Nalog, StatusNaloga, Zadatak
    zadatak_id = None
    if p.zadatak_id:
        z = db.get(Zadatak, p.zadatak_id)
        if z is None or z.operacija is None:
            raise HTTPException(status_code=404, detail="Posao ne postoji.")
        nalog = z.operacija.nalog
        zadatak_id = z.id
    else:
        gb = (p.gb or "").strip()
        if not gb:
            raise HTTPException(status_code=400, detail="Upiši GB vozila.")
        from ..izdatnice_auto import nalog_za_gb
        nalog = nalog_za_gb(db, gb)
        if nalog is None or nalog.status == StatusNaloga.zatvoren:
            raise HTTPException(status_code=400, detail=f"GB {gb} nema otvoren radni nalog — otvori nalog pa upiši dio.")
    if not isinstance(nalog, Nalog):
        raise HTTPException(status_code=404, detail="Nalog ne postoji.")
    return _kreiraj(db, nalog, p, korisnik, zadatak_id, tok=True)


def _kreiraj(db: Session, nalog, p: NarudzbaIn, korisnik: Korisnik, zadatak_id: int | None = None,
             tok: bool = False, izdaj: bool = False) -> dict:
    """`tok` (unos dijela u nalog — mehaničar, skladištar, ured): provjeri sliku skupog dijela i podijeli količinu na
    „izdati sa skladišta" (ako je tražena i ima je na stanju) i „naručiti" (ostatak)."""
    nalog_id = nalog.id
    naziv = (p.naziv or "").strip()
    kataloski = (p.kataloski or "").strip() or None
    napomena = (p.napomena or "").strip() or None
    foto = [f for f in (p.fotografije or []) if f]
    # Naziv više NIJE obavezan, ali mora postojati bar nešto (da ne ostane prazan unos).
    if not (naziv or kataloski or napomena or foto):
        raise HTTPException(status_code=400, detail="Upiši barem naziv, kataloški broj, napomenu ili dodaj sliku.")
    if (p.kolicina or 0) <= 0:
        raise HTTPException(status_code=400, detail="Količina mora biti veća od 0.")
    gb = (nalog.vozilo.gb if nalog.vozilo else "") or ""
    kol = float(p.kolicina)
    sifra = p.sifra
    kol_skl = 0.0
    if tok:
        info = provjera_dijela(db, sifra, kataloski, naziv, kol, nalog_id)
        sifra = sifra or info["sifra"]
        if not naziv and info.get("artikl_naziv"):   # upisan samo kataloški broj → naziv iz šifrarnika
            naziv = info["artikl_naziv"]
        kol_skl = max(0.0, min(float(p.sa_skladista or 0), kol))
        if izdaj:
            from ..models import StatusNaloga
            if kol_skl <= 0:
                raise HTTPException(status_code=409,
                                    detail="Na skladištu više nema toliko tog dijela — provjeri stanje ponovno.")
            if nalog.status == StatusNaloga.zatvoren:
                raise HTTPException(status_code=409,
                                    detail="Odabrani nalog je zatvoren — na zatvoreni nalog se ne razdužuje.")
        # Slika služi dobavljaču da pošalje pravi dio — ne traži se kad se SVE uzima sa skladišta.
        samo_skl = izdaj and kol - kol_skl <= 1e-9
        if info["slika_obavezna"] and not foto and not samo_skl:
            if info["slika_razlog"] == "skupo":
                raise HTTPException(status_code=400, detail="Dio je skuplji od 50 € — dodaj sliku dijela.")
            raise HTTPException(status_code=400, detail="Cijena dijela nije poznata — dodaj sliku dijela.")
        if kol_skl > 0:
            slobodno = info["slobodno"]
            if slobodno is None or kol_skl > slobodno + 1e-9:
                raise HTTPException(status_code=409,
                                    detail="Na skladištu više nema toliko tog dijela — provjeri stanje ponovno.")
            if not sifra:
                raise HTTPException(status_code=400, detail="Dio nema šifru artikla — ne može se izdati sa skladišta.")
    zajednicko = dict(nalog_id=nalog_id, vozilo_gb=gb, naziv=naziv, kataloski=kataloski, sifra=sifra,
                      jmj=(p.jmj or "kom"), napomena=napomena, fotografije=(foto or None),
                      trazio_id=korisnik.id, zadatak_id=zadatak_id)
    novi = []
    if kol_skl > 0:      # ima ga na stanju → čeka izdavanje sa skladišta (ne ide na popis za narudžbu)
        novi.append(NarudzbaDio(**zajednicko, kolicina=round(kol_skl, 4), status="za_izdati"))
    if kol - kol_skl > 1e-9:   # čega nema (ili nema dovoljno) → popis za narudžbu
        novi.append(NarudzbaDio(**zajednicko, kolicina=round(kol - kol_skl, 4), status="trazeno"))
    db.add_all(novi)
    if izdaj and kol_skl > 0:      # „Uzmi sa skladišta": izdatnica na nalogu odmah, bez drugog klika
        db.flush()
        _izdaj_red(db, novi[0], nalog, korisnik)
    db.commit()
    reg = _reg_mapa(db)
    redovi = [_out(n, reg) for n in novi]
    return {**redovi[-1], "redovi": redovi}


@router.delete("/{nid}", status_code=204)
def obrisi(nid: int, korisnik: Korisnik = Depends(trenutni_korisnik),
           db: Session = Depends(get_db)):
    n = db.get(NarudzbaDio, nid)
    if not n:
        raise HTTPException(status_code=404, detail="Narudžba ne postoji")
    if n.nalog_id is not None:
        _dohvati_ovlasten(db, n.nalog_id, korisnik)   # mora imati pristup nalogu
    elif korisnik.uloga not in (Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja):
        raise HTTPException(status_code=403, detail="Nemaš ovlasti")
    if n.status == "izdano":
        raise HTTPException(status_code=409, detail="Dio je već izdan sa skladišta — prvo obriši izdatnicu na nalogu.")
    from ..models import PonudaDio
    db.query(PonudaDio).filter(PonudaDio.narudzba_id == n.id).delete(synchronize_session=False)
    db.delete(n)
    db.commit()


# --- skladištar: skupni popis + obrada --------------------------------------
@router.get("")
def popis(status: str | None = None, _: Korisnik = Depends(skladiste),
          db: Session = Depends(get_db)):
    """Sve narudžbe za skladištara. `status` filtrira (trazeno|naruceno|stiglo);
    bez njega vraća sve, najnovije prvo."""
    q = db.query(NarudzbaDio)
    if status in _STATUSI:
        q = q.filter(NarudzbaDio.status == status)
    red = q.order_by(NarudzbaDio.trazeno.desc()).all()
    reg = _reg_mapa(db)
    return [_out(x, reg) for x in red]


@router.post("/{nid}/status")
def postavi_status(nid: int, p: StatusIn, korisnik: Korisnik = Depends(skladiste),
                   db: Session = Depends(get_db)):
    n = db.get(NarudzbaDio, nid)
    if not n:
        raise HTTPException(status_code=404, detail="Narudžba ne postoji")
    if p.status not in _STATUSI:
        raise HTTPException(status_code=400, detail="Nepoznat status")
    if n.status == "izdano":
        raise HTTPException(status_code=409, detail="Dio je već izdan sa skladišta — prvo obriši izdatnicu na nalogu.")
    sad = datetime.now(timezone.utc)
    n.status = p.status
    if p.status == "naruceno":
        n.naruceno = n.naruceno or sad
        n.stiglo = None
    elif p.status == "stiglo":
        n.naruceno = n.naruceno or sad
        n.stiglo = sad
    elif p.status == "djelomicno":
        n.naruceno = n.naruceno or sad
        n.stiglo = None
    else:   # trazeno — vraćanje na početak
        n.naruceno = None
        n.stiglo = None
        n.kolicina_stiglo = None
    n.obradio_id = korisnik.id
    db.commit()
    db.refresh(n)
    return _out(n)


# === Brza narudžba skladištara (Toni 07.12.2026.) ============================
# Naručuje SKLADIŠTAR (telefon, mail, WhatsApp, web trgovina). U par klikova upiše
# dio(ve), GB ili skladište, količinu, dobavljača, način i očekivani rok → odmah
# „naručeno". Mehaničaru se NIŠTA ne šalje.

class BrzaStavka(BaseModel):
    naziv: str | None = None
    kataloski: str | None = None
    sifra: int | None = None            # Apross šifra artikla (ako je odabran s popisa)
    kolicina: float = 1
    jmj: str = "kom"
    gb: str | None = None               # vozilo; prazno + skladiste=True → za skladište
    skladiste: bool = False
    napomena: str | None = None
    zadatak_id: int | None = None       # posao na nalogu za koji je dio (Toni 07.12.2026.)


class BrzaNarudzbaIn(BaseModel):
    dobavljac: str | None = None
    dobavljac_sifra: int | None = None
    nacin: str | None = None            # tel|mail|wa|web
    rok: date | None = None             # očekivana isporuka
    napomena: str | None = None
    fotografije: list[str] = []         # slika narudžbe (snimka poruke/maila) — uz svaku stavku
    stavke: list[BrzaStavka]


@router.post("/brza", status_code=201)
def brza_narudzba(p: BrzaNarudzbaIn, korisnik: Korisnik = Depends(skladiste),
                  db: Session = Depends(get_db)):
    """Jedna narudžba kod dobavljača = više stavki; svaka stavka postaje zaseban red
    (prati se zasebno: GB, količina, stiglo). GB bez otvorenog naloga je dopušten
    (veže se kad nalog postoji), a skladište nema ni GB ni nalog."""
    from ..izdatnice_auto import nalog_za_gb
    from ..models import StatusNaloga
    if p.nacin and p.nacin not in _NACINI:
        raise HTTPException(status_code=400, detail="Nepoznat način narudžbe.")
    stavke = [s for s in p.stavke if (s.naziv or "").strip() or (s.kataloski or "").strip() or s.sifra]
    if not stavke:
        raise HTTPException(status_code=400, detail="Upiši barem jedan dio.")
    sad = datetime.now(timezone.utc)
    foto = [f for f in (p.fotografije or []) if f] or None
    novi = []
    for s in stavke:
        if (s.kolicina or 0) <= 0:
            raise HTTPException(status_code=400, detail="Količina mora biti veća od 0.")
        gb = (s.gb or "").strip().upper()
        zadatak = None
        if s.zadatak_id:
            from ..models import Zadatak
            zadatak = db.get(Zadatak, s.zadatak_id)
            if zadatak is None or zadatak.operacija is None:
                raise HTTPException(status_code=404, detail="Posao ne postoji.")
            zgb = zadatak.operacija.nalog.vozilo.gb if zadatak.operacija.nalog.vozilo else ""
            if gb and _gb_kljuc(gb) != _gb_kljuc(zgb):
                raise HTTPException(status_code=400, detail="Odabrani posao nije za taj GB.")
            gb = gb or (zgb or "").upper()
        if not gb and not s.skladiste:
            raise HTTPException(status_code=400, detail="Za svaki dio upiši GB vozila ili odaberi 📦 skladište.")
        nalog = zadatak.operacija.nalog if zadatak is not None else None
        if gb and nalog is None:
            nalog = nalog_za_gb(db, gb)
            if nalog is not None and nalog.status == StatusNaloga.zatvoren:
                nalog = None
        napomena = " · ".join(x for x in ((s.napomena or "").strip(), (p.napomena or "").strip()) if x) or None
        n = NarudzbaDio(
            nalog_id=nalog.id if nalog else None,
            vozilo_gb=("" if s.skladiste and not gb else ((nalog.vozilo.gb if nalog and nalog.vozilo else gb) or gb)),
            skladiste=bool(s.skladiste and not gb),
            naziv=(s.naziv or "").strip()[:200], kataloski=(s.kataloski or "").strip() or None,
            sifra=s.sifra, kolicina=float(s.kolicina), jmj=(s.jmj or "kom").strip() or "kom",
            napomena=napomena, fotografije=foto,
            dobavljac=(p.dobavljac or "").strip() or None, dobavljac_sifra=p.dobavljac_sifra,
            nacin=p.nacin, rok=p.rok,
            status="naruceno", naruceno=sad, trazio_id=korisnik.id, obradio_id=korisnik.id,
            zadatak_id=zadatak.id if zadatak is not None else None,
        )
        db.add(n)
        novi.append(n)
    db.commit()
    for n in novi:
        db.refresh(n)
    return [_out(n) for n in novi]


# --- 📦 Naruči za skladište (Toni 17.12.2026.) ---------------------------------
# Dijelovi za policu: bez GB-a i bez naloga (nema lažnog GB-a ni naloga „Skladište"). Idu na
# popis „Za naručiti" s oznakom 📦 Skladište; kad stigne primka, sami idu na skladište.
# Gumb imaju samo skladištar i voditelj — mehaničar i poslovođa dio traže kroz nalog.
za_skladiste = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj)


class ZaSkladisteStavka(BaseModel):
    naziv: str | None = None
    kataloski: str | None = None
    sifra: int | None = None            # Apross šifra artikla (ako je odabran s popisa)
    kolicina: float = 1
    jmj: str = "kom"
    napomena: str | None = None
    dobavljac: str | None = None        # ako je poznat (iz povijesti) — dio sjeda u njegovu grupu
    dobavljac_sifra: int | None = None


class ZaSkladisteIn(BaseModel):
    stavke: list[ZaSkladisteStavka]


@router.post("/za-skladiste", status_code=201)
def naruci_za_skladiste(p: ZaSkladisteIn, korisnik: Korisnik = Depends(za_skladiste),
                        db: Session = Depends(get_db)):
    """Svaka stavka postaje red „za naručiti" za skladište (status „trazeno"). Ništa se ne
    naručuje samo — skladištar dalje radi isto kao s dijelovima za vozilo (upit, naručeno, primka)."""
    stavke = [s for s in p.stavke if (s.naziv or "").strip() or (s.kataloski or "").strip() or s.sifra]
    if not stavke:
        raise HTTPException(status_code=400, detail="Upiši barem jedan dio.")
    novi = []
    for s in stavke:
        if (s.kolicina or 0) <= 0:
            raise HTTPException(status_code=400, detail="Količina mora biti veća od 0.")
        dob = (s.dobavljac or "").strip()[:200]
        n = NarudzbaDio(
            nalog_id=None, vozilo_gb="", skladiste=True,
            naziv=(s.naziv or "").strip()[:200], kataloski=(s.kataloski or "").strip() or None,
            sifra=s.sifra, kolicina=float(s.kolicina), jmj=(s.jmj or "kom").strip() or "kom",
            napomena=(s.napomena or "").strip() or None,
            dobavljac=dob or None, dobavljac_sifra=s.dobavljac_sifra if dob else None,
            status="trazeno", trazio_id=korisnik.id,
        )
        db.add(n)
        novi.append(n)
    db.commit()
    for n in novi:
        db.refresh(n)
    return [_out(n) for n in novi]


# Prijedlog „zaliha je ispod uobičajene" (vidi app/zaliha_prijedlog.py) — samo čita i predlaže.
@router.get("/za-skladiste/prijedlog")
def prijedlog_za_skladiste(_: Korisnik = Depends(za_skladiste), db: Session = Depends(get_db)):
    from types import SimpleNamespace

    from .. import zaliha_prijedlog as ZP
    from ..models import ZalihaPrag
    from .evidencija_artikala import _stanje_apross, bez_izuzetih, svi_redovi
    pravilo = {"dana": ZP.DANA, "min_dana": ZP.MIN_DANA, "min_vozila": ZP.MIN_VOZILA}
    stanje = _stanje_apross(db, ZP.SKLADISTE)
    if stanje is None:      # bez Aprossa nema stanja → ništa se ne predlaže (ne pogađamo)
        return {"apross": False, "pravilo": pravilo, "prijedlozi": []}
    pragovi = {p.sifra: {"drzimo": p.drzimo, "naziv": p.naziv, "kataloski": p.kataloski, "jmj": p.jmj}
               for p in db.query(ZalihaPrag).all()}
    naruceno: dict[int, float] = {}
    for n in db.query(NarudzbaDio).filter(NarudzbaDio.skladiste.is_(True), NarudzbaDio.sifra.isnot(None),
                                          NarudzbaDio.status.in_(("trazeno", "naruceno", "djelomicno"))).all():
        naruceno[n.sifra] = naruceno.get(n.sifra, 0.0) + max(0.0, (n.kolicina or 0) - (n.kolicina_stiglo or 0))
    lista = ZP.izracunaj(bez_izuzetih(svi_redovi(db), True), stanje, pragovi, naruceno, _danas_hr())
    if lista:               # dobavljač kod kojeg je artikl zadnji put kupljen (povijest primki / cjenika)
        from .ponude import _povijest_indeks, _prije
        _zap, po_kat, po_sifri = _povijest_indeks(db)
        for x in lista:
            prije = [p for p in _prije(SimpleNamespace(kataloski=x["kataloski"], sifra=x["sifra"]), po_kat, po_sifri)
                     if p.get("dobavljac") and p["dobavljac"] != "?"]
            x["dobavljac"] = max(prije, key=lambda p: p["datum"] or "")["dobavljac"] if prije else None
    return {"apross": True, "pravilo": pravilo, "prijedlozi": lista}


class DrzimoIn(BaseModel):
    sifra: int
    drzimo: float | None = None     # None = natrag na izračun iz potrošnje; 0 = ne predlaži
    naziv: str | None = None
    kataloski: str | None = None
    jmj: str | None = None


@router.put("/za-skladiste/drzimo")
def spremi_drzimo(p: DrzimoIn, korisnik: Korisnik = Depends(za_skladiste), db: Session = Depends(get_db)):
    """Skladištar ispravi „inače držimo" za artikl — ispravak se pamti."""
    from ..models import ZalihaPrag
    red = db.get(ZalihaPrag, p.sifra)
    if p.drzimo is None:
        if red is not None:
            db.delete(red)
            db.commit()
        return {"sifra": p.sifra, "drzimo": None}
    if p.drzimo < 0 or p.drzimo > 100000:
        raise HTTPException(status_code=400, detail="Količina mora biti 0 ili veća.")
    if red is None:
        red = ZalihaPrag(sifra=p.sifra)
        db.add(red)
    red.drzimo = float(p.drzimo)
    red.naziv = (p.naziv or "").strip()[:200] or red.naziv
    red.kataloski = (p.kataloski or "").strip()[:120] or red.kataloski
    red.jmj = (p.jmj or "").strip()[:20] or red.jmj
    red.azurirao_id = korisnik.id
    db.commit()
    return {"sifra": red.sifra, "drzimo": red.drzimo}


class NarucenoIn(BaseModel):
    """„Naručeno" na već traženom dijelu (iz naloga) — s dobavljačem, načinom i rokom."""
    dobavljac: str | None = None
    dobavljac_sifra: int | None = None
    nacin: str | None = None
    rok: date | None = None


@router.post("/{nid}/naruceno")
def oznaci_naruceno(nid: int, p: NarucenoIn, korisnik: Korisnik = Depends(skladiste),
                    db: Session = Depends(get_db)):
    n = db.get(NarudzbaDio, nid)
    if not n:
        raise HTTPException(status_code=404, detail="Narudžba ne postoji")
    if p.nacin and p.nacin not in _NACINI:
        raise HTTPException(status_code=400, detail="Nepoznat način narudžbe.")
    n.dobavljac = (p.dobavljac or "").strip() or n.dobavljac
    n.dobavljac_sifra = p.dobavljac_sifra or n.dobavljac_sifra
    n.nacin = p.nacin or n.nacin
    n.rok = p.rok
    n.kasni_javljeno = None
    if n.status == "trazeno":
        n.status = "naruceno"
        n.naruceno = datetime.now(timezone.utc)
    n.obradio_id = korisnik.id
    db.commit()
    db.refresh(n)
    return _out(n)


class ProcitajNarudzbuIn(BaseModel):
    tekst: str | None = None
    fotke: list[str] = []


@router.post("/procitaj")
def procitaj_narudzbu(p: ProcitajNarudzbuIn, _: Korisnik = Depends(skladiste)):
    """Zalijepljena poruka/mail ili slika (snimka ekrana) → AI složi stavke narudžbe.
    Vraća prijedlog za formu (ništa ne sprema)."""
    from ..ai import ai_dostupan, parsiraj_narudzbu
    from .primke import _parse_datum, _ucitaj_sliku, _uskladi_dobavljaca
    if not ai_dostupan():
        return {"ai": False, "stavke": []}
    slike = [s for s in (_ucitaj_sliku(f) for f in p.fotke) if s]
    if not slike and not (p.tekst or "").strip():
        raise HTTPException(status_code=400, detail="Zalijepi tekst poruke ili dodaj sliku.")
    try:
        d = parsiraj_narudzbu(p.tekst, slike)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"AI nije uspio pročitati narudžbu: {e}")
    procitano = (d.get("dobavljac") or None)
    naziv, sifra = _uskladi_dobavljaca(procitano)
    rok = _parse_datum(d.get("rok"))
    stavke = []
    for s in (d.get("stavke") or []):
        if not isinstance(s, dict):
            continue
        naz = str(s.get("naziv") or "").strip()
        kat = str(s.get("kataloski") or "").strip() or None
        if not (naz or kat):
            continue
        try:
            kol = float(s.get("kolicina") or 1)
        except (TypeError, ValueError):
            kol = 1.0
        gb = re.sub(r"(?i)^gb\s*", "", str(s.get("gb") or "")).strip() or None
        stavke.append({"naziv": naz, "kataloski": kat, "kolicina": kol or 1,
                       "jmj": str(s.get("jmj") or "kom").strip() or "kom", "gb": gb})
    return {"ai": True, "dobavljac": naziv or procitano, "dobavljac_sifra": sifra,
            "dobavljac_procitano": procitano, "rok": rok.isoformat() if rok else None, "stavke": stavke}


# --- Prijedlozi dijelova iz povijesti (Toni 07.12.2026.) -----------------------
# Povijest = primke (što je stiglo, od koga, po kojoj cijeni, za koji GB) + narudžbe
# + izdatnice (što je ugrađeno na koji GB). Isti artikl se spaja po šifri, kataloškom
# broju ili nazivu. Za svaki: koliko puta, zadnji dobavljač, zadnja cijena, uobičajena količina.
def _aliasi_artikla(sifra, kat, naziv) -> list[str]:
    """Ključevi po kojima se isti artikl prepoznaje: šifra, kataloški, naziv."""
    try:
        sifra = int(sifra) if sifra not in (None, "") else None
    except (TypeError, ValueError):
        sifra = None
    k = [f"s{sifra}" if sifra else None, f"k{_norm(kat)}" if _norm(kat) else None,
         f"n{_norm(naziv)}" if _norm(naziv) else None]
    return [x for x in k if x]


def _povijest_artikala(db: Session, aliasi: dict | None = None) -> list[dict]:
    from collections import Counter
    from ..models import Izdatnica, Primka
    artikli: list[dict] = []
    po_aliasu: dict[str, int] = aliasi if aliasi is not None else {}

    def nadji(sifra, kat, naziv) -> dict | None:
        kljucevi = _aliasi_artikla(sifra, kat, naziv)
        if not kljucevi:
            return None
        idx = next((po_aliasu[k] for k in kljucevi if k in po_aliasu), None)
        if idx is None:
            idx = len(artikli)
            artikli.append({"naziv": naziv or "", "kataloski": kat, "sifra": sifra, "jmj": "kom", "puta": 0,
                            "gbovi": Counter(), "skladiste": 0, "kolicine": Counter(),
                            "dobavljac": None, "dobavljac_sifra": None, "dob_dat": None,
                            "cijena": None, "cij_dat": None, "zadnje": None})
        for k in kljucevi:
            po_aliasu.setdefault(k, idx)
        return artikli[idx]

    def zapis(naziv, kat, sifra, jmj, dat, kolicina=None, cijena=None, dobavljac=None,
              dobavljac_sifra=None, gbovi=(), skl=False):
        naziv = (naziv or "").strip()
        try:
            sifra = int(sifra) if sifra not in (None, "") else None
        except (TypeError, ValueError):
            sifra = None
        a = nadji(sifra, kat, naziv)
        if a is None:
            return
        a["puta"] += 1
        if sifra and not a["sifra"]:
            a["sifra"] = sifra
        if kat and not a["kataloski"]:
            a["kataloski"] = kat
        if naziv and not a["naziv"]:
            a["naziv"] = naziv
        if jmj:
            a["jmj"] = str(jmj).lower()
        for g in gbovi:
            if _gb_kljuc(g):
                a["gbovi"][_gb_kljuc(g)] += 1
        if skl:
            a["skladiste"] += 1
        try:
            kol = float(kolicina) if kolicina not in (None, "") else None
        except (TypeError, ValueError):
            kol = None
        if kol and kol > 0:
            a["kolicine"][round(kol, 2)] += 1
        if dat and (a["zadnje"] is None or dat > a["zadnje"]):
            a["zadnje"] = dat
        if dobavljac and (a["dob_dat"] is None or (dat and dat >= a["dob_dat"])):
            a["dobavljac"], a["dobavljac_sifra"], a["dob_dat"] = dobavljac, dobavljac_sifra, dat or a["dob_dat"]
        try:
            cij = float(cijena) if cijena not in (None, "") else None
        except (TypeError, ValueError):
            cij = None
        if cij and cij > 0 and (a["cij_dat"] is None or (dat and dat >= a["cij_dat"])):
            a["cijena"], a["cij_dat"] = round(cij, 2), dat or a["cij_dat"]

    def dan(x):
        if x is None:
            return None
        return x.date() if isinstance(x, datetime) else x

    for p in db.query(Primka).order_by(Primka.id.desc()).limit(600).all():
        dat = p.datum or dan(p.kreiran)
        for s in (p.stavke or []):
            if not isinstance(s, dict):
                continue
            art = str(s.get("artikl") or "")
            za = [z for z in (s.get("za") or []) if isinstance(z, dict)]
            if not za and s.get("za_gb"):
                za = [{"gb": s.get("za_gb")}]
            zapis(re.sub(r"\s*\([^()]*\)\s*$", "", art).strip(), _kataloski_iz(art), s.get("sifra"),
                  s.get("jedinica"), dat, s.get("kolicina"), s.get("cijena"), p.dobavljac, p.dobavljac_sifra,
                  gbovi=[z.get("gb") for z in za if not z.get("skladiste")],
                  skl=any(z.get("skladiste") for z in za))
    for n in db.query(NarudzbaDio).order_by(NarudzbaDio.id.desc()).limit(600).all():
        zapis(n.naziv, n.kataloski, n.sifra, n.jmj, dan(n.trazeno), n.kolicina, None, n.dobavljac,
              n.dobavljac_sifra, gbovi=[n.vozilo_gb] if n.vozilo_gb else [], skl=bool(n.skladiste))
    for i in db.query(Izdatnica).order_by(Izdatnica.id.desc()).limit(1500).all():
        if i.primka_id:   # ugrađeno s primke — primka je već brojana za taj GB
            continue
        zapis(i.artikl_naziv, i.kataloski, i.artikl_sifra, i.jmj, dan(i.kreiran),
              i.kolicina, i.cijena, gbovi=[i.vozilo_gb])
    return artikli


def _prijedlog_van(a: dict, puta: int, izvor: str) -> dict:
    kol = a["kolicine"].most_common(1)[0][0] if a["kolicine"] else 1
    return {"naziv": a["naziv"], "kataloski": a["kataloski"], "sifra": a["sifra"], "jmj": a["jmj"] or "kom",
            "dobavljac": a["dobavljac"], "dobavljac_sifra": a["dobavljac_sifra"], "cijena": a["cijena"],
            "kolicina": kol, "puta": puta, "zadnje": a["zadnje"].isoformat() if a["zadnje"] else None,
            "izvor": izvor, "za_gb": izvor == "gb"}


def _model_vozila(db: Session, gb: str) -> tuple[str | None, set[str]]:
    """(naziv modela, GB-ovi istog modela) — po marki/modelu iz registra, inače po vrsti."""
    from ..models import RegistarVozila
    k = _gb_kljuc(gb)
    reg = {_gb_kljuc(r.gb): r for r in db.query(RegistarVozila).all()}
    r = reg.get(k)
    if not r:
        return None, set()
    for polje in ("vozilo", "vrsta"):
        v = (getattr(r, polje) or "").strip().upper()
        if v:
            isti = {g for g, x in reg.items() if g != k and (getattr(x, polje) or "").strip().upper() == v}
            if isti:
                return v, isti
    return None, set()


# --- Prijedlozi PO OPERACIJI (Toni 07.12.2026., ispravak) ------------------------
# Ne nudi se sve što je za GB ikad kupljeno, nego dijelovi koji su se kupovali/izdavali uz
# ISTU ili SLIČNU operaciju (skupina poslova + opis zadatka) na istom GB-u, istom modelu ili
# drugdje. Nema li povijesti, AI iz naziva operacije, vozila i šifrarnika predloži dijelove.
_STOP_POSAO = {
    "zamjena", "zamijeniti", "zamijenit", "promjena", "promijeniti", "popravak", "popraviti",
    "provjera", "provjeriti", "ugradnja", "ugraditi", "montaza", "demontaza", "skidanje",
    "novi", "nova", "nove", "novo", "stari", "stara", "lijevi", "lijeva", "lijevo", "ljeva", "ljevi",
    "desni", "desna", "desno", "prednji", "prednja", "prednje", "straznji", "straznja", "straznje",
    "osovina", "osovine", "osovini", "strana", "strane", "kom", "komplet", "the", "and", "kod", "sve",
    "svi", "nije", "treba", "jos", "ima", "naruceno", "narucen", "dio", "dijelovi", "dijela", "nemam",
    "dijelova", "kontrola", "kontrolu", "kontrole", "cijelokupna", "cjelokupna", "cijela", "cijeli",
    "instalacija", "instalacije", "neispravnosti", "neispravnost", "neispravno", "ispravnosti", "odlazak",
    "teren", "terenu", "zadnji", "zadnja", "prekoraceno", "prekoracen", "sto", "kao", "koji", "koja",
    "potrebno", "napraviti", "odraditi", "pogledati", "takoder", "prema", "nakon", "prije",
}


def _rijeci_posla(tekst) -> set[str]:
    """Bitne riječi opisa posla, skraćene na korijen od 4 slova
    („lampa”/„lampe”/„lampama” → „lamp”, „pločica”/„pločice” → „ploc”)."""
    import unicodedata
    t = unicodedata.normalize("NFKD", str(tekst or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\[[^\]]*\]", " ", t)   # „[naručen dio: …]” nije opis posla
    return {w[:4] for w in re.findall(r"[a-z]{3,}", t) if w not in _STOP_POSAO}


def _kontekst(kat, tekst) -> tuple:
    """(kategorija, riječi opisa BEZ riječi kategorije, sve riječi)."""
    sve = _rijeci_posla(f"{kat or ''} {tekst or ''}")
    return (kat, sve - _rijeci_posla(kat), sve)


def _slicnost_posla(a: tuple, b: tuple) -> float:
    """Sličnost dva posla: preklapanje OPISA (ne samo iste skupine poslova) + mali dodatak za
    istu skupinu. Sama ista skupina (npr. oba „PNEUMATIKA”) nije dovoljna."""
    ista = bool(_norm(a[0])) and _norm(a[0]) == _norm(b[0])
    if not (_norm(a[0]) and _norm(b[0])):
        ra, rb = a[2], b[2]   # upisan opis bez skupine poslova → cijeli tekst posla
    else:
        ra, rb = a[1], b[1]
    zaj = ra & rb
    if not zaj:
        return 0.5 if ista and not ra and not rb else 0.0
    return min(1.0, len(zaj) / max(1, min(len(ra), len(rb)))) * 0.8 + (0.3 if ista else 0.0)


def _cilj_posla(db: Session, zadatak_id=None, operacija_id=None, opis=None):
    """(kategorija, tekst posla, nalog) za koji se traže dijelovi."""
    from ..models import Operacija, Zadatak
    if zadatak_id:
        z = db.get(Zadatak, zadatak_id)
        if z is None:
            raise HTTPException(status_code=404, detail="Posao ne postoji.")
        o = z.operacija
        return o.kategorija, f"{o.kategorija} {z.opis}", o.nalog
    if operacija_id:
        o = db.get(Operacija, operacija_id)
        if o is None:
            raise HTTPException(status_code=404, detail="Operacija ne postoji.")
        return o.kategorija, " ".join([o.kategorija] + [z.opis for z in o.zadaci if not z.gotovo]), o.nalog
    return None, (opis or "").strip(), None


def _dogadjaji_poslova(db: Session) -> list[dict]:
    """Svaki naručeni/izdani dio s poslom uz koji je išao: zadatak (točno) ili operacije
    naloga (ako dio nije vezan na zadatak — tad se kasnije bira operacija po nazivu dijela)."""
    from sqlalchemy.orm import selectinload
    from ..models import Izdatnica, Nalog, Operacija, Zadatak
    dog = []
    nar = [n for n in db.query(NarudzbaDio).order_by(NarudzbaDio.id.desc()).limit(1500).all() if not n.skladiste]
    izd = db.query(Izdatnica).order_by(Izdatnica.id.desc()).limit(3000).all()
    zad_id = {n.zadatak_id for n in nar if n.zadatak_id}
    zadaci = {z.id: z for z in db.query(Zadatak).filter(Zadatak.id.in_(zad_id)).all()} if zad_id else {}
    nal_id = {n.nalog_id for n in nar if n.nalog_id} | {i.nalog_id for i in izd if i.nalog_id}
    ops: dict[int, list] = {}
    if nal_id:
        for o in (db.query(Operacija).options(selectinload(Operacija.zadaci))
                  .filter(Operacija.nalog_id.in_(nal_id)).all()):
            ops.setdefault(o.nalog_id, []).append(_kontekst(o.kategorija, " ".join(z.opis for z in o.zadaci)))
        for n in db.query(Nalog).filter(Nalog.id.in_(nal_id)).all():   # nalog bez operacija → naslov
            if n.id not in ops and (n.naslov or n.opis):
                ops[n.id] = [_kontekst(None, f"{n.naslov or ''} {n.opis or ''}")]
    for n in nar:
        z = zadaci.get(n.zadatak_id)
        vezan = z is not None and z.operacija is not None
        ctx = [_kontekst(z.operacija.kategorija, z.opis)] if vezan else (ops.get(n.nalog_id) or [])
        if ctx:
            dog.append({"gb": _gb_kljuc(n.vozilo_gb), "ctx": ctx, "kol": n.kolicina, "vezan": vezan,
                        "nalog": n.nalog_id, "art": (n.sifra, n.kataloski, n.naziv, n.jmj)})
    for i in izd:
        ctx = ops.get(i.nalog_id) or []
        if ctx:
            dog.append({"gb": _gb_kljuc(i.vozilo_gb), "ctx": ctx, "kol": i.kolicina, "vezan": False,
                        "nalog": i.nalog_id, "art": (i.artikl_sifra, i.kataloski, i.artikl_naziv, i.jmj)})
    return dog


def _slicnost_dogadjaja(cilj: tuple, d: dict) -> float:
    """Koliko je dio iz događaja vjerojatan za ciljni posao (0 = nije)."""
    dio = _rijeci_posla(d["art"][2])
    ctx = d["ctx"]
    faktor = 1.0
    if not d.get("vezan"):
        # Dio nije vezan na zadatak (izdatnica / dio s naloga): broji se samo uz operaciju kojoj
        # odgovara po nazivu ili ako se naziv dijela spominje u traženom poslu. Inače je to
        # vjerojatno dio s drugog, neupisanog posla (npr. lambda sonda uz „ELEKTRIKA”).
        po_dijelu = [c for c in ctx if c[2] & dio]
        if po_dijelu:
            ctx = po_dijelu
        elif not (dio & cilj[2]):
            faktor = 0.3
    sl = max(_slicnost_posla(cilj, c) for c in ctx) * faktor
    if sl and dio & cilj[2]:      # naziv dijela se spominje u poslu („pločice” uz „zamjena pločica”)
        sl += 0.3
    return sl


def _opis_vozila(db: Session, gb: str) -> str:
    from ..models import RegistarVozila
    r = next((x for x in db.query(RegistarVozila).all() if _gb_kljuc(x.gb) == _gb_kljuc(gb)), None)
    return " ".join(x for x in ((r.vozilo or ""), (r.vrsta or ""), (r.tip or "")) if x).strip() if r else ""


_AI_KES: dict[str, list] = {}


def _ai_dijelovi(db: Session, posao: str, vozilo: str, povijest: list[dict], aliasi: dict) -> list[dict]:
    """AI: koji dijelovi trebaju za posao → povezani s artiklom iz povijesti ili Aprossa."""
    from .. import ai
    if not ai.ai_dostupan() or not _rijeci_posla(posao):
        return []
    kljuc = _norm(posao) + "|" + _norm(vozilo)
    if kljuc not in _AI_KES:
        try:
            _AI_KES[kljuc] = ai.predlozi_dijelove(posao, vozilo) or []
        except Exception:  # noqa: BLE001 — bez AI-a samo nema prijedloga
            return []
    try:
        from .. import aross
        from .integracije import _artikli_mapa
        apross = list(_artikli_mapa(db).values()) if aross.konfigurirano(db) else []
    except Exception:  # noqa: BLE001
        apross = []
    out = []
    for d in _AI_KES[kljuc][:8]:
        if not isinstance(d, dict) or not (d.get("naziv") or "").strip():
            continue
        rijeci = [_norm(w) for w in (d.get("trazi") or [d.get("naziv")]) if _norm(w)]
        # najprije artikl iz naše povijesti (najčešći), pa Apross šifrarnik
        nadjen = max((a for a in povijest if any(w in _norm(a["naziv"]) for w in rijeci)),
                     key=lambda a: a["puta"], default=None)
        try:
            kol = float(d.get("kolicina") or 1)
        except (TypeError, ValueError):
            kol = 1
        if nadjen is not None:
            x = _prijedlog_van(nadjen, nadjen["puta"], "ai")
        else:
            ap = next((a for a in apross if any(w in _norm(a.get("naziv")) for w in rijeci)), None)
            x = {"naziv": (ap or {}).get("naziv") or d["naziv"].strip(), "kataloski": (ap or {}).get("kataloskiBroj"),
                 "sifra": (ap or {}).get("sifra"), "jmj": ((ap or {}).get("jmj") or "kom").lower(),
                 "dobavljac": None, "dobavljac_sifra": None, "cijena": None, "puta": 0, "zadnje": None,
                 "izvor": "ai", "za_gb": False}
        x["kolicina"] = kol if kol > 0 else 1
        x["ai_naziv"] = d["naziv"].strip()
        if not any(_norm(y["naziv"]) == _norm(x["naziv"]) for y in out):
            out.append(x)
    return out


def prijedlozi_za_posao(db: Session, gb: str | None, zadatak_id=None, operacija_id=None, opis=None,
                        s_ai: bool = True, najvise: int = 8) -> list[dict]:
    from collections import Counter, defaultdict
    kat, tekst, nalog = _cilj_posla(db, zadatak_id, operacija_id, opis)
    if not gb and nalog is not None and nalog.vozilo is not None:
        gb = nalog.vozilo.gb
    kljuc_gb = _gb_kljuc(gb)
    cilj = _kontekst(kat, tekst)
    if not cilj[2]:
        return []
    aliasi: dict[str, int] = {}
    povijest = _povijest_artikala(db, aliasi)
    model, isti = _model_vozila(db, kljuc_gb) if kljuc_gb else (None, set())
    bodovi: dict[int, float] = defaultdict(float)
    izvor: dict[int, str] = {}
    kolicine: dict[int, Counter] = defaultdict(Counter)
    puta: Counter = Counter()
    rang = {"gb": 3, "model": 2, "slicno": 1}
    for d in _dogadjaji_poslova(db):
        if nalog is not None and d.get("nalog") == nalog.id:
            continue
        sl = _slicnost_dogadjaja(cilj, d)
        if sl < 0.45:
            continue
        sifra, katal, naziv, _jmj = d["art"]
        idx = next((aliasi[k] for k in _aliasi_artikla(sifra, katal, naziv) if k in aliasi), None)
        if idx is None:
            continue
        gdje = "gb" if kljuc_gb and d["gb"] == kljuc_gb else ("model" if d["gb"] in isti else "slicno")
        bodovi[idx] += sl * rang[gdje]
        puta[idx] += 1
        if rang[gdje] > rang.get(izvor.get(idx), 0):
            izvor[idx] = gdje
        if d["kol"] and d["kol"] > 0:
            kolicine[idx][round(float(d["kol"]), 2)] += 1
    out = []
    for idx in sorted(bodovi, key=lambda i: -bodovi[i])[:najvise]:
        x = _prijedlog_van(povijest[idx], puta[idx], izvor[idx])
        if kolicine[idx]:
            x["kolicina"] = kolicine[idx].most_common(1)[0][0]
        if izvor[idx] == "model":
            x["model"] = model
        out.append(x)
    if len(out) < 3 and s_ai:
        for x in _ai_dijelovi(db, tekst, _opis_vozila(db, kljuc_gb) if kljuc_gb else "", povijest, aliasi):
            if len(out) >= najvise:
                break
            if not any(_norm(y["naziv"]) == _norm(x["naziv"]) for y in out):
                out.append(x)
    return out


@router.get("/operacije")
def otvorene_operacije(gb: str, _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Otvoreni poslovi vozila (zadaci na nalozima koji nisu gotovi) — za odabir u brzoj narudžbi."""
    from ..models import Nalog, StatusNaloga, Vozilo
    k = _gb_kljuc(gb)
    vozila = [v.id for v in db.query(Vozilo).all() if _gb_kljuc(v.gb) == k] if k else []
    if not vozila:
        return []
    nalozi = (db.query(Nalog).filter(Nalog.vozilo_id.in_(vozila),
                                     Nalog.status.notin_([StatusNaloga.gotov, StatusNaloga.zatvoren]))
              .order_by(Nalog.kreiran.desc(), Nalog.id.desc()).all())
    out = []
    for n in nalozi:
        for o in n.operacije:
            if not o.zadaci:
                out.append({"zadatak_id": None, "operacija_id": o.id, "nalog_id": n.id, "nalog_broj": n.broj,
                            "kategorija": o.kategorija, "opis": ""})
            for z in o.zadaci:
                if not z.gotovo:
                    out.append({"zadatak_id": z.id, "operacija_id": o.id, "nalog_id": n.id, "nalog_broj": n.broj,
                                "kategorija": o.kategorija,
                                "opis": re.sub(r"\s*\[naručen dio:[^\]]*\]\s*", " ", z.opis or "", flags=re.I).strip()})
    return out[:20]


@router.get("/prijedlozi")
def prijedlozi(gb: str | None = None, zadatak_id: int | None = None, operacija_id: int | None = None,
               opis: str | None = None, ai: int = 1, stanje: int = 0, nalog_id: int | None = None,
               _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Prijedlozi dijelova za brzu narudžbu (Toni 07.12.2026.):
    - za POSAO (zadatak / operacija / upisani opis) → najviše 8 dijelova koji su išli uz isti ili
      sličan posao (isti GB > isti model > drugdje); nema li povijesti → AI („prijedlog”);
    - bez GB-a i posla (skladište) → 30 najčešćih artikala;
    - GB bez odabranog posla → ništa (prvo se bira posao).
    Svaki prijedlog nosi zadnjeg dobavljača, šifru, zadnju cijenu i uobičajenu količinu.
    `stanje=1` (radni nalog, Toni 17.12.2026.): uz svaki prijedlog odmah i stanje skladišta (`st`)."""
    if zadatak_id or operacija_id or (opis or "").strip():
        out = prijedlozi_za_posao(db, gb, zadatak_id, operacija_id, opis, s_ai=bool(ai))
        return _sa_stanjem(db, out, nalog_id) if stanje else out
    if _gb_kljuc(gb):
        return []
    povijest = _povijest_artikala(db)
    redom = sorted(povijest, key=lambda a: (-(a["puta"] + 2 * a["skladiste"]), a["naziv"].lower()))
    return [_prijedlog_van(a, a["puta"], "skladiste") for a in redom if a["puta"] > 1 or a["skladiste"]][:30]


def _sa_stanjem(db: Session, lista: list[dict], nalog_id: int | None) -> list[dict]:
    """Uz svaki predloženi dio: ima li ga na skladištu (koliko slobodno), koliko bi se uzelo sa
    skladišta, a koliko naručilo, treba li slika za narudžbu i je li već upisan na ovom nalogu."""
    for x in lista:
        try:
            st = provjera_dijela(db, x.get("sifra"), x.get("kataloski"), x.get("naziv"), x.get("kolicina") or 1, nalog_id)
        except Exception:  # noqa: BLE001 — bez stanja se dio i dalje može naručiti
            continue
        if x.get("sifra") is None and st.get("sifra") is not None:
            x["sifra"] = st["sifra"]
        if st.get("cijena") is not None:      # cijena svugdje ista = zadnja nabavna
            x["cijena"] = round(st["cijena"], 2)
        x["st"] = {"apross": st.get("apross"), "ukupno": st.get("ukupno"), "slobodno": st.get("slobodno"),
                   "sa_skladista": st.get("sa_skladista"), "naruciti": st.get("naruciti"),
                   "slika_obavezna": st.get("slika_obavezna"), "slika_razlog": st.get("slika_razlog"),
                   "slika_prag": st.get("slika_prag"),
                   "vec": any(n.get("ovaj_nalog") for n in st.get("naruceno") or []),
                   "uzeto": st.get("uzeto") or 0}
    return lista


_ZD_KES: dict = {"t": 0.0, "mapa": {}}


def _zadnji_dobavljaci(db: Session) -> dict:
    """{šifra: {dobavljac, dobavljac_sifra, datum}} iz uvezene povijesti nabave, keš 5 min
    (pretraga se zove pri svakom tipkanju)."""
    import time
    if time.time() - _ZD_KES["t"] > 300:
        from ..cijene import zadnji_dobavljaci
        _ZD_KES["mapa"], _ZD_KES["t"] = zadnji_dobavljaci(db), time.time()
    return _ZD_KES["mapa"]


@router.get("/artikli")
def artikli_trazi(q: str = "", _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Tražilica dijela za brzu narudžbu: povijest primki/narudžbi + Apross šifrarnik,
    isti artikl spojen (šifra / kataloški), uz zadnjeg dobavljača, cijenu i uobičajenu količinu."""
    s = _norm(q)
    if len(s) < 2:
        return []
    povijest = [a for a in _povijest_artikala(db)
                if s in _norm(a["naziv"]) or s in _norm(a["kataloski"]) or (a["sifra"] and str(a["sifra"]).startswith(s))]
    povijest.sort(key=lambda a: (not _norm(a["naziv"]).startswith(s), -a["puta"]))
    out = [{**_prijedlog_van(a, a["puta"], "povijest")} for a in povijest[:15]]
    # Cijena svugdje ista = zadnja nabavna (Toni 15.12.2026.) — ista funkcija kao pri unosu dijela.
    from ..izdatnica_cijena import ZadnjeCijene
    zc = ZadnjeCijene(db)
    for x in out:
        zn = zc.nadji(x["sifra"], x["kataloski"], x["naziv"])
        if zn is not None:
            x["cijena"] = round(zn["cijena"], 2)
    sifre = {x["sifra"] for x in out if x["sifra"]}
    kat = {_norm(x["kataloski"]) for x in out if x["kataloski"]}
    try:
        from .. import aross
        from .integracije import _artikli_mapa, _cjenik_mapa
        if aross.konfigurirano(db):
            cjenik = _cjenik_mapa(db)
            zadnji = _zadnji_dobavljaci(db)   # kod koga je artikl zadnji put kupljen (uvezena povijest nabave)
            for x in out:   # povijest bez cijene → zadnja nabavna iz Aprossa
                if x["cijena"] is None and x["sifra"] is not None:
                    x["cijena"] = cjenik.get(str(x["sifra"]))
            for a in _artikli_mapa(db).values():
                if len(out) >= 25:
                    break
                sif = a.get("sifra")
                kb = a.get("kataloskiBroj")
                if not (s in _norm(a.get("naziv")) or s in _norm(kb) or str(sif).startswith(s)):
                    continue
                if sif in sifre or (_norm(kb) and _norm(kb) in kat):
                    continue
                zn = zc.nadji(sif, kb, a.get("naziv"))      # ista „zadnja nabavna" kao svugdje
                zd = zadnji.get(sif) or {}
                out.append({"naziv": a.get("naziv") or "", "kataloski": kb, "sifra": sif,
                            "jmj": (a.get("jmj") or "kom").lower(), "dobavljac": zd.get("dobavljac"),
                            "dobavljac_sifra": zd.get("dobavljac_sifra"),
                            "cijena": round(zn["cijena"], 2) if zn is not None else cjenik.get(str(sif)),
                            "kolicina": 1, "puta": 0, "zadnje": zd.get("datum"),
                            "izvor": "apross", "za_gb": False})
    except Exception:  # Apross nedostupan → samo povijest
        pass
    return out


# --- Stanje predloženog dijela (Toni 08.12.2026.) --------------------------------
# Na radnom nalogu (ured/poslovođa/skladište — NE mehaničarska stranica) klik na predloženi
# dio pokaže: koliko ga je na stanju (Apross), na kojoj polici (inventura), je li već naručen
# i kad, i je li dio koji je stigao rezerviran za drugi nalog. Premalo → „Naruči".
_STANJE_KES: dict = {"t": 0.0, "mapa": None}


def _apross_stanje(db: Session) -> dict | None:
    """{šifra: [(skladište, stanje)]} iz Aprossa, keš 2 min (jedan poziv za cijeli šifrarnik)."""
    import time
    from .. import aross
    if not aross.konfigurirano(db):
        return None
    if _STANJE_KES["mapa"] is not None and time.time() - _STANJE_KES["t"] < 120:
        return _STANJE_KES["mapa"]
    from .integracije import _na_broj
    mapa: dict[int, list] = {}
    for s in aross.artikli_stanje(db) or []:
        naziv = s.get("nazivSkladista") or f"{s.get('sifraSkladista')}"
        for a in (s.get("artikli") or []):
            st = _na_broj(a.get("stanje"))
            if st and a.get("sifraArtikla") is not None:
                mapa.setdefault(int(a["sifraArtikla"]), []).append((naziv, st))
    _STANJE_KES.update(t=time.time(), mapa=mapa)
    return mapa


def _stanje_dijela(db: Session, sifra: int | None, kataloski: str | None, naziv: str | None,
                   nalog_id: int | None = None) -> dict:
    """Stanje dijela: Apross zaliha (po šifri; šifra se nalazi po KATALOŠKOM broju), polica iz
    inventure, otvorene narudžbe istog dijela i količina rezervirana za druge naloge
    (stiglo-a-neugrađeno + čeka izdavanje sa skladišta). `slobodno` = stanje − rezervirano."""
    from ..models import InventuraStavka, Nalog, StatusNaloga
    artikl_naziv = None
    try:
        from .. import aross
        from .integracije import _artikli_mapa
        if aross.konfigurirano(db):
            k = _norm(kataloski)
            for a in _artikli_mapa(db).values():
                if a.get("sifra") is None:
                    continue
                if sifra is not None:
                    if str(a["sifra"]) == str(sifra):
                        artikl_naziv = a.get("naziv")
                        break
                elif k and _norm(a.get("kataloskiBroj")) == k:
                    # šifra iz kataloškog broja (Apross šifrarnik) kad je unos nema
                    sifra, artikl_naziv = int(a["sifra"]), a.get("naziv")
                    break
    except Exception:  # noqa: BLE001 — bez Aprossa samo bez šifre
        pass
    out: dict = {"sifra": sifra, "artikl_naziv": artikl_naziv, "apross": False, "stanje": None,
                 "skladista": [], "police": [], "naruceno": [], "rezervirano": [], "uzeto": 0.0}
    try:
        mapa = _apross_stanje(db)
        if mapa is not None:
            out["apross"] = True
            if sifra is not None:
                sk = mapa.get(int(sifra), [])
                out["skladista"] = [{"naziv": n, "stanje": s} for n, s in sk]
                out["stanje"] = round(sum(s for _, s in sk), 2)
    except Exception:  # noqa: BLE001 — Apross nedostupan: ostalo se i dalje prikaže
        out["apross_greska"] = True
    if sifra is not None:
        out["police"] = [{"regal": i.regal.oznaka if i.regal else None, "polica": i.polica,
                          "kolicina": i.kolicina, "upisano": i.upisano.isoformat() if i.upisano else None}
                         for i in db.query(InventuraStavka).filter(InventuraStavka.sifra == int(sifra)).all()
                         if (i.kolicina or 0) > 0]
    # narudžbe istog artikla (šifra / kataloški / naziv)
    trazi = set(_aliasi_artikla(sifra, kataloski, naziv))
    otvoreni = {n.id: n for n in db.query(Nalog).filter(
        Nalog.status.notin_([StatusNaloga.gotov, StatusNaloga.zatvoren])).all()}
    for n in db.query(NarudzbaDio).order_by(NarudzbaDio.id.desc()).limit(3000).all():
        if not trazi or not trazi & set(_aliasi_artikla(n.sifra, n.kataloski, n.naziv)):
            continue
        ovaj = bool(nalog_id) and n.nalog_id == nalog_id
        red = {"id": n.id, "nalog_id": n.nalog_id, "nalog_broj": n.nalog.broj if n.nalog else None,
               "gb": n.vozilo_gb or None, "skladiste": bool(n.skladiste), "status": n.status,
               "kolicina": n.kolicina, "jmj": n.jmj, "dobavljac": n.dobavljac,
               "trazeno": n.trazeno.isoformat() if n.trazeno else None,
               "naruceno_kad": n.naruceno.isoformat() if n.naruceno else None,
               "stiglo_kad": n.stiglo.isoformat() if n.stiglo else None,
               "rok": n.rok.isoformat() if n.rok else None, "ovaj_nalog": ovaj}
        if n.status in ("trazeno", "naruceno", "djelomicno") or (n.status == "za_izdati" and ovaj):
            out["naruceno"].append(red)
        elif n.status == "za_izdati":
            out["rezervirano"].append(red)   # čeka izdavanje sa skladišta na drugom nalogu
        elif n.status == "izdano" and ovaj:
            out["uzeto"] = round(out["uzeto"] + (n.kolicina or 0), 4)   # već uzeto sa skladišta na ovaj nalog
        elif (n.status == "stiglo" and n.nalog_id and n.nalog_id != nalog_id and n.nalog_id in otvoreni
              and _faza(n)["faza"] == "stiglo"):
            out["rezervirano"].append(red)   # stiglo za drugi (otvoreni) nalog, još nije ugrađeno
    # Slobodno = ukupno − rezervirano za druge − već upisano za izdati na OVOM nalogu
    #            − izdano na naloge, a Apross to još nije skinuo sa stanja (izdatnica ide u Apross
    #              tek nakon zatvaranja naloga; inače bi se isti komad nudio dvaput).
    rez = sum((x["kolicina"] or 0) for x in out["rezervirano"])
    rez += sum((x["kolicina"] or 0) for x in out["naruceno"] if x["status"] == "za_izdati")
    out["izdano_ceka"] = 0.0
    if sifra is not None:
        from ..models import Izdatnica
        out["izdano_ceka"] = round(sum((i.kolicina or 0) for i in db.query(Izdatnica).filter(
            Izdatnica.artikl_sifra == int(sifra), Izdatnica.apross_broj.is_(None)).all()), 4)
        rez += out["izdano_ceka"]
    out["naruceno"] = out["naruceno"][:10]
    out["rezervirano"] = out["rezervirano"][:10]
    na_polici = sum((x["kolicina"] or 0) for x in out["police"])
    # Apross ne javlja stanje (nedostupan / nema šifre) → brojka s police iz inventure.
    ukupno = out["stanje"] if out["stanje"] is not None else (na_polici if na_polici > 0 else None)
    out["ukupno"] = ukupno
    out["slobodno"] = None if ukupno is None else max(0.0, round(ukupno - rez, 4))
    return out


def provjera_dijela(db: Session, sifra: int | None, kataloski: str | None, naziv: str | None,
                    kolicina: float | None = 1, nalog_id: int | None = None) -> dict:
    """Stanje dijela + cijena + pravilo slike + podjela tražene količine:
    `sa_skladista` (ima na stanju → izdati) i `naruciti` (čega nema → popis za narudžbu)."""
    from ..dio_provjera import pravilo_slike
    out = _stanje_dijela(db, sifra, kataloski, naziv, nalog_id)
    out.update(pravilo_slike(db, out["sifra"], kataloski,
                             " ".join(x for x in (naziv, out.get("artikl_naziv")) if x)))
    try:
        treba = float(kolicina or 0)
    except (TypeError, ValueError):
        treba = 0.0
    treba = treba if treba > 0 else 1.0
    sa = min(out["slobodno"] or 0.0, treba) if out["sifra"] else 0.0
    out.update(treba=treba, sa_skladista=round(sa, 4), naruciti=round(treba - sa, 4))
    return out


@router.get("/stanje-dijela")
def stanje_dijela(sifra: int | None = None, kataloski: str | None = None, naziv: str | None = None,
                  nalog_id: int | None = None, kolicina: float | None = None, gb: str | None = None,
                  korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    """Provjera pri unosu dijela. `gb` umjesto `nalog_id` kad se dio upisuje s Nabave.
    Skladištar / poslovođa / voditelj: stanje, polica, cijena, pravilo slike.
    Mehaničar: SAMO treba li slika — ništa o skladištu, cijeni ni dobavljaču (Toni 15.12.2026.)."""
    if nalog_id is None and (gb or "").strip():
        from ..izdatnice_auto import nalog_za_gb
        n = nalog_za_gb(db, gb.strip())
        nalog_id = n.id if n is not None else None
    out = provjera_dijela(db, sifra, kataloski, naziv, kolicina, nalog_id)
    if korisnik.uloga not in _URED:
        return {k: out.get(k) for k in ("potrosno", "slika_obavezna", "slika_razlog", "slika_prag")}
    return out


class SaSkladistaIn(BaseModel):
    kolicina: float | None = None      # koliko izdati sa skladišta; prazno = koliko ima (najviše traženo)


@router.post("/{nid}/sa-skladista")
def odluka_sa_skladista(nid: int, p: SaSkladistaIn | None = None, korisnik: Korisnik = Depends(skladiste),
                        db: Session = Depends(get_db)):
    """SKLADIŠTAR odlučuje za traženi dio: ima ga na stanju → toliko ide u „Za izdati na vozilo",
    ostatak ostaje na popisu „Za naručiti". Ništa se ne izdaje ovdje — izdavanje je zaseban klik
    „Izdano" (ili „Nema ga na polici → naruči" ako ga na polici ipak nema)."""
    n = db.get(NarudzbaDio, nid)
    if not n:
        raise HTTPException(status_code=404, detail="Narudžba ne postoji")
    if n.status != "trazeno" or not n.nalog_id or n.skladiste:
        raise HTTPException(status_code=409, detail="Ovaj dio nije na popisu za naručiti za vozilo.")
    info = provjera_dijela(db, n.sifra, n.kataloski, n.naziv, n.kolicina, n.nalog_id)
    sifra = n.sifra or info["sifra"]
    if not sifra:
        raise HTTPException(status_code=400, detail="Dio nema šifru artikla — ne može se izdati sa skladišta.")
    ukupno = float(n.kolicina or 0)
    kol = float(p.kolicina) if p is not None and p.kolicina else float(info["sa_skladista"] or 0)
    kol = min(kol, ukupno)
    slobodno = info["slobodno"]
    if kol <= 0 or slobodno is None or kol > slobodno + 1e-9:
        raise HTTPException(status_code=409,
                            detail="Na skladištu više nema toliko tog dijela — provjeri stanje ponovno.")
    if not n.naziv and info.get("artikl_naziv"):
        n.naziv = info["artikl_naziv"]
    n.sifra = sifra
    if ukupno - kol <= 1e-9:
        n.status, n.obradio_id = "za_izdati", korisnik.id
        redovi = [n]
    else:
        izd = NarudzbaDio(nalog_id=n.nalog_id, vozilo_gb=n.vozilo_gb, naziv=n.naziv, kataloski=n.kataloski,
                          sifra=sifra, jmj=n.jmj, napomena=n.napomena, fotografije=n.fotografije,
                          trazio_id=n.trazio_id, zadatak_id=n.zadatak_id, trazeno=n.trazeno,
                          kolicina=round(kol, 4), status="za_izdati", obradio_id=korisnik.id)
        n.kolicina = round(ukupno - kol, 4)
        db.add(izd)
        redovi = [izd, n]
    db.commit()
    reg = _reg_mapa(db)
    return {"redovi": [_out(x, reg) for x in redovi]}


@router.post("/{nid}/izdaj")
def izdaj_sa_skladista(nid: int, korisnik: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Skladištar JEDNIM KLIKOM potvrđuje izdavanje dijela koji čeka izdavanje sa skladišta:
    nastaje izdatnica na nalogu (vozilo = GB naloga); u Apross ide postojećim tokom izdatnica."""
    from ..models import Nalog
    n = db.get(NarudzbaDio, nid)
    if not n:
        raise HTTPException(status_code=404, detail="Narudžba ne postoji")
    nalog = db.get(Nalog, n.nalog_id) if n.nalog_id else None
    if n.status == "stiglo" and n.primka_id is not None and n.primka_idx is not None:
        # Naručeni dio je stigao (primka) → isti klik: izdatnica na nalogu + razduženje primke
        # (isto što i „✓ Ugrađeno" na nalogu, samo s popisa skladištara).
        from ..izdatnice_auto import ugradi
        if nalog is None:
            raise HTTPException(status_code=400, detail="Dio nije vezan na radni nalog.")
        try:
            ugradi(db, nalog, n.primka_id, n.primka_idx, None, korisnik)
        except (LookupError, ValueError):
            raise HTTPException(status_code=409, detail="Ovaj dio je već izdan ili ga na primki više nema.")
        n.obradio_id = korisnik.id
        db.commit()
        db.refresh(n)
        return _out(n)
    if n.status != "za_izdati":
        raise HTTPException(status_code=409, detail="Ovaj dio ne čeka izdavanje sa skladišta.")
    if nalog is None:
        raise HTTPException(status_code=400, detail="Dio nije vezan na radni nalog.")
    if not n.sifra:
        raise HTTPException(status_code=400, detail="Dio nema šifru artikla — ne može se izdati sa skladišta.")
    _izdaj_red(db, n, nalog, korisnik)
    db.commit()
    db.refresh(n)
    return _out(n)


def _izdaj_red(db: Session, n: NarudzbaDio, nalog, korisnik: Korisnik) -> None:
    """Dio koji čeka izdavanje sa skladišta → izdatnica na nalogu (bez commita)."""
    from ..izdatnica_cijena import popuni
    from ..models import Izdatnica
    stanje = _stanje_dijela(db, n.sifra, n.kataloski, n.naziv)
    naziv = (stanje.get("artikl_naziv") or n.naziv or n.kataloski or "").strip()[:200]
    i = Izdatnica(nalog_id=nalog.id, vozilo_gb=((nalog.vozilo.gb if nalog.vozilo else "") or n.vozilo_gb or ""),
                  artikl_sifra=n.sifra, artikl_naziv=naziv, kataloski=n.kataloski, jmj=(n.jmj or "kom"),
                  kolicina=float(n.kolicina or 1), kreirao_id=korisnik.id)
    popuni(db, i)
    db.add(i)
    db.flush()
    n.status, n.izdatnica_id, n.obradio_id = "izdano", i.id, korisnik.id


# --- Automatsko spajanje otpremnice s otvorenim narudžbama --------------------
def _norm(s: str | None) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", t)


def _gb_kljuc(gb) -> str:
    return re.sub(r"^0+(?=\d)", "", re.sub(r"\s+", "", str(gb or "").upper()))


def _kataloski_iz(artikl: str) -> str | None:
    m = re.findall(r"\(([^()]+)\)\s*$", artikl or "")
    return m[-1].strip() if m else None


def _rijeci(s: str | None) -> set[str]:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return {w for w in re.split(r"[^a-z0-9]+", t) if len(w) >= 3}


def _isti_dobavljac(n: NarudzbaDio, sifra: int | None, naziv: str | None) -> bool:
    if sifra and n.dobavljac_sifra:
        return int(sifra) == int(n.dobavljac_sifra)
    a, b = _rijeci(naziv) - {"d.o.o", "doo"}, _rijeci(n.dobavljac) - {"doo"}
    return bool(a & b)


def ocjena_spajanja(stavka: dict, n: NarudzbaDio, dob_sifra: int | None = None,
                    dob_naziv: str | None = None) -> tuple[int, str]:
    """Koliko stavka otpremnice liči na narudžbu (0 = ne). Vraća (bodovi, razlog)."""
    art = str(stavka.get("artikl") or "")
    razlozi, bod = [], 0
    if stavka.get("sifra") and n.sifra and int(stavka["sifra"]) == int(n.sifra):
        bod += 100
        razlozi.append("ista šifra")
    kat_n = _norm(n.kataloski)
    if len(kat_n) >= 4 and (kat_n in _norm(art) or kat_n == _norm(_kataloski_iz(art))):
        bod += 80
        razlozi.append("isti kataloški broj")
    zajednicke = _rijeci(art) & _rijeci(f"{n.naziv} {n.kataloski or ''}")
    if zajednicke:
        rn = _rijeci(n.naziv) or {""}
        if len(zajednicke) >= 2 or len(zajednicke) / len(rn) >= 0.5:
            bod += 15 * min(len(zajednicke), 4)
            razlozi.append("sličan naziv")
    if not bod:
        return 0, ""
    if (n.dobavljac or n.dobavljac_sifra) and (dob_sifra or dob_naziv):
        if _isti_dobavljac(n, dob_sifra, dob_naziv):
            bod += 20
            razlozi.append("isti dobavljač")
        else:
            bod -= 30
    try:
        if abs(float(stavka.get("kolicina") or 0) - _otvoreno(n)) < 1e-9:
            bod += 5
            razlozi.append("ista količina")
    except (TypeError, ValueError):
        pass
    return bod, ", ".join(razlozi)


def _otvoreno(n: NarudzbaDio) -> float:
    return max(0.0, round((n.kolicina or 0) - (n.kolicina_stiglo or 0), 4))


_PRAG_SPAJANJA = 30


class SpajanjeStavka(BaseModel):
    artikl: str = ""
    kolicina: float = 1
    sifra: int | None = None


class SpajanjeIn(BaseModel):
    dobavljac: str | None = None
    dobavljac_sifra: int | None = None
    stavke: list[SpajanjeStavka]
    iskljuci: list[int] = []      # narudžbe već vezane na ovu primku (ne nuditi ponovno)


@router.post("/prijedlog-spajanja")
def prijedlog_spajanja(p: SpajanjeIn, _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Pročitana otpremnica → za svaku stavku otvorene narudžbe koje joj odgovaraju
    (dobavljač + šifra/kataloški/naziv + količina). Jedna stavka može pokriti više
    narudžbi (npr. 4 kom: 2 za GB 174, 2 za GB 201); svaka narudžba ide samo jednoj
    stavci. Skladištar prijedlog potvrdi na ekranu — ovdje se ništa ne sprema."""
    otvorene = (db.query(NarudzbaDio)
                .filter(NarudzbaDio.status.in_(("trazeno", "naruceno", "djelomicno")))
                .all())
    otvorene = [n for n in otvorene if n.id not in set(p.iskljuci or []) and _otvoreno(n) > 0]
    parovi = []
    for i, s in enumerate(p.stavke):
        for n in otvorene:
            bod, razlog = ocjena_spajanja(s.model_dump(), n, p.dobavljac_sifra, p.dobavljac)
            if bod >= _PRAG_SPAJANJA:
                parovi.append((bod, i, n, razlog))
    parovi.sort(key=lambda x: (-x[0], x[2].naruceno or x[2].trazeno))
    ostatak = {i: float(s.kolicina or 0) for i, s in enumerate(p.stavke)}
    uzete: set[int] = set()
    out = []
    for bod, i, n, razlog in parovi:
        if n.id in uzete or ostatak[i] <= 1e-9:
            continue
        kol = round(min(ostatak[i], _otvoreno(n)), 4)
        ostatak[i] = round(ostatak[i] - kol, 4)
        uzete.add(n.id)
        out.append({"idx": i, "narudzba_id": n.id, "kolicina": kol, "bodovi": bod, "razlog": razlog,
                    "gb": None if n.skladiste else (n.vozilo_gb or None), "skladiste": bool(n.skladiste),
                    "naziv": n.naziv or n.kataloski or "", "kataloski": n.kataloski,
                    "naruceno_kolicina": n.kolicina, "dobavljac": n.dobavljac,
                    "sigurno": bod >= 80})
    out.sort(key=lambda x: (x["idx"], -x["bodovi"]))
    return out


# --- Rok isporuke: podsjetnik skladištaru kad narudžba kasni -------------------
def kasne(db: Session, danas: date | None = None) -> list[NarudzbaDio]:
    """Otvorene narudžbe kojima je prošao rok, a za danas još nije poslan podsjetnik."""
    danas = danas or _danas_hr()
    red = (db.query(NarudzbaDio)
           .filter(NarudzbaDio.status.in_(("naruceno", "djelomicno")), NarudzbaDio.rok.isnot(None),
                   NarudzbaDio.rok < danas).all())
    return [n for n in red if n.kasni_javljeno != danas]


def tekst_kasni(redovi: list[NarudzbaDio], danas: date | None = None, jezik: str | None = None) -> str:
    """„Kasni: 2× pločice (GB 438) od CIAK TRUCK — 3 dana. Zovi dobavljača." (jedna poruka za sve)
    — na jeziku skladištara (Toni 07.12.2026.: na odabranom jeziku SVE)."""
    from ..poruke import tekst
    dijelovi = []
    for n in redovi:
        sto = f"{_kol(n)} {n.naziv or n.kataloski or '—'}"
        za = tekst(jezik, "kasni_skladiste") if n.skladiste or not n.vozilo_gb else f"GB {n.vozilo_gb}"
        d = _kasni_dana(n, danas) or 0
        dijelovi.append(tekst(jezik, "kasni_red_dan" if d == 1 else "kasni_red_dana", sto=sto, za=za,
                              dob=n.dobavljac or tekst(jezik, "kasni_dobavljac"), d=d))
    return tekst(jezik, "kasni_poruka", redovi="; ".join(dijelovi))


def _kol(n: NarudzbaDio) -> str:
    k = _otvoreno(n) if n.status == "djelomicno" else (n.kolicina or 1)
    return f"{k:g}×"
