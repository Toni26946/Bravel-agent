"""Kamere radione ne daju sliku → poruka poslovođi u radno vrijeme (Toni 08.12.2026.)."""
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
    ])
    db.commit()
    return db


# pon 07.12.2026. 00:00 HR = T0; sve dalje u sekundama od toga
T0 = 1_800_000_000.0
PON = datetime(2026, 12, 7)


def _t(dan: int, h: int, m: int = 0):
    """(epoha, HR vrijeme) za dan u tjednu od ponedjeljka 07.12.2026. (0 = pon … 6 = ned)."""
    sek = dan * 86400 + h * 3600 + m * 60
    return T0 + sek, datetime(2026, 12, 7 + dan, h, m)


@pytest.fixture
def okolina(tmp_path, monkeypatch):
    monkeypatch.setattr(rk, "_mapa", lambda: tmp_path)
    monkeypatch.setattr(settings, "demo", False)
    monkeypatch.setattr(settings, "radiona_kamere_dojava_korisnici", "dominik.bahal")
    poslano = {"push": [], "wa": []}
    monkeypatch.setattr(rk, "obavijesti_korisnika",
                        lambda db, kid, n, t, url="/": poslano["push"].append((kid, n, t, url)))
    monkeypatch.setattr(rk, "_whatsapp", lambda k, p: poslano["wa"].append((k.ime, p)) or {"poslano": True})

    def stanje(sad: float, rade: int, kamera: int = 4, primljeno_prije: float = 10):
        kam = {f"CH{i + 1:02d}": {"ime": f"K{i}", "radi": i < rade} for i in range(kamera)}
        (tmp_path / "stanje.json").write_text(
            json.dumps({"kamere": kam, "primljeno": sad - primljeno_prije}), encoding="utf-8")

    return poslano, stanje, tmp_path


def test_radno_vrijeme():
    assert not rk._u_radno_vrijeme(datetime(2026, 12, 7, 7, 29))
    assert rk._u_radno_vrijeme(datetime(2026, 12, 7, 7, 30))
    assert rk._u_radno_vrijeme(datetime(2026, 12, 7, 14, 59))
    assert not rk._u_radno_vrijeme(datetime(2026, 12, 7, 15, 0))
    assert rk._u_radno_vrijeme(datetime(2026, 12, 12, 13, 59))        # subota do 14 h
    assert not rk._u_radno_vrijeme(datetime(2026, 12, 12, 14, 0))
    assert not rk._u_radno_vrijeme(datetime(2026, 12, 13, 10, 0))     # nedjelja


def test_poruka_tek_nakon_10_min_i_samo_jednom(okolina):
    poslano, stanje, mapa = okolina
    db = _session()
    sad, hr = _t(0, 10, 47)
    stanje(sad, rade=4)
    assert rk._tik(db, sad, hr) == 0
    stanje(sad, rade=0)                                   # sve kamere stale u 10:47
    assert rk._tik(db, sad, hr) == 0
    sad, hr = _t(0, 10, 56)
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 0                      # još nije 10 min
    sad, hr = _t(0, 10, 57)
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 1
    assert [x[0] for x in poslano["wa"]] == ["Dominik Bahal"]
    assert "od 10:47" in poslano["wa"][0][1] and "laptop" in poslano["wa"][0][1]
    assert len(poslano["push"]) == 1 and poslano["push"][0][3] == "/radiona-3d"
    assert poslano["push"][0][1] == "Kamere radione ne rade"
    assert "WhatsApp poslan" in json.loads((mapa / "kamere_dojava.json").read_text(encoding="utf-8"))["rezultat"]
    for m in (58, 59):                                    # kvar traje — nema nove poruke
        sad, hr = _t(0, 10, m)
        stanje(sad, rade=0)
        assert rk._tik(db, sad, hr) == 0
    sad, hr = _t(0, 14, 30)
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 0
    assert len(poslano["wa"]) == 1


