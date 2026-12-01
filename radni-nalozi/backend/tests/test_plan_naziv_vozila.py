"""Plan radione: uz GB naziv vozila na karticama Radnici (Veljko 01.12.2026., WhatsApp #501)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (Korisnik, Nalog, Operacija, RegistarVozila, StatusNaloga, StatusVozila,
                        Uloga, Vozilo, Zadatak)


def _nalog(db, vod, gb, broj, marka=None, model=None):
    voz = Vozilo(gb=gb, registracija="ZG" + gb, marka=marka, model=model)
    db.add(voz); db.flush()
    n = Nalog(broj=broj, vozilo_id=voz.id, naslov="Kontrola kočnica", kreirao_id=vod.id,
              status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="KOČNICE", redoslijed=0); db.add(op); db.flush()
    db.add(Zadatak(operacija_id=op.id, opis="z")); db.flush()
    return n


def test_plan_vraca_naziv_vozila():
    from app.routers.plan import plan
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    vod = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(vod); db.flush()
    db.add(RegistarVozila(gb="460", vozilo="SCANIA R500", kategorija="kamion", status=StatusVozila.aktivno))
    _nalog(db, vod, "460", "RN-1")                          # naziv iz registra
    _nalog(db, vod, "469", "RN-2", marka="MAN", model="TGX")  # naziv iz vozila naloga
    _nalog(db, vod, "430", "RN-3")                          # nema naziva → prazno, NE naslov naloga
    db.commit()
    po_gb = {n["gb"]: n for n in plan(_=None, db=db)["nalozi"]}
    assert po_gb["460"]["vozNaziv"] == "SCANIA R500"
    assert po_gb["469"]["vozNaziv"] == "MAN TGX"
    assert po_gb["430"]["vozNaziv"] == ""
    assert po_gb["430"]["vozilo"] == "Kontrola kočnica"     # staro polje nepromijenjeno
