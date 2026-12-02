"""Izdatnice: dio naručen za GB → „✓ Ugrađeno" na nalogu → u Apross kad se nalog zatvori (02.12.2026.)."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Izdatnica, Korisnik, Nalog, Primka, StatusNaloga, Uloga, Vozilo


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _osnova(db, gb="79"):
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    v = Vozilo(gb=gb)
    db.add_all([k, v]); db.commit()
    n = Nalog(broj="RN-1", vozilo_id=v.id, naslov="Servis", kreirao_id=k.id)
    p = Primka(dobavljac="FRENUM", kreirao_id=k.id, stavke=[
        {"artikl": "Akumulator", "kolicina": 4, "sifra": 123, "cijena": 100, "jedinica": "kom",
         "za": [{"gb": "079", "skladiste": False, "kolicina": 2}, {"gb": "174", "skladiste": False, "kolicina": 2}]},
        {"artikl": "Filter", "kolicina": 1, "za": [{"gb": "79", "skladiste": False, "kolicina": 1}]},   # bez šifre
        {"artikl": "Ulje", "kolicina": 5, "sifra": 9, "za": [{"gb": None, "skladiste": True, "kolicina": 5}]},
    ])
    db.add_all([n, p]); db.commit()
    return k, n, p


def test_predvideni_ugradi_i_ponisti():
    from app import izdatnice_auto as ia
    db = _db()
    k, n, p = _osnova(db)
    pred = ia.predvideni_dijelovi(db, n)
    assert [(x["artikl"], x["preostalo"]) for x in pred] == [("Akumulator", 2), ("Filter", 1)]
    i = ia.ugradi(db, n, p.id, 0, 1, k)
    assert (i.artikl_sifra, i.kolicina, i.cijena, i.vozilo_gb) == (123, 1, 100, "79")
    db.refresh(p)
    assert p.stavke[0]["razduzenja"] == [{"gb": "79", "kolicina": 1, "nalog_id": n.id, "izdatnica_id": i.id}]
    assert [(x["artikl"], x["preostalo"]) for x in ia.predvideni_dijelovi(db, n)] == [("Akumulator", 1), ("Filter", 1)]
    with pytest.raises(ValueError):
        ia.ugradi(db, n, p.id, 0, 5, k)        # više nego preostalo
    with pytest.raises(ValueError):
        ia.ugradi(db, n, p.id, 2, None, k)     # skladište, nije za ovo vozilo
    # brisanje izdatnice vraća dio u „čeka ugradnju"
    ia.ukloni_razduzenje(db, i)
    db.delete(i); db.commit()
    db.refresh(p)
    assert p.stavke[0]["razduzenja"] == []
    assert ia.predvideni_dijelovi(db, n)[0]["preostalo"] == 2


def test_slanje_kad_se_nalog_zatvori(monkeypatch):
    from app import aross, izdatnice_auto as ia
    from app.routers import integracije
    db = _db()
    k, n, p = _osnova(db)
    ia.ugradi(db, n, p.id, 0, None, k)   # sve preostalo = 2
    db.add(Izdatnica(nalog_id=n.id, vozilo_gb="79", artikl_naziv="Ručno bez šifre", kolicina=1, kreirao_id=k.id))
    db.commit()
    poslano = {}
    monkeypatch.setattr(integracije, "_nadji_mjesto_troska", lambda db, nalog: {"sifra": 79})
    monkeypatch.setattr(ia, "_skladiste_roba", lambda db: 2)
    monkeypatch.setattr(ia, "obavijesti_ulogu", lambda *a, **kw: None)

    def _kreiraj(broj, datum, skl, mt, stavke, napomena, db=None):
        poslano.update(broj=broj, datum=datum, skl=skl, mt=mt, stavke=stavke)
        return [{"erpBrojIzdatnice": 555}]
    monkeypatch.setattr(aross, "kreiraj_izdatnicu", _kreiraj)
    n.status = StatusNaloga.zatvoren
    n.zatvoren = datetime(2026, 12, 2, 23, 30, tzinfo=timezone.utc)   # 03.12. po Zagrebu
    db.commit()
    assert ia.posalji_nalog(db, n) == 555
    assert poslano["mt"] == 79 and poslano["skl"] == 2 and poslano["datum"] == "2026-12-03"
    assert poslano["stavke"] == [{"sifraArtikla": 123, "kolicina": 2}]
    st = {i.artikl_naziv: i for i in db.query(Izdatnica).all()}
    assert st["Akumulator"].apross_broj == 555 and st["Akumulator"].apross_greska is None
    assert st["Ručno bez šifre"].apross_broj is None and "šifru" in st["Ručno bez šifre"].apross_greska


def test_greska_apross_ostaje_za_ponovni_pokusaj(monkeypatch):
    from app import aross, izdatnice_auto as ia
    from app.routers import integracije
    db = _db()
    k, n, p = _osnova(db)
    ia.ugradi(db, n, p.id, 0, 1, k)
    javljeno = []
    monkeypatch.setattr(integracije, "_nadji_mjesto_troska", lambda db, nalog: None)
    monkeypatch.setattr(ia, "obavijesti_ulogu", lambda *a, **kw: javljeno.append(a))
    n.status = StatusNaloga.gotov
    n.zatvoren = datetime.now(timezone.utc) - timedelta(hours=1)
    db.commit()
    assert ia.posalji_nalog(db, n) is None
    assert ia.posalji_nalog(db, n) is None
    i = db.query(Izdatnica).one()
    assert i.apross_broj is None and "mjesto troška" in i.apross_greska
    assert len(javljeno) == 1   # ista greška se javlja samo jednom


def test_bez_sifre_ceka_primku_pa_ide(monkeypatch):
    """Dio s neposlane primke (bez šifre) smije se razdužiti; šifra stiže slanjem primke."""
    from app import aross, izdatnice_auto as ia
    from app.routers import integracije
    db = _db()
    k, n, p = _osnova(db)
    i = ia.ugradi(db, n, p.id, 1, None, k)     # Filter — bez šifre
    assert i.artikl_sifra is None
    monkeypatch.setattr(integracije, "_nadji_mjesto_troska", lambda db, nalog: {"sifra": 79})
    monkeypatch.setattr(ia, "_skladiste_roba", lambda db: 2)
    monkeypatch.setattr(ia, "obavijesti_ulogu", lambda *a, **kw: None)
    poslano = []
    monkeypatch.setattr(aross, "kreiraj_izdatnicu", lambda *a, **kw: poslano.append(a[4]) or [{"erpBrojIzdatnice": 77}])
    n.status = StatusNaloga.zatvoren
    n.zatvoren = datetime.now(timezone.utc) - timedelta(hours=1)
    db.commit()
    assert ia.posalji_nalog(db, n) is None          # čeka šifru
    db.refresh(i)
    assert "primka" in i.apross_greska and poslano == []
    # primka poslana u Apross → stavka dobije šifru → izdatnica ide
    monkeypatch.setattr(aross, "konfigurirano", lambda db=None: True)
    monkeypatch.setattr(aross, "kreiraj_primku", lambda *a, **kw: [{"erpBrojPrimke": 2700}])
    integracije.aross_posalji_primku(integracije.PrimkaIn(
        broj_primke="X1", sifra_dobavljaca=75, datum="2026-12-02", sifra_skladista=2, primka_id=p.id,
        stavke=[{"sifraArtikla": 4444, "kolicina": 1, "cijena": 1, "idx": 1}]), db=db, _=None)
    db.refresh(i)
    assert i.artikl_sifra == 4444 and i.apross_greska is None
    assert ia.posalji_nalog(db, n) == 77
    assert poslano == [[{"sifraArtikla": 4444, "kolicina": 1.0}]]


def test_sa_skladista_na_nalog():
    """Dio koji je primkom ušao na skladište → na bilo kojem nalogu „✓ Ugrađeno" (sa skladišta)."""
    from app import izdatnice_auto as ia
    db = _db()
    k, n, p = _osnova(db)          # stavka 2 = Ulje, 5 na skladište
    sk = ia.skladisni_dijelovi(db)
    assert [(x["artikl"], x["preostalo"]) for x in sk] == [("Ulje", 5)]
    i = ia.ugradi(db, n, p.id, 2, None, k, sa_skladista=True)   # zadano 1 kom
    assert (i.artikl_sifra, i.kolicina, i.vozilo_gb) == (9, 1, "79")
    db.refresh(p)
    assert p.stavke[2]["razduzenja"][0]["sa_skladista"] is True
    assert ia.skladisni_dijelovi(db)[0]["preostalo"] == 4
    # razduženje sa skladišta ne smanjuje „naručeno za ovo vozilo"
    assert [x["artikl"] for x in ia.predvideni_dijelovi(db, n)] == ["Akumulator", "Filter"]
    with pytest.raises(ValueError):
        ia.ugradi(db, n, p.id, 2, 9, k, sa_skladista=True)   # više nego ima
    with pytest.raises(ValueError):
        ia.ugradi(db, n, p.id, 0, 1, k, sa_skladista=True)   # Akumulator nije na skladištu
    # brisanje izdatnice vraća dio na skladište
    ia.ukloni_razduzenje(db, i)
    db.delete(i); db.commit()
    assert ia.skladisni_dijelovi(db)[0]["preostalo"] == 5


