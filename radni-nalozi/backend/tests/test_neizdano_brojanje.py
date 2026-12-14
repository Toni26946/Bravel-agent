"""Inventura neizdanih dijelova (14.12.2026.): popis po artiklu poredan po polici, upis brojanja, razlike."""
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import InventuraStavka, Korisnik, Primka, RegistarVozila, SkladisteRegal, Uloga  # noqa: E402
from app.routers import neizdano_brojanje as nb  # noqa: E402


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    k = Korisnik(ime="Akshay", korisnicko_ime="ak", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.flush()
    r1, r2 = SkladisteRegal(oznaka="R2"), SkladisteRegal(oznaka="R10")
    db.add_all([r1, r2, RegistarVozila(gb="174")]); db.flush()
    d = (date.today() - timedelta(days=20)).isoformat()
    st = lambda sif, art, kol, cij: {"artikl": art, "sifra": sif, "kolicina": kol, "jedinica": "kom", "cijena": cij}
    db.add(Primka(dobavljac="FRENUM", broj_otpremnice="1", datum=date.fromisoformat(d), kreirao_id=k.id, apross_broj=None,
                  stavke=[st(101, "FILTER ZRAKA", 2, 10.0), st(102, "REMEN", 1, 50.0), st(103, "ULJE", 4, 5.0)]))
    db.add(Primka(dobavljac="CIAK", broj_otpremnice="2", datum=date.fromisoformat(d), kreirao_id=k.id,
                  stavke=[st(101, "FILTER ZRAKA", 1, 10.0)]))
    # lokacije iz inventure: 102 na R10-P1, 101 na R2-P3; 103 bez lokacije
    db.add_all([InventuraStavka(sifra=102, naziv="REMEN", regal_id=r2.id, polica=1, kolicina=1),
                InventuraStavka(sifra=101, naziv="FILTER ZRAKA", regal_id=r1.id, polica=3, kolicina=3)])
    db.commit()
    return db, k


def test_popis_po_artiklu_poredan_po_polici():
    db, _ = _db()
    redovi = nb.popis_za_brojanje(db)
    assert [r["sifra"] for r in redovi] == [101, 102, 103]            # R2-P3, R10-P1 (brojevi kao brojevi), bez lokacije
    f = redovi[0]
    assert f["neizdano"] == 3 and f["iznos"] == 30.0 and f["primki"] == 2 and f["lokacija"] == "R2-P3"
    assert redovi[2]["lokacija"] is None and redovi[2]["iznos"] == 20.0


def test_upis_brojanja_i_razlike():
    db, k = _db()
    assert nb.upisi(101, nb.BrojanjeIn(stvarno=3), db=db, korisnik=k)["ok"]            # točno
    nb.upisi(102, nb.BrojanjeIn(stvarno=0, gb="174"), db=db, korisnik=k)               # ugrađeno na GB 174
    nb.upisi(103, nb.BrojanjeIn(stvarno=1), db=db, korisnik=k)                         # manjak 3
    p = nb.popis(db=db, _=k)
    assert p["ukupno"] == 3 and p["prebrojano"] == 3
    r = nb.razlike(db=db, _=k)
    assert r["prebrojano"] == 3 and r["s_razlikom"] == 2 and r["bez_razlike"] == 1
    po = {x["sifra"]: x for x in r["razlike"]}
    assert po[102]["razlika"] == -1 and po[102]["gb"] == "174" and po[102]["iznos_razlike"] == -50.0
    assert po[103]["razlika"] == -3 and po[103]["iznos_razlike"] == -15.0
    # ponovno brojanje zamjenjuje staro; poništenje vraća na popis
    nb.upisi(103, nb.BrojanjeIn(stvarno=4), db=db, korisnik=k)
    assert nb.razlike(db=db, _=k)["s_razlikom"] == 1
    nb.ponisti(103, db=db, _=k)
    assert nb.popis(db=db, _=k)["prebrojano"] == 2


def test_upis_odbija_nepoznat_gb_i_artikl():
    db, k = _db()
    with pytest.raises(HTTPException) as e:
        nb.upisi(101, nb.BrojanjeIn(stvarno=0, gb="999"), db=db, korisnik=k)
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        nb.upisi(555, nb.BrojanjeIn(stvarno=1), db=db, korisnik=k)
    assert e.value.status_code == 404
