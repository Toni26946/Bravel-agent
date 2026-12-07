"""Narudžbe dijelova — iz radnog naloga se upiše što treba naručiti (može i slika
dijela). Skladištar ih vidi skupno u kartici „Narudžbe" i označava naručeno/stiglo.

status: trazeno → naruceno → stiglo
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


def _faza(n: NarudzbaDio) -> dict:
    """Gdje je dio u lancu: trazeno → naruceno → stiglo (primka) → ugradjeno (izdatnica na
    nalogu, „✓ Ugrađeno") → apross (izdatnica poslana u Apross). (Toni 02.12.2026.)"""
    out = {"faza": n.status, "ugradjeno": 0.0, "apross_broj": None, "ugradjeno_kad": None}
    if not (n.primka_id is not None and n.primka_idx is not None):
        return out
    from sqlalchemy.orm import object_session
    from ..models import Izdatnica
    db = object_session(n)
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


def _out(n: NarudzbaDio) -> dict:
    return {
        **_faza(n),
        **_posao(n),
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
    return [_out(x) for x in red]


@router.post("/nalog/{nalog_id}", status_code=201)
def dodaj(nalog_id: int, p: NarudzbaIn, korisnik: Korisnik = Depends(trenutni_korisnik),
          db: Session = Depends(get_db)):
    nalog = _dohvati_ovlasten(db, nalog_id, korisnik)
    return _kreiraj(db, nalog, p, korisnik)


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
    return _kreiraj(db, nalog, p, korisnik, zadatak_id)


def _kreiraj(db: Session, nalog, p: NarudzbaIn, korisnik: Korisnik, zadatak_id: int | None = None) -> dict:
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
    n = NarudzbaDio(
        nalog_id=nalog_id, vozilo_gb=gb, naziv=naziv, kataloski=kataloski,
        kolicina=float(p.kolicina), jmj=(p.jmj or "kom"), napomena=napomena,
        fotografije=(foto or None),
        status="trazeno", trazio_id=korisnik.id, zadatak_id=zadatak_id,
    )
    db.add(n)
    db.commit()
    db.refresh(n)
    return _out(n)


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
    return [_out(x) for x in red]


@router.post("/{nid}/status")
def postavi_status(nid: int, p: StatusIn, korisnik: Korisnik = Depends(skladiste),
                   db: Session = Depends(get_db)):
    n = db.get(NarudzbaDio, nid)
    if not n:
        raise HTTPException(status_code=404, detail="Narudžba ne postoji")
    if p.status not in _STATUSI:
        raise HTTPException(status_code=400, detail="Nepoznat status")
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
        if not gb and not s.skladiste:
            raise HTTPException(status_code=400, detail="Za svaki dio upiši GB vozila ili odaberi 📦 skladište.")
        nalog = None
        if gb:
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
        )
        db.add(n)
        novi.append(n)
    db.commit()
    for n in novi:
        db.refresh(n)
    return [_out(n) for n in novi]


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


@router.get("/prijedlozi")
def prijedlozi(gb: str | None = None, _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Prijedlozi dijelova za brzu narudžbu: što je već naručivano/primano ZA TAJ GB, pa
    najčešće naručivano općenito (povijest primki i narudžbi). Najviše 12."""
    from ..models import Primka
    kljuc_gb = _gb_kljuc(gb)
    za_gb: dict[str, dict] = {}
    opce: dict[str, dict] = {}

    def dodaj(cilj, naziv, kataloski, sifra, jmj, dobavljac, dobavljac_sifra):
        naziv = (naziv or "").strip()
        if not (naziv or kataloski):
            return
        k = str(sifra) if sifra else _norm(kataloski or naziv)
        x = cilj.setdefault(k, {"naziv": naziv, "kataloski": kataloski, "sifra": sifra, "jmj": jmj or "kom",
                                "dobavljac": dobavljac, "dobavljac_sifra": dobavljac_sifra, "puta": 0})
        x["puta"] += 1

    for p in db.query(Primka).order_by(Primka.id.desc()).limit(400).all():
        for s in (p.stavke or []):
            if not isinstance(s, dict):
                continue
            art = str(s.get("artikl") or "")
            kat = _kataloski_iz(art)
            naziv = re.sub(r"\s*\([^()]*\)\s*$", "", art).strip()
            args = (naziv, kat, s.get("sifra"), s.get("jedinica"), p.dobavljac, p.dobavljac_sifra)
            dodaj(opce, *args)
            if kljuc_gb and any(_gb_kljuc(z.get("gb")) == kljuc_gb for z in (s.get("za") or []) if isinstance(z, dict)):
                dodaj(za_gb, *args)
    for n in db.query(NarudzbaDio).order_by(NarudzbaDio.id.desc()).limit(400).all():
        args = (n.naziv, n.kataloski, n.sifra, n.jmj, n.dobavljac, n.dobavljac_sifra)
        dodaj(opce, *args)
        if kljuc_gb and _gb_kljuc(n.vozilo_gb) == kljuc_gb:
            dodaj(za_gb, *args)
    out = [{**x, "za_gb": True} for x in sorted(za_gb.values(), key=lambda x: -x["puta"])]
    vec = {str(x["sifra"]) if x["sifra"] else _norm(x["kataloski"] or x["naziv"]) for x in out}
    for x in sorted(opce.values(), key=lambda x: -x["puta"]):
        k = str(x["sifra"]) if x["sifra"] else _norm(x["kataloski"] or x["naziv"])
        if k not in vec and x["puta"] > 1:
            out.append({**x, "za_gb": False})
    return out[:12]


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
