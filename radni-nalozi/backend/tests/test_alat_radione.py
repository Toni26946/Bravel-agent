"""Alat radione (Veljko #720, 11.12.2026.): svakodnevni alat radione s nazivom i slikom
te evidencijom popravaka (poslano → popravljeno)."""
import io
import os
import sys
import tempfile
from datetime import date, timedelta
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
from app.routers.alat_radione import (
    dodaj, makni, na_popravak, popis, popravci, popravljeno, postavi_sliku, uredi, vrati_na_popis,
)


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _slika():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (50, 200, 50)).save(buf, format="JPEG")
    buf.seek(0)
    return UploadFile(file=buf, filename="alat.jpg", headers={"content-type": "image/jpeg"})


def test_popis_i_popravci(monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", tempfile.mkdtemp())
    db = _session()
    vod = Korisnik(ime="Veljko", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(vod); db.flush()

    a = dodaj(naziv="  Kompresor ", napomena="kod vrata", slika=_slika(), db=db, korisnik=vod)
    assert a["naziv"] == "Kompresor" and a["slika"].startswith("/uploads/")
    assert a["na_popravku"] is None and a["broj_popravaka"] == 0
    b = dodaj(naziv="Brusilica", napomena=None, slika=None, db=db, korisnik=vod)
    assert postavi_sliku(b["id"], slika=_slika(), db=db, _=vod)["slika"].startswith("/uploads/")
    assert [x["naziv"] for x in popis(svi=False, db=db, _=vod)] == ["Brusilica", "Kompresor"]

    # Bez opisa kvara se ne može na popravak
    with pytest.raises(HTTPException):
        na_popravak(a["id"], opis="  ", serviser=None, datum=None, db=db, korisnik=vod)
    # Datum u budućnosti ne može
    sutra = (date.today() + timedelta(days=1)).isoformat()
    with pytest.raises(HTTPException):
        na_popravak(a["id"], opis="curi zrak", serviser=None, datum=sutra, db=db, korisnik=vod)

    prije = (date.today() - timedelta(days=3)).isoformat()
    x = na_popravak(a["id"], opis="curi zrak", serviser="Servis Horvat", datum=prije, db=db, korisnik=vod)
    assert x["na_popravku"]["opis"] == "curi zrak" and x["na_popravku"]["poslano"] == prije
    assert x["na_popravku"]["serviser"] == "Servis Horvat" and x["na_popravku"]["upisao"] == "Veljko"
    # Dvaput na popravak ne može
    with pytest.raises(HTTPException):
        na_popravak(a["id"], opis="opet", serviser=None, datum=None, db=db, korisnik=vod)
    # Povrat prije slanja ne može
    with pytest.raises(HTTPException):
        popravljeno(a["id"], sto_napravljeno=None, datum=(date.today() - timedelta(days=5)).isoformat(), db=db, korisnik=vod)

    y = popravljeno(a["id"], sto_napravljeno="nova brtva", datum=None, db=db, korisnik=vod)
    assert y["na_popravku"] is None and y["broj_popravaka"] == 1
    assert y["zadnji_popravak"]["vraceno"] == date.today().isoformat()
    assert y["zadnji_popravak"]["sto_napravljeno"] == "nova brtva" and y["zadnji_popravak"]["zatvorio"] == "Veljko"
    # Popravljeno bez otvorenog popravka ne mijenja ništa
    assert popravljeno(a["id"], sto_napravljeno=None, datum=None, db=db, korisnik=vod)["broj_popravaka"] == 1

    na_popravak(a["id"], opis="pregorio motor", serviser=None, datum=None, db=db, korisnik=vod)
    pp = popravci(a["id"], db=db, _=vod)
    assert [p["opis"] for p in pp] == ["pregorio motor", "curi zrak"]   # najnoviji prvi

    # Uredi
    z = uredi(b["id"], naziv="Kutna brusilica", napomena="", db=db, _=vod)
    assert z["naziv"] == "Kutna brusilica" and z["napomena"] is None

    # Makni s popisa: povijest ostaje, alat se ne vidi u zadanom popisu
    makni(a["id"], db=db, _=vod)
    assert [x["naziv"] for x in popis(svi=False, db=db, _=vod)] == ["Kutna brusilica"]
    assert len(popis(svi=True, db=db, _=vod)) == 2
    assert len(popravci(a["id"], db=db, _=vod)) == 2
    # Maknut alat ne ide na popravak
    with pytest.raises(HTTPException):
        na_popravak(a["id"], opis="x", serviser=None, datum=None, db=db, korisnik=vod)
    assert vrati_na_popis(a["id"], db=db, _=vod)["aktivan"] is True
