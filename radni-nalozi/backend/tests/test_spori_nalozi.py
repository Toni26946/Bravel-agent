"""Upozorenje za spore naloge (Veljko 13.12.2026., #760): aktivan nalog na kojem se dugo
ništa ne radi dobije ⚠ (narančasto) ili 🔴 (crveno); dok mjerač teče nema upozorenja."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import sporost
from app.database import Base
from app.models import (
    Dio, Korisnik, Nalog, Operacija, PovijestStatusa, StatusNaloga, Uloga, Vozilo, Zadatak,
)
from app.routers import nalozi as rn
from app.schemas import NalogListItem

SADA = datetime.now(timezone.utc)


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _nalog(db, broj, sati_star, status=StatusNaloga.otvoren):
    vod = db.query(Korisnik).first()
    if vod is None:
        vod = Korisnik(ime="Vod", korisnicko_ime="vod.sp", lozinka_hash="x", uloga=Uloga.voditelj)
        db.add(vod); db.flush()
    voz = Vozilo(gb=f"G{broj}", marka="MAN"); db.add(voz); db.flush()
    n = Nalog(broj=broj, vozilo_id=voz.id, naslov="T", kreirao_id=vod.id, status=status,
              kreiran=SADA - timedelta(hours=sati_star))
    db.add(n); db.flush()
    return n


def _sporo(db, n):
    return sporost.procijeni(n, sporost.zadnje_aktivnosti(db, [n.id]).get(n.id), SADA)["sporo"]


def test_svjez_nalog_bez_upozorenja():
    db = _session()
    n = _nalog(db, "RN-1", 10)
    assert _sporo(db, n) is None


def test_nitko_nije_poceo_crveno():
    db = _session()
    n = _nalog(db, "RN-2", 80)
    s = _sporo(db, n)
    assert s["razina"] == "alarm" and s["razlog"] == "nije_poceo" and s["dana_otvoren"] == 3


def test_bez_rada_narancasto_pa_crveno():
    db = _session()
    vod = Korisnik(ime="V", korisnicko_ime="v.sp", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(vod); db.flush()
    n = _nalog(db, "RN-3", 200, StatusNaloga.u_radu)
    db.add(PovijestStatusa(nalog_id=n.id, novi_status="u_radu", promijenio_id=vod.id,
                           kreiran=SADA - timedelta(hours=60)))
    db.flush()
    s = _sporo(db, n)
    assert s["razina"] == "upozorenje" and s["razlog"] == "bez_rada"
    # zapis od prije 100 h → crveno
    n2 = _nalog(db, "RN-4", 200, StatusNaloga.u_radu)
    db.add(Dio(nalog_id=n2.id, naziv="filter", kreiran=SADA - timedelta(hours=100))); db.flush()
    assert _sporo(db, n2)["razina"] == "alarm"


def test_nedavni_rad_i_mjerac_gase_upozorenje():
    db = _session()
    n = _nalog(db, "RN-5", 120, StatusNaloga.u_radu)
    op = Operacija(nalog_id=n.id, kategorija="Motor", kreiran=SADA - timedelta(hours=120))
    db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="ulje", kreiran=SADA - timedelta(hours=120),
                zavrseno=SADA - timedelta(hours=5), gotovo=True)
    db.add(z); db.flush()
    db.refresh(n)
    assert _sporo(db, n) is None                     # završen zadatak prije 5 h = radi se
    z.zavrseno = SADA - timedelta(hours=110)
    z2 = Zadatak(operacija_id=op.id, opis="kočnice", kreiran=SADA - timedelta(hours=110),
                 zapoceto=SADA - timedelta(hours=100))  # mjerač teče
    db.add(z2); db.flush(); db.refresh(n); db.refresh(op)
    assert _sporo(db, n) is None


def test_predugo_otvoren_narancasto_i_zatvoren_bez():
    db = _session()
    n = _nalog(db, "RN-6", 24 * 12, StatusNaloga.ceka_dijelove)
    db.add(Dio(nalog_id=n.id, naziv="x", kreiran=SADA - timedelta(hours=3))); db.flush()
    s = _sporo(db, n)
    assert s["razina"] == "upozorenje" and s["razlog"] == "dugo" and s["dana_otvoren"] == 12
    z = _nalog(db, "RN-7", 24 * 30, StatusNaloga.zatvoren)
    assert _sporo(db, z) is None


def test_popis_vraca_sporo():
    db = _session()
    _nalog(db, "RN-8", 80)
    g = _nalog(db, "RN-9", 80, StatusNaloga.gotov)
    db.commit()
    vod = db.query(Korisnik).first()
    lista = [NalogListItem.model_validate(x) for x in rn.popis(status=None, korisnik=vod, db=db)]
    po = {x.broj: x for x in lista}
    assert po["RN-8"].sporo["razina"] == "alarm" and po["RN-8"].zadnja_aktivnost is not None
    assert po["RN-9"].sporo is None and g.id
