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


def test_radiona3d_demo_ima_razine_prikaza():
    """Demo ima izbor razine Krov / Radiona / Dvorište i oznake vozila s nalogom i stanjem u boji. Sve je u
    data/radiona3d_demo_razine.js, a stranica ga zove samo uz window.RN_RAZ — prava stranica to nema."""
    izvor = _R3D_IZVOR.read_text(encoding="utf-8")
    html = demo.brendiraj(demo.radiona3d(izvor))
    assert "function rnDemoRazine()" in html and "window.RN_RAZ=rnDemoRazine();" in html
    assert "__RN_DEMO_RAZINE__" not in html
    assert html.index("function rnDemoRazine()") < html.index("slozi(); petlja();")
    for poziv in ("RN_RAZ.oznaka(t,o,izvan)", "RN_RAZ.prije()", "RN_RAZ.poslije()", "RN_RAZ.klik()",
                  "RN_RAZ.kartica(g)", "RN_RAZ.dvoriste(z&&z.dvoriste)", 'RN_RAZ.razina()!=="radiona"'):
        assert poziv in html, poziv
    for tekst in ("Krov", "Radiona", "Dvorište", "U radu", "Čeka dio", "Stoji", "Gotovo", "Na redu", "Otvori nalog"):
        assert tekst in html, tekst
    assert "vozila:PARKIRANA" in html                       # okolica javlja gdje su parkirana vozila (za oznake)
    assert "RN_RAZ" not in izvor and "rnDemoRazine" not in izvor


def test_radiona3d_demo_dvoriste_i_vozilo_koje_stoji():
    """Razine: vozila „u radioni" ostaju na istim mjestima; od ostalih jedno (prvo hitno) stoji u hali bez
    posla u tijeku, a ostala su u dvorištu — ona koja čekaju red, čekaju dio i ona sa zatvorenim nalogom."""
    def nalog(i, status, **jos):
        return dict({"id": i, "rang": i, "hitno": False, "cekaDijelove": False, "ops": [{"naziv": "x", "kat": "SERVIS", "status": status}]}, **jos)
    u_radioni = [
        {"gb": "107", "vozilo": "MAN TGS", "tip": "KAMION KAMION", "radu": True, "nalog": nalog(1, "radu")},
        {"gb": "101", "vozilo": "VOLVO FH", "tip": "TEGLJAČ KAMION", "radu": True, "nalog": nalog(2, "radu")},
    ]
    ostala = [
        {"gb": "105", "vozilo": "DAF XF", "tip": "TEGLJAČ KAMION", "radu": False, "nalog": nalog(5, "plan")},
        {"gb": "213", "vozilo": "KRONE SD", "tip": "ŠLEPA PRIKLJUČNO VOZILO", "radu": False, "nalog": nalog(9, "plan", hitno=True)},
        {"gb": "121", "vozilo": "VOLVO FH", "tip": "TEGLJAČ KAMION", "radu": False, "nalog": nalog(3, "dijelovi", cekaDijelove=True)},
        {"gb": "118", "vozilo": "SCANIA R", "tip": "TEGLJAČ KAMION", "radu": False, "zatvoren": "15.12.2026. u 14:10", "nalog": nalog(7, "gotovo")},
    ]
    bez = demo.radiona3d_stanje(u_radioni)["zauzetost"]
    s = demo.radiona3d_stanje(u_radioni, ostala)["zauzetost"]
    u_hali = {m["gb"]: ime for ime, m in s["mjesta"].items() if m["zauzeto"]}
    assert set(u_hali) == {"107", "101", "213"}                                   # hitno vozilo stoji u hali
    assert all(u_hali[gb] == ime for ime, m in bez["mjesta"].items() if m["zauzeto"] for gb in [m["gb"]])   # ostala se ne sele
    assert bez["dvoriste"] == []
    assert [v["gb"] for v in s["dvoriste"]] == ["121", "105", "118"]              # po planu, zatvoreni na kraju
    assert s["dvoriste"][2]["zatvoren"] and s["dvoriste"][0]["tip"] == "tegljač"
    assert all(v["nalog"]["id"] for v in s["dvoriste"])
    # redoslijed popisa ne mijenja raspored
    s2 = demo.radiona3d_stanje(list(reversed(u_radioni)), list(reversed(ostala)))["zauzetost"]
    assert [v["gb"] for v in s2["dvoriste"]] == ["121", "105", "118"]
    assert {i: m.get("gb") for i, m in s2["mjesta"].items()} == {i: m.get("gb") for i, m in s["mjesta"].items()}


