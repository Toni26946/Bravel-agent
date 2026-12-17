"""Lozinke korisnika vidljive VLASNIKU (Toni, 01.12.2026.: „da mogu vidjeti šifre od portala").

Prijava i dalje ide preko bcrypt hasha (`lozinka_hash`). Uz njega se čuva i ŠIFRIRANA kopija
lozinke koju je postavio portal (novi korisnik, uvoz, „Postavi novu lozinku") — šifrirana
ključem izvedenim iz JWT tajne servera (Fernet), nikad u čistom tekstu u bazi.

Kad korisnik SAM promijeni lozinku (Profil), kopija se briše — njegovu osobnu lozinku ne
čuvamo; vlasnik mu po potrebi postavi novu.

Za stare račune (prije ove izmjene) jednokratno se provjeri jesu li još na nekoj od poznatih
zadanih lozinki (radnik123 i lozinke iz okoline) pa se te upišu.
"""
from __future__ import annotations

import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from .models import Korisnik

log = logging.getLogger("lozinke_vidljive")

KLJUC_BACKFILL = "lozinke_vidljive_backfill_v1"


def _fernet() -> Fernet:
    from .config import jwt_secret
    kljuc = hashlib.sha256(("lozinke-vidljive:" + jwt_secret()).encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(kljuc))


def sifriraj(lozinka: str) -> str:
    return _fernet().encrypt(lozinka.encode("utf-8")).decode("ascii")


def desifriraj(sifrat: str | None) -> str | None:
    if not sifrat:
        return None
    try:
        return _fernet().decrypt(sifrat.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None   # promijenjena tajna servera → kopija neupotrebljiva


def zapamti(k: Korisnik, lozinka: str | None) -> None:
    """Postavi šifriranu kopiju (None = obriši)."""
    k.lozinka_vidljiva = sifriraj(lozinka) if lozinka else None


def _kandidati() -> list[str]:
    from .config import settings
    # Samo javno poznata zadana lozinka novih radnika + lozinke iz okoline (bez upisanih u kodu).
    from .routers.korisnici import STARA_ZADANA_LOZINKA
    lista = [STARA_ZADANA_LOZINKA]
    if settings.seed_admin_password:
        lista.append(settings.seed_admin_password)
    if settings.vlasnik_lozinka:
        lista.append(settings.vlasnik_lozinka)
    vidjeno: list[str] = []
    for x in lista:
        if x and x not in vidjeno:
            vidjeno.append(x)
    return vidjeno


def jednokratno_prepoznaj_zadane(db: Session) -> int:
    """Za račune bez kopije provjeri poznate zadane lozinke (bcrypt) i upiši pogođenu.
    Guardano postavkom — radi jednom. Vraća broj prepoznatih."""
    from .auth import provjeri_lozinku
    from .norme import get_postavka, set_postavka
    if get_postavka(db, KLJUC_BACKFILL):
        return 0
    kandidati = _kandidati()
    n = 0
    for k in db.query(Korisnik).filter(Korisnik.lozinka_vidljiva.is_(None)).all():
        h = k.lozinka_hash or ""
        if not h.startswith("$2"):
            continue   # „!"/„x" = prijava lozinkom nije moguća
        for kand in kandidati:
            if provjeri_lozinku(kand, h):
                zapamti(k, kand)
                n += 1
                break
    set_postavka(db, KLJUC_BACKFILL, "1")
    db.commit()
    log.info("Lozinke vidljive vlasniku: prepoznato %d zadanih lozinki.", n)
    return n


def pokreni_u_pozadini() -> None:
    """bcrypt provjere traju (~0,2 s svaka) → ne kočiti pokretanje servera."""
    import threading

    def _radi():
        from .database import SessionLocal
        try:
            with SessionLocal() as db:
                jednokratno_prepoznaj_zadane(db)
        except Exception:
            log.exception("Prepoznavanje zadanih lozinki nije uspjelo")

    threading.Thread(target=_radi, daemon=True).start()
