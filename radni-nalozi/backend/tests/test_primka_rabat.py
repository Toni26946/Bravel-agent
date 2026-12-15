"""Primka: rabat dobavljača po stavci — u skladište ide cijena NAKON rabata (#872, 15.12.2026.)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Uloga
from app.schemas import PrimkaCreate, PrimkaOut, PrimkaStavka


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_stavka_racuna_cijenu_nakon_rabata():
    s = PrimkaStavka(artikl="Filter", cijena=100, rabat="25")
    assert s.cijena == 75 and s.cijena_bez_rabata == 100 and s.rabat == 25
    # ponovno čitanje spremljenog zapisa ne smije rabat oduzeti dvaput
    s2 = PrimkaStavka.model_validate(s.model_dump())
    assert s2.cijena == 75 and s2.cijena_bez_rabata == 100


def test_bez_rabata_ostaje_kao_prije():
    for r in (None, "", 0, 100, -5, "abc"):
        s = PrimkaStavka(artikl="Ulje", cijena=12.5, rabat=r)
        assert s.cijena == 12.5 and s.rabat is None and s.cijena_bez_rabata is None
    stara = PrimkaStavka.model_validate({"artikl": "Stara", "cijena": 9.9})
    assert stara.cijena == 9.9 and stara.rabat is None


def test_ai_rabat_i_spremanje():
    from app.routers.primke import _stavke, kreiraj
    st = _stavke([{"artikl": "Disk", "kolicina": 2, "cijena": "80", "rabat": 30},
                  {"artikl": "Vijak", "kolicina": 1, "cijena": 2}])
    assert st[0].cijena == 56 and st[0].cijena_bez_rabata == 80
    assert st[1].cijena == 2 and st[1].rabat is None
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.commit()
    p = kreiraj(PrimkaCreate(dobavljac="FRENUM", stavke=[
        {"artikl": "Disk", "kolicina": 2, "cijena": 80, "rabat": 30}]), korisnik=k, db=db)
    assert p.stavke[0]["cijena"] == 56 and p.stavke[0]["rabat"] == 30
    out = PrimkaOut.model_validate(p)
    assert out.stavke[0].cijena == 56 and out.stavke[0].cijena_bez_rabata == 80
