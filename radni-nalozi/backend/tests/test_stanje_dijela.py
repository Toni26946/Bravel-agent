"""Stanje predloženog dijela na nalogu (08.12.2026.): polica iz inventure, je li već naručen,
je li stigao dio rezerviran za drugi otvoreni nalog. Mehaničar (radnik) nema pristup."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (InventuraStavka, Korisnik, Nalog, NarudzbaDio, SkladisteRegal, StatusNaloga,
                        Uloga, Vozilo)
from app.routers import narudzbe as N


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_stanje_dijela_naruceno_rezervirano_polica():
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k)
    v = Vozilo(gb="438")
    db.add(v)
    db.commit()
    ovaj = Nalog(broj="RN-1", vozilo_id=v.id, naslov="Kočnice", kreirao_id=k.id)
    drugi = Nalog(broj="RN-2", vozilo_id=v.id, naslov="Kočnice", kreirao_id=k.id)
    zatvoren = Nalog(broj="RN-3", vozilo_id=v.id, naslov="Staro", kreirao_id=k.id, status=StatusNaloga.zatvoren)
    db.add_all([ovaj, drugi, zatvoren])
    r = SkladisteRegal(oznaka="R3")
    db.add(r)
    db.commit()
    db.add(InventuraStavka(sifra=29087, naziv="Pločice", kataloski="29087", regal_id=r.id, polica=2, kolicina=4))
    db.add_all([
        NarudzbaDio(nalog_id=drugi.id, vozilo_gb="438", naziv="Pločice", kataloski="29087", status="stiglo", trazio_id=k.id),
        NarudzbaDio(nalog_id=zatvoren.id, vozilo_gb="438", naziv="Pločice", kataloski="29087", status="stiglo", trazio_id=k.id),
        NarudzbaDio(nalog_id=ovaj.id, vozilo_gb="438", naziv="Pločice", kataloski="29087", status="naruceno", trazio_id=k.id),
        NarudzbaDio(nalog_id=drugi.id, vozilo_gb="438", naziv="Filter ulja", kataloski="W712", status="trazeno", trazio_id=k.id),
    ])
    db.commit()

    s = N.stanje_dijela(sifra=29087, kataloski="29 087", naziv="Pločice kočnice", nalog_id=ovaj.id, kolicina=None, gb=None, korisnik=k, db=db)
    assert s["apross"] is False and s["stanje"] is None          # Apross nije spojen u testu
    assert s["police"] == [{"regal": "R3", "polica": 2, "kolicina": 4, "upisano": s["police"][0]["upisano"]}]
    assert [x["nalog_broj"] for x in s["naruceno"]] == ["RN-1"] and s["naruceno"][0]["ovaj_nalog"] is True
    assert [x["nalog_broj"] for x in s["rezervirano"]] == ["RN-2"]   # zatvoreni nalog se ne broji


def test_mehanicar_nema_pristup():
    dep = N.skladiste
    radnik = Korisnik(ime="M", korisnicko_ime="m", lozinka_hash="x", uloga=Uloga.radnik)
    with pytest.raises(HTTPException):
        dep(radnik)
