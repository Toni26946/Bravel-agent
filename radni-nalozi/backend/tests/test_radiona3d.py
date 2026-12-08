"""3D radiona u portalu (07.12.2026.): računalo u uredu šalje stanje ključem, gledaju samo prijavljeni voditelj/poslovođa."""
import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.auth import kreiraj_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import Korisnik, Uloga  # noqa: E402

KLJUC = "test-kljuc-radiona"
K = {"X-Radiona-Kljuc": KLJUC}
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 200 + b"\xff\xd9"


@pytest.fixture()
def okolina(monkeypatch, tmp_path):
    from app.main import app
    from app.routers import radiona3d as r3
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, autoflush=False)
    db = S()
    zag = {}
    for ime, uloga, moduli in (("toni", Uloga.voditelj, None), ("vod", Uloga.voditelj, None),
                               ("posl", Uloga.poslovodja, None), ("meh", Uloga.radnik, None),
                               ("vanjski", Uloga.voditelj, ["/nalozi"]), ("odabrani", Uloga.poslovodja, ["/radiona-3d"])):
        k = Korisnik(ime=ime, korisnicko_ime=ime, lozinka_hash="x", uloga=uloga, moduli=moduli)
        db.add(k); db.commit(); db.refresh(k)
        zag[ime] = {"Authorization": "Bearer " + kreiraj_token(k)}
    db.close()

    def _db():
        d = S()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_db] = _db
    monkeypatch.setattr(settings, "radiona_viz_kljuc_sha256", hashlib.sha256(KLJUC.encode()).hexdigest())
    monkeypatch.setattr(settings, "ai_poslovodja_user", "toni")
    monkeypatch.setattr(r3, "_mapa", lambda: tmp_path)
    yield TestClient(app), zag, tmp_path, r3
    app.dependency_overrides.pop(get_db, None)


def test_slanje_trazi_kljuc(okolina):
    c, zag, mapa, _ = okolina
    for zaglavlja in ({}, {"X-Radiona-Kljuc": "krivi"}, zag["toni"]):       # ni prijava vlasnika nije ključ
        assert c.post("/api/radiona3d/stanje", json={"zauzetost": {}}, headers=zaglavlja).status_code == 401
        assert c.post("/api/radiona3d/slika/CH16", content=JPEG, headers=zaglavlja).status_code == 401
        assert c.put("/api/radiona3d/datoteka/okolica_1.wasm", content=b"abc", headers=zaglavlja).status_code == 401
    assert not list(mapa.iterdir())


def test_gledanje_samo_prijavljeni_s_pravom(okolina):
    c, zag, _, _ = okolina
    for put in ("/api/radiona3d/stanje", "/api/radiona3d/stranica", "/api/radiona3d/slika/CH16",
                "/api/radiona3d/datoteka/okolica_1.wasm"):
        assert c.get(put).status_code == 401                                 # bez prijave
        assert c.get(put, headers=K).status_code == 401                      # ključ za slanje NE otvara gledanje
        assert c.get(put, headers=zag["meh"]).status_code == 403             # mehaničar
        assert c.get(put, headers=zag["vanjski"]).status_code == 403         # voditelj s vlastitim popisom kartica bez ove
    for tko in ("toni", "vod", "posl", "odabrani"):
        assert c.get("/api/radiona3d/stanje", headers=zag[tko]).status_code == 200, tko


def test_stanje_i_slika_stignu_do_portala(okolina):
    c, zag, _, _ = okolina
    prazno = c.get("/api/radiona3d/stanje", headers=zag["vod"]).json()
    assert prazno["primljeno"] is None and prazno["zauzetost"] is None and prazno["slike"] == {}
    tijelo = {"kamere": {"CH16": {"radi": True}}, "zauzetost": {"vrijeme": "2026-12-07T10:14:51",
              "mjesta": {"T3": {"zauzeto": True, "gb": "435"}}}, "pogledi": {"CH10": {"yaw": 108}}, "visak": "ne čuva se"}
    assert c.post("/api/radiona3d/stanje", json=tijelo, headers=K).status_code == 200
    assert c.post("/api/radiona3d/slika/CH16", content=JPEG, headers=K).status_code == 200
    s = c.get("/api/radiona3d/stanje", headers=zag["posl"]).json()
    assert s["zauzetost"]["mjesta"]["T3"]["gb"] == "435" and s["kamere"]["CH16"]["radi"] and s["pogledi"]["CH10"]["yaw"] == 108
    assert "visak" not in s and s["primljeno"] and 0 <= s["starost_s"] < 5 and list(s["slike"]) == ["CH16"]
    r = c.get("/api/radiona3d/slika/CH16", headers=zag["vod"])
    assert r.status_code == 200 and r.content == JPEG and r.headers["content-type"] == "image/jpeg"
    assert c.get("/api/radiona3d/slika/CH07", headers=zag["vod"]).status_code == 404


def test_odbija_smece(okolina):
    c, _, mapa, r3 = okolina
    assert c.post("/api/radiona3d/stanje", content=b"nije json", headers=K).status_code == 400
    assert c.post("/api/radiona3d/stanje", json=[1, 2], headers=K).status_code == 400
    assert c.post("/api/radiona3d/slika/CH16", content=b"<html>", headers=K).status_code == 400      # nije JPEG
    assert c.post("/api/radiona3d/slika/..%2Fx", content=JPEG, headers=K).status_code in (400, 404)  # ime kamere
    assert c.post("/api/radiona3d/slika/CH16", content=b"\xff\xd8" + b"x" * r3.MAX_SLIKA, headers=K).status_code == 413
    assert c.put("/api/radiona3d/datoteka/zlo.html", content=b"<script>", headers=K).status_code == 400
    assert not [p for p in mapa.iterdir() if p.suffix != ".tmp"]


