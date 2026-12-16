"""🔎 Provjeri zaduženja (Karthick, Toni 16.12.2026.): RN prikazuje Flotin popis kamiona gdje se
zaduženje ne slaže s Mobilisisom; spremanje ide kroz isto zaduženje kao ručni izbor vozača
(uz `razrijesi`), „Ostavi kako je” ide Floti. Ništa se ne radi bez Flote."""
import asyncio
import os
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from app import flota  # noqa: E402
from app.models import Korisnik, Uloga  # noqa: E402
from app.routers import vozila  # noqa: E402

KARTHICK = Korisnik(ime="Karthik Raju", korisnicko_ime="karthik", lozinka_hash="x", uloga=Uloga.skladistar)


def test_normalizacija_popisa():
    p = flota.normaliziraj_provjeru({"kamioni": [
        {"gb": "0430", "vrsta": "nema_vozaca", "zaduzen": None,
         "mobilisis": {"ime": "Elvir Thaqi", "datum": "2026-12-15", "km": 477},
         "napomena": " Elvir je na 222 ", "tekst": "GB 430 – …"},
        {"gb": "372", "vrsta": "razlicito", "zaduzen": "Kuten Miroslav", "mobilisis": {"ime": ""}},
        {"vrsta": "razlicito"},          # bez GB-a — preskače se
        "x",
    ]})
    assert [x["gb"] for x in p] == ["430", "372"]
    assert p[0]["mobilisis"] == {"ime": "Elvir Thaqi", "datum": "2026-12-15", "km": 477}
    assert p[0]["zaduzen"] is None and p[0]["napomena"] == "Elvir je na 222"
    assert p[1]["zaduzen"] == {"ime": "Kuten Miroslav"} and p[1]["mobilisis"] is None
    assert flota.normaliziraj_provjeru([{"kamion_gb": "5"}])[0]["gb"] == "5"
    assert flota.normaliziraj_provjeru(None) == []


def test_ruta_vraca_popis_i_503_bez_flote(monkeypatch):
    async def ima():
        return [{"gb": "430"}]

    async def nema():
        return None
    monkeypatch.setattr(flota, "provjeri_zaduzenja", ima)
    assert asyncio.run(vozila.provjeri_zaduzenja(_=KARTHICK)) == {"kamioni": [{"gb": "430"}]}
    monkeypatch.setattr(flota, "provjeri_zaduzenja", nema)
    with pytest.raises(HTTPException) as e:
        asyncio.run(vozila.provjeri_zaduzenja(_=KARTHICK))
    assert e.value.status_code == 503


def test_ostavi_kako_je(monkeypatch):
    poslano = []

    async def ostavi(gb):
        poslano.append(gb)
        return 200
    monkeypatch.setattr(flota, "provjeri_zaduzenja_ostavi", ostavi)
    r = asyncio.run(vozila.provjeri_zaduzenja_ostavi(vozila.ProvjeraOstaviUnos(kamion_gb=" 430 "), _=KARTHICK))
    assert r == {"ok": True} and poslano == ["430"]
    with pytest.raises(HTTPException) as e:
        asyncio.run(vozila.provjeri_zaduzenja_ostavi(vozila.ProvjeraOstaviUnos(kamion_gb=" "), _=KARTHICK))
    assert e.value.status_code == 400

    async def pada(gb):
        return 503
    monkeypatch.setattr(flota, "provjeri_zaduzenja_ostavi", pada)
    with pytest.raises(HTTPException) as e:
        asyncio.run(vozila.provjeri_zaduzenja_ostavi(vozila.ProvjeraOstaviUnos(kamion_gb="430"), _=KARTHICK))
    assert e.value.status_code == 503


def test_spremanje_s_kartice_salje_razrijesi(monkeypatch):
    poslano = []

    async def spremi(podaci):
        poslano.append(podaci)
        return 200, {"ok": True}
    monkeypatch.setattr(flota, "spremi_zaduzenje", spremi)
    asyncio.run(vozila.vozac_kamiona(vozila.VozacKamionaUnos(
        kamion_gb="430", vozac="Thaqi Elvir", razrijesi=True), korisnik=KARTHICK))
    asyncio.run(vozila.vozac_kamiona(vozila.VozacKamionaUnos(kamion_gb="372", vozac="Kuten Miroslav"),
                                     korisnik=KARTHICK))
    assert poslano[0]["razrijesi"] is True and poslano[0]["autor"] == "Radni nalozi · Karthik Raju"
    assert poslano[0]["vozac"] == "Thaqi Elvir" and poslano[0]["vrsta"] == "stalno"
    assert "razrijesi" not in poslano[1]          # ručni ✎ izbor ostaje kakav je bio


def test_sukob_409_ide_natrag_kartici(monkeypatch):
    async def sukob(podaci):
        return 409, {"detail": {"poruka": "već vozi", "sukobi": [{"kamion_gb": "222", "vozac": "Thaqi Elvir"}]}}
    monkeypatch.setattr(flota, "spremi_zaduzenje", sukob)
    with pytest.raises(HTTPException) as e:
        asyncio.run(vozila.vozac_kamiona(vozila.VozacKamionaUnos(
            kamion_gb="430", vozac="Thaqi Elvir", razrijesi=True), korisnik=KARTHICK))
    assert e.value.status_code == 409 and e.value.detail["sukobi"][0]["kamion_gb"] == "222"
