"""Prijava i podaci o trenutnom korisniku."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..aktivnost import zabiljezi_viden
from ..auth import hash_lozinka, kreiraj_token, provjeri_lozinku, trenutni_korisnik
from ..config import settings
from ..database import get_db
from ..models import Korisnik
from ..ogranicenje import klijent_ip, ocisti, provjeri, zabiljezi_neuspjeh
from ..schemas import GooglePrijava, KorisnikOut, PromjenaLozinke, PrvaLozinka, Token

router = APIRouter(prefix="/auth", tags=["auth"])

# Ograničenje prijave: najviše 10 neuspjelih pokušaja po IP-u unutar 5 minuta.
_MAKS_PRIJAVA = 10
_PROZOR_S = 300
# Lažni hash da provjera lozinke traje jednako i kad korisnik ne postoji
# (sprječava otkrivanje postojanja korisnika mjerenjem vremena).
_LAZNI_HASH = "$2b$12$abcdefghijklmnopqrstuuXqZ7Yy0aB1cD2eF3gH4iJ5kL6mN7oP8"


@router.post("/login", response_model=Token)
def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    kljuc = klijent_ip(request)
    provjeri(kljuc, _MAKS_PRIJAVA, _PROZOR_S)

    korisnik = (
        db.query(Korisnik)
        .filter(Korisnik.korisnicko_ime == form.username)
        .first()
    )
    valjana = provjeri_lozinku(form.password, korisnik.lozinka_hash if korisnik else _LAZNI_HASH)
    if not korisnik or not valjana:
        zabiljezi_neuspjeh(kljuc, _PROZOR_S)
        raise HTTPException(status_code=401, detail="Pogrešno korisničko ime ili lozinka")
    if not korisnik.aktivan:
        raise HTTPException(status_code=403, detail="Korisnički račun je deaktiviran")
    ocisti(kljuc)
    zabiljezi_viden(db, korisnik)
    return Token(access_token=kreiraj_token(korisnik), korisnik=KorisnikOut.model_validate(korisnik))


# --- Prijava preko Googlea (Toni 18.12.2026.) — dodatni gumb; stara prijava ostaje -------------
@router.get("/google-postavke")
def google_postavke():
    """Javno: client ID za Googleov gumb na ekranu prijave (prazno = gumba nema). Nije tajna."""
    from .. import google_prijava
    return {"client_id": google_prijava.client_id()}


@router.post("/google", response_model=Token)
def login_google(zahtjev: GooglePrijava, request: Request, db: Session = Depends(get_db)):
    """Googleova potpisana potvrda → naš obični token, ali SAMO za Gmail adresu koja je već upisana
    kod aktivnog korisnika (Šifrarnik → Radnici). Nepoznata adresa = 403; nikad se ne stvara korisnik."""
    from sqlalchemy import func

    from .. import google_prijava
    if not google_prijava.ukljuceno():
        raise HTTPException(status_code=503, detail="Prijava preko Googlea nije uključena.")
    kljuc = klijent_ip(request)
    provjeri(kljuc, _MAKS_PRIJAVA, _PROZOR_S)
    tko = google_prijava.provjeri(zahtjev.credential)
    if not tko:
        zabiljezi_neuspjeh(kljuc, _PROZOR_S)
        raise HTTPException(status_code=401, detail="Prijava preko Googlea nije uspjela.")
    korisnik = (db.query(Korisnik).filter(func.lower(Korisnik.google_email) == tko["email"])
                .order_by(Korisnik.aktivan.desc(), Korisnik.id).first())
    if not korisnik or not korisnik.aktivan:
        zabiljezi_neuspjeh(kljuc, _PROZOR_S)
        print("[GOOGLE] odbijena adresa koja nije na popisu korisnika", flush=True)
        raise HTTPException(status_code=403, detail="Nemaš pristup. Ova Gmail adresa nije na popisu korisnika.")
    ocisti(kljuc)
    zabiljezi_viden(db, korisnik)
    return Token(access_token=kreiraj_token(korisnik), korisnik=KorisnikOut.model_validate(korisnik))


class DemoUlazIn(BaseModel):
    uloga: str = "voditelj"


@router.post("/demo-ulaz", response_model=Token)
def demo_ulaz(p: DemoUlazIn, db: Session = Depends(get_db)):
    """SAMO DEMO instanca (prodaja, Toni 16.12.2026.): ulaz bez lozinke kao demo korisnik odabrane
    uloge — demo se otvara odmah kao voditelj, a izbornik „Prikaži kao" mijenja ulogu.
    Na živom portalu (DEMO nije postavljen) ove rute NEMA (404) i ulazi se samo prijavom."""
    if not settings.demo:
        raise HTTPException(status_code=404)
    from ..demo import VULKANIZER, prijave
    if p.uloga == "vulkanizer":      # demo ekrana Gume: radnik kojem je dodijeljen modul /gume
        ime = VULKANIZER
    else:
        ime = next((k["korisnicko_ime"] for k in prijave()["korisnici"] if k["uloga"] == p.uloga), None)
    korisnik = db.query(Korisnik).filter(Korisnik.korisnicko_ime == ime).first() if ime else None
    if not korisnik or not korisnik.aktivan:
        raise HTTPException(status_code=404)
    zabiljezi_viden(db, korisnik)
    return Token(access_token=kreiraj_token(korisnik), korisnik=KorisnikOut.model_validate(korisnik))


@router.get("/me", response_model=KorisnikOut)
def me(korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    zabiljezi_viden(db, korisnik)
    return korisnik


class JezikIn(BaseModel):
    jezik: str


@router.post("/jezik", status_code=204)
def postavi_jezik(p: JezikIn, korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)):
    """Jezik odabran u aplikaciji — na njemu korisnik dobiva i push/WhatsApp obavijesti
    (Toni 07.12.2026.: na odabranom jeziku mora biti SVE)."""
    from ..poruke import SVI_JEZICI
    j = (p.jezik or "").strip().lower()
    if j not in SVI_JEZICI:
        raise HTTPException(status_code=400, detail="Nepoznat jezik")
    if korisnik.id and korisnik.jezik != j:
        korisnik.jezik = j
        db.add(korisnik)
        db.commit()


@router.post("/promijeni-lozinku", status_code=204)
def promijeni_lozinku(
    podaci: PromjenaLozinke,
    korisnik: Korisnik = Depends(trenutni_korisnik),
    db: Session = Depends(get_db),
):
    if not provjeri_lozinku(podaci.stara_lozinka, korisnik.lozinka_hash):
        raise HTTPException(status_code=400, detail="Trenutna lozinka nije točna")
    korisnik.lozinka_hash = hash_lozinka(podaci.nova_lozinka)
    korisnik.lozinka_vidljiva = None   # osobnu lozinku korisnika ne čuvamo (vidi lozinke_vidljive.py)
    korisnik.mora_promijeniti_lozinku = False
    db.commit()


@router.post("/prva-lozinka", status_code=204)
def prva_lozinka(
    podaci: PrvaLozinka,
    korisnik: Korisnik = Depends(trenutni_korisnik),
    db: Session = Depends(get_db),
):
    """Novi račun ima privremenu lozinku koju zna i onaj tko ga je otvorio → pri prvoj prijavi
    korisnik postavlja SVOJU. Dok to ne napravi, ostatak aplikacije mu je zatvoren
    (vidi auth.trenutni_korisnik). Radi samo dok je zastavica postavljena."""
    if not korisnik.mora_promijeniti_lozinku:
        raise HTTPException(status_code=400, detail="Lozinka je već postavljena")
    if provjeri_lozinku(podaci.nova_lozinka, korisnik.lozinka_hash):
        raise HTTPException(status_code=400, detail="Nova lozinka mora biti drugačija od privremene")
    korisnik.lozinka_hash = hash_lozinka(podaci.nova_lozinka)
    korisnik.lozinka_vidljiva = None
    korisnik.mora_promijeniti_lozinku = False
    db.commit()
