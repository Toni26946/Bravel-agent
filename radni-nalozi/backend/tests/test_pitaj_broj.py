"""📱 Pitaj vozača za broj (Toni 16.12.2026.): kartica na Prikapčanju — Karthick upiše broj na kojem
vozač ima WhatsApp, broj ide u Flotin Imenik (vozači). Vozaču se iz sustava ne šalje ništa."""
import asyncio
import os
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from app import flota, pitaj_broj  # noqa: E402
from app.database import Base  # noqa: E402
from app.models import Korisnik, Uloga  # noqa: E402
from app.routers import vozila  # noqa: E402

KARTHICK = Korisnik(ime="Karthik Raju", korisnicko_ime="karthik", lozinka_hash="x", uloga=Uloga.skladistar)
BROJ = "+385911234567"


@pytest.fixture()
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


def _brojevi(db):
    """Otvorena pitanja za broj vozača (bez pitanja „tko vozi kamion")."""
    return [p for p in vozila.pitaj_broj_popis(_=KARTHICK, db=db)["pitanja"] if p.get("vrsta") != "vozac"]


def _tko_vozi(db):
    return [p for p in vozila.pitaj_broj_popis(_=KARTHICK, db=db)["pitanja"] if p.get("vrsta") == "vozac"]


def _vozaci(monkeypatch, popis=("Horvat Ivan", "Kovač Marko")):
    async def izbor():
        return None if popis is None else [{"ime": i, "kamioni": []} for i in popis]

    async def ne_smije(*a, **k):
        raise AssertionError("odgovor na pitanje ne smije mijenjati zaduženje ni imenik")
    monkeypatch.setattr(flota, "vozaci_izbor", izbor)
    monkeypatch.setattr(flota, "spremi_zaduzenje", ne_smije)
    monkeypatch.setattr(flota, "upisi_broj_vozaca", ne_smije)
    monkeypatch.setitem(flota._zaduzenja_kes, "podaci", None)


def _flota(monkeypatch, kod, tijelo=None):
    pozivi = []

    async def upisi(gb, broj, autor):
        pozivi.append((gb, broj, autor))
        return kod, tijelo or {}
    monkeypatch.setattr(flota, "upisi_broj_vozaca", upisi)
    return pozivi


def test_normalizacija_broja():
    n = pitaj_broj.normaliziraj_broj
    assert n("091 123 4567") == BROJ
    assert n("091/123-4567") == BROJ
    assert n("+385 91 123 4567") == BROJ
    assert n("00385 91 1234567") == BROJ
    assert n("+49 151 23456789") == "+4915123456789"
    for krivo in ("", None, "abc", "12345", "911234567", "091 12", "+0911234567", "+385 91 123 4567 8901 234"):
        assert n(krivo) is None


def test_kartica_pita_za_kamion_372_i_nestaje_nakon_upisa(db, monkeypatch):
    pozivi = _flota(monkeypatch, 200, {"ok": True, "ime": "Kuten Miroslav"})
    assert _brojevi(db) == [{"gb": "372", "vozac": "Kuten Miroslav"}]

    ish = asyncio.run(vozila.pitaj_broj_upis(vozila.PitajBrojUnos(kamion_gb="372", broj="091 123 4567"),
                                             korisnik=KARTHICK, db=db))
    assert ish == {"ok": True, "flota": True}
    assert pozivi == [("372", BROJ, "Radni nalozi · Karthik Raju")]
    assert _brojevi(db) == []

    s = vozila.pitaj_broj_stanje(_=KARTHICK, db=db)["pitanja"][0]
    assert s["status"] == "upisano" and s["broj_kraj"] == "567" and s["upisao"] == "Karthik Raju"
    # nakon potvrde Flote cijeli broj u RN-u više ne postoji
    assert BROJ not in (db.get(pitaj_broj.Postavka, pitaj_broj.KLJUC).vrijednost or "")
    with pytest.raises(HTTPException) as e:     # drugi upis istog pitanja
        asyncio.run(vozila.pitaj_broj_upis(vozila.PitajBrojUnos(kamion_gb="372", broj=BROJ), korisnik=KARTHICK, db=db))
    assert e.value.status_code == 404


