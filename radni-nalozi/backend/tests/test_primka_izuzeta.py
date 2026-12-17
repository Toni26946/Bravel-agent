"""Skladište → Evidencija dijelova (17.12.2026.): primke osobe čije se primke ne uzimaju u obzir
(`cijene.BEZ_PRIMKI_KORISNIKA`, zadano Laura) nose oznaku `izuzeta` — popis ih po zadanom skriva
(kvačica „Bez primki: …"). Toni: „nisi maknul Laurine primke, ili stavi opciju da se maknu"."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Primka, Uloga
from app.schemas import PrimkaOut


def test_primka_izuzete_osobe_nosi_oznaku():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    laura = Korisnik(ime="Kraljiček Laura", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar)
    ak = Korisnik(ime="Akshay", korisnicko_ime="akshay", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add_all([laura, ak])
    db.commit()
    pl = Primka(dobavljac="X", kreirao_id=laura.id, stavke=[{"artikl": "Lanac", "kolicina": 2}])
    pa = Primka(dobavljac="Y", kreirao_id=ak.id, stavke=[{"artikl": "Lanac", "kolicina": 1}])
    db.add_all([pl, pa])
    db.commit()
    assert pl.izuzeta is True and pa.izuzeta is False
    # popis primki (GET /api/primke) šalje oznaku ekranu
    assert PrimkaOut.model_validate(pl).izuzeta is True
    assert PrimkaOut.model_validate(pa).izuzeta is False
