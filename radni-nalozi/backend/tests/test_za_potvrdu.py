"""Skladište → „Za potvrdu" (14.12.2026.): prijedlozi kamo je otišla stavka iz „Ušlo, nije izašlo",
potvrda (✅) razdužuje na nalog, ispravak (✏️) postaje pravilo po šifri."""
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_neizdano import _db, _primka, _st  # noqa: E402

from app import neizdano as NZ  # noqa: E402
from app.models import Izdatnica, Nalog, NeizdanoPrijedlog, PraviloNeizdano, Vozilo  # noqa: E402
from app.neizdano_prijedlozi import predlozi  # noqa: E402
from app.routers import za_potvrdu as ZP  # noqa: E402


@pytest.fixture(autouse=True)
def _bez_aprossa(monkeypatch):
    monkeypatch.setattr(NZ, "_apross_stanje", lambda db: None)


def _red(**kw):
    r = {"primka_id": 1, "idx": 0, "datum": "2026-12-05", "dani": 9, "dobavljac": "CIAK", "broj_otpremnice": "1",
         "apross_primka": None, "artikl": "Dio", "sifra": 100, "jedinica": "kom", "primljeno": 1.0,
         "neizdano": 1.0, "cijena": 10.0, "iznos": 10.0, "za_gb": [], "skladiste": False, "izvor": "rn"}
    r.update(kw)
    return r


def _pr(red, stavke=None, nalozi=None, pravila=None):
    primke = {red["primka_id"]: {"datum": date(2026, 12, 5), "stavke": stavke or [{"za": []}] * (red["idx"] + 1)}}
    return predlozi([red], primke, nalozi or {}, pravila)[0]


def test_gb_na_primki_s_novijim_nalogom_je_nalog_visoka():
    st = {"za": [{"gb": "466", "skladiste": False, "kolicina": 2}]}
    p = _pr(_red(za_gb=["466"], primljeno=2.0, neizdano=2.0), [st],
            {"466": [{"id": 7, "broj": "RN-7", "status": "u_radu", "kreiran": "2026-12-06"}]})
    assert (p["vrsta"], p["pouzdanost"]) == ("nalog", "visoka")
    assert p["raspored"] == [{"gb": "466", "kolicina": 2.0, "nalog_id": 7, "nalog_broj": "RN-7"}]


def test_gb_na_primki_sa_starijim_nalogom_je_srednja():
    st = {"za": [{"gb": "466", "skladiste": False, "kolicina": 1}]}
    p = _pr(_red(za_gb=["466"]), [st],
            {"466": [{"id": 3, "broj": "RN-3", "status": "gotov", "kreiran": "2026-10-31"}]})
    assert (p["vrsta"], p["pouzdanost"]) == ("nalog", "srednja")
    assert "stariji" in p["tekst"]


def test_gb_bez_naloga_ostaje_na_polici():
    st = {"za": [{"gb": "9", "skladiste": False, "kolicina": 1}]}
    p = _pr(_red(za_gb=["9"]), [st])
    assert p["vrsta"] == "polica" and p["razlog"] == "gb_bez_naloga" and p["raspored"][0]["nalog_id"] is None


def test_skladiste_potrosno_i_bez_signala():
    assert (_pr(_red(skladiste=True))["vrsta"], _pr(_red(skladiste=True))["pouzdanost"]) == ("polica", "visoka")
    f = _pr(_red(artikl="Filter ulja (OX787D)", cijena=4.5, iznos=4.5))
    assert (f["vrsta"], f["pouzdanost"], f["razlog"]) == ("polica", "srednja", "potrosno")
    n = _pr(_red(artikl="Zatezni valjak", cijena=40.0, iznos=40.0))
    assert (n["vrsta"], n["pouzdanost"], n["razlog"]) == ("polica", "niska", "bez_signala")


def test_sumnjivo_jedinica_i_skupo_bez_namjene():
    u = _pr(_red(artikl="ULJE PANTHEROL 205/1", primljeno=410.0, neizdano=410.0, cijena=2.4366, iznos=999.0))
    assert u["vrsta"] == "sumnjivo" and u["razlog"] == "jedinica" and "LITRE" in u["tekst"]
    s = _pr(_red(artikl="KAMERA", cijena=950.0, iznos=950.0))
    assert s["vrsta"] == "sumnjivo" and s["razlog"] == "skupo_bez_namjene"


def test_dvaput_naruceno():
    prije = {"datum": date(2026, 12, 1), "stavke": [{"sifra": 100, "kolicina": 4,
                                                      "za": [{"gb": "466", "kolicina": 4}]}]}
    sad = {"datum": date(2026, 12, 10), "stavke": [{"sifra": 100, "kolicina": 4, "za": []}]}
    p = predlozi([_red(primka_id=2, datum="2026-12-10", primljeno=4.0, neizdano=4.0, iznos=920.0, cijena=230.0)],
                 {1: prije, 2: sad}, {})[0]
    assert p["vrsta"] == "sumnjivo" and p["razlog"] == "dvaput" and "#1" in p["tekst"]


