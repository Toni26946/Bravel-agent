"""Evidencija RV: dva istovremena spremanja istog novog dana ne smiju dati 500
(Akshay 09.12.2026. — „Error 500" nakon upisa OD pa odmah DO)."""
import os
import sys
from datetime import date
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import EvidencijaRV, Korisnik, Uloga
from app.routers import evidencija as ev
from app.schemas import EvidencijaUnos


def test_sudar_inserta_postaje_azuriranje(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'ev.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, autoflush=False)
    db = S()
    k = Korisnik(ime="Test Radnik", korisnicko_ime="test", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.commit()
    d = date(2026, 12, 9)

    # Prvi zahtjev (OD) je već upisao redak u DRUGOJ sesiji …
    drugi = S()
    drugi.add(EvidencijaRV(korisnik_id=k.id, datum=d, od="07:00", redovni=0, prekovremeni=0))
    drugi.commit(); drugi.close()

    # … a ovaj zahtjev (DO) ga u svom upitu još „nije vidio".
    pravi_query = db.query
    prvi = {"da": True}

    class _Prazno:
        def filter(self, *a, **kw): return self
        def first(self): return None

    def query(model, *a, **kw):
        if model is EvidencijaRV and prvi["da"]:
            prvi["da"] = False
            return _Prazno()
        return pravi_query(model, *a, **kw)

    db.query = query
    out = ev.upsert(EvidencijaUnos(korisnik_id=k.id, datum=d, od="07:00", do="15:00", kod=""), korisnik=k, db=db)
    assert out.od == "07:00" and out.do == "15:00" and out.redovni == 8
    db.query = pravi_query
    assert db.query(EvidencijaRV).count() == 1
