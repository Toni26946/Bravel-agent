"""📱 Pitaj vozača za broj (Toni 16.12.2026.): vozač nema WhatsApp na službenom broju, pa osoba koja
radi Prikapčanje (Karthick) dobije karticu „pitaj vozača … za broj na kojem ima WhatsApp i upiši ga
ovdje". Upisani broj ide u Flotin Imenik (odjel VOZAČI) — vozača Flota nađe po GB-u kamiona.
Iz sustava se vozaču NE šalje nikakva poruka.

Popis pitanja je u postavci (ključ-vrijednost, bez nove tablice). Ako Flota u trenutku upisa ne
odgovori, broj ostaje zapisan („čeka Flotu") i pozadinska petlja ga pošalje kasnije; kad Flota
potvrdi, u RN-u ostaju samo zadnje 3 znamenke."""
import asyncio
import json
import logging
import re
from datetime import datetime, timezone

from .config import settings
from .models import Postavka

log = logging.getLogger("pitaj_broj")

KLJUC = "pitaj_broj_vozaca"
# Prvo pitanje (jednokratno, dok postavka ne postoji): kamion 372.
POCETNO = [{"gb": "372", "vozac": "Kuten Miroslav", "status": "otvoreno"}]
PONOVI_S = 600


def normaliziraj_broj(tekst: str | None) -> str | None:
    """„091 123 4567" → „+385911234567"; „00385…" / „+385…" ostaju međunarodni. Bez pozivnog broja
    države (ni 0 ni + na početku) ili krive duljine → None."""
    s = re.sub(r"[\s\-/().]", "", tekst or "")
    if s.startswith("00"):
        s = "+" + s[2:]
    elif s.startswith("0"):
        s = "+385" + s[1:]
    if not re.fullmatch(r"\+[1-9]\d{7,14}", s):
        return None
    return s


def _gb(v) -> str:
    s = str(v or "").strip()
    return s.lstrip("0") or s


def ucitaj(db) -> list[dict]:
    if settings.demo:          # demo nema vanjskih veza ni pravih vozača
        return []
    p = db.get(Postavka, KLJUC)
    if p is None:
        return [dict(x) for x in POCETNO]
    try:
        popis = json.loads(p.vrijednost or "[]")
    except ValueError:
        return []
    return [x for x in popis if isinstance(x, dict) and x.get("gb")]


def spremi(db, popis: list[dict]) -> None:
    p = db.get(Postavka, KLJUC)
    if p is None:
        p = Postavka(kljuc=KLJUC)
        db.add(p)
    p.vrijednost = json.dumps(popis, ensure_ascii=False)
    db.commit()


def otvorena(db) -> list[dict]:
    """Pitanja koja još čekaju upis — za karticu."""
    return [{"gb": x["gb"], "vozac": x.get("vozac")} for x in ucitaj(db) if x.get("status", "otvoreno") == "otvoreno"]


def stanje(db) -> list[dict]:
    """Sva pitanja sa statusom; broj samo zadnje 3 znamenke."""
    return [{"gb": x["gb"], "vozac": x.get("vozac"), "status": x.get("status", "otvoreno"),
             "broj_kraj": x.get("broj_kraj"), "upisao": x.get("upisao"), "kada": x.get("kada")} for x in ucitaj(db)]


def _zavrsi(x: dict, ime: str | None = None) -> None:
    x["status"] = "upisano"
    x["broj_kraj"] = (x.pop("broj", None) or "")[-3:] or x.get("broj_kraj")
    if ime:
        x["vozac"] = ime


async def upisi(db, gb: str, broj: str, korisnik_ime: str) -> dict:
    """Karthick je upisao broj. Vraća {"ok", "flota"}; ValueError = nema takvog otvorenog pitanja,
    PermissionError = Flota je odbila broj kao neispravan (400)."""
    from . import flota
    popis = ucitaj(db)
    x = next((p for p in popis if _gb(p["gb"]) == _gb(gb) and p.get("status", "otvoreno") == "otvoreno"), None)
    if x is None:
        raise ValueError(gb)
    kod, tijelo = await flota.upisi_broj_vozaca(x["gb"], broj, f"Radni nalozi · {korisnik_ime}")
    if kod == 400:
        raise PermissionError(gb)
    x.update({"broj": broj, "upisao": korisnik_ime, "kada": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    if kod == 200:
        _zavrsi(x, (tijelo or {}).get("ime"))
    else:                      # Flota ne odgovara / još ne zna rutu / ne nalazi vozača → pokušat će petlja
        x["status"] = "ceka_flotu"
        x["flota_kod"] = kod
        log.warning("Pitaj broj: GB %s — Flota %s, broj čeka ponovni pokušaj", x["gb"], kod)
    spremi(db, popis)
    return {"ok": True, "flota": kod == 200}


async def ponovi(db) -> int:
    """Brojevi koji čekaju Flotu → pošalji ponovno. Vraća koliko ih je prošlo."""
    from . import flota
    popis = ucitaj(db)
    proslo = 0
    for x in popis:
        if x.get("status") != "ceka_flotu" or not x.get("broj"):
            continue
        kod, tijelo = await flota.upisi_broj_vozaca(x["gb"], x["broj"], f"Radni nalozi · {x.get('upisao') or '?'}")
        x["flota_kod"] = kod
        if kod == 200:
            _zavrsi(x, (tijelo or {}).get("ime"))
            proslo += 1
    if any(x.get("flota_kod") is not None for x in popis):
        spremi(db, popis)
    return proslo


async def petlja() -> None:
    from .database import SessionLocal
    while True:
        await asyncio.sleep(PONOVI_S)
        try:
            with SessionLocal() as db:
                if any(x.get("status") == "ceka_flotu" for x in ucitaj(db)):
                    await ponovi(db)
        except Exception as e:  # noqa: BLE001
            log.warning("Pitaj broj petlja: %s", e)
