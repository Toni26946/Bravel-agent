"""Samoučenje pragova prijedloga skladišta: probni račun, odbacivanje, verzije, vraćanje, noćna petlja, Flota GET."""
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app import samoucenje as SU  # noqa: E402
from app.izdatnice_auto import gb_kljuc  # noqa: E402
from app.neizdano_prijedlozi import MREZA, ZADANI, Parametri, predlozi  # noqa: E402

DANAS = date(2026, 12, 14)
NALOZI = {gb_kljuc(g): [{"id": 1, "broj": "RN-1", "status": "otvoren", "kreiran": "2099-01-01"}] for g in ("10", "11")}


def _p(pid, dana_prije, stavke):
    return {"id": pid, "datum": DANAS - timedelta(days=dana_prije), "stavke": stavke, "upisao": "x",
            "dobavljac": "CIAK", "broj_otpremnice": f"O-{pid}"}


def _odluke(n=20):
    """Skladištar je (provjereno) rekao da je druga isporuka normalna — na nalog."""
    return [{"primka_id": 2, "idx": i, "istina": "nalog"} for i in range(n)]


def _par_primki(n=20):
    """n artikala kupljenih za vozilo 10, pa 10 dana kasnije opet za vozilo 11 — druga isporuka je NORMALNA
    (obje razdužene na naloge), a pravilo „dvaput“ s razmakom od 14 d. ju krivo označava sumnjivom."""
    a = _p(1, 40, [{"artikl": f"DIO {i}", "sifra": 1000 + i, "kolicina": 1, "cijena": 200.0, "jedinica": "kom",
                    "za": [{"gb": "10", "kolicina": 1}],
                    "razduzenja": [{"gb": "10", "kolicina": 1, "nalog_id": 1}]} for i in range(n)])
    b = _p(2, 30, [{"artikl": f"DIO {i}", "sifra": 1000 + i, "kolicina": 1, "cijena": 200.0, "jedinica": "kom",
                    "za": [{"gb": "11", "kolicina": 1}],
                    "razduzenja": [{"gb": "11", "kolicina": 1, "nalog_id": 1}]} for i in range(n)])
    return [a, b]


def test_pragovi_su_parametri_prijedloga():
    red = {"primka_id": 1, "idx": 0, "datum": "2026-12-01", "artikl": "NEKI DIO", "sifra": None, "jedinica": "kom",
           "primljeno": 1, "neizdano": 1, "cijena": 400.0, "iznos": 400.0, "za_gb": [], "skladiste": False, "izvor": "rn"}
    po_id = {1: {"datum": date(2026, 12, 1), "stavke": [{}]}}
    assert predlozi([red], po_id, {})[0]["razlog"] == "skupo_bez_namjene"
    assert predlozi([red], po_id, {}, None, Parametri(skupo_min=500.0))[0]["razlog"] == "bez_signala"


def test_isprobaj_podize_poklapanje_i_primjenjuje():
    primke = _par_primki()
    po_id = {p["id"]: {"datum": p["datum"], "stavke": p["stavke"]} for p in primke}
    uz = SU.primjeri(primke, visi=set(), odluke=_odluke())
    assert len(uz) == 40 and all(u["istina"] == "nalog" for u in uz)
    assert sum(u["izvor"] == "odluka" for u in uz) == 20
    r = SU.isprobaj(uz, po_id, NALOZI, ZADANI)
    assert r["prije"] == 50.0 and r["poslije"] == 100.0 and r["primijenjeno"]
    assert r["novi"].dvaput_dana == 7
    assert [p["parametar"] for p in r["promjene"]] == ["dvaput_dana"]
    assert "50 % → 100 %" in r["razlog_hr"] and "50 % → 100 %" in r["razlog_en"]


