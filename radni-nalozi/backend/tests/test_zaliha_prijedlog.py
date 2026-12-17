"""Prijedlog „zaliha je ispod uobičajene" (Toni 17.12.2026.): samo roba za policu (izdana barem
2 dana na barem 2 vozila u 3 mjeseca), „inače držimo" = potrošnja ili ispravak skladištara."""
import os
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import zaliha_prijedlog as ZP
from app.database import Base
from app.models import Korisnik, NarudzbaDio, Uloga, ZalihaPrag
from app.routers import narudzbe as N

DANAS = date(2026, 12, 17)


def _r(sifra, datum, gb, kol, naziv="Artikl", vanjski=False):
    return {"sifra": sifra, "datum": datum, "gb": gb, "kolicina": kol, "artikl": naziv, "kataloski": None,
            "jmj": "kom", "vanjski": vanjski}


def test_predlaze_samo_robu_za_policu_ispod_potrosnje():
    redovi = [
        _r(1, "2026-12-01", "101", 10, "Tekućina"), _r(1, "2026-11-10", "102", 20.5, "Tekućina"),   # 2 dana, 2 vozila
        _r(2, "2026-12-01", "101", 1, "Jastuk ovjesa"),                                            # jednom, jedno vozilo
        _r(3, "2026-12-01", "101", 2, "Žarulja"), _r(3, "2026-12-01", "102", 2, "Žarulja"),         # isti dan
        _r(4, "2026-12-01", "101", 3, "Filter"), _r(4, "2026-12-05", "103", 3, "Filter"),           # ima ga dovoljno
        _r(5, "2026-08-01", "101", 9, "Staro"), _r(5, "2026-08-02", "102", 9, "Staro"),             # starije od 90 dana
        _r(6, "2026-12-01", "101", 5, "Vanjski", True), _r(6, "2026-12-02", "102", 5, "Vanjski", True),
    ]
    out = ZP.izracunaj(redovi, {1: 6.0, 4: 6.0}, {}, {}, DANAS)
    assert [x["sifra"] for x in out] == [1]
    x = out[0]
    assert (x["stanje"], x["drzimo"], x["prijedlog"], x["dana"], x["vozila"], x["drzimo_rucno"]) == (6.0, 31.0, 25.0, 2, 2, False)
    assert x["potrosnja"] == 30.5 and x["naziv"] == "Tekućina"


def test_ispravak_skladistara_naruceno_i_minus():
    redovi = [_r(1, "2026-12-01", "101", 10), _r(1, "2026-11-10", "102", 20)]
    # već naručeno za skladište se odbija; kad pokrije razliku, prijedloga nema
    assert ZP.izracunaj(redovi, {1: 6.0}, {}, {1: 10.0}, DANAS)[0]["prijedlog"] == 14.0
    assert ZP.izracunaj(redovi, {1: 6.0}, {}, {1: 24.0}, DANAS) == []
    # ispravak: 0 = ne predlaži; manji prag = manji prijedlog; artikl bez potrošnje s pragom se predlaže
    assert ZP.izracunaj(redovi, {1: 6.0}, {1: {"drzimo": 0}}, {}, DANAS) == []
    assert ZP.izracunaj(redovi, {1: 6.0}, {1: {"drzimo": 10}}, {}, DANAS)[0]["prijedlog"] == 4.0
    samo_prag = ZP.izracunaj([], {}, {9: {"drzimo": 3, "naziv": "Krpe", "jmj": "kg"}}, {}, DANAS)
    assert samo_prag[0]["naziv"] == "Krpe" and samo_prag[0]["prijedlog"] == 3.0 and samo_prag[0]["drzimo_rucno"] and samo_prag[0]["jmj"] == "kg"
    # stanje u minusu: fali do „inače držimo"
    assert ZP.izracunaj(redovi, {1: -15.0}, {}, {}, DANAS)[0]["prijedlog"] == 45.0


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_ruta_prijedloga_i_pamcenje_ispravka(monkeypatch):
    from app.routers import evidencija_artikala as E
    db = _db()
    skl = Korisnik(ime="Skladištar", korisnicko_ime="skl", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(skl)
    db.commit()
    danas = N._danas_hr().isoformat()
    redovi = [_r(7, danas, "101", 4, "Antifriz"), _r(7, "2000-01-01", "102", 99, "Antifriz")]
    monkeypatch.setattr(E, "svi_redovi", lambda db, sada=None: redovi)
    monkeypatch.setattr(E, "bez_izuzetih", lambda r, b: r)
    # bez Aprossa se ništa ne predlaže
    monkeypatch.setattr(E, "_stanje_apross", lambda db, skladiste=None: None)
    assert N.prijedlog_za_skladiste(_=skl, db=db) == {"apross": False, "pravilo": {"dana": 90, "min_dana": 2, "min_vozila": 2}, "prijedlozi": []}
    monkeypatch.setattr(E, "_stanje_apross", lambda db, skladiste=None: {7: 1.0} if skladiste == "Roba" else {7: 81.0})
    assert N.prijedlog_za_skladiste(_=skl, db=db)["prijedlozi"] == []          # jedan dan, jedno vozilo
    # skladištar upiše „inače držimo 6" → predlaže se 5; naručeno za skladište se odbija
    N.spremi_drzimo(N.DrzimoIn(sifra=7, drzimo=6, naziv="Antifriz", jmj="l"), korisnik=skl, db=db)
    p = N.prijedlog_za_skladiste(_=skl, db=db)["prijedlozi"]
    assert len(p) == 1 and p[0]["prijedlog"] == 5.0 and p[0]["drzimo_rucno"] and p[0]["dobavljac"] is None
    N.naruci_za_skladiste(N.ZaSkladisteIn(stavke=[N.ZaSkladisteStavka(naziv="Antifriz", sifra=7, kolicina=5)]), korisnik=skl, db=db)
    assert N.prijedlog_za_skladiste(_=skl, db=db)["prijedlozi"] == []
    assert db.query(NarudzbaDio).count() == 1
    # 0 = ne predlaži; None = makni ispravak; negativno ne prolazi
    N.spremi_drzimo(N.DrzimoIn(sifra=7, drzimo=0), korisnik=skl, db=db)
    assert db.get(ZalihaPrag, 7).drzimo == 0 and db.get(ZalihaPrag, 7).naziv == "Antifriz"
    N.spremi_drzimo(N.DrzimoIn(sifra=7, drzimo=None), korisnik=skl, db=db)
    assert db.get(ZalihaPrag, 7) is None
    with pytest.raises(HTTPException) as e:
        N.spremi_drzimo(N.DrzimoIn(sifra=7, drzimo=-1), korisnik=skl, db=db)
    assert e.value.status_code == 400


def test_stanje_samo_glavnog_skladista(monkeypatch):
    """Toni 17.12.2026.: prijedlog gleda samo skladište Roba (minus na Robi + plus u Njemačkoj nije „ima")."""
    from app.routers import evidencija_artikala as E
    monkeypatch.setattr(N, "_apross_stanje", lambda db: {16877: [("Roba", -27.0), ("Njemačka", 80.0)], 5: [("Znojmo Češka", 3.0)]})
    assert E._stanje_apross(None) == {16877: 53.0, 5: 3.0}
    assert E._stanje_apross(None, "Roba") == {16877: -27.0, 5: 0}
