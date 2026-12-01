"""Primka: po stavci za koje vozilo (GB) / skladište je dio naručen, s količinom (01.12.2026.)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Primka, Uloga
from app.schemas import PrimkaCreate, PrimkaOut, PrimkaStavka


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_vise_vozila_i_skladiste():
    from app.routers.primke import _za_tekst, kreiraj, uredi_stavku
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.commit()
    p = kreiraj(PrimkaCreate(dobavljac="FRENUM", stavke=[
        {"artikl": "Akumulator", "kolicina": 4, "za": [
            {"gb": " 174 ", "kolicina": 2}, {"gb": "p12", "kolicina": 1},
            {"skladiste": True, "gb": "x", "kolicina": 1}, {"gb": "", "kolicina": 3}]},
        {"artikl": "Filter", "kolicina": 1},
    ]), korisnik=k, db=db)
    za = p.stavke[0]["za"]
    assert [(z["gb"], z["skladiste"], z["kolicina"]) for z in za] == [
        ("174", False, 2), ("P12", False, 1), (None, True, 1)]
    assert p.stavke[1]["za"] == []
    assert _za_tekst(p.stavke[0]) == "174 ×2, P12 ×1, skladište ×1"
    # naknadno: raspored na drugoj stavci — naručitelj ostaje
    p = uredi_stavku(p.id, 1, {"narucio_id": k.id}, _=None, db=db)
    p = uredi_stavku(p.id, 1, {"za": [{"skladiste": True, "kolicina": 1}]}, _=None, db=db)
    assert p.stavke[1]["za"][0]["skladiste"] is True
    assert p.stavke[1]["narucio_id"] == k.id
    p = uredi_stavku(p.id, 1, {"za": []}, _=None, db=db)
    assert p.stavke[1]["za"] == []


def test_stari_za_gb_postaje_raspored():
    s = PrimkaStavka.model_validate({"artikl": "Guma", "kolicina": 2, "za_gb": "174"})
    assert s.za_gb is None
    assert [(z.gb, z.kolicina) for z in s.za] == [("174", 2)]
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.commit()
    p = Primka(dobavljac="X", kreirao_id=k.id, stavke=[{"artikl": "Guma", "kolicina": 2, "za_gb": "174"}])
    db.add(p); db.commit()
    out = PrimkaOut.model_validate(p)
    assert out.stavke[0].za[0].gb == "174"
    from app.routers.primke import uredi_stavku
    p = uredi_stavku(p.id, 0, {"za_gb": "P5"}, _=None, db=db)   # stari klijent
    assert p.stavke[0]["za"] == [{"gb": "P5", "skladiste": False, "kolicina": 2}]