def test_ne_primjenjuje_se_bez_dobitka_ili_s_premalo_podataka():
    primke = _par_primki()
    po_id = {p["id"]: {"datum": p["datum"], "stavke": p["stavke"]} for p in primke}
    uz = SU.primjeri(primke, visi=set(), odluke=_odluke())
    # već najbolji pragovi → nema što poboljšati
    najbolji = SU.isprobaj(uz, po_id, NALOZI, Parametri(dvaput_dana=7))
    assert not najbolji["primijenjeno"] and najbolji["promjene"] == [] and "ostaje" in najbolji["razlog_hr"]
    # premalo uzoraka
    malo = SU.isprobaj(uz[:10], po_id, NALOZI, ZADANI)
    assert not malo["primijenjeno"] and "Premalo podataka" in malo["razlog_hr"] and malo["prije"] is None


def test_dobitak_ispod_2_boda_se_odbacuje():
    primke = _par_primki(20)
    # dodaj 1500 „normalnih“ stavki koje ne ovise o pragovima → jedna promjena diže poklapanje < 2 boda
    mirne = _p(3, 20, [{"artikl": f"VIJAK {i}", "sifra": 5000 + i, "kolicina": 1, "cijena": 2.0, "jedinica": "kom",
                        "za": [{"gb": "10", "kolicina": 1}],
                        "razduzenja": [{"gb": "10", "kolicina": 1, "nalog_id": 1}]} for i in range(1500)])
    primke.append(mirne)
    po_id = {p["id"]: {"datum": p["datum"], "stavke": p["stavke"]} for p in primke}
    uz = SU.primjeri(primke, visi=set(), odluke=_odluke())
    r = SU.isprobaj(uz, po_id, NALOZI, ZADANI)
    assert not r["primijenjeno"] and r["poslije"] - r["prije"] < SU.MIN_DOBITAK
    assert "Odbačeno" in r["razlog_hr"] and "Rejected" in r["razlog_en"]
    assert r["novi"] == ZADANI


def test_primjeri_polica_i_odluke_koje_se_ne_slazu_nisu_istina():
    p = _p(1, 5, [{"artikl": "A", "sifra": 1, "kolicina": 1, "cijena": 1.0, "za": [{"skladiste": True, "kolicina": 1}]},
                  {"artikl": "B", "sifra": 2, "kolicina": 1, "cijena": 1.0, "za": []},
                  {"artikl": "C", "sifra": 3, "kolicina": 1, "cijena": 1.0, "za": []},
                  {"artikl": "D", "sifra": 4, "kolicina": 2, "cijena": 1.0, "za": [{"gb": "10", "kolicina": 2}],
                   "razduzenja": [{"gb": "10", "kolicina": 2, "nalog_id": 7}]}])
    uz = SU.primjeri([p], visi={(1, 0), (1, 1)})
    # B visi bez signala → nepoznato; C je izdana negdje (Apross) → ne znamo kamo → nepoznato; D RN zna nalog
    assert {(u["red"]["idx"], u["istina"]) for u in uz} == {(0, "polica"), (3, "nalog")}
    uz2 = SU.primjeri([p], visi={(1, 0), (1, 1)}, odluke=[{"primka_id": 1, "idx": 1, "istina": "sumnjivo"}])
    assert {(u["red"]["idx"], u["istina"]) for u in uz2} == {(0, "polica"), (1, "sumnjivo"), (3, "nalog")}


def test_upozorenje_na_gresku_se_ne_kaznjava_povijesnim_ishodom():
    """Ulje „410 kom“ je označeno skladište → povijest kaže „polica“, ali upozorenje je bilo ispravno."""
    p = _p(1, 5, [{"artikl": "ULJE PANTHEROL 205/1", "sifra": 26031, "kolicina": 410, "cijena": 2.44, "jedinica": "kom",
                   "za": [{"skladiste": True, "kolicina": 410}]}])
    uz = SU.primjeri([p], visi={(1, 0)})
    assert [u["istina"] for u in uz] == ["polica"]
    po_id = {1: {"datum": p["datum"], "stavke": p["stavke"]}}
    pct, neutralno = SU.poklapanje(uz, po_id, {}, ZADANI)          # pravilo „jedinica“ označi → neutralno, ne promašaj
    assert (pct, neutralno) == (0.0, 100.0)
    # ... a kad ga odluka skladištara potvrdi kao grešku, boduje se
    uz = SU.primjeri([p], visi={(1, 0)}, odluke=[{"primka_id": 1, "idx": 0, "istina": "sumnjivo"}])
    assert SU.poklapanje(uz, po_id, {}, ZADANI) == (100.0, 0.0)
    assert SU.poklapanje(uz, po_id, {}, Parametri(jedinica_cijena_max=2.0)) == (0.0, 0.0)


