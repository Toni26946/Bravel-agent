"""Prijava preko Googlea (Toni odobrio 18.12.2026.) — provjera Googleove potvrde (ID token).

Preglednik pokaže Googleov gumb (Google Identity Services), Google mu nakon prijave vrati potpisanu
potvrdu (`credential`, JWT), a mi je OVDJE provjerimo: potpis (Googleovi javni ključevi), `aud` = naš
client ID, izdavatelj Google, nije istekla, adresa potvrđena. Client secret za to NE treba.

Tko smije ući odlučuje ruta (`POST /api/auth/google`): samo Gmail adresa koja je VEĆ upisana kod
aktivnog korisnika portala (`korisnici.google_email`); dobiva naš obični token, dakle iste stranice
kao i dosad. Nepoznata adresa = „Nemaš pristup" — nikad se ne stvara novi korisnik. Stara prijava
(korisničko ime + lozinka) ostaje. Isto kao u Flota OS-u (backend/app/auth/google.py).
"""
import jwt
from jwt import PyJWKClient

from .config import settings

JWKS = "https://www.googleapis.com/oauth2/v3/certs"
IZDAVATELJI = ("accounts.google.com", "https://accounts.google.com")
GMAIL = ("gmail.com", "googlemail.com")

_jwk: PyJWKClient | None = None


def client_id() -> str:
    """Client ID za gumb; u demu (prodaja) prijave preko Googlea nema."""
    return "" if settings.demo else (settings.google_client_id or "").strip()


def ukljuceno() -> bool:
    return bool(client_id())


def uredi_adresu(adresa: str | None) -> str | None:
    """Upisana adresa → mala slova bez razmaka; None ako nije Gmail adresa."""
    a = (adresa or "").strip().lower()
    if a.count("@") != 1 or " " in a:
        return None
    ime, domena = a.split("@")
    return a if ime and domena in GMAIL else None


def provjeri(credential: str) -> dict | None:
    """→ {email, ime} iz valjane Googleove potvrde, inače None. Ne baca."""
    global _jwk
    if not ukljuceno() or not credential or len(credential) > 8192:
        return None
    try:
        if _jwk is None:
            _jwk = PyJWKClient(JWKS, cache_keys=True, lifespan=6 * 3600, timeout=8)
        kljuc = _jwk.get_signing_key_from_jwt(credential)
        c = jwt.decode(credential, kljuc.key, algorithms=["RS256"], audience=client_id(),
                       options={"require": ["exp", "iat", "aud", "iss", "sub"]}, leeway=30)
    except Exception as e:                                       # noqa: BLE001 — kriva/istekla/tuđa potvrda
        print(f"[GOOGLE] potvrda odbijena: {type(e).__name__}", flush=True)
        return None
    return iz_tvrdnji(c)


def iz_tvrdnji(c: dict) -> dict | None:
    """Tvrdnje provjerene potvrde → {email, ime}; samo Googleov izdavatelj i potvrđena GMAIL adresa."""
    if c.get("iss") not in IZDAVATELJI or c.get("email_verified") not in (True, "true"):
        return None
    email = uredi_adresu(str(c.get("email") or ""))
    if not email:
        return None
    return {"email": email, "ime": str(c.get("name") or "").strip()}
