"""GET /plan/radiona — sažetak plana SAMO ZA ČITANJE za 3D prikaz radione (kamere), ključ X-Radiona-Kljuc (Toni 02.12.2026.)."""
import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base
from app.models import Korisnik, Nalog, Operacija, StatusNaloga, Uloga, Vozilo, Zadatak

KLJUC = "test-kljuc-radiona"


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    vod = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(vod); db.flush()
    for i, (gb, rang) in enumerate([("460", 2), ("13", 1)]):
        voz = Vozilo(gb=gb, registracija="ZG" + gb, marka="MAN", model="TGX"); db.add(voz); db.flush()
        n = Nalog(broj=f"RN-{i}", vozilo_id=voz.id, naslov="Kočnice", kreirao_id=vod.id,
                  status=StatusNaloga.otvoren, plan_rang=rang)
        db.add(n); db.flush()
        op = Operacija(nalog_id=n.id, kategorija="KOČNICE", redoslijed=0); db.add(op); db.flush()
        db.add(Zadatak(operacija_id=op.id, opis="Obloge")); db.flush()
    db.commit()
    return db


def test_bez_kljuca_ili_s_krivim_odbija(monkeypatch):
    from app.routers.plan import plan_radiona
    db = _db()
    monkeypatch.setattr(settings, "radiona_viz_kljuc_sha256", "")
    with pytest.raises(HTTPException) as e:
        plan_radiona(x_radiona_kljuc=KLJUC, db=db)          # nije postavljen sažetak → zatvoreno
    assert e.value.status_code == 401
    monkeypatch.setattr(settings, "radiona_viz_kljuc_sha256", hashlib.sha256(KLJUC.encode()).hexdigest())
    for krivi in (None, "", "krivi"):
        with pytest.raises(HTTPException):
            plan_radiona(x_radiona_kljuc=krivi, db=db)


def test_ispravan_kljuc_vraca_red_naloga(monkeypatch):
    from app.routers.plan import plan_radiona
    db = _db()
    monkeypatch.setattr(settings, "radiona_viz_kljuc_sha256", hashlib.sha256(KLJUC.encode()).hexdigest())
    out = plan_radiona(x_radiona_kljuc=KLJUC, db=db)["nalozi"]
    assert [n["gb"] for n in out] == ["13", "460"]          # po planu (rang)
    n = out[0]
    assert n["vozilo"] == "MAN TGX" and n["ops"][0] == {"naziv": "Obloge", "kat": "KOČNICE", "status": "plan", "mehanicari": []}
    assert "mehanicari" not in out and "mehVremena" not in n["ops"][0]   # bez vremena i osobnih podataka plana
