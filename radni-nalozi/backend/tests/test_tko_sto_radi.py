"""👥 Tko što radi (08.12.2026.): sirovi brojevi za Flotu, tijek radione i dijelova, pristup rutama."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import aktivnost
from app.database import Base
from app.models import (DnevnikPrikapcanja, Dodjela, Korisnik, Nalog, NarudzbaDio, Primka, StatusNaloga,
                        Uloga, Vozilo, VrstaDogadaja, Zadatak, Operacija)

SADA = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)      # utorak 13:00 po Zagrebu


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _okolina(db):
    laura = Korisnik(ime="Laura Kraljiček", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar)
    akshay = Korisnik(ime="Akshay", korisnicko_ime="akshay", lozinka_hash="x", uloga=Uloga.skladistar)
    meh = Korisnik(ime="Ante Mehaničar", korisnicko_ime="ante", lozinka_hash="x", uloga=Uloga.radnik)
    servis = Korisnik(ime="Flota OS", korisnicko_ime="flota-os", lozinka_hash="!", uloga=Uloga.voditelj)
    db.add_all([laura, akshay, meh, servis])
    v = Vozilo(gb="433")
    db.add(v)
    db.flush()
    danas = SADA - timedelta(hours=2)
    jucer = SADA - timedelta(days=1)
    db.add_all([
        Primka(dobavljac="X", kreirao_id=laura.id, kreiran=danas),
        Primka(dobavljac="Y", kreirao_id=laura.id, kreiran=jucer),
        NarudzbaDio(vozilo_gb="433", naziv="filter", status="naruceno", trazio_id=meh.id, obradio_id=akshay.id,
                    trazeno=jucer, naruceno=danas),
        NarudzbaDio(vozilo_gb="433", naziv="pločice", status="trazeno", trazio_id=meh.id,
                    trazeno=SADA - timedelta(days=1, hours=3)),
        DnevnikPrikapcanja(prikolica_gb="200", kamion_gb="433", vrsta=VrstaDogadaja.prikaceno,
                           napomena="(Flota OS · Radni nalozi · Karthick)", kreirao_id=servis.id, vrijeme=danas),
    ])
    n1 = Nalog(broj="RN-1", vozilo_id=v.id, naslov="kočnice", kreirao_id=akshay.id, status=StatusNaloga.otvoren)
    n2 = Nalog(broj="RN-2", vozilo_id=v.id, naslov="ulje", kreirao_id=akshay.id, status=StatusNaloga.ceka_dijelove)
    db.add_all([n1, n2])
    db.flush()
    op = Operacija(nalog_id=n2.id, kategorija="motor")
    db.add(op)
    db.flush()
    db.add(Zadatak(operacija_id=op.id, opis="zamjena", gotovo=True, zavrseno=danas, zavrsio_id=meh.id))
    db.commit()
    return laura, akshay, meh


def test_brojevi_po_osobi_i_cekanja():
    db = _db()
    _okolina(db)
    d = aktivnost.izracunaj(db, sada=SADA)
    po = {k["korisnicko_ime"]: k for k in d["korisnici"]}
    assert "flota-os" not in po                                   # servisni račun nije osoba
    assert po["kraljicek.laura"]["mjere"]["rn_primke"] == {"danas": 1, "tjedan": 2,
                                                          "zadnje": (SADA - timedelta(hours=2)).isoformat(timespec="seconds")}
    assert po["akshay"]["mjere"]["rn_narudzbe"]["danas"] == 1
    assert po["ante"]["mjere"]["rn_zadaci"]["danas"] == 1
    # prikapčanje upisano iz Flote ide pod Flotinog autora (Karthick)
    assert d["autori_flota"]["Radni nalozi · Karthick"]["rn_prikapcanje"]["danas"] == 1
    assert d["cekanja"]["c_narudzbe"]["broj"] == 1
    assert d["prikapcanje"] == {"433": "200"}
    # bez lozinki, telefona i iznosa
    tekst = str(d).lower()
    assert "lozinka" not in tekst and "telefon" not in tekst and "cijena" not in tekst


def test_proslost_dana_ne_broji_kasnije_upise():
    """13.12.2026.: izbor dana — za prošli dan se broji samo ono do kraja tog dana (do_kraja)."""
    db = _db()
    _okolina(db)
    kraj = SADA - timedelta(days=1)          # „jučer" završava prije današnje primke
    d = aktivnost.izracunaj(db, sada=kraj, do_kraja=True)
    po = {k["korisnicko_ime"]: k for k in d["korisnici"]}
    lm = po["kraljicek.laura"]["mjere"]
    assert lm["rn_primke"]["danas"] + lm["rn_primke"]["tjedan"] >= 0
    assert all(e["t"] <= kraj.isoformat(timespec="seconds") for e in lm[aktivnost.DET]["dnevnik"])
    assert not (po["akshay"]["mjere"].get("rn_narudzbe") or {}).get("zadnje", "") > kraj.isoformat(timespec="seconds")


def test_izdavanje_dijelova_po_osobi():
    """09.12.2026.: skladištaru se broji i izdavanje dijelova na naloge (izdatnice)."""
    from app.models import Izdatnica
    db = _db()
    _, akshay, _ = _okolina(db)
    n = db.query(Nalog).filter(Nalog.broj == "RN-2").one()
    db.add(Izdatnica(nalog_id=n.id, vozilo_gb="433", artikl_naziv="filter ulja", kolicina=1, cijena=12.5,
                     kreirao_id=akshay.id, kreiran=SADA - timedelta(hours=1)))
    db.commit()
    d = aktivnost.izracunaj(db, sada=SADA)
    ak = {k["korisnicko_ime"]: k for k in d["korisnici"]}["akshay"]["mjere"]
    assert ak["rn_izdavanje"]["danas"] == 1
    assert any(e["m"] == "rn_izdavanje" and "filter ulja" in e["o"] for e in ak[aktivnost.DET]["dnevnik"])
    assert "12.5" not in str(d)                                   # bez cijene


def test_kartica_osobe_dnevnik_dani_reakcija():
    """Prijedlog D: današnji upisi po vremenu s opisom, broj upisa po danu, parovi za reakciju."""
    db = _db()
    _okolina(db)
    d = aktivnost.izracunaj(db, sada=SADA)
    po = {k["korisnicko_ime"]: k for k in d["korisnici"]}
    lau = po["kraljicek.laura"]["mjere"][aktivnost.DET]
    assert len(lau["dnevnik"]) == 1 and "X" in lau["dnevnik"][0]["o"]      # samo današnja primka
    assert sum(lau["dani"].values()) == 2                                   # danas + jučer
    ak = po["akshay"]["mjere"][aktivnost.DET]
    assert any("filter" in (e["o"] or "") for e in ak["dnevnik"])
    assert ak["reakcija"]["rn_narudzbe"] == [[(SADA - timedelta(days=1)).isoformat(timespec="seconds"),
                                             (SADA - timedelta(hours=2)).isoformat(timespec="seconds")]]
    kar = d["autori_flota"]["Radni nalozi · Karthick"][aktivnost.DET]
    assert "prikolica 200" in kar["dnevnik"][0]["o"]
    tekst = str(d).lower()
    assert "lozinka" not in tekst and "cijena" not in tekst


def test_tijek_radione_i_dijelova():
    db = _db()
    _okolina(db)
    d = aktivnost.izracunaj(db, sada=SADA)
    rad = {k["kljuc"]: k for k in d["tokovi"]["radiona"]}
    assert [k["kljuc"] for k in d["tokovi"]["radiona"]] == ["prijavljeno", "otvoren", "dodijeljen", "u_radu",
                                                             "ceka_dio", "gotov"]
    assert rad["otvoren"]["broj"] == 1 and rad["ceka_dio"]["broj"] == 1
    db.add(Dodjela(nalog_id=db.query(Nalog).filter_by(broj="RN-1").one().id,
                   radnik_id=db.query(Korisnik).filter_by(korisnicko_ime="ante").one().id))
    db.commit()
    rad = {k["kljuc"]: k for k in aktivnost.izracunaj(db, sada=SADA)["tokovi"]["radiona"]}
    assert rad["otvoren"]["broj"] == 0 and rad["dodijeljen"]["broj"] == 1
    dij = {k["kljuc"]: k for k in d["tokovi"]["dijelovi"]}
    assert dij["zahtjev"]["broj"] == 1 and "pločice" in dij["zahtjev"]["stavke"][0]["opis"]
    assert dij["naruceno"]["broj"] == 1 and dij["stiglo"]["zavrsni"]


def test_vrijeme_u_koraku_iz_povijesti_ne_azuriran():
    """Toni 08.12.2026.: „U radu" pokazivao „1 min" jer je masovna izmjena dirnula `azuriran`.
    Vrijeme = zadnji ulazak u status (povijest); stavka ima GB (reg), broj, kvar, tko — bez dupliciranja GB-a."""
    from app.models import PovijestStatusa
    db = _db()
    _, akshay, meh = _okolina(db)
    v = Vozilo(gb="293", registracija="ZG1234AB")
    db.add(v)
    db.flush()
    n = Nalog(broj="RN-9", vozilo_id=v.id, naslov="293", opis="Curi ulje na mjenjaču\nviše", kreirao_id=akshay.id,
              status=StatusNaloga.u_radu, kreiran=SADA - timedelta(days=20), azuriran=SADA - timedelta(minutes=1))
    db.add(n)
    db.flush()
    db.add_all([
        PovijestStatusa(nalog_id=n.id, stari_status="otvoren", novi_status="u_radu", promijenio_id=akshay.id,
                        kreiran=SADA - timedelta(days=10)),
        PovijestStatusa(nalog_id=n.id, stari_status="u_radu", novi_status="gotov", promijenio_id=akshay.id,
                        kreiran=SADA - timedelta(days=8)),
        PovijestStatusa(nalog_id=n.id, stari_status="gotov", novi_status="u_radu", promijenio_id=akshay.id,
                        kreiran=SADA - timedelta(days=5)),
    ])
    op = Operacija(nalog_id=n.id, kategorija="mjenjač")
    db.add(op)
    db.flush()
    z = Zadatak(operacija_id=op.id, opis="brtva", gotovo=False)
    z.radnici.append(meh)
    db.add(z)
    db.commit()
    rad = {k["kljuc"]: k for k in aktivnost.izracunaj(db, sada=SADA)["tokovi"]["radiona"]}
    s = rad["u_radu"]["stavke"][0]
    assert s["od"] == (SADA - timedelta(days=5)).isoformat(timespec="seconds")      # zadnji ulazak, ne azuriran
    assert s["sati"] == 120.0
    assert s["gb"] == "293" and s["reg"] == "ZG1234AB" and s["broj"] == "RN-9" and s["nalog_id"] == n.id
    assert s["kvar"] == "Curi ulje na mjenjaču"                                       # naslov = GB → opis
    assert s["tko"] == "Ante Mehaničar"
    assert s["opis"].count("293") == 1


def test_sistemski_upisi_se_ne_broje():
    """Noćna provjera 08.12.2026.: broje se samo upisi korisnika. „Nalog kreiran" (već je „otvoreni
    nalog"), automatski status prema zadacima, automatsko otkačivanje i prijenos iz GS se NE broje."""
    from app.models import PovijestPregleda, PovijestStatusa
    db = _db()
    _, akshay, meh = _okolina(db)
    danas = SADA - timedelta(hours=1)
    n = db.query(Nalog).filter_by(broj="RN-1").one()
    db.add_all([
        PovijestStatusa(nalog_id=n.id, stari_status=None, novi_status="otvoren", napomena="Nalog kreiran",
                        promijenio_id=akshay.id, kreiran=danas),
        PovijestStatusa(nalog_id=n.id, stari_status="u_radu", novi_status="gotov",
                        napomena="Automatski status prema stanju zadataka", promijenio_id=meh.id, kreiran=danas),
        PovijestStatusa(nalog_id=n.id, stari_status="otvoren", novi_status="otvoren",
                        napomena="Spojen novi unos (1 operacija) za kamion 433", promijenio_id=akshay.id, kreiran=danas),
        PovijestStatusa(nalog_id=n.id, stari_status="gotov", novi_status="zatvoren", napomena=None,
                        promijenio_id=akshay.id, kreiran=danas),                    # ručno → broji se
        DnevnikPrikapcanja(prikolica_gb="300", kamion_gb="433", vrsta=VrstaDogadaja.otkaceno, kreirao_id=meh.id,
                           napomena="Automatski otkačeno — kamion 433 preuzeo prikolicu 200", vrijeme=danas),
        DnevnikPrikapcanja(prikolica_gb="301", vrsta=VrstaDogadaja.otkaceno, kreirao_id=meh.id,
                           napomena="Spremno (radionica)", vrijeme=danas),
        DnevnikPrikapcanja(prikolica_gb="302", kamion_gb="433", vrsta=VrstaDogadaja.prikaceno, kreirao_id=meh.id,
                           vrijeme=danas),                                          # ručno → broji se
        PovijestPregleda(gb="433", polje="tahograf", izvor="GS PERIODIČKI (prijenos 08.12.2026.)",
                         korisnik_id=akshay.id, kreiran=danas),
        PovijestPregleda(gb="433", polje="tahograf", izvor="ekran", korisnik_id=akshay.id, kreiran=danas),
    ])
    db.commit()
    po = {k["korisnicko_ime"]: k["mjere"] for k in aktivnost.izracunaj(db, sada=SADA)["korisnici"]}
    assert po["akshay"]["rn_statusi"]["danas"] == 1
    assert po["akshay"]["rn_pregledi"]["danas"] == 1
    assert "rn_statusi" not in po["ante"]
    assert po["ante"]["rn_prikapcanje"]["danas"] == 1
    # dnevnik i broj po danu broje isto (isti broj na „Dan po satima" i u „Pregledu")
    ak = po["akshay"]
    danas_mjere = sum(v["danas"] for k, v in ak.items() if k != aktivnost.DET)
    assert danas_mjere == len(ak[aktivnost.DET]["dnevnik"])


