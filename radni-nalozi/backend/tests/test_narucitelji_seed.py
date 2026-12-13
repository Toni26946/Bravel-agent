"""Jednokratno označavanje naručitelja (WhatsApp #764): Akshay i Marina Pejković se
moraju nuditi u „Naručio…" na Evidenciji dijelova; ostali se ne diraju."""
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import seed
from app.database import Base
from app.models import Korisnik, Uloga


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _k(ime, kor):
    return Korisnik(ime=ime, korisnicko_ime=kor, lozinka_hash="x", uloga=Uloga.radnik, aktivan=True)


def test_oznaci_akshay_i_marina(tmp_path, monkeypatch):
    monkeypatch.setattr(seed.settings, "upload_dir", str(tmp_path / "uploads"))
    db = _session()
    db.add_all([_k("Akshay", "akshay"), _k("Habijanec Pejković Marina", "marina"),
                _k("Kobeščak Davor", "davor")])
    db.commit()

    seed.oznaci_narucitelje_akshay_marina(db)

    po_imenu = {k.korisnicko_ime: k.narucitelj for k in db.query(Korisnik).all()}
    assert po_imenu["akshay"] is True
    assert po_imenu["marina"] is True
    assert not po_imenu["davor"]

    # Zastavica: ako voditelj kasnije makne oznaku, drugi prolaz je ne vraća
    k = db.query(Korisnik).filter_by(korisnicko_ime="akshay").one()
    k.narucitelj = False
    db.commit()
    seed.oznaci_narucitelje_akshay_marina(db)
    assert db.query(Korisnik).filter_by(korisnicko_ime="akshay").one().narucitelj is False
