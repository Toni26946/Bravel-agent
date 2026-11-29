"""Kraj smjene (#471): pitanje u 15:00 (sub 14:00) i DRUGI krug pon–pet u 17:00 za one
koji još imaju otvoren status (rekli „Ostajem dulje" ili počeli raditi poslije 15 h)."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import kraj_smjene
from app.database import Base
from app.models import Korisnik, MehanicarLink, Nalog, Operacija, StatusNaloga, Uloga, Vozilo, Zadatak

HR_OFF = timedelta(hours=1)   # studeni = CET (UTC+1)


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _meh_radi(db):
    meh = Korisnik(ime="Meh K", korisnicko_ime="meh.k", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="471", marka="MAN"); db.add_all([meh, voz]); db.flush()
    n = Nalog(broj="RN-K", vozilo_id=voz.id, naslov="T", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="A"); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="RADIM", zapoceto=datetime.now(timezone.utc) - timedelta(hours=1))
    z.radnici = [meh]; db.add(z)
    db.add(MehanicarLink(radnik_id=meh.id, token="tk471", aktivan=True)); db.commit()
    return meh, z


def _tik_u(db, monkeypatch, hr_naivno: datetime, poslano: list):
    """Pokreni jedan tik kao da je u Hrvatskoj `hr_naivno`."""
    now = (hr_naivno - HR_OFF).replace(tzinfo=timezone.utc)
    monkeypatch.setattr(kraj_smjene, "_hr_now", lambda: hr_naivno)
    monkeypatch.setattr(kraj_smjene.settings, "dispecer_test_broj", "", raising=False)

    def _fake(db_, r, gb, opis, base, poruka_override=None, link_suffix=""):
        poslano.append((r.ime, hr_naivno))
        return {"poslano": True}
    monkeypatch.setattr(kraj_smjene, "posalji_poveznicu", _fake)
    kraj_smjene._tik(db, now=now)


def test_krugovi():
    assert kraj_smjene._krugovi(datetime(2026, 11, 30, 12)) == [15, 17]   # ponedjeljak
    assert kraj_smjene._krugovi(datetime(2026, 12, 5, 12)) == [14]        # subota
    assert kraj_smjene._krugovi(datetime(2026, 12, 6, 12)) == []          # nedjelja


def test_ostajem_pa_pitanje_opet_u_17(monkeypatch):
    db = _session()
    meh, z = _meh_radi(db)
    poslano = []
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 15, 0), poslano)
    assert len(poslano) == 1, "u 15:00 ide pitanje"
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 15, 5), poslano)
    assert len(poslano) == 1, "u istom krugu se ne pita dvaput"
    link = db.query(MehanicarLink).filter_by(radnik_id=meh.id).one()
    link.smjena_odgovor = "ostajem"; db.commit()          # „Ostajem dulje"
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 15, 40), poslano)
    db.refresh(z)
    assert z.zapoceto is not None, "ostajem → mjerač i dalje teče"
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 16, 30), poslano)
    assert len(poslano) == 1, "između krugova ništa"
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 17, 0), poslano)
    assert len(poslano) == 2, "u 17:00 drugi krug"
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 17, 10), poslano)
    assert len(poslano) == 2
    # bez odgovora 15 min → status se sam zatvori (Nije gotovo)
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 17, 16), poslano)
    db.refresh(z)
    assert z.zapoceto is None and z.gotovo is False, "auto 'Nije gotovo' nakon 17:15"


def test_bez_odgovora_u_15_zatvori_i_ne_pita_u_17(monkeypatch):
    db = _session()
    meh, z = _meh_radi(db)
    poslano = []
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 15, 0), poslano)
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 15, 16), poslano)
    db.refresh(z)
    assert z.zapoceto is None, "15 min bez odgovora → zatvoreno"
    _tik_u(db, monkeypatch, datetime(2026, 11, 30, 17, 0), poslano)
    assert len(poslano) == 1, "ne radi više → nema drugog pitanja"


def test_subota_samo_14(monkeypatch):
    db = _session()
    meh, z = _meh_radi(db)
    poslano = []
    _tik_u(db, monkeypatch, datetime(2026, 12, 5, 14, 0), poslano)
    assert len(poslano) == 1
    link = db.query(MehanicarLink).filter_by(radnik_id=meh.id).one()
    link.smjena_odgovor = "ostajem"; db.commit()
    _tik_u(db, monkeypatch, datetime(2026, 12, 5, 17, 0), poslano)
    assert len(poslano) == 1, "subotom nema kruga u 17:00"
