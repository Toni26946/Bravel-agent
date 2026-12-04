"""SPECIJALNI ALAT — popis specijalnog alata radione s privremenim zaduživanjem
(WhatsApp prijava Veljka #539, 04.12.2026.).

„Napravi popis specijalnog alata sa slikama i kraj svakog mogućnost odabira radnika koji
ga je privremeno zadužio (uzeo). Treba postojati automatska evidencija vremena i datuma
kad je tko uzeo i vratio alat."

- Popis alata: naziv, slika, napomena. Alat se ne briše nego makne s popisa (povijest ostaje).
- Uz svaki alat bira se radnik koji ga uzima → posudba s vremenom KLIKA (server, UTC).
- „Vraćeno" upisuje vrijeme vraćanja. Ako se alat da drugom radniku dok je još kod
  prvoga, prvome se automatski upiše vraćanje u istom trenutku (alat je prešao iz ruke u ruku).
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import zahtijevaj_uloge
from ..database import get_db
from ..models import Korisnik, SpecijalniAlat, SpecijalniAlatPosudba, Uloga
from ..storage import spremi_sliku

router = APIRouter(prefix="/specijalni-alat", tags=["specijalni-alat"])

# Isti pristup kao „Alat radnika": voditelj, poslovođa i skladištar.
pristup = zahtijevaj_uloge(Uloga.voditelj, Uloga.poslovodja, Uloga.skladistar)


def _sada() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    """ISO s vremenskom zonom (SQLite vraća „naivno" vrijeme — ono je UTC)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _posudba_out(p: SpecijalniAlatPosudba) -> dict:
    return {
        "id": p.id,
        "alat_id": p.alat_id,
        "radnik_id": p.radnik_id,
        "radnik_ime": p.radnik_ime,
        "uzeto": _iso(p.uzeto),
        "vraceno": _iso(p.vraceno),
        "upisao_uzeto": p.upisao_uzeto,
        "upisao_vraceno": p.upisao_vraceno,
    }


def _otvorena(db: Session, alat_id: int) -> SpecijalniAlatPosudba | None:
    return db.execute(
        select(SpecijalniAlatPosudba)
        .where(SpecijalniAlatPosudba.alat_id == alat_id, SpecijalniAlatPosudba.vraceno.is_(None))
        .order_by(SpecijalniAlatPosudba.uzeto.desc(), SpecijalniAlatPosudba.id.desc())
    ).scalars().first()


def _out(db: Session, a: SpecijalniAlat) -> dict:
    p = _otvorena(db, a.id)
    return {
        "id": a.id,
        "naziv": a.naziv,
        "napomena": a.napomena,
        "slika": a.slika,
        "aktivan": a.aktivan,
        "kod": _posudba_out(p) if p else None,   # None = alat je u radioni (slobodan)
    }


def _alat(db: Session, alat_id: int) -> SpecijalniAlat:
    a = db.get(SpecijalniAlat, alat_id)
    if not a:
        raise HTTPException(status_code=404, detail="Alat ne postoji")
    return a


@router.get("")
def popis(
    svi: bool = Query(default=False, description="True = i alat maknut s popisa"),
    db: Session = Depends(get_db),
    _: Korisnik = Depends(pristup),
):
    q = select(SpecijalniAlat)
    if not svi:
        q = q.where(SpecijalniAlat.aktivan.is_(True))
    q = q.order_by(SpecijalniAlat.naziv, SpecijalniAlat.id)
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
    a = SpecijalniAlat(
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


@router.post("/{alat_id}/uzmi")
def uzmi(
    alat_id: int,
    radnik_id: int = Form(...),
    db: Session = Depends(get_db),
    korisnik: Korisnik = Depends(pristup),
):
    """Radnik je uzeo alat — vrijeme se upisuje samo (sada)."""
    a = _alat(db, alat_id)
    if not a.aktivan:
        raise HTTPException(status_code=400, detail="Alat je maknut s popisa")
    radnik = db.get(Korisnik, radnik_id)
    if not radnik or radnik.uloga == Uloga.vozac:
        raise HTTPException(status_code=404, detail="Radnik ne postoji")
    sada = _sada()
    stara = _otvorena(db, a.id)
    if stara is not None:
        if stara.radnik_id == radnik.id:
            return _out(db, a)            # već je kod njega — ništa novo
        # Alat prelazi iz ruke u ruku: prethodnome se upiše vraćanje u istom trenutku.
        stara.vraceno = sada
        stara.upisao_vraceno = korisnik.ime
    db.add(SpecijalniAlatPosudba(
        alat_id=a.id, radnik_id=radnik.id, radnik_ime=radnik.ime,
        uzeto=sada, upisao_uzeto=korisnik.ime,
    ))
    db.commit()
    db.refresh(a)
    return _out(db, a)


@router.post("/{alat_id}/vrati")
def vrati(alat_id: int, db: Session = Depends(get_db), korisnik: Korisnik = Depends(pristup)):
    """Alat je vraćen u radionu — vrijeme vraćanja se upisuje samo (sada)."""
    a = _alat(db, alat_id)
    p = _otvorena(db, a.id)
    if p is not None:
        p.vraceno = _sada()
        p.upisao_vraceno = korisnik.ime
        db.commit()
        db.refresh(a)
    return _out(db, a)


@router.get("/{alat_id}/povijest")
def povijest(alat_id: int, db: Session = Depends(get_db), _: Korisnik = Depends(pristup)):
    """Tko je i kada uzimao i vraćao alat (najnovije prvo)."""
    _alat(db, alat_id)
    q = (select(SpecijalniAlatPosudba)
         .where(SpecijalniAlatPosudba.alat_id == alat_id)
         .order_by(SpecijalniAlatPosudba.uzeto.desc(), SpecijalniAlatPosudba.id.desc()))
    return [_posudba_out(p) for p in db.execute(q).scalars().all()]


@router.post("/{alat_id}/makni")
def makni(alat_id: int, db: Session = Depends(get_db), korisnik: Korisnik = Depends(pristup)):
    """Makni alat s popisa (otpisan/izgubljen). Ništa se ne briše; ako je bio kod
    radnika, upiše se vraćanje."""
    a = _alat(db, alat_id)
    p = _otvorena(db, a.id)
    if p is not None:
        p.vraceno = _sada()
        p.upisao_vraceno = korisnik.ime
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