def _db_s_podacima(n=20, odluke=True):
    from test_neizdano import _db, _primka  # noqa: E402
    from app.models import Nalog, NeizdanoPrijedlog, Vozilo
    db, k = _db()
    for g in ("10", "11"):
        v = Vozilo(gb=g)
        db.add(v)
        db.commit()
        db.add(Nalog(broj=f"RN-{g}", vozilo_id=v.id, naslov="x", kreirao_id=k.id))
    db.commit()
    razd = [{"gb": "x", "kolicina": 1, "nalog_id": 1}]
    for broj, dana, gb in (("O-1", 40, "10"), ("O-2", 30, "11")):
        _primka(db, k, date.today() - timedelta(days=dana),
                [{"artikl": f"DIO {i}", "sifra": 1000 + i, "kolicina": 1, "jedinica": "kom", "cijena": 200.0,
                  "razduzenja": [{"gb": gb, "kolicina": 1, "nalog_id": 1}], "za": [{"gb": gb, "kolicina": 1}]}
                 for i in range(n)], broj=broj)
    if odluke:
        for i in range(n):
            db.add(NeizdanoPrijedlog(primka_id=2, idx=i, vrsta="sumnjivo", pouzdanost="srednja", razlog="dvaput", tekst="t",
                                     stanje="ispravljeno", odluka_vrsta="nalog", provjera="provjereno"))
        db.commit()
    return db, k


def test_pokreni_zapisuje_verzije_i_vraca():
    from test_neizdano import _db, _primka, _st  # noqa: E402
    db, k = _db()
    _primka(db, k, date.today(), [_st("A", 1, 2.0)])
    v1 = SU.pokreni(db, "rucno", stanje={})                       # premalo podataka → odbačeno, ništa se ne mijenja
    assert v1 is not None and not v1.primijenjeno and not v1.aktivna
    assert SU.aktivni_parametri(db) == ZADANI

    db2, _ = _db_s_podacima()
    v2 = SU.pokreni(db2, "noc", stanje={})
    assert v2.primijenjeno and v2.aktivna and v2.poklapanje_prije == 50.0 and v2.poklapanje_poslije == 100.0
    assert SU.aktivni_parametri(db2).dvaput_dana == 7
    izv = SU.izvjestaj(db2)
    assert izv["poklapanje_pct"] == 100.0 and izv["aktivna_verzija"] == v2.id
    assert izv["naucilo"][0]["hr"].startswith("Moguće dvaput: razmak u danima: 14 → 7")
    assert {p["kljuc"] for p in izv["parametri"]} == set(MREZA)

    v3 = SU.vrati(db2, v2.id)                                      # vrati na „prije 1. naučenog“: ručno nova verzija = ista
    assert v3.izvor == "vracanje" and v3.aktivna
    v_stara = SU.vrati(db2, v3.id)
    assert v_stara.aktivna and SU.aktivni_parametri(db2).dvaput_dana == 7
    from app.models import SamoucenjeVerzija
    assert db2.query(SamoucenjeVerzija).filter(SamoucenjeVerzija.aktivna.is_(True)).count() == 1
    assert SU.vrati(db2, 9999) is None


