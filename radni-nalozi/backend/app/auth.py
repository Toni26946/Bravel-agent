"""Autentikacija: hashiranje lozinki (bcrypt), JWT tokeni i ovisnosti za uloge."""
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from .config import jwt_secret, settings
from .database import get_db
from .models import Korisnik, Uloga

# auto_error=False: zahtjev smije doći i bez Bearer tokena — tada se gleda
# servisni ključ (M2M iz Flota OS-a). Ako nema ni jedno, sami vraćamo 401.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)

# Račun pod kojim se bilježe promjene stigle iz Flota OS-a (M2M). Dnevnik tako
# i dalje ima „tko je kreirao", a u napomeni stoji ime stvarne osobe.
SERVIS_KORISNIK = "flota-os"


def _servisni_korisnik(db: Session) -> Korisnik:
    """Servisni račun za M2M pozive (kreira se pri prvom pozivu, bez upotrebljive lozinke)."""
    k = db.query(Korisnik).filter(Korisnik.korisnicko_ime == SERVIS_KORISNIK).first()
    if not k:
        k = Korisnik(
            ime="Flota OS",
            korisnicko_ime=SERVIS_KORISNIK,
            lozinka_hash="!",                 # nemoguć hash → prijava lozinkom nije moguća
            uloga=Uloga.voditelj,
            aktivan=True,
            prijavljuje_se=False,
        )
        db.add(k)
        db.commit()
        db.refresh(k)
    return k


