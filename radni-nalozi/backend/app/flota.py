"""Integracija s Flota OS (GPS).

Periodično dohvaća pozicije vozila i, ako vozilo s nalogom u statusu "u radu"
napusti geokrug radione, javlja voditeljima (jednom po izlasku) da provjere je
li vozilo završeno. Radi samo ako je konfigurirano (ključ/račun + koordinate).
"""
import asyncio
import logging
import math
import time
from datetime import date, datetime, timezone

import httpx

from .config import settings
from .database import SessionLocal
from .models import Nalog, StatusNaloga, Uloga
from .push import obavijesti_ulogu, push_omogucen

log = logging.getLogger("flota")

_token: str | None = None  # JWT za lokalni račun (opcija bez servisnog ključa)

# Dijagnostika (za /api/flota/status) — stanje zadnjeg ciklusa nadzora.
_zadnje_osvjezeno: datetime | None = None   # zadnji uspješan dohvat pozicija
_zadnji_pokusaj: datetime | None = None     # zadnji pokušaj (uspješan ili ne)
_broj_pozicija: int = 0
_zadnja_greska: str | None = None
_zadnje_pozicije: dict = {}                 # keš zadnjih pozicija po GB-u


def konfigurirano() -> bool:
    ima_auth = bool(settings.flota_service_key) or bool(settings.flota_email and settings.flota_lozinka)
    ima_lokaciju = bool(settings.radiona_lat) and bool(settings.radiona_lon)
    return ima_auth and ima_lokaciju


def udaljenost_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine udaljenost u metrima."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


async def _prijava(client: httpx.AsyncClient) -> str | None:
    """Lokalni račun (email+lozinka) → JWT (kad nema servisnog ključa)."""
    global _token
    try:
        r = await client.post(
            "/api/login",
            json={"email": settings.flota_email, "lozinka": settings.flota_lozinka},
        )
        if r.status_code == 200:
            d = r.json()
            _token = d.get("access_token") or d.get("token")
            return _token
        log.warning("Flota prijava HTTP %s", r.status_code)
    except Exception as e:  # noqa: BLE001
        log.warning("Flota prijava neuspjela: %s", e)
    return None


def _zabiljezi(pozicije: dict | None, greska: str | None) -> None:
    """Spremi stanje zadnjeg ciklusa za dijagnostiku (/api/flota/status)."""
    global _zadnji_pokusaj, _zadnje_osvjezeno, _broj_pozicija, _zadnja_greska, _zadnje_pozicije
    _zadnji_pokusaj = datetime.now(timezone.utc)
    _zadnja_greska = greska
    if pozicije is not None:
        _zadnje_osvjezeno = _zadnji_pokusaj
        _broj_pozicija = len(pozicije)
        _zadnje_pozicije = pozicije


def zadnje_pozicije() -> dict:
    """Zadnje poznate GPS pozicije po GB-u (keš iz nadzorne petlje)."""
    return _zadnje_pozicije


async def dohvati_pozicije() -> dict | None:
    """Vrati {gb: {lat, lon, brzina, vrijeme, zastarjelo}} ili None na grešku."""
    global _token
    base = settings.flota_api_base.rstrip("/")
    async with httpx.AsyncClient(base_url=base, timeout=20) as client:
        if settings.flota_service_key:
            headers = {"X-Service-Key": settings.flota_service_key}
        else:
            if not _token:
                await _prijava(client)
            headers = {"Authorization": f"Bearer {_token}"} if _token else {}
        try:
            r = await client.get("/api/flota/pozicije", headers=headers)
            # Token istekao (12 h) → ponovna prijava pa novi pokušaj.
            if r.status_code == 401 and not settings.flota_service_key:
                await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
                r = await client.get("/api/flota/pozicije", headers=headers)
            if r.status_code != 200:
                log.warning("Flota pozicije HTTP %s", r.status_code)
                return None
            data = r.json()
        except Exception as e:  # noqa: BLE001
            log.warning("Flota pozicije greška: %s", e)
            return None
    # Flota OS greške dolaze kao {"greska": ...} uz HTTP 200 — provjeri tijelo.
    if isinstance(data, dict) and data.get("greska"):
        log.warning("Flota pozicije greška u tijelu: %s", data["greska"])
        return None
    zastarjelo = bool(data.get("zastarjelo")) if isinstance(data, dict) else False
    izlaz: dict = {}
    for v in (data.get("vozila") or []):
        gb = v.get("gb")
        if not gb or v.get("lat") is None or v.get("lon") is None:
            continue  # vozila bez GB-a ili bez pozicije preskačemo
        try:
            lat = float(v["lat"])
            lon = float(v["lon"])
        except (TypeError, ValueError):
            continue  # neispravna koordinata — preskoči SAMO taj zapis, ne cijeli tick
        izlaz[str(gb)] = {
            "lat": lat, "lon": lon,
            "brzina": v.get("brzina"), "vrijeme": v.get("vrijeme"),
            "zastarjelo": zastarjelo,
            # za kartu radione (07.12.2026.): smjer ikone, upaljen motor, registracija s GPS uređaja
            "smjer": v.get("smjer"), "motor": v.get("motor"), "registracija": v.get("registracija"),
            # brojčanik s GPS uređaja (km) — za gume: km pri montaži/skidanju (18.12.2026.)
            "odometar": v.get("odometar"),
        }
    return izlaz


# --- Tekuće ture (KAMO IDE) za kartu radione ----------------------------------
# Flota OS /api/flota/ture daje i prihod i nalogodavca — radiona smije vidjeti SAMO mjesto
# istovara/utovara i datum (Toni 07.12.2026.: bez cijena i podataka o kupcu osim mjesta).
_ture_kes: dict = {"ts": 0.0, "podaci": None}
_TURE_TTL = 300


def _mjesto_tocke(t) -> dict | None:
    if not isinstance(t, dict) or t.get("lat") is None or t.get("lon") is None:
        return None
    try:
        return {"ime": str(t.get("ime") or "")[:120], "lat": float(t["lat"]), "lon": float(t["lon"])}
    except (TypeError, ValueError):
        return None


