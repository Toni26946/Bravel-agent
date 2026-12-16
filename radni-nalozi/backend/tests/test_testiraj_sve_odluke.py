"""Odluke nakon „Testiraj sve" (16.12.2026.): skladištar smije ČITATI popis vozila (Prikapčanje →
Nova promjena), „IQ Card" (ukinuta 09.12.) više nije u novom zaduženju, izbornik odsutnosti na
Tekućim radovima otvaraju samo voditelj i poslovođa."""
import inspect
import os
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from app.models import Korisnik, Uloga  # noqa: E402
from app.routers import vozila, zaduzenja  # noqa: E402

FRONT = BACKEND.parent / "frontend" / "src"


def _pristup(funkcija):
    return inspect.signature(funkcija).parameters["korisnik"].default.dependency


def _k(uloga):
    return Korisnik(ime="x", korisnicko_ime="x", lozinka_hash="x", uloga=uloga, aktivan=True)


def test_skladistar_cita_popis_vozila_ali_ga_ne_mijenja():
    citanje = _pristup(vozila.registar)
    for u in (Uloga.voditelj, Uloga.poslovodja, Uloga.skladistar):
        assert citanje(korisnik=_k(u)).uloga == u
    for u in (Uloga.radnik, Uloga.vozac):
        with pytest.raises(HTTPException) as e:
            citanje(korisnik=_k(u))
        assert e.value.status_code == 403
    for mijenja in (vozila.registar_status, vozila.registar_podaci):
        with pytest.raises(HTTPException) as e:
            _pristup(mijenja)(korisnik=_k(Uloga.skladistar))
        assert e.value.status_code == 403


def test_iq_card_nije_u_novom_zaduzenju():
    nazivi = [s["oprema"] for s in zaduzenja._predlozak_stavke()]
    assert not any("iq" in n.lower() for n in nazivi)
    assert "CMR prazni" in nazivi and "Petrol na registraciju" in nazivi
    brojevi = [s["br"] for s in zaduzenja._predlozak_stavke()]
    assert len(brojevi) == len(set(brojevi))          # redni brojevi ostalih stavki se ne mijenjaju


def test_izbornik_odsutnosti_samo_voditelj_i_poslovodja():
    s = (FRONT / "pages" / "Nadzor.jsx").read_text(encoding="utf-8")
    assert "['voditelj', 'poslovodja'].includes(korisnik?.uloga)" in s
    assert "smije={smijeOdsutnost}" in s and "{smije && otvoren && (" in s


def test_zaduzenje_se_upisuje_po_gb_u():
    """Vozilo = GB (Toni 17.11. i 16.12.2026.): obrazac zaduženja traži GB, registracija dolazi iz popisa vozila."""
    obrazac = (FRONT / "pages" / "ZaduzenjeDetalj.jsx").read_text(encoding="utf-8")
    assert obrazac.count("<GbPolje ") == 2 and "kamion_gb: v.gb" in obrazac and "prikolica_gb: v.gb" in obrazac
    assert "zad.kamionReg" not in obrazac and "zad.prikolicaReg" not in obrazac
    popis = (FRONT / "pages" / "Zaduzenja.jsx").read_text(encoding="utf-8")
    assert "gbK(z)" in popis and "gbP(z)" in popis
    polje = (FRONT / "GbPolje.jsx").read_text(encoding="utf-8")
    assert "zad.gbNema" in polje                       # nepoznat GB ne blokira — ručna registracija
    # backend sprema GB uz registraciju
    izvor = inspect.getsource(zaduzenja)
    assert "kamion_gb=(podaci.kamion_gb" in izvor and "prikolica_gb=(podaci.prikolica_gb" in izvor
