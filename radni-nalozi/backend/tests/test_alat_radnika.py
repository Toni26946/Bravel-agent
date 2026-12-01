"""Alat radnika (Veljko #490, 30.11.2026.): što je radnik zadužio, kada, sa slikom;
povrat (razduženje) prebacuje stavku u povijest, ništa se ne briše."""
import io
import os
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base
from app.models import Korisnik, Uloga
from app.routers.alat_radnika import obrisi, ponisti_razduzenje, popis, postavi_sliku, radnici, razduzi, zaduzi


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _ljudi(db):
    vod = Korisnik(ime="Veljko", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    meh = Korisnik(ime="Ivo Mehaničar", korisnicko_ime="ivo", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Korisnik(ime="Vozač", korisnicko_ime="voz", lozinka_hash="x", uloga=Uloga.vozac)
    db.add_all([vod, meh, voz]); db.flush()
    return vod, meh


def _slika():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 50, 50)).save(buf, format="JPEG")
    buf.seek(0)
    return UploadFile(file=buf, filename="alat.jpg", headers={"content-type": "image/jpeg"})


def test_zaduzi_razduzi_povijest(monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", tempfile.mkdtemp())
    db = _session()
    vod, meh = _ljudi(db)

    a = zaduzi(radnik_id=meh.id, naziv="  Udarni odvijač  ", kolicina=1, datum="2026-11-30",
               napomena=None, slika=_slika(), db=db, korisnik=vod)
    assert a["naziv"] == "Udarni odvijač" and a["radnik_ime"] == "Ivo Mehaničar"
    assert a["datum_zaduzenja"] == "2026-11-30" and a["aktivan"] and a["zaduzio"] == "Veljko"
    assert a["slika"].startswith("/uploads/")
    b = zaduzi(radnik_id=meh.id, naziv="Set ključeva", kolicina=2, datum=None, napomena="u kutiji",
               slika=None, db=db, korisnik=vod)
    assert b["slika"] is None and b["kolicina"] == 2

    # popis radnika: vozači se ne nude, mehaničar drži 2 alata
    r = {x["ime"]: x for x in radnici(db=db, _=vod)}
    assert "Vozač" not in r and r["Ivo Mehaničar"]["aktivnih"] == 2

    # slika se može dodati naknadno
    assert postavi_sliku(b["id"], slika=_slika(), db=db, _=vod)["slika"].startswith("/uploads/")

    # povrat → nestaje s aktivnog popisa, ostaje u povijesti
    v = razduzi(a["id"], datum="2026-12-01", db=db, korisnik=vod)
    assert v["datum_razduzenja"] == "2026-12-01" and not v["aktivan"] and v["razduzio"] == "Veljko"
    assert [x["id"] for x in popis(radnik_id=meh.id, sve=False, db=db, _=vod)] == [b["id"]]
    assert len(popis(radnik_id=meh.id, sve=True, db=db, _=vod)) == 2
    assert {x["ime"]: x for x in radnici(db=db, _=vod)}["Ivo Mehaničar"]["aktivnih"] == 1

    # poništi krivi povrat
    assert ponisti_razduzenje(a["id"], db=db, _=vod)["aktivan"]

    obrisi(b["id"], db=db, _=vod)
    assert len(popis(radnik_id=meh.id, sve=True, db=db, _=vod)) == 1


def test_provjere_unosa():
    db = _session()
    vod, meh = _ljudi(db)
    with pytest.raises(HTTPException):
        zaduzi(radnik_id=meh.id, naziv="  ", kolicina=1, datum=None, napomena=None, slika=None, db=db, korisnik=vod)
    with pytest.raises(HTTPException):
        zaduzi(radnik_id=9999, naziv="Čekić", kolicina=1, datum=None, napomena=None, slika=None, db=db, korisnik=vod)
    with pytest.raises(HTTPException):
        zaduzi(radnik_id=meh.id, naziv="Čekić", kolicina=0, datum=None, napomena=None, slika=None, db=db, korisnik=vod)