def ocisti_ture(data) -> dict:
    """{gb: {datum, istovar:{ime,lat,lon}, utovar:{…}|None}} — bez novca i nalogodavca."""
    out: dict = {}
    ture = (data or {}).get("ture") if isinstance(data, dict) else None
    for gb, t in (ture or {}).items():
        if not isinstance(t, dict):
            continue
        ist = _mjesto_tocke(t.get("istovar"))
        if not ist:
            continue
        out[str(gb)] = {"datum": str(t.get("datum") or "")[:10] or None, "istovar": ist,
                        "utovar": _mjesto_tocke(t.get("utovar"))}
    return out


async def tekuce_ture() -> dict:
    """Tekuća tura po GB-u iz Flota OS-a (keš 5 min); {} ako Flota ne odgovara."""
    global _token
    sad = time.monotonic()
    if _ture_kes["podaci"] is not None and sad - _ture_kes["ts"] < _TURE_TTL:
        return _ture_kes["podaci"]
    base = settings.flota_api_base.rstrip("/")
    try:
        async with httpx.AsyncClient(base_url=base, timeout=20) as client:
            if settings.flota_service_key:
                headers = {"X-Service-Key": settings.flota_service_key}
            else:
                if not _token:
                    await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
            r = await client.get("/api/flota/ture", headers=headers)
            if r.status_code == 401 and not settings.flota_service_key:
                await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
                r = await client.get("/api/flota/ture", headers=headers)
            if r.status_code != 200:
                return _ture_kes["podaci"] or {}
            podaci = ocisti_ture(r.json())
    except Exception as e:  # noqa: BLE001 — karta radi i bez odredišta
        log.warning("Flota ture: %s", e)
        return _ture_kes["podaci"] or {}
    _ture_kes.update(ts=sad, podaci=podaci)
    return podaci


# --- Zaduženje vozila (za "nezadužene šlepe") ------------------------------
_zaduzenje_kes: dict = {}   # gb -> (monotonic_ts, rezultat)
_ZAD_TTL = 600              # 10 min


async def zaduzenje(gb: str) -> dict | None:
    """Dohvati zaduženje vozila iz Flota OS: /api/flota/zaduzenje?gb=.

    Vraća {gb, tip, prikolica, zaduzeno, kamion, ym} ili None (nedostupno/greška).
    Keširano 10 min po GB-u.
    """
    global _token
    gb = str(gb or "").strip()
    if not gb:
        return None
    sad = time.monotonic()
    kes = _zaduzenje_kes.get(gb)
    if kes and sad - kes[0] < _ZAD_TTL:
        return kes[1]
    base = settings.flota_api_base.rstrip("/")
    async with httpx.AsyncClient(base_url=base, timeout=20) as client:
        if settings.flota_service_key:
            headers = {"X-Service-Key": settings.flota_service_key}
        else:
            if not _token:
                await _prijava(client)
            headers = {"Authorization": f"Bearer {_token}"} if _token else {}
        try:
            r = await client.get("/api/flota/zaduzenje", params={"gb": gb}, headers=headers)
            if r.status_code == 401 and not settings.flota_service_key:
                await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
                r = await client.get("/api/flota/zaduzenje", params={"gb": gb}, headers=headers)
            if r.status_code != 200:
                return None
            d = r.json()
        except Exception:  # noqa: BLE001
            return None
    if not isinstance(d, dict) or d.get("greska"):
        return None
    _zaduzenje_kes[gb] = (sad, d)
    return d


def je_nezaduzena_slepa(z: dict | None) -> bool:
    """Prikolica/šlepa koja trenutno nije ni u jednoj kompoziciji (slobodna)."""
    return bool(z and z.get("prikolica") and not z.get("zaduzeno"))


_prikolice_kes: dict = {"ts": 0.0, "podaci": None}
_PRIK_TTL = 600  # 10 min


async def nezaduzene_prikolice_raw() -> dict | None:
    """Puni odgovor Flota OS-a: /api/flota/nezaduzene-prikolice. Keš 10 min.

    Vraća {ym, broj, prikolice, dijag} ili None (nedostupno / greška / status).
    """
    global _token
    sad = time.monotonic()
    if _prikolice_kes["podaci"] is not None and sad - _prikolice_kes["ts"] < _PRIK_TTL:
        return _prikolice_kes["podaci"]
    base = settings.flota_api_base.rstrip("/")
    async with httpx.AsyncClient(base_url=base, timeout=25) as client:
        if settings.flota_service_key:
            headers = {"X-Service-Key": settings.flota_service_key}
        else:
            if not _token:
                await _prijava(client)
            headers = {"Authorization": f"Bearer {_token}"} if _token else {}
        try:
            r = await client.get("/api/flota/nezaduzene-prikolice", headers=headers)
            if r.status_code == 401 and not settings.flota_service_key:
                await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
                r = await client.get("/api/flota/nezaduzene-prikolice", headers=headers)
            if r.status_code != 200:
                return None
            d = r.json()
        except Exception:  # noqa: BLE001
            return None
    if not isinstance(d, dict) or d.get("greska"):
        return None
    _prikolice_kes["podaci"] = d
    _prikolice_kes["ts"] = sad
    return d


async def nezaduzene_prikolice() -> list | None:
    """Popis slobodnih šlepa [{gb, tip, reg}] ili None (nedostupno)."""
    d = await nezaduzene_prikolice_raw()
    return None if d is None else (d.get("prikolice") or [])


_vozila_kes: dict = {"ts": 0.0, "podaci": None}
_VOZ_TTL = 600  # 10 min


# --- Vozač kamiona PO ZADUŽENJU iz Flota OS-a (Toni 08.12.2026.) ---------------
# Vozač ↔ kamion se od 08.12.2026. vodi SAMO u Flota OS-u (kartica ZADUŽENJA, jedan vozač po
# kamionu — bez privremenih). Popis „Trenutno prikačeno” je dotad ispisivao ime upisano pri prikapčanju — staro,
# prazno ili s tipfelerom („Hozonovic” na 372 dok Flota ima Kuten Miroslav) → 47 od 86 kamiona
# se nije slagalo. Sada vozač dolazi odavde; upisano ime ostaje samo kao povijest dnevnika.
_zaduzenja_kes: dict = {"ts": 0.0, "podaci": None}
_ZADUZENJA_TTL = 120  # 2 min — promjena u Floti se brzo vidi i ovdje


