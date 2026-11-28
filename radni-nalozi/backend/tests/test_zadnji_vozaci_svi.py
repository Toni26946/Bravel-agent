"""Ime zadnjeg vozača uz GB na svim ekranima (Veljko 26.11.2026., WhatsApp #436)."""
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import flota, zadnji_vozaci
from app.database import Base
from app.models import DnevnikPrikapcanja, RegistarVozila, StatusVozila, VrstaDogadaja


@pytest.fixture(autouse=True)
def _cisti_kes():
    flota._vozaci_kes.clear()
    flota._vozaci_trazeni.clear()
    yield
    flota._vozaci_kes.clear()
    flota._vozaci_trazeni.clear()


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_svi_kamion_prikolica_i_rezerva():
    db = _session()
    db.add_all([
        RegistarVozila(gb="134", kategorija="kamion"),
        RegistarVozila(gb="200", kategorija="kamion", vozac="Iz Registra"),
        RegistarVozila(gb="81", kategorija="prikolica"),
        RegistarVozila(gb="90", kategorija="prikolica"),
    ])
    sada = datetime.now(timezone.utc)
    db.add_all([
        DnevnikPrikapcanja(prikolica_gb="81", vrsta=VrstaDogadaja.prikaceno, kamion_gb="134",
                           vozac="Stari", vrijeme=sada - timedelta(days=3)),
        DnevnikPrikapcanja(prikolica_gb="81", vrsta=VrstaDogadaja.prikaceno, kamion_gb="134",
                           vozac=None, vrijeme=sada - timedelta(days=1)),
    ])
    db.commit()
    flota._vozaci_kes["134"] = (time.monotonic(), "Horvat Ivan")

    m = zadnji_vozaci.svi(db)
    assert m["134"] == "Horvat Ivan"            # kamion → Flota (keš)
    assert "200" not in m                       # stari uvoz iz registra se više NE prikazuje (#463)
    assert m["81"] == "Horvat Ivan"             # zadnje prikapčanje bez imena → vozač kamiona
    assert "90" not in m                        # prikolica bez prikapčanja → ništa
    assert "200" in flota._vozaci_trazeni       # kamion bez keša ide u red za dohvat


def test_ruta_vraca_mapu():
    from app.routers import vozila
    db = _session()
    db.add(RegistarVozila(gb="7", kategorija="kamion", vozac="Kovač Ana"))
    db.commit()
    flota._vozaci_kes["7"] = (time.monotonic(), "Novak Marko")
    assert vozila.zadnji_vozaci_svi(None, db) == {"7": "Novak Marko"}


def test_odjavljeno_vozilo_nema_vozaca():
    db = _session()
    db.add(RegistarVozila(gb="316", kategorija="kamion", status=StatusVozila.prodano))
    db.commit()
    flota._vozaci_kes["316"] = (time.monotonic(), "Bivši Vozač")
    assert zadnji_vozaci.svi(db) == {}


def test_pregledi_zivi_vozac_ne_stari_uvoz():
    """Veljko 28.11.2026. (#463): Pregledi vozila su pokazivali vozače iz starog GS uvoza."""
    from app.routers import vozila
    db = _session()
    db.add_all([
        RegistarVozila(gb="294", kategorija="kamion", vozac="Stari Iz GS-a"),
        RegistarVozila(gb="350", kategorija="kamion", vozac="Stari Iz GS-a"),
    ])
    db.commit()
    flota._vozaci_kes["350"] = (time.monotonic(), "Novak Marko")
    out = {o.gb: o.vozac for o in vozila.pregledi(False, None, db)}
    assert out == {"294": None, "350": "Novak Marko"}
