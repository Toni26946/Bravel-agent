"""🛞 Evidencija guma (08.12.2026.): unos (i masovni), jedinstven broj, montaža na poziciju
sheme vozila (po GB-u), zamjena gume na zauzetoj poziciji, skidanje/protektiranje/otpis,
mjerenje šare, povijest s km iz registra i brisanje probne gume."""
import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app import flota
from app import gume_polozaj as GP
from app.config import settings
from app.models import DnevnikPrikapcanja, Guma, GumaDogadaj, Korisnik, RegistarVozila, Uloga, VrstaDogadaja
from app.routers import gume as G


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    db.add(RegistarVozila(gb="438", kategorija="kamion", vrsta="TEGLJAČ", tip="TEGLJAČ", km_trenutni=512000))
    db.add(RegistarVozila(gb="045", kategorija="prikolica", vrsta="ŠLEPA", tip="ŠLEPA"))
    db.commit()
    return db


def _k(db, uloga=Uloga.voditelj, moduli=None, ime="Florijan"):
    k = Korisnik(ime=ime, korisnicko_ime=f"k{uloga.value}{len(moduli or [])}", lozinka_hash="x",
                 uloga=uloga, moduli=moduli)
    db.add(k)
    db.commit()
    return k


def test_ovlast_modul():
    db = _db()
    assert G._ovlast(_k(db, Uloga.radnik, ["/samostalno", "/gume"]))
    with pytest.raises(HTTPException):
        G._ovlast(_k(db, Uloga.radnik, ["/samostalno"]))


def test_shema_po_vrsti_i_vlastita():
    db = _db()
    k = _k(db)
    s = G.shema_vozila(db, "438")
    assert s["osovine"] == ["S", "T"] and s["pozicije"] == ["1L", "1D", "2LV", "2LU", "2DU", "2DV", "R1"]
    assert G.shema_vozila(db, "45")["gb"] == "045"          # „45" = „045"
    assert G.shema_vozila(db, "045")["osovine"] == ["S", "S", "S"]
    s = G.postavi_shemu("438", G.ShemaIn(osovine="S,T,T", rezerve=0), k, db)
    assert s["zadana"] is False and "3DV" in s["pozicije"] and "R1" not in s["pozicije"]


