"""Poveznica za postavljanje lozinke (Toni 04.12.2026.).

Vlasnik novom korisniku napravi jednokratnu poveznicu (vrijedi 48 h) i po želji je odmah
pošalje na WhatsApp (Bravelov broj, preko bravel-agenta, odobreni predložak — radi i za
broj koji nam nikad nije pisao). Korisnik na poveznici sam upiše lozinku; lozinka nikad
ne ide porukom i nitko je ne vidi.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import hash_lozinka, zahtijevaj_ai_poslovodja
from ..database import get_db
from ..models import Korisnik, PoveznicaLozinke

router = APIRouter(tags=["poveznica-lozinke"])
samo_vlasnik = zahtijevaj_ai_poslovodja()
TRAJANJE = timedelta(hours=48)


def _sad() -> datetime:
    return datetime.now(timezone.utc)


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _hash(oznaka: str) -> str:
    return hashlib.sha256((oznaka or "").strip().encode()).hexdigest()


def _vazeca(db: Session, oznaka: str) -> PoveznicaLozinke:
    p = db.query(PoveznicaLozinke).filter(PoveznicaLozinke.oznaka_hash == _hash(oznaka)).first() if oznaka else None
    if p is None or p.iskoristena is not None or _utc(p.vrijedi_do) < _sad() or not p.korisnik or not p.korisnik.aktivan:
        raise HTTPException(status_code=404, detail="Poveznica ne vrijedi (iskorištena ili istekla). Javi se Toniju za novu.")
    return p


class PoveznicaIn(BaseModel):
    broj: str | None = Field(default=None, max_length=30)   # WhatsApp broj; prazno = samo poveznica


def _posalji_wa(ime: str, broj: str, poruka: str) -> dict:
    from ..config import settings
    if not (settings.dispecer_wa_on and settings.bravel_agent_url and settings.bravel_agent_kljuc):
        return {"poslano": False, "razlog": "WhatsApp slanje je isključeno"}
    body = {"vozac": ime, "broj": broj, "poruka": poruka}
    test = (settings.dispecer_test_broj or "").strip()
    if test:
        body["vozac"], body["broj"] = "test", test
    try:
        import httpx
        r = httpx.post(f"{settings.bravel_agent_url.rstrip('/')}/api/vozac/nalog", json=body,
                       headers={"X-Api-Key": settings.bravel_agent_kljuc}, timeout=15)
        ok = r.status_code < 300 and bool(r.json().get("ok"))
        return {"poslano": True, "test_broj": bool(test)} if ok else {"poslano": False, "razlog": f"bravel-agent {r.status_code}: {r.text[:200]}"}
    except Exception as e:  # noqa: BLE001
        return {"poslano": False, "razlog": str(e)}


@router.post("/korisnici/{korisnik_id}/poveznica-lozinke")
def napravi(korisnik_id: int, p: PoveznicaIn, request: Request, db: Session = Depends(get_db),
            vlasnik: Korisnik = Depends(samo_vlasnik)):
    """Nova poveznica (stare neiskorištene istog korisnika prestaju vrijediti)."""
    from ..config import settings
    k = db.get(Korisnik, korisnik_id)
    if not k or not k.aktivan:
        raise HTTPException(status_code=404, detail="Korisnik ne postoji ili nije aktivan")
    for stara in db.query(PoveznicaLozinke).filter(PoveznicaLozinke.korisnik_id == k.id,
                                                   PoveznicaLozinke.iskoristena.is_(None)).all():
        stara.vrijedi_do = _sad()
    oznaka = secrets.token_urlsafe(24)
    db.add(PoveznicaLozinke(korisnik_id=k.id, oznaka_hash=_hash(oznaka), vrijedi_do=_sad() + TRAJANJE,
                            kreirao=vlasnik.ime))
    db.commit()
    baza = (settings.javni_url or str(request.base_url)).rstrip("/")
    url = f"{baza}/lozinka/{oznaka}"
    out = {"url": url, "korisnicko_ime": k.korisnicko_ime, "vrijedi_sati": int(TRAJANJE.total_seconds() // 3600)}
    if p.broj:
        poruka = (f"Toni ti je otvorio pristup Radnim nalozima Bravela. Korisničko ime: {k.korisnicko_ime}. "
                  f"Lozinku si postavi ovdje (vrijedi 48 h): {url} — nakon toga se prijavljuješ na {baza}")
        out["whatsapp"] = _posalji_wa(k.ime, p.broj, poruka)
    return out


@router.get("/auth/lozinka/{oznaka}")
def provjeri(oznaka: str, db: Session = Depends(get_db)):
    p = _vazeca(db, oznaka)
    return {"ime": p.korisnik.ime, "korisnicko_ime": p.korisnik.korisnicko_ime}


class LozinkaIn(BaseModel):
    lozinka: str = Field(min_length=8, max_length=128)


@router.post("/auth/lozinka/{oznaka}")
def postavi(oznaka: str, p: LozinkaIn, db: Session = Depends(get_db)):
    pov = _vazeca(db, oznaka)
    k = pov.korisnik
    k.lozinka_hash = hash_lozinka(p.lozinka)
    k.lozinka_vidljiva = None   # osobnu lozinku ne čuvamo (kao kod promjene lozinke)
    k.mora_promijeniti_lozinku = False
    pov.iskoristena = _sad()
    db.commit()
    return {"ok": True, "korisnicko_ime": k.korisnicko_ime}
