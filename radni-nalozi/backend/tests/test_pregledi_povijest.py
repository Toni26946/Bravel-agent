"""Pregledi vozila — povijest promjena + jednokratni prijenos iz GS PERIODIČKI (08.12.2026.).
GS se više ne vodi, pa svaka promjena datuma mora ostati zapisana u Radnim nalozima."""
import json
import os
import sys
from datetime import date
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import seed
from app.database import Base
from app.models import Korisnik, PovijestPregleda, RegistarVozila, Uloga
from app.routers.vozila import pregledi_povijest, pregledi_uredi
from app.schemas import PregledUpdate


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_uredi_zapisuje_povijest():
    db = _session()
    k = Korisnik(ime="Karthick", korisnicko_ime="karthick", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(k)
    db.add(RegistarVozila(gb="440", periodicki_do=date(2027, 1, 30)))
    db.commit()

    pregledi_uredi("440", PregledUpdate(periodicki_do=date(2027, 6, 30)), korisnik=k, db=db)
    # Isto ponovno → nema novog zapisa (samo stvarne promjene)
    pregledi_uredi("440", PregledUpdate(periodicki_do=date(2027, 6, 30)), korisnik=k, db=db)

    pov = pregledi_povijest("440", _=k, db=db)
    assert len(pov) == 1
    assert (pov[0].polje, pov[0].staro, pov[0].novo) == ("periodicki_do", "2027-01-30", "2027-06-30")
    assert pov[0].korisnik == "Karthick" and pov[0].izvor == "ekran"


def test_prijenos_iz_gs_samo_kad_stoji_staro(tmp_path, monkeypatch):
    monkeypatch.setattr(seed.settings, "upload_dir", str(tmp_path / "uploads"))
    podaci = tmp_path / "data"
    podaci.mkdir()
    (podaci / "pregledi_gs_v3.json").write_text(json.dumps([
        {"gb": "244", "polje": "taho_datum", "staro": "2024-12-05", "novo": "2026-12-02"},
        {"gb": "244", "polje": "taho_do", "staro": "2027-12-02", "novo": "2028-12-02"},
        {"gb": "233", "polje": "registracija_istek", "staro": None, "novo": "2026-11-07"},
        # U međuvremenu ručno upisano na ekranu → GS ga NE gazi
        {"gb": "45", "polje": "periodicki_datum", "staro": "2026-08-01", "novo": "2026-11-24"},
        {"gb": "9999", "polje": "pp_datum", "staro": None, "novo": "2026-11-30"},   # nema vozila
    ]), encoding="utf-8")
    monkeypatch.setattr(seed, "_DATA_DIR", podaci)

    db = _session()
    db.add(RegistarVozila(gb="244", taho_datum=date(2024, 12, 5), taho_do=date(2027, 12, 2)))
    db.add(RegistarVozila(gb="233"))
    db.add(RegistarVozila(gb="45", periodicki_datum=date(2026, 11, 30)))
    db.commit()

    seed.uskladi_preglede_gs_v3(db)

    r = db.get(RegistarVozila, "244")
    assert (r.taho_datum, r.taho_do) == (date(2026, 12, 2), date(2028, 12, 2))
    assert db.get(RegistarVozila, "233").registracija_istek == date(2026, 11, 7)
    assert db.get(RegistarVozila, "45").periodicki_datum == date(2026, 11, 30)
    pov = db.query(PovijestPregleda).all()
    assert len(pov) == 3 and all(p.izvor.startswith("GS PERIODIČKI") for p in pov)

    # Zastavica: drugi prolaz ne radi ništa
    r.taho_do = date(2029, 1, 1)
    db.commit()
    seed.uskladi_preglede_gs_v3(db)
    assert db.get(RegistarVozila, "244").taho_do == date(2029, 1, 1)
    assert db.query(PovijestPregleda).count() == 3
