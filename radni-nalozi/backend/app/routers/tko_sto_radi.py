"""👥 Tko što radi — dvije rute (Toni 08.12.2026.).

- `GET /api/aktivnost/tko-sto-radi` — SAMO Flota OS (servisni ključ `X-Servis-Kljuc`): sirovi brojevi
  iz naše baze (vidi app/aktivnost.py). Statuse računa Flota, na jednom mjestu.
- `GET /api/tko-sto-radi` — svaki prijavljeni korisnik: Flotin gotov izračun (isti podatak kao na
  Floti), dohvaćen servisnim ključem `X-Service-Key`. Uloge se uređuju u Flota OS-u.
"""
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import aktivnost
from ..auth import SERVIS_KORISNIK, trenutni_korisnik
from ..config import settings
from ..database import get_db
from ..models import Korisnik

router = APIRouter(tags=["tko-sto-radi"])

_KES: dict = {"t": 0.0, "d": None}
_KES_S = 30


@router.get("/aktivnost/tko-sto-radi")
def sirovo(korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)) -> dict:
    if korisnik.korisnicko_ime != SERVIS_KORISNIK:
        raise HTTPException(status_code=403, detail="Nemate ovlasti")
    return aktivnost.izracunaj(db)


def smije_tonijeve_zadatke(k: Korisnik) -> bool:
    """„Tonijevi zadaci — Bravel" vide SAMO Toni i tata (config: korisnička imena ili puno ime)."""
    imena = {x.strip().lower() for x in settings.tonijevi_zadaci_korisnici.split(",") if x.strip()}
    puna = {" ".join(x.split()).lower() for x in settings.tonijevi_zadaci_imena.split(",") if x.strip()}
    return bool(k and k.aktivan and ((k.korisnicko_ime or "").lower() in imena
                                     or " ".join((k.ime or "").split()).lower() in puna))


@router.get("/tko-sto-radi/tonijevi-zadaci")
async def tonijevi_zadaci(osvjezi: bool = False, korisnik: Korisnik = Depends(trenutni_korisnik)) -> dict:
    if not smije_tonijeve_zadatke(korisnik):
        raise HTTPException(status_code=403, detail="Nemate ovlasti")
    if not settings.flota_service_key:
        raise HTTPException(status_code=503, detail="Veza s Flota OS-om nije postavljena")
    try:
        async with httpx.AsyncClient(base_url=settings.flota_api_base, timeout=25) as c:
            r = await c.get("/api/tko-sto-radi/tonijevi-zadaci", params={"osvjezi": "true"} if osvjezi else None,
                            headers={"X-Service-Key": settings.flota_service_key, "X-Za-Korisnika": "ok"})
        r.raise_for_status()
        return r.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="Flota OS trenutno nije dostupan")


@router.get("/tko-sto-radi")
async def pregled(osvjezi: bool = False, _: Korisnik = Depends(trenutni_korisnik)) -> dict:
    if not osvjezi and _KES["d"] is not None and time.time() - _KES["t"] < _KES_S:
        return _KES["d"]
    if not settings.flota_service_key:
        raise HTTPException(status_code=503, detail="Veza s Flota OS-om nije postavljena")
    try:
        async with httpx.AsyncClient(base_url=settings.flota_api_base, timeout=25) as c:
            r = await c.get("/api/tko-sto-radi", params={"osvjezi": "true"} if osvjezi else None,
                            headers={"X-Service-Key": settings.flota_service_key})
        r.raise_for_status()
        d = r.json()
    except Exception:  # noqa: BLE001
        if _KES["d"] is not None:
            return {**_KES["d"], "zastarjelo": True}
        raise HTTPException(status_code=503, detail="Flota OS trenutno nije dostupan")
    _KES.update(t=time.time(), d=d)
    return d