def test_unos_montaza_zamjena_skidanje_brisanje():
    db = _db()
    k = _k(db)          # voditelj: upis i kad nije uz vozilo (djelatnik → testovi niže)
    nove = G.unos(G.UnosIn(gume=[
        G.GumaIn(broj="ab 123", dimenzija="385/65 R22.5", marka="Michelin", cijena=410.5),
        G.GumaIn(broj="CD456", dimenzija="385/65 R22.5", gb="438", pozicija="1L"),
    ]), k, db)
    assert [g["broj"] for g in nove] == ["AB 123", "CD456"]
    assert nove[0]["status"] == "skladiste" and nove[1]["status"] == "vozilo" and nove[1]["pozicija"] == "1L"

    # isti broj ponovno → odbijeno, ništa se ne sprema
    with pytest.raises(HTTPException) as e:
        G.unos(G.UnosIn(gume=[G.GumaIn(broj="EF1"), G.GumaIn(broj="AB 123")]), k, db)
    assert "već postoji" in e.value.detail
    assert db.query(Guma).count() == 2
    with pytest.raises(HTTPException):
        G.unos(G.UnosIn(gume=[G.GumaIn(broj="X1"), G.GumaIn(broj="x1")]), k, db)

    # montaža na zauzetu poziciju → stara guma ide u skladište
    r = G.montiraj(nove[0]["id"], G.MontirajIn(gb="438", pozicija="1l", dubina_mm=16), k, db)
    assert r["guma"]["pozicija"] == "1L" and r["skinuta"]["broj"] == "CD456"
    assert db.get(Guma, nove[1]["id"]).status == "skladiste"
    v = G.vozilo("438", k, db)
    assert v["gume"]["1L"]["broj"] == "AB 123" and v["km"] == 512000
    mont = db.query(GumaDogadaj).filter_by(guma_id=nove[0]["id"], vrsta="montaza").one()
    assert mont.km == 512000 and mont.autor == "Florijan"

    with pytest.raises(HTTPException):
        G.montiraj(nove[1]["id"], G.MontirajIn(gb="438", pozicija="5L"), k, db)
    with pytest.raises(HTTPException):
        G.montiraj(nove[1]["id"], G.MontirajIn(gb="999", pozicija="1L"), k, db)

    G.mjerenje(nove[0]["id"], G.MjerenjeIn(dubina_mm=12.5), k, db)
    assert db.get(Guma, nove[0]["id"]).dubina_mm == 12.5

    # skidanje na protektiranje pa povratak → protektirana 1×
    G.skini(nove[0]["id"], G.SkiniIn(kamo="protektiranje"), k, db)
    assert G.vozilo("438", k, db)["gume"] == {}
    g = G.skini(nove[0]["id"], G.SkiniIn(kamo="skladiste"), k, db)
    assert g["protektirana"] is True and g["protektirana_puta"] == 1

    with pytest.raises(HTTPException):
        G.skini(nove[1]["id"], G.SkiniIn(kamo="otpis"), k, db)       # bez razloga
    g = G.skini(nove[1]["id"], G.SkiniIn(kamo="otpis", razlog="puknuta bočnica"), k, db)
    assert g["status"] == "otpis" and g["otpis_razlog"] == "puknuta bočnica"
    with pytest.raises(HTTPException):
        G.montiraj(nove[1]["id"], G.MontirajIn(gb="438", pozicija="1D"), k, db)

    d = G.detalj(nove[0]["id"], k, db)
    vrste = [x["vrsta"] for x in d["povijest"]]
    assert {"unos", "montaza", "mjerenje", "demontaza", "protektiranje", "skladiste"} <= set(vrste)

    p = G.popis("michelin", None, None, k, db)
    assert [x["broj"] for x in p["gume"]] == ["AB 123"]
    assert p["brojilo"]["otpis"] == 1

    for x in nove:
        G.obrisi(x["id"], k, db)
    assert db.query(Guma).count() == 0 and db.query(GumaDogadaj).count() == 0


# ── 18.12.2026.: upis uz vozilo (djelatnik vidi samo vozila oko sebe) ─────────────────────

RAD = (45.8900, 16.4300)                 # dvorište radione (test)
KOD_KAMIONA = (45.8910, 16.4300)         # ~110 m od radione
DALEKO = (46.3000, 16.3400)              # ~46 km


@pytest.fixture
def gps(monkeypatch):
    """Radiona + GPS keš: kamion 438 stoji ~110 m od radione, ima brojčanik 498.765 km."""
    monkeypatch.setattr(settings, "radiona_lat", RAD[0])
    monkeypatch.setattr(settings, "radiona_lon", RAD[1])
    monkeypatch.setattr(settings, "demo", False)
    monkeypatch.setattr(settings, "gume_uz_vozilo_svima", True)     # pušteno i djelatnicima
    monkeypatch.setattr(flota, "_zadnje_pozicije", {
        "438": {"lat": KOD_KAMIONA[0], "lon": KOD_KAMIONA[1], "vrijeme": "2026-12-18T08:00:00+00:00",
                "odometar": 498765.4}})
    yield


def _pol(t, tocnost=8):
    return G.PolozajIn(lat=t[0], lon=t[1], tocnost=tocnost)


def _zag(t, tocnost=8):
    return f"{t[0]},{t[1]},{tocnost}"


def _florijan(db):
    return _k(db, Uloga.radnik, ["/gume"])