PRAVILO_POLICA = {100: {"vrsta": "polica", "gb": None, "opis_hr": "ova šifra ide na policu", "opis_en": "shelf"}}


def test_pravilo_po_sifri_je_sigurno_samo_kad_apross_potvrdjuje_zalihu():
    p = _pr(_red(artikl="KAMERA", cijena=950.0, iznos=950.0, izvor="apross"), pravila=PRAVILO_POLICA)
    assert (p["vrsta"], p["pouzdanost"], p["razlog"]) == ("polica", "visoka", "pravilo")


def test_pravilo_bez_potvrde_aprossa_je_na_provjeri_i_nije_visoka():
    p = _pr(_red(artikl="KAMERA", cijena=950.0, iznos=950.0, izvor="rn"), pravila=PRAVILO_POLICA)
    assert (p["vrsta"], p["pouzdanost"], p["razlog"]) == ("polica", "srednja", "pravilo_na_provjeri")
    assert "na provjeri" in p["tekst"] and "under review" in p["tekst_en"]


def test_provjera_pravila_polica_daje_brojke():
    from app.neizdano_prijedlozi import provjeri_polica
    redovi = [_red(izvor="apross", neizdano=3.0, sifra=7), _red(izvor="rn", neizdano=2.0, iznos=20.0, sifra=7)]
    st, hr, en = provjeri_polica(redovi, 7)
    assert st == "na_provjeri" and "3 kom" in hr and "2 kom" in hr and "3 pcs" in en
    assert provjeri_polica(redovi[:1], 7)[0] == "provjereno"
    assert provjeri_polica(redovi, 999)[0] == "na_provjeri"


def _scena():
    db, k = _db()
    v = Vozilo(gb="438")
    db.add(v)
    db.commit()
    n = Nalog(broj="RN-1", vozilo_id=v.id, naslov="x", kreirao_id=k.id)
    db.add(n)
    db.commit()
    p = _primka(db, k, date.today(), [
        _st("Zračni jastuk", 2, 50.0, sifra=100, za=[{"gb": "438", "skladiste": False, "kolicina": 2}]),
        _st("Filter ulja", 3, 5.0, sifra=200),
    ])
    return db, k, n, p


def test_sinkronizacija_potvrda_nalog_razduzuje_i_stvara_izdatnicu():
    db, k, n, p = _scena()
    rd, novih = ZP.sinkroniziraj(db)
    assert novih == 2 and len(rd) == 2
    pr = {x.idx: x for x in db.query(NeizdanoPrijedlog).all()}
    assert pr[0].vrsta == "nalog" and pr[1].vrsta == "polica"
    ZP.potvrdi(pr[0].id, k, db)
    izd = db.query(Izdatnica).all()
    assert len(izd) == 1 and izd[0].nalog_id == n.id and izd[0].kolicina == 2 and izd[0].primka_id == p.id
    db.refresh(pr[0])
    assert pr[0].stanje == "potvrdjeno" and pr[0].artikl_snimka == "Zračni jastuk" and pr[0].iznos_snimka == 100.0
    with pytest.raises(HTTPException) as e:                # druga odluka na istom prijedlogu
        ZP.potvrdi(pr[0].id, k, db)
    assert e.value.status_code == 409
    ZP.sinkroniziraj(db)                                    # odlučeno se ne dira niti briše
    assert db.query(NeizdanoPrijedlog).count() == 2
    ponovo = ZP.popis(stanje="odluceno", vrsta="", pouzdanost="", limit=50, _=k, db=db)
    assert ponovo["sazetak"]["odluceno"]["n"] == 1 and ponovo["sazetak"]["odluceno"]["eur"] == 100.0


def test_ispravak_polica_pravi_pravilo_i_primjenjuje_se_na_sljedecu_primku():
    db, k, n, p = _scena()
    ZP.sinkroniziraj(db)
    f = db.query(NeizdanoPrijedlog).filter_by(idx=1).one()
    izlaz = ZP.ispravi(f.id, ZP.IspravakIn(vrsta="polica"), k, db)
    pr = db.query(PraviloNeizdano).filter_by(sifra=200).one()
    # bez Apross potvrde zalihe pravilo NIJE provjereno → osoba dobiva brojke, prijedlog nije „sigurno"
    assert pr.stanje == "na_provjeri" and izlaz["provjera"]["stanje"] == "na_provjeri" and pr.provjera_hr
    assert [x["stanje"] for x in ZP.pravila(k, db)] == ["na_provjeri"]
    _primka(db, k, date.today(), [_st("Filter ulja", 1, 5.0, sifra=200)], broj="OT-9")
    ZP.sinkroniziraj(db)
    novi = db.query(NeizdanoPrijedlog).filter_by(primka_id=p.id + 1).one()
    assert (novi.vrsta, novi.pouzdanost, novi.razlog) == ("polica", "srednja", "pravilo_na_provjeri")


