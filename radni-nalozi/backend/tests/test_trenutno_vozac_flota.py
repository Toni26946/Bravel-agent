"""Popis „Trenutno prikačeno” i zadnji vozač: vozač kamiona dolazi iz Flota OS-a (ZADUŽENJA),
ne iz imena upisanog pri prikapčanju (Toni 08.12.2026.: 372 „Hozonovic” u RN, Kuten u Floti)."""
import asyncio
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import flota, zadnji_vozaci
from app.database import Base
from app.models import Korisnik, RegistarVozila, Uloga
from app.routers import vozila
from app.schemas import DogadajCreate

FLOTA = {"vozila": [
    {"gb": "372", "stalni": "Kuten Miroslav", "zamjena": None, "prikolica": "343"},
    {"gb": "364", "stalni": "Netko Stalni", "zamjena": "Sabo Hrvoje", "prikolica": "281"},
    {"gb": "375", "stalni": None, "zamjena": None, "prikolica": "415"},
]}


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    vod = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add_all([vod] + [RegistarVozila(gb=g, kategorija="kamion") for g in ("372", "364", "375", "999")]
               + [RegistarVozila(gb=g, kategorija="prikolica") for g in ("343", "281", "415", "500")])
    db.commit()
    for p, k, v in (("343", "372", "Hozonovic"), ("281", "364", None), ("415", "375", "Stari Upis"),
                    ("500", "999", "Vanjski Ivo")):
        vozila.dodaj_dogadaj(DogadajCreate(prikolica_gb=p, vrsta="prikaceno", kamion_gb=k, vozac=v),
                             korisnik=vod, db=db)
    return db


def _ocisti():
    flota._zaduzenja_kes.update(ts=0.0, podaci=None)


def test_mapa_zaduzenja_privremeni_ima_prednost():
    m = flota.mapa_zaduzenja(FLOTA)
    assert m["372"] == {"vozac": "Kuten Miroslav", "vrsta": "stalno", "prikolica": "343"}
    assert m["364"]["vozac"] == "Sabo Hrvoje" and m["364"]["vrsta"] == "privremeno"
    assert m["375"]["vozac"] is None
    assert flota.mapa_zaduzenja(None) == {} and flota.mapa_zaduzenja({"vozila": ["x"]}) == {}


def test_trenutno_vozac_iz_flote(monkeypatch):
    db = _session()

    async def lazna(svjeze=False):
        return flota.mapa_zaduzenja(FLOTA)
    monkeypatch.setattr(flota, "vozaci_zaduzenja", lazna)
    red = {x["kamion_gb"]: x for x in asyncio.run(vozila.prikapcanje_trenutno(korisnik=None, db=db))}
    assert red["372"]["vozac"] == "Kuten Miroslav" and red["372"]["vozac_upisan"] == "Hozonovic"
    assert red["364"]["vozac"] == "Sabo Hrvoje" and red["364"]["vozac_vrsta"] == "privremeno"
    assert red["375"]["vozac"] is None and red["375"]["vozac_izvor"] == "flota"   # Flota: bez vozača
    assert red["999"]["vozac"] == "Vanjski Ivo" and red["999"]["vozac_izvor"] == "dnevnik"


def test_trenutno_bez_flote_ostaje_upisano(monkeypatch):
    db = _session()

    async def nema(svjeze=False):
        return None
    monkeypatch.setattr(flota, "vozaci_zaduzenja", nema)
    red = {x["kamion_gb"]: x for x in asyncio.run(vozila.prikapcanje_trenutno(korisnik=None, db=db))}
    assert red["372"]["vozac"] == "Hozonovic" and red["372"]["vozac_izvor"] == "dnevnik"


def test_zadnji_vozac_kamiona_i_prikolice_po_zaduzenju(monkeypatch):
    db = _session()
    monkeypatch.setattr(flota, "zadnji_vozac", lambda gb: "Iz Voznji")
    flota._zaduzenja_kes.update(ts=0.0, podaci=flota.mapa_zaduzenja(FLOTA))
    try:
        m = zadnji_vozaci.za_gbove(db, ["372", "364", "375", "999", "343", "281", "500"])
    finally:
        _ocisti()
    assert m["372"] == "Kuten Miroslav" and m["364"] == "Sabo Hrvoje"
    assert "375" not in m                     # Flota zna kamion, a nema vozača → ni RN ga ne pokazuje
    assert m["999"] == "Iz Voznji"            # kamion koji Flota ne vodi → zadnji vozač iz vožnji
    assert m["343"] == "Kuten Miroslav"       # prikolica: vozač kamiona po zaduženju, ne „Hozonovic”
    assert m["281"] == "Sabo Hrvoje"
    assert m["500"] == "Vanjski Ivo"          # kamion koji Flota ne zna → upisano ime


def test_prazan_odgovor_ne_brise_kes(monkeypatch):
    flota._zaduzenja_kes.update(ts=0.0, podaci={"1": {"vozac": "A", "vrsta": "stalno", "prikolica": None}})

    class R:
        status_code = 200

        def json(self):
            return {"vozila": []}

    class Klijent:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **k):
            return R()
    monkeypatch.setattr(flota.httpx, "AsyncClient", Klijent)
    monkeypatch.setattr(flota.settings, "flota_service_key", "k")
    try:
        assert asyncio.run(flota.vozaci_zaduzenja(svjeze=True)) == {"1": {"vozac": "A", "vrsta": "stalno", "prikolica": None}}
    finally:
        _ocisti()
