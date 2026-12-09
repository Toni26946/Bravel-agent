"""„Samo radno vrijeme" (Toni 09.12.2026., Sofija — plaće): korisnik s modulom
/evidencija-citanje vidi SAMO evidenciju radnog vremena (prikaz + Excel), ništa ne upisuje
i ne vidi ništa drugo (nalozi, skladište, cijene, korisnici…)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.auth import MODUL_SAMO_EVIDENCIJA, kreiraj_token  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import Korisnik, Uloga  # noqa: E402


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
        sofija = Korisnik(ime="Sofija Pavić", korisnicko_ime="sofija.pavic", lozinka_hash="!",
                          uloga=Uloga.vozac, prijavljuje_se=False, moduli=["/prijave", MODUL_SAMO_EVIDENCIJA])
        mehanicar = Korisnik(ime="Ivo Mehaničar", korisnicko_ime="ivo.meh", lozinka_hash="!", uloga=Uloga.radnik)
        vozac = Korisnik(ime="Pero Vozač", korisnicko_ime="pero.vozac", lozinka_hash="!", uloga=Uloga.vozac)
        db.add_all([sofija, mehanicar, vozac])
        db.commit()
        H = {"Authorization": "Bearer " + kreiraj_token(sofija)}
        mid = mehanicar.id
    yield TestClient(app), H, mid
    app.dependency_overrides.pop(get_db, None)


def test_vidi_evidenciju_i_izvoz(klijent):
    c, H, mid = klijent
    r = c.get("/api/evidencija?godina=2026&mjesec=12", headers=H)
    assert r.status_code == 200, r.text
    imena = [x["ime"] for x in r.json()["radnici"]]
    assert "Ivo Mehaničar" in imena
    assert "Sofija Pavić" not in imena          # ona nije radnik radione
    r = c.get("/api/evidencija/izvoz.xlsx?godina=2026&mjesec=12", headers=H)
    assert r.status_code == 200, r.text
    assert c.get("/api/auth/me", headers=H).status_code == 200


def test_ne_upisuje_evidenciju(klijent):
    c, H, mid = klijent
    r = c.put("/api/evidencija", headers=H, json={"korisnik_id": mid, "datum": "2026-12-01", "od": "07:00", "do": "15:00"})
    assert r.status_code == 403
    assert c.get("/api/evidencija/uzimanja?godina=2026&mjesec=12", headers=H).status_code == 403


@pytest.mark.parametrize("put", [
    "/api/nalozi", "/api/korisnici", "/api/korisnici?uloga=radnik", "/api/vozila", "/api/prijave",
    "/api/dijelovi", "/api/primke", "/api/cijene",
])
def test_ne_vidi_ostalo(klijent, put):
    c, H, _ = klijent
    assert c.get(put, headers=H).status_code in (403, 404, 405), put


def test_nije_na_popisu_vozaca(klijent):
    from app.main import app  # noqa: F401
    c, H, _ = klijent
    tok = None
    # popis vozača gleda netko drugi (voditelj) — Sofija ne smije biti ponuđena kao vozač
    from app.auth import kreiraj_token as kt
    from app.models import Korisnik as K
    db = next(app.dependency_overrides[get_db]())
    v = K(ime="Voditelj", korisnicko_ime="vod", lozinka_hash="!", uloga=Uloga.voditelj)
    db.add(v)
    db.commit()
    tok = kt(v)
    r = c.get("/api/korisnici?uloga=vozac", headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 200
    imena = [x["ime"] for x in r.json()]
    assert "Pero Vozač" in imena and "Sofija Pavić" not in imena