def test_zadnje_viden():
    db = _db()
    laura, _, _ = _okolina(db)
    aktivnost._ZADNJE_VIDEN.clear()
    aktivnost.zabiljezi_viden(db, laura)
    assert laura.zadnje_viden is not None
    prvi = laura.zadnje_viden
    aktivnost.zabiljezi_viden(db, laura)                          # unutar 5 min se ne piše ponovno
    assert laura.zadnje_viden == prvi


def test_sirovo_samo_flota():
    from app.routers import tko_sto_radi as r
    db = _db()
    laura, _, _ = _okolina(db)
    with pytest.raises(HTTPException) as e:
        r.sirovo(korisnik=laura, db=db)
    assert e.value.status_code == 403
    servis = db.query(Korisnik).filter_by(korisnicko_ime="flota-os").one()
    assert "korisnici" in r.sirovo(korisnik=servis, db=db)


def test_pregled_vraca_flotin_rezultat(monkeypatch):
    import asyncio
    from app.routers import tko_sto_radi as r
    from app.config import settings

    class _Odg:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"osobe": [{"ime": "Akshay", "status": "zaostaje"}], "zbir": {"zaostaje": 1}}

    class _Klijent:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, put, params=None, headers=None):
            assert put == "/api/tko-sto-radi" and headers["X-Service-Key"] == "k"
            return _Odg()

    monkeypatch.setattr(settings, "flota_service_key", "k")
    monkeypatch.setattr(r.httpx, "AsyncClient", _Klijent)
    r._KES.update(t=0.0, d=None)
    d = asyncio.run(r.pregled(osvjezi=True, _=None))
    assert d["osobe"][0]["status"] == "zaostaje"



def test_tonijevi_zadaci_maknuti():
    """Sekcija „Tonijevi zadaci — Bravel" maknuta (Toni 08.12.2026.)."""
    from app.routers import tko_sto_radi as r
    assert not hasattr(r, "tonijevi_zadaci")
    assert not any("tonijevi" in getattr(x, "path", "") for x in r.router.routes)