def test_vracanje_na_odbacenu_verziju_vraca_zadane_pragove():
    db, _ = _db_s_podacima()
    from app.models import SamoucenjeVerzija
    pocetna = SamoucenjeVerzija(izvor="noc", parametri='{"dvaput_dana": 14}', primijenjeno=False, aktivna=False)
    db.add(pocetna)
    db.commit()
    v = SU.pokreni(db, "noc", stanje={})
    assert SU.aktivni_parametri(db).dvaput_dana == 7 and v.aktivna
    SU.vrati(db, pocetna.id)
    assert SU.aktivni_parametri(db) == ZADANI


def test_ne_ucitava_bez_apross_stanja_i_odluke_na_provjeri_ne_ulaze():
    from app.models import NeizdanoPrijedlog
    db, k = _db_s_podacima(odluke=False)
    assert SU.ucitaj(db, stanje=None) is None and SU.pokreni(db, stanje=None) is None
    db.add_all([NeizdanoPrijedlog(primka_id=1, idx=0, vrsta="nalog", pouzdanost="visoka", razlog="gb_na_primki", tekst="t",
                                  stanje="potvrdjeno", odluka_vrsta="nalog", provjera="provjereno"),
                NeizdanoPrijedlog(primka_id=1, idx=1, vrsta="polica", pouzdanost="niska", razlog="bez_signala", tekst="t",
                                  stanje="ispravljeno", odluka_vrsta="polica", provjera="ne_slaze_se"),
                NeizdanoPrijedlog(primka_id=1, idx=2, vrsta="polica", pouzdanost="niska", razlog="bez_signala", tekst="t",
                                  stanje="ispravljeno", odluka_vrsta="polica", provjera="na_provjeri")])
    db.commit()
    pod = SU.ucitaj(db, stanje={})
    assert [o["idx"] for o in pod["odluke"]] == [0] and pod["odbaceno"] == 2


def test_noc_i_zahtjev():
    db, _ = _db_s_podacima()
    sada = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    assert SU._treba(db, sada)                                     # nikad nije radilo
    SU._postavi(db, SU.K_ZADNJI, sada.isoformat())
    db.commit()
    assert not SU._treba(db, sada + timedelta(days=1))
    SU.zatrazi(db)
    db.commit()
    assert SU._postavka(db, SU.K_ZAHTJEV) > SU._postavka(db, SU.K_ZADNJI)
    assert SU._treba(db, sada + timedelta(days=1))                 # klik skladištara → treba preračunati
    assert SU._tik(db, hr=SimpleNamespace(hour=12)) is None        # danju ne radi
    SU._postavi(db, SU.K_ZADNJI, "2026-12-01T00:00:00+00:00")
    SU._postavi(db, SU.K_ZAHTJEV, "")
    db.commit()
    assert SU._treba(db, sada)                                     # tjedan dana bez pokretanja


def test_flota_get_i_vracanje_samo_servisni_korisnik():
    from fastapi import HTTPException
    from app.auth import SERVIS_KORISNIK
    from app.models import Korisnik, Uloga
    from app.routers import automatika_rn as AR
    db, k = _db_s_podacima()
    with pytest.raises(HTTPException) as e:
        AR.samoucenje_stanje(zadnjih=20, korisnik=k, db=db)
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        AR.samoucenje_vrati(1, korisnik=k, db=db)
    assert e.value.status_code == 403
    servis = Korisnik(ime="Flota", korisnicko_ime=SERVIS_KORISNIK, lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(servis)
    db.commit()
    d = AR.samoucenje_stanje(zadnjih=20, korisnik=servis, db=db)
    assert d["povijest"] == [] and d["poklapanje_pct"] is None and d["aktivna_verzija"] is None
    SU.pokreni(db, "rucno", stanje={})
    d = AR.samoucenje_stanje(zadnjih=20, korisnik=servis, db=db)
    assert d["poklapanje_pct"] == 100.0 and d["povijest"][0]["promjene"][0]["parametar"] == "dvaput_dana"
    with pytest.raises(HTTPException) as e:
        AR.samoucenje_vrati(9999, korisnik=servis, db=db)
    assert e.value.status_code == 404
