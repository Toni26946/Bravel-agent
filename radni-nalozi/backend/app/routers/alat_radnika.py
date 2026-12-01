"""ALAT RADNIKA — evidencija alata koji je radnik zadužio (WhatsApp prijava Veljka #490, 30.11.2026.).

„Omogući da kod svakog radnika možemo evidentirati što je od alata i kada zadužio
(omogući slikanje svakog zaduženog alata)."

Svaka stavka = jedan zadužen alat (naziv, količina, datum zaduženja, slika, napomena).
Kad radnik alat vrati, stavka se RAZDUŽI (datum vraćanja) i prelazi u povijest — ništa
se ne briše osim ručnog brisanja krivo upisane stavke (samo voditelj).
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import zahtijevaj_uloge
from ..database import get_db
from ..models import AlatRadnika, Korisnik, Uloga
from ..storage import spremi_sliku

router = APIRouter(prefix="/alat-radnika", tags=["alat-radnika"])

# Isti pristup kao zaduženja kamiona: voditelj, poslovođa i skladištar (izdaje alat).
pristup = zahtijevaj_uloge(Uloga.voditelj, Uloga.poslovodja, Uloga.skladistar)


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def _out(a: AlatRadnika) -> dict:
    return {
        "id": a.id,
        "radnik_id": a.radnik_id,
        "radnik_ime": a.radnik_ime,
        "naziv": a.naziv,
        "kolicina": a.kolicina,
        "datum_zaduzenja": _iso(a.datum_zaduzenja),
        "slika": a.slika,
        "napomena": a.napomena,
        "datum_razduzenja": _iso(a.datum_razduzenja),
        "zaduzio": a.zaduzio,
        "razduzio": a.razduzio,
        "aktivan": a.datum_razduzenja is None,
    }


def _datum(s: str | None, zadano: date | None) -> date | None:
    s = (s or "").strip()
    if not s:
        return zadano
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        raise HTTPException(status_code=400, detail="Neispravan datum")


def _stavka(db: Session, alat_id: int) -> AlatRadnika:
    a = db.get(AlatRadnika, alat_id)
    if not a:
        raise HTTPException(status_code=404, detail="Stavka ne postoji")
    return a


@router.get("/radnici")
def radnici(db: Session = Depends(get_db), _: Korisnik = Depends(pristup)):
    """Aktivni ljudi radione (svi osim vozača) + koliko alata trenutno drže."""
    ljudi = db.execute(
        select(Korisnik).where(Korisnik.aktivan.is_(True), Korisnik.uloga != Uloga.vozac).order_by(Korisnik.ime)
    ).scalars().all()
    broj: dict[int, int] = {}
    for a in db.execute(select(AlatRadnika).where(AlatRadnika.datum_razduzenja.is_(None))).scalars():
        if a.radnik_id is not None:
            broj[a.radnik_id] = broj.get(a.radnik_id, 0) + 1
    return [
        {"id": k.id, "ime": k.ime, "uloga": k.uloga.value if hasattr(k.uloga, "value") else k.uloga,
         "funkcija": k.funkcija, "aktivnih": broj.get(k.id, 0)}
        for k in ljudi
    ]


@router.get("")
def popis(
    radnik_id: int | None = Query(default=None),
    sve: bool = Query(default=False, description="True = i vraćeni alat (povijest)"),
    db: Session = Depends(get_db),
    _: Korisnik = Depends(pristup),
):
    q = select(AlatRadnika)
    if radnik_id is not None:
        q = q.where(AlatRadnika.radnik_id == radnik_id)
    if not sve:
        q = q.where(AlatRadnika.datum_razduzenja.is_(None))
    q = q.order_by(AlatRadnika.datum_zaduzenja.desc(), AlatRadnika.id.desc())
    return [_out(a) for a in db.execute(q).scalars().all()]


@router.post("", status_code=201)
def zaduzi(
    radnik_id: int = Form(...),
    naziv: str = Form(...),
    kolicina: int = Form(default=1),
    datum: str | None = Form(default=None),
    napomena: str | None = Form(default=None),
    slika: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    korisnik: Korisnik = Depends(pristup),
):
    radnik = db.get(Korisnik, radnik_id)
    if not radnik:
        raise HTTPException(status_code=404, detail="Radnik ne postoji")
    naziv = (naziv or "").strip()
    if not naziv:
        raise HTTPException(status_code=400, detail="Upiši naziv alata")
    if kolicina < 1:
        raise HTTPException(status_code=400, detail="Količina mora biti barem 1")
    a = AlatRadnika(
        radnik_id=radnik.id,
        radnik_ime=radnik.ime,
        naziv=naziv[:200],
        kolicina=kolicina,
        datum_zaduzenja=_datum(datum, date.today()),
        napomena=(napomena or "").strip() or None,
        slika=spremi_sliku(slika) if slika is not None and slika.filename else None,
        zaduzio=korisnik.ime,
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return _out(a)


@router.post("/{alat_id}/slika")
def postavi_sliku(
    alat_id: int,
    slika: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: Korisnik = Depends(pristup),
):
    """Dodaj ili zamijeni sliku zaduženog alata."""
    a = _stavka(db, alat_id)
    a.slika = spremi_sliku(slika)
    db.commit()
    db.refresh(a)
    return _out(a)


@router.post("/{alat_id}/razduzi")
def razduzi(
    alat_id: int,
    datum: str | None = Form(default=None),
    db: Session = Depends(get_db),
    korisnik: Korisnik = Depends(pristup),
):
    """Radnik je vratio alat — stavka prelazi u povijest."""
    a = _stavka(db, alat_id)
    if a.datum_razduzenja is None:
        a.datum_razduzenja = _datum(datum, date.today())
        a.razduzio = korisnik.ime
        db.commit()
        db.refresh(a)
    return _out(a)


@router.post("/{alat_id}/ponisti-razduzenje")
def ponisti_razduzenje(alat_id: int, db: Session = Depends(get_db), _: Korisnik = Depends(pristup)):
    """Krivo označen povrat — alat je opet kod radnika."""
    a = _stavka(db, alat_id)
    a.datum_razduzenja = None
    a.razduzio = None
    db.commit()
    db.refresh(a)
    return _out(a)


@router.delete("/{alat_id}", status_code=204)
def obrisi(alat_id: int, db: Session = Depends(get_db), _: Korisnik = Depends(zahtijevaj_uloge(Uloga.voditelj))):
    """Brisanje krivo upisane stavke (samo voditelj). Vraćeni alat se razdužuje, ne briše."""
    a = _stavka(db, alat_id)
    db.delete(a)
    db.commit()
    return None
