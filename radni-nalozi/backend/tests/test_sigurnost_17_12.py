"""Sigurnosni pregled 17.12.2026.:
V1 — ruta frontenda je BEZ PRIJAVE davala bilo koju datoteku sa servera (bazu s korisnicima);
V7 — novi računi su dobivali istu, javno poznatu lozinku. Sad: nasumična, svakome druga, i
     korisnik pri prvoj prijavi mora postaviti svoju."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.auth import hash_lozinka, kreiraj_token  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import Korisnik, Uloga  # noqa: E402

STARA = "radnik" + "123"


# --- V1: posluživanje datoteka -------------------------------------------------
@pytest.fixture()
def frontend(tmp_path, monkeypatch):
    """Mapa „servera": dist/ (frontend) i uz nju data/ s bazom i tajnom — kao na produkciji."""
    from app import main
    dist = tmp_path / "app" / "dist"
    (dist / "icons").mkdir(parents=True)
    (dist / "index.html").write_text("<html>INDEX</html>", encoding="utf-8")
    (dist / "sw.js").write_text("// sw", encoding="utf-8")
    (dist / "icons" / "a.png").write_bytes(b"PNG")
    data = tmp_path / "app" / "data"
    data.mkdir()
    (data / "radni_nalozi.db").write_bytes(b"SQLite format 3 TAJNA-BAZA")
    (data / ".jwt_secret").write_text("TAJNA-JWT", encoding="utf-8")
    monkeypatch.setattr(main, "_dist", dist)
    app = FastAPI()
    app.get("/{putanja:path}")(main.spa)
    return TestClient(app), data


@pytest.mark.parametrize("put", [
    "/..%2Fdata%2Fradni_nalozi.db",
    "/..%2Fdata%2F.jwt_secret",
    "/icons%2F..%2F..%2Fdata%2Fradni_nalozi.db",
    "/%2E%2E%2Fdata%2Fradni_nalozi.db",
    "/..%5Cdata%5Cradni_nalozi.db",
    "/nalozi/..%2F..%2Fdata%2Fradni_nalozi.db",
])
def test_bez_prijave_nema_datoteka_izvan_frontenda(frontend, put):
    c, _ = frontend
    r = c.get(put)
    assert b"TAJNA" not in r.content, put
    assert r.status_code in (401, 403, 404), (put, r.status_code)


def test_apsolutna_putanja_ne_prolazi(frontend):
    c, data = frontend
    for cilj in (data / "radni_nalozi.db", data / ".jwt_secret"):
        apsolutna = cilj.resolve().as_posix()          # npr. /tmp/…/data/radni_nalozi.db ili C:/…
        for put in ("/" + apsolutna.lstrip("/"), "//" + apsolutna.lstrip("/"), "/" + apsolutna.replace("/", "%2F")):
            r = c.get(put)
            assert b"TAJNA" not in r.content, put


def test_frontend_i_dalje_radi(frontend):
    c, _ = frontend
    assert c.get("/sw.js").text == "// sw"
    assert c.get("/icons/a.png").content == b"PNG"
    for put in ("/", "/nalozi", "/nalozi/12", "/skladiste/primke"):       # SPA putanje → index.html
        r = c.get(put)
        assert r.status_code == 200 and "INDEX" in r.text, put
    assert c.get("/api/nepostojece").status_code == 404
    assert c.get("/uploads/nema.jpg").status_code == 404


def test_unutar_dist(frontend):
    from app import main
    assert main._unutar_dist("sw.js") is not None
    assert main._unutar_dist("") is not None                      # sama mapa → dalje ide index.html
    assert main._unutar_dist("../data/radni_nalozi.db") is None
    assert main._unutar_dist("icons/../../data/.jwt_secret") is None


# --- V7: lozinke novih računa ---------------------------------------------------
@pytest.fixture()
def portal():
    from app.main import app
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, autoflush=False)

    def _db():
        db = S()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _db
    with S() as db:
        sef = Korisnik(ime="Šef", korisnicko_ime="sef", lozinka_hash="!", uloga=Uloga.voditelj)
        stari = Korisnik(ime="Stari Radnik", korisnicko_ime="stari.radnik", lozinka_hash=hash_lozinka(STARA), uloga=Uloga.radnik)
        svoja = Korisnik(ime="Svoja Lozinka", korisnicko_ime="svoja.lozinka", lozinka_hash=hash_lozinka("MojaTajna99"), uloga=Uloga.radnik)
        db.add_all([sef, stari, svoja])
        db.commit()
        from app.lozinke_vidljive import zapamti
        zapamti(stari, STARA)
        db.commit()
        H = {"Authorization": "Bearer " + kreiraj_token(sef)}
    yield TestClient(app), H, S
    app.dependency_overrides.pop(get_db, None)


def _prijava(c, korisnicko, lozinka):
    return c.post("/api/auth/login", data={"username": korisnicko, "password": lozinka})


