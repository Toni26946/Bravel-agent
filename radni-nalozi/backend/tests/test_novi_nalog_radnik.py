"""WhatsApp #513 (Veljko): kod kreiranja naloga svaka operacija može dobiti radnika.
Dodjela je kao u Planu — radnik se upiše, mjerač NE kreće, nalog ostaje otvoren."""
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
from app.models import Korisnik, StatusNaloga, Uloga, Vozilo
from app.routers import nalozi as nalozi_mod
from app.schemas import NalogCreate


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _osnova(db):
    vod = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    meh = Korisnik(ime="Meh", korisnicko_ime="meh", lozinka_hash="x", uloga=Uloga.radnik)
    meh2 = Korisnik(ime="Meh2", korisnicko_ime="meh2", lozinka_hash="x", uloga=Uloga.radnik)
    v = Vozilo(gb="380")
    db.add_all([vod, meh, meh2, v]); db.commit()
    return vod, meh, meh2, v


@pytest.fixture(autouse=True)
def _bez_obavijesti(monkeypatch):
    monkeypatch.setattr(nalozi_mod, "obavijesti_ulogu", lambda *a, **kw: None)


def test_radnik_po_operaciji_bez_mjeraca():
    db = _db()
    vod, meh, meh2, v = _osnova(db)
    r = nalozi_mod.kreiraj(NalogCreate(vozilo_id=v.id, voditelj_id=vod.id, operacije=[
        {"kategorija": "ELEKTRIKA", "zadaci": [{"opis": "zamjena žarulja"}], "radnik_id": meh.id},
        {"kategorija": "MOTOR", "zadaci": [{"opis": "curi ulje"}], "radnik_id": meh2.id},
        {"kategorija": "PRANJE", "zadaci": [{"opis": "oprati"}]},
    ]), voditelj=vod, db=db)
    n = r["nalog"]
    assert n.status == StatusNaloga.otvoren          # ništa nije krenulo
    po_kat = {op.kategorija: op.zadaci[0] for op in n.operacije}
    assert [x.ime for x in po_kat["ELEKTRIKA"].radnici] == ["Meh"]
    assert [x.ime for x in po_kat["MOTOR"].radnici] == ["Meh2"]
    assert po_kat["PRANJE"].radnici == []
    for z in po_kat.values():
        assert z.zapoceto is None                    # mjerač ne kreće (kao u Planu)


def test_spajanje_u_postojeci_nalog():
    db = _db()
    vod, meh, _m2, v = _osnova(db)
    nalozi_mod.kreiraj(NalogCreate(vozilo_id=v.id, voditelj_id=vod.id, operacije=[
        {"kategorija": "MOTOR", "zadaci": ["curi ulje"]}]), voditelj=vod, db=db)
    r = nalozi_mod.kreiraj(NalogCreate(vozilo_id=v.id, voditelj_id=vod.id, operacije=[
        {"kategorija": "ELEKTRIKA", "zadaci": ["žarulje"], "radnik_id": meh.id}]), voditelj=vod, db=db)
    assert r["spojeno"]
    el = next(op for op in r["nalog"].operacije if op.kategorija == "ELEKTRIKA")
    assert [x.ime for x in el.zadaci[0].radnici] == ["Meh"]
    assert el.zadaci[0].zapoceto is None
    # Ponovni unos iste operacije (dopuna opisa) ne pokreće mjerač već dodijeljenom radniku.
    r = nalozi_mod.kreiraj(NalogCreate(vozilo_id=v.id, voditelj_id=vod.id, operacije=[
        {"kategorija": "ELEKTRIKA", "zadaci": ["i farovi"]}]), voditelj=vod, db=db)
    el = next(op for op in r["nalog"].operacije if op.kategorija == "ELEKTRIKA")
    assert el.zadaci[0].zapoceto is None
    assert r["nalog"].status == StatusNaloga.otvoren


def test_ne_mehanicar_odbijen():
    db = _db()
    vod, _m, _m2, v = _osnova(db)
    with pytest.raises(HTTPException):
        nalozi_mod.kreiraj(NalogCreate(vozilo_id=v.id, voditelj_id=vod.id, operacije=[
            {"kategorija": "MOTOR", "zadaci": ["x"], "radnik_id": vod.id}]), voditelj=vod, db=db)
