"""Slike vozila na radnom nalogu (Veljko 13.12.2026., #757): slikanje mimo narudžbe
dijelova (npr. oštećen dio) s kratkim opisom; makne ih autor, voditelj ili poslovođa."""
import io
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Fotografija, Korisnik, Nalog, StatusNaloga, Uloga, Vozilo
from app.routers import nalozi as rn
from app.schemas import FotografijaOut


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _postavi(db):
    meh = Korisnik(ime="Meh", korisnicko_ime="meh.s", lozinka_hash="x", uloga=Uloga.radnik)
    meh2 = Korisnik(ime="Meh2", korisnicko_ime="meh2.s", lozinka_hash="x", uloga=Uloga.radnik)
    vod = Korisnik(ime="Vod", korisnicko_ime="vod.s", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add_all([meh, meh2, vod]); db.flush()
    voz = Vozilo(gb="S50", marka="MAN"); db.add(voz); db.flush()
    n = Nalog(broj="RN-S-1", vozilo_id=voz.id, naslov="T", kreirao_id=vod.id, status=StatusNaloga.u_radu)
    db.add(n); db.commit()
    return meh, meh2, vod, n


def test_slika_s_opisom_i_brisanje(monkeypatch):
    monkeypatch.setattr(rn, "spremi_sliku", lambda slika: "/uploads/s.jpg")
    db = _session()
    meh, meh2, vod, n = _postavi(db)
    up = UploadFile(file=io.BytesIO(b"x"), filename="a.jpg")
    f = rn.dodaj_foto(n.id, tip=rn.TipFotografije.ostalo, opis="  oštećen branik  ", slika=up, korisnik=meh, db=db)
    out = FotografijaOut.model_validate(f)
    assert out.opis == "oštećen branik" and out.postavio_id == meh.id and out.putanja == "/uploads/s.jpg"
    # bez opisa → None
    f2 = rn.dodaj_foto(n.id, tip=rn.TipFotografije.ostalo, opis="", slika=up, korisnik=meh, db=db)
    assert f2.opis is None
    # drugi mehaničar ne smije maknuti tuđu sliku
    with pytest.raises(HTTPException) as e:
        rn.obrisi_foto(n.id, f.id, korisnik=meh2, db=db)
    assert e.value.status_code == 403
    # autor smije
    rn.obrisi_foto(n.id, f.id, korisnik=meh, db=db)
    # voditelj smije i tuđu
    rn.obrisi_foto(n.id, f2.id, korisnik=vod, db=db)
    assert db.query(Fotografija).count() == 0
    # krivi nalog → 404
    with pytest.raises(HTTPException) as e:
        rn.obrisi_foto(n.id, 999, korisnik=vod, db=db)
    assert e.value.status_code == 404
