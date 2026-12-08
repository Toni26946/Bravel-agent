"""🛞 Evidencija guma (08.12.2026.): unos (i masovni), jedinstven broj, montaža na poziciju
sheme vozila (po GB-u), zamjena gume na zauzetoj poziciji, skidanje/protektiranje/otpis,
mjerenje šare, povijest s km iz registra i brisanje probne gume."""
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

from app.database import Base
from app.models import Guma, GumaDogadaj, Korisnik, RegistarVozila, Uloga
from app.routers import gume as G


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    db.add(RegistarVozila(gb="438", kategorija="kamion", vrsta="TEGLJAČ", tip="TEGLJAČ", km_trenutni=512000))
    db.add(RegistarVozila(gb="045", kategorija="prikolica", vrsta="ŠLEPA", tip="ŠLEPA"))
    db.commit()
    return db


def _k(db, uloga=Uloga.voditelj, moduli=None):
    k = Korisnik(ime="Florijan", korisnicko_ime=f"k{uloga.value}{len(moduli or [])}", lozinka_hash="x",
                 uloga=uloga, moduli=moduli)
    db.add(k)
    db.commit()
    return k


def test_ovlast_modul():
    db = _db()
    assert G._ovlast(_k(db, Uloga.radnik, ["/samostalno", "/gume"]))
    with pytest.raises(HTTPException):
        G._ovlast(_k(db, Uloga.radnik, ["/samostalno"]))


def test_shema_po_vrsti_i_vlastita():
    db = _db()
    k = _k(db)
    s = G.shema_vozila(db, "438")
    assert s["osovine"] == ["S", "T"] and s["pozicije"] == ["1L", "1D", "2LV", "2LU", "2DU", "2DV", "R1"]
    assert G.shema_vozila(db, "45")["gb"] == "045"          # „45" = „045"
    assert G.shema_vozila(db, "045")["osovine"] == ["S", "S", "S"]
    s = G.postavi_shemu("438", G.ShemaIn(osovine="S,T,T", rezerve=0), k, db)
    assert s["zadana"] is False and "3DV" in s["pozicije"] and "R1" not in s["pozicije"]


def test_unos_montaza_zamjena_skidanje_brisanje():
    db = _db()
    k = _k(db, Uloga.radnik, ["/gume"])
    nove = G.unos(G.UnosIn(gume=[
        G.GumaIn(broj="ab 123", dimenzija="385/65 R22.5", marka="Michelin", cijena=410.5),
        G.GumaIn(broj="CD456", dimenzija="385/65 R22.5", gb="438", pozicija="1L"),
    ]), k, db)
    assert [g["broj"] for g in nove] == ["AB 123", "CD456"]
    assert nove[0]["status"] == "skladiste" and nove[1]["status"] == "vozilo" and nove[1]["pozicija"] == "1L"

    # isti broj ponovno → odbijeno, ništa se ne sprema
    with pytest.raises(HTTPException) as e:
        G.unos(G.UnosIn(gume=[G.GumaIn(broj="EF1"), G.GumaIn(broj="AB 123")]), k, db)
    assert "već postoji" in e.value.detail
    assert db.query(Guma).count() == 2
    with pytest.raises(HTTPException):
        G.unos(G.UnosIn(gume=[G.GumaIn(broj="X1"), G.GumaIn(broj="x1")]), k, db)

    # montaža na zauzetu poziciju → stara guma ide u skladište
    r = G.montiraj(nove[0]["id"], G.MontirajIn(gb="438", pozicija="1l", dubina_mm=16), k, db)
    assert r["guma"]["pozicija"] == "1L" and r["skinuta"]["broj"] == "CD456"
    assert db.get(Guma, nove[1]["id"]).status == "skladiste"
    v = G.vozilo("438", k, db)
    assert v["gume"]["1L"]["broj"] == "AB 123" and v["km"] == 512000
    mont = db.query(GumaDogadaj).filter_by(guma_id=nove[0]["id"], vrsta="montaza").one()
    assert mont.km == 512000 and mont.autor == "Florijan"

    with pytest.raises(HTTPException):
        G.montiraj(nove[1]["id"], G.MontirajIn(gb="438", pozicija="5L"), k, db)
    with pytest.raises(HTTPException):
        G.montiraj(nove[1]["id"], G.MontirajIn(gb="999", pozicija="1L"), k, db)

    G.mjerenje(nove[0]["id"], G.MjerenjeIn(dubina_mm=12.5), k, db)
    assert db.get(Guma, nove[0]["id"]).dubina_mm == 12.5

    # skidanje na protektiranje pa povratak → protektirana 1×
    G.skini(nove[0]["id"], G.SkiniIn(kamo="protektiranje"), k, db)
    assert G.vozilo("438", k, db)["gume"] == {}
    g = G.skini(nove[0]["id"], G.SkiniIn(kamo="skladiste"), k, db)
    assert g["protektirana"] is True and g["protektirana_puta"] == 1

    with pytest.raises(HTTPException):
        G.skini(nove[1]["id"], G.SkiniIn(kamo="otpis"), k, db)       # bez razloga
    g = G.skini(nove[1]["id"], G.SkiniIn(kamo="otpis", razlog="puknuta bočnica"), k, db)
    assert g["status"] == "otpis" and g["otpis_razlog"] == "puknuta bočnica"
    with pytest.raises(HTTPException):
        G.montiraj(nove[1]["id"], G.MontirajIn(gb="438", pozicija="1D"), k, db)

    d = G.detalj(nove[0]["id"], k, db)
    vrste = [x["vrsta"] for x in d["povijest"]]
    assert {"unos", "montaza", "mjerenje", "demontaza", "protektiranje", "skladiste"} <= set(vrste)

    p = G.popis("michelin", None, None, k, db)
    assert [x["broj"] for x in p["gume"]] == ["AB 123"]
    assert p["brojilo"]["otpis"] == 1

    for x in nove:
        G.obrisi(x["id"], k, db)
    assert db.query(Guma).count() == 0 and db.query(GumaDogadaj).count() == 0
