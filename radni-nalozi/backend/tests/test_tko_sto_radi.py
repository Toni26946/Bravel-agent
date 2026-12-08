"""👥 Tko što radi (08.12.2026.): sirovi brojevi za Flotu, tijek radione i dijelova, pristup rutama."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import aktivnost
from app.database import Base
from app.models import (DnevnikPrikapcanja, Dodjela, Korisnik, Nalog, NarudzbaDio, Primka, StatusNaloga,
                        Uloga, Vozilo, VrstaDogadaja, Zadatak, Operacija)

SADA = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)      # utorak 13:00 po Zagrebu


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _okolina(db):
    laura = Korisnik(ime="Laura Kraljiček", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar)
    akshay = Korisnik(ime="Akshay", korisnicko_ime="akshay", lozinka_hash="x", uloga=Uloga.skladistar)
    meh = Korisnik(ime="Ante Mehaničar", korisnicko_ime="ante", lozinka_hash="x", uloga=Uloga.radnik)
    servis = Korisnik(ime="Flota OS", korisnicko_ime="flota-os", lozinka_hash="!", uloga=Uloga.voditelj)
    db.add_all([laura, akshay, meh, servis])
    v = Vozilo(gb="433")
    db.add(v)
    db.flush()
    danas = SADA - timedelta(hours=2)
    jucer = SADA - timedelta(days=1)
    db.add_all([
        Primka(dobavljac="X", kreirao_id=laura.id, kreiran=danas),
        Primka(dobavljac="Y", kreirao_id=laura.id, kreiran=jucer),
        NarudzbaDio(vozilo_gb="433", naziv="filter", status="naruceno", trazio_id=meh.id, obradio_id=akshay.id,
                    trazeno=jucer, naruceno=danas),
        NarudzbaDio(vozilo_gb="433", naziv="pločice", status="trazeno", trazio_id=meh.id,
                    trazeno=SADA - timedelta(days=1, hours=3)),
        DnevnikPrikapcanja(prikolica_gb="200", kamion_gb="433", vrsta=VrstaDogadaja.prikaceno,
                           napomena="(Flota OS · Radni nalozi · Karthick)", kreirao_id=servis.id, vrijeme=danas),
    ])
    n1 = Nalog(broj="RN-1", vozilo_id=v.id, naslov="kočnice", kreirao_id=akshay.id, status=StatusNaloga.otvoren)
    n2 = Nalog(broj="RN-2", vozilo_id=v.id, naslov="ulje", kreirao_id=akshay.id, status=StatusNaloga.ceka_dijelove)
    db.add_all([n1, n2])
    db.flush()
    op = Operacija(nalog_id=n2.id, kategorija="motor")
    db.add(op)
    db.flush()
    db.add(Zadatak(operacija_id=op.id, opis="zamjena", gotovo=True, zavrseno=danas, zavrsio_id=meh.id))
    db.commit()
    return laura, akshay, meh


def test_brojevi_po_osobi_i_cekanja():
    db = _db()
    _okolina(db)
    d = aktivnost.izracunaj(db, sada=SADA)
    po = {k["korisnicko_ime"]: k for k in d["korisnici"]}
    assert "flota-os" not in po                                   # servisni račun nije osoba
    assert po["kraljicek.laura"]["mjere"]["rn_primke"] == {"danas": 1, "tjedan": 2,
                                                          "zadnje": (SADA - timedelta(hours=2)).isoformat(timespec="seconds")}
    assert po["akshay"]["mjere"]["rn_narudzbe"]["danas"] == 1
    assert po["ante"]["mjere"]["rn_zadaci"]["danas"] == 1
    # prikapčanje upisano iz Flote ide pod Flotinog autora (Karthick)
    assert d["autori_flota"]["Radni nalozi · Karthick"]["rn_prikapcanje"]["danas"] == 1
    assert d["cekanja"]["c_narudzbe"]["broj"] == 1
    assert d["prikapcanje"] == {"433": "200"}
    # bez lozinki, telefona i iznosa
    tekst = str(d).lower()
    assert "lozinka" not in tekst and "telefon" not in tekst and "cijena" not in tekst


def test_kartica_osobe_dnevnik_dani_reakcija():
    """Prijedlog D: današnji upisi po vremenu s opisom, broj upisa po danu, parovi za reakciju."""
    db = _db()
    _okolina(db)
    d = aktivnost.izracunaj(db, sada=SADA)
    po = {k["korisnicko_ime"]: k for k in d["korisnici"]}
    lau = po["kraljicek.laura"]["mjere"][aktivnost.DET]
    assert len(lau["dnevnik"]) == 1 and "X" in lau["dnevnik"][0]["o"]      # samo današnja primka
    assert sum(lau["dani"].values()) == 2                                   # danas + jučer
    ak = po["akshay"]["mjere"][aktivnost.DET]
    assert any("filter" in (e["o"] or "") for e in ak["dnevnik"])
    assert ak["reakcija"]["rn_narudzbe"] == [[(SADA - timedelta(days=1)).isoformat(timespec="seconds"),
                                             (SADA - timedelta(hours=2)).isoformat(timespec="seconds")]]
    kar = d["autori_flota"]["Radni nalozi · Karthick"][aktivnost.DET]
    assert "prikolica 200" in kar["dnevnik"][0]["o"]
    tekst = str(d).lower()
    assert "lozinka" not in tekst and "cijena" not in tekst


def test_tijek_radione_i_dijelova():
    db = _db()
    _okolina(db)
    d = aktivnost.izracunaj(db, sada=SADA)
    rad = {k["kljuc"]: k for k in d["tokovi"]["radiona"]}
    assert [k["kljuc"] for k in d["tokovi"]["radiona"]] == ["prijavljeno", "otvoren", "dodijeljen", "u_radu",
                                                             "ceka_dio", "gotov"]
    assert rad["otvoren"]["broj"] == 1 and rad["ceka_dio"]["broj"] == 1
    db.add(Dodjela(nalog_id=db.query(Nalog).filter_by(broj="RN-1").one().id,
                   radnik_id=db.query(Korisnik).filter_by(korisnicko_ime="ante").one().id))
    db.commit()
    rad = {k["kljuc"]: k for k in aktivnost.izracunaj(db, sada=SADA)["tokovi"]["radiona"]}
    assert rad["otvoren"]["broj"] == 0 and rad["dodijeljen"]["broj"] == 1
    dij = {k["kljuc"]: k for k in d["tokovi"]["dijelovi"]}
    assert dij["zahtjev"]["broj"] == 1 and "pločice" in dij["zahtjev"]["stavke"][0]["opis"]
    assert dij["naruceno"]["broj"] == 1 and dij["stiglo"]["zavrsni"]


def test_zadnje_viden():
    db = _db()
    laura, _, _ = _okolina(db)
    aktivnost._ZADNJE_VIDEN.clear()
    aktivnost.zabiljezi_viden(db, laura)
    assert laura.zadnje_viden is not None
    prvi = laura.zadnje_viden
    aktivnost.zabiljezi_viden(db, laura)                          # unutar 5 min se ne piše ponovno
    assert laura.zadnje_viden == prvi


def test_sirovo_samo_flota():
    from app.routers import tko_sto_radi as r
    db = _db()
    laura, _, _ = _okolina(db)
    with pytest.raises(HTTPException) as e:
        r.sirovo(korisnik=laura, db=db)
    assert e.value.status_code == 403
    servis = db.query(Korisnik).filter_by(korisnicko_ime="flota-os").one()
    assert "korisnici" in r.sirovo(korisnik=servis, db=db)


def test_pregled_vraca_flotin_rezultat(monkeypatch):
    import asyncio
    from app.routers import tko_sto_radi as r
    from app.config import settings

    class _Odg:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"osobe": [{"ime": "Akshay", "status": "zaostaje"}], "zbir": {"zaostaje": 1}}

    class _Klijent:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, put, params=None, headers=None):
            assert put == "/api/tko-sto-radi" and headers["X-Service-Key"] == "k"
            return _Odg()

    monkeypatch.setattr(settings, "flota_service_key", "k")
    monkeypatch.setattr(r.httpx, "AsyncClient", _Klijent)
    r._KES.update(t=0.0, d=None)
    d = asyncio.run(r.pregled(osvjezi=True, _=None))
    assert d["osobe"][0]["status"] == "zaostaje"


def test_tonijevi_zadaci_samo_toni_i_tata(monkeypatch):
    """„Tonijevi zadaci — Bravel": samo Toni i tata; RN potvrdi korisnika Floti zaglavljem."""
    import asyncio
    from types import SimpleNamespace as K
    import pytest
    from fastapi import HTTPException
    from app.routers import tko_sto_radi as r
    from app.config import settings

    assert r.smije_tonijeve_zadatke(K(korisnicko_ime="toni", ime="Toni", aktivan=True))
    assert r.smije_tonijeve_zadatke(K(korisnicko_ime="velimir.j", ime="Velimir  Jendriš", aktivan=True))
    assert not r.smije_tonijeve_zadatke(K(korisnicko_ime="akshay", ime="Akshay", aktivan=True))
    assert not r.smije_tonijeve_zadatke(K(korisnicko_ime="toni", ime="Toni", aktivan=False))

    poslano = {}

    class _Odg:
        def raise_for_status(self):
            pass

        def json(self):
            return {"dostupno": True, "radi": [], "napravljeno": [], "treba": []}

    class _Klijent:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, put, params=None, headers=None):
            poslano.update(put=put, headers=headers)
            return _Odg()

    monkeypatch.setattr(settings, "flota_service_key", "k")
    monkeypatch.setattr(r.httpx, "AsyncClient", _Klijent)
    with pytest.raises(HTTPException) as e:
        asyncio.run(r.tonijevi_zadaci(korisnik=K(korisnicko_ime="akshay", ime="Akshay", aktivan=True)))
    assert e.value.status_code == 403 and not poslano
    d = asyncio.run(r.tonijevi_zadaci(korisnik=K(korisnicko_ime="toni", ime="Toni", aktivan=True)))
    assert d["dostupno"] is True
    assert poslano["put"] == "/api/tko-sto-radi/tonijevi-zadaci" and poslano["headers"]["X-Za-Korisnika"] == "ok"
