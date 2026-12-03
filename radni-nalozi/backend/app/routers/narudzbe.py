"""Narudžbe dijelova — iz radnog naloga se upiše što treba naručiti (može i slika
dijela). Skladištar ih vidi skupno u kartici „Narudžbe" i označava naručeno/stiglo.

status: trazeno → naruceno → stiglo
"""
import re
from datetime import datetime, timezone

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

_STATUSI = ("trazeno", "naruceno", "stiglo")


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


def _out(n: NarudzbaDio) -> dict:
    return {
        **_faza(n),
        **_posao(n),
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


def uskladi_s_primkom(db: Session, p) -> None:
    """Primka spremljena/izmijenjena → narudžbe navedene u rasporedu stavki („za" s
    `narudzba_id`) postaju „stiglo" i vežu se na primku; GB retka = GB narudžbe.
    Narudžba koja je maknuta s primke vraća se na „naručeno". (Toni 02.12.2026.)"""
    sad = datetime.now(timezone.utc)
    vezane: dict[int, int] = {}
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
                    vezane[n.id] = idx
                    gb = n.vozilo_gb or None
                    if z.get("gb") != gb or z.get("skladiste"):
                        z = {**z, "gb": gb, "skladiste": False}
                        promjena = True
            nova.append(z)
        if promjena:
            stavke[idx] = {**s, "za": nova}
            mijenjano = True
    if mijenjano:
        p.stavke = stavke
    for nid, idx in vezane.items():
        n = db.get(NarudzbaDio, nid)
        n.status = "stiglo"
        n.naruceno = n.naruceno or sad
        n.stiglo = n.stiglo or sad
        n.primka_id, n.primka_idx = p.id, idx
    if p.id is not None:
        for n in db.query(NarudzbaDio).filter(NarudzbaDio.primka_id == p.id).all():
            if n.id not in vezane:
                n.primka_id = n.primka_idx = None
                n.stiglo = None
                n.status = "naruceno" if n.naruceno else "trazeno"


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
    _dohvati_ovlasten(db, n.nalog_id, korisnik)   # mora imati pristup nalogu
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
    else:   # trazeno — vraćanje na početak
        n.naruceno = None
        n.stiglo = None
    n.obradio_id = korisnik.id
    db.commit()
    db.refresh(n)
    return _out(n)
