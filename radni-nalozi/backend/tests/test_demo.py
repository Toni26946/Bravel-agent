"""Demo portal (prodaja, 07.12.2026.): izmišljeni podaci bez ijednog „Bravel”
i zamjena naziva u tekstovima."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import String, Text, create_engine, select
from sqlalchemy.orm import sessionmaker

from app import demo, models  # noqa: F401 — modeli moraju biti u metapodacima
from app.database import Base


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_brendiraj_mice_bravel():
    for t in ["Bravel d.o.o.", "BRAVEL LOGS", "bravel-logo.png", "Radni nalozi Bravel", "bravel_token"]:
        assert "bravel" not in demo.brendiraj(t).lower(), t


def test_napuni_bez_bravela():
    db = _db()
    broj = demo.napuni(db)
    assert db.get(models.Postavka, "eur_po_normi").vrijednost == "12.50"
    assert broj["Nalog"] >= 50 and broj["Vozilo"] >= 30 and broj["Korisnik"] >= 5
    for tablica in Base.metadata.tables.values():
        stupci = [c for c in tablica.columns if isinstance(c.type, (String, Text))]
        if not stupci:
            continue
        for red in db.execute(select(*stupci)).all():
            for v in red:
                assert not (isinstance(v, str) and "bravel" in v.lower()), (tablica.name, v)
                assert not (isinstance(v, str) and SUMA.search(v)), (tablica.name, v)


# Demo ne smije otkrivati šumarski transport (Toni 08.12.2026.); „šum"/„šumi" (buka) je dopušten.
SUMA = re.compile(r"trupc|trupac|drvn[aeiu]|pilan[aeiu]|šum(a|e|u|sk|ar)|loglift|epsilon|jonsered|palfinger"
                  r"|grajfer|grabilic|dizali|štic|crane|timber", re.I)


def test_brendiraj_mice_sumarstvo():
    for t in ["DIJELOVI DIZALICE 2", "JASTUCI I ŠTICE", "Brzi posmaci jastuka štica", "Škare za dizalice",
              "Vrsta (tegljač/dizalica/šlepa/prikolica)", "CRANE TRUCK", "zeleni dizaličar", "dizalice za trupce",
              "kupci drvna industrija", "pilana", "šumski put", "VOLVO FH 540 + LOGLIFT 251"]:
        assert not SUMA.search(demo.brendiraj(t)), (t, demo.brendiraj(t))
    assert demo.brendiraj("šumi ležaj") == "šumi ležaj"   # buka, ne šuma


def test_brendiraj_interni_sustavi():
    """Naši interni sustavi (Toni 09.12.2026.): Apross → ERP, Mobilisis → GPS; ključevi JSON-a ostaju."""
    assert demo.brendiraj("Pošalji u Apross") == "Pošalji u ERP"
    assert demo.brendiraj("U Aprossu") == "U ERP-u"
    assert demo.brendiraj("Stanje iz Aprossa.") == "Stanje iz ERP-a."
    assert demo.brendiraj("Prikopčano (Mobilisis parova)") == "Prikopčano (GPS parova)"
    assert demo.brendiraj("APROSS — skladišni dokumenti (Zagreb Data)") == "ERP — skladišni dokumenti"
    # ključevi i putanje (mala slova) se ne diraju — inače bi se pokvario JSON
    assert demo.brendiraj('{"apross_broj": 5, "url": "/integracije/aross"}') == '{"apross_broj": 5, "url": "/integracije/aross"}'
    interno = re.compile(r"Apross|APROSS|Mobilisis|fleet2|Zagreb Data")
    for t in ["izApross", "posaljiUApross()", "MOBILISIS GPS", "fleet2 vožnje"]:
        assert not interno.search(demo.brendiraj(t)), (t, demo.brendiraj(t))


# --- 3D radiona u demu (Toni 16.12.2026.: 3D se vidi i u demu, s općenitim vozilima) ---
_R3D_IZVOR = Path(__file__).resolve().parents[1] / "app" / "data" / "radiona3d.html"
_R3D_OSOBNO = re.compile(r"bravel|jendri|\btoni\b|ratkaj|vrbovec|zg\d{4}[a-z]{2}\b", re.I)


def test_radiona3d_demo_stranica_bez_firme_i_sumarstva():
    """Stranica kakvu demo poslužuje (izmjene + zamjena naziva): nema loga ni slika pravih vozila, nema
    naziva firme, imena ni šumarskih pojmova — ni u komentarima izvornog koda. Ako se izvorna stranica
    promijeni pa neko mjesto izmjene nestane, demo.radiona3d baca grešku i ovaj test pada."""
    izvor = _R3D_IZVOR.read_text(encoding="utf-8")
    html = demo.brendiraj(demo.radiona3d(izvor))
    assert len(html) < len(izvor) // 2            # ugrađene slike (logo, fotografije kabine) su maknute
    assert "data:image" not in html
    for uzorak in (SUMA, _R3D_OSOBNO):
        nadeno = uzorak.search(html)
        assert not nadeno, html[max(0, nadeno.start() - 60):nadeno.end() + 40]
    assert "window.RN_DEMO" in html and "napraviIzvorno" in html and "RN_DEMO_SANDUK" in html
    # izvan dema stranica ostaje netaknuta: izmjene rade samo uz window.RN_DEMO (postavlja ga ruta u demu)
    assert "RN_DEMO" not in izvor


def test_radiona3d_demo_ima_izmisljenu_okolicu():
    """Demo crta izmišljeno dvorište oko hale (ograda, ulaz, parkirana vozila, zgrada, cesta) i ima pogled
    „Dvorište". Prava stranica to nema — tamo je okolica sken stvarnog dvorišta, koji se u demu ne koristi."""
    izvor = _R3D_IZVOR.read_text(encoding="utf-8")
    html = demo.brendiraj(demo.radiona3d(izvor))
    assert "function rnDemoOkolica()" in html and "try{ rnDemoOkolica(); }" in html
    assert "__RN_DEMO_OKOLICA__" not in html
    assert 'data-v="dvoriste">Dvorište</button>' in html and "dvoriste:{p:[" in html
    assert html.index("function rnDemoOkolica()") < html.index("slozi(); petlja();")
    assert "rnDemoOkolica" not in izvor and "dvoriste" not in izvor


