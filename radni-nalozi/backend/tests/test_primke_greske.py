"""Brojač grešaka u unosu primki za Flota OS Automatiku (čista funkcija nadji + endpoint)."""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.primke_greske import nadji  # noqa: E402

DANAS = date(2026, 12, 14)
OD = DANAS - timedelta(days=60)


def _p(pid, dana_prije, stavke, upisao="Laura"):
    return {"id": pid, "datum": DANAS - timedelta(days=dana_prije), "stavke": stavke, "upisao": upisao,
            "dobavljac": "CIAK", "broj_otpremnice": f"O-{pid}"}


def _s(artikl, kol, cij, sifra=None, jed="kom", za=None):
    return {"artikl": artikl, "kolicina": kol, "cijena": cij, "sifra": sifra, "jedinica": jed, "za": za or []}


def test_ulje_u_komadima_je_greska_jedinice():
    r = nadji([_p(42, 10, [_s("ULJE PANTHEROL 205/1", 410, 2.4366, 26031)], "Akshay")], OD)
    assert len(r) == 1 and r[0]["vrsta"] == "jedinica" and r[0]["upisao"] == "Akshay"
    assert r[0]["id"] == "42-0" and round(r[0]["eur"]) == 999 and "LITRE" in r[0]["dokaz"]


def test_isti_artikl_dvaput_nakon_kupnje_za_vozila():
    prva = _p(8, 9, [_s("AKUM. CIAK", 2, 230.0, 20757, za=[{"gb": "437", "kolicina": 1}, {"gb": "466", "kolicina": 1}])])
    druga = _p(139, 3, [_s("AKUM. CIAK", 4, 230.0, 20757)], "Anamarija")
    r = nadji([prva, druga], OD)
    assert [x["id"] for x in r] == ["139-0"] and r[0]["vrsta"] == "dvaput" and r[0]["upisao"] == "Anamarija"


def test_cijena_koja_odskace_od_uobicajene():
    povijest = [_p(i, 30 + i, [_s("ZATEZNI VALJCIC", 1, 20.0, 777)]) for i in range(1, 5)]
    kriva = _p(50, 2, [_s("ZATEZNI VALJCIC", 1, 480.0, 777)], "Laura")
    r = nadji(povijest + [kriva], OD)
    assert [x["id"] for x in r] == ["50-0"] and r[0]["vrsta"] == "cijena"
    assert "24.0×" in r[0]["dokaz"]


def test_normalna_cijena_i_sitnice_nisu_greska():
    povijest = [_p(i, 30 + i, [_s("VIJAK", 10, 2.0, 5)]) for i in range(1, 5)]
    r = nadji(povijest + [_p(60, 1, [_s("VIJAK", 10, 2.2, 5)]), _p(61, 1, [_s("VIJAK", 1, 30.0, 5)])], OD)
    assert r == []     # 2,2 je u redu; 30 € je odskok, ali ispod praga od 100 € ukupno


def test_stare_primke_izvan_razdoblja_se_ne_broje():
    r = nadji([_p(1, 100, [_s("ULJE PANTHEROL 205/1", 410, 2.43, 26031)])], OD)
    assert r == []


def test_endpoint_samo_servisni_korisnik_i_cita_iz_baze():
    import pytest
    from fastapi import HTTPException
    from test_neizdano import _db, _primka, _st  # noqa: E402
    from app.auth import SERVIS_KORISNIK
    from app.models import Korisnik, Uloga
    from app.routers import automatika_rn as AR

    db, k = _db()
    _primka(db, k, date.today(), [_st("ULJE PANTHEROL 205/1", 410, 2.43, sifra=26031)])
    with pytest.raises(HTTPException) as e:
        AR.primke_greske(dana=60, korisnik=k, db=db)
    assert e.value.status_code == 403
    servis = Korisnik(ime="Flota", korisnicko_ime=SERVIS_KORISNIK, lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(servis)
    db.commit()
    d = AR.primke_greske(dana=60, korisnik=servis, db=db)
    assert len(d["slucajevi"]) == 1 and d["slucajevi"][0]["vrsta"] == "jedinica"
    assert d["slucajevi"][0]["upisao"] == k.ime
    assert set(d["slucajevi"][0]) >= {"id", "datum", "opis", "upisao", "dokaz", "eur"}
