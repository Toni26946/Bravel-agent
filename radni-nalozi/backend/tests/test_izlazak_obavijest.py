"""WhatsApp #1017 (Veljko): kad vozilo napusti radionu dok je nalog u radu, obavijest mora
iskočiti onome tko je ZADNJI radio na pojedinoj operaciji tog naloga (pri sljedećem otvaranju)."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import izlazak_obavijest as io
from app.database import Base
from app.models import (Korisnik, Nalog, Operacija, StatusNaloga, Uloga, Vozilo, Zadatak,
                        ZadatakRadnikVrijeme)


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _postavi():
    db = _db()
    vod = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    ana = Korisnik(ime="Ana", korisnicko_ime="ana", lozinka_hash="x", uloga=Uloga.radnik)
    ivo = Korisnik(ime="Ivo", korisnicko_ime="ivo", lozinka_hash="x", uloga=Uloga.radnik)
    pero = Korisnik(ime="Pero", korisnicko_ime="pero", lozinka_hash="x", uloga=Uloga.radnik)
    v = Vozilo(gb="243")
    db.add_all([vod, ana, ivo, pero, v]); db.commit()
    n = Nalog(broj="RN-1", vozilo_id=v.id, naslov="x", kreirao_id=vod.id, status=StatusNaloga.u_radu)
    db.add(n); db.commit()
    sad = datetime.now(timezone.utc)
    motor = Operacija(nalog_id=n.id, kategorija="MOTOR")
    koc = Operacija(nalog_id=n.id, kategorija="KOČNICE")
    gume = Operacija(nalog_id=n.id, kategorija="GUME")   # nitko nije radio → nikome
    db.add_all([motor, koc, gume]); db.commit()
    # MOTOR: Ana završila jučer, Ivo radio danas → zadnji je Ivo
    z1 = Zadatak(operacija_id=motor.id, opis="a", gotovo=True, zavrsio_id=ana.id, zavrseno=sad - timedelta(days=1))
    z2 = Zadatak(operacija_id=motor.id, opis="b")
    # KOČNICE: Pero završio
    z3 = Zadatak(operacija_id=koc.id, opis="c", gotovo=True, zavrsio_id=pero.id, zavrseno=sad - timedelta(hours=2))
    z4 = Zadatak(operacija_id=gume.id, opis="d")
    db.add_all([z1, z2, z3, z4]); db.commit()
    db.add(ZadatakRadnikVrijeme(zadatak_id=z2.id, radnik_id=ivo.id, zapoceto=sad - timedelta(hours=1)))
    db.commit()
    db.refresh(n)
    return db, n, ana, ivo, pero


def test_zadnji_po_operacijama():
    db, n, ana, ivo, pero = _postavi()
    r = io.zadnji_po_operacijama(db, n)
    assert r == {ivo.id: ["MOTOR"], pero.id: ["KOČNICE"]}


def test_obavijest_iskoci_zadnjem_i_zatvara_se():
    db, n, ana, ivo, pero = _postavi()
    assert io.dodaj(db, n, "243", 2674) == 2
    db.commit()
    moje = io.za_korisnika(db, ivo.id)
    assert len(moje) == 1 and moje[0]["operacije"] == ["MOTOR"] and moje[0]["gb"] == "243"
    assert moje[0]["udaljenost_m"] == 2674 and moje[0]["broj"] == "RN-1"
    assert io.za_korisnika(db, ana.id) == []             # nije zadnja na operaciji
    # ponovni izlazak istog naloga ne duplicira prozor
    io.dodaj(db, n, "243", 3000); db.commit()
    assert len(io.za_korisnika(db, ivo.id)) == 1
    # tuđi prozor se ne može zatvoriti
    oid = io.za_korisnika(db, ivo.id)[0]["id"]
    assert io.zatvori(db, pero.id, oid) is False
    assert io.zatvori(db, ivo.id, oid) is True
    assert io.za_korisnika(db, ivo.id) == []
    assert len(io.za_korisnika(db, pero.id)) == 1


def test_nalog_zatvoren_nema_prozora():
    db, n, ana, ivo, pero = _postavi()
    io.dodaj(db, n, "243", 2674); db.commit()
    n.status = StatusNaloga.gotov
    db.commit()
    assert io.za_korisnika(db, pero.id) == []