def _gb_kljuc(gb) -> str:
    s = str(gb or "").strip()
    return (s.lstrip("0") or s) if s.isdigit() else s


def mapa_zaduzenja(podaci) -> dict:
    """Odgovor /api/kompozicije/zaduzenja → {gb: {vozac, vrsta, prikolica}} za sve kamione Flote."""
    out: dict = {}
    vozila = (podaci.get("vozila") or []) if isinstance(podaci, dict) else []
    for v in vozila:
        if not isinstance(v, dict):
            continue
        gb = _gb_kljuc(v.get("gb"))
        if not gb:
            continue
        zamjena = (v.get("zamjena") or "").strip() or None
        stalni = (v.get("stalni") or "").strip() or None
        # jedan vozač po kamionu — privremenih nema (Toni 08.12.2026.); stari ključ `zamjena` se
        # još prima dok Flota ne prestane slati (uvijek je None)
        out[gb] = {"vozac": zamjena or stalni,
                   "vrsta": "stalno" if (zamjena or stalni) else None,
                   "prikolica": v.get("prikolica")}
        if v.get("promijenio") or v.get("promijenjeno"):   # tko je i kad zadnji mijenjao vozača
            out[gb].update(promijenio=v.get("promijenio"), promijenjeno=v.get("promijenjeno"))
    return out


async def vozaci_zaduzenja(svjeze: bool = False) -> dict | None:
    """{gb: {vozac, vrsta, prikolica}} iz Flota OS-a (keš 2 min). Kad Flota ne odgovara vraća
    zadnji uspješni dohvat, a bez njega None (tada pozivatelj ostaje na upisanom imenu)."""
    global _token
    sad = time.monotonic()
    if not svjeze and _zaduzenja_kes["podaci"] is not None and sad - _zaduzenja_kes["ts"] < _ZADUZENJA_TTL:
        return _zaduzenja_kes["podaci"]
    base = settings.flota_api_base.rstrip("/")
    try:
        async with httpx.AsyncClient(base_url=base, timeout=12) as client:
            if settings.flota_service_key:
                headers = {"X-Service-Key": settings.flota_service_key}
            else:
                if not _token:
                    await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
            r = await client.get("/api/kompozicije/zaduzenja", headers=headers)
            if r.status_code == 401 and not settings.flota_service_key:
                await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
                r = await client.get("/api/kompozicije/zaduzenja", headers=headers)
            if r.status_code != 200:
                log.warning("Flota zaduženja HTTP %s", r.status_code)
                return _zaduzenja_kes["podaci"]
            mapa = mapa_zaduzenja(r.json())
    except Exception as e:  # noqa: BLE001
        log.warning("Flota zaduženja: %s", e)
        return _zaduzenja_kes["podaci"]
    if not mapa:
        return _zaduzenja_kes["podaci"]   # prazan odgovor ne smije obrisati vozače
    _zaduzenja_kes.update(ts=sad, podaci=mapa)
    return mapa


async def _flota_zahtjev(metoda: str, put: str, **kw) -> httpx.Response:
    """Jedan poziv Flota OS-a (servisni ključ ili lokalni račun). Mrežna greška → iznimka."""
    global _token
    base = settings.flota_api_base.rstrip("/")
    async with httpx.AsyncClient(base_url=base, timeout=15) as client:
        if settings.flota_service_key:
            headers = {"X-Service-Key": settings.flota_service_key}
        else:
            if not _token:
                await _prijava(client)
            headers = {"Authorization": f"Bearer {_token}"} if _token else {}
        r = await client.request(metoda, put, headers=headers, **kw)
        if r.status_code == 401 and not settings.flota_service_key:
            await _prijava(client)
            headers = {"Authorization": f"Bearer {_token}"} if _token else {}
            r = await client.request(metoda, put, headers=headers, **kw)
        return r


async def vozaci_izbor() -> list | None:
    """Padajući izbornik vozača (Toni 08.12.2026.): aktivni vozači iz Flotine EVIDENCIJE
    DJELATNIKA s kamionima na kojima su [{ime, kamioni:[{kamion_gb, vrsta}]}]; None = Flota ne odgovara."""
    try:
        r = await _flota_zahtjev("GET", "/api/kompozicije/vozaci-izbor")
        if r.status_code != 200:
            log.warning("Flota vozači-izbor HTTP %s", r.status_code)
            return None
        return (r.json() or {}).get("vozaci") or []
    except Exception as e:  # noqa: BLE001
        log.warning("Flota vozači-izbor: %s", e)
        return None


async def spremi_zaduzenje(podaci: dict) -> tuple[int, dict]:
    """Spremi vozača kamiona u Flota OS (zaduženje). Vraća (HTTP status, tijelo odgovora);
    409 = vozač je već na drugom kamionu (tijelo `detail.sukobi`). Nakon uspjeha keš se osvježi."""
    try:
        r = await _flota_zahtjev("POST", "/api/kompozicije/zaduzenje-rn", json=podaci)
        tijelo = r.json() if r.content else {}
    except Exception as e:  # noqa: BLE001
        log.warning("Flota spremi zaduženje: %s", e)
        return 503, {"detail": "Flota OS se trenutno ne javlja — probaj za minutu"}
    if r.status_code == 200:
        _zaduzenja_kes.update(ts=0.0)                 # idući dohvat odmah vidi promjenu
        await vozaci_zaduzenja(svjeze=True)
    return r.status_code, tijelo if isinstance(tijelo, dict) else {}


# --- 🔎 PROVJERI ZADUŽENJA (Karthick, Toni 16.12.2026.) ---------------------------------
# Flota uspoređuje zaduženje vozač ↔ kamion s Mobilisisom i daje popis kamiona gdje se ne slaže
# (flota-os app/provjera_zaduzenja.py). RN ga samo prikazuje (kartica na Prikapčanju) — spremanje ide
# kroz isto zaduženje kao ručni izbor; Flota vodi dnevnik prikazano / uzeo / upisao / ostavio.
PROVJERA_ISHODI = ("prikazano", "uzeo", "upisao", "ostavio")


