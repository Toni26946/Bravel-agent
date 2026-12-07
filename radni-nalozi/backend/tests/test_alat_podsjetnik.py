"""Podsjetnik „vrati specijalni alat" 15 min prije kraja radnog vremena (Veljko #584)."""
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

from app import alat_podsjetnik
from app.config import settings
from app.database import Base
from app.models import Korisnik, SpecijalniAlat, SpecijalniAlatPosudba, Uloga


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _priprema(db):
    ivo = Korisnik(ime="Ivo", korisnicko_ime="ivo", lozinka_hash="x", uloga=Uloga.radnik)
    sk = Korisnik(ime="Skladištar", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add_all([ivo, sk]); db.flush()
    a = SpecijalniAlat(naziv="Magnet i ogledalo", aktivan=True)
    b = SpecijalniAlat(naziv="Izvlakač", aktivan=True)
    db.add_all([a, b]); db.flush()
    sada = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    db.add(SpecijalniAlatPosudba(alat_id=a.id, radnik_id=ivo.id, radnik_ime="Ivo", uzeto=sada))
    # vraćen alat — za njega nema podsjetnika
    db.add(SpecijalniAlatPosudba(alat_id=b.id, radnik_id=ivo.id, radnik_ime="Ivo", uzeto=sada,
                                 vraceno=sada))
    db.commit()
    return ivo


def _uhvati(monkeypatch):
    poslano = {"radnik": [], "uloga": [], "wa": []}
    monkeypatch.setattr(alat_podsjetnik, "obavijesti_korisnika",
                        lambda db, kid, n, t, url="/": poslano["radnik"].append((kid, t)))
    monkeypatch.setattr(alat_podsjetnik, "obavijesti_ulogu",
                        lambda db, u, n, t, url="/": poslano["uloga"].append((u, t)))
    import app.routers.dispecer as disp
    monkeypatch.setattr(disp, "posalji_poveznicu",
                        lambda db, r, gb, op, url, **kw: poslano["wa"].append(kw) or {"poslano": True})
    return poslano


# pon 07.12.2026. — HR = UTC + 1 (zima); kraj radnog vremena 15:00
def _vrijeme(h, m, dan=7):
    hr = datetime(2026, 12, dan, h, m)
    now = datetime(2026, 12, dan, h - 1, m, tzinfo=timezone.utc)
    return now, hr


def test_prozor():
    assert not alat_podsjetnik._u_prozoru(datetime(2026, 12, 7, 14, 44))
    assert alat_podsjetnik._u_prozoru(datetime(2026, 12, 7, 14, 45))
    assert alat_podsjetnik._u_prozoru(datetime(2026, 12, 7, 14, 59))
    assert not alat_podsjetnik._u_prozoru(datetime(2026, 12, 7, 15, 0))
    assert alat_podsjetnik._u_prozoru(datetime(2026, 12, 12, 13, 50))   # subota → kraj 14:00
    assert not alat_podsjetnik._u_prozoru(datetime(2026, 12, 13, 14, 50))  # nedjelja


def test_salje_jednom_radniku_i_skladistaru(monkeypatch):
    monkeypatch.setattr(settings, "alat_podsjetnik_wa_on", False)
    db = _session()
    ivo = _priprema(db)
    poslano = _uhvati(monkeypatch)

    assert alat_podsjetnik._tik(db, *_vrijeme(14, 30)) == 0          # prerano
    assert alat_podsjetnik._tik(db, *_vrijeme(14, 46)) == 1
    assert poslano["radnik"] == [(ivo.id, poslano["radnik"][0][1])]
    assert "Magnet i ogledalo" in poslano["radnik"][0][1]
    assert "Izvlakač" not in poslano["radnik"][0][1]                   # vraćen alat
    assert poslano["uloga"][0][0] == Uloga.skladistar
    assert "Magnet i ogledalo (Ivo)" in poslano["uloga"][0][1]
    assert poslano["wa"] == []                                         # WhatsApp isključen

    # isti dan drugi put ništa
    assert alat_podsjetnik._tik(db, *_vrijeme(14, 50)) == 0
    assert len(poslano["uloga"]) == 1
    # sutra opet (alat i dalje nije vraćen)
    assert alat_podsjetnik._tik(db, *_vrijeme(14, 46, dan=8)) == 1


def test_whatsapp_samo_kad_je_upaljen(monkeypatch):
    monkeypatch.setattr(settings, "alat_podsjetnik_wa_on", True)
    db = _session()
    _priprema(db)
    poslano = _uhvati(monkeypatch)
    assert alat_podsjetnik._tik(db, *_vrijeme(14, 46)) == 1
    assert len(poslano["wa"]) == 1
    assert "Magnet i ogledalo" in poslano["wa"][0]["poruka_override"]
    assert "{url}" in poslano["wa"][0]["poruka_override"]


def test_petlja_salje_u_zasebnoj_niti(monkeypatch):
    """Slanje (push/WhatsApp) ne smije kočiti aplikaciju: krug ide u zasebnoj niti."""
    import asyncio
    import threading
    from app import alat_podsjetnik as ap
    niti = []

    def krug():
        niti.append(threading.current_thread())
        raise asyncio.CancelledError()   # prekini petlju nakon prvog kruga

    monkeypatch.setattr(ap, "_krug", krug)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(ap.petlja())
    assert niti and niti[0] is not threading.main_thread()