def test_ispravak_nalog_trazi_gb_i_kriva_trazi_napomenu():
    db, k, n, p = _scena()
    ZP.sinkroniziraj(db)
    f = db.query(NeizdanoPrijedlog).filter_by(idx=1).one()
    with pytest.raises(HTTPException) as e:
        ZP.ispravi(f.id, ZP.IspravakIn(vrsta="nalog"), k, db)
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e2:
        ZP.ispravi(f.id, ZP.IspravakIn(vrsta="kriva"), k, db)
    assert e2.value.status_code == 400
    with pytest.raises(HTTPException) as e3:                # GB bez naloga → razduženje odbijeno, ništa se ne bilježi
        ZP.ispravi(f.id, ZP.IspravakIn(vrsta="nalog", gb="999"), k, db)
    assert e3.value.status_code == 400
    db.refresh(f)
    assert f.stanje == "ceka" and db.query(Izdatnica).count() == 0
    ZP.ispravi(f.id, ZP.IspravakIn(vrsta="nalog", gb="438"), k, db)
    assert db.query(Izdatnica).one().kolicina == 3


def test_potvrda_bez_naloga_u_rasporedu_je_odbijena():
    db, k, n, p = _scena()
    db.query(Nalog).delete()
    db.commit()
    ZP.sinkroniziraj(db)
    pr = db.query(NeizdanoPrijedlog).filter_by(idx=0).one()
    assert pr.vrsta == "polica"                             # GB bez naloga → polica, ne nalog
    ZP.potvrdi(pr.id, k, db)
    assert db.query(Izdatnica).count() == 0


# --- Flota OS → Automatika (read-only, servisni ključ) ---------------------------------------
def test_provjera_odgovora_nalog_provjereno_i_ne_slaze_se():
    db, k, n, p = _scena()
    ZP.sinkroniziraj(db)
    pr = {x.idx: x for x in db.query(NeizdanoPrijedlog).all()}
    ZP.potvrdi(pr[0].id, k, db)
    db.refresh(pr[0])
    assert pr[0].provjera == "provjereno" and "Izdatnica" in pr[0].provjera_hr
    # ✏️ polica za stavku koja je naručena za GB s nalogom → odgovor se ne slaže s podacima
    p2 = _primka(db, k, date.today(), [_st("Brtva", 1, 5.0, sifra=300, za=[{"gb": "438", "skladiste": False, "kolicina": 1}])],
                 broj="OT-5")
    ZP.sinkroniziraj(db)
    x = db.query(NeizdanoPrijedlog).filter_by(primka_id=p2.id).one()
    assert x.vrsta == "nalog"
    ZP.ispravi(x.id, ZP.IspravakIn(vrsta="polica"), k, db)
    db.refresh(x)
    assert x.provjera == "ne_slaze_se" and "GB 438" in x.provjera_hr and "GB 438" in x.provjera_en


def test_automatika_endpoint_samo_servisni_korisnik_i_brojke():
    from app.auth import SERVIS_KORISNIK
    from app.models import Korisnik, Uloga
    from app.routers import automatika_rn as AR
    db, k, n, p = _scena()
    ZP.sinkroniziraj(db)
    pr = {x.idx: x for x in db.query(NeizdanoPrijedlog).all()}
    ZP.potvrdi(pr[0].id, k, db)
    ZP.ispravi(pr[1].id, ZP.IspravakIn(vrsta="polica"), k, db)
    with pytest.raises(HTTPException) as e:                 # običan korisnik NE smije
        AR.automatika(tjedana=8, zadnjih=15, korisnik=k, db=db)
    assert e.value.status_code == 403
    servis = Korisnik(ime="Flota", korisnicko_ime=SERVIS_KORISNIK, lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(servis)
    db.commit()
    d = AR.automatika(tjedana=8, zadnjih=15, korisnik=servis, db=db)
    o = {x["korisnik"]: x for x in d["osobe"]}["akshay"]
    assert (o["potvrde"], o["ispravci"], o["odluka"]) == (1, 1, 2) and o["tocnost_pct"] == 50.0
    assert o["provjera"]["provjereno"] == 1 and o["provjera"]["na_provjeri"] == 1
    assert len(o["tjedni"]) == 1 and o["tjedni"][0]["potvrde"] == 1 and len(o["zadnje"]) == 2
    assert o["zadnje"][0]["odgovor"]["znak"] in ("✅", "✏️") and o["pravila"][0]["stanje"] == "na_provjeri"
    assert d["sazetak"]["odluceno"] == 2 and d["sazetak"]["sama_pct"] == 0.0
    assert "Flota" not in [x["ime"] for x in d["osobe"]]


def test_greske_u_unosu_idu_prve_u_popisu():
    db, k = _db()
    # skupa stavka bez GB-a (sumnjivo/skupo) i ulje „410 kom" (sumnjivo/jedinica, manji iznos)
    _primka(db, k, date.today(), [_st("Kamera", 1, 950.0, sifra=1),
                                  _st("ULJE PANTHEROL 205/1", 410, 2.43, sifra=2)])
    d = ZP.popis(stanje="ceka", vrsta="", pouzdanost="", limit=50, _=k, db=db)
    assert d["stavke"][0]["artikl"].startswith("ULJE") and d["stavke"][0]["greska_unosa"] is True
    assert d["stavke"][1]["artikl"] == "Kamera" and d["stavke"][1]["greska_unosa"] is False
