"""Podsjetnik skladištaru kad naručeni dio kasni (Toni 07.12.2026.).

Uz brzu narudžbu skladištar upiše očekivani rok isporuke. Kad rok prođe, a dio nije
(sav) stigao, SKLADIŠTARI dobiju push: „Kasni: 2× pločice (GB 438) od CIAK TRUCK —
3 dana. Zovi dobavljača." Jednom dnevno (radnim danom od 8 h), sve kasne narudžbe u
jednoj poruci. Mehaničaru se NIŠTA ne šalje.

Radi u pozadini (asyncio petlja); baza + push idu u zasebnoj niti da ne koče aplikaciju.
"""
import asyncio
import logging

from .database import SessionLocal
from .models import Korisnik, Uloga
from .poruke import jezik_od, tekst
from .push import obavijesti_korisnika

log = logging.getLogger("narudzbe_kasni")

_INTERVAL = 600     # provjera svakih 10 min
OD_SATA = 8         # podsjetnik ide od 8 h (pon–sub)
_URL = "/skladiste/narudzbe"


def _hr_now():
    from .routers.plan import _hr_now as hr
    return hr()


def _tik(db, hr=None) -> int:
    """Pošalji jedan podsjetnik za sve kasne narudžbe. Vrati broj narudžbi."""
    from .routers.narudzbe import kasne, tekst_kasni
    hr = hr or _hr_now()
    if hr.weekday() == 6 or hr.hour < OD_SATA:
        return 0
    danas = hr.date()
    red = kasne(db, danas)
    if not red:
        return 0
    # Svakom skladištaru na njegovom jeziku (mehaničaru ništa).
    for k in db.query(Korisnik).filter(Korisnik.uloga == Uloga.skladistar, Korisnik.aktivan.is_(True)).all():
        jez = jezik_od(k)
        obavijesti_korisnika(db, k.id, tekst(jez, "push_kasni_naslov"), tekst_kasni(red, danas, jez), url=_URL)
    for n in red:
        n.kasni_javljeno = danas
    db.commit()
    log.info("Podsjetnik 'narudžba kasni' poslan (%d narudžbi).", len(red))
    return len(red)


def _krug() -> int:
    with SessionLocal() as db:
        return _tik(db)


async def petlja() -> None:
    log.info("Podsjetnik za kasne narudžbe pokrenut (interval %ss).", _INTERVAL)
    while True:
        try:
            await asyncio.to_thread(_krug)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # ne ruši petlju
            log.warning("Podsjetnik za kasne narudžbe — iznimka: %s", e)
        await asyncio.sleep(_INTERVAL)
