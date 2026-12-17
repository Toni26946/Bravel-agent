"""Radnik koji tek počinje raditi (settings.evidencija_od) ne prikazuje se u evidenciji
prije mjeseca početka (Toni 15.12.2026., #865: Anamarija skrivena do 10.01.2027.)."""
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

from app.auth import kreiraj_token  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import EvidencijaRV, Korisnik, Uloga  # noqa: E402


@pytest.fixture()
def klijent():
    from app.main import app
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
        akshay = Korisnik(ime="Akshay", korisnicko_ime="akshay", lozinka_hash="!", uloga=Uloga.skladistar, u_evidenciji=True)
        ana = Korisnik(ime="Anamarija", korisnicko_ime="anamarija", lozinka_hash="!", uloga=Uloga.skladistar, u_evidenciji=True)
        db.add_all([akshay, ana])
        db.commit()
        H = {"Authorization": "Bearer " + kreiraj_token(akshay)}
        aid = ana.id
    yield TestClient(app), H, S, aid
    app.dependency_overrides.pop(get_db, None)


def _imena(c, H, g, m):
    r = c.get(f"/api/evidencija?godina={g}&mjesec={m}", headers=H)
    assert r.status_code == 200, r.text
    return [x["ime"] for x in r.json()["radnici"]]


def test_skrivena_prije_pocetka(klijent):
    c, H, _, _ = klijent
    assert "Anamarija" not in _imena(c, H, 2026, 12)
    assert "Akshay" in _imena(c, H, 2026, 12)
    assert "Anamarija" in _imena(c, H, 2027, 1)
    assert "Anamarija" in _imena(c, H, 2027, 2)


def test_vidljiva_ako_vec_ima_upis(klijent):
    c, H, S, aid = klijent
    with S() as db:
        db.add(EvidencijaRV(korisnik_id=aid, datum=date(2026, 12, 16), od="07:00", do="15:00",
                            redovni=8, prekovremeni=0))
        db.commit()
    assert "Anamarija" in _imena(c, H, 2026, 12)
