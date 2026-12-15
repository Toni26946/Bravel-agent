"""„+ Dio za naručiti" s kartice Nabava dijelova i „+ Upiši dio" s posla koji čeka dio (03.12.2026.)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Nalog, Operacija, StatusNaloga, Uloga, Vozilo, Zadatak


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_dio_po_gb_ide_na_otvoreni_nalog():
    from app.routers.narudzbe import NovaNarudzbaIn, dodaj_s_nabave
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    v = Vozilo(gb="438")
    db.add_all([k, v]); db.commit()
    stari = Nalog(broj="RN-1", vozilo_id=v.id, naslov="staro", kreirao_id=k.id, status=StatusNaloga.zatvoren)
    db.add(stari); db.commit()
    # samo zatvoren nalog → greška
    with pytest.raises(HTTPException) as e:
        dodaj_s_nabave(NovaNarudzbaIn(gb="438", naziv="Senzor"), korisnik=k, db=db)
    assert e.value.status_code == 400
    novi = Nalog(broj="RN-2", vozilo_id=v.id, naslov="novo", kreirao_id=k.id)
    db.add(novi); db.commit()
    r = dodaj_s_nabave(NovaNarudzbaIn(gb=" 438 ", naziv="Senzor vode", kolicina=2, fotografije=["/uploads/x.jpg"]), korisnik=k, db=db)
    assert r["nalog_id"] == novi.id and r["vozilo_gb"] == "438" and r["status"] == "trazeno" and r["kolicina"] == 2
    assert r["zadatak_id"] is None and r["zadatak_ceka"] is False


def test_dio_s_posla_koji_ceka():
    from app.routers.narudzbe import NovaNarudzbaIn, dodaj_s_nabave
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    v = Vozilo(gb="503")
    db.add_all([k, v]); db.commit()
    n = Nalog(broj="RN-3", vozilo_id=v.id, naslov="x", kreirao_id=k.id)
    db.add(n); db.commit()
    op = Operacija(nalog_id=n.id, kategorija="HIDRAULIKA")
    db.add(op); db.commit()
    z = Zadatak(operacija_id=op.id, opis="skidanje ručke [naručen dio: Nemam dijelova]", razlog_prekida="dijelovi")
    db.add(z); db.commit()
    r = dodaj_s_nabave(NovaNarudzbaIn(zadatak_id=z.id, naziv="Ručka komande", fotografije=["/uploads/x.jpg"]), korisnik=k, db=db)
    assert r["nalog_id"] == n.id and r["vozilo_gb"] == "503" and r["zadatak_id"] == z.id
    assert r["zadatak_ceka"] is True and r["zadatak_opis"] == "HIDRAULIKA — skidanje ručke"
    with pytest.raises(HTTPException):
        dodaj_s_nabave(NovaNarudzbaIn(gb="503"), korisnik=k, db=db)   # bez naziva/kat./slike