def _osoba(v, *polja) -> dict | None:
    """Flota može poslati ime kao tekst ili kao {ime, …} — uvijek vrati dict s imenom ili None."""
    if isinstance(v, str):
        return {"ime": v.strip()} if v.strip() else None
    if not isinstance(v, dict):
        return None
    out = {k: v.get(k) for k in ("ime",) + polja}
    out["ime"] = (str(out.get("ime") or "")).strip() or None
    return out if any(x not in (None, "") for x in out.values()) else None


def normaliziraj_provjeru(podaci) -> list[dict]:
    """Odgovor Flote {stavke: [...]} → [{gb, vrsta, zaduzen{ime,od}, mobilisis{ime,datum,km},
    zadnja_voznja{datum,km}, isti_vozac_na, uzmi_vozac, potpis, napomena, tekst}]; bez GB-a se preskače."""
    if isinstance(podaci, dict):
        podaci = podaci.get("stavke") or podaci.get("kamioni") or podaci.get("popis") or []
    out = []
    for v in podaci if isinstance(podaci, list) else []:
        if not isinstance(v, dict):
            continue
        gb = _gb_kljuc(v.get("gb") or v.get("kamion_gb"))
        if not gb:
            continue
        out.append({
            "gb": gb,
            "vrsta": v.get("vrsta"),
            "zaduzen": _osoba(v.get("zaduzen"), "od"),
            "mobilisis": _osoba(v.get("mobilisis"), "datum", "km"),
            "zadnja_voznja": v.get("zadnja_voznja") if isinstance(v.get("zadnja_voznja"), dict) else None,
            "isti_vozac_na": [str(g) for g in (v.get("isti_vozac_na") or []) if g],
            "uzmi_vozac": (v.get("uzmi_vozac") or "").strip() or None,
            "potpis": v.get("potpis"),
            "napomena": (v.get("napomena") or "").strip() or None,
            "tekst": (v.get("tekst") or v.get("kartica") or "").strip() or None,
        })
    return out


async def provjeri_zaduzenja() -> list | None:
    """Popis kamiona za provjeru zaduženja iz Flote; None = Flota ne odgovara (ili još nema popisa)."""
    try:
        r = await _flota_zahtjev("GET", "/api/kompozicije/provjeri-zaduzenja")
        if r.status_code != 200:
            log.warning("Flota provjeri-zaduženja HTTP %s", r.status_code)
            return None
        return normaliziraj_provjeru(r.json())
    except Exception as e:  # noqa: BLE001
        log.warning("Flota provjeri-zaduženja: %s", e)
        return None


async def provjeri_zaduzenja_ishod(kamion_gb: str, ishod: str, potpis: str | None, autor: str) -> int:
    """Dnevnik kartice u Floti; „ostavio” = „Ostavi kako je” (taj slučaj se više ne nudi).
    Vraća HTTP status (503 = Flota ne odgovara)."""
    put = "/api/kompozicije/provjeri-zaduzenja/" + ("ostavi" if ishod == "ostavio" else "ishod")
    try:
        r = await _flota_zahtjev("POST", put, json={"kamion_gb": kamion_gb, "ishod": ishod,
                                                    "potpis": potpis, "autor": autor})
        return r.status_code
    except Exception as e:  # noqa: BLE001
        log.warning("Flota provjeri-zaduženja %s: %s", ishod, e)
        return 503


async def upisi_broj_vozaca(kamion_gb: str, broj: str, autor: str) -> tuple[int, dict]:
    """📱 Broj vozača (na kojem ima WhatsApp) u Flotin Imenik, odjel VOZAČI — vozača Flota nađe po
    GB-u kamiona. Vraća (HTTP status, tijelo); 503 = Flota ne odgovara. Poruka vozaču se NE šalje."""
    try:
        r = await _flota_zahtjev("POST", "/api/imenik/vozac-broj",
                                 json={"kamion_gb": kamion_gb, "broj": broj, "autor": autor})
        try:
            tijelo = r.json()
        except ValueError:
            tijelo = {}
        return r.status_code, tijelo if isinstance(tijelo, dict) else {}
    except Exception as e:  # noqa: BLE001
        log.warning("Flota imenik vozac-broj: %s", e)
        return 503, {}


def vozac_po_zaduzenju(gb) -> tuple[bool, str | None]:
    """Iz keša, bez mreže: (Flota zna kamion?, vozač po zaduženju). Keš puni petlja `nadzor`."""
    mapa = _zaduzenja_kes["podaci"]
    if not mapa:
        return False, None
    z = mapa.get(_gb_kljuc(gb))
    return (True, z.get("vozac")) if z is not None else (False, None)


# --- Zadnji vozač kamiona (Plan radione: ime uz GB — Veljko 26.11.2026., #433) ---
# Flota OS /api/flota/zadnji-vozac: najsvježija potvrda „Da vozim" > zadnji dan u vožnjama.
# Plan se osvježava često, pa ga NIKAD ne čeka: čita samo keš, a GB-ove koje traži
# (novi ili stari > 30 min) pozadinska petlja dohvati u idućem ciklusu.
_vozaci_kes: dict = {}          # gb -> (monotonic_ts, vozac | None)
_vozaci_trazeni: set = set()    # GB-ovi koje treba (ponovno) dohvatiti
_VOZAC_TTL = 1800               # 30 min
_VOZAC_MAKS_PO_CIKLUSU = 40


_VOZAC_SVJEZ_DANA = 60          # stariji „zadnji vozač" se ne prikazuje (#463)


def _vozac_svjez(datum) -> bool:
    """Je li zadnja vožnja/potvrda unutar _VOZAC_SVJEZ_DANA dana. Nepoznat datum → nije."""
    try:
        d = date.fromisoformat(str(datum or "").strip()[:10])
    except ValueError:
        return False
    return (date.today() - d).days <= _VOZAC_SVJEZ_DANA