def test_krivi_broj_se_ne_sprema_ni_ne_salje(db, monkeypatch):
    pozivi = _flota(monkeypatch, 200)
    for krivo in ("", "12345", "broj nemam"):
        with pytest.raises(HTTPException) as e:
            asyncio.run(vozila.pitaj_broj_upis(vozila.PitajBrojUnos(kamion_gb="372", broj=krivo), korisnik=KARTHICK, db=db))
        assert e.value.status_code == 400
    assert pozivi == [] and len(_brojevi(db)) == 1
    # Flota odbije broj (400) → poruka, pitanje ostaje otvoreno
    _flota(monkeypatch, 400)
    with pytest.raises(HTTPException) as e:
        asyncio.run(vozila.pitaj_broj_upis(vozila.PitajBrojUnos(kamion_gb="372", broj=BROJ), korisnik=KARTHICK, db=db))
    assert e.value.status_code == 400 and len(_brojevi(db)) == 1


@pytest.mark.parametrize("kod", [503, 404, 500])
def test_flota_ne_odgovara_broj_ceka_i_petlja_ga_posalje(db, monkeypatch, kod):
    _flota(monkeypatch, kod)
    ish = asyncio.run(vozila.pitaj_broj_upis(vozila.PitajBrojUnos(kamion_gb="0372", broj=BROJ), korisnik=KARTHICK, db=db))
    assert ish == {"ok": True, "flota": False}                    # Karthick ne mora ponovno pitati vozača
    assert _brojevi(db) == []
    assert vozila.pitaj_broj_stanje(_=KARTHICK, db=db)["pitanja"][0]["status"] == "ceka_flotu"

    assert asyncio.run(pitaj_broj.ponovi(db)) == 0                # Flota i dalje ne odgovara
    pozivi = _flota(monkeypatch, 200, {"ime": "Kuten Miroslav"})
    assert asyncio.run(pitaj_broj.ponovi(db)) == 1
    assert pozivi == [("372", BROJ, "Radni nalozi · Karthik Raju")]
    s = vozila.pitaj_broj_stanje(_=KARTHICK, db=db)["pitanja"][0]
    assert s["status"] == "upisano" and s["broj_kraj"] == "567"
    assert asyncio.run(pitaj_broj.ponovi(db)) == 0                # ne šalje se dvaput


def test_poziv_flote_i_bez_poruka_vozacu(monkeypatch):
    pozivi = []

    class Odg:
        status_code = 200

        def json(self):
            return {"ok": True, "ime": "Kuten Miroslav"}

    async def zahtjev(metoda, put, **kw):
        pozivi.append((metoda, put, kw.get("json")))
        return Odg()
    monkeypatch.setattr(flota, "_flota_zahtjev", zahtjev)
    assert asyncio.run(flota.upisi_broj_vozaca("372", BROJ, "Radni nalozi · K")) == (200, {"ok": True, "ime": "Kuten Miroslav"})
    assert pozivi == [("POST", "/api/imenik/vozac-broj", {"kamion_gb": "372", "broj": BROJ, "autor": "Radni nalozi · K"})]

    async def pada(*a, **k):
        raise RuntimeError("mreža")
    monkeypatch.setattr(flota, "_flota_zahtjev", pada)
    assert asyncio.run(flota.upisi_broj_vozaca("372", BROJ, "x")) == (503, {})
    # modul ne zna slati poruke (WhatsApp / push) — samo upis u imenik
    izvor = (BACKEND / "app" / "pitaj_broj.py").read_text(encoding="utf-8")
    for zabranjeno in ("import whatsapp", "whatsapp.", "posalji", "push."):
        assert zabranjeno not in izvor


def test_demo_nema_kartice(db, monkeypatch):
    monkeypatch.setattr(pitaj_broj.settings, "demo", True)
    assert vozila.pitaj_broj_popis(_=KARTHICK, db=db) == {"pitanja": []}


# --- 🚚 Tko vozi kamion (17.12.2026.) ---