def test_djelatnik_vidi_samo_vozila_u_blizini(gps):
    db = _db()
    db.add(RegistarVozila(gb="500", kategorija="kamion", vrsta="TEGLJAČ"))      # kamion bez GPS-a
    db.add(RegistarVozila(gb="046", kategorija="prikolica", vrsta="ŠLEPA"))     # prikopčana na 438
    db.add(DnevnikPrikapcanja(prikolica_gb="046", kamion_gb="438", vrsta=VrstaDogadaja.prikaceno))
    db.commit()
    f = _florijan(db)
    r = G.blizu(f, db, _zag(KOD_KAMIONA))
    assert r["stanje"] == "ok"
    gbovi = [v["gb"] for v in r["vozila"]]
    # kamion uz njega, prikolica na tom kamionu, neprikopčana šlepa 045 (dvorište radione, ≤ 500 m)
    assert gbovi[:2] == ["438", "046"] and "045" in gbovi and "500" not in gbovi
    # djelatniku NIŠTA o položaju ni udaljenosti
    tekst = str(r).lower()
    assert all(x not in tekst for x in ("polozaj", "udaljen", "izvor", "gps", "prag"))
    assert r["vozila"][0]["km"] == 498765 and r["vozila"][1]["kamion"] == "438"

    # daleko od svega → prazan popis (bez poruke o udaljenosti)
    assert G.blizu(f, db, _zag(DALEKO)) == {"stanje": "ok", "vozila": [], "boje": {"crveno": 3.0, "zuto": 6.0}}
    # mobitel ne daje položaj / netočan položaj (računalo)
    assert G.blizu(f, db, None)["stanje"] == "bez_lokacije"
    assert G.blizu(f, db, _zag(KOD_KAMIONA, 3000))["stanje"] == "bez_lokacije"

    # ekran vozila: samo uz vozilo
    assert G.vozilo("438", f, db, _zag(KOD_KAMIONA))["gb"] == "438"
    with pytest.raises(HTTPException) as e:
        G.vozilo("438", f, db, _zag(DALEKO))
    assert e.value.status_code == 409 and e.value.detail == G.NIJE_NA_POPISU
    for rijec in ("gps", "km", "udaljen", " m "):
        assert rijec not in e.value.detail.lower()
    with pytest.raises(HTTPException):
        G.sva_vozila(None, f, db)                      # cijeli popis nije za djelatnika


def test_upis_samo_uz_vozilo_i_km_s_gps_a(gps):
    db = _db()
    f = _florijan(db)
    a, b = [x["id"] for x in G.unos(G.UnosIn(gume=[G.GumaIn(broj="A1", dubina_mm=16), G.GumaIn(broj="B2")]), f, db)]

    # daleko ili bez položaja → ništa se ne upisuje
    for pol in (_pol(DALEKO), None):
        with pytest.raises(HTTPException) as e:
            G.zamijeni("438", G.ZamijeniIn(pozicija="1L", nova_id=a, polozaj=pol), f, db)
        assert e.value.status_code == 409
    with pytest.raises(HTTPException):
        G.montiraj(a, G.MontirajIn(gb="438", pozicija="1L", polozaj=_pol(DALEKO)), f, db)
    with pytest.raises(HTTPException):
        G.unos(G.UnosIn(gume=[G.GumaIn(broj="C3", gb="438", pozicija="1D")], polozaj=_pol(DALEKO)), f, db)
    assert db.get(Guma, a).status == "skladiste" and db.query(Guma).count() == 2

    # uz vozilo → upisano, km s GPS uređaja (ne iz registra 512.000)
    r = G.zamijeni("438", G.ZamijeniIn(pozicija="1L", nova_id=a, polozaj=_pol(KOD_KAMIONA)), f, db)
    assert r["guma"]["pozicija"] == "1L" and r["skinuta"] is None and r["km"] == 498765
    mont = db.query(GumaDogadaj).filter_by(guma_id=a, vrsta="montaza").one()
    assert mont.km == 498765 and mont.km_izvor == "gps" and not mont.bez_provjere

    # zamjena: stara silazi na protektiranje u istoj radnji
    r2 = G.zamijeni("438", G.ZamijeniIn(pozicija="1L", nova_id=b, stara_kamo="protektiranje", dubina_stare=3.5,
                                         polozaj=_pol(KOD_KAMIONA)), f, db)
    assert r2["skinuta"]["status"] == "protektiranje" and r2["skinuta"]["dubina_mm"] == 3.5
    assert db.get(Guma, b).pozicija == "1L"

    # skidanje i mjerenje gume NA VOZILU isto samo uz vozilo
    with pytest.raises(HTTPException):
        G.skini(b, G.SkiniIn(polozaj=_pol(DALEKO)), f, db)
    with pytest.raises(HTTPException):
        G.mjerenje(b, G.MjerenjeIn(dubina_mm=9, polozaj=_pol(DALEKO)), f, db)
    assert G.mjerenje(b, G.MjerenjeIn(dubina_mm=9, polozaj=_pol(KOD_KAMIONA)), f, db)["dubina_mm"] == 9
    # guma koja nije na vozilu (skladište/protektiranje) ne traži položaj
    assert G.skini(a, G.SkiniIn(kamo="skladiste"), f, db)["status"] == "skladiste"

    # djelatnik u povijesti ne vidi otkud je km ni oznaku provjere; voditelj vidi
    pov = G.detalj(b, f, db)["povijest"]
    assert all("km_izvor" not in x and "bez_provjere" not in x for x in pov)
    assert any(x.get("km_izvor") == "gps" for x in G.detalj(b, _k(db), db)["povijest"])


