"""Dojava „kamere radione ne daju sliku" (Toni 08.12.2026.: „nek ide u radno vrijeme poruka Bahalu").

Računalo u uredu šalje stanje kamera hale svakih ~20 s (routers/radiona3d.py, POST /stanje). Kad ono
ŠALJE, a nijedna kamera ne daje sliku dulje od 10 min, uzrok je u radioni: laptop preko kojeg kamere
idu van je ugašen ili bez interneta. To može riješiti samo netko tko je tamo, pa poruku dobiva
poslovođa (`settings.radiona_kamere_dojava_korisnici`) — WhatsApp (isti put kao upozorenje s valjaka)
i obavijest u aplikaciji.

- Samo u radno vrijeme: pon–pet 7:30–15:00, subota 7:30–14:00, nedjeljom ništa. Kvar koji počne
  izvan toga javlja se idući radni dan u 7:30 ako još traje.
- Jedan kvar = jedna poruka na dan; ako kamere samo trepere (rade pa opet stanu), nova poruka ide
  najranije za 3 sata (poruke se plaćaju).
- Kad računalo u uredu NE šalje, ne zna se rade li kamere → ne javlja se ništa (to u radioni ne
  može nitko popraviti).

Radi u pozadini (asyncio petlja), kao podsjetnik za alat.
"""
import asyncio
import json
import logging
import time
from datetime import datetime, timedelta

from .config import settings
from .database import SessionLocal
from .models import Korisnik
from .push import obavijesti_korisnika

log = logging.getLogger("radiona_kamere")

_INTERVAL = 60            # provjera svake minute
URED_SVJEZE_S = 180       # stanje starije od ovoga = računalo u uredu ne šalje → ne zna se
BEZ_SLIKE_S = 600         # koliko dugo nijedna kamera ne daje sliku prije poruke
RAZMAK_S = 3 * 3600       # novi kvar isti dan: najranije ovoliko nakon zadnje poruke
POCETAK = (7, 30)         # od kada se javlja (kraj je kraj smjene: 15 h, subotom 14 h)
_URL = "/radiona-3d"


def _hr_now() -> datetime:
    from .routers.plan import _hr_now as hr
    return hr()


def _u_radno_vrijeme(hr: datetime) -> bool:
    from .kraj_smjene import _kraj_sat
    kraj = _kraj_sat(hr)
    if kraj is None:
        return False
    return POCETAK <= (hr.hour, hr.minute) and hr.hour < kraj


def _mapa():
    from .routers.radiona3d import _mapa as mapa
    return mapa()


def _citaj(ime: str) -> dict:
    try:
        d = json.loads((_mapa() / ime).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _pisi(ime: str, d: dict) -> None:
    from .routers.radiona3d import _zapisi
    _zapisi(_mapa() / ime, json.dumps(d, ensure_ascii=False).encode("utf-8"))


def _kamere_rade(stanje: dict, sad: float) -> bool | None:
    """True/False = barem jedna kamera daje sliku / nijedna; None = ne zna se (ured ne šalje)."""
    primljeno = stanje.get("primljeno")
    if not isinstance(primljeno, (int, float)) or sad - primljeno > URED_SVJEZE_S:
        return None
    kamere = stanje.get("kamere")
    if not isinstance(kamere, dict) or not kamere:
        return None
    return any(isinstance(k, dict) and k.get("radi") for k in kamere.values())


def _primatelji(db) -> list[Korisnik]:
    imena = {x.strip().lower() for x in (settings.radiona_kamere_dojava_korisnici or "").split(",") if x.strip()}
    if not imena:
        return []
    return [k for k in db.query(Korisnik).filter(Korisnik.aktivan.is_(True)).all()
            if (k.korisnicko_ime or "").strip().lower() in imena]


def _whatsapp(k: Korisnik, poruka: str) -> dict:
    from .routers.cartec import _wa_tekst
    return _wa_tekst(k, poruka)


def _posalji(db, od_hr: datetime, hr: datetime) -> list[str]:
    from .poruke import jezik_od, tekst
    od = od_hr.strftime("%H:%M") if od_hr.date() == hr.date() else od_hr.strftime("%d.%m. %H:%M")
    ishodi = []
    for k in _primatelji(db):
        jez = jezik_od(k)
        poruka = tekst(jez, "kamere_stale", od=od)
        try:
            obavijesti_korisnika(db, k.id, tekst(jez, "push_kamere_stale_naslov"), poruka, url=_URL)
        except Exception as e:  # noqa: BLE001 — push ne smije spriječiti WhatsApp
            log.warning("Dojava kamera — push %s: %s", k.ime, e)
        try:
            r = _whatsapp(k, poruka)
        except Exception as e:  # noqa: BLE001
            r = {"poslano": False, "razlog": f"greška: {e}"}
        ishodi.append(f"{k.ime}: WhatsApp {'poslan' if r.get('poslano') else 'NIJE — ' + str(r.get('razlog'))}")
    return ishodi


def _tik(db, sad: float | None = None, hr: datetime | None = None) -> int:
    """Provjeri kamere i po potrebi pošalji poruku. Vrati broj primatelja kojima je poslana."""
    if settings.demo:
        return 0
    sad = sad or time.time()
    hr = hr or _hr_now()
    rade = _kamere_rade(_citaj("stanje.json"), sad)
    if rade is None:
        return 0
    d = _citaj("kamere_dojava.json")
    od = d.get("od")
    if rade:
        if od:
            d["od"] = None
            _pisi("kamere_dojava.json", d)
            log.info("Kamere radione opet daju sliku.")
        return 0
    if not od:
        d["od"] = od = sad
        _pisi("kamere_dojava.json", d)
    if sad - od < BEZ_SLIKE_S or not _u_radno_vrijeme(hr):
        return 0
    javljeno = d.get("javljeno")
    if javljeno:
        javljeno_hr = hr - timedelta(seconds=sad - javljeno)
        if javljeno_hr.date() == hr.date() and (javljeno >= od or sad - javljeno < RAZMAK_S):
            return 0
    # zapis PRIJE slanja — da se nakon pada usred slanja poruka ne ponovi
    d["javljeno"] = sad
    _pisi("kamere_dojava.json", d)
    ishodi = _posalji(db, hr - timedelta(seconds=sad - od), hr)
    d["rezultat"] = ("; ".join(ishodi) or "nema primatelja")[:500]
    _pisi("kamere_dojava.json", d)
    log.info("Kamere radione ne daju sliku — poruka: %s", d["rezultat"])
    return len(ishodi)


def _krug() -> int:
    with SessionLocal() as db:
        return _tik(db)


async def petlja() -> None:
    log.info("Dojava kamera radione pokrenuta (interval %ss, nakon %s min bez slike).",
             _INTERVAL, BEZ_SLIKE_S // 60)
    while True:
        try:
            await asyncio.to_thread(_krug)   # datoteke + push + WhatsApp su sinkroni
        except asyncio.CancelledError:
            raise
        except Exception as e:  # ne ruši petlju
            log.warning("Dojava kamera — iznimka: %s", e)
        await asyncio.sleep(_INTERVAL)
