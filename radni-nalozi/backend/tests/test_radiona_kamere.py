"""Kamere radione ujutro ne daju sliku → JEDNA poruka Bahalu (Toni 08.12.2026.: „samo ujutro")."""
import json
import os
import sys
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import radiona_kamere as rk
from app.config import settings
from app.database import Base
from app.models import Korisnik, Uloga


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    db.add_all([
        Korisnik(ime="Dominik Bahal", korisnicko_ime="dominik.bahal", lozinka_hash="x", uloga=Uloga.voditelj),
        Korisnik(ime="Netko Drugi", korisnicko_ime="netko", lozinka_hash="x", uloga=Uloga.voditelj),
        Korisnik(ime="Vlasnik", korisnicko_ime="vlasnik", lozinka_hash="x", uloga=Uloga.voditelj),
    ])
    db.commit()
    return db


T0 = 1_800_000_000.0     # uzmimo da je to pon 07.12.2026. 00:00 HR; dalje u sekundama od toga


def _t(dan: int, h: int, m: int = 0):
    """(epoha, HR vrijeme) za dan u tjednu od ponedjeljka 07.12.2026. (0 = pon … 6 = ned)."""
    return T0 + dan * 86400 + h * 3600 + m * 60, datetime(2026, 12, 7 + dan, h, m)


@pytest.fixture
def okolina(tmp_path, monkeypatch):
    monkeypatch.setattr(rk, "_mapa", lambda: tmp_path)
    monkeypatch.setattr(settings, "demo", False)
    poslano = {"push": [], "wa": []}
    monkeypatch.setattr(rk, "obavijesti_korisnika",
                        lambda db, kid, n, t, url="/": poslano["push"].append((kid, n, t, url)))
    monkeypatch.setattr(rk, "_whatsapp", lambda k, p: poslano["wa"].append((k.ime, p)) or {"poslano": True})
    db = _session()

    def tik(dan: int, h: int, m: int, rade: int, primljeno_prije: float = 10) -> int:
        """Računalo u uredu javi stanje (koliko od 4 kamere radi) pa prođe jedna provjera."""
        sad, hr = _t(dan, h, m)
        kam = {f"CH{i + 1:02d}": {"ime": f"K{i}", "radi": i < rade} for i in range(4)}
        (tmp_path / "stanje.json").write_text(
            json.dumps({"kamere": kam, "primljeno": sad - primljeno_prije}), encoding="utf-8")
        return rk._tik(db, sad, hr)

    return poslano, tik, tmp_path, db


def test_zadani_primatelj_je_samo_bahal():
    assert settings.radiona_kamere_dojava_korisnici == "dominik.bahal"


def test_jutarnji_prozor():
    assert not rk._ujutro(datetime(2026, 12, 7, 6, 59))
    assert rk._ujutro(datetime(2026, 12, 7, 7, 0))
    assert rk._ujutro(datetime(2026, 12, 7, 7, 29))
    assert not rk._ujutro(datetime(2026, 12, 7, 7, 30))
    assert not rk._ujutro(datetime(2026, 12, 7, 10, 0))
    assert rk._ujutro(datetime(2026, 12, 11, 7, 10))          # petak
    assert not rk._ujutro(datetime(2026, 12, 12, 7, 10))      # subota
    assert not rk._ujutro(datetime(2026, 12, 13, 7, 10))      # nedjelja


def test_ujutro_bez_slike_jedna_poruka_samo_bahalu(okolina):
    poslano, tik, mapa, _ = okolina
    assert tik(0, 16, 0, rade=0) == 0                     # pon 16:00 — kamere stale
    assert tik(0, 22, 0, rade=0) == 0
    assert tik(1, 6, 59, rade=0) == 0                     # uto prije 7 h
    assert tik(1, 7, 0, rade=0) == 1                      # uto 7:00 — još ne rade → poruka
    assert [x[0] for x in poslano["wa"]] == ["Dominik Bahal"]
    assert "od 07.12. 16:00" in poslano["wa"][0][1] and "laptop" in poslano["wa"][0][1]
    assert len(poslano["push"]) == 1 and poslano["push"][0][3] == "/radiona-3d"
    assert poslano["push"][0][1] == "Kamere radione ne rade"
    assert "WhatsApp poslan" in json.loads((mapa / "kamere_dojava.json").read_text(encoding="utf-8"))["rezultat"]
    for h, m in ((7, 1), (7, 15), (7, 29), (9, 0), (14, 0)):      # isti dan više ništa
        assert tik(1, h, m, rade=0) == 0
    assert len(poslano["wa"]) == 1 and len(poslano["push"]) == 1