def test_ponisti_vraca_stanje(gps):
    db = _db()
    f = _florijan(db)
    a, b = [x["id"] for x in G.unos(G.UnosIn(gume=[G.GumaIn(broj="A1", dubina_mm=5), G.GumaIn(broj="B2")]), f, db)]
    G.zamijeni("438", G.ZamijeniIn(pozicija="2LV", nova_id=a, polozaj=_pol(KOD_KAMIONA)), f, db)
    prije = db.query(GumaDogadaj).count()
    r = G.zamijeni("438", G.ZamijeniIn(pozicija="2LV", nova_id=b, stara_kamo="otpis", dubina_stare=1.5,
                                        polozaj=_pol(KOD_KAMIONA)), f, db)
    assert db.get(Guma, a).status == "otpis" and db.get(Guma, a).otpis_razlog == "istrošena"

    # tuđu radnju ne može poništiti
    with pytest.raises(HTTPException) as e:
        G.ponisti(r["radnja"], _k(db, Uloga.poslovodja, ime="Dominik"), db)
    assert e.value.status_code == 403

    G.ponisti(r["radnja"], f, db)
    ga, gb_ = db.get(Guma, a), db.get(Guma, b)
    assert (ga.status, ga.gb, ga.pozicija, ga.dubina_mm, ga.otpis_razlog) == ("vozilo", "438", "2LV", 5, None)
    assert (gb_.status, gb_.gb, gb_.pozicija) == ("skladiste", None, None)
    assert db.query(GumaDogadaj).count() == prije
    with pytest.raises(HTTPException):
        G.ponisti(r["radnja"], f, db)                 # već poništeno

    # kad nakon radnje dođe novi zapis za istu gumu, poništavanje više ne ide
    r1 = G.mjerenje(a, G.MjerenjeIn(dubina_mm=4.8, polozaj=_pol(KOD_KAMIONA)), f, db)
    G.mjerenje(a, G.MjerenjeIn(dubina_mm=4.7, polozaj=_pol(KOD_KAMIONA)), f, db)
    with pytest.raises(HTTPException) as e:
        G.ponisti(r1["radnja"], f, db)
    assert e.value.status_code == 409


