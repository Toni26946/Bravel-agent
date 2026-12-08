"""Nesklad stranica mehaničara ↔ Plan (08.12.2026., povod Ankudy GB 499 „Čeka potvrdu" dok mjerač teče)."""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import (Korisnik, Nalog, Operacija, StatusNaloga, Uloga, Vozilo, Zadatak,  # noqa: E402
                        ZadatakRadnikVrijeme)
from app.nesklad import provjeri  # noqa: E402

SAD = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    meh = Korisnik(ime="Ankudy", korisnicko_ime="ankudy", lozinka_hash="x", uloga=Uloga.radnik,
                   aktivan=True, prijavljuje_se=True)
    v = Vozilo(gb="499", registracija="ZG499AA")
    db.add_all([meh, v]); db.flush()
    n = Nalog(broj="RN-499", vozilo_id=v.id, naslov="x", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="KOČNICE"); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="Pločice")
    z.radnici = [meh]
    db.add(z); db.commit()
    return db, meh, z


def test_slaze_se_kad_radi():
    db, meh, z = _db()
    z.zapoceto = SAD
    db.add(ZadatakRadnikVrijeme(zadatak_id=z.id, radnik_id=meh.id, zapoceto=SAD)); db.commit()
    r = provjeri(db)
    assert r["ukupno"] == 0 and r["provjereno_mehanicara"] == 1


def test_mjerac_tece_a_plan_ceka_potvrdu():
    db, meh, z = _db()
    z.ceka_potvrdu = True   # Plan: „Čeka potvrdu"
    db.add(ZadatakRadnikVrijeme(zadatak_id=z.id, radnik_id=meh.id, zapoceto=SAD)); db.commit()
    r = provjeri(db)
    assert r["ukupno"] >= 1 and any("Čeka potvrdu" in x for x in r["nesklad"])


def test_plan_u_tijeku_a_nikome_ne_tece():
    db, meh, z = _db()
    z.zapoceto = SAD
    db.add(ZadatakRadnikVrijeme(zadatak_id=z.id, radnik_id=meh.id, zapoceto=None)); db.commit()
    r = provjeri(db)
    assert any("ne teče nikome" in x for x in r["nesklad"])
