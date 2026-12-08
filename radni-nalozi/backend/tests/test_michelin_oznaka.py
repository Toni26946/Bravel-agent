"""🛞 Michelin ugovor — od 08.12.2026. glavni izvor su Radni nalozi (Vozila → Michelin ugovor).
Podaci i dnevnik se jednokratno prenose iz Flota OS-a; svaka promjena na ekranu ide u povijest."""
import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import michelin
from app.database import Base
from app.models import Korisnik, MichelinPovijest, RegistarVozila, Uloga
from app.routers.vozila import (
    MichelinUnos, MichelinUvoz, _michelin_ovlast, michelin_popis, michelin_povijest,
    michelin_uredi, michelin_uvoz, pregledi,
)
from app.schemas import RegistarVozilaOut


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _voditelj(db):
    k = Korisnik(ime="Karthick", korisnicko_ime="karthick", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(k)
    db.commit()
    return k


def test_shema_ima_michelin():
    o = RegistarVozilaOut(gb="448", status="aktivno")
    assert o.michelin is None
    o.michelin = {"ugovor": True}
    assert o.model_dump()["michelin"] == {"ugovor": True}


def test_uvoz_iz_flote_s_povijescu_i_bez_gazenja():
    db = _session()
    k = _voditelj(db)
    # Već upisano u RN-u prije prijenosa → prijenos ga ne gazi
    michelin.postavi(db, "500", True, broj="RN-1", autor="Karthick")
    zapisi = [
        {"gb": "448", "ugovor": True, "broj": None, "od": None, "do": None, "autor": "Claude", "ts": "2026-12-08T10:00:00"},
        {"gb": "045", "ugovor": False, "autor": "Claude", "ts": "2026-12-08T10:00:00"},
        {"gb": "500", "ugovor": False, "autor": "Claude", "ts": "2026-12-08T10:00:00"},
        {"gb": "777", "ugovor": None, "autor": "Toni", "ts": "2026-12-08T11:00:00"},
    ]
    dnevnik = [
        {"id": 1, "ts": "2026-12-08T10:00:00", "gb": "448", "staro": None, "novo": '{"ugovor": true}', "autor": "Claude"},
        {"id": 2, "ts": "2026-12-08T10:00:00", "gb": "45", "staro": None, "novo": '{"ugovor": false}', "autor": "Claude"},
        {"id": 3, "ts": "2026-12-08T10:00:00", "gb": "500", "staro": None, "novo": '{"ugovor": false}', "autor": "Claude"},
    ]
    r = michelin_uvoz(MichelinUvoz(zapisi=zapisi, dnevnik=dnevnik), _=k, db=db)
    assert (r["dodano"], r["preskoceno"], r["povijest"]) == (3, 1, 2)
    assert (r["da"], r["ne"]) == (2, 1)                  # 448 i 500 (RN) DA, 45 NE
    m = michelin.mapa(db)
    assert m["500"]["broj"] == "RN-1" and m["500"]["ugovor"] is True
    assert michelin.za_gb(m, "045")["ugovor"] is False   # i s vodećom nulom
    assert "777" not in m                                # neoznačeno nije u mapi
    # Ponovno pokretanje ne duplicira ništa
    r2 = michelin_uvoz(MichelinUvoz(zapisi=zapisi, dnevnik=dnevnik), _=k, db=db)
    assert (r2["dodano"], r2["povijest"]) == (0, 0)
    pov = michelin_povijest("448", _=k, db=db)
    assert len(pov) == 1 and pov[0]["izvor"] == michelin.IZVOR_PRIJENOSA and pov[0]["novo"]["ugovor"] is True


def test_uredi_na_ekranu_i_povijest():
    db = _session()
    k = _voditelj(db)
    michelin_uredi("448", MichelinUnos(ugovor=True), korisnik=k, db=db)
    r = michelin_uredi("448", MichelinUnos(ugovor=True, broj="M-2026", od="2026-01-01", do="2026-12-31"),
                       korisnik=k, db=db)
    assert r["promijenjeno"] and r["broj"] == "M-2026" and r["do"] == "2026-12-31"
    # Isto ponovno → nema nove povijesti
    assert michelin_uredi("448", MichelinUnos(ugovor=True, broj="M-2026", od="2026-01-01", do="2026-12-31"),
                          korisnik=k, db=db)["promijenjeno"] is False
    assert db.query(MichelinPovijest).count() == 2
    pov = michelin_povijest("448", _=k, db=db)
    assert pov[0]["staro"]["broj"] is None and pov[0]["novo"]["broj"] == "M-2026" and pov[0]["autor"] == "Karthick"
    with pytest.raises(HTTPException):
        michelin_uredi("448", MichelinUnos(ugovor=True, od="2026-05-01", do="2026-01-01"), korisnik=k, db=db)


def test_popis_i_oznaka_u_pregledima():
    db = _session()
    k = _voditelj(db)
    db.add_all([RegistarVozila(gb="448", kategorija="kamion", vozilo="VOLVO FH"),
                RegistarVozila(gb="045", kategorija="prikolica"),
                RegistarVozila(gb="9075", kategorija="auto")])
    db.commit()
    michelin.postavi(db, "448", True)
    michelin.postavi(db, "45", False)
    p = michelin_popis(_=k, db=db)
    assert [v["gb"] for v in p["vozila"]] == ["45", "448"]   # osobni auto nije na popisu
    assert (p["da"], p["ne"]) == (1, 1)
    out = {o.gb: o for o in pregledi(korisnik=k, db=db)}
    assert out["448"].michelin["ugovor"] is True and out["045"].michelin["ugovor"] is False
    assert out["9075"].michelin is None


def test_promjena_iz_pregleda_vozila_cuva_ostala_polja():
    """Pregledi vozila mijenjaju SAMO DA/NE; broj/od–do/napomena ostaju; isti zapis kao kartica Michelin."""
    from app.routers.vozila import MichelinOznakaUnos, pregledi_michelin
    db = _session()
    k = _voditelj(db)
    db.add(RegistarVozila(gb="045", kategorija="prikolica"))
    db.commit()
    michelin.postavi(db, "45", True, broj="M-1", od="2026-01-01", do="2026-12-31", napomena="x", autor="K")
    r = pregledi_michelin("045", MichelinOznakaUnos(ugovor=False), korisnik=k, db=db)
    assert r["promijenjeno"] and r["gb"] == "45" and r["ugovor"] is False
    assert (r["broj"], r["od"], r["do"], r["napomena"]) == ("M-1", "2026-01-01", "2026-12-31", "x")
    assert michelin_popis(_=k, db=db)["vozila"][0]["michelin"]["ugovor"] is False
    assert {o.gb: o for o in pregledi(korisnik=k, db=db)}["045"].michelin["ugovor"] is False
    assert michelin_povijest("45", _=k, db=db)[0]["novo"]["ugovor"] is False
    # Novo vozilo bez zapisa, i vraćanje na „neoznačeno"
    assert pregledi_michelin("777", MichelinOznakaUnos(ugovor=True), korisnik=k, db=db)["ugovor"] is True
    assert pregledi_michelin("777", MichelinOznakaUnos(ugovor=None), korisnik=k, db=db)["ugovor"] is None


def test_ovlast_po_modulu():
    radnik = Korisnik(ime="R", korisnicko_ime="r", lozinka_hash="x", uloga=Uloga.radnik)
    with pytest.raises(HTTPException):
        _michelin_ovlast(radnik)
    radnik.moduli = ["/michelin"]
    assert _michelin_ovlast(radnik) is radnik
