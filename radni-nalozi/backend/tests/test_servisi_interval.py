"""Servisni interval po kamionu: km prag i mjeseci se podešavaju na ekranu Servisi
(PATCH /vozila/servisi/{gb}); idući rok = zadnji servis + interval mjeseci."""
import os
import sys
from datetime import date
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, RegistarVozila, Uloga
from app.routers import vozila
from app.schemas import ServisUpdate


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_plus_mj():
    assert vozila._plus_mj(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert vozila._plus_mj(date(2026, 11, 16), 12) == date(2027, 11, 16)
    assert vozila._plus_mj(date(2026, 11, 16), 6) == date(2027, 5, 16)
    assert vozila._plus_mj(date(2024, 2, 29), 12) == date(2025, 2, 28)


def test_zadano_12_mj_i_prag_po_tipu():
    r = RegistarVozila(gb="464", tip="tegljač", servis_zadnji=date(2026, 11, 16))
    info = vozila._servis_info(r, date(2026, 12, 10))
    assert info["int_mj"] == 12
    assert info["prag_km"] == 45000
    assert info["iduci_datum"] == "2027-11-16"


def test_patch_postavi_interval():
    db = _session()
    k = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(k)
    db.add(RegistarVozila(gb="464", tip="tegljač", kategorija="kamion", servis_zadnji=date(2026, 11, 16)))
    db.commit()
    vozila.servisi_uredi("464", ServisUpdate(servis_prag_km=60000, servis_int_mj=6), korisnik=k, db=db)
    r = db.get(RegistarVozila, "464")
    assert r.servis_prag_km == 60000 and r.servis_int_mj == 6
    assert r.servis_zadnji == date(2026, 11, 16)  # datum zadnjeg servisa ostaje
    info = vozila._servis_info(r, date(2026, 12, 10))
    assert info["iduci_datum"] == "2027-05-16" and info["prag_km"] == 60000 and info["int_mj"] == 6


def test_neispravan_interval_odbijen():
    with pytest.raises(ValidationError):
        ServisUpdate(servis_int_mj=0)
    with pytest.raises(ValidationError):
        ServisUpdate(servis_prag_km=50)


def test_povijest_rada_vraca_nalog_id():
    """Servisna povijest vozila nosi nalog_id — klik na redak otvara stari nalog (#674)."""
    from app.models import PovijestRada
    from app.schemas import PovijestRadaOut
    p = PovijestRada(id=1, vozilo_id=1, nalog_id=42, datum=date(2026, 11, 16), operacija="SERVIS", opis="Servis")
    assert PovijestRadaOut.model_validate(p).nalog_id == 42
    bez = PovijestRada(id=2, vozilo_id=1, datum=date(2026, 1, 1), opis="uvoz")
    assert PovijestRadaOut.model_validate(bez).nalog_id is None
