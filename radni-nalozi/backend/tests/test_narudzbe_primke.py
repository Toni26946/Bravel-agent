"""Narudžba dijela → primka (stavka vezana s narudžbom) → GB se sam upiše, narudžba „stiglo" (02.12.2026.)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Nalog, NarudzbaDio, Uloga, Vozilo
from app.schemas import PrimkaCreate


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_narudzba_stize_primkom_i_ide_na_nalog():
    from app import izdatnice_auto as ia
    from app.routers.primke import kreiraj, obrisi, uredi_stavku
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    v = Vozilo(gb="174")
    db.add_all([k, v]); db.commit()
    n = Nalog(broj="RN-1", vozilo_id=v.id, naslov="Kočnice", kreirao_id=k.id)
    db.add(n); db.commit()
    nar = NarudzbaDio(nalog_id=n.id, vozilo_gb="174", naziv="Pločice", kolicina=1, status="naruceno", trazio_id=k.id)
    db.add(nar); db.commit()

    # Primka: 3 kom, 1 po narudžbi (GB krivo upisan → ispravi se na GB narudžbe), 2 skladište
    p = kreiraj(PrimkaCreate(dobavljac="CIAK", stavke=[{"artikl": "Pločice prednje", "kolicina": 3, "sifra": 20757, "za": [
        {"gb": "999", "kolicina": 1, "narudzba_id": nar.id}, {"skladiste": True, "kolicina": 2}]}]), korisnik=k, db=db)
    db.refresh(nar)
    assert nar.status == "stiglo" and nar.primka_id == p.id and nar.primka_idx == 0 and nar.stiglo
    assert p.stavke[0]["za"][0]["gb"] == "174" and p.stavke[0]["za"][0]["narudzba_id"] == nar.id
    # → na nalogu GB 174 je dio „naručen za ovo vozilo"
    assert [(x["artikl"], x["preostalo"]) for x in ia.predvideni_dijelovi(db, n)] == [("Pločice prednje", 1)]

    # makne se veza → narudžba natrag na „naručeno"
    uredi_stavku(p.id, 0, {"za": [{"skladiste": True, "kolicina": 3}]}, _=None, db=db)
    db.refresh(nar)
    assert nar.status == "naruceno" and nar.primka_id is None and nar.stiglo is None

    # ponovno vezano pa primka obrisana → opet „naručeno"
    uredi_stavku(p.id, 0, {"za": [{"gb": "174", "kolicina": 1, "narudzba_id": nar.id}]}, _=None, db=db)
    db.refresh(nar)
    assert nar.status == "stiglo"
    obrisi(p.id, _=None, db=db)
    db.refresh(nar)
    assert nar.status == "naruceno" and nar.primka_id is None


def test_faza_narudzbe_do_apross():
    from app import izdatnice_auto as ia
    from app.routers.narudzbe import _out
    from app.routers.primke import kreiraj
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    v = Vozilo(gb="174")
    db.add_all([k, v]); db.commit()
    n = Nalog(broj="RN-1", vozilo_id=v.id, naslov="Kočnice", kreirao_id=k.id)
    db.add(n); db.commit()
    nar = NarudzbaDio(nalog_id=n.id, vozilo_gb="174", naziv="Pločice", kolicina=2, status="trazeno", trazio_id=k.id)
    db.add(nar); db.commit()
    assert _out(nar)["faza"] == "trazeno"
    p = kreiraj(PrimkaCreate(dobavljac="CIAK", stavke=[{"artikl": "Pločice", "kolicina": 2, "sifra": 5,
                                                         "za": [{"gb": "174", "kolicina": 2, "narudzba_id": nar.id}]}]), korisnik=k, db=db)
    db.refresh(nar)
    assert _out(nar)["faza"] == "stiglo"
    i = ia.ugradi(db, n, p.id, 0, 2, k)
    o = _out(nar)
    assert o["faza"] == "ugradjeno" and o["ugradjeno"] == 2
    i.apross_broj = 900
    db.commit()
    o = _out(nar)
    assert o["faza"] == "apross" and o["apross_broj"] == 900