def test_novi_racun_dobiva_nasumicnu_lozinku(portal):
    c, H, _ = portal
    a = c.post("/api/korisnici", json={"ime": "Ana Anić", "uloga": "radnik"}, headers=H).json()
    b = c.post("/api/korisnici", json={"ime": "Bero Berić", "uloga": "radnik"}, headers=H).json()
    assert len(a["pocetna_lozinka"]) >= 10 and len(b["pocetna_lozinka"]) >= 10
    assert a["pocetna_lozinka"] != b["pocetna_lozinka"]
    assert STARA not in (a["pocetna_lozinka"], b["pocetna_lozinka"])
    assert a["mora_promijeniti_lozinku"] is True
    assert _prijava(c, a["korisnicko_ime"], STARA).status_code == 401          # stara zajednička više ne otvara nove račune
    assert _prijava(c, a["korisnicko_ime"], a["pocetna_lozinka"]).status_code == 200
    # popis korisnika lozinku NE vraća (samo odgovor na kreiranje, jednom)
    assert all("pocetna_lozinka" not in k for k in c.get("/api/korisnici", headers=H).json())


def test_prva_prijava_trazi_vlastitu_lozinku(portal):
    c, H, _ = portal
    novi = c.post("/api/korisnici", json={"ime": "Ana Anić", "uloga": "radnik"}, headers=H).json()
    r = _prijava(c, novi["korisnicko_ime"], novi["pocetna_lozinka"])
    assert r.json()["korisnik"]["mora_promijeniti_lozinku"] is True
    T = {"Authorization": "Bearer " + r.json()["access_token"]}
    # dok ne postavi svoju: samo vlastiti račun, ništa drugo
    assert c.get("/api/auth/me", headers=T).status_code == 200
    assert c.get("/api/nalozi", headers=T).status_code == 403
    assert c.get("/api/korisnici?uloga=radnik", headers=T).status_code == 403
    assert c.post("/api/auth/prva-lozinka", json={"nova_lozinka": "kratka"}, headers=T).status_code == 422
    assert c.post("/api/auth/prva-lozinka", json={"nova_lozinka": novi["pocetna_lozinka"]}, headers=T).status_code == 400
    assert c.post("/api/auth/prva-lozinka", json={"nova_lozinka": "SamoMoja2026"}, headers=T).status_code == 204
    # nakon toga: sve radi, privremena više ne vrijedi, vlasnik je više ne vidi
    assert c.get("/api/auth/me", headers=T).json()["mora_promijeniti_lozinku"] is False
    assert c.get("/api/nalozi", headers=T).status_code == 200
    assert _prijava(c, novi["korisnicko_ime"], novi["pocetna_lozinka"]).status_code == 401
    assert _prijava(c, novi["korisnicko_ime"], "SamoMoja2026").status_code == 200
    assert c.post("/api/auth/prva-lozinka", json={"nova_lozinka": "JosJedna2026"}, headers=T).status_code == 400


def test_voditelj_upise_lozinku_sam(portal):
    c, H, _ = portal
    novi = c.post("/api/korisnici", json={"ime": "Cvita Cvitić", "uloga": "skladistar", "lozinka": "Dogovorena123"}, headers=H).json()
    assert novi["pocetna_lozinka"] is None                 # ne ponavljamo lozinku koju je sam upisao
    assert novi["mora_promijeniti_lozinku"] is True        # ali je zna i voditelj → korisnik postavlja svoju


def test_uvoz_svakome_druga_lozinka(portal):
    c, H, _ = portal
    r = c.post("/api/korisnici/uvoz", json={"tekst": "Dino Dinić\nEma Emić\nFran Franić", "lozinka": STARA}, headers=H).json()
    assert r["dodano"] == 3 and "lozinka" not in r
    lozinke = [k["lozinka"] for k in r["korisnici"]]
    assert len(set(lozinke)) == 3 and STARA not in lozinke
    for k in r["korisnici"]:
        assert _prijava(c, k["korisnicko_ime"], STARA).status_code == 401
        assert _prijava(c, k["korisnicko_ime"], k["lozinka"]).json()["korisnik"]["mora_promijeniti_lozinku"] is True


def test_postojeci_racuni_se_ne_diraju_ali_se_vide_na_popisu(portal):
    c, H, _ = portal
    # stari račun na zajedničkoj lozinki i dalje se prijavljuje i NE traži se promjena (bez masovne promjene)
    r = _prijava(c, "stari.radnik", STARA)
    assert r.status_code == 200 and not r.json()["korisnik"]["mora_promijeniti_lozinku"]
    T = {"Authorization": "Bearer " + r.json()["access_token"]}
    assert c.get("/api/nalozi", headers=T).status_code == 200
    # voditelj vidi TKO je još na njoj (bez lozinki); mehaničar ne
    p = c.get("/api/korisnici/zadana-lozinka", headers=H).json()
    assert p["broj"] == 1 and [k["korisnicko_ime"] for k in p["korisnici"]] == ["stari.radnik"]
    assert STARA not in str(p)
    assert c.get("/api/korisnici/zadana-lozinka", headers=T).status_code == 403
    assert c.get("/api/korisnici/zadana-lozinka").status_code == 401


def test_zadane_lozinke_nema_u_kodu_stranice():
    src = Path(__file__).resolve().parents[2] / "frontend" / "src"
    nadjeno = [str(f.relative_to(src)) for f in src.rglob("*.js*") if STARA in f.read_text(encoding="utf-8", errors="ignore")]
    assert nadjeno == []
