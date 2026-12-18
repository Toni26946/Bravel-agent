"""Prijava preko Googlea (Toni 18.12.2026.): dodatni gumb uz staru prijavu. Ulazi SAMO Gmail adresa
upisana kod aktivnog korisnika; nepoznata adresa = 403 i nikad se ne stvara korisnik; potvrda se
provjerava na poslužitelju (potpis, aud, izdavatelj, rok, potvrđena adresa)."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import jwt  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import google_prijava, ogranicenje  # noqa: E402
from app.auth import hash_lozinka, kreiraj_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import Korisnik, Uloga  # noqa: E402

CID = "proba-123.apps.googleusercontent.com"


@pytest.fixture()
def portal(monkeypatch):
    from app.main import app
    monkeypatch.setattr(settings, "google_client_id", CID)
    monkeypatch.setattr(settings, "demo", False)
    ogranicenje._neuspjesi.clear()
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
        sef = Korisnik(ime="Šef", korisnicko_ime="sef", lozinka_hash=hash_lozinka("SefovaTajna9"), uloga=Uloga.voditelj)
        ana = Korisnik(ime="Ana Anić", korisnicko_ime="ana.anic", lozinka_hash="!", uloga=Uloga.skladistar,
                       google_email="ana.proba@gmail.com")
        bivsi = Korisnik(ime="Bivši", korisnicko_ime="bivsi", lozinka_hash="!", uloga=Uloga.radnik,
                         google_email="bivsi.proba@gmail.com", aktivan=False)
        db.add_all([sef, ana, bivsi])
        db.commit()
        H = {"Authorization": "Bearer " + kreiraj_token(sef)}
        ids = {"sef": sef.id, "ana": ana.id}
    yield TestClient(app), H, S, ids
    app.dependency_overrides.pop(get_db, None)
    ogranicenje._neuspjesi.clear()


def _google_kaze(monkeypatch, email, ime="Netko"):
    """Kao da je Google potvrdio ovu adresu (provjera potpisa ima svoj test niže)."""
    monkeypatch.setattr(google_prijava, "provjeri", lambda cred: {"email": email, "ime": ime} if cred == "valjana" else None)


def test_postavke_javno_daju_client_id(portal, monkeypatch):
    c, *_ = portal
    assert c.get("/api/auth/google-postavke").json() == {"client_id": CID}
    monkeypatch.setattr(settings, "google_client_id", "")
    assert c.get("/api/auth/google-postavke").json() == {"client_id": ""}
    assert c.post("/api/auth/google", json={"credential": "x"}).status_code == 503
    monkeypatch.setattr(settings, "google_client_id", CID)
    monkeypatch.setattr(settings, "demo", True)                    # demo (prodaja): bez prijave preko Googlea
    assert c.get("/api/auth/google-postavke").json() == {"client_id": ""}


def test_upisana_adresa_ulazi_i_dobiva_isti_racun(portal, monkeypatch):
    c, _, _, ids = portal
    _google_kaze(monkeypatch, "ana.proba@gmail.com")
    r = c.post("/api/auth/google", json={"credential": "valjana"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["korisnik"]["id"] == ids["ana"] and d["korisnik"]["uloga"] == "skladistar"
    ja = c.get("/api/auth/me", headers={"Authorization": "Bearer " + d["access_token"]}).json()
    assert ja["korisnicko_ime"] == "ana.anic"
    assert "google_email" not in ja                                # adresa se ne dijeli kroz popis/račun


def test_nepoznata_adresa_nema_pristup_i_ne_stvara_korisnika(portal, monkeypatch):
    c, _, S, _ = portal
    _google_kaze(monkeypatch, "netko.treci@gmail.com")
    r = c.post("/api/auth/google", json={"credential": "valjana"})
    assert r.status_code == 403 and "Nemaš pristup" in r.json()["detail"]
    r = c.post("/api/auth/google", json={"credential": "valjana"}, headers={"X-Jezik": "en"})
    assert r.status_code == 403 and "No access" in r.json()["detail"]
    with S() as db:
        assert db.query(Korisnik).count() == 3


def test_deaktiviran_racun_ne_ulazi(portal, monkeypatch):
    c, *_ = portal
    _google_kaze(monkeypatch, "bivsi.proba@gmail.com")
    assert c.post("/api/auth/google", json={"credential": "valjana"}).status_code == 403


def test_kriva_potvrda_je_401_i_stara_prijava_radi(portal, monkeypatch):
    c, *_ = portal
    _google_kaze(monkeypatch, "ana.proba@gmail.com")
    assert c.post("/api/auth/google", json={"credential": "kriva"}).status_code == 401
    assert c.post("/api/auth/google", json={"credential": ""}).status_code == 401
    assert c.post("/api/auth/google", json={"credential": "x" * 9000}).status_code == 422
    # stara prijava (korisničko ime + lozinka) ostaje
    assert c.post("/api/auth/login", data={"username": "sef", "password": "SefovaTajna9"}).status_code == 200


def test_previse_pokusaja_se_koci(portal, monkeypatch):
    c, *_ = portal
    _google_kaze(monkeypatch, "ana.proba@gmail.com")
    kodovi = [c.post("/api/auth/google", json={"credential": "kriva"}).status_code for _ in range(12)]
    assert kodovi[0] == 401 and kodovi[-1] == 429


def test_voditelj_upisuje_i_mice_adresu(portal, monkeypatch):
    c, H, S, ids = portal
    sef = ids["sef"]
    # samo Gmail adresa
    for kriva in ("nije adresa", "ime@bravel.hr", "a@b@gmail.com", "@gmail.com"):
        assert c.patch(f"/api/korisnici/{sef}", json={"google_email": kriva}, headers=H).status_code == 400, kriva
    # ista adresa ne može kod dva korisnika (velika/mala slova svejedno)
    assert c.patch(f"/api/korisnici/{sef}", json={"google_email": "Ana.Proba@Gmail.com"}, headers=H).status_code == 409
    r = c.patch(f"/api/korisnici/{sef}", json={"google_email": "  Sef.Proba@Gmail.com "}, headers=H)
    assert r.status_code == 200 and "google_email" not in r.json()
    d = c.get("/api/korisnici/google", headers=H).json()
    assert d["ukljuceno"] is True and d["adrese"][str(sef)] == "sef.proba@gmail.com"
    assert all("google_email" not in k for k in c.get("/api/korisnici", headers=H).json())
    _google_kaze(monkeypatch, "sef.proba@gmail.com")
    assert c.post("/api/auth/google", json={"credential": "valjana"}).json()["korisnik"]["id"] == sef
    # druga izmjena ne dira adresu; "" je miče
    c.patch(f"/api/korisnici/{sef}", json={"telefon": "099"}, headers=H)
    assert c.get("/api/korisnici/google", headers=H).json()["adrese"][str(sef)] == "sef.proba@gmail.com"
    assert c.patch(f"/api/korisnici/{sef}", json={"google_email": ""}, headers=H).status_code == 200
    assert str(sef) not in c.get("/api/korisnici/google", headers=H).json()["adrese"]
    assert c.post("/api/auth/google", json={"credential": "valjana"}).status_code == 403


def test_adrese_vidi_samo_voditelj(portal):
    c, _, S, ids = portal
    with S() as db:
        tok = kreiraj_token(db.get(Korisnik, ids["ana"]))
    assert c.get("/api/korisnici/google", headers={"Authorization": "Bearer " + tok}).status_code == 403
    assert c.get("/api/korisnici/google").status_code == 401
    assert c.patch(f"/api/korisnici/{ids['ana']}", json={"google_email": "x.y@gmail.com"},
                   headers={"Authorization": "Bearer " + tok}).status_code == 403


# --- provjera same potvrde (pravi RS256 potpis, lažni Googleov ključ) -----------------------------
@pytest.fixture()
def kljucevi(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric import rsa
    monkeypatch.setattr(settings, "google_client_id", CID)
    monkeypatch.setattr(settings, "demo", False)
    nas = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    tudji = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class _Kljuc:
        key = nas.public_key()

    class _Jwk:
        def get_signing_key_from_jwt(self, _):
            return _Kljuc()

    monkeypatch.setattr(google_prijava, "_jwk", _Jwk())
    return nas, tudji


def _potvrda(kljuc, **izmjene):
    sad = int(time.time())
    c = {"iss": "https://accounts.google.com", "aud": CID, "sub": "1", "iat": sad, "exp": sad + 600,
         "email": "Ana.Proba@Gmail.com", "email_verified": True, "name": "Ana Anić"}
    c.update(izmjene)
    return jwt.encode({k: v for k, v in c.items() if v is not None}, kljuc, algorithm="RS256")


def test_valjana_potvrda(kljucevi):
    nas, _ = kljucevi
    assert google_prijava.provjeri(_potvrda(nas)) == {"email": "ana.proba@gmail.com", "ime": "Ana Anić"}
    assert google_prijava.provjeri(_potvrda(nas, iss="accounts.google.com", email_verified="true"))["email"] == "ana.proba@gmail.com"


def test_odbijene_potvrde(kljucevi):
    nas, tudji = kljucevi
    sad = int(time.time())
    assert google_prijava.provjeri(_potvrda(tudji)) is None                               # krivi potpis
    assert google_prijava.provjeri(_potvrda(nas, aud="tudja-aplikacija")) is None         # potvrda za drugu aplikaciju
    assert google_prijava.provjeri(_potvrda(nas, iss="https://zli.example")) is None      # nije Google
    assert google_prijava.provjeri(_potvrda(nas, exp=sad - 3600, iat=sad - 7200)) is None  # istekla
    assert google_prijava.provjeri(_potvrda(nas, email_verified=False)) is None           # adresa nije potvrđena
    assert google_prijava.provjeri(_potvrda(nas, email="ana@bravel.hr")) is None          # nije Gmail
    assert google_prijava.provjeri(_potvrda(nas, sub=None)) is None                       # nepotpuna
    assert google_prijava.provjeri("nije.jwt") is None
    assert google_prijava.provjeri(jwt.encode({"aud": CID}, "tajna", algorithm="HS256")) is None   # krivi algoritam
