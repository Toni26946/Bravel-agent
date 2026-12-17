"""Evidencija radnog vremena = SAMO radnici radione (Toni 17.12.2026.).

Pristup portalu nije isto što i radnik radione: Mirela Azinović (ured, mjesto troška 1000 UPRAVA)
ima ulogu skladištara samo da vidi skladišne podatke — ne smije se pojaviti u evidenciji, u Excel
izvozu ni u izvozu za obračun. Novi račun koji nije mehaničar ne ulazi sam u evidenciju."""
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import evidencija_radnici  # noqa: E402
from app.auth import kreiraj_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import EvidencijaRV, Korisnik, Uloga  # noqa: E402


@pytest.fixture()
def klijent(monkeypatch):
    from app.main import app
    monkeypatch.setattr(settings, "obracun_kljuc", "test-obracun")
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, autoflush=False)

    def _db():
        db = S()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _db
    with S() as db:
        # stanje kao na živom PRIJE oznake: nitko nema u_evidenciji (None)
        mario = Korisnik(ime="Azinović Mario", korisnicko_ime="mario.azinovic", lozinka_hash="!", uloga=Uloga.voditelj)
        mirela = Korisnik(ime="Azinović Mirela", korisnicko_ime="azinovic.mirela", lozinka_hash="!", uloga=Uloga.skladistar)
        akshay = Korisnik(ime="Konathukatiil Akshay", korisnicko_ime="akshay", lozinka_hash="!", uloga=Uloga.skladistar)
        meh = Korisnik(ime="Baček Matija", korisnicko_ime="bacek.matija", lozinka_hash="!", uloga=Uloga.radnik)
        novi_meh = Korisnik(ime="Novi Mehaničar", korisnicko_ime="novi.meh", lozinka_hash="!", uloga=Uloga.radnik)
        ana = Korisnik(ime="Anamarija", korisnicko_ime="anamarija", lozinka_hash="!", uloga=Uloga.skladistar)
        laura = Korisnik(ime="Kraljiček Laura", korisnicko_ime="kraljicek.laura", lozinka_hash="!", uloga=Uloga.skladistar)
        db.add_all([mario, mirela, akshay, meh, novi_meh, ana, laura])
        db.flush()
        for k in (mario, akshay, meh):          # stvarni radnici radione već imaju upisane dane
            db.add(EvidencijaRV(korisnik_id=k.id, datum=date(2026, 12, 1), od="07:00", do="15:00", redovni=8))
        db.commit()
        evidencija_radnici.oznaci_postojece(db)
        H = {"Authorization": "Bearer " + kreiraj_token(mario)}
    yield TestClient(app), H, S
    app.dependency_overrides.pop(get_db, None)


def _imena(c, H, g=2026, m=12):
    r = c.get(f"/api/evidencija?godina={g}&mjesec={m}", headers=H)
    assert r.status_code == 200, r.text
    return [x["ime"] for x in r.json()["radnici"]]


def test_mirela_nije_u_evidenciji_a_radnici_radione_ostaju(klijent):
    c, H, S = klijent
    imena = _imena(c, H)
    assert "Azinović Mirela" not in imena
    assert "Kraljiček Laura" not in imena
    # tko je i dosad bio radnik radione ostaje: voditelj i skladištar s upisanim danima, mehaničari
    for ime in ("Azinović Mario", "Konathukatiil Akshay", "Baček Matija", "Novi Mehaničar"):
        assert ime in imena
    # najavljena (evidencija_od) ostaje označena i pojavljuje se od svog mjeseca
    assert "Anamarija" not in imena and "Anamarija" in _imena(c, H, 2027, 1)
    with S() as db:
        m = db.query(Korisnik).filter(Korisnik.korisnicko_ime == "azinovic.mirela").one()
        assert m.u_evidenciji is False and m.aktivan and m.uloga == Uloga.skladistar   # račun i uloga netaknuti


def test_nije_ni_u_obracunu_ni_u_excelu(klijent):
    c, H, _ = klijent
    r = c.get("/api/evidencija/obracun?godina=2026&mjesec=12", headers={"X-Servis-Kljuc": "test-obracun"})
    assert r.status_code == 200, r.text
    imena = [x["ime"] for x in r.json()["radnici"]]
    assert "Azinović Mirela" not in imena and "Konathukatiil Akshay" in imena
    x = c.get("/api/evidencija/izvoz.xlsx?godina=2026&mjesec=12", headers=H)
    assert x.status_code == 200
    from io import BytesIO
    from openpyxl import load_workbook
    stupac = [str(c2.value) for c2 in load_workbook(BytesIO(x.content)).active["B"]]
    assert "Azinović Mirela" not in stupac and "Baček Matija" in stupac


def test_upisani_sati_ne_vracaju_osobu_i_nista_se_ne_brise(klijent):
    c, H, S = klijent
    with S() as db:
        m = db.query(Korisnik).filter(Korisnik.korisnicko_ime == "azinovic.mirela").one()
        db.add(EvidencijaRV(korisnik_id=m.id, datum=date(2026, 12, 2), od="08:00", do="16:00", redovni=8))
        db.commit()
        evidencija_radnici.oznaci_postojece(db)      # ponovno pokretanje ne dira već označene
        mid = m.id
    assert "Azinović Mirela" not in _imena(c, H)
    with S() as db:
        assert db.query(EvidencijaRV).filter(EvidencijaRV.korisnik_id == mid).count() == 1   # podatak ostaje u bazi


def test_novi_racun_ulazi_sam_samo_ako_je_mehanicar(klijent):
    c, H, _ = klijent
    r = c.post("/api/korisnici", headers=H, json={"ime": "Ured Osoba", "uloga": "skladistar"})
    assert r.status_code == 201, r.text
    assert r.json()["u_evidenciji"] is False
    uid = r.json()["id"]
    r = c.post("/api/korisnici", headers=H, json={"ime": "Uprava Osoba", "uloga": "voditelj"})
    assert r.status_code == 201 and r.json()["u_evidenciji"] is False
    r = c.post("/api/korisnici", headers=H, json={"ime": "Majstor Novi", "uloga": "radnik"})
    assert r.status_code == 201 and r.json()["u_evidenciji"] is True
    imena = _imena(c, H)
    assert "Majstor Novi" in imena and "Ured Osoba" not in imena and "Uprava Osoba" not in imena
    # skladištar koji STVARNO radi u radioni označi se izričito — i promjena uloge ne dira oznaku
    r = c.patch(f"/api/korisnici/{uid}", headers=H, json={"u_evidenciji": True})
    assert r.status_code == 200 and r.json()["u_evidenciji"] is True
    assert "Ured Osoba" in _imena(c, H)
    r = c.patch(f"/api/korisnici/{uid}", headers=H, json={"uloga": "voditelj"})
    assert r.json()["u_evidenciji"] is True
