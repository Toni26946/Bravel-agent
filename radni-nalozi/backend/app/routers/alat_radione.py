"""ALAT RADIONE — svakodnevni alat radione s evidencijom popravaka
(WhatsApp prijava Veljka #720, 11.12.2026.).

„Napravi mi da mogu evidentirati još i dodatni alat koji se svakodnevno koristi u radioni.
Da ga imam na listi pod nazivom i slikom te da mogu pratiti eventualne popravke tog alata."

- Popis alata: naziv, slika, napomena. Alat se ne briše nego makne s popisa (povijest ostaje).
- Popravak: datum slanja, što je bilo, tko/gdje popravlja. Dok popravak nije zatvoren,
  alat je „Na popravku"; „Popravljeno" upiše datum povrata i što je napravljeno.
- Za razliku od specijalnog alata, ovaj alat se ne zadužuje po radniku.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import zahtijevaj_uloge
from ..database import get_db
from ..models import AlatRadione, AlatRadionePopravak, Korisnik, Uloga
from ..storage import spremi_sliku

router = APIRouter(prefix="/alat-radione", tags=["alat-radione"])

# Isti pristup kao „Alat radnika" i „Specijalni alat": voditelj, poslovođa i skladištar.
pristup = zahtijevaj_uloge(Uloga.voditelj, Uloga.poslovodja, Uloga.skladistar)


def _datum(s: str | None, zadano: date | None = None) -> date | None:
    """„2026-12-11" → date; prazno → zadano. Datum u budućnosti nema smisla."""
    s = (s or "").strip()
    if not s:
        return zadano
    try:
        d = date.fromisoformat(s[:10])
    except ValueError:
        raise HTTPException(status_code=400, detail="Neispravan datum")
    if d > date.today():
        raise HTTPException(status_code=400, detail="Datum ne može biti u budućnosti")
    return d


def _popravak_out(p: AlatRadionePopravak) -> dict:
    return {
        "id": p.id,
        "alat_id": p.alat_id,
        "poslano": p.poslano.isoformat() if p.poslano else None,
        "opis": p.opis,
        "serviser": p.serviser,
        "vraceno": p.vraceno.isoformat() if p.vraceno else None,
        "sto_napravljeno": p.sto_napravljeno,
        "upisao": p.upisao,
        "zatvorio": p.zatvorio,
    }


def _popravci(db: Session, alat_id: int) -> list[AlatRadionePopravak]:
    return list(db.execute(
        select(AlatRadionePopravak)
        .where(AlatRadionePopravak.alat_id == alat_id)
        .order_by(AlatRadionePopravak.poslano.desc(), AlatRadionePopravak.id.desc())
    ).scalars().all())


def _out(db: Session, a: AlatRadione) -> dict:
    pp = _popravci(db, a.id)
    otvoren = next((p for p in pp if p.vraceno is None), None)
    return {
        "id": a.id,
        "naziv": a.naziv,
        "napomena": a.napomena,
        "slika": a.slika,
        "aktivan": a.aktivan,
        "broj_popravaka": len(pp),
        "na_popravku": _popravak_out(otvoren) if otvoren else None,   # None = alat je ispravan
        "zadnji_popravak": _popravak_out(pp[0]) if pp else None,
    }


def _alat(db: Session, alat_id: int) -> AlatRadione:
    a = db.get(AlatRadione, alat_id)
    if not a:
        raise HTTPException(status_code=404, detail="Alat ne postoji")
    return a


@router.get("")
def popis(
    svi: bool = Query(default=False, description="True = i alat maknut s popisa"),
    db: Session = Depends(get_db),
    _: Korisnik = Depends(pristup),
):
    q = select(AlatRadione)
    if not svi:
        q = q.where(AlatRadione.aktivan.is_(True))
    q = q.order_by(AlatRadione.naziv, AlatRadione.id)
    return [_out(db, a) for a in db.execute(q).scalars().all()]


