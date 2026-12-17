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


# --- Izdatnice BEZ NALOGA (Toni 17.12.2026.) ---------------------------------------------------
def _laurina(db, p, monkeypatch):
    """Primka `p` postaje primka osobe čije se primke vode zasebno (kao Laurine)."""
    from app import cijene
    laura = Korisnik(ime="Laura", korisnicko_ime="laura", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(laura); db.commit()
    p.kreirao_id = laura.id
    db.commit(); db.refresh(p)
    monkeypatch.setattr(cijene, "BEZ_PRIMKI_KORISNIKA", {"laura"})
    assert p.izuzeta
    return laura


def test_obicna_primka_ide_samo_na_otvoren_nalog():
    """KONAČNO (Toni 17.12.2026.): stavka s obične primke ide SAMO na otvoreni nalog tog GB-a.
    Nema otvorenog naloga → poruka; ni zatvoreni nalog ni izdatnica bez naloga."""
    from fastapi import HTTPException
    from app.poruke_en import prevedi
    from app.routers.primke import dodaj_razduzenje, izdatnice_bez_naloga
    from app.schemas import RazduzenjeIn
    db = _db()
    k, n, p = _osnova(db)
    n.status = StatusNaloga.zatvoren
    n.zatvoren = datetime.now(timezone.utc) - timedelta(days=40)
    db.commit()
    with pytest.raises(HTTPException) as e:
        dodaj_razduzenje(p.id, 0, RazduzenjeIn(gb="079", kolicina=1), korisnik=k, db=db)
    assert e.value.status_code == 400
    assert e.value.detail == "GB 079 nema otvoren radni nalog — otvori nalog pa razduži."
    assert prevedi(e.value.detail, "en") == "GB 079 has no open work order — open a work order, then issue the part."
    assert db.query(Izdatnica).count() == 0                      # ništa nije nastalo
    db.refresh(p)
    assert not p.stavke[0].get("razduzenja")
    assert izdatnice_bez_naloga(_=k, db=db)["ceka"] == []
    # čim GB dobije otvoren nalog, razduženje ide na taj nalog
    n2 = Nalog(broj="RN-2", vozilo_id=n.vozilo_id, naslov="Novi", kreirao_id=k.id)
    db.add(n2); db.commit()
    dodaj_razduzenje(p.id, 0, RazduzenjeIn(gb="79", kolicina=1, tip="osnovno"), korisnik=k, db=db)
    i2 = db.query(Izdatnica).order_by(Izdatnica.id.desc()).first()
    assert (i2.nalog_id, i2.tip) == (n2.id, "osnovno")
    with pytest.raises(HTTPException):                           # nepoznat GB i dalje je greška
        dodaj_razduzenje(p.id, 2, RazduzenjeIn(gb="555", kolicina=1), korisnik=k, db=db)
    with pytest.raises(HTTPException):
        dodaj_razduzenje(p.id, 2, RazduzenjeIn(gb="79", kolicina=1, tip="nesto"), korisnik=k, db=db)


def test_primke_koje_se_vode_zasebno_uvijek_bez_naloga(monkeypatch):
    """Stavke s primki osobe iz BEZ_PRIMKI_KORISNIKA idu bez naloga i kad GB ima otvoren nalog —
    tko god kliknuo Razduži. Osnovno sredstvo bez upisanog GB-a → zadani GB radione."""
    from fastapi import HTTPException
    from app import izdatnice_auto as ia
    from app.routers.primke import dodaj_razduzenje, izdatnice_bez_naloga, izdatnice_sve
    from app.schemas import RazduzenjeIn
    db = _db()
    k, n, p = _osnova(db)                                        # otvoren nalog za GB 79
    assert ia.predvideni_dijelovi(db, n)                         # obična primka: nudi se na nalogu
    laura = _laurina(db, p, monkeypatch)
    # na nalog NIKAD: ne nudi se ni kao „predviđeni dio" ni „sa skladišta", pa je ni ✓ Ugrađeno ne može povući
    assert ia.predvideni_dijelovi(db, n) == [] and ia.skladisni_dijelovi(db) == []
    with pytest.raises(ValueError):
        ia.ugradi(db, n, p.id, 0, 1, k)
    dodaj_razduzenje(p.id, 0, RazduzenjeIn(gb="079", kolicina=2), korisnik=k, db=db)   # klikne skladištar
    i = db.query(Izdatnica).one()
    assert (i.nalog_id, i.vozilo_gb, i.kreirao_id, i.tip) == (None, "79", k.id, "dijelovi")
    db.refresh(p)
    assert p.stavke[0]["razduzenja"] == [{"gb": "79", "kolicina": 2, "izdatnica_id": i.id, "bez_naloga": True}]
    assert izdatnice_sve(_=k, db=db) == []                       # nije u popisu po nalogu
    bn = izdatnice_bez_naloga(_=k, db=db)
    assert [(x["id"], x["gb"], x["artikl"], x["tip"], x["iznos"]) for x in bn["ceka"]] == [(i.id, "79", "Akumulator", "dijelovi", 200)]
    assert bn["poslano"] == [] and bn["os_gb"] is None           # vozila 400 ovdje nema
    with pytest.raises(HTTPException):                           # nepoznat GB je greška i za ove primke
        dodaj_razduzenje(p.id, 1, RazduzenjeIn(gb="555", kolicina=1), korisnik=k, db=db)
    # osnovno sredstvo bez GB-a: dok vozila 400 nema → traži GB; kad postoji → ide na 400
    with pytest.raises(HTTPException):
        dodaj_razduzenje(p.id, 2, RazduzenjeIn(gb="", kolicina=1, tip="osnovno"), korisnik=laura, db=db)
    db.add(Vozilo(gb="400")); db.commit()
    assert ia.os_gb(db) == "400"
    dodaj_razduzenje(p.id, 2, RazduzenjeIn(gb="", kolicina=1, tip="osnovno"), korisnik=laura, db=db)
    i2 = db.query(Izdatnica).order_by(Izdatnica.id.desc()).first()
    assert (i2.nalog_id, i2.vozilo_gb, i2.tip) == (None, "400", "osnovno")
    with pytest.raises(HTTPException):                           # obični dio bez GB-a ne prolazi
        dodaj_razduzenje(p.id, 2, RazduzenjeIn(gb="", kolicina=1), korisnik=laura, db=db)


def test_bez_naloga_uredi_vrati_i_posalji(monkeypatch):
    from fastapi import HTTPException
    from app import aross, izdatnice_auto as ia
    from app.routers import integracije
    from app.routers import primke as P
    from app.schemas import IzdatnicaBezNalogaIn, IzdatniceSlanjeIn, RazduzenjeIn
    db = _db()
    k, n, p = _osnova(db)
    _laurina(db, p, monkeypatch)             # izdatnice bez naloga nastaju samo s ovakvih primki
    db.add_all([Vozilo(gb="174"), Vozilo(gb="400")]); db.commit()
    for idx, gb, kol in ((0, "79", 1), (0, "174", 2), (2, "79", 3), (1, "79", 1)):   # (1 = Filter bez šifre)
        P.dodaj_razduzenje(p.id, idx, RazduzenjeIn(gb=gb, kolicina=kol), korisnik=k, db=db)
    a79, a174, ulje, filt = db.query(Izdatnica).order_by(Izdatnica.id).all()
    assert all(i.nalog_id is None for i in (a79, a174, ulje, filt))

    # tip i GB se mijenjaju dok nije poslano; GB mora postojati
    r = P.izdatnica_bez_naloga_uredi(ulje.id, IzdatnicaBezNalogaIn(tip="osnovno", gb="400"), _=k, db=db)
    assert (r["tip"], r["gb"]) == ("osnovno", "400")
    db.refresh(p)
    assert p.stavke[2]["razduzenja"][0]["gb"] == "400"
    with pytest.raises(HTTPException):
        P.izdatnica_bez_naloga_uredi(ulje.id, IzdatnicaBezNalogaIn(gb="999"), _=k, db=db)
    with pytest.raises(HTTPException):
        P.izdatnica_bez_naloga_uredi(ulje.id, IzdatnicaBezNalogaIn(tip="x"), _=k, db=db)

    # „Vrati" briše izdatnicu i razduženje — dio opet čeka
    P.izdatnica_bez_naloga_vrati(a174.id, _=k, db=db)
    db.refresh(p)
    assert [x["gb"] for x in p.stavke[0]["razduzenja"]] == ["79"] and db.get(Izdatnica, a174.id) is None

    # slanje: bez Aprossa ne ide; ništa označeno ne ide
    monkeypatch.setattr(aross, "konfigurirano", lambda db=None: False)
    with pytest.raises(HTTPException):
        P.izdatnice_bez_naloga_posalji(IzdatniceSlanjeIn(ids=[a79.id]), _=k, db=db)
    monkeypatch.setattr(aross, "konfigurirano", lambda db=None: True)
    with pytest.raises(HTTPException):
        P.izdatnice_bez_naloga_posalji(IzdatniceSlanjeIn(ids=[]), _=k, db=db)

    poslano = []
    monkeypatch.setattr(integracije, "_mjesta_troska", lambda db, osvjezi=False: [{"sifra": 79}, {"sifra": 400}])
    monkeypatch.setattr(ia, "_skladiste_roba", lambda db: 2)

    def _kreiraj(broj, datum, skl, mt, stavke, napomena, db=None):
        poslano.append({"broj": broj, "datum": datum, "mt": mt, "stavke": stavke, "napomena": napomena})
        return [{"erpBrojIzdatnice": 900 + len(poslano)}]
    monkeypatch.setattr(aross, "kreiraj_izdatnicu", _kreiraj)
    a79.kreiran = datetime(2026, 12, 16, 23, 30, tzinfo=timezone.utc)      # 17.12. po Zagrebu
    db.commit()
    # označene: Akumulator (79), Ulje (400, osnovno), Filter bez šifre; n.id nije izdatnica bez naloga
    rez = P.izdatnice_bez_naloga_posalji(IzdatniceSlanjeIn(ids=[a79.id, ulje.id, filt.id, 99999]), _=k, db=db)
    assert [(x["gb"], x["tip"], x["apross_broj"], x["stavki"]) for x in rez["poslano"]] == [
        ("79", "dijelovi", 901, 1), ("400", "osnovno", 902, 1)]
    assert rez["poslano"][0]["datum"] == "2026-12-17" and poslano[0]["datum"] == "2026-12-17"   # dan razduživanja
    assert (poslano[0]["mt"], poslano[0]["stavke"]) == (79, [{"sifraArtikla": 123, "kolicina": 1}])
    assert poslano[1]["mt"] == 400 and poslano[1]["napomena"].startswith("Osnovno sredstvo · Bez radnog naloga")
    assert len(rez["greske"]) == 1 and "šifru" in rez["greske"][0]["greska"]
    for i in (a79, ulje, filt):
        db.refresh(i)
    assert (a79.apross_broj, ulje.apross_broj, filt.apross_broj) == (901, 902, None) and "šifru" in filt.apross_greska
    bn = P.izdatnice_bez_naloga(_=k, db=db)
    assert [x["id"] for x in bn["ceka"]] == [filt.id] and {x["apross_broj"] for x in bn["poslano"]} == {901, 902}
    assert bn["os_gb"] == "400"
    # poslano se više ne može mijenjati ni vratiti, ni poslati drugi put
    with pytest.raises(HTTPException):
        P.izdatnica_bez_naloga_uredi(a79.id, IzdatnicaBezNalogaIn(tip="osnovno"), _=k, db=db)
    with pytest.raises(HTTPException):
        P.izdatnica_bez_naloga_vrati(a79.id, _=k, db=db)
    assert P.izdatnice_bez_naloga_posalji(IzdatniceSlanjeIn(ids=[a79.id]), _=k, db=db) == {"poslano": [], "greske": []}
    assert len(poslano) == 2

    # mjesto troška kojeg nema u Aprossu → greška ostaje na stavci, stavka i dalje čeka
    P.dodaj_razduzenje(p.id, 0, RazduzenjeIn(gb="174", kolicina=1), korisnik=k, db=db)
    nova = db.query(Izdatnica).order_by(Izdatnica.id.desc()).first()
    rez = P.izdatnice_bez_naloga_posalji(IzdatniceSlanjeIn(ids=[nova.id]), _=k, db=db)
    db.refresh(nova)
    assert rez["poslano"] == [] and "mjesto troška" in nova.apross_greska and nova.apross_broj is None


def test_sqlite_migracija_izdatnice_bez_naloga():
    """Stara SQLite baza (nalog_id obavezan) se prepiše; podaci ostaju, a bez naloga se može upisati."""
    from app.migrate import _sqlite_izdatnice_bez_naloga
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        for (ime,) in c.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='izdatnice' AND sql IS NOT NULL").fetchall():
            c.exec_driver_sql(f'DROP INDEX "{ime}"')
        c.exec_driver_sql("DROP TABLE izdatnice")
        c.exec_driver_sql("CREATE TABLE izdatnice (id INTEGER PRIMARY KEY, nalog_id INTEGER NOT NULL, vozilo_gb VARCHAR(40) NOT NULL, "
                          "artikl_naziv VARCHAR(200) NOT NULL, jmj VARCHAR(20), kolicina FLOAT, tip VARCHAR(20), kreirao_id INTEGER NOT NULL, "
                          "kreiran DATETIME, stari_stupac TEXT)")
        c.exec_driver_sql("CREATE INDEX ix_izdatnice_nalog_id ON izdatnice (nalog_id)")
        c.exec_driver_sql("INSERT INTO izdatnice (id, nalog_id, vozilo_gb, artikl_naziv, jmj, kolicina, tip, kreirao_id, kreiran) "
                          "VALUES (7, 3, '79', 'Stari dio', 'kom', 2, 'dijelovi', 1, '2026-12-01 10:00:00.000000')")
    _sqlite_izdatnice_bez_naloga(eng)
    _sqlite_izdatnice_bez_naloga(eng)          # drugi put ne radi ništa
    db = sessionmaker(bind=eng, autoflush=False)()
    stari = db.query(Izdatnica).one()
    assert (stari.id, stari.nalog_id, stari.vozilo_gb, stari.artikl_naziv, stari.kolicina) == (7, 3, "79", "Stari dio", 2)
    db.add(Izdatnica(nalog_id=None, vozilo_gb="79", artikl_naziv="Bez naloga", kolicina=1, kreirao_id=1))
    db.commit()
    assert db.query(Izdatnica).count() == 2