def zadnji_vozac(gb: str | None) -> str | None:
    """Ime zadnjeg vozača kamiona iz keša (bez mreže). Nepoznat/zastario GB stavi u red."""
    gb = str(gb or "").strip()
    if not gb:
        return None
    kes = _vozaci_kes.get(gb)
    if kes is None or time.monotonic() - kes[0] > _VOZAC_TTL:
        _vozaci_trazeni.add(gb)
    return kes[1] if kes else None


async def osvjezi_zadnje_vozace() -> int:
    """Dohvati zadnje vozače za GB-ove iz reda (najviše _VOZAC_MAKS_PO_CIKLUSU). Vraća broj dohvaćenih."""
    global _token
    if not _vozaci_trazeni:
        return 0
    gbovi = sorted(_vozaci_trazeni)[:_VOZAC_MAKS_PO_CIKLUSU]
    base = settings.flota_api_base.rstrip("/")
    dohvaceno = 0
    async with httpx.AsyncClient(base_url=base, timeout=15) as client:
        if settings.flota_service_key:
            headers = {"X-Service-Key": settings.flota_service_key}
        else:
            if not _token:
                await _prijava(client)
            headers = {"Authorization": f"Bearer {_token}"} if _token else {}
        for gb in gbovi:
            try:
                r = await client.get("/api/flota/zadnji-vozac", params={"gb": gb}, headers=headers)
                if r.status_code == 401 and not settings.flota_service_key:
                    await _prijava(client)
                    headers = {"Authorization": f"Bearer {_token}"} if _token else {}
                    r = await client.get("/api/flota/zadnji-vozac", params={"gb": gb}, headers=headers)
                if r.status_code != 200:
                    continue
                d = r.json()
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(d, dict) or d.get("greska"):
                continue
            ime = (d.get("vozac") or "").strip() or None
            if ime and not _vozac_svjez(d.get("datum")):
                ime = None   # nije vozio > _VOZAC_SVJEZ_DANA → vjerojatno više ne radi (Veljko 28.11.2026., #463)
            _vozaci_kes[gb] = (time.monotonic(), ime)
            _vozaci_trazeni.discard(gb)
            dohvaceno += 1
    return dohvaceno


async def povijest_vozaca(gb: str | None = None, vozac: str | None = None) -> dict | None:
    """Povijest vozač ↔ vozilo iz Flota OS-a (/api/flota/povijest-vozaca), Veljko 26.11.2026., #437.
    Vraća {razdoblja: [{gb, vozac, od, do, dana, km}]} ili None kad Flota ne odgovori."""
    global _token
    params = {k: v for k, v in (("gb", gb), ("vozac", vozac)) if v}
    base = settings.flota_api_base.rstrip("/")
    async with httpx.AsyncClient(base_url=base, timeout=20) as client:
        if settings.flota_service_key:
            headers = {"X-Service-Key": settings.flota_service_key}
        else:
            if not _token:
                await _prijava(client)
            headers = {"Authorization": f"Bearer {_token}"} if _token else {}
        try:
            r = await client.get("/api/flota/povijest-vozaca", params=params, headers=headers)
            if r.status_code == 401 and not settings.flota_service_key:
                await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
                r = await client.get("/api/flota/povijest-vozaca", params=params, headers=headers)
            if r.status_code != 200:
                return None
            d = r.json()
        except Exception:  # noqa: BLE001
            return None
    if not isinstance(d, dict) or d.get("greska"):
        return None
    return d


async def vozila_flota() -> list | None:
    """Matični popis svih vozila iz Flota OS-a: [{gb, reg, tip, kategorija}] ili None.

    Keš 10 min. Izvor za sinkronizaciju matičnog popisa vozila u radionici."""
    global _token
    sad = time.monotonic()
    if _vozila_kes["podaci"] is not None and sad - _vozila_kes["ts"] < _VOZ_TTL:
        return _vozila_kes["podaci"]
    base = settings.flota_api_base.rstrip("/")
    async with httpx.AsyncClient(base_url=base, timeout=25) as client:
        if settings.flota_service_key:
            headers = {"X-Service-Key": settings.flota_service_key}
        else:
            if not _token:
                await _prijava(client)
            headers = {"Authorization": f"Bearer {_token}"} if _token else {}
        try:
            r = await client.get("/api/flota/vozila", headers=headers)
            if r.status_code == 401 and not settings.flota_service_key:
                await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
                r = await client.get("/api/flota/vozila", headers=headers)
            if r.status_code != 200:
                return None
            d = r.json()
        except Exception:  # noqa: BLE001
            return None
    if not isinstance(d, dict) or d.get("greska"):
        return None
    vozila = d.get("vozila") or []
    _vozila_kes["podaci"] = vozila
    _vozila_kes["ts"] = sad
    return vozila


async def dodaj_vozilo(podaci: dict) -> dict | None:
    """Novo vozilo → Flota OS šifrarnik Garažni brojevi (POST /api/flota/vozila/novo).
    Flota samo DODAJE (postojeći GB vrati postoji=True), pa je ponavljanje bezopasno.
    Vraća odgovor Flote ili None (nedostupno — pokušat će se pri idućoj sinkronizaciji)."""
    global _token
    base = settings.flota_api_base.rstrip("/")
    try:
        async with httpx.AsyncClient(base_url=base, timeout=25) as client:
            if settings.flota_service_key:
                headers = {"X-Service-Key": settings.flota_service_key}
            else:
                if not _token:
                    await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
            r = await client.post("/api/flota/vozila/novo", json=podaci, headers=headers)
            if r.status_code != 200:
                print(f"[FLOTA] novo vozilo {podaci.get('gb')}: HTTP {r.status_code} {r.text[:200]}", flush=True)
                return None
            _vozila_kes["ts"] = 0.0   # idući popis neka dođe svjež (s novim vozilom)
            return r.json()
    except Exception as e:  # noqa: BLE001
        print(f"[FLOTA] novo vozilo {podaci.get('gb')}: {type(e).__name__}: {str(e)[:200]}", flush=True)
        return None