def test_voditelj_bez_provjere_dobiva_oznaku_i_postavke(gps):
    db = _db()
    v, f = _k(db, ime="Mario"), _florijan(db)
    a = G.unos(G.UnosIn(gume=[G.GumaIn(broj="A1")]), v, db)[0]["id"]
    G.zamijeni("438", G.ZamijeniIn(pozicija="1L", nova_id=a), v, db)     # s računala, bez položaja
    assert db.query(GumaDogadaj).filter_by(guma_id=a, vrsta="montaza").one().bez_provjere is True
    pov = G.vozilo("438", v, db)["povijest"]
    assert pov[0]["bez_provjere"] is True and pov[0]["broj"] == "A1"
    sva = G.sva_vozila(None, v, db)["vozila"]
    k438 = next(x for x in sva if x["gb"] == "438")
    assert k438["polozaj"]["izvor"] == "gps" and k438["km_izvor"] == "gps"
    assert next(x for x in sva if x["gb"] == "045")["polozaj"]["izvor"] == "dvoriste"

    # postavke: samo voditelj; prag se drži u granicama; žuto nikad ispod crvenog
    with pytest.raises(HTTPException):
        G._voditelj(f)
    with pytest.raises(HTTPException):
        G._voditelj(_k(db, Uloga.poslovodja))
    p = G.spremi_postavke(G.PostavkeIn(prag_kamion_m=5, prag_prikolica_m=200, sara_crveno_mm=4, sara_zuto_mm=2), v, db)
    assert p["prag_kamion_m"] == GP.PRAG_MIN and p["prag_prikolica_m"] == 200
    assert p["sara_crveno_mm"] == 4 and p["sara_zuto_mm"] == 4
    assert G.citaj_postavke(v, db)["prag_prikolica_m"] == 200

    # prag 200 m: šlepa u dvorištu vidi se s 110 m, ne vidi s ~330 m
    assert "045" in [x["gb"] for x in G.blizu(f, db, _zag(KOD_KAMIONA))["vozila"]]
    assert "045" not in [x["gb"] for x in G.blizu(f, db, _zag((RAD[0] + 0.003, RAD[1])))["vozila"]]

    # provjera ugašena → djelatnik bira s cijelog popisa i upisuje bez položaja
    G.spremi_postavke(G.PostavkeIn(provjera=False), v, db)
    r = G.blizu(f, db, None)
    assert r["stanje"] == "sve" and {"438", "045"} <= {x["gb"] for x in r["vozila"]}
    b = G.unos(G.UnosIn(gume=[G.GumaIn(broj="B2")]), f, db)[0]["id"]
    assert G.zamijeni("438", G.ZamijeniIn(pozicija="1D", nova_id=b), f, db)["guma"]["pozicija"] == "1D"


def test_dok_nije_pusteno_djelatniku_sve_kao_prije(gps, monkeypatch):
    """Toni još nije potvrdio (18.12.2026.): novi način vidi SAMO voditelj. Vulkanizeru i poslovođi
    Gume rade kao prije — vozilo bez položaja mobitela, montaža bez provjere, stari ekran."""
    monkeypatch.setattr(settings, "gume_uz_vozilo_svima", False)
    db = _db()
    f = _florijan(db)
    posl = _k(db, Uloga.poslovodja, None, ime="Dominik")
    vod = _k(db, Uloga.voditelj, None, ime="Mario")
    assert G.nacin(f) == {"novo": False} and G.nacin(posl) == {"novo": False} and G.nacin(vod) == {"novo": True}
    assert G.vozilo("438", f, db, None)["gb"] == "438"                 # bez položaja, i daleko od vozila
    [g] = G.unos(G.UnosIn(gume=[G.GumaIn(broj="5000 0001")]), f, db)
    G.montiraj(g["id"], G.MontirajIn(gb="438", pozicija="1L"), f, db)       # bez položaja → prolazi kao prije
    m = G.detalj(g["id"], f, db)
    assert m["gb"] == "438" and m["pozicija"] == "1L"
    assert G.sva_vozila(None, f, db)["vozila"]                           # stari odabir vozila po GB-u radi
    # voditelju novi način vrijedi odmah: upis bez položaja dobiva oznaku
    [g2] = G.unos(G.UnosIn(gume=[G.GumaIn(broj="5000 0002")]), vod, db)
    G.montiraj(g2["id"], G.MontirajIn(gb="438", pozicija="1D"), vod, db)
    d = [x for x in G.detalj(g2["id"], vod, db)["povijest"] if x["vrsta"] == "montaza"][0]
    assert d["bez_provjere"] is True
    assert G.citaj_postavke(vod, db)["pusteno"] is False


