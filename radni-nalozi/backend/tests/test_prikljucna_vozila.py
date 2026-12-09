"""Priključna vozila — gdje je što (Toni 25.11.2026.): jedno stanje po prikolici/šlepi,
bez osobnih auta i RADIONE."""
import asyncio
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (DnevnikPrikapcanja, Korisnik, Nalog, RegistarVozila, StatusNaloga,
                        StatusVozila, Uloga, Vozilo, VrstaDogadaja)
from app.routers import vozila as v


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_stanja_prikljucnih(monkeypatch):
    async def bez_flote():
        return None
    monkeypatch.setattr(v.flota, "vozila_flota", bez_flote)
    db = _session()
    k = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(k); db.flush()
    P = dict(kategorija="prikolica", status=StatusVozila.aktivno)
    db.add_all([
        RegistarVozila(gb="10", vrsta="ŠLEPA", **P),                                    # u radioni
        RegistarVozila(gb="11", vrsta="PRIKOLICA", **P),                                # prikačena
        RegistarVozila(gb="12", vrsta="ŠLEPA", kategorija="prikolica", status=StatusVozila.pokvareno),
        RegistarVozila(gb="13", vrsta="ŠLEPA", kategorija="prikolica", status=StatusVozila.spremno,
                       lokacija="Apital", spreman_od=date(2026, 11, 17)),
        RegistarVozila(gb="14", vrsta="ŠLEPA", **P),                                    # za upisati
        RegistarVozila(gb="15", vrsta="PRIKOLICA", kategorija="prikolica", status=StatusVozila.nezaduzeno),
        RegistarVozila(gb="16", vrsta="ŠLEPA", **P),                                    # nepoznato
        RegistarVozila(gb="17", vrsta="ŠLEPA", kategorija="ostalo", status=StatusVozila.aktivno),  # šlepa iz 'ostalo'
        RegistarVozila(gb="1140", vrsta="AUTO", kategorija="auto", status=StatusVozila.aktivno),
        RegistarVozila(gb="400", vrsta="RADIONA", kategorija="ostalo", status=StatusVozila.aktivno),
        RegistarVozila(gb="18", vrsta="ŠLEPA", kategorija="prikolica", status=StatusVozila.prodano),
        RegistarVozila(gb="45", vrsta="DIZALICA", kategorija="kamion", registracija="ZG7669HE"),
    ])
    v10, v14 = Vozilo(gb="10"), Vozilo(gb="14")
    db.add_all([v10, v14]); db.flush()
    db.add(Nalog(broj="RN-10", vozilo_id=v10.id, naslov="x", kreirao_id=k.id, status=StatusNaloga.u_radu))
    db.add(Nalog(broj="RN-14", vozilo_id=v14.id, naslov="x", kreirao_id=k.id, status=StatusNaloga.gotov))
    sad = datetime.now(timezone.utc)
    db.add(DnevnikPrikapcanja(prikolica_gb="11", kamion_gb="45", vozac="Ivo",
                              vrsta=VrstaDogadaja.prikaceno, kreirao_id=k.id, vrijeme=sad))
    db.add(DnevnikPrikapcanja(prikolica_gb="17", vrsta=VrstaDogadaja.otkaceno, lokacija="Parking 2",
                              kreirao_id=k.id, vrijeme=sad - timedelta(days=2)))
    db.commit()

    d = asyncio.run(v.prikljucna_vozila(korisnik=k, db=db))
    st = {x["gb"]: x for x in d["stavke"]}
    assert set(st) == {"10", "11", "12", "13", "14", "15", "16", "17"}, "bez auta, radione, prodanih, kamiona"
    assert st["10"]["stanje"] == "radiona" and st["10"]["broj"] == "RN-10"
    assert st["11"]["stanje"] == "prikacena" and st["11"]["kamion_gb"] == "45" and st["11"]["kamion_reg"] == "ZG7669HE"
    assert st["12"]["stanje"] == "pokvarena"
    assert st["13"]["stanje"] == "spremna" and st["13"]["lokacija"] == "Apital"
    assert st["14"]["stanje"] == "za_upisati"
    assert st["15"]["stanje"] == "slobodna"
    assert st["16"]["stanje"] == "nepoznato"
    assert st["17"]["stanje"] == "slobodna" and st["17"]["lokacija"] == "Parking 2"
    assert d["brojevi"]["nepoznato"] == 1 and d["ukupno"] == 8
    assert [x["stanje"] for x in d["stavke"]][0] == "radiona", "poredano po stanju"

    # „Nije spremna" (26.11.2026.): nalog gotov, ali upisan parking NAKON naloga →
    # Slobodna s tim parkingom, NE opet „Za upisati".
    r14 = db.get(RegistarVozila, "14")
    r14.status, r14.lokacija = StatusVozila.nezaduzeno, "Apital"
    db.add(DnevnikPrikapcanja(prikolica_gb="14", vrsta=VrstaDogadaja.otkaceno, lokacija="Apital",
                              kreirao_id=k.id, vrijeme=datetime.now(timezone.utc) + timedelta(seconds=1)))
    db.commit()
    st = {x["gb"]: x for x in asyncio.run(v.prikljucna_vozila(korisnik=k, db=db))["stavke"]}
    assert st["14"]["stanje"] == "slobodna" and st["14"]["lokacija"] == "Apital"