# --- lozinke -----------------------------------------------------------------
def hash_lozinka(lozinka: str) -> str:
    return bcrypt.hashpw(lozinka.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def provjeri_lozinku(lozinka: str, hash_: str) -> bool:
    try:
        return bcrypt.checkpw(lozinka.encode("utf-8"), hash_.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# --- JWT ---------------------------------------------------------------------
def kreiraj_token(korisnik: Korisnik) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(korisnik.id),
        "uloga": korisnik.uloga.value,
        "ime": korisnik.ime,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, jwt_secret(), algorithm=settings.jwt_algorithm)


def _dekodiraj(token: str) -> dict:
    try:
        return jwt.decode(token, jwt_secret(), algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Nevažeći ili istekli token",
            headers={"WWW-Authenticate": "Bearer"},
        )


# --- ovisnosti ---------------------------------------------------------------
SIGURNE_METODE = ("GET", "HEAD", "OPTIONS")
NOCNI_KORISNIK = "nocni-test"   # noćni test portala (routers/nocni_test.py) — smije SAMO čitati


def trenutni_korisnik(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
    x_servis_kljuc: str | None = Header(default=None),
) -> Korisnik:
    # M2M: Flota OS se javlja servisnim ključem (bez korisničkog tokena).
    if not token and x_servis_kljuc:
        if not settings.servis_kljuc or x_servis_kljuc != settings.servis_kljuc:
            raise HTTPException(status_code=401, detail="Nevažeći servisni ključ")
        return _servisni_korisnik(db)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Nedostaje token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    podaci = _dekodiraj(token)
    korisnik = db.get(Korisnik, int(podaci.get("sub", 0)))
    if not korisnik or not korisnik.aktivan:
        raise HTTPException(status_code=401, detail="Korisnik ne postoji ili je deaktiviran")
    if (podaci.get("ro") or korisnik.korisnicko_ime == NOCNI_KORISNIK) and request.method not in SIGURNE_METODE:
        raise HTTPException(status_code=403, detail="Noćni test smije samo čitati")
    if podaci.get("kao"):
        korisnik = _pogled_kao(db, korisnik, podaci)
    if korisnik.mora_promijeniti_lozinku and not _prva_lozinka_dopusteno(request):
        raise HTTPException(status_code=403, detail="Prvo postavi svoju lozinku")
    if je_samo_evidencija(korisnik) and not _samo_evidencija_dopusteno(request):
        raise HTTPException(status_code=403, detail="Imate pristup samo evidenciji radnog vremena")
    return korisnik


# --- Privremena lozinka novog računa (17.12.2026.) ----------------------------------------
# Novi račun dobiva nasumičnu lozinku koju vidi i voditelj koji ga otvara. Dok korisnik ne
# postavi SVOJU, poslužitelj mu dopušta samo vlastiti račun (tko sam, jezik, nova lozinka).
_PRVA_LOZINKA_RUTE = {
    ("GET", "/api/auth/me"),
    ("POST", "/api/auth/jezik"),
    ("POST", "/api/auth/prva-lozinka"),
    ("POST", "/api/auth/promijeni-lozinku"),
}


def _prva_lozinka_dopusteno(request: Request) -> bool:
    metoda = "GET" if request.method in ("HEAD", "OPTIONS") else request.method
    put = request.url.path.rstrip("/") or "/"
    return (metoda, put) in _PRVA_LOZINKA_RUTE


# --- Pogled „kao mehaničar" za živu provjeru (15.12.2026.) --------------------------------
# Pravilo: ništa ne ide djelatnicima dok se ne provjeri ono što ON vidi. Račun žive provjere
# (nocni-test, SAMO ČITA) zato može dobiti token s oznakom „kao": "radnik" — isti račun i ista
# zabrana pisanja, ali za trajanja zahtjeva ima ulogu mehaničara, pa i poslužitelj i sučelje
# vraćaju točno ono što vidi mehaničar. U bazi se NIŠTA ne mijenja i ne nastaje novi korisnik:
# objekt se odvoji od sesije prije promjene uloge, pa se promjena ne može spremiti.
POGLED_KAO = (Uloga.radnik,)


def _pogled_kao(db: Session, korisnik: Korisnik, podaci: dict) -> Korisnik:
    from sqlalchemy.orm import make_transient
    try:
        uloga = Uloga(podaci.get("kao"))
    except ValueError:
        uloga = None
    if not podaci.get("ro") or korisnik.korisnicko_ime != NOCNI_KORISNIK or uloga not in POGLED_KAO:
        raise HTTPException(status_code=401, detail="Nevažeći ili istekli token")
    db.expunge(korisnik)
    make_transient(korisnik)          # više nije vezan za bazu → promjena uloge ostaje samo u ovom zahtjevu
    korisnik.uloga, korisnik.moduli = uloga, None
    return korisnik


# --- „Samo evidencija radnog vremena" (Toni 09.12.2026., Sofija — plaće) ------------------
# Korisniku s modulom MODUL_SAMO_EVIDENCIJA aplikacija dopušta SAMO čitanje evidencije
# radnog vremena (mjesečni prikaz + Excel izvoz) i vlastiti račun (jezik, lozinka).
# Sve ostalo (nalozi, skladište, cijene, izmjene evidencije…) → 403, bez obzira na ulogu.
MODUL_SAMO_EVIDENCIJA = "/evidencija-citanje"
_SAMO_EVIDENCIJA_RUTE = {
    ("GET", "/api/auth/me"),
    ("POST", "/api/auth/jezik"),
    ("POST", "/api/auth/promijeni-lozinku"),
    ("GET", "/api/evidencija"),
    ("GET", "/api/evidencija/izvoz.xlsx"),
}


def je_samo_evidencija(korisnik: Korisnik) -> bool:
    mod = korisnik.moduli if isinstance(korisnik.moduli, (list, tuple)) else []
    return MODUL_SAMO_EVIDENCIJA in mod


def _samo_evidencija_dopusteno(request: Request) -> bool:
    metoda = "GET" if request.method in ("HEAD", "OPTIONS") else request.method
    put = request.url.path.rstrip("/") or "/"
    return (metoda, put) in _SAMO_EVIDENCIJA_RUTE


def zahtijevaj_uloge(*uloge: Uloga):
    """Vrati ovisnost koja dopušta pristup samo navedenim ulogama."""
    dozvoljene = set(uloge)

    def _provjera(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
        if korisnik.uloga not in dozvoljene:
            raise HTTPException(status_code=403, detail="Nemate ovlasti za ovu radnju")
        return korisnik

    return _provjera


def zahtijevaj_ai_poslovodja():
    """Ovisnost: pristup AI Poslovođi samo vlasniku (settings.ai_poslovodja_user).
    Ako vlasnik nije postavljen (prazno) — fallback na voditelja, da se ne zaključa."""
    def _provjera(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
        from .config import settings
        ov = (settings.ai_poslovodja_user or "").strip().lower()
        ime = (korisnik.korisnicko_ime or "").strip().lower()
        if ov:
            if ime == ov:
                return korisnik
        elif korisnik.uloga == Uloga.voditelj:
            return korisnik
        raise HTTPException(status_code=403, detail="Nemate pristup AI Poslovođi")

    return _provjera


def ima_imenik_pristup(korisnik: Korisnik) -> bool:
    """Imenik telefona (samo čitanje, iz Flota OS-a): vlasnik (ai_poslovodja) ILI korisnik kojem je
    izričito dodijeljen modul '/imenik' (allow-lista u Moduli). Uloga sama po sebi NE daje pristup —
    portal-korisnici (npr. voditelji izvana) ga ne vide dok im ga vlasnik ne dodijeli."""
    from .config import settings
    ov = (settings.ai_poslovodja_user or "").strip().lower()
    ime = (korisnik.korisnicko_ime or "").strip().lower()
    if ov and ime == ov:
        return True
    if not ov and korisnik.uloga == Uloga.voditelj:
        return True
    mod = korisnik.moduli if isinstance(korisnik.moduli, (list, tuple)) else []
    return "/imenik" in mod


def zahtijevaj_imenik_pristup():
    def _provjera(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
        if korisnik.korisnicko_ime == SERVIS_KORISNIK or not ima_imenik_pristup(korisnik):
            raise HTTPException(status_code=403, detail="Nemate pristup imeniku")
        return korisnik

    return _provjera


def je_vlasnik(korisnik: Korisnik) -> bool:
    """Je li korisnik vlasnik AI Poslovođe (settings.ai_poslovodja_user); prazno → voditelj.
    ORM-ekvivalent computed polja schemas.KorisnikOut.ai_poslovodja (koje na ORM objektu NE postoji)."""
    from .config import settings
    ov = (settings.ai_poslovodja_user or "").strip().lower()
    ime = (korisnik.korisnicko_ime or "").strip().lower()
    if ov:
        return ime == ov
    return korisnik.uloga == Uloga.voditelj


def ima_plan_pristup(korisnik: Korisnik) -> bool:
    """Pristup Planu radione / dispečeru: vlasnik (ai_poslovodja) ILI voditelj/poslovođa
    kojem je dodijeljen modul '/plan'. Boolean verzija (za provjere izvan ovisnosti)."""
    if je_vlasnik(korisnik):
        return True
    if korisnik.uloga in (Uloga.voditelj, Uloga.poslovodja):
        mod = korisnik.moduli if isinstance(korisnik.moduli, (list, tuple)) else []
        return "/plan" in mod
    return False


def zahtijevaj_plan_pristup():
    """Ovisnost: pristup Planu radione / dispečeru. Dopušteno vlasniku
    (ai_poslovodja) ILI voditelju/poslovođi kojem je dodijeljen modul '/plan'
    (preko Moduli). Tako vlasnik sam bira tko smije dispečirati."""
    def _provjera(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
        if ima_plan_pristup(korisnik):
            return korisnik
        raise HTTPException(status_code=403, detail="Nemate pristup Planu radione")

    return _provjera