def test_otkud_je_polozaj_i_oznaku_vidi_samo_voditelj(gps):
    """Dispečer 19.12.2026.: nijedan djelatnik — ni poslovođa — ne smije vidjeti „iz GPS-a",
    položaj ni oznaku „bez provjere". To dobiva samo voditelj."""
    db = _db()
    posl = _k(db, Uloga.poslovodja, None, ime="Dominik")
    vod = _k(db, Uloga.voditelj, None, ime="Mario")
    f = _florijan(db)
    [g] = G.unos(G.UnosIn(gume=[G.GumaIn(broj="7000 0001")]), vod, db)
    G.montiraj(g["id"], G.MontirajIn(gb="438", pozicija="1L"), vod, db)      # voditelj, nije uz vozilo → oznaka

    v = G.vozilo("438", vod, db, None)
    assert v["izvor"] is True and v["km_izvor"] == "gps" and v["povijest"][0]["bez_provjere"] is True
    assert G.sva_vozila(None, vod, db)["vozila"][0]["polozaj"]["izvor"] == "gps"

    # poslovođa: i dalje vidi sva vozila i smije upisati, ali bez ikakvog traga o položaju
    p = G.vozilo("438", posl, db, None)
    assert p["puni"] is True and p["izvor"] is False and p["km"] == 498765
    for odgovor in (p, G.sva_vozila(None, posl, db), G.detalj(g["id"], posl, db),
                    G.vozilo("438", f, db, _zag(KOD_KAMIONA)), G.blizu(f, db, _zag(KOD_KAMIONA)), G.detalj(g["id"], f, db)):
        tekst = str(odgovor).lower()
        assert all(x not in tekst for x in ("km_izvor", "polozaj", "bez_provjere", "gps", "udaljen", "prag")), tekst[:300]


def test_voditelj_pregled_kao_djelatnik(gps):
    """`X-Pregled: djelatnik` — voditelj dobiva TOČNO ono što djelatnik u dvorištu radione; ostalima se ne gleda."""
    db = _db()
    db.add(RegistarVozila(gb="500", kategorija="kamion", vrsta="TEGLJAČ"))      # kamion bez GPS-a → nije na popisu
    db.commit()
    vod = _k(db, Uloga.voditelj, None, ime="Mario")
    f = _florijan(db)
    kao_f = G.blizu(f, db, _zag(RAD))
    kao_v = G.blizu(vod, db, None, "djelatnik")
    assert kao_v == kao_f and kao_v["stanje"] == "ok" and "438" in [x["gb"] for x in kao_v["vozila"]]
    assert "polozaj" not in str(kao_v) and "km_izvor" not in str(kao_v)
    v = G.vozilo("438", vod, db, None, "djelatnik")
    assert v["puni"] is False and v["izvor"] is False and "km_izvor" not in v
    with pytest.raises(HTTPException) as e:
        G.vozilo("500", vod, db, None, "djelatnik")            # nije oko radione → kao i djelatniku
    assert e.value.status_code == 409 and e.value.detail == G.NIJE_NA_POPISU
    # bez zaglavlja voditelj vidi sve; djelatniku i poslovođi zaglavlje ništa ne mijenja
    assert G.vozilo("500", vod, db, None)["izvor"] is True
    assert G.blizu(f, db, None, "djelatnik")["stanje"] == "bez_lokacije"
    posl = _k(db, Uloga.poslovodja, None, ime="Dominik")
    assert G.vozilo("500", posl, db, None, "djelatnik")["puni"] is True

