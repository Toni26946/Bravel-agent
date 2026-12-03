"""Dobavljač na primci = postojeći Apross partner, ne naziv kako ga je AI pročitao (03.12.2026.)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.dobavljaci import najbolji_partner, odgovara_pretrazi
from app.models import Korisnik, Primka, Uloga

# Stvarni nazivi iz Aprossa (03.12.2026.)
PARTNERI = [
    {"sifra": 57, "naziv": "JEKLOTEHNA TING d.o.o.", "oib": "20528339352"},
    {"sifra": 1295, "naziv": "FORCH d.o.o.", "oib": "74056056752"},
    {"sifra": 2029, "naziv": "Keller&Kalmbach d.o.o.", "oib": "55949620898"},
    {"sifra": 1050, "naziv": "CIAK TRUCK D.O.O.", "oib": "78969071801"},
    {"sifra": 4152, "naziv": "CIAK Grupa d.d.", "oib": "28466564680"},
    {"sifra": 72, "naziv": "CIAK TOOLS d.o.o. (Trgometal)", "oib": "26004523816"},
    {"sifra": 75, "naziv": "FRENUM d.o.o.-poslovnica Vrbovec", "oib": "71650729356"},
    {"sifra": 950, "naziv": "ČAVLIĆ d.o.o.", "oib": "32454381171"},
    {"sifra": 86, "naziv": "WURTH-HRVATSKA d.o.o.", "oib": "52641439848"},
]


def _s(naziv, oib=None):
    p = najbolji_partner(PARTNERI, naziv, oib)
    return p and p["sifra"]


def test_procitani_nazivi_na_prave_partnere():
    assert _s("JEKLOTEHNA-TING") == 57
    assert _s("Forch d.o.o.") == 1295
    assert _s("Foerch d.o.o.") == 1295
    assert _s("Förch") == 1295
    assert _s("Keller & Kalmbach") == 2029
    assert _s("CIAK TRUCK d.o.o.") == 1050
    assert _s("FRENUM d.o.o.") == 75
    assert _s("CAVLIC d.o.o.") == 950
    assert _s("Würth Hrvatska") == 86


def test_nejednoznacno_ili_nepoznato_vraca_none():
    assert _s("CIAK") is None              # tri CIAK firme → korisnik bira
    assert _s("Neka Nova Firma d.o.o.") is None
    assert _s(None) is None and _s("d.o.o.") is None


def test_oib_ima_prednost():
    assert _s("krivo procitano", "HR20528339352") == 57


def test_pretraga_bez_interpunkcije():
    assert odgovara_pretrazi(PARTNERI[0], "jeklotehna-ting")
    assert odgovara_pretrazi(PARTNERI[1], "foerch")
    assert odgovara_pretrazi(PARTNERI[2], "keller & kalm")
    assert not odgovara_pretrazi(PARTNERI[2], "ciak")


def test_uskladi_postojece_primke(monkeypatch):
    from app import dobavljaci
    from app.routers import primke
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    monkeypatch.setattr(dobavljaci, "partner_za", lambda _db, n, o=None: najbolji_partner(PARTNERI, n, o))
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.commit()
    a = Primka(dobavljac="JEKLOTEHNA-TING", stavke=[], kreirao_id=k.id)
    b = Primka(dobavljac="CIAK", stavke=[], kreirao_id=k.id)
    db.add_all([a, b]); db.commit()
    rez = primke.uskladi_dobavljace(_=k, db=db)
    db.refresh(a); db.refresh(b)
    assert (a.dobavljac, a.dobavljac_sifra) == ("JEKLOTEHNA TING d.o.o.", 57)
    assert b.dobavljac_sifra is None and rez["nije_pronadjeno"] == [{"id": b.id, "dobavljac": "CIAK"}]