@router.post("", status_code=201)
def dodaj(
    naziv: str = Form(...),
    napomena: str | None = Form(default=None),
    slika: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    korisnik: Korisnik = Depends(pristup),
):
    naziv = (naziv or "").strip()
    if not naziv:
        raise HTTPException(status_code=400, detail="Upiši naziv alata")
    a = AlatRadione(
        naziv=naziv[:200],
        napomena=(napomena or "").strip() or None,
        slika=spremi_sliku(slika) if slika is not None and slika.filename else None,
        kreirao=korisnik.ime,
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return _out(db, a)


@router.put("/{alat_id}")
def uredi(
    alat_id: int,
    naziv: str = Form(...),
    napomena: str | None = Form(default=None),
    db: Session = Depends(get_db),
    _: Korisnik = Depends(pristup),
):
    a = _alat(db, alat_id)
    naziv = (naziv or "").strip()
    if not naziv:
        raise HTTPException(status_code=400, detail="Upiši naziv alata")
    a.naziv = naziv[:200]
    a.napomena = (napomena or "").strip() or None
    db.commit()
    db.refresh(a)
    return _out(db, a)


@router.post("/{alat_id}/slika")
def postavi_sliku(
    alat_id: int,
    slika: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: Korisnik = Depends(pristup),
):
    a = _alat(db, alat_id)
    a.slika = spremi_sliku(slika)
    db.commit()
    db.refresh(a)
    return _out(db, a)


@router.post("/{alat_id}/popravak", status_code=201)
def na_popravak(
    alat_id: int,
    opis: str = Form(...),
    serviser: str | None = Form(default=None),
    datum: str | None = Form(default=None),
    db: Session = Depends(get_db),
    korisnik: Korisnik = Depends(pristup),
):
    """Alat je otišao na popravak (ili se popravlja u radioni)."""
    a = _alat(db, alat_id)
    if not a.aktivan:
        raise HTTPException(status_code=400, detail="Alat je maknut s popisa")
    opis = (opis or "").strip()
    if not opis:
        raise HTTPException(status_code=400, detail="Upiši što je alatu")
    if any(p.vraceno is None for p in _popravci(db, a.id)):
        raise HTTPException(status_code=400, detail="Alat je već na popravku")
    db.add(AlatRadionePopravak(
        alat_id=a.id,
        poslano=_datum(datum, date.today()),
        opis=opis,
        serviser=(serviser or "").strip()[:200] or None,
        upisao=korisnik.ime,
    ))
    db.commit()
    db.refresh(a)
    return _out(db, a)


@router.post("/{alat_id}/popravljeno")
def popravljeno(
    alat_id: int,
    sto_napravljeno: str | None = Form(default=None),
    datum: str | None = Form(default=None),
    db: Session = Depends(get_db),
    korisnik: Korisnik = Depends(pristup),
):
    """Alat je vraćen ispravan — zatvara otvoreni popravak."""
    a = _alat(db, alat_id)
    otvoren = next((p for p in _popravci(db, a.id) if p.vraceno is None), None)
    if otvoren is None:
        return _out(db, a)                 # nije bio na popravku — ništa novo
    d = _datum(datum, date.today())
    if d < otvoren.poslano:
        raise HTTPException(status_code=400, detail="Datum povrata je prije datuma slanja")
    otvoren.vraceno = d
    otvoren.sto_napravljeno = (sto_napravljeno or "").strip() or None
    otvoren.zatvorio = korisnik.ime
    db.commit()
    db.refresh(a)
    return _out(db, a)


@router.get("/{alat_id}/popravci")
def popravci(alat_id: int, db: Session = Depends(get_db), _: Korisnik = Depends(pristup)):
    """Svi popravci alata (najnoviji prvi)."""
    _alat(db, alat_id)
    return [_popravak_out(p) for p in _popravci(db, alat_id)]


@router.post("/{alat_id}/makni")
def makni(alat_id: int, db: Session = Depends(get_db), _: Korisnik = Depends(pristup)):
    """Makni alat s popisa (otpisan/izgubljen). Ništa se ne briše."""
    a = _alat(db, alat_id)
    a.aktivan = False
    db.commit()
    db.refresh(a)
    return _out(db, a)


@router.post("/{alat_id}/vrati-na-popis")
def vrati_na_popis(alat_id: int, db: Session = Depends(get_db), _: Korisnik = Depends(pristup)):
    a = _alat(db, alat_id)
    a.aktivan = True
    db.commit()
    db.refresh(a)
    return _out(db, a)