def test_jedna_kamera_radi_ili_ured_ne_salje_nista(okolina):
    poslano, stanje, mapa = okolina
    db = _session()
    for m in (0, 15, 30):                                 # 1 od 4 kamere radi → nije laptop
        sad, hr = _t(1, 9, m)
        stanje(sad, rade=1)
        assert rk._tik(db, sad, hr) == 0
    for m in (0, 15, 30):                                 # ured ne šalje (stanje staro) → ne zna se
        sad, hr = _t(1, 11, m)
        stanje(sad, rade=0, primljeno_prije=1000)
        assert rk._tik(db, sad, hr) == 0
    assert not (mapa / "kamere_dojava.json").exists()     # kvar nije ni počeo
    (mapa / "stanje.json").unlink()
    assert rk._tik(db, *_t(1, 12, 0)) == 0                # nema stanja uopće
    assert poslano == {"push": [], "wa": []}


def test_izvan_radnog_vremena_ide_iduci_radni_dan(okolina):
    poslano, stanje, _ = okolina
    db = _session()
    sad, hr = _t(0, 16, 0)                                # pon 16:00 — kamere stale
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 0
    for h, m in ((16, 30), (22, 0)):
        sad, hr = _t(0, h, m)
        stanje(sad, rade=0)
        assert rk._tik(db, sad, hr) == 0
    sad, hr = _t(1, 7, 29)
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 0
    sad, hr = _t(1, 7, 30)                                # uto 7:30 — još traje
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 1
    assert "od 07.12. 16:00" in poslano["wa"][0][1]
    sad, hr = _t(2, 7, 30)                                # sri — i dalje traje → podsjetnik jednom na dan
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 1
    sad, hr = _t(6, 10, 0)                                # nedjelja — ništa
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 0
    assert len(poslano["wa"]) == 2


def test_treperenje_ne_salje_poruku_za_porukom(okolina):
    poslano, stanje, _ = okolina
    db = _session()

    def kvar(h, m):
        """Kamere stanu u h:m i provjera je 11 min kasnije."""
        sad, hr = _t(3, h, m)
        stanje(sad, rade=0)
        rk._tik(db, sad, hr)
        sad, hr = _t(3, h, m + 11)
        stanje(sad, rade=0)
        return rk._tik(db, sad, hr)

    def oporavak(h, m):
        sad, hr = _t(3, h, m)
        stanje(sad, rade=4)
        assert rk._tik(db, sad, hr) == 0

    assert kvar(8, 0) == 1
    oporavak(8, 20)
    assert kvar(8, 30) == 0                               # novi kvar unutar 3 h → šuti
    oporavak(9, 0)
    assert kvar(11, 20) == 1                              # 3 h nakon zadnje poruke (8:11) → javi
    assert len(poslano["wa"]) == 2


def test_bez_primatelja_i_demo(okolina, monkeypatch):
    poslano, stanje, _ = okolina
    db = _session()
    monkeypatch.setattr(settings, "radiona_kamere_dojava_korisnici", "")
    sad, hr = _t(0, 9, 0)
    stanje(sad, rade=0)
    rk._tik(db, sad, hr)
    sad, hr = _t(0, 9, 15)
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 0
    monkeypatch.setattr(settings, "demo", True)
    assert rk._tik(db, *_t(1, 9, 0)) == 0
    assert poslano == {"push": [], "wa": []}


def test_poruka_na_jeziku_korisnika(okolina):
    poslano, stanje, _ = okolina
    db = _session()
    k = db.query(Korisnik).filter_by(korisnicko_ime="dominik.bahal").one()
    k.jezik = "en"
    db.commit()
    sad, hr = _t(0, 9, 0)
    stanje(sad, rade=0)
    rk._tik(db, sad, hr)
    sad, hr = _t(0, 9, 10)
    stanje(sad, rade=0)
    assert rk._tik(db, sad, hr) == 1
    assert poslano["wa"][0][1].startswith("The workshop cameras have given no image since 09:00")
    assert poslano["push"][0][1] == "Workshop cameras are down"