async def probaj_rutu(putanja: str, params: dict | None = None) -> dict:
    """Dijagnostika: sirovi GET na Flota OS rutu — vrati točan HTTP status i kratak
    odlomak tijela (npr. poruku 403 „ključ nema pristup ruti"). Ne keširano."""
    global _token
    base = settings.flota_api_base.rstrip("/")
    rez: dict = {"ruta": putanja, "base": base}
    try:
        async with httpx.AsyncClient(base_url=base, timeout=25) as client:
            if settings.flota_service_key:
                headers = {"X-Service-Key": settings.flota_service_key}
                rez["auth"] = "service-key"
            else:
                if not _token:
                    await _prijava(client)
                headers = {"Authorization": f"Bearer {_token}"} if _token else {}
                rez["auth"] = "bearer" if _token else "nema"
            r = await client.get(putanja, params=params or {}, headers=headers)
            rez["status"] = r.status_code
            rez["tijelo"] = (r.text or "")[:300]
    except httpx.TimeoutException:
        rez["status"] = None
        rez["greska"] = "timeout"
    except Exception as e:  # noqa: BLE001
        rez["status"] = None
        rez["greska"] = f"{type(e).__name__}: {str(e)[:200]}"
    return rez


def _prestaro(vrijeme_iso: str | None) -> bool:
    """True ako je GPS zapis stariji od dopuštenog (ne javljaj lažne alarme)."""
    if not vrijeme_iso:
        return False  # nema oznake vremena — ne odbacuj samo zbog toga
    try:
        t = datetime.fromisoformat(vrijeme_iso)
    except (ValueError, TypeError):
        return False
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    starost = (datetime.now(timezone.utc) - t).total_seconds()
    return starost > settings.flota_max_starost_s


def gps_ucitan() -> bool:
    """Je li GPS spreman za odluku „vozilo je u radioni". Ako lokacija radione nije
    postavljena (lokalno/testovi), GPS se ne koristi → True. Inače True tek kad je keš
    napunjen: odmah nakon pokretanja servera je prazan, pa bi se sva vozila smatrala
    „u radioni" (25.11.2026.: prijedlozi za GB 298/479 koji su bili 40+ km daleko)."""
    if not (settings.radiona_lat and settings.radiona_lon):
        return True
    return bool(_zadnje_pozicije)


def udaljenost_od_radione(gb: str | None) -> int | None:
    """Udaljenost vozila od radione u metrima (iz keša GPS-a). None ako nije
    konfigurirano, nema GB-a ili nema svježe pozicije (prikolice/šlepe nemaju GPS)."""
    if not gb or not (settings.radiona_lat and settings.radiona_lon):
        return None
    p = _zadnje_pozicije.get(str(gb)) or _zadnje_pozicije.get(str(gb).lstrip("0") or str(gb))
    if not p or p.get("zastarjelo") or _prestaro(p.get("vrijeme")):
        return None
    try:
        return int(udaljenost_m(p["lat"], p["lon"], settings.radiona_lat, settings.radiona_lon))
    except (KeyError, TypeError):
        return None


def udaljenost_od_tocke(gb: str | None, lat: float, lon: float) -> int | None:
    """Udaljenost vozila (zadnja svježa GPS pozicija iz keša) od zadane točke u metrima,
    npr. od radione Bad Soden (WhatsApp #573). None ako nema GB-a ili svježe pozicije."""
    if not gb:
        return None
    p = _zadnje_pozicije.get(str(gb)) or _zadnje_pozicije.get(str(gb).lstrip("0") or str(gb))
    if not p or p.get("zastarjelo") or _prestaro(p.get("vrijeme")):
        return None
    try:
        return int(udaljenost_m(p["lat"], p["lon"], lat, lon))
    except (KeyError, TypeError):
        return None


def je_u_krugu_radione(gb: str | None) -> bool:
    """Je li vozilo (po zadnjoj GPS poziciji) trenutno unutar geokruga radione.

    False ako nije konfigurirano, nema GB-a ili nema svježe pozicije (npr.
    prikolice/šlepe nemaju GPS)."""
    if not gb or not (settings.radiona_lat and settings.radiona_lon):
        return False
    p = _zadnje_pozicije.get(str(gb)) or _zadnje_pozicije.get(str(gb).lstrip("0") or str(gb))
    if not p or p.get("zastarjelo") or _prestaro(p.get("vrijeme")):
        return False
    try:
        d = udaljenost_m(p["lat"], p["lon"], settings.radiona_lat, settings.radiona_lon)
    except (KeyError, TypeError):
        return False
    return d <= settings.radiona_radius_m


# --- Reverzno geokodiranje (koordinate → naziv mjesta) ----------------------
_geo_kes: dict = {}          # (rlat, rlon) -> (monotonic_ts, ime|None)
_GEO_TTL = 24 * 3600         # 24 h (isto mjesto → isti naziv)


def _kratko_mjesto(d: dict) -> str | None:
    a = (d or {}).get("address") or {}
    naselje = (a.get("city") or a.get("town") or a.get("village") or a.get("municipality")
               or a.get("hamlet") or a.get("suburb") or a.get("county"))
    cesta = a.get("road")
    drzava = (a.get("country_code") or "").upper()
    dijelovi = [x for x in (naselje, cesta) if x]
    ime = ", ".join(dijelovi) if dijelovi else ((d.get("display_name") or "").split(",")[0].strip() or None)
    if ime and drzava and drzava != "HR":
        ime = f"{ime} ({drzava})"
    return ime or None


async def reverse_geocode(lat: float, lon: float) -> str | None:
    """Koordinate → kratak naziv mjesta (OpenStreetMap Nominatim). Keširano 24 h.
    Na bilo kakvu grešku/timeout vrati None (fallback na udaljenost/kartu)."""
    try:
        kljuc = (round(float(lat), 3), round(float(lon), 3))
    except (TypeError, ValueError):
        return None
    sad = time.monotonic()
    hit = _geo_kes.get(kljuc)
    if hit and sad - hit[0] < _GEO_TTL:
        return hit[1]
    ime = None
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(
                "https://nominatim.openstreetmap.org/reverse",
                params={"format": "jsonv2", "lat": lat, "lon": lon, "zoom": 14, "accept-language": "hr"},
                headers={"User-Agent": "BravelRadniNalozi/1.0 (radionica)"},
            )
            if r.status_code == 200:
                ime = _kratko_mjesto(r.json())
    except Exception as e:  # noqa: BLE001
        log.warning("reverse_geocode greška: %s", e)
    _geo_kes[kljuc] = (sad, ime)
    return ime


