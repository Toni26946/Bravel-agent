"""Anamarija dobiva račun skladištara (Toni 14.12.2026.) — jednokratno, bez diranja postojećih lozinki."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from app import seed
from app.config import settings
from app.models import Korisnik, Uloga
from test_neizdano import _db


def test_kreira_racun_skladistara(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    db, _ = _db()
    seed.osiguraj_anamariju_skladiste(db)
    a = db.query(Korisnik).filter(Korisnik.korisnicko_ime == "anamarija").one()
    assert a.uloga == Uloga.skladistar and a.aktivan and a.narucitelj and a.lozinka_hash
    seed.osiguraj_anamariju_skladiste(db)                       # zastavica: drugi put ništa
    assert db.query(Korisnik).filter(Korisnik.ime == "Anamarija").count() == 1


def test_postojeci_racun_zadrzava_lozinku(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    db, _ = _db()
    db.add(Korisnik(ime="Anamarija Horvat", korisnicko_ime="a.horvat", lozinka_hash="STARI", uloga=Uloga.radnik, aktivan=False))
    db.commit()
    seed.osiguraj_anamariju_skladiste(db)
    a = db.query(Korisnik).filter(Korisnik.korisnicko_ime == "a.horvat").one()
    assert a.uloga == Uloga.skladistar and a.aktivan and a.lozinka_hash == "STARI"
    assert db.query(Korisnik).filter(Korisnik.korisnicko_ime == "anamarija").count() == 0
