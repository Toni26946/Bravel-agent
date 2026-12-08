"""Plan radione: uz GB priključnog vozila — na kojem je kamionu i gdje (Toni 08.12.2026.).
Kamion iz dnevnika prikapčanja, lokacija po GPS-u kamiona (≤ 200 m = u radioni)."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import flota, prikolica_kamion
from app.database import Base
from app.models import (DnevnikPrikapcanja, Korisnik, Nalog, Operacija, RegistarVozila, StatusNaloga,
                        StatusVozila, Uloga, Vozilo, VrstaDogadaja, Zadatak)
from app.routers import plan as plan_mod

RAD_LAT, RAD_LON = 45.80, 16.00


@pytest.fixture(autouse=True)
def _gps(monkeypatch):
    monkeypatch.setattr(flota.settings, "radiona_lat", RAD_LAT)
    monkeypatch.setattr(flota.settings, "radiona_lon", RAD_LON)
    stare = flota._zadnje_pozicije
    sad = datetime.now(timezone.utc).isoformat()
    flota._zadnje_pozicije = {
        "134": {"lat": RAD_LAT + 0.0005, "lon": RAD_LON, "vrijeme": sad, "mjesto": "Zagreb"},   # ~55 m
        "157": {"lat": RAD_LAT + 0.2, "lon": RAD_LON, "vrijeme": sad, "mjesto": "Zabok"},       # ~22 km
        "160": {"lat": RAD_LAT + 0.3, "lon": RAD_LON, "vrijeme": sad},                           # bez naziva
    }
    yield
    flota._zadnje_pozicije = stare


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _nalog(db, vod, gb, broj):
    voz = Vozilo(gb=gb, registracija="ZG" + gb)
    db.add(voz); db.flush()
    n = Nalog(broj=broj, vozilo_id=voz.id, naslov="x", kreirao_id=vod.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="GUME", redoslijed=0); db.add(op); db.flush()
    db.add(Zadatak(operacija_id=op.id, opis="z")); db.flush()
    return n


def test_plan_prik_polja():
    db = _session()
    vod = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(vod); db.flush()
    db.add_all([
        RegistarVozila(gb="134", kategorija="kamion", status=StatusVozila.aktivno),
        RegistarVozila(gb="501", kategorija="prikolica", status=StatusVozila.aktivno),
        RegistarVozila(gb="502", kategorija="prikolica", status=StatusVozila.aktivno),
        RegistarVozila(gb="503", kategorija="prikolica", status=StatusVozila.aktivno, lokacija="Parking Sesvete"),
        RegistarVozila(gb="504", kategorija="ostalo", vrsta="POLUPRIKOLICA", status=StatusVozila.aktivno),
        RegistarVozila(gb="505", kategorija="prikolica", status=StatusVozila.aktivno),
    ])
    for i, gb in enumerate(["134", "501", "502", "503", "504", "505"]):
        _nalog(db, vod, gb, f"RN-{i}")
    sad = datetime.now(timezone.utc)
    db.add_all([
        # 501: prije na 99, sad na 134 (u radioni)
        DnevnikPrikapcanja(prikolica_gb="501", kamion_gb="99", vrsta=VrstaDogadaja.prikaceno,
                           vrijeme=sad - timedelta(days=3)),
        DnevnikPrikapcanja(prikolica_gb="501", kamion_gb="134", vrsta=VrstaDogadaja.prikaceno,
                           vrijeme=sad - timedelta(days=1)),
        # 502: na 157 (Zabok, daleko)
        DnevnikPrikapcanja(prikolica_gb="502", kamion_gb="157", vrsta=VrstaDogadaja.prikaceno,
                           vrijeme=sad - timedelta(hours=5)),
        # 503: otkopčana bez lokacije u dnevniku → lokacija iz registra
        DnevnikPrikapcanja(prikolica_gb="503", kamion_gb="157", vrsta=VrstaDogadaja.prikaceno,
                           vrijeme=sad - timedelta(days=2)),
        DnevnikPrikapcanja(prikolica_gb="503", kamion_gb="157", vrsta=VrstaDogadaja.otkaceno,
                           vrijeme=sad - timedelta(days=1)),
        # 504: na 160 (GPS bez naziva mjesta → km)
        DnevnikPrikapcanja(prikolica_gb="504", kamion_gb="160", vrsta=VrstaDogadaja.prikaceno,
                           vrijeme=sad - timedelta(hours=1)),
        # 505: otkopčana s parkingom u dnevniku
        DnevnikPrikapcanja(prikolica_gb="505", kamion_gb="160", vrsta=VrstaDogadaja.otkaceno,
                           lokacija="Parking Jankomir", vrijeme=sad - timedelta(hours=2)),
    ])
    db.commit()
    p = {n["gb"]: n["prik"] for n in plan_mod.plan(None, db)["nalozi"]}

    assert p["134"] is None                                   # kamion nema redak prikolice
    assert p["501"]["kamionGb"] == "134" and p["501"]["prikacena"]
    assert p["501"]["uRadioni"] is True
    assert p["502"]["kamionGb"] == "157" and p["502"]["uRadioni"] is False
    assert p["502"]["mjesto"] == "Zabok" and p["502"]["udaljenostM"] > 20000
    assert p["503"] == {"kamionGb": None, "prikacena": False, "uRadioni": None,
                        "udaljenostM": None, "mjesto": None, "lokacija": "Parking Sesvete"}
    assert p["504"]["kamionGb"] == "160" and p["504"]["mjesto"] is None
    assert p["504"]["udaljenostM"] > 30000
    assert p["505"]["prikacena"] is False and p["505"]["lokacija"] == "Parking Jankomir"


def test_prikolica_bez_dnevnika_je_otkopcana():
    db = _session()
    r = RegistarVozila(gb="600", kategorija="prikolica", status=StatusVozila.aktivno)
    db.add(r); db.commit()
    out = prikolica_kamion.za_prikolice(db, ["600"], {"600": r})
    assert out["600"]["prikacena"] is False and out["600"]["lokacija"] is None


def test_prag_200m(monkeypatch):
    monkeypatch.setattr(flota, "udaljenost_od_radione", lambda gb: 200 if gb == "1" else 201)
    monkeypatch.setattr(flota, "mjesto_vozila", lambda gb: None)
    assert prikolica_kamion.lokacija_kamiona("1")["uRadioni"] is True
    assert prikolica_kamion.lokacija_kamiona("2")["uRadioni"] is False