# Grublji naziv mjesta (razina naselja) za prikaz u planu — zasebni keš da ne
# diramo ulični reverse_geocode. Ključ zaokružen na 2 decimale (~1 km ćelija),
# pa kamioni u istom mjestu dijele isti upit.
_mjesto_kes: dict = {}       # (rlat2, rlon2) -> (monotonic_ts, ime|None)
_MJ_MAX_PO_TICKU = 15        # najviše NOVIH upita po ciklusu (Nominatim ~1 zahtjev/s)


async def _mjesto_grubo(lat: float, lon: float) -> str | None:
    """Koordinate → naziv naselja (Nominatim, zoom 12). Keš 24 h po ~1 km ćeliji."""
    try:
        kljuc = (round(float(lat), 2), round(float(lon), 2))
    except (TypeError, ValueError):
        return None
    sad = time.monotonic()
    hit = _mjesto_kes.get(kljuc)
    if hit and sad - hit[0] < _GEO_TTL:
        return hit[1]
    ime = None
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(
                "https://nominatim.openstreetmap.org/reverse",
                params={"format": "jsonv2", "lat": lat, "lon": lon, "zoom": 12, "accept-language": "hr"},
                headers={"User-Agent": "BravelRadniNalozi/1.0 (radionica)"},
            )
            if r.status_code == 200:
                ime = _kratko_mjesto(r.json())
    except Exception as e:  # noqa: BLE001
        log.warning("mjesto geokodiranje greška: %s", e)
    _mjesto_kes[kljuc] = (sad, ime)
    return ime


async def _geokodiraj_pozicije(pozicije: dict) -> None:
    """Dopuni svaku svježu poziciju nazivom mjesta (p['mjesto']). Iz keša odmah;
    najviše _MJ_MAX_PO_TICKU novih Nominatim upita po ciklusu, uz throttle ~1/s.
    Ostatak se geokodira u idućim ciklusima (24 h keš ih drži toplima)."""
    if not pozicije:
        return
    novih = 0
    for p in pozicije.values():
        if p.get("zastarjelo"):
            continue
        lat, lon = p.get("lat"), p.get("lon")
        if lat is None or lon is None:
            continue
        try:
            kljuc = (round(float(lat), 2), round(float(lon), 2))
        except (TypeError, ValueError):
            continue
        hit = _mjesto_kes.get(kljuc)
        if hit and time.monotonic() - hit[0] < _GEO_TTL:
            p["mjesto"] = hit[1]
            continue
        if novih >= _MJ_MAX_PO_TICKU:
            continue   # ostatak u sljedećem ciklusu
        p["mjesto"] = await _mjesto_grubo(lat, lon)
        novih += 1
        if novih < _MJ_MAX_PO_TICKU:
            await asyncio.sleep(1.1)   # poštuj Nominatim ~1 zahtjev/s


def mjesto_vozila(gb: str | None) -> str | None:
    """Naziv mjesta gdje je vozilo (iz GPS keša; None ako nema svježe pozicije)."""
    if not gb:
        return None
    p = _zadnje_pozicije.get(str(gb)) or _zadnje_pozicije.get(str(gb).lstrip("0") or str(gb))
    if not p or p.get("zastarjelo"):
        return None
    return p.get("mjesto")


async def lokacija_vozila(gb: str | None) -> dict:
    """Trenutna lokacija vozila po GPS-u: {lat, lon, udaljenost_m, mjesto}.
    Prazno (None vrijednosti) ako nema svježe pozicije. Nikad ne baca."""
    out = {"lat": None, "lon": None, "udaljenost_m": None, "mjesto": None}
    if not gb:
        return out
    p = _zadnje_pozicije.get(str(gb)) or _zadnje_pozicije.get(str(gb).lstrip("0") or str(gb))
    if not p or p.get("zastarjelo") or _prestaro(p.get("vrijeme")):
        return out
    lat, lon = p.get("lat"), p.get("lon")
    if lat is None or lon is None:
        return out
    out["lat"], out["lon"] = lat, lon
    try:
        if settings.radiona_lat and settings.radiona_lon:
            out["udaljenost_m"] = int(udaljenost_m(lat, lon, settings.radiona_lat, settings.radiona_lon))
    except (TypeError, ValueError):
        pass
    out["mjesto"] = await reverse_geocode(lat, lon)
    return out


def obradi_pozicije(pozicije: dict) -> int:
    """Za aktivne (u radu) naloge provjeri je li vozilo izvan geokruga radione.

    Vraća broj poslanih obavijesti. Javlja se jednom po izlasku; kad se vozilo
    vrati u krug, zastavica se resetira pa se sljedeći izlazak opet javi.
    """
    poslano = 0
    with SessionLocal() as db:
        aktivni = db.query(Nalog).filter(Nalog.status == StatusNaloga.u_radu).all()
        promjena = False
        for n in aktivni:
            gb = n.vozilo.gb if n.vozilo else None
            p = pozicije.get(str(gb)) if gb else None
            if not p or p.get("zastarjelo") or _prestaro(p.get("vrijeme")):
                continue  # nema svježe pozicije za ovaj kamion
            d = udaljenost_m(p["lat"], p["lon"], settings.radiona_lat, settings.radiona_lon)
            vani = d > settings.radiona_radius_m
            if vani and not n.izvan_radione_javljeno:
                obavijesti_ulogu(
                    db, [Uloga.voditelj, Uloga.poslovodja], "Vozilo je napustilo radionu",
                    f"{gb}: nalog je još u radu, a vozilo je ~{int(d)} m izvan radione. "
                    f"Je li vozilo završeno?",
                    url=f"/nalozi/{n.id}",
                )
                # WhatsApp #1017: skočni prozor i onima koji su zadnji radili na operacijama naloga.
                try:
                    from . import izlazak_obavijest
                    izlazak_obavijest.dodaj(db, n, gb, int(d))
                except Exception as e:  # noqa: BLE001 — prozor ne smije srušiti nadzor
                    log.warning("Izlazak — skočni prozor nije zapisan: %s", e)
                n.izvan_radione_javljeno = True
                promjena = True
                poslano += 1
            elif not vani and n.izvan_radione_javljeno:
                n.izvan_radione_javljeno = False
                promjena = True
        if promjena:
            db.commit()
    return poslano


