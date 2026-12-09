"""Dnevni podsjetnik za inventuru skladišta (Toni 09.12.2026.).

Skladištar Akshay broji artikle po policama u Skladište → Inventura. Dok inventura nije gotova,
radnim danom (pon–pet) od 08:30 dobije JEDNU WhatsApp poruku na engleskom: koliko je regala
gotovo, koliko polica i artikala je prebrojano i poveznicu na Inventuru.

- „Regal gotov" = SVAKA njegova polica (1 … broj polica) ima barem jedan upisan artikl.
  Posebne oznake „regal završen" nema; prazna polica se može riješiti tako da se regalu u
  Inventuri smanji broj polica.
- Kad su svi regali gotovi, podsjetnik se sam gasi (zapiše `gotovo_od`) i više ne šalje.
  Toniju to javlja Moj mozak u jutarnjem pregledu (čita GET /api/inventura/napredak).
- Prekidač `inventura_podsjetnik_on` (fly.toml); `inventura_podsjetnik_test_broj` = proba
  samo na taj broj. Šalje se preko bravel-agenta (/api/vozac/nalog, slobodan tekst); ako je
  24 h prozor zatvoren (131047), bravel-agent isti tekst sam ponovi predloškom.
- Najviše jedna poruka na dan (zapis PRIJE slanja, da se nakon pada ne ponovi).

Radi u pozadini (asyncio petlja), kao podsjetnik za alat.
"""
import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from .config import settings
from .database import SessionLocal
from .models import InventuraStavka, SkladisteRegal

log = logging.getLogger("inventura_podsjetnik")

_INTERVAL = 60            # provjera svake minute
SAT_OD = (8, 30)          # radnim danom od 08:30 …
SAT_DO = (12, 0)          # … do podneva (ako je server bio ugašen u 08:30, pošalje kasnije)
_PUT = "/skladiste/inventura"


def _hr_now() -> datetime:
    from .routers.plan import _hr_now as hr
    return hr()


def _datoteka() -> Path:
    """Stanje uz bazu na trajnom volumenu (izvan javne /uploads)."""
    return Path(settings.upload_dir).resolve().parent / "inventura_podsjetnik.json"


