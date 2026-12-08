"""Seed bez upisanih lozinki (08.12.2026.): lozinka iz okoline ili nasumična; postojeći se ne resetiraju."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import lozinke_vidljive as lv
from app import seed as S
from app.auth import hash_lozinka, provjeri_lozinku
from app.database import Base
from app.models import Korisnik, Uloga


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_u_seedu_nema_upisanih_lozinki():
    tekst = Path(S.__file__).read_text(encoding="utf-8")
    # nekadašnji oblik „Ime1234" ne smije biti u kodu
    assert not re.search(r'"[A-Z][a-z]+\d{4}"', tekst)
    assert all(len(b) == 4 for b in S._BATCH_KORISNICI)


def test_pocetna_lozinka_iz_okoline_ili_nasumicna(monkeypatch):
    monkeypatch.setenv("SEED_LOZINKA_MARIO_AZINOVIC", "iz-okoline-123")
    assert S._pocetna_lozinka("mario.azinovic") == "iz-okoline-123"
    monkeypatch.delenv("SEED_LOZINKA_MARIO_AZINOVIC")
    a, b = S._pocetna_lozinka("mario.azinovic"), S._pocetna_lozinka("mario.azinovic")
    assert a != b and len(a) >= 12


def test_novi_racun_dobije_lozinku_vidljivu_vlasniku(monkeypatch, tmp_path):
    monkeypatch.setattr(S.settings, "upload_dir", str(tmp_path / "uploads"))
    db = _db()
    S.osiguraj_dodatne_korisnike(db)
    k = db.query(Korisnik).filter_by(korisnicko_ime="mario.azinovic").one()
    loz = lv.desifriraj(k.lozinka_vidljiva)
    assert loz and provjeri_lozinku(loz, k.lozinka_hash)


def test_postojeci_racun_se_ne_resetira_kad_je_zastavica(monkeypatch, tmp_path):
    monkeypatch.setattr(S.settings, "upload_dir", str(tmp_path / "uploads"))
    (tmp_path / ".korisnici_batch_v2").write_text("done", encoding="utf-8")
    db = _db()
    h = hash_lozinka("Osobna-lozinka-1")
    db.add(Korisnik(ime="Mario Azinović", korisnicko_ime="mario.azinovic",
                    lozinka_hash=h, uloga=Uloga.voditelj, aktivan=True))
    db.commit()
    S.osiguraj_dodatne_korisnike(db)
    k = db.query(Korisnik).filter_by(korisnicko_ime="mario.azinovic").one()
    assert k.lozinka_hash == h
