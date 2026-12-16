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
    # oblik kao flota-os app/provjera_zaduzenja.py → {datum, ukupno, stavke: [...]}
    p = flota.normaliziraj_provjeru({"datum": "2026-12-16", "ukupno": 3, "stavke": [
        {"gb": "0430", "vrsta": "nema_zaduzenja", "zaduzen": None,
         "mobilisis": {"ime": "Elvir Thaqi", "datum": "2026-12-15", "km": 477},
         "zadnja_voznja": {"datum": "2026-12-15", "km": 477}, "isti_vozac_na": [],
         "uzmi_vozac": "Thaqi Elvir", "potpis": "nema_zaduzenja||Elvir Thaqi",
         "napomena": " Elvir je na 222 ", "tekst": "GB 430 — …"},
        {"gb": "372", "vrsta": "isti_na_vise", "zaduzen": {"ime": "Kuten Miroslav", "od": "2026-12-08"},
         "mobilisis": None, "isti_vozac_na": ["375"], "potpis": "isti_na_vise|Kuten Miroslav|"},
        {"vrsta": "razlicito"},          # bez GB-a — preskače se
        "x",
    ]})
    assert [x["gb"] for x in p] == ["430", "372"]
    assert p[0]["mobilisis"] == {"ime": "Elvir Thaqi", "datum": "2026-12-15", "km": 477}
    assert p[0]["zaduzen"] is None and p[0]["napomena"] == "Elvir je na 222"
    assert p[0]["uzmi_vozac"] == "Thaqi Elvir" and p[0]["potpis"] == "nema_zaduzenja||Elvir Thaqi"
    assert p[0]["zadnja_voznja"] == {"datum": "2026-12-15", "km": 477}
    assert p[1]["zaduzen"] == {"ime": "Kuten Miroslav", "od": "2026-12-08"} and p[1]["mobilisis"] is None
    assert p[1]["isti_vozac_na"] == ["375"] and p[1]["uzmi_vozac"] is None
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


def test_ishod_ide_u_flotu_s_potpisom_i_autorom(monkeypatch):
    poslano = []

    async def ishod(gb, ish, potpis, autor):
        poslano.append((gb, ish, potpis, autor))
        return 200
    monkeypatch.setattr(flota, "provjeri_zaduzenja_ishod", ishod)
    r = asyncio.run(vozila.provjeri_zaduzenja_ishod(
        vozila.ProvjeraIshodUnos(kamion_gb=" 430 ", potpis="razlicito|A|B"), korisnik=KARTHICK))
    assert r == {"ok": True} and poslano == [("430", "ostavio", "razlicito|A|B", "Karthik Raju")]
    asyncio.run(vozila.provjeri_zaduzenja_ishod(
        vozila.ProvjeraIshodUnos(kamion_gb="430", ishod="prikazano"), korisnik=KARTHICK))
    assert poslano[-1][1] == "prikazano"
    for krivo in (vozila.ProvjeraIshodUnos(kamion_gb=" "), vozila.ProvjeraIshodUnos(kamion_gb="1", ishod="obrisi")):
        with pytest.raises(HTTPException) as e:
            asyncio.run(vozila.provjeri_zaduzenja_ishod(krivo, korisnik=KARTHICK))
        assert e.value.status_code == 400

    async def pada(*a):
        return 503
    monkeypatch.setattr(flota, "provjeri_zaduzenja_ishod", pada)
    with pytest.raises(HTTPException) as e:
        asyncio.run(vozila.provjeri_zaduzenja_ishod(vozila.ProvjeraIshodUnos(kamion_gb="430"), korisnik=KARTHICK))
    assert e.value.status_code == 503


def test_ishod_ostavio_ide_na_ostavi_ostalo_na_ishod(monkeypatch):
    pozivi = []

    class R:
        status_code = 200

    async def zahtjev(metoda, put, **kw):
        pozivi.append((put, kw["json"]))
        return R()
    monkeypatch.setattr(flota, "_flota_zahtjev", zahtjev)
    asyncio.run(flota.provjeri_zaduzenja_ishod("430", "ostavio", "p", "Karthik Raju"))
    asyncio.run(flota.provjeri_zaduzenja_ishod("430", "uzeo", "p", "Karthik Raju"))
    assert pozivi[0][0].endswith("/provjeri-zaduzenja/ostavi") and pozivi[1][0].endswith("/provjeri-zaduzenja/ishod")
    assert pozivi[0][1] == {"kamion_gb": "430", "ishod": "ostavio", "potpis": "p", "autor": "Karthik Raju"}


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
