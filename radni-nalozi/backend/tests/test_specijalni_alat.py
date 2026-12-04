"""Specijalni alat (Veljko #539, 04.12.2026.): popis alata sa slikama, uz svaki se bira
radnik koji ga je privremeno uzeo; vrijeme uzimanja i vraćanja upisuje se samo."""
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
from app.routers.specijalni_alat import (
    dodaj, makni, popis, postavi_sliku, povijest, uredi, uzmi, vrati, vrati_na_popis,
)


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _ljudi(db):
    vod = Korisnik(ime="Veljko", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    ivo = Korisnik(ime="Ivo", korisnicko_ime="ivo", lozinka_hash="x", uloga=Uloga.radnik)
    ana = Korisnik(ime="Ana", korisnicko_ime="ana", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Korisnik(ime="Vozač", korisnicko_ime="voz", lozinka_hash="x", uloga=Uloga.vozac)
    db.add_all([vod, ivo, ana, voz]); db.flush()
    return vod, ivo, ana, voz


def _slika():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (50, 50, 200)).save(buf, format="JPEG")
    buf.seek(0)
    return UploadFile(file=buf, filename="alat.jpg", headers={"content-type": "image/jpeg"})


def test_uzmi_vrati_povijest(monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", tempfile.mkdtemp())
    db = _session()
    vod, ivo, ana, voz = _ljudi(db)

    a = dodaj(naziv="  Izvlakač glavčine ", napomena=None, slika=_slika(), db=db, korisnik=vod)
    assert a["naziv"] == "Izvlakač glavčine" and a["slika"].startswith("/uploads/") and a["kod"] is None
    b = dodaj(naziv="Dijagnostika Jaltest", napomena="u kovčegu", slika=None, db=db, korisnik=vod)
    assert postavi_sliku(b["id"], slika=_slika(), db=db, _=vod)["slika"].startswith("/uploads/")

    # Ivo uzme — vrijeme se upiše samo
    x = uzmi(a["id"], radnik_id=ivo.id, db=db, korisnik=vod)
    assert x["kod"]["radnik_ime"] == "Ivo" and x["kod"]["uzeto"] and x["kod"]["vraceno"] is None
    assert x["kod"]["upisao_uzeto"] == "Veljko"
    # isti radnik ponovno → ništa novo
    uzmi(a["id"], radnik_id=ivo.id, db=db, korisnik=vod)
    assert len(povijest(a["id"], db=db, _=vod)) == 1

    # Ana uzme dok je kod Ive → Ivi se samo upiše vraćanje
    y = uzmi(a["id"], radnik_id=ana.id, db=db, korisnik=vod)
    assert y["kod"]["radnik_ime"] == "Ana"
    pov = povijest(a["id"], db=db, _=vod)
    assert [p["radnik_ime"] for p in pov] == ["Ana", "Ivo"]
    assert pov[1]["vraceno"] and pov[0]["vraceno"] is None

    # vraćeno → alat je slobodan, povijest ostaje
    z = vrati(a["id"], db=db, korisnik=vod)
    assert z["kod"] is None
    assert all(p["vraceno"] for p in povijest(a["id"], db=db, _=vod))

    # popis po nazivu; vozač ne može uzeti alat
    assert [s["naziv"] for s in popis(svi=False, db=db, _=vod)] == ["Dijagnostika Jaltest", "Izvlakač glavčine"]
    with pytest.raises(HTTPException):
        uzmi(a["id"], radnik_id=voz.id, db=db, korisnik=vod)

    # uređivanje naziva
    assert uredi(b["id"], naziv="Jaltest", napomena="", db=db, _=vod)["naziv"] == "Jaltest"

    # makni s popisa: otvorena posudba se zatvori, povijest ostaje
    uzmi(b["id"], radnik_id=ivo.id, db=db, korisnik=vod)
    m = makni(b["id"], db=db, korisnik=vod)
    assert not m["aktivan"] and m["kod"] is None
    assert len(popis(svi=False, db=db, _=vod)) == 1 and len(popis(svi=True, db=db, _=vod)) == 2
    with pytest.raises(HTTPException):
        uzmi(b["id"], radnik_id=ivo.id, db=db, korisnik=vod)
    assert vrati_na_popis(b["id"], db=db, _=vod)["aktivan"]
    assert len(povijest(b["id"], db=db, _=vod)) == 1


def test_provjere_unosa():
    db = _session()
    vod, ivo, *_ = _ljudi(db)
    with pytest.raises(HTTPException):
        dodaj(naziv="  ", napomena=None, slika=None, db=db, korisnik=vod)
    a = dodaj(naziv="Moment ključ", napomena=None, slika=None, db=db, korisnik=vod)
    with pytest.raises(HTTPException):
        uzmi(a["id"], radnik_id=9999, db=db, korisnik=vod)
    with pytest.raises(HTTPException):
        uzmi(9999, radnik_id=ivo.id, db=db, korisnik=vod)
