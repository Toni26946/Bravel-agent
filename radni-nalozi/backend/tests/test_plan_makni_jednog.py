"""Plan → Radnici: ✕ na kartici „U tijeku" makne JEDNOG radnika sa zadatka (Veljko
10.12.2026., WhatsApp #675: na GB 437 su dvojica, a jedan više ne radi na njemu)."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (Korisnik, Nalog, Operacija, StatusNaloga, Uloga, Vozilo, Zadatak,
                        ZadatakRadnikVrijeme)
from app.routers.plan import PrijaviRucnoIn, makni_jednog


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _postavi(db, dvojica=True):
    vod = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    a = Korisnik(ime="Turchenko", korisnicko_ime="t", lozinka_hash="x", uloga=Uloga.radnik)
    b = Korisnik(ime="Pavliukh", korisnicko_ime="p", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="437", marka="MAN"); db.add_all([vod, a, b, voz]); db.flush()
    n = Nalog(broj="RN-437", vozilo_id=voz.id, naslov="T", kreirao_id=vod.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="MOTOR"); db.add(op); db.flush()
    poc = datetime.now(timezone.utc) - timedelta(hours=1)
    z = Zadatak(operacija_id=op.id, opis="zamjena štucne", utroseno_sek=0, zapoceto=poc)
    z.radnici = [a, b] if dvojica else [a]
    db.add(z); db.flush()
    for r in z.radnici:
        db.add(ZadatakRadnikVrijeme(zadatak_id=z.id, radnik_id=r.id, zapoceto=poc, utroseno_sek=0))
    db.commit()
    return vod, a, b, z


def _zr(z, rid):
    return next(v for v in z.vremena if v.radnik_id == rid)


def test_makni_jednog_kolega_radi_dalje():
    db = _session()
    vod, a, b, z = _postavi(db)
    makni_jednog(z.id, PrijaviRucnoIn(radnik_id=a.id), korisnik=vod, db=db)
    db.refresh(z)
    assert [r.id for r in z.radnici] == [b.id], "maknut samo on, kolega ostaje"
    assert _zr(z, a.id).zapoceto is None, "njegov mjerač stao"
    assert _zr(z, a.id).utroseno_sek >= 3500, "odrađeno vrijeme ostaje"
    assert _zr(z, b.id).zapoceto is not None, "kolegin mjerač teče dalje"
    assert z.zapoceto is not None, "zadatak i dalje u tijeku"


def test_makni_jedinog_pauzira_zadatak():
    db = _session()
    vod, a, _b, z = _postavi(db, dvojica=False)
    makni_jednog(z.id, PrijaviRucnoIn(radnik_id=a.id), korisnik=vod, db=db)
    db.refresh(z)
    assert z.radnici == []
    assert z.zapoceto is None, "nitko ne radi → zadatak pauziran"
    assert z.utroseno_sek >= 3500
    assert not z.gotovo, "zadatak ostaje u planu"
