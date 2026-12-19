"""WhatsApp #1016 (Veljko): vlastita operacija (npr. GIBNJEVI) dodana na nalog mora se
poslije nuditi u pretrazi „Dodaj operaciju" — popis korištenih naziva s nalogâ."""
import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Uloga, Vozilo
from app.routers import nalozi as nalozi_mod
from app.schemas import NalogCreate


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


@pytest.fixture(autouse=True)
def _bez_obavijesti(monkeypatch):
    monkeypatch.setattr(nalozi_mod, "obavijesti_ulogu", lambda *a, **kw: None)


def test_vlastita_operacija_se_nudi_poslije():
    db = _db()
    vod = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    voz = Korisnik(ime="Voz", korisnicko_ime="voz", lozinka_hash="x", uloga=Uloga.vozac)
    v1, v2 = Vozilo(gb="320"), Vozilo(gb="321")
    db.add_all([vod, voz, v1, v2]); db.commit()
    nalozi_mod.kreiraj(NalogCreate(vozilo_id=v1.id, voditelj_id=vod.id, operacije=[
        {"kategorija": "GIBNJEVI", "zadaci": [{"opis": "silentblok"}]},
        {"kategorija": "MOTOR", "zadaci": [{"opis": "curi ulje"}]},
    ]), voditelj=vod, db=db)
    nalozi_mod.kreiraj(NalogCreate(vozilo_id=v2.id, voditelj_id=vod.id, operacije=[
        {"kategorija": "gibnjevi ", "zadaci": [{"opis": "pukao list"}]},
    ]), voditelj=vod, db=db)
    r = nalozi_mod.kategorije_koristene(korisnik=vod, db=db)["kategorije"]
    assert r[0] == "GIBNJEVI"                    # najčešća prva, bez duplikata po velikim slovima
    assert sorted(x.lower() for x in r) == ["gibnjevi", "motor"]
    with pytest.raises(HTTPException):
        nalozi_mod.kategorije_koristene(korisnik=voz, db=db)
