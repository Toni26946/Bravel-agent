"""📱 Pitaj vozača za broj (Toni 16.12.2026.): vozač nema WhatsApp na službenom broju, pa osoba koja
radi Prikapčanje (Karthick) dobije karticu „pitaj vozača … za broj na kojem ima WhatsApp i upiši ga
ovdje". Upisani broj ide u Flotin Imenik (odjel VOZAČI) — vozača Flota nađe po GB-u kamiona.
Iz sustava se vozaču NE šalje nikakva poruka.

Popis pitanja je u postavci (ključ-vrijednost, bez nove tablice). Ako Flota u trenutku upisa ne
odgovori, broj ostaje zapisan („čeka Flotu") i pozadinska petlja ga pošalje kasnije; kad Flota
potvrdi, u RN-u ostaju samo zadnje 3 znamenke.

🚚 Tko vozi kamion (17.12.2026., odobreno preko dispečera): ista kartica zna i pitanje vrste „vozac"
— kamion se vozi, a u zaduženjima nema vozača. Odgovor je ime s popisa vozača ili „Ne znam"; samo se
ZAPIŠE (ništa se ne šalje i zaduženje se ne mijenja — ime ide dispečeru, upisuje ga Flota). Pitanje
se istoj osobi ne postavlja drugi put, a nestaje i samo čim kamion u Floti dobije vozača."""
import asyncio
import json
import logging
import re
from datetime import datetime, timezone

from .config import settings
from .models import Postavka

log = logging.getLogger("pitaj_broj")

KLJUC = "pitaj_broj_vozaca"
# Prvo pitanje: kamion 372 (broj vozača). Pitanja iz SJEMENA se dodaju jednom — ključ je (gb, vrsta).
POCETNO = [{"gb": "372", "vozac": "Kuten Miroslav", "status": "otvoreno"}]
SJEME = POCETNO + [
    {"gb": "411", "vrsta": "vozac", "status": "otvoreno", "tekst": {
        "hr": "GB 411 se vozi gotovo svaki radni dan (27 dana od kraja listopada), a u zaduženjima nema "
              "upisanog vozača. Tko vozi GB 411?",
        "en": "GB 411 is driven almost every working day (27 days since the end of October), but no driver "
              "is entered in the assignments. Who drives GB 411?"}},
]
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


def _vrsta(x: dict) -> str:
    return x.get("vrsta") or "broj"


def _otvoreno(x: dict) -> bool:
    return x.get("status", "otvoreno") == "otvoreno"


def ucitaj(db) -> list[dict]:
    if settings.demo:          # demo nema vanjskih veza ni pravih vozača
        return []
    p = db.get(Postavka, KLJUC)
    popis: list[dict] = []
    if p is not None:
        try:
            popis = json.loads(p.vrijednost or "[]")
        except ValueError:
            return []
        popis = [x for x in popis if isinstance(x, dict) and x.get("gb")]
    ima = {(_gb(x["gb"]), _vrsta(x)) for x in popis}
    return popis + [dict(x) for x in SJEME if (_gb(x["gb"]), _vrsta(x)) not in ima]


def spremi(db, popis: list[dict]) -> None:
    p = db.get(Postavka, KLJUC)
    if p is None:
        p = Postavka(kljuc=KLJUC)
        db.add(p)
    p.vrijednost = json.dumps(popis, ensure_ascii=False)
    db.commit()


def otvorena(db) -> list[dict]:
    """Pitanja koja još čekaju odgovor — za karticu. Prvo „tko vozi" (odgovor odmah, s popisa), pa
    brojevi (za njih treba prvo pitati vozača)."""
    otv = [x for x in ucitaj(db) if _otvoreno(x)]
    tko = [{"gb": x["gb"], "vrsta": "vozac", "tekst": x.get("tekst") or {}} for x in otv if _vrsta(x) == "vozac"]
    return tko + [{"gb": x["gb"], "vozac": x.get("vozac")} for x in otv if _vrsta(x) == "broj"]


def stanje(db) -> list[dict]:
    """Sva pitanja sa statusom; broj samo zadnje 3 znamenke."""
    return [{"gb": x["gb"], "vrsta": _vrsta(x), "vozac": x.get("vozac"), "status": x.get("status", "otvoreno"),
             "broj_kraj": x.get("broj_kraj"), "odgovor": x.get("odgovor"),
             "upisao": x.get("upisao"), "kada": x.get("kada")} for x in ucitaj(db)]


def odgovori(db, gb: str, vozac: str | None, korisnik_ime: str) -> dict:
    """Odgovor na „Tko vozi GB …?": ime vozača s popisa ili None = „Ne znam". Samo se zapiše.
    ValueError = nema takvog otvorenog pitanja."""
    popis = ucitaj(db)
    x = next((p for p in popis if _vrsta(p) == "vozac" and _gb(p["gb"]) == _gb(gb) and _otvoreno(p)), None)
    if x is None:
        raise ValueError(gb)
    x.update({"status": "odgovoreno" if vozac else "ne_zna", "odgovor": vozac, "upisao": korisnik_ime,
              "kada": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    spremi(db, popis)
    return {"ok": True}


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
    x = next((p for p in popis if _vrsta(p) == "broj" and _gb(p["gb"]) == _gb(gb) and _otvoreno(p)), None)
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
