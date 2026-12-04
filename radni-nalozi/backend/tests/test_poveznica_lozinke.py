"""Poveznica za postavljanje lozinke (04.12.2026.): jednokratna, 48 h, lozinka nikad porukom."""
import os
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auth import provjeri_lozinku
from app.database import Base
from app.models import Korisnik, PoveznicaLozinke, Uloga


class _Req:
    base_url = "https://rn.test/"


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    toni = Korisnik(ime="Toni", korisnicko_ime="toni", lozinka_hash="x", uloga=Uloga.voditelj)
    darko = Korisnik(ime="Darko Jendriš", korisnicko_ime="darko.jendris", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add_all([toni, darko]); db.commit()
    return db, toni, darko


def _oznaka(url):
    return url.rsplit("/lozinka/", 1)[1]


def test_poveznica_postavi_lozinku_jednom(monkeypatch):
    from app.config import settings
    from app.routers import poveznica_lozinke as pl
    monkeypatch.setattr(settings, "javni_url", "https://rn.test", raising=False)
    db, toni, darko = _db()
    out = pl.napravi(darko.id, pl.PoveznicaIn(), _Req(), db=db, vlasnik=toni)
    assert out["url"].startswith("https://rn.test/lozinka/") and "whatsapp" not in out
    oz = _oznaka(out["url"])
    # u bazi je samo hash
    assert db.query(PoveznicaLozinke).one().oznaka_hash != oz
    assert pl.provjeri(oz, db=db)["korisnicko_ime"] == "darko.jendris"
    with pytest.raises(Exception):
        pl.LozinkaIn(lozinka="kratka")
    pl.postavi(oz, pl.LozinkaIn(lozinka="Darkova-lozinka-1"), db=db)
    db.refresh(darko)
    assert provjeri_lozinku("Darkova-lozinka-1", darko.lozinka_hash) and darko.lozinka_vidljiva is None
    with pytest.raises(HTTPException) as e:   # drugi put ne vrijedi
        pl.postavi(oz, pl.LozinkaIn(lozinka="Netko-drugi-22"), db=db)
    assert e.value.status_code == 404


def test_nova_poveznica_gasi_staru_i_istek(monkeypatch):
    from app.routers import poveznica_lozinke as pl
    db, toni, darko = _db()
    stara = _oznaka(pl.napravi(darko.id, pl.PoveznicaIn(), _Req(), db=db, vlasnik=toni)["url"])
    nova = _oznaka(pl.napravi(darko.id, pl.PoveznicaIn(), _Req(), db=db, vlasnik=toni)["url"])
    with pytest.raises(HTTPException):
        pl.provjeri(stara, db=db)
    assert pl.provjeri(nova, db=db)
    p = db.query(PoveznicaLozinke).filter(PoveznicaLozinke.iskoristena.is_(None)).all()
    for x in p:
        x.vrijedi_do = pl._sad() - timedelta(minutes=1)
    db.commit()
    with pytest.raises(HTTPException):
        pl.provjeri(nova, db=db)
    with pytest.raises(HTTPException):
        pl.provjeri("krivo", db=db)


def test_whatsapp_ide_s_poveznicom_bez_lozinke(monkeypatch):
    from app.routers import poveznica_lozinke as pl
    db, toni, darko = _db()
    poslano = {}
    monkeypatch.setattr(pl, "_posalji_wa", lambda ime, broj, poruka: poslano.update(ime=ime, broj=broj, poruka=poruka) or {"poslano": True})
    out = pl.napravi(darko.id, pl.PoveznicaIn(broj="385912792621"), _Req(), db=db, vlasnik=toni)
    assert out["whatsapp"]["poslano"] and poslano["broj"] == "385912792621"
    assert out["url"] in poslano["poruka"] and "darko.jendris" in poslano["poruka"]