async def petlja() -> None:
    interval = max(30, int(settings.flota_interval_s))
    log.info("Flota GPS nadzor pokrenut (interval %ss, radijus %sm).", interval, settings.radiona_radius_m)
    while True:
        try:
            pozicije = await dohvati_pozicije()
            _zabiljezi(pozicije, None if pozicije is not None else "dohvat pozicija nije uspio")
            if pozicije:
                await _geokodiraj_pozicije(pozicije)   # dopuni nazive mjesta (keš u pozicijama)
                await asyncio.to_thread(obradi_pozicije, pozicije)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("Flota tick greška: %s", e)
            _zabiljezi(None, str(e))
        try:
            await vozaci_zaduzenja()        # vozač ↔ kamion po zaduženju (Flota ZADUŽENJA)
            await osvjezi_zadnje_vozace()   # imena zadnjih vozača za Plan radione
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("Flota zadnji vozači greška: %s", e)
        await asyncio.sleep(interval)


def health() -> dict:
    """Javni, minimalni status Flota GPS nadzora — BEZ vozila, registracija i
    korisnika. Služi za brzu provjeru je li GPS živ (konfiguriran + svježe
    pozicije), bez prijave."""
    sada = datetime.now(timezone.utc)
    greska = (_zadnja_greska or "")[:200] or None
    return {
        "konfigurirano": konfigurirano(),
        "sekundi_od_osvjezenja": int((sada - _zadnje_osvjezeno).total_seconds()) if _zadnje_osvjezeno else None,
        "broj_pozicija": _broj_pozicija,
        "zadnja_greska": greska,
        "radius_m": settings.radiona_radius_m,
        "interval_s": max(30, int(settings.flota_interval_s)),
    }


def broj_u_radionici() -> dict:
    """Izvedeni broj vozila 'u radionici' — isti kriterij kao Popis vozila:
    ručni/Mobilisis status u_radionici ILI (GPS u krugu radione I otvoren nalog).
    Vraća i raščlambu. Nikad ne baca (na grešku vrati nule)."""
    from .database import SessionLocal
    from .models import Nalog, RegistarVozila, StatusNaloga, StatusVozila
    aktivni = (StatusNaloga.otvoren, StatusNaloga.u_radu, StatusNaloga.ceka_dijelove)
    rez = {"u_radionici": 0, "po_statusu": 0, "gps_i_nalog": 0, "s_otvorenim_nalogom": 0}
    try:
        with SessionLocal() as db:
            aktivni_gb: set = set()
            for n in db.query(Nalog).filter(Nalog.status.in_(aktivni)).all():
                gb = n.vozilo.gb if n.vozilo else None
                if gb:
                    aktivni_gb.add(str(gb))
                    aktivni_gb.add(str(gb).lstrip("0") or str(gb))
            for r in db.query(RegistarVozila).all():
                ima_nalog = r.gb in aktivni_gb or (r.gb.lstrip("0") or r.gb) in aktivni_gb
                po_statusu = r.status == StatusVozila.u_radionici
                gps_nalog = ima_nalog and je_u_krugu_radione(r.gb)
                if po_statusu or gps_nalog:
                    rez["u_radionici"] += 1
                if po_statusu:
                    rez["po_statusu"] += 1
                if gps_nalog:
                    rez["gps_i_nalog"] += 1
                if ima_nalog:
                    rez["s_otvorenim_nalogom"] += 1
    except Exception as e:  # noqa: BLE001
        log.warning("broj_u_radionici greška: %s", e)
    return rez


def status() -> dict:
    """Dijagnostika Flota OS nadzora (za voditelje) — je li živ i što vidi."""
    from .database import SessionLocal
    from .models import Korisnik, Nalog, StatusNaloga, Uloga

    sada = datetime.now(timezone.utc)
    aktivni_info = []
    voditelja_s_pushom = 0
    with SessionLocal() as db:
        voditelja_s_pushom = (
            db.query(Korisnik)
            .filter(Korisnik.uloga.in_([Uloga.voditelj, Uloga.poslovodja]),
                    Korisnik.push_subscription.isnot(None))
            .count()
        )
        for n in db.query(Nalog).filter(Nalog.status == StatusNaloga.u_radu).all():
            gb = n.vozilo.gb if n.vozilo else None
            p = _zadnje_pozicije.get(str(gb)) if gb else None
            info = {
                "nalog_id": n.id, "gb": gb,
                "ima_poziciju": bool(p),
                "zastarjelo": bool(p and (p.get("zastarjelo") or _prestaro(p.get("vrijeme")))),
                "vec_javljeno": bool(n.izvan_radione_javljeno),
                "udaljenost_m": None, "vani": None,
            }
            if p and not info["zastarjelo"]:
                d = udaljenost_m(p["lat"], p["lon"], settings.radiona_lat, settings.radiona_lon)
                info["udaljenost_m"] = int(d)
                info["vani"] = d > settings.radiona_radius_m
            aktivni_info.append(info)

    def _iso(dt: datetime | None) -> str | None:
        return dt.isoformat() if dt else None

    return {
        "konfigurirano": konfigurirano(),
        "push_omogucen": push_omogucen(),
        "voditelja_s_pushom": voditelja_s_pushom,
        "zadnje_osvjezeno": _iso(_zadnje_osvjezeno),
        "zadnji_pokusaj": _iso(_zadnji_pokusaj),
        "sekundi_od_osvjezenja": int((sada - _zadnje_osvjezeno).total_seconds()) if _zadnje_osvjezeno else None,
        "broj_pozicija": _broj_pozicija,
        "zadnja_greska": _zadnja_greska,
        "radius_m": settings.radiona_radius_m,
        "interval_s": max(30, int(settings.flota_interval_s)),
        "aktivni_nalozi": aktivni_info,
    }
