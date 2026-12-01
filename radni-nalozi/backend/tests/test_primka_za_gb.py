"""Primka: po stavci „za koje vozilo (GB)" je dio naručen (01.12.2026.)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Primka, Uloga
from app.schemas import PrimkaCreate, PrimkaOut


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_za_gb_kod_kreiranja_i_naknadno():
    from app.routers.primke import kreiraj, uredi_stavku
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.commit()
    p = kreiraj(PrimkaCreate(dobavljac="FRENUM", stavke=[
        {"artikl": "Guma", "kolicina": 2, "za_gb": " 174 "},
        {"artikl": "Filter", "kolicina": 1},
    ]), korisnik=k, db=db)
    assert p.stavke[0]["za_gb"] == "174"
    assert p.stavke[1]["za_gb"] is None
    # naknadno: postavi samo za_gb — naručitelj ostaje
    p = uredi_stavku(p.id, 1, {"narucio_id": k.id}, _=None, db=db)
    p = uredi_stavku(p.id, 1, {"za_gb": "p12"}, _=None, db=db)
    assert p.stavke[1]["za_gb"] == "P12"
    assert p.stavke[1]["narucio_id"] == k.id
    out = PrimkaOut.model_validate(p)
    assert out.stavke[1].za_gb == "P12"
    # brisanje
    p = uredi_stavku(p.id, 1, {"za_gb": ""}, _=None, db=db)
    assert p.stavke[1]["za_gb"] is None