def test_tijekom_dana_se_ne_javlja(okolina):
    poslano, tik, _, _ = okolina
    assert tik(0, 7, 10, rade=4) == 0                     # ujutro sve radi
    for h, m in ((10, 47), (10, 57), (11, 30), (14, 59), (15, 30), (23, 0)):
        assert tik(0, h, m, rade=0) == 0                  # stanu u 10:47 — danas nikome ništa
    assert poslano == {"push": [], "wa": []}


def test_ako_ujutro_rade_nema_poruke(okolina):
    poslano, tik, _, _ = okolina
    assert tik(0, 16, 0, rade=0) == 0
    assert tik(1, 6, 50, rade=4) == 0                     # laptop upaljen prije 7 h
    for m in (0, 10, 20):
        assert tik(1, 7, m, rade=4) == 0
    assert tik(1, 7, 25, rade=0) == 0                     # stanu u 7:25 — do 7:30 nije 10 min
    assert tik(1, 7, 36, rade=0) == 0                     # poslije prozora ništa
    assert poslano == {"push": [], "wa": []}


def test_svaki_dan_najvise_jednom_i_ne_vikendom(okolina):
    poslano, tik, _, _ = okolina
    assert tik(0, 16, 0, rade=0) == 0
    assert tik(1, 7, 0, rade=0) == 1                      # uto
    assert tik(1, 7, 20, rade=0) == 0
    assert tik(2, 7, 5, rade=0) == 1                      # sri — i dalje ne rade → opet jednom
    assert tik(2, 7, 6, rade=0) == 0
    assert tik(5, 7, 5, rade=0) == 0                      # subota
    assert tik(6, 7, 5, rade=0) == 0                      # nedjelja
    assert len(poslano["wa"]) == 2


def test_jedna_kamera_radi_ili_ured_ne_salje_nista(okolina):
    poslano, tik, mapa, db = okolina
    assert tik(0, 16, 0, rade=1) == 0
    for m in (0, 15, 29):                                 # 1 od 4 kamere radi → nije laptop
        assert tik(1, 7, m, rade=1) == 0
    assert not (mapa / "kamere_dojava.json").exists()     # kvar nije ni počeo
    for m in (0, 15, 29):                                 # ured ne šalje (stanje staro) → ne zna se
        assert tik(2, 7, m, rade=0, primljeno_prije=1000) == 0
    (mapa / "stanje.json").unlink()
    assert rk._tik(db, *_t(3, 7, 10)) == 0                # nema stanja uopće
    assert poslano == {"push": [], "wa": []}


def test_bez_primatelja_i_demo(okolina, monkeypatch):
    poslano, tik, _, db = okolina
    monkeypatch.setattr(settings, "radiona_kamere_dojava_korisnici", "")
    assert tik(0, 16, 0, rade=0) == 0
    assert tik(1, 7, 0, rade=0) == 0
    monkeypatch.setattr(settings, "radiona_kamere_dojava_korisnici", "dominik.bahal")
    monkeypatch.setattr(settings, "demo", True)
    assert rk._tik(db, *_t(2, 7, 0)) == 0
    assert poslano == {"push": [], "wa": []}


def test_poruka_na_jeziku_korisnika(okolina):
    poslano, tik, _, db = okolina
    k = db.query(Korisnik).filter_by(korisnicko_ime="dominik.bahal").one()
    k.jezik = "en"
    db.commit()
    assert tik(0, 6, 40, rade=0) == 0
    assert tik(0, 7, 0, rade=0) == 1
    assert poslano["wa"][0][1].startswith("The workshop cameras have given no image since 06:40")
    assert poslano["push"][0][1] == "Workshop cameras are down"
