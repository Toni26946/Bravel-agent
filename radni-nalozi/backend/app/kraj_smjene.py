"""Kraj smjene — pitaj mehaničare koji još rade jesu li gotovi za danas.

Na kraju radnog vremena (pon–pet 15:00, subota 14:00; nedjeljom ništa) svakom
mehaničaru koji AKTIVNO radi (mjerač teče) pošalje se WhatsApp s linkom ?kraj=1
gdje bira: „Ostajem dulje" ili „Gotov za danas". Pon–pet u 17:00 ide DRUGI krug
(Veljko 29.11.2026., #471: iznimno se radi do 17:00) — svakome tko i tada još ima
otvoren status (rekao „Ostajem dulje" ili je počeo raditi poslije 15 h). Ako u `CEKANJE_MIN` minuta nema
odgovora → njegovi pokrenuti zadaci se automatski zatvore kao „Nije gotovo"
(pauza, čuvaju vrijeme).

SIGURNOST:
- cijela petlja radi SAMO ako je `kraj_smjene_on` upaljen (zadano isključeno);
- u test-modu (`dispecer_test_broj` postavljen) poruke idu na test broj, pa se
  auto-zatvaranje PRESKAČE (pravi rad se ne dira dok se testira).

Radi u pozadini (asyncio petlja), kao i podsjetnici.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from .config import settings
from .database import SessionLocal
from .models import Korisnik, MehanicarLink, Zadatak
from .routers.dispecer import _red, posalji_poveznicu, radi_na
from .routers.nalozi import _auto_status_naloga, _zatvori_kao_nije_gotovo
from .routers.plan import _gb, _hr_now

log = logging.getLogger("kraj_smjene")

_INTERVAL = 60          # provjera svake minute
CEKANJE_MIN = 15        # bez odgovora ovoliko min → auto "Nije gotovo"
_PROZOR_MIN = 30        # pitanje se šalje samo u prvih 30 min nakon kraja smjene (ne kasno)
# Toni 19.11.2026.: link otvara BAŠ taj zadatak — klikne ✅ Gotovo / ⏸ Nije gotovo / Ostajem dulje.
# Tekst je u poruke.py („wa_kraj_smjene") na jeziku mehaničara (07.12.2026.).


def _kraj_sat(hr: datetime) -> int | None:
    """Sat kraja smjene za dani HR datum: pon–pet 15, subota 14, nedjelja ništa."""
    wd = hr.weekday()        # 0=pon … 5=sub 6=ned
    if wd <= 4:
        return 15
    if wd == 5:
        return 14
    return None


def _krugovi(hr: datetime) -> list[int]:
    """Sati u kojima se pita: redovni kraj smjene + pon–pet produženi kraj u 17:00
    (#471 — tko je ostao dulje, iznimno radi do 17 h)."""
    sat = _kraj_sat(hr)
    if sat is None:
        return []
    return [sat, 17] if hr.weekday() <= 4 else [sat]


def _aktivni_radnici(db) -> list[Korisnik]:
    """Mehaničari koji trenutno rade (NJIHOV mjerač teče — kod zajedničke operacije
    gleda se svaki posebno)."""
    zad = (db.query(Zadatak)
           .filter(Zadatak.zapoceto.isnot(None), Zadatak.gotovo.is_(False)).all())
    po_id: dict[int, Korisnik] = {}
    for z in zad:
        for r in z.radnici:
            if radi_na(z, r.id):
                po_id[r.id] = r
    return list(po_id.values())


def _poruka(db, r: Korisnik) -> str:
    """Tekst poruke s GB-om i opisom zadatka na kojem radi — na jeziku mehaničara."""
    from .poruke import jezik_od, tekst
    zadatak = ""
    for (n, _op, z) in _red(db, r):
        if radi_na(z, r.id):
            opis = (z.opis or "").strip().replace("{", "(").replace("}", ")")   # poruka ide kroz .format(url=)
            opis = (opis[:60] + "…") if len(opis) > 60 else opis
            zadatak = f"GB {_gb(n)}{(' — ' + opis) if opis else ''}. "
            break
    return tekst(jezik_od(r), "wa_kraj_smjene", zadatak=zadatak) + " {url}"


def _tik(db, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    hr = _hr_now()
    offset = hr.replace(tzinfo=None) - now.replace(tzinfo=None)   # HR = UTC + offset
    test_mod = bool((settings.dispecer_test_broj or "").strip())

    def pitano_hr(link: MehanicarLink) -> datetime | None:
        """Kad je pitan, u HR vremenu (naivno) — ili None."""
        if not link.smjena_pitano:
            return None
        p = link.smjena_pitano
        if p.tzinfo is None:
            p = p.replace(tzinfo=timezone.utc)
        return (p + offset).replace(tzinfo=None)

    def pitano_danas(link: MehanicarLink) -> bool:
        p = pitano_hr(link)
        return p is not None and p.date() == hr.date()

    # 1) Pitanje — unutar prozora [krug, krug+_PROZOR_MIN) i ako još radi. Krugovi:
    #    redovni kraj (15/14 h) i pon–pet 17 h; u svakom krugu najviše jednom.
    sat = next((k for k in _krugovi(hr) if hr.hour == k and hr.minute < _PROZOR_MIN), None)
    if sat is not None:
        for r in _aktivni_radnici(db):
            link = db.query(MehanicarLink).filter(MehanicarLink.radnik_id == r.id,
                                                  MehanicarLink.aktivan.is_(True)).first()
            if link and pitano_danas(link) and pitano_hr(link).hour >= sat:
                continue   # u ovom krugu je već pitan
            # gb nije bitan za ovu poruku (poruka_override)
            rez = posalji_poveznicu(db, r, "", "", settings.javni_url,
                                    poruka_override=_poruka(db, r), link_suffix="?kraj=1")
            if rez.get("poslano"):
                link = db.query(MehanicarLink).filter(MehanicarLink.radnik_id == r.id).first()
                if link:
                    link.smjena_pitano = now
                    link.smjena_odgovor = None
                    db.commit()
                log.info("Kraj smjene: pitanje poslano za %s", r.ime)

    # 2) Auto-zatvaranje — pitan danas, bez odgovora, isteklo CEKANJE_MIN (ne u test-modu).
    if not test_mod:
        granica = now - timedelta(minutes=CEKANJE_MIN)
        linkovi = (db.query(MehanicarLink)
                   .filter(MehanicarLink.smjena_pitano.isnot(None),
                           MehanicarLink.smjena_odgovor.is_(None)).all())
        for link in linkovi:
            if not pitano_danas(link):
                continue
            p = link.smjena_pitano
            if p.tzinfo is None:
                p = p.replace(tzinfo=timezone.utc)
            if p > granica:
                continue  # još ima vremena za odgovor
            zatvoreno = 0
            for (_n, _op, z) in _red(db, link.radnik):
                if z.zapoceto or (z.utroseno_sek or 0) > 0:
                    _zatvori_kao_nije_gotovo(z)
                    _auto_status_naloga(db, z.operacija.nalog, link.radnik)
                    zatvoreno += 1
            link.smjena_odgovor = "auto"
            db.commit()
            if zatvoreno:
                log.info("Kraj smjene: auto 'Nije gotovo' za %s (%d zadataka)",
                         link.radnik.ime, zatvoreno)


def _tik_sesija() -> None:
    with SessionLocal() as db:
        _tik(db)


async def petlja() -> None:
    log.info("Kraj-smjene nadzor pokrenut (interval %ss, čekanje %smin).", _INTERVAL, CEKANJE_MIN)
    while True:
        try:
            if settings.kraj_smjene_on:
                # u niti — sinkroni upiti u glavnoj petlji zaustave cijeli RN (09.12.2026., #653)
                await asyncio.to_thread(_tik_sesija)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # ne ruši petlju
            log.warning("Kraj-smjene tik iznimka: %s", e)
        await asyncio.sleep(_INTERVAL)
