"""Lozinke portala vidljive vlasniku (01.12.2026.): šifrirana kopija uz bcrypt hash."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import lozinke_vidljive as lv
from app.auth import hash_lozinka
from app.database import Base
from app.models import Korisnik, Uloga


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_sifriraj_desifriraj_i_nije_cisti_tekst():
    s = lv.sifriraj("Tajna1234")
    assert "Tajna1234" not in s
    assert lv.desifriraj(s) == "Tajna1234"
    assert lv.desifriraj(None) is None
    assert lv.desifriraj("smece") is None


def test_portal_postavi_pa_korisnik_sam_promijeni():
    from app.routers.korisnici import azuriraj, kreiraj, lozinke
    from app.routers.auth import promijeni_lozinku
    from app.schemas import KorisnikCreate, KorisnikUpdate, PromjenaLozinke
    db = _db()
    novi = kreiraj(KorisnikCreate(ime="Ivo Ivić", uloga=Uloga.radnik), _=None, db=db)
    k = db.get(Korisnik, novi.id)
    # nova lozinka je nasumična (ne više zajednička) i vlasnik je vidi
    assert novi.pocetna_lozinka and novi.pocetna_lozinka != "radnik123"
    assert lozinke(_=None, db=db)[str(k.id)] == novi.pocetna_lozinka
    azuriraj(k.id, KorisnikUpdate(lozinka="Nova12345"), _=None, db=db)
    assert lozinke(_=None, db=db)[str(k.id)] == "Nova12345"
    promijeni_lozinku(PromjenaLozinke(stara_lozinka="Nova12345", nova_lozinka="Osobna999"), korisnik=k, db=db)
    assert lozinke(_=None, db=db)[str(k.id)] is None


def test_jednokratno_prepoznaj_zadane():
    db = _db()
    a = Korisnik(ime="A", korisnicko_ime="a", lozinka_hash=hash_lozinka("radnik123"), uloga=Uloga.radnik)
    b = Korisnik(ime="B", korisnicko_ime="b", lozinka_hash=hash_lozinka("NestoSvoje1"), uloga=Uloga.radnik)
    c = Korisnik(ime="C", korisnicko_ime="c", lozinka_hash="!", uloga=Uloga.radnik)
    db.add_all([a, b, c]); db.commit()
    assert lv.jednokratno_prepoznaj_zadane(db) == 1
    assert lv.desifriraj(a.lozinka_vidljiva) == "radnik123"
    assert b.lozinka_vidljiva is None and c.lozinka_vidljiva is None
    assert lv.jednokratno_prepoznaj_zadane(db) == 0   # guard: samo jednom
