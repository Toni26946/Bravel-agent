"""Skladište 3D + inventura (04.12.2026.): regali, brojanje po polici, zamjena količine."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Uloga


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    k = Korisnik(ime="Akshay", korisnicko_ime="ak", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.commit()
    return db, k


@pytest.fixture
def apross(monkeypatch):
    from app import aross
    from app.routers import integracije
    monkeypatch.setattr(aross, "konfigurirano", lambda db=None: True)
    mapa = {27611: {"sifra": 27611, "naziv": "Grijač", "kataloskiBroj": "T100621", "jmj": "KOM"}}
    monkeypatch.setattr(integracije, "_artikli_mapa", lambda db, osvjezi=False: mapa)


def test_pocetni_regali_i_brojanje(apross):
    from app.routers import inventura as inv
    db, k = _db()
    sve = inv.popis(db=db, _=k)
    assert len(sve["regali"]) == 21 and sve["regali"][0]["oznaka"] == "R1"
    r1 = sve["regali"][0]["id"]
    o = inv.upisi(inv.StavkaIn(sifra=27611, regal_id=r1, polica=3, kolicina=4), db=db, korisnik=k)
    assert o["bilo"] is None and o["stavka"]["lokacija"] == "R1-P3" and o["stavka"]["naziv"] == "Grijač"
    # isto mjesto, novo brojanje → zamjena, vraća staru količinu
    o = inv.upisi(inv.StavkaIn(sifra=27611, regal_id=r1, polica=3, kolicina=6), db=db, korisnik=k)
    assert o["bilo"] == 4 and o["stavka"]["kolicina"] == 6
    assert len(inv.popis(db=db, _=k)["stavke"]) == 1
    # nepoznata šifra i nepostojeća polica
    with pytest.raises(HTTPException) as e:
        inv.upisi(inv.StavkaIn(sifra=1, regal_id=r1, polica=1, kolicina=1), db=db, korisnik=k)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        inv.upisi(inv.StavkaIn(sifra=27611, regal_id=r1, polica=9, kolicina=1), db=db, korisnik=k)
    assert e.value.status_code == 400


def test_regali_uredi_i_zastita(apross):
    from app.routers import inventura as inv
    db, k = _db()
    r1 = inv.popis(db=db, _=k)["regali"][0]
    inv.upisi(inv.StavkaIn(sifra=27611, regal_id=r1["id"], polica=5, kolicina=1), db=db, korisnik=k)
    p = {**{x: r1[x] for x in ("x", "z", "sirina", "dubina", "visina", "okrenut", "vrsta")}, "oznaka": "a1", "police": 6}
    out = inv.uredi_regal(r1["id"], inv.RegalIn(**p), db=db, korisnik=k)
    assert out["oznaka"] == "A1" and out["izmijenio"] == "Akshay"
    assert inv.popis(db=db, _=k)["stavke"][0]["lokacija"] == "A1-P5"   # preimenovanje prati stavke
    oznake = [r["oznaka"] for r in inv.popis(db=db, _=k)["regali"]]
    assert oznake[:3] == ["A1", "R2", "R3"] and oznake.index("R10") == oznake.index("R9") + 1   # abecedno, brojevi kao brojevi
    with pytest.raises(HTTPException) as e:   # manje polica nego što ima robe
        inv.uredi_regal(r1["id"], inv.RegalIn(**{**p, "police": 4}), db=db, korisnik=k)
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:   # duplikat oznake
        inv.novi_regal(inv.RegalIn(**{**p, "oznaka": "R2"}), db=db, korisnik=k)
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:   # regal s robom se ne briše
        inv.obrisi_regal(r1["id"], db=db, _=k)
    assert e.value.status_code == 409
    novi = inv.novi_regal(inv.RegalIn(**{**p, "oznaka": "R30"}), db=db, korisnik=k)
    inv.obrisi_regal(novi["id"], db=db, _=k)


def test_premjesti_artikl(apross):
    """Artikl se seli na drugu policu; na polici s istim artiklom količine se zbroje, a
    premještanje dijela količine (poništavanje) vraća stanje kakvo je bilo."""
    from app.routers import inventura as inv
    db, k = _db()
    reg = inv.popis(db=db, _=k)["regali"]
    r1, r2 = reg[0]["id"], reg[1]["id"]
    a = inv.upisi(inv.StavkaIn(sifra=27611, regal_id=r1, polica=3, kolicina=4), db=db, korisnik=k)["stavka"]
    o = inv.premjesti(a["id"], inv.PremjestiIn(regal_id=r2, polica=2), db=db, korisnik=k)
    assert o["stavka"]["lokacija"] == "R2-P2" and o["stavka"]["id"] == a["id"] and o["stavka"]["kolicina"] == 4
    assert o["prije"]["lokacija"] == "R1-P3" and o["premjesteno"] == 4 and o["spojeno"] is False
    # isti artikl već je na ciljnoj polici → zbroji se, izvorna stavka nestaje
    b = inv.upisi(inv.StavkaIn(sifra=27611, regal_id=r1, polica=1, kolicina=6), db=db, korisnik=k)["stavka"]
    o = inv.premjesti(b["id"], inv.PremjestiIn(regal_id=r2, polica=2), db=db, korisnik=k)
    assert o["spojeno"] is True and o["stavka"]["kolicina"] == 10 and o["stavka"]["id"] == a["id"]
    assert len(inv.popis(db=db, _=k)["stavke"]) == 1
    # poništavanje: dio količine natrag na staro mjesto
    v = inv.premjesti(a["id"], inv.PremjestiIn(regal_id=r1, polica=1, kolicina=6), db=db, korisnik=k)
    assert v["stavka"]["lokacija"] == "R1-P1" and v["stavka"]["kolicina"] == 6 and v["stavka"]["naziv"] == "Grijač"
    stanje = {s["lokacija"]: s["kolicina"] for s in inv.popis(db=db, _=k)["stavke"]}
    assert stanje == {"R1-P1": 6, "R2-P2": 4}
    # ista polica → ništa se ne mijenja; nepostojeća polica i previše količine → greška
    assert inv.premjesti(a["id"], inv.PremjestiIn(regal_id=r2, polica=2), db=db, korisnik=k)["premjesteno"] == 0
    with pytest.raises(HTTPException) as e:
        inv.premjesti(a["id"], inv.PremjestiIn(regal_id=r2, polica=9), db=db, korisnik=k)
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        inv.premjesti(a["id"], inv.PremjestiIn(regal_id=r1, polica=2, kolicina=99), db=db, korisnik=k)
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        inv.premjesti(9999, inv.PremjestiIn(regal_id=r1, polica=2), db=db, korisnik=k)
    assert e.value.status_code == 404


def test_radiona_kljuc():
    from app.routers import inventura as inv
    db, k = _db()
    with pytest.raises(HTTPException) as e:
        inv.za_radionu(x_radiona_kljuc="krivo", db=db)
    assert e.value.status_code == 401
