"""🗺 Karta radione (07.12.2026.): crveno pravilo kao u Floti, KAMO IDE bez novca,
prozorčić s otvorenim nalozima/zadacima/dijelovima."""
import asyncio
import os
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from app import flota
from app.database import Base
from app.models import (Korisnik, Nalog, NarudzbaDio, Operacija, RegistarVozila, StatusNaloga, Uloga,
                        Vozilo, Zadatak)
from app.routers import karta as k

DANAS = date(2026, 12, 7)
ZAGREB = (45.81, 15.98)
MUNCHEN = (48.14, 11.58)


def test_u_hrvatskoj():
    assert k.u_hrvatskoj(*ZAGREB) and k.u_hrvatskoj(43.51, 16.44)        # Zagreb, Split
    assert not k.u_hrvatskoj(*MUNCHEN) and not k.u_hrvatskoj(46.06, 14.51)   # München, Ljubljana


def test_crveno_registracija_svugdje_pregled_samo_u_hr():
    r = RegistarVozila(gb="174", registracija_istek=DANAS + timedelta(days=10),
                       periodicki_do=DANAS + timedelta(days=3))
    assert [x["vrsta"] for x in k.crveno(r, *ZAGREB, DANAS)] == ["registracija", "pregled"]
    assert [x["vrsta"] for x in k.crveno(r, *MUNCHEN, DANAS)] == ["registracija"]
    r2 = RegistarVozila(gb="201", registracija_istek=DANAS + timedelta(days=11),
                        periodicki_do=DANAS - timedelta(days=1))          # isteklo → ostaje crveno
    assert [(x["vrsta"], x["dana"]) for x in k.crveno(r2, *ZAGREB, DANAS)] == [("pregled", -1)]
    assert k.crveno(r2, *MUNCHEN, DANAS) == []


def test_ture_bez_novca_i_kupca():
    c = flota.ocisti_ture({"ture": {"174": {
        "vozac": "Ivo", "datum": "2026-12-06", "nalogodavac": "KUPAC d.o.o.", "prihod": 1234.5,
        "istovar": {"ime": "Pilana X", "lat": 46.1, "lon": 16.2}, "utovar": {"ime": "Šuma", "lat": 45.9, "lon": 16.5}}}})
    assert c == {"174": {"datum": "2026-12-06", "istovar": {"ime": "Pilana X", "lat": 46.1, "lon": 16.2},
                         "utovar": {"ime": "Šuma", "lat": 45.9, "lon": 16.5}}}
    assert "prihod" not in str(c) and "KUPAC" not in str(c)


def test_kamo_ide_samo_dok_vozi_i_svjeza_tura():
    tura = {"datum": "2026-12-06", "istovar": {"ime": "Pilana X", "lat": 46.1, "lon": 16.2}, "utovar": None}
    vozi = {"lat": ZAGREB[0], "lon": ZAGREB[1], "motor": True}
    assert k.kamo_ide(vozi, tura, DANAS)["ime"] == "Pilana X"
    assert k.kamo_ide({**vozi, "motor": False}, tura, DANAS) is None                 # ugašen
    assert k.kamo_ide(vozi, {**tura, "datum": "2026-12-01"}, DANAS) is None           # stara tura
    assert k.kamo_ide({"lat": 46.1, "lon": 16.2, "motor": True}, tura, DANAS) is None   # već na istovaru


def _db():
    # StaticPool: ruta karte radi upite u niti, a sqlite:// u memoriji je inače nova baza po niti
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_karta_i_prozorcic(monkeypatch):
    db = _db()
    vod = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    meh = Korisnik(ime="Taras", korisnicko_ime="taras", lozinka_hash="x", uloga=Uloga.radnik)
    v = Vozilo(gb="174")
    db.add_all([vod, meh, v, RegistarVozila(gb="174", registracija="ZG1234AB", vozilo="VOLVO FH", kategorija="kamion",
                                            registracija_istek=date.today() + timedelta(days=5))])
    db.commit()
    n = Nalog(broj="RN-1", vozilo_id=v.id, naslov="Kočnice", kreirao_id=vod.id, status=StatusNaloga.u_radu)
    op = Operacija(kategorija="KOČNICE", redoslijed=0)
    z1 = Zadatak(opis="pločice", redoslijed=0)
    z1.radnici = [meh]
    z2 = Zadatak(opis="disk", redoslijed=1, razlog_prekida="dijelovi")
    op.zadaci = [z1, z2]
    n.operacije = [op]
    db.add(n); db.commit()
    db.add(NarudzbaDio(nalog_id=n.id, vozilo_gb="174", naziv="Disk", kolicina=2, status="naruceno", trazio_id=vod.id))
    db.commit()
    monkeypatch.setattr(flota, "_zadnje_pozicije", {"174": {"lat": ZAGREB[0], "lon": ZAGREB[1], "motor": True,
                                                            "brzina": 60, "smjer": 90, "registracija": "ZG1234AB"}})

    async def ture():
        return {"174": {"datum": date.today().isoformat(), "istovar": {"ime": "Pilana X", "lat": 46.1, "lon": 16.2}}}
    monkeypatch.setattr(flota, "tekuce_ture", ture)
    monkeypatch.setattr(flota, "zadnji_vozac", lambda gb: "Ivo Horvat")
    out = asyncio.run(k.karta(_=None, db=db))
    v1 = out["vozila"][0]
    assert v1["gb"] == "174" and v1["naziv"] == "VOLVO FH" and v1["vozac"] == "Ivo Horvat"
    assert v1["crveno"][0]["vrsta"] == "registracija" and v1["kamo"]["ime"] == "Pilana X"
    assert v1["otvoreno"] == {"nalozi": 1, "zadaci": 2, "ceka_dio": 1}
    assert "prihod" not in str(out) and "cijena" not in str(out)
    p = k.vozilo("174", _=None, db=db)
    assert p["nalozi"][0]["broj"] == "RN-1" and [z["opis"] for z in p["nalozi"][0]["zadaci"]] == ["pločice", "disk"]
    assert p["nalozi"][0]["zadaci"][1]["ceka_dio"] and p["nalozi"][0]["zadaci"][0]["radnici"] == ["Taras"]
    assert p["dijelovi"][0]["naziv"] == "Disk" and p["servis"] is not None


def _baza():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def test_google_brojac_i_kvota(monkeypatch):
    """#704: Google pločice se broje po mjesecu; iznad praga nema sesije, bez ključa nema Googlea."""
    db = _baza()
    assert k.google_potroseno(db) == 0
    assert k.google_dodaj(db, 120) == 120 and k.google_dodaj(db, 30) == 150
    assert k.google_potroseno(db) == 150 and k.google_potroseno(db, "2000-01") == 0
    monkeypatch.setattr(k.settings, "google_maps_kljuc", "")
    assert asyncio.run(k.google_sesija(None, db)) == {"greska": "nekonfigurirano"}
    monkeypatch.setattr(k.settings, "google_maps_kljuc", "x")
    monkeypatch.setattr(k.settings, "google_plocice_prag", 150)
    assert asyncio.run(k.google_sesija(None, db))["greska"] == "kvota"
    r = asyncio.run(k.google_potrosnja(k.GooglePotrosnja(n=99999), None, db))
    assert r["iskoristeno"] == 5150 and r["preostalo"] == 0
