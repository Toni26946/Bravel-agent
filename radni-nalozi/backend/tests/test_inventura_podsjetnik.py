"""Dnevni podsjetnik za inventuru skladišta (Toni 09.12.2026.)."""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import inventura_podsjetnik as ip
from app.config import settings
from app.database import Base
from app.models import InventuraStavka, SkladisteRegal


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


@pytest.fixture
def okolina(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "inventura_podsjetnik_on", True)
    monkeypatch.setattr(settings, "inventura_podsjetnik_test_broj", "")
    monkeypatch.setattr(settings, "demo", False)
    poslano = []
    monkeypatch.setattr(ip, "_posalji", lambda t: poslano.append(t) or {"poslano": True})
    return poslano


def _regali(db):
    r1 = SkladisteRegal(oznaka="R1", police=2)
    r2 = SkladisteRegal(oznaka="R2", police=3)
    r10 = SkladisteRegal(oznaka="R10", police=1)
    db.add_all([r1, r2, r10]); db.flush()
    return r1, r2, r10


def _stavka(db, regal, polica, sifra):
    db.add(InventuraStavka(sifra=sifra, naziv=f"A{sifra}", regal_id=regal.id, polica=polica, kolicina=1))
    db.commit()


SRIJEDA = datetime(2026, 12, 9, 8, 31)    # HR vrijeme


def test_napredak_regal_gotov_kad_sve_police_imaju_upis():
    db = _session()
    r1, r2, r10 = _regali(db)
    _stavka(db, r1, 1, 1); _stavka(db, r1, 2, 2); _stavka(db, r1, 2, 3)   # R1 gotov (2/2)
    _stavka(db, r2, 1, 4)                                                 # R2 1/3
    n = ip.napredak(db)
    assert (n["regala"], n["regala_gotovo"]) == (3, 1)
    assert (n["polica"], n["polica_gotovo"], n["stavki"]) == (6, 3, 4)
    assert n["nedovrseni"] == ["R2", "R10"]          # brojevi kao brojevi
    assert n["gotovo"] is False
    tekst = ip.poruka(n)
    assert tekst.startswith("Inventory: 1 of 3 racks done (3 of 6 shelves, 4 items counted). Next rack: R2.")
    assert tekst.endswith("/skladiste/inventura")


def test_salje_jednom_dnevno_radnim_danom_od_0830(okolina):
    db = _session()
    r1, _r2, _r10 = _regali(db)
    _stavka(db, r1, 1, 1)
    assert ip._tik(db, datetime(2026, 12, 9, 8, 29)) == 0            # prerano
    assert ip._tik(db, SRIJEDA) == 1
    assert len(okolina) == 1 and "0 of 3 racks" in okolina[0]
    assert "1 item counted" in okolina[0]                           # jednina
    assert ip._tik(db, datetime(2026, 12, 9, 9, 0)) == 0             # isti dan ništa
    assert ip._tik(db, datetime(2026, 12, 12, 8, 40)) == 0           # subota
    assert ip._tik(db, datetime(2026, 12, 10, 12, 5)) == 0           # poslije podneva
    assert ip._tik(db, datetime(2026, 12, 10, 8, 35)) == 1           # sutra opet
    assert len(okolina) == 2


def test_iskljucen_ne_salje(okolina, monkeypatch):
    monkeypatch.setattr(settings, "inventura_podsjetnik_on", False)
    db = _session()
    _regali(db)
    assert ip._tik(db, SRIJEDA) == 0
    assert okolina == []


def test_gotova_inventura_gasi_podsjetnik(okolina):
    db = _session()
    r1, r2, r10 = _regali(db)
    for regal in (r1, r2, r10):
        for p in range(1, regal.police + 1):
            _stavka(db, regal, p, regal.id * 10 + p)
    sad = datetime(2026, 12, 9, 7, 31, tzinfo=timezone.utc)
    assert ip._tik(db, SRIJEDA, sad) == 0
    assert okolina == []
    st = ip.stanje(db)
    assert st["gotovo"] is True and st["gotovo_od"].startswith("2026-12-09T07:31")
    # i kad se kasnije doda novi (prazan) regal, podsjetnik ostaje ugašen
    db.add(SkladisteRegal(oznaka="R11", police=2)); db.commit()
    assert ip._tik(db, datetime(2026, 12, 10, 8, 35)) == 0
    assert okolina == []


def test_test_broj_ima_prednost(monkeypatch):
    monkeypatch.setattr(settings, "bravel_agent_url", "https://agent.test")
    monkeypatch.setattr(settings, "bravel_agent_kljuc", "k")
    monkeypatch.setattr(settings, "inventura_podsjetnik_test_broj", "385911111111")
    uhvaceno = {}

    class _R:
        status_code = 200
        text = "{}"

        def json(self):
            return {"ok": True}

    import httpx
    monkeypatch.setattr(httpx, "post", lambda url, json, headers, timeout: uhvaceno.update(url=url, body=json) or _R())
    assert ip._posalji("Inventory: x")["poslano"] is True
    assert uhvaceno["url"] == "https://agent.test/api/vozac/nalog"
    assert uhvaceno["body"]["broj"] == "385911111111"
    assert uhvaceno["body"]["slobodno"] is True and uhvaceno["body"]["jezik"] == "en"
