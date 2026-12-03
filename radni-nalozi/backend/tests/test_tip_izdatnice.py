"""Tip izdatnice: utrošeni rezervni dijelovi / osnovno sredstvo — zasebne izdatnice u Aprossu (03.12.2026.)."""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Izdatnica, Korisnik, Nalog, StatusNaloga, Uloga, Vozilo


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _nalog(db):
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.voditelj)
    v = Vozilo(gb="79")
    db.add_all([k, v]); db.commit()
    n = Nalog(broj="RN-1", vozilo_id=v.id, naslov="x", kreirao_id=k.id,
              status=StatusNaloga.zatvoren, zatvoren=datetime.now(timezone.utc))
    db.add(n); db.commit()
    return k, n


def test_po_tipu_salje_zasebno(monkeypatch):
    from app import aross, izdatnice_auto
    from app.routers import integracije
    db = _db()
    k, n = _nalog(db)
    db.add_all([
        Izdatnica(nalog_id=n.id, vozilo_gb="79", artikl_sifra=1, artikl_naziv="Filter", kolicina=1, kreirao_id=k.id),
        Izdatnica(nalog_id=n.id, vozilo_gb="79", artikl_sifra=2, artikl_naziv="Dizalica", kolicina=1, kreirao_id=k.id, tip="osnovno"),
    ])
    db.commit()
    poslano = []

    def lazni(broj, datum, skl, mt, stavke, napomena=None, db=None):
        poslano.append((napomena, [s["sifraArtikla"] for s in stavke]))
        return [{"erpBrojIzdatnice": 100 + len(poslano)}]
    monkeypatch.setattr(aross, "kreiraj_izdatnicu", lazni)
    monkeypatch.setattr(integracije, "_nadji_mjesto_troska", lambda db, nalog: {"sifra": 79})
    monkeypatch.setattr(izdatnice_auto, "_skladiste_roba", lambda db: 2)
    assert izdatnice_auto.posalji_nalog(db, n) == 102
    assert poslano[0] == ("Utrošeni rezervni dijelovi · Radni nalog RN-1, GB 79", [1])
    assert poslano[1] == ("Osnovno sredstvo · Radni nalog RN-1, GB 79", [2])
    brojevi = {i.artikl_naziv: i.apross_broj for i in db.query(Izdatnica).all()}
    assert brojevi == {"Filter": 101, "Dizalica": 102}


def test_promjena_tipa():
    from app.routers.nalozi import IzdatnicaTipIn, izdatnica_tip
    db = _db()
    k, n = _nalog(db)
    i = Izdatnica(nalog_id=n.id, vozilo_gb="79", artikl_naziv="Dizalica", kolicina=1, kreirao_id=k.id)
    db.add(i); db.commit()
    assert i.tip == "dijelovi"
    assert izdatnica_tip(n.id, i.id, IzdatnicaTipIn(tip="osnovno"), korisnik=k, db=db)["tip"] == "osnovno"
    with pytest.raises(HTTPException) as e:
        izdatnica_tip(n.id, i.id, IzdatnicaTipIn(tip="nesto"), korisnik=k, db=db)
    assert e.value.status_code == 400
    i.apross_broj = 5; db.commit()
    with pytest.raises(HTTPException) as e:
        izdatnica_tip(n.id, i.id, IzdatnicaTipIn(tip="dijelovi"), korisnik=k, db=db)
    assert e.value.status_code == 409
