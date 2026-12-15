"""Noćni test portala (06.12.2026.): GitHub Action svaku noć prođe cijeli živi portal.

Prijava BEZ lozinke i bez tajni: Action pošalje GitHubov potpisani OIDC token, mi
provjerimo potpis (javni ključevi GitHuba) i da dolazi baš iz našeg repoa, s grane
main i iz workflowa rn-nocni-test.yml. Tada izdamo kratki token za račun
„nocni-test" koji smije SAMO ČITATI: svaki POST/PUT/PATCH/DELETE s tim tokenom
odbija middleware u main.py (i trenutni_korisnik), pa test ne može ništa spremiti
ni okinuti WhatsApp/Telegram poruku.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import NOCNI_KORISNIK
from ..config import jwt_secret, settings
from ..database import get_db
from ..models import Korisnik, Uloga

router = APIRouter(tags=["nocni-test"])

GITHUB_IZDAVAC = "https://token.actions.githubusercontent.com"
GITHUB_JWKS = GITHUB_IZDAVAC + "/.well-known/jwks"
PUBLIKA = "bravel-radni-nalozi"
REPO = "Toni26946/Bravel-agent"
WORKFLOW = f"{REPO}/.github/workflows/rn-nocni-test.yml@refs/heads/main"
# Satna provjera nesklada mehaničar ↔ Plan (08.12.2026.) — isti račun, isto samo čitanje.
WORKFLOWI = (WORKFLOW, f"{REPO}/.github/workflows/rn-nesklad.yml@refs/heads/main")
TRAJANJE = timedelta(minutes=45)
# Što test vidi: sve kartice voditelja + Plan, Imenik i Valjci (moduli = allow-lista).
MODULI = ["/izbornik", "/vozila-u-radu", "/nalozi", "/izasli", "/skladiste", "/skladiste/dashboard",
          "/zaduzenja", "/prikapcanje", "/vozaci", "/slobodni-vozaci", "/alat-radnika", "/radnici",
          "/pregledi", "/steta", "/plan", "/imenik", "/valjci"]

_jwks_klijent = None


def _provjeri_github_token(token: str) -> dict:
    """Potpis + izdavač + publika + repo/grana/workflow. Greška → 401."""
    global _jwks_klijent
    try:
        if _jwks_klijent is None:
            _jwks_klijent = jwt.PyJWKClient(GITHUB_JWKS, cache_keys=True, lifespan=3600)
        kljuc = _jwks_klijent.get_signing_key_from_jwt(token)
        c = jwt.decode(token, kljuc.key, algorithms=["RS256"], audience=PUBLIKA, issuer=GITHUB_IZDAVAC)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=401, detail=f"GitHub token ne vrijedi: {type(e).__name__}")
    return _provjeri_tvrdnje(c)


def _provjeri_tvrdnje(c: dict) -> dict:
    if (c.get("repository") != REPO or c.get("ref") != "refs/heads/main"
            or c.get("workflow_ref") not in WORKFLOWI
            or c.get("event_name") not in ("schedule", "workflow_dispatch")):
        raise HTTPException(status_code=403, detail="Token nije iz noćnog testa na grani main")
    return c


def osiguraj_korisnika(db: Session) -> Korisnik:
    """Račun noćnog testa (bez upotrebljive lozinke, ne radi na nalozima, nema telefona)."""
    k = db.query(Korisnik).filter(Korisnik.korisnicko_ime == NOCNI_KORISNIK).first()
    if not k:
        k = Korisnik(ime="Noćni test (samo čita)", korisnicko_ime=NOCNI_KORISNIK, lozinka_hash="!",
                     uloga=Uloga.voditelj)
        db.add(k)
    k.aktivan, k.prijavljuje_se, k.radi_na_nalozima, k.narucitelj = True, False, False, False
    k.uloga, k.moduli, k.telefon, k.push_subscription = Uloga.voditelj, list(MODULI), None, None
    db.commit()
    db.refresh(k)
    return k


class PrijavaIn(BaseModel):
    token: str = Field(min_length=20, max_length=8000)


@router.post("/auth/nocni-test")
def prijava(p: PrijavaIn, db: Session = Depends(get_db)):
    c = _provjeri_github_token(p.token)
    k = osiguraj_korisnika(db)
    sad = datetime.now(timezone.utc)
    tok = jwt.encode({"sub": str(k.id), "uloga": k.uloga.value, "ime": k.ime, "ro": True,
                      "run": str(c.get("run_id") or ""), "iat": sad, "exp": sad + TRAJANJE},
                     jwt_secret(), algorithm=settings.jwt_algorithm)
    return {"access_token": tok, "token_type": "bearer", "korisnik_id": k.id}


# --- Claude živa provjera s Tonijevog računala (09.12.2026.) --------------------------------
# Toni: „nemoj mene čekati prijavu, napravi da to može ići bez mene". Claude na računalu
# potpiše kratku izjavu PRIVATNIM Ed25519 ključem iz Windows trezora (servis bravel-rn-claude,
# nikad u kodu ni chatu); ovdje je samo JAVNI ključ (nije tajna). Dobije isti račun i ista
# pravila kao noćni test: SAMO ČITANJE (middleware + trenutni_korisnik odbijaju svaku izmjenu).
# Skripta: moj-mozak/scripts/prijava_portal.py rn
CLAUDE_JAVNI_KLJUC = """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAZ9Sdo+wR3aYlUHj07PLxhkdFcFJ4Nd9xCFqMTnDoCWo=
-----END PUBLIC KEY-----
"""
CLAUDE_PUBLIKA = "bravel-radni-nalozi-claude"
CLAUDE_TRAJANJE = timedelta(hours=8)
CLAUDE_MAX_IZJAVA = timedelta(minutes=5)   # izjava vrijedi kratko (ne može se dugo ponavljati)


def _provjeri_claude_izjavu(token: str, javni: str | None = None) -> dict:
    """Potpis (EdDSA) javnim ključem + publika + kratko trajanje izjave. Greška → 401."""
    try:
        c = jwt.decode(token, javni or CLAUDE_JAVNI_KLJUC, algorithms=["EdDSA"], audience=CLAUDE_PUBLIKA,
                       options={"require": ["exp", "iat"]})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=401, detail=f"Claude izjava ne vrijedi: {type(e).__name__}")
    if c["exp"] - c["iat"] > CLAUDE_MAX_IZJAVA.total_seconds():
        raise HTTPException(status_code=401, detail="Claude izjava predugo vrijedi")
    return c


class ClaudePrijavaIn(PrijavaIn):
    # „radnik" = pogled mehaničara (auth._pogled_kao): isti račun, isto SAMO ČITANJE, u bazi se ništa
    # ne mijenja. Služi da se prije objave vidi točno ono što vidi mehaničar (15.12.2026.).
    kao: str | None = Field(default=None, max_length=20)


@router.post("/auth/claude-provjera")
def prijava_claude(p: ClaudePrijavaIn, db: Session = Depends(get_db)):
    from ..auth import POGLED_KAO
    _provjeri_claude_izjavu(p.token)
    kao = (p.kao or "").strip() or None
    if kao and kao not in [u.value for u in POGLED_KAO]:
        raise HTTPException(status_code=400, detail="Nepoznat pogled")
    k = osiguraj_korisnika(db)
    sad = datetime.now(timezone.utc)
    tijelo = {"sub": str(k.id), "uloga": kao or k.uloga.value, "ime": k.ime, "ro": True,
              "run": "claude", "iat": sad, "exp": sad + CLAUDE_TRAJANJE}
    if kao:
        tijelo["kao"] = kao
    tok = jwt.encode(tijelo, jwt_secret(), algorithm=settings.jwt_algorithm)
    return {"access_token": tok, "token_type": "bearer", "korisnik_id": k.id}
