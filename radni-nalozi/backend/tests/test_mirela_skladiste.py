"""Mirela Azinović (ured) dobiva račun skladištara (Toni 17.12.2026.) — jednokratno, bez diranja postojećih lozinki."""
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
    db.add(Korisnik(ime="Azinović Mario", korisnicko_ime="mario.azinovic", lozinka_hash="M", uloga=Uloga.voditelj, aktivan=True))
    db.commit()
    seed.osiguraj_mirelu_skladiste(db)
    m = db.query(Korisnik).filter(Korisnik.korisnicko_ime == "mirela.azinovic").one()
    assert m.ime == "Azinović Mirela" and m.uloga == Uloga.skladistar and m.aktivan and m.lozinka_hash
    mario = db.query(Korisnik).filter(Korisnik.korisnicko_ime == "mario.azinovic").one()
    assert mario.uloga == Uloga.voditelj and mario.lozinka_hash == "M"      # Mario se ne dira
    seed.osiguraj_mirelu_skladiste(db)                                      # zastavica: drugi put ništa
    assert db.query(Korisnik).filter(Korisnik.ime == "Azinović Mirela").count() == 1


def test_postojeci_racun_zadrzava_lozinku(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    db, _ = _db()
    db.add(Korisnik(ime="Mirela Azinović", korisnicko_ime="mirela", lozinka_hash="STARI", uloga=Uloga.radnik, aktivan=False))
    db.commit()
    seed.osiguraj_mirelu_skladiste(db)
    m = db.query(Korisnik).filter(Korisnik.korisnicko_ime == "mirela").one()
    assert m.uloga == Uloga.skladistar and m.aktivan and m.lozinka_hash == "STARI"
    assert db.query(Korisnik).filter(Korisnik.korisnicko_ime == "mirela.azinovic").count() == 0