def test_razduzi_s_pregleda_ide_na_nalog():
    """„Razduži" na pregledu skladišta → izdatnica na nalogu tog GB-a (pa Apross)."""
    from fastapi import HTTPException
    from app.routers.primke import dodaj_razduzenje
    from app.schemas import RazduzenjeIn
    from app import izdatnice_auto as ia
    db = _db()
    k, n, p = _osnova(db)          # nalog RN-1 za GB 79
    # Ulje je na skladištu → razduženo na GB 79 je „sa skladišta"
    dodaj_razduzenje(p.id, 2, RazduzenjeIn(gb="079", kolicina=2), korisnik=k, db=db)
    i = db.query(Izdatnica).one()
    assert (i.nalog_id, i.artikl_sifra, i.kolicina) == (n.id, 9, 2)
    db.refresh(p)
    r = p.stavke[2]["razduzenja"][0]
    assert r["sa_skladista"] is True and r["izdatnica_id"] == i.id
    assert ia.skladisni_dijelovi(db)[0]["preostalo"] == 3
    # Akumulator naručen za 79 → nije „sa skladišta", smanjuje naručeno
    dodaj_razduzenje(p.id, 0, RazduzenjeIn(gb="79", kolicina=1), korisnik=k, db=db)
    db.refresh(p)
    assert "sa_skladista" not in p.stavke[0]["razduzenja"][0]
    assert ia.predvideni_dijelovi(db, n)[0]["preostalo"] == 1
    # GB bez naloga → greška (dio mora ići u Apross)
    with pytest.raises(HTTPException):
        dodaj_razduzenje(p.id, 2, RazduzenjeIn(gb="555", kolicina=1), korisnik=k, db=db)
