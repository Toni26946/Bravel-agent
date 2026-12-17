"""Stara kopija obračuna (surge.sh) je ugašena 17.12.2026. — RN s nje više ništa ne dohvaća.

Adresa je slobodna i može je zauzeti bilo tko; podmetnuti podaci bi promijenili €/norma-sat.
"""
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from app import obracun_radione as O  # noqa: E402
from app.config import Settings  # noqa: E402
from app.database import Base  # noqa: E402
from app.norme import KLJUC_EUR, get_postavka, set_postavka  # noqa: E402


@pytest.fixture()
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


def test_zadano_nema_dohvata_sa_stranice():
    assert Settings.model_fields["obracun_url"].default == ""


def test_stare_adrese_nema_u_postavkama():
    assert "bravel-obracun.surge" not in (Path(O.__file__).parent / "config.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("url", [
    "https://bravel-obracun.surge.sh",
    "https://bravel-obracun.surge.sh/index.html",
    "https://BRAVEL-OBRACUN.SURGE.SH/",
    "https://surge.sh/x",
    "http://bravel-obracun.fly.dev/",      # samo https
    "nije adresa",
])
def test_nedopusten_izvor_se_ne_dohvaca(url, monkeypatch):
    def ne_smije(*a, **k):
        raise AssertionError("dohvat se nije smio dogoditi")
    monkeypatch.setattr(O.httpx, "get", ne_smije)
    assert O.dohvati_html(url) is None


def test_prazna_adresa_ostavlja_zadnju_stopu(db, monkeypatch):
    """Bez izvora: sinkronizacija javi „nedostupno", a €/norma-sat ostaje kakav je bio."""
    def ne_smije(*a, **k):
        raise AssertionError("dohvat se nije smio dogoditi")
    monkeypatch.setattr(O.httpx, "get", ne_smije)
    monkeypatch.setattr(O.settings, "obracun_url", "")
    set_postavka(db, KLJUC_EUR, "13.5")
    db.commit()
    rez = O.sinkroniziraj(db, primijeni=True)
    assert rez["ok"] is False and rez["razlog"] == "nedostupno"
    O.auto_sync_pri_pokretanju(db)
    assert get_postavka(db, KLJUC_EUR) == "13.5"


def test_i_stara_adresa_iz_okoline_se_preskace(db, monkeypatch):
    """Ako OBRACUN_URL na serveru još pokazuje na staru kopiju — i dalje se ne dohvaća."""
    def ne_smije(*a, **k):
        raise AssertionError("dohvat se nije smio dogoditi")
    monkeypatch.setattr(O.httpx, "get", ne_smije)
    monkeypatch.setattr(O.settings, "obracun_url", "https://bravel-obracun.surge.sh")
    assert O.sinkroniziraj(db)["razlog"] == "nedostupno"