def _odgovori(db, **kw):
    return asyncio.run(vozila.pitaj_vozaca_odgovor(vozila.PitajVozacaUnos(kamion_gb="411", **kw), korisnik=KARTHICK, db=db))


def test_tko_vozi_411_pitanje_je_prvo_i_tekst_je_na_oba_jezika(db, monkeypatch):
    _vozaci(monkeypatch)
    pitanja = vozila.pitaj_broj_popis(_=KARTHICK, db=db)["pitanja"]
    assert [(p["gb"], p.get("vrsta")) for p in pitanja] == [("411", "vozac"), ("372", None)]   # jedno po jedno, ovo prvo
    assert pitanja[0]["tekst"]["hr"] == ("GB 411 se vozi gotovo svaki radni dan (27 dana od kraja listopada), a u "
                                         "zaduženjima nema upisanog vozača. Tko vozi GB 411?")
    assert "Who drives GB 411?" in pitanja[0]["tekst"]["en"]


def test_tko_vozi_odgovor_s_popisa_se_samo_zapise_i_pitanje_nestaje(db, monkeypatch):
    _vozaci(monkeypatch)
    assert _odgovori(db, vozac="  kovač   marko ") == {"ok": True}      # ime kako ga vodi popis
    assert _tko_vozi(db) == [] and len(_brojevi(db)) == 1               # pitanje za broj (372) ostaje
    s411 = next(x for x in vozila.pitaj_broj_stanje(_=KARTHICK, db=db)["pitanja"] if x["gb"] == "411")
    assert (s411["vrsta"], s411["status"], s411["odgovor"], s411["upisao"]) == ("vozac", "odgovoreno", "Kovač Marko", "Karthik Raju")
    with pytest.raises(HTTPException) as e:                             # isto pitanje nikad drugi put
        _odgovori(db, vozac="Horvat Ivan")
    assert e.value.status_code == 404


def test_tko_vozi_ne_znam(db, monkeypatch):
    _vozaci(monkeypatch, popis=None)                                    # „Ne znam" ne treba popis iz Flote
    assert _odgovori(db, ne_znam=True) == {"ok": True}
    s411 = next(x for x in vozila.pitaj_broj_stanje(_=KARTHICK, db=db)["pitanja"] if x["gb"] == "411")
    assert s411["status"] == "ne_zna" and s411["odgovor"] is None
    assert _tko_vozi(db) == []


def test_tko_vozi_ime_mora_biti_s_popisa(db, monkeypatch):
    _vozaci(monkeypatch)
    for krivo in (None, "", "   ", "Netko Nepoznat"):
        with pytest.raises(HTTPException) as e:
            _odgovori(db, vozac=krivo)
        assert e.value.status_code == 400
    _vozaci(monkeypatch, popis=None)                                    # Flota ne odgovara
    with pytest.raises(HTTPException) as e:
        _odgovori(db, vozac="Kovač Marko")
    assert e.value.status_code == 503
    assert len(_tko_vozi(db)) == 1                                      # pitanje i dalje čeka


def test_tko_vozi_nestaje_kad_kamion_dobije_vozaca(db, monkeypatch):
    _vozaci(monkeypatch)
    monkeypatch.setitem(flota._zaduzenja_kes, "podaci", {"411": {"vozac": None}, "372": {"vozac": None}})
    assert len(_tko_vozi(db)) == 1
    monkeypatch.setitem(flota._zaduzenja_kes, "podaci", {"411": {"vozac": "Horvat Ivan"}})
    assert _tko_vozi(db) == []


def test_tko_vozi_se_doda_i_kad_je_popis_vec_spremljen(db, monkeypatch):
    _vozaci(monkeypatch)
    pitaj_broj.spremi(db, [{"gb": "372", "vozac": "Kuten Miroslav", "status": "upisano", "broj_kraj": "567"}])
    assert [p["gb"] for p in vozila.pitaj_broj_popis(_=KARTHICK, db=db)["pitanja"]] == ["411"]
    assert _odgovori(db, ne_znam=True) == {"ok": True}
    assert vozila.pitaj_broj_popis(_=KARTHICK, db=db) == {"pitanja": []}     # ne vraća se nakon odgovora
