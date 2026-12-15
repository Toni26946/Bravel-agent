"""Noćni test portala (06.12.2026.): prijava GitHubovim OIDC tokenom, račun smije SAMO čitati."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.auth import provjeri_lozinku  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import Korisnik  # noqa: E402

DOBRE = {
    "repository": "Toni26946/Bravel-agent", "ref": "refs/heads/main", "event_name": "schedule",
    "workflow_ref": "Toni26946/Bravel-agent/.github/workflows/rn-nocni-test.yml@refs/heads/main",
    "run_id": "123",
}


@pytest.fixture()
def klijent(monkeypatch):
    from app.main import app
    from app.routers import nocni_test as nt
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
    monkeypatch.setattr(nt, "_provjeri_github_token", lambda t: nt._provjeri_tvrdnje(dict(DOBRE)))
    yield TestClient(app), S
    app.dependency_overrides.pop(get_db, None)


def test_tvrdnje_samo_nas_repo_main_i_workflow():
    from app.routers import nocni_test as nt
    assert nt._provjeri_tvrdnje(dict(DOBRE))
    assert nt._provjeri_tvrdnje({**DOBRE, "event_name": "workflow_dispatch"})
    for krivo in ({"repository": "netko/drugi"}, {"ref": "refs/heads/grana"}, {"event_name": "pull_request"},
                  {"workflow_ref": "Toni26946/Bravel-agent/.github/workflows/drugi.yml@refs/heads/main"}):
        with pytest.raises(HTTPException) as e:
            nt._provjeri_tvrdnje({**DOBRE, **krivo})
        assert e.value.status_code == 403


def test_smece_umjesto_github_tokena_je_401():
    from app.routers import nocni_test as nt
    with pytest.raises(HTTPException) as e:
        nt._provjeri_github_token("ovo-nije-jwt-token-uopce")
    assert e.value.status_code == 401


def test_prijava_cita_ali_ne_pise(klijent):
    c, S = klijent
    r = c.post("/api/auth/nocni-test", json={"token": "x" * 40})
    assert r.status_code == 200, r.text
    H = {"Authorization": "Bearer " + r.json()["access_token"]}
    me = c.get("/api/auth/me", headers=H)
    assert me.status_code == 200 and me.json()["korisnicko_ime"] == "nocni-test"
    # svaka izmjena odbijena — i ruta koja traži prijavu i bilo koja druga
    for metoda, put in (("post", "/api/auth/promijeni-lozinku"), ("post", "/api/nalozi"),
                        ("patch", "/api/korisnici/1"), ("delete", "/api/nalozi/1")):
        rr = c.request(metoda.upper(), put, headers=H, json={})
        assert rr.status_code == 403, (put, rr.status_code)
    db = S()
    k = db.query(Korisnik).filter(Korisnik.korisnicko_ime == "nocni-test").one()
    assert not k.prijavljuje_se and not k.radi_na_nalozima and k.telefon is None
    assert "/plan" in k.moduli and not provjeri_lozinku("!", k.lozinka_hash)


def test_racun_nocnog_testa_ne_pise_ni_obicnim_tokenom(klijent):
    """I da netko izda običan token za nocni-test, trenutni_korisnik odbija izmjene."""
    c, S = klijent
    c.post("/api/auth/nocni-test", json={"token": "x" * 40})
    from app.auth import kreiraj_token
    db = S()
    k = db.query(Korisnik).filter(Korisnik.korisnicko_ime == "nocni-test").one()
    H = {"Authorization": "Bearer " + kreiraj_token(k)}
    assert c.get("/api/auth/me", headers=H).status_code == 200
    assert c.post("/api/auth/promijeni-lozinku", headers=H,
                  json={"stara_lozinka": "a", "nova_lozinka": "bbbbbbbb"}).status_code == 403


def _par_kljuceva():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    pk = Ed25519PrivateKey.generate()
    javni = pk.public_key().public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return pk, javni


def _izjava(pk, trajanje_s=120, publika="bravel-radni-nalozi-claude"):
    import time
    import jwt
    sad = int(time.time())
    return jwt.encode({"aud": publika, "iat": sad, "exp": sad + trajanje_s, "sub": "claude"}, pk, algorithm="EdDSA")


def test_claude_provjera_samo_cita(klijent, monkeypatch):
    from app.routers import nocni_test as nt
    pk, javni = _par_kljuceva()
    monkeypatch.setattr(nt, "CLAUDE_JAVNI_KLJUC", javni)
    c, S = klijent
    r = c.post("/api/auth/claude-provjera", json={"token": _izjava(pk)})
    assert r.status_code == 200, r.text
    H = {"Authorization": "Bearer " + r.json()["access_token"]}
    assert c.get("/api/auth/me", headers=H).json()["korisnicko_ime"] == "nocni-test"
    for metoda, put in (("post", "/api/nalozi"), ("patch", "/api/korisnici/1"), ("delete", "/api/nalozi/1")):
        assert c.request(metoda.upper(), put, headers=H, json={}).status_code == 403, put


def test_claude_provjera_odbija_krivo(klijent, monkeypatch):
    from app.routers import nocni_test as nt
    pk, javni = _par_kljuceva()
    drugi, _ = _par_kljuceva()
    monkeypatch.setattr(nt, "CLAUDE_JAVNI_KLJUC", javni)
    c, _S = klijent
    for tok in (_izjava(drugi), _izjava(pk, trajanje_s=3600), _izjava(pk, publika="drugo"), "x" * 40):
        assert c.post("/api/auth/claude-provjera", json={"token": tok}).status_code == 401


def test_claude_pogled_kao_mehanicar_samo_cita_i_nista_ne_mijenja_u_bazi(klijent, monkeypatch):
    """Živa provjera onoga što vidi MEHANIČAR: isti račun, uloga radnik samo za trajanja zahtjeva."""
    from app.models import Uloga
    from app.routers import nocni_test as nt
    pk, javni = _par_kljuceva()
    monkeypatch.setattr(nt, "CLAUDE_JAVNI_KLJUC", javni)
    c, S = klijent
    r = c.post("/api/auth/claude-provjera", json={"token": _izjava(pk), "kao": "radnik"})
    assert r.status_code == 200, r.text
    H = {"Authorization": "Bearer " + r.json()["access_token"]}
    ja = c.get("/api/auth/me", headers=H).json()
    assert ja["korisnicko_ime"] == "nocni-test" and ja["uloga"] == "radnik" and not ja.get("moduli")
    # mehaničar NE smije u skladište ni u popis korisnika — a i dalje ništa ne smije mijenjati
    assert c.get("/api/narudzbe", headers=H).status_code == 403
    assert c.get("/api/skladiste/za-potvrdu", headers=H).status_code == 403
    assert c.get("/api/nalozi", headers=H).status_code == 200
    for metoda, put in (("post", "/api/nalozi"), ("post", "/api/narudzbe/nalog/1"), ("delete", "/api/nalozi/1")):
        assert c.request(metoda.upper(), put, headers=H, json={}).status_code == 403, put
    # u bazi je račun i dalje voditelj koji samo čita (uloga se nije spremila), nema novog korisnika
    db = S()
    svi = db.query(Korisnik).all()
    assert [(k.korisnicko_ime, k.uloga) for k in svi] == [("nocni-test", Uloga.voditelj)]
    db.close()
    # obična prijava (bez „kao") i dalje vidi kao voditelj
    r2 = c.post("/api/auth/claude-provjera", json={"token": _izjava(pk)})
    H2 = {"Authorization": "Bearer " + r2.json()["access_token"]}
    assert c.get("/api/auth/me", headers=H2).json()["uloga"] == "voditelj"
    assert c.get("/api/narudzbe", headers=H2).status_code == 200


def test_claude_pogled_kao_odbija_druge_uloge_i_tudje_tokene(klijent, monkeypatch):
    import jwt
    from app.auth import hash_lozinka
    from app.config import jwt_secret, settings
    from app.models import Uloga
    from app.routers import nocni_test as nt
    pk, javni = _par_kljuceva()
    monkeypatch.setattr(nt, "CLAUDE_JAVNI_KLJUC", javni)
    c, S = klijent
    for kao in ("voditelj", "skladistar", "poslovodja", "vozac", "svasta"):
        assert c.post("/api/auth/claude-provjera", json={"token": _izjava(pk), "kao": kao}).status_code == 400, kao
    # token s „kao" koji NIJE token žive provjere (nema „ro" ili je drugi korisnik) ne vrijedi
    db = S()
    meh = Korisnik(ime="Pravi", korisnicko_ime="pravi", lozinka_hash=hash_lozinka("x"), uloga=Uloga.radnik)
    db.add(meh)
    db.commit()
    mid = meh.id
    nocni = nt.osiguraj_korisnika(db).id
    db.close()
    for tijelo in ({"sub": str(mid), "kao": "voditelj"}, {"sub": str(mid), "kao": "radnik", "ro": True},
                   {"sub": str(nocni), "kao": "radnik"}, {"sub": str(nocni), "kao": "voditelj", "ro": True}):
        tok = jwt.encode(tijelo, jwt_secret(), algorithm=settings.jwt_algorithm)
        assert c.get("/api/auth/me", headers={"Authorization": "Bearer " + tok}).status_code == 401, tijelo


def test_nije_u_evidenciji():
    from app.config import settings
    bez = {x.strip() for x in settings.evidencija_bez.split(",")}
    assert {"nocni-test", "darko.jendris", "velimir.jendris"} <= bez