def test_datoteka_s_popisa(okolina):
    c, zag, _, _ = okolina
    assert c.get("/api/radiona3d/datoteka/okolica_1.wasm", headers=zag["vod"]).status_code == 404
    assert c.put("/api/radiona3d/datoteka/okolica_1.wasm", content=b"sken", headers=K).json() == {"ok": True, "velicina": 4}
    r = c.get("/api/radiona3d/datoteka/okolica_1.wasm", headers=zag["vod"])
    assert r.status_code == 200 and r.content == b"sken" and "private" in r.headers["cache-control"]
    assert c.get("/api/radiona3d/stanje", headers=zag["vod"]).json()["datoteke"] == ["okolica_1.wasm"]


def test_stranica_je_iz_repoa_i_zna_gdje_su_podaci(okolina, monkeypatch, tmp_path):
    c, zag, _, r3 = okolina
    r = c.get("/api/radiona3d/stranica", headers=zag["vod"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert 'window.RN_BAZA="/api/radiona3d"' in r.text and "<title>" in r.text
    monkeypatch.setattr(r3, "STRANICA", tmp_path / "nema.html")
    assert c.get("/api/radiona3d/stranica", headers=zag["vod"]).status_code == 404


def test_po_planu_bez_kamere(okolina, monkeypatch):
    """Kad kamere ne rade, 3D crta vozila po planu i GPS-u: u radu ili do 200 m od radione (Toni 08.12.2026.)."""
    from datetime import datetime, timezone
    from app import flota
    from app.models import Nalog, Operacija, RegistarVozila, StatusNaloga, Vozilo, Zadatak
    c, zag, _, r3 = okolina
    db = next(c.app.dependency_overrides[get_db]())
    meh = db.query(Korisnik).filter_by(korisnicko_ime="meh").one()
    vod = db.query(Korisnik).filter_by(korisnicko_ime="vod").one()
    #        GB     GPS m   mjerač teče   ručno „u radioni"
    red = [("314", 110, True, False),      # u radu, kod radione
           ("97", 150, False, False),      # samo kod radione
           ("45", 16800, True, False),     # mjerač teče, a GPS ga vidi 16,8 km dalje → nije u radioni
           ("441", 4200, False, False),    # ima nalog, ali je daleko
           ("235", None, True, False),     # prikolica bez GPS-a na kojoj se radi
           ("122", None, False, False),    # prikolica bez GPS-a, ne radi se → ne zna se gdje je
           ("276", 900, False, True)]      # ručno označeno da je u radioni (GPS griješi)
    for i, (gb, _u, radu, rucno) in enumerate(red):
        voz = Vozilo(gb=gb, registracija="ZG" + gb, marka="MAN", model="TGX"); db.add(voz); db.flush()
        n = Nalog(broj=f"RN-{i}", vozilo_id=voz.id, naslov="Kočnice", kreirao_id=vod.id,
                  status=StatusNaloga.otvoren, plan_rang=i, u_radioni_rucno=rucno)
        db.add(n); db.flush()
        op = Operacija(nalog_id=n.id, kategorija="KOČNICE", redoslijed=0); db.add(op); db.flush()
        z = Zadatak(operacija_id=op.id, opis="Obloge")
        if radu:
            z.radnici.append(meh); z.zapoceto = datetime.now(timezone.utc)
        db.add(z); db.flush()
    db.add(RegistarVozila(gb="314", vrsta="dizalica", kategorija="kamion"))
    db.add(RegistarVozila(gb="235", vrsta="šlepa", tip="PRIKLJUČNO VOZILO", kategorija="prikolica"))
    db.commit(); db.close()
    gps = {gb: u for gb, u, _r, _c in red}
    monkeypatch.setattr(flota, "udaljenost_od_radione", lambda gb: gps.get(str(gb)))
    monkeypatch.setitem(r3._plan_kes, "vozila", None)

    assert c.get("/api/radiona3d/plan").status_code == 401                       # bez prijave
    assert c.get("/api/radiona3d/plan", headers=K).status_code == 401            # ključ za slanje ne otvara gledanje
    assert c.get("/api/radiona3d/plan", headers=zag["meh"]).status_code == 403
    r = c.get("/api/radiona3d/plan", headers=zag["vod"]).json()
    v = {x["gb"]: x for x in r["vozila"]}
    assert [x["gb"] for x in r["vozila"]] == ["314", "235", "97", "276"]         # prvo u radu, pa po udaljenosti
    assert r["granicaM"] == 200 and v["314"]["radu"] and not v["97"]["radu"] and v["276"]["rucno"]
    assert v["314"]["tip"] == "dizalica" and v["235"]["kategorija"] == "prikolica" and v["97"]["tip"] == ""
    assert v["314"]["udaljenostM"] == 110 and v["235"]["udaljenostM"] is None
    assert v["314"]["nalog"]["ops"] == [{"naziv": "Obloge", "kat": "KOČNICE", "status": "radu", "mehanicari": ["meh"]}]
    # keš: drugi gledatelj unutar 30 s ne slaže plan ponovno
    monkeypatch.setattr(r3, "_vozila_po_planu", lambda db: 1 / 0)
    assert len(c.get("/api/radiona3d/plan", headers=zag["posl"]).json()["vozila"]) == 4


def test_slike_nisu_u_javnoj_mapi(monkeypatch, tmp_path):
    """/uploads se poslužuje bez prijave — sličice kamera ne smiju biti ispod nje."""
    from app.routers import radiona3d as r3
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "data" / "uploads"))
    m = r3._mapa()
    assert m == (tmp_path / "data" / "radiona3d").resolve() and m.is_dir()
    assert (tmp_path / "data" / "uploads").resolve() not in (m, *m.parents)
