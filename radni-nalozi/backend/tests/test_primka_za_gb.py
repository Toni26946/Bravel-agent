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


def test_sifra_rucno_i_pri_slanju_u_apross(monkeypatch):
    from app import aross
    from app.routers import integracije
    from app.routers.primke import kreiraj, uredi_stavku
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.commit()
    p = kreiraj(PrimkaCreate(dobavljac="FRENUM", stavke=[
        {"artikl": "Guma", "kolicina": 2, "sifra": "27506"}, {"artikl": "Filter", "kolicina": 1}, {"artikl": "Ulje", "kolicina": 1},
    ]), korisnik=k, db=db)
    assert p.stavke[0]["sifra"] == 27506
    p = uredi_stavku(p.id, 2, {"sifra": "123"}, _=None, db=db)
    assert p.stavke[2]["sifra"] == 123
    # slanje u Apross upiše šifre po idx
    monkeypatch.setattr(aross, "konfigurirano", lambda db=None: True)
    monkeypatch.setattr(aross, "kreiraj_primku", lambda *a, **kw: [{"erpBrojPrimke": 2700}])
    r = integracije.aross_posalji_primku(integracije.PrimkaIn(
        broj_primke="X1", sifra_dobavljaca=75, datum="2026-12-01", sifra_skladista=2, primka_id=p.id,
        stavke=[{"sifraArtikla": 27506, "kolicina": 2, "cijena": 1, "idx": 0},
                {"sifraArtikla": 999, "kolicina": 1, "cijena": 1, "idx": 1}]), db=db, _=None)
    assert r["erp_broj_primke"] == 2700
    db.refresh(p)
    assert [s.get("sifra") for s in p.stavke] == [27506, 999, 123]
    assert p.apross_broj == 2700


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