def test_u_najmu_nije_nepoznato_ni_za_upisati(monkeypatch):
    """Toni 08.12.2026.: GB 114 (u najmu) tražio se u „Ne zna se gdje je". Vozila u najmu
    idu u zasebnu grupu „U najmu" — ni nepoznato ni za upisati ni slobodna; otvoren nalog
    i dalje ima prednost; prodano se ne prikazuje."""
    async def bez_flote():
        return None
    monkeypatch.setattr(v.flota, "vozila_flota", bez_flote)
    db = _session()
    k = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(k); db.flush()
    N = dict(kategorija="prikolica", status=StatusVozila.u_najmu, rucno=True)
    db.add_all([
        RegistarVozila(gb="114", vrsta="ŠLEPA", registracija="ZG5544FI", **N),   # bez ičega → u najmu
        RegistarVozila(gb="79", vrsta="PRIKOLICA", **N),                          # prikačena na kamion u najmu
        RegistarVozila(gb="94", vrsta="PRIKOLICA", **N),                          # otkačena (dnevnik)
        RegistarVozila(gb="201", vrsta="ŠLEPA", **N),                             # nalog gotov → ne za upisati
        RegistarVozila(gb="202", vrsta="ŠLEPA", **N),                             # otvoren nalog → radiona
        RegistarVozila(gb="203", vrsta="ŠLEPA", kategorija="prikolica", status=StatusVozila.prodano),
        RegistarVozila(gb="45", vrsta="DIZALICA", kategorija="kamion", registracija="ZG7669HE",
                       status=StatusVozila.u_najmu),
    ])
    v201, v202 = Vozilo(gb="201"), Vozilo(gb="202")
    db.add_all([v201, v202]); db.flush()
    db.add(Nalog(broj="RN-201", vozilo_id=v201.id, naslov="x", kreirao_id=k.id, status=StatusNaloga.gotov))
    db.add(Nalog(broj="RN-202", vozilo_id=v202.id, naslov="x", kreirao_id=k.id, status=StatusNaloga.u_radu))
    sad = datetime.now(timezone.utc)
    db.add(DnevnikPrikapcanja(prikolica_gb="79", kamion_gb="45", vozac="u najmu",
                              vrsta=VrstaDogadaja.prikaceno, kreirao_id=k.id, vrijeme=sad))
    db.add(DnevnikPrikapcanja(prikolica_gb="94", vrsta=VrstaDogadaja.otkaceno, lokacija="RADIONA",
                              kreirao_id=k.id, vrijeme=sad))
    db.commit()

    d = asyncio.run(v.prikljucna_vozila(korisnik=k, db=db))
    st = {x["gb"]: x for x in d["stavke"]}
    assert "203" not in st and "45" not in st
    for gb in ("114", "79", "94", "201"):
        assert st[gb]["stanje"] == "u_najmu", gb
    assert st["79"]["kamion_gb"] == "45" and st["79"]["kamion_reg"] == "ZG7669HE"
    assert st["202"]["stanje"] == "radiona"
    assert d["brojevi"]["u_najmu"] == 4
    assert d["brojevi"]["nepoznato"] == 0 and d["brojevi"]["za_upisati"] == 0
    assert d["stavke"][-1]["stanje"] == "u_najmu", "u najmu na kraju popisa"
    assert all(r.gb != "201" for r in v._prikolice_za_upisati(db))


def test_dodaj_parking_bez_duplikata_po_velikim_slovima():
    """Novi parking iz odabira (26.11.2026.): „bad  soden" = „Bad Soden", bez duplikata."""
    from app.schemas import ParkingCreate
    db = _session()
    k = Korisnik(ime="Posl", korisnicko_ime="posl", lozinka_hash="x", uloga=Uloga.poslovodja)
    db.add(k); db.commit()
    p1 = v.dodaj_parking(ParkingCreate(naziv="  Bad   Soden "), k, db)
    p2 = v.dodaj_parking(ParkingCreate(naziv="bad soden"), k, db)
    assert p1.naziv == "Bad Soden" and p1.id == p2.id
    assert [p.naziv for p in v.parkinzi(k, db)] == ["Bad Soden"]


def test_odjava_iz_pregleda_i_vracanje():
    """Pregledi vozila → „Odjavljeno" (26.11.2026.): nestaje iz pregleda, vidi se pod
    odjavljenima, Mobilisis ga ne vraća (ručno); „Vrati u flotu" ga vraća."""
    from app.schemas import OdjavaUpdate
    db = _session()
    k = Korisnik(ime="Vod", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(k)
    db.add(RegistarVozila(gb="286", vrsta="ŠLEPA", kategorija="prikolica", status=StatusVozila.aktivno))
    db.commit()
    assert [r.gb for r in v.pregledi(False, k, db)] == ["286"]
    r = v.pregledi_odjava("286", OdjavaUpdate(odjavljeno=True), k, db)
    assert r.status == StatusVozila.prodano and r.napomena.startswith("Odjavljeno")
    assert v.pregledi(False, k, db) == [] and [x.gb for x in v.pregledi(True, k, db)] == ["286"]
    assert db.get(RegistarVozila, "286").rucno is True
    r = v.pregledi_odjava("286", OdjavaUpdate(odjavljeno=False), k, db)
    assert r.status == StatusVozila.aktivno and r.napomena is None
    assert [x.gb for x in v.pregledi(False, k, db)] == ["286"]