def test_radiona3d_demo_stanje_iz_demo_naloga(monkeypatch):
    """GET /api/radiona3d/stanje u demu: hala + dvorište iz demo naloga, s brojem naloga; ništa se ne mijenja."""
    from app.config import settings
    from app.routers import radiona3d as r3d
    c, app, get_db = _klijent_s_demo_podacima()
    try:
        monkeypatch.setattr(settings, "demo", True)
        demo._R3D_KES["svi"] = None
        r3d._plan_kes["vozila"] = None
        zagl = {"Authorization": "Bearer " + c.post("/api/auth/demo-ulaz", json={"uloga": "voditelj"}).json()["access_token"]}
        r = c.get("/api/radiona3d/stanje", headers=zagl)
        assert r.status_code == 200, r.text
        z = r.json()["zauzetost"]
        u_hali = [m for m in z["mjesta"].values() if m["zauzeto"]]
        assert u_hali and all(m["nalog"]["broj"].startswith("RN-") for m in u_hali)
        dv = z["dvoriste"]
        assert dv and all(v["nalog"]["broj"].startswith("RN-") and v["tip"] for v in dv)
        assert any(v["zatvoren"] for v in dv) and any(not v["zatvoren"] for v in dv)
        assert not ({m["gb"] for m in u_hali} & {v["gb"] for v in dv})            # vozilo je ili u hali ili vani
        zatv = [v for v in dv if v["zatvoren"]]
        assert all(o["status"] == "gotovo" for v in zatv for o in v["nalog"]["ops"])
    finally:
        demo._R3D_KES["svi"] = None
        r3d._plan_kes["vozila"] = None
        app.dependency_overrides.pop(get_db, None)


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


def test_demo_vulkanizer_vidi_kamion_s_gumom_za_zamjenu(monkeypatch):
    """Ekran Gume u demu (18.12.2026.): „Vulkanizer" ulazi bez lozinke i oko sebe vidi kamion GUME_GB
    s gumom za zamjenu; ništa u odgovoru ne otkriva udaljenost ni položaj; marke guma su izmišljene."""
    from app import demo
    from app.config import settings
    c, app, get_db = _klijent_s_demo_podacima()
    try:
        monkeypatch.setattr(settings, "demo", True)
        monkeypatch.setattr(settings, "radiona_lat", demo.RADIONA_LAT)
        monkeypatch.setattr(settings, "radiona_lon", demo.RADIONA_LON)
        r = c.post("/api/auth/demo-ulaz", json={"uloga": "vulkanizer"})
        assert r.status_code == 200 and r.json()["korisnik"]["moduli"] == ["/gume"]
        z = {"Authorization": "Bearer " + r.json()["access_token"]}
        db = next(app.dependency_overrides[get_db]())
        from app import flota
        from app.models import RegistarVozila
        rv = db.query(RegistarVozila).filter(RegistarVozila.gb == demo.GUME_GB).one()
        monkeypatch.setattr(flota, "_zadnje_pozicije", {demo.GUME_GB: {
            "lat": demo.RADIONA_LAT, "lon": demo.RADIONA_LON, "odometar": rv.km_trenutni, "vrijeme": "2026-12-18T10:00:00+00:00"}})
        b = c.get("/api/gume/blizu", headers=z).json()
        assert b["stanje"] == "ok" and b["vozila"][0]["gb"] == demo.GUME_GB and b["vozila"][0]["za_zamjenu"] == 1
        tekst = c.get("/api/gume/blizu", headers=z).text + c.get(f"/api/gume/vozilo/{demo.GUME_GB}", headers=z).text
        for rijec in ("udaljen", "polozaj", "prag", "km_izvor", "ichelin"):
            assert rijec not in tekst, rijec
        assert c.get("/api/gume/postavke", headers=z).status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
