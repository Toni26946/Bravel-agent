"""Podsjetnik „vrati specijalni alat" (WhatsApp prijava Veljka #584, 07.12.2026.).

„Napravi da 15 min prije kraja radnog vremena radnik i skladištar dobiju obavijest da
treba vratiti specijalan alat ako ga još nije vratio."

- Kraj radnog vremena je isti kao za kraj smjene: pon–pet 15:00, subota 14:00, nedjeljom
  ništa (`kraj_smjene._kraj_sat`). Podsjetnik ide u prozoru [kraj − 15 min, kraj).
- Za svaki alat koji je još kod radnika (posudba bez `vraceno`):
  · SKLADIŠTARI dobiju jedan push s popisom alata i kod koga su;
  · RADNIK dobije push (ako je uključio obavijesti) — a WhatsApp SAMO kad je upaljen
    `alat_podsjetnik_wa_on` (poruke radnicima odobrava Toni), kroz isti kanal i brane
    kao dispečer (`posalji_poveznicu`: dispecer_wa_on, test broj, broj iz imenika).
- Svaka posudba dobije podsjetnik najviše jednom na dan (`podsjetnik_poslan`).

Radi u pozadini (asyncio petlja), kao i kraj smjene.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from .config import settings
from .database import SessionLocal
from .models import Korisnik, SpecijalniAlat, SpecijalniAlatPosudba, Uloga
from .push import obavijesti_korisnika, obavijesti_ulogu

log = logging.getLogger("alat_podsjetnik")

_INTERVAL = 60          # provjera svake minute
PRIJE_MIN = 15          # koliko minuta prije kraja radnog vremena
_URL = "/alat-radnika"


def _hr_now() -> datetime:
    from .routers.plan import _hr_now as hr
    return hr()


def _u_prozoru(hr: datetime) -> bool:
    """Je li HR vrijeme unutar [kraj − PRIJE_MIN, kraj) današnjeg radnog vremena."""
    from .kraj_smjene import _kraj_sat
    sat = _kraj_sat(hr)
    if sat is None:
        return False
    kraj = hr.replace(hour=sat, minute=0, second=0, microsecond=0)
    return kraj - timedelta(minutes=PRIJE_MIN) <= hr < kraj


def _poslan_danas(p: SpecijalniAlatPosudba, hr: datetime, offset: timedelta) -> bool:
    if p.podsjetnik_poslan is None:
        return False
    t = p.podsjetnik_poslan
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (t.replace(tzinfo=None) + offset).date() == hr.date()


def _whatsapp_radniku(db, radnik: Korisnik, nazivi: list[str]) -> None:
    """WhatsApp radniku — samo ako je izričito upaljeno (vidi config)."""
    if not settings.alat_podsjetnik_wa_on or radnik is None:
        return
    from .routers.dispecer import posalji_poveznicu
    from .poruke import jezik_od, tekst
    popis = ", ".join(nazivi).replace("{", "(").replace("}", ")")   # ide kroz .format(url=)
    poruka = tekst(jezik_od(radnik), "wa_vrati_alat", min=PRIJE_MIN, popis=popis) + " {url}"
    rez = posalji_poveznicu(db, radnik, "", "", settings.javni_url, poruka_override=poruka)
    if not rez.get("poslano"):
        log.info("Podsjetnik za alat: WhatsApp nije poslan (%s)", rez.get("razlog") or "greška")


def _tik(db, now: datetime | None = None, hr: datetime | None = None) -> int:
    """Pošalji podsjetnike ako je vrijeme. Vrati broj posudbi za koje je poslan."""
    now = now or datetime.now(timezone.utc)
    hr = hr or _hr_now()
    if not _u_prozoru(hr):
        return 0
    offset = hr.replace(tzinfo=None) - now.replace(tzinfo=None)   # HR = UTC + offset

    otvorene = (db.query(SpecijalniAlatPosudba)
                .join(SpecijalniAlat, SpecijalniAlat.id == SpecijalniAlatPosudba.alat_id)
                .filter(SpecijalniAlatPosudba.vraceno.is_(None),
                        SpecijalniAlat.aktivan.is_(True))
                .order_by(SpecijalniAlatPosudba.uzeto).all())
    nove = [p for p in otvorene if not _poslan_danas(p, hr, offset)]
    if not nove:
        return 0

    # Grupiraj po radniku: {radnik_id/ime: (radnik, [nazivi])}
    po_radniku: dict = {}
    for p in nove:
        alat = db.get(SpecijalniAlat, p.alat_id)
        kljuc = p.radnik_id or p.radnik_ime
        radnik = db.get(Korisnik, p.radnik_id) if p.radnik_id else None
        po_radniku.setdefault(kljuc, [radnik, p.radnik_ime, []])[2].append(alat.naziv)

    # 1) Radnik — push (ako ga je uključio) + WhatsApp (samo ako je upaljeno).
    for radnik, _ime, nazivi in po_radniku.values():
        if radnik is None or not radnik.aktivan:
            continue
        from .poruke import jezik_od, tekst
        jez = jezik_od(radnik)   # na jeziku radnika (07.12.2026.)
        obavijesti_korisnika(db, radnik.id, tekst(jez, "push_vrati_alat_naslov"),
                             tekst(jez, "push_vrati_alat", min=PRIJE_MIN, popis=", ".join(nazivi)),
                             url="/")  # /alat-radnika radnik ne smije otvoriti
        _whatsapp_radniku(db, radnik, nazivi)

    # 2) Skladištari — jedan push sa svim alatom koji još nije vraćen.
    redovi = [f"{', '.join(nazivi)} ({ime})" for _r, ime, nazivi in po_radniku.values()]
    obavijesti_ulogu(db, Uloga.skladistar, "Specijalni alat nije vraćen",
                     f"Za {PRIJE_MIN} min je kraj radnog vremena. Još nije vraćeno: "
                     f"{'; '.join(redovi)}.", url=_URL)

    for p in nove:
        p.podsjetnik_poslan = now
    db.commit()
    log.info("Podsjetnik za specijalni alat poslan (%d alata, %d radnika).",
             len(nove), len(po_radniku))
    return len(nove)


def _krug() -> int:
    with SessionLocal() as db:
        return _tik(db)


async def petlja() -> None:
    log.info("Podsjetnik za specijalni alat pokrenut (interval %ss, %s min prije kraja).",
             _INTERVAL, PRIJE_MIN)
    while True:
        try:
            # Baza + push + WhatsApp su sinkroni i znaju trajati sekundama — u zasebnoj niti,
            # da ne koče aplikaciju (event loop) dok se šalje (tjedni pregled 07.12.2026.).
            await asyncio.to_thread(_krug)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # ne ruši petlju
            log.warning("Podsjetnik za alat — iznimka: %s", e)
        await asyncio.sleep(_INTERVAL)