def test_radiona3d_demo_stanje_vozila_na_mjestima():
    vozila = [
        {"gb": "107", "vozilo": "MAN TGS 26.400 SANDUK", "tip": "KAMION KAMION", "radu": True, "nalog": {"id": 1, "ops": []}},
        {"gb": "101", "vozilo": "VOLVO FH 500", "tip": "TEGLJAČ KAMION", "radu": True, "nalog": {"id": 2, "ops": []}},
        {"gb": "203", "vozilo": "KRONE SD", "tip": "ŠLEPA PRIKLJUČNO VOZILO", "radu": False, "nalog": None},
        {"gb": "104", "vozilo": "SCANIA R 450", "tip": "TEGLJAČ KAMION", "radu": False, "nalog": None},
    ]
    s = demo.radiona3d_stanje(vozila)
    mj = s["zauzetost"]["mjesta"]
    assert set(mj) == {"L1", "L2", "L3", "T1", "T2", "T3", "T4", "D1", "D2"}
    po_gb = {m["gb"]: (ime, m) for ime, m in mj.items() if m["zauzeto"]}
    assert set(po_gb) == {"101", "104", "107", "203"}
    assert po_gb["107"][0].startswith("T") and po_gb["203"][0].startswith("T")      # duga vozila u trake
    assert not po_gb["101"][0].startswith("T")                                       # tegljač na mjesto sa strane
    assert po_gb["107"][1]["sifrarnik"]["tip"] == "kamion" and po_gb["203"][1]["sifrarnik"]["tip"] == "poluprikolica"
    assert s["starost_s"] == 0 and s["slike"] == {} and all(k["radi"] for k in s["kamere"].values())
    # raspored ne ovisi o redoslijedu popisa (plan ga slaže po GPS udaljenosti koja se stalno mijenja)
    s2 = demo.radiona3d_stanje(list(reversed(vozila)))
    assert {i: m.get("gb") for i, m in s2["zauzetost"]["mjesta"].items()} == {i: m.get("gb") for i, m in mj.items()}


# --- Demo bez lozinke (Toni 16.12.2026.): ulaz odmah kao voditelj + izbornik „Prikaži kao" ---
def _klijent_s_demo_podacima():
    from fastapi.testclient import TestClient
    from sqlalchemy.pool import StaticPool
    from app.database import get_db
    from app.main import app
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, autoflush=False)
    db = S()
    demo.napuni(db)
    db.close()

    def _db():
        d = S()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_db] = _db
    return TestClient(app), app, get_db


_DEMO_ULOGE = ["voditelj", "poslovodja", "skladistar", "radnik", "vozac"]


def test_demo_ulaz_bez_lozinke_za_svaku_ulogu(monkeypatch):
    from app.config import settings
    c, app, get_db = _klijent_s_demo_podacima()
    try:
        monkeypatch.setattr(settings, "demo", True)
        for uloga in _DEMO_ULOGE:
            r = c.post("/api/auth/demo-ulaz", json={"uloga": uloga})
            assert r.status_code == 200, (uloga, r.text)
            assert r.json()["korisnik"]["uloga"] == uloga
            ja = c.get("/api/auth/me", headers={"Authorization": "Bearer " + r.json()["access_token"]})
            assert ja.status_code == 200 and ja.json()["uloga"] == uloga
        assert c.post("/api/auth/demo-ulaz", json={}).json()["korisnik"]["uloga"] == "voditelj"   # bez izbora = voditelj
        assert c.post("/api/auth/demo-ulaz", json={"uloga": "vlasnik"}).status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_zivi_portal_i_dalje_trazi_prijavu(monkeypatch):
    """Izvan dema (DEMO nije postavljen) ulaza bez lozinke NEMA — čak i da u bazi postoje demo korisnici."""
    from app.config import settings
    c, app, get_db = _klijent_s_demo_podacima()
    try:
        monkeypatch.setattr(settings, "demo", False)
        for uloga in _DEMO_ULOGE:
            assert c.post("/api/auth/demo-ulaz", json={"uloga": uloga}).status_code == 404, uloga
        for put in ("/api/auth/me", "/api/nalozi", "/api/vozila", "/api/radiona3d/stranica"):
            assert c.get(put).status_code == 401, put
    finally:
        app.dependency_overrides.pop(get_db, None)
    # sučelje: ulaz bez prijave i izbornik uloge postoje samo u demo buildu (vite --mode demo)
    src = Path(__file__).resolve().parents[2] / "frontend" / "src"
    auth = (src / "auth.jsx").read_text(encoding="utf-8")
    assert "export const DEMO = import.meta.env.MODE === 'demo'" in auth
    assert auth.count("demoUlaz('voditelj')") == 1 and "(DEMO ? demoUlaz('voditelj')" in auth
    assert "if (!DEMO || !korisnik) return null" in (src / "DemoUloga.jsx").read_text(encoding="utf-8")


def test_demo_na_racunalu_otvara_plan_radione():
    """Samo demo build: voditelju se na širokom zaslonu prvo otvara Plan radione; inače (i na živom portalu) nalozi."""
    app = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")
    assert "if (DEMO && uloga === 'voditelj' && korisnik?.ai_poslovodja && window.innerWidth > 760) return '/plan'" in app