def _citaj() -> dict:
    try:
        d = json.loads(_datoteka().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _pisi(d: dict) -> None:
    put = _datoteka()
    put.parent.mkdir(parents=True, exist_ok=True)
    tmp = put.with_name(put.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, put)


def _kljuc_regala(oznaka: str) -> list:
    import re
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", oznaka or "")]


def napredak(db) -> dict:
    """Koliko je inventure gotovo (po regalima i policama)."""
    regali = sorted(db.query(SkladisteRegal).all(), key=lambda r: _kljuc_regala(r.oznaka))
    upisano: dict[int, set] = {}
    stavki = 0
    for regal_id, polica in db.query(InventuraStavka.regal_id, InventuraStavka.polica).all():
        upisano.setdefault(regal_id, set()).add(polica)
        stavki += 1
    gotovi, nedovrseni = [], []
    polica_ukupno = polica_gotovo = 0
    for r in regali:
        n = max(int(r.police or 0), 0)
        imaju = {p for p in upisano.get(r.id, set()) if 1 <= p <= n}
        polica_ukupno += n
        polica_gotovo += len(imaju)
        (gotovi if n and len(imaju) == n else nedovrseni).append(r.oznaka)
    return {
        "regala": len(regali), "regala_gotovo": len(gotovi),
        "polica": polica_ukupno, "polica_gotovo": polica_gotovo,
        "stavki": stavki, "nedovrseni": nedovrseni,
        "gotovo": bool(regali) and not nedovrseni,
    }


def poruka(n: dict) -> str:
    """Tekst podsjetnika (engleski — Akshay)."""
    sljedeci = f" Next rack: {n['nedovrseni'][0]}." if n["nedovrseni"] else ""
    stavke = f"{n['stavki']} item{'' if n['stavki'] == 1 else 's'}"
    return (f"Inventory: {n['regala_gotovo']} of {n['regala']} racks done "
            f"({n['polica_gotovo']} of {n['polica']} shelves, {stavke} counted).{sljedeci} "
            f"Today please continue: {settings.javni_url.rstrip('/')}{_PUT}")


def _posalji(tekst: str) -> dict:
    """WhatsApp preko bravel-agenta (slobodan tekst; 131047 → bravel-agent ponovi predloškom)."""
    if not (settings.bravel_agent_url and settings.bravel_agent_kljuc):
        return {"poslano": False, "razlog": "bravel-agent nije podešen"}
    broj = (settings.inventura_podsjetnik_test_broj or "").strip() or settings.inventura_podsjetnik_broj
    body = {"vozac": settings.inventura_podsjetnik_ime, "broj": broj, "poruka": tekst,
            "slobodno": True, "jezik": "en", "opis": "inventura podsjetnik"}
    try:
        import httpx
        r = httpx.post(f"{settings.bravel_agent_url.rstrip('/')}/api/vozac/nalog", json=body,
                       headers={"X-Api-Key": settings.bravel_agent_kljuc}, timeout=15)
        ok = r.status_code < 300 and bool(r.json().get("ok"))
        return {"poslano": True} if ok else {"poslano": False, "razlog": f"bravel-agent {r.status_code}: {r.text[:150]}"}
    except Exception as e:  # noqa: BLE001
        return {"poslano": False, "razlog": str(e)[:150]}


def stanje(db) -> dict:
    """Napredak + stanje podsjetnika (za mozak i provjeru)."""
    d = _citaj()
    return {**napredak(db), "podsjetnik_ukljucen": bool(settings.inventura_podsjetnik_on),
            "gotovo_od": d.get("gotovo_od"), "zadnje_slanje": d.get("zadnje_slanje"),
            "rezultat": d.get("rezultat")}


def _tik(db, hr: datetime | None = None, now: datetime | None = None) -> int:
    """Pošalji podsjetnik ako je vrijeme. Vrati 1 ako je poslan, inače 0."""
    if settings.demo or not settings.inventura_podsjetnik_on:
        return 0
    hr = hr or _hr_now()
    now = now or datetime.now(timezone.utc)
    d = _citaj()
    if d.get("gotovo_od"):
        return 0                                  # inventura gotova → podsjetnik ugašen
    n = napredak(db)
    if n["gotovo"]:                               # provjera u svako doba — mozak to javi sljedeće jutro
        d["gotovo_od"] = now.isoformat(timespec="seconds")
        _pisi(d)
        log.info("Inventura gotova (%d regala) — podsjetnik se gasi.", n["regala"])
        return 0
    if hr.weekday() > 4 or not (SAT_OD <= (hr.hour, hr.minute) < SAT_DO):
        return 0
    danas = hr.date().isoformat()
    if d.get("zadnje_slanje") == danas:
        return 0
    d["zadnje_slanje"] = danas                    # zapis PRIJE slanja (bez ponavljanja nakon pada)
    _pisi(d)
    rez = _posalji(poruka(n))
    d["rezultat"] = "poslano" if rez.get("poslano") else f"NIJE: {rez.get('razlog')}"
    _pisi(d)
    log.info("Podsjetnik za inventuru (%d/%d regala): %s", n["regala_gotovo"], n["regala"], d["rezultat"])
    return 1 if rez.get("poslano") else 0


def _krug() -> int:
    with SessionLocal() as db:
        return _tik(db)


async def petlja() -> None:
    log.info("Podsjetnik za inventuru pokrenut (uključen: %s).", settings.inventura_podsjetnik_on)
    while True:
        try:
            await asyncio.to_thread(_krug)        # baza + WhatsApp su sinkroni
        except asyncio.CancelledError:
            raise
        except Exception as e:  # ne ruši petlju
            log.warning("Podsjetnik za inventuru — iznimka: %s", e)
        await asyncio.sleep(_INTERVAL)
