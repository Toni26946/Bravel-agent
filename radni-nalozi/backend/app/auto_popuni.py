"""Automatsko popunjavanje reda mehaničara (Plan → Radnici).

Od 25.11.2026. (Toni) automatika samo PREDLAŽE: postavi zadatak.prijedlog_radnik_id,
a zadatak mehaničaru pripada tek kad ga poslovođa prihvati (plan.py /prijedlog/…).
Prijedlozi se broje u njegovih 5, odbijeni (prijedlog_odbijeni) mu se ne predlažu ponovno.

Čim nekom prisutnom mehaničaru ostane manje od MIN_ZADATAKA (5) zadataka u redu
(i onaj u tijeku; bez odgođenih; s prijedlozima), predloži mu se sljedeća NEDODIJELJENA operacija:
- redom: HITNO → lista prioriteta (1, 2, 3…) → ostali po redoslijedu plana → nalozi
  koji nisu u planu (od 25.11.2026., stariji prvi);
- kome: SAMO majstorima kojima je skupina tog posla označena (skupine.py — kućice
  „što tko radi"); među njima onaj koji je najviše puta završio tu vrstu posla, pa
  onaj s najmanje zadataka. Kategorija bez skupine / nitko ne smije → ostaje ručno.

Preskaču se: operacije koje čekaju dijelove / vozilo nedostupno, nalozi koji čekaju
dijelove, vozila dalje od 200 m od radione (GPS), pregledi (rade ih pregledari),
odsutni mehaničari (godišnji, bolovanje, teren).

Radnik sa statusom 🏭 Bad Soden (WhatsApp #573, 06.12.2026.) radi u radioni Bravel Logs
u Bad Soden-Salmünsteru: automatski mu se predlažu SAMO vozila do 50 km od te radione
(po GPS-u; bez svježeg GPS-a ništa), a ostali radnici ta vozila ne dobivaju (nisu u
radioni u Vrbovcu). Ručno mu se može dodijeliti bilo što.

Prekidač: Postavka `plan_auto_popuni` ("0" = ugašeno; zadano upaljeno).
Zove se iz pozadinske petlje (svaku minutu) i odmah nakon mehaničareve akcije.
"""
import logging

from sqlalchemy import or_
from sqlalchemy.orm import Session

from . import flota, norme, skupine
from .config import settings
from .models import Korisnik, Nalog, StatusNaloga, Uloga, Zadatak

log = logging.getLogger("auto_popuni")

KLJUC = "plan_auto_popuni"
KLJUC_RESET_RED = "plan_red_ruc_reset_v2"   # v2: red_ruc je od sada ključ reda (ne pozicija)
BLIZU_M = 200
# Svaki mehaničar ima barem ovoliko zadataka u redu (kartica u Radnicima, i ona u tijeku;
# bez odgođenih) — Toni 19.11.2026. „min 5 zadataka svakom mehaničaru".
MIN_ZADATAKA = 5
_ODGODJENO = ("dijelovi", "nedostupan")
# Radiona Bravel Logs, Spessartstraße 38, 63628 Bad Soden-Salmünster (lokacije Flota OS-a).
BAD_SODEN = (50.2713, 9.3788)
BAD_SODEN_M = 50_000
VRSTA_BAD_SODEN = "bad_soden"


def ukljuceno(db: Session) -> bool:
    return norme.get_postavka(db, KLJUC) != "0"


def _iskljuceni_kimena() -> set[str]:
    """Korisnici koji NIKAD ne dobivaju posao automatski: oni izvan evidencije (vlasnici,
    🧪 TEST Mehaničar za probni tok…) — isti popis kao `evidencija_bez`."""
    return {x.strip().lower() for x in (settings.evidencija_bez or "").split(",") if x.strip()}


def _je_testni_nalog(n: Nalog) -> bool:
    return (n.broj or "").upper().startswith("RN-TEST") or _gb_naloga(n).upper() == "TEST"


def _gb_naloga(n: Nalog) -> str:
    return (n.vozilo.gb if n and n.vozilo else "") or ""


def _prio(n: Nalog) -> int:
    return n.prioritet_rang if n.prioritet_rang is not None else 10 ** 6


def _kljuc_kandidata(t) -> tuple:
    """Redoslijed predlaganja: HITNO → lista prioriteta → plan → nalozi izvan plana
    (Toni 25.11.2026.: i oni dobivaju prijedloge dok prioriteti nisu posloženi, ali
    uvijek IZA prioritetnih/planiranih; među njima stariji nalog prvi)."""
    n, op, z = t
    return (
        0 if n.plan_hitno else 1,
        _prio(n),
        n.plan_rang if n.plan_rang is not None else 10 ** 6,
        n.id,
        op.redoslijed or 0,
        z.id,
    )


def popuni(db: Session) -> list[dict]:
    """Dopuni redove mehaničarima kojima fali posla. Vraća popis dodjela (i commita)."""
    if not ukljuceno(db):
        return []
    from .routers.nalozi import nalog_eager
    from .routers.plan import (
        _AKTIVNI, _PREGLED_KAT, _SERVISERI, _SKRIVENI_GB, _gb, _iskustvo_po_kategoriji,
        _je_odsutan, _log, _norm_kat, _radio_po_zadatku,
    )

    iskljuceni = _iskljuceni_kimena()
    meh = [
        m for m in db.query(Korisnik)
        .filter(or_(Korisnik.uloga.in_(_SERVISERI), Korisnik.radi_na_nalozima.is_(True)),
                Korisnik.uloga != Uloga.skladistar,   # skladištar (Akshay) ne dobiva zadatke
                Korisnik.aktivan.is_(True),
                Korisnik.prijavljuje_se.is_(True))
        .all()
        if not _je_odsutan(m) and (m.korisnicko_ime or "").lower() not in iskljuceni
    ]
    _vrati_krivo_dodijeljene(db, iskljuceni)
    if not meh:
        return []
    # Dok GPS nije učitan (prve minute nakon pokretanja) ne zna se tko je u radioni →
    # NE predlaži ništa (inače vozila 40 km daleko dobiju prijedlog, GB 298 25.11.2026.).
    gps = flota.gps_ucitan()
    udaljenost: dict[str, float | None] = {}

    def _daleko(n) -> bool:
        gb = _gb(n)
        if gb not in udaljenost:
            try:
                udaljenost[gb] = flota.udaljenost_od_radione(gb)
            except Exception:  # noqa: BLE001 — bez GPS-a (npr. prikolica) = smatra se blizu
                udaljenost[gb] = None
        return udaljenost[gb] is not None and udaljenost[gb] > BLIZU_M

    # Radnici u radioni Bad Soden (#573): njima samo vozila do 50 km od Bad Sodena.
    u_bs = {m.id for m in meh if m.odsutnost_vrsta == VRSTA_BAD_SODEN}
    blizu_bs: dict[str, bool] = {}

    def _kod_bs(n) -> bool:
        gb = _gb(n)
        if gb not in blizu_bs:
            try:
                d = flota.udaljenost_od_tocke(gb, *BAD_SODEN)
            except Exception:  # noqa: BLE001 — bez GPS-a = nije u Bad Sodenu
                d = None
            blizu_bs[gb] = d is not None and d <= BAD_SODEN_M
        return blizu_bs[gb]

    def _smije_vozilo(rid, n) -> bool:
        """Smije li radnik automatski dobiti prijedlog za to vozilo (po lokaciji)."""
        if rid in u_bs:
            return _kod_bs(n)
        return not _daleko(n) and not (u_bs and _kod_bs(n))

    po_id = {m.id: m for m in meh}
    ceka = {m.id: 0 for m in meh}      # u pripremi (nezapočeto, nije odgođeno)
    ukupno = {m.id: 0 for m in meh}    # svi njegovi nezavršeni
    kandidati = []
    nalozi = db.query(Nalog).options(*nalog_eager()).filter(Nalog.status.in_(_AKTIVNI)).all()
    for n in nalozi:
        if _gb(n) in _SKRIVENI_GB or _je_testni_nalog(n):
            continue
        for op in n.operacije:
            for z in op.zadaci:
                if z.gotovo:
                    continue
                if z.radnici:
                    if z.prijedlog_radnik_id:
                        z.prijedlog_radnik_id = None   # već dodijeljen → prijedlog ne vrijedi
                    for r in z.radnici:
                        if r.id not in ceka:
                            continue
                        zr = next((v for v in z.vremena if v.radnik_id == r.id), None)
                        if zr is not None and zr.gotovo:
                            continue   # svoj dio završio, čeka drugoga
                        ukupno[r.id] += 1
                        if z.razlog_prekida not in _ODGODJENO:
                            ceka[r.id] += 1   # kartica u njegovom retku (i ona u tijeku)
                    continue
                if z.prijedlog_radnik_id:
                    # Prijedlog vrijedi samo dok je vozilo u radioni (ode li vani → pada).
                    if z.prijedlog_radnik_id in ceka and n.status != StatusNaloga.ceka_dijelove \
                            and z.razlog_prekida not in _ODGODJENO \
                            and not (gps and not _smije_vozilo(z.prijedlog_radnik_id, n)):
                        ceka[z.prijedlog_radnik_id] += 1   # otvoren prijedlog se broji u njegovih 5
                        ukupno[z.prijedlog_radnik_id] += 1
                        continue
                    z.prijedlog_radnik_id = None   # mehaničar odsutan / zadatak odgođen → prijedlog pada
                # Nalozi izvan plana/prioriteta su TAKOĐER kandidati (iza planiranih, vidi
                # _kljuc_kandidata) — da svatko ima do 5 zadataka s prijedlozima (25.11.2026.).
                if n.status == StatusNaloga.ceka_dijelove:
                    continue
                if z.razlog_prekida in _ODGODJENO:
                    continue
                if (op.kategorija or "").strip().upper() in _PREGLED_KAT:
                    continue   # preglede radi pregledar (popis), ne red mehaničara
                kandidati.append((n, op, z))

    prag = MIN_ZADATAKA
    trebaju = {rid for rid, c in ceka.items() if c < prag}
    if not gps:
        log.info("Auto-popuni: GPS još nije učitan — prijedlozi pričekaju idući krug.")
    if not trebaju or not kandidati or not gps:
        if db.dirty:
            db.commit()   # očišćeni zastarjeli prijedlozi
        return []
    kandidati.sort(key=_kljuc_kandidata)
    iskustvo = _iskustvo_po_kategoriji(db, list(trebaju))
    # Tko je na zadatku već nakupio vrijeme (23.11.2026.: Pavliukhov AdBlue od 18 h dobio je
    # drugi majstor). Započeti posao ide NJEMU ako je prisutan; ako mu je red pun, čeka ga.
    radili = _radio_po_zadatku(db, [z.id for _n, _op, z in kandidati])
    out = []
    for n, op, z in kandidati:
        if not trebaju:
            break
        gb = _gb(n)
        # Vozilo mora biti u radioni: Vrbovec (200 m) za ostale, Bad Soden (50 km) za
        # radnike sa statusom Bad Soden (#573).
        mogu = {r for r in po_id if _smije_vozilo(r, n)}
        if not mogu:
            continue
        # Samo majstori kojima je ta skupina poslova označena (Toni 20.11.2026.: perač ne
        # dobiva elektriku). Nitko ne smije / kategorija bez skupine → ostaje u planu (ručno).
        odbijeni = {int(x) for x in (z.prijedlog_odbijeni or "").split(",") if x.strip().isdigit()}
        prethodnik = (radili.get(z.id) or (None, None))[1]
        if prethodnik in mogu and prethodnik not in odbijeni:   # prisutan majstor koji ga je već radio
            if prethodnik not in trebaju:
                continue                 # red mu je pun — posao čeka njega, ne ide drugome
            rid = prethodnik
        else:
            smiju = [r for r in trebaju if r in mogu and r not in odbijeni
                     and skupine.smije(po_id[r], op.kategorija)]
            if not smiju:
                continue
            isk = iskustvo.get(_norm_kat(op.kategorija), {})
            rid = min(smiju, key=lambda r: (-isk.get(r, 0), ceka[r], ukupno[r], po_id[r].ime or ""))
        # Samo PRIJEDLOG — dodjela tek kad poslovođa prihvati (plan.py /prijedlog/{id}/prihvati).
        z.prijedlog_radnik_id = rid
        ceka[rid] += 1
        ukupno[rid] += 1
        if ceka[rid] >= prag:
            trebaju.discard(rid)
        ime = po_id[rid].ime
        _log(db, None, "auto-prijedlog", f"GB {gb}: {z.opis or op.kategorija or ''} → {ime} (prijedlog)"[:250],
             nalog_id=n.id, zadatak_id=z.id, radnik_id=rid)
        out.append({"zadatak_id": z.id, "gb": gb, "radnik_id": rid, "radnik": ime})
    if out or db.dirty:
        db.commit()
    if out:
        log.info("Auto-popuni: %s prijedloga (%s)", len(out),
                 ", ".join(f"GB {d['gb']}→{d['radnik']}" for d in out))
    return out


def _vrati_krivo_dodijeljene(db: Session, iskljuceni: set[str]) -> None:
    """Zadatke koje je auto-popunjavanje dalo isključenom korisniku (npr. 🧪 TEST
    Mehaničaru), a još nisu započeti, vrati u plan — dobit će ih pravi mehaničar."""
    from .models import PlanDogadaj
    svi = db.query(Korisnik).all()
    ids = [k.id for k in svi
           if (k.korisnicko_ime or "").lower() in iskljuceni or k.uloga == Uloga.skladistar]
    if not ids:
        return
    vraceno = 0
    # Skladištar (Akshay) uopće ne dobiva zadatke iz plana (Toni 19.11.2026.) → SVI
    # njegovi nezapočeti zadaci (i ručno dodijeljeni) natrag u plan.
    sklad = {k.id for k in svi if k.uloga == Uloga.skladistar}
    if sklad:
        for z in (db.query(Zadatak).join(Zadatak.radnici)
                  .filter(Korisnik.id.in_(sklad), Zadatak.gotovo.is_(False), Zadatak.zapoceto.is_(None))
                  .all()):
            ostali = [r for r in z.radnici if r.id not in sklad]
            if len(ostali) != len(z.radnici):
                z.radnici = ostali
                z.ceka_potvrdu = False
                vraceno += 1
    for d in (db.query(PlanDogadaj)
              .filter(PlanDogadaj.tip == "auto-dodjela", PlanDogadaj.radnik_id.in_(ids)).all()):
        z = db.get(Zadatak, d.zadatak_id) if d.zadatak_id else None
        if z is None or z.gotovo or z.zapoceto:
            continue
        ostali = [r for r in z.radnici if r.id != d.radnik_id]
        if len(ostali) != len(z.radnici):
            z.radnici = ostali
            z.ceka_potvrdu = False
            vraceno += 1
    if vraceno:
        db.commit()
        log.info("Auto-popuni: %s zadataka vraćeno s isključenih korisnika u plan.", vraceno)


def popuni_tiho(db: Session) -> None:
    """Kao popuni(), ali greška ne smije srušiti mehaničarevu akciju."""
    try:
        popuni(db)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        log.warning("Auto-popuni iznimka: %s", e)


KLJUC_U_PRIJEDLOGE = "plan_auto_u_prijedloge_v1"


def jednokratno_dodjele_u_prijedloge(db: Session) -> None:
    """Jednokratno (25.11.2026.): automatske dodjele od danas, koje još nitko nije
    započeo ni poslao mehaničaru, postaju prijedlozi (poslovođa ih prihvaća)."""
    if norme.get_postavka(db, KLJUC_U_PRIJEDLOGE) == "1":
        return
    from datetime import date
    from .models import PlanDogadaj
    n = 0
    for d in (db.query(PlanDogadaj)
              .filter(PlanDogadaj.tip == "auto-dodjela", PlanDogadaj.datum >= date(2026, 11, 25)).all()):
        z = db.get(Zadatak, d.zadatak_id) if d.zadatak_id else None
        if (z is None or z.gotovo or z.zapoceto or z.ceka_potvrdu or z.vremena
                or [r.id for r in z.radnici] != [d.radnik_id]):
            continue
        z.radnici = []
        z.prijedlog_radnik_id = d.radnik_id
        n += 1
    norme.set_postavka(db, KLJUC_U_PRIJEDLOGE, "1")
    db.commit()
    log.info("Auto-dodjele pretvorene u prijedloge: %s", n)


def jednokratno_ocisti_rucni_red(db: Session) -> None:
    """Jednokratno (19.11.2026.): red mehaničara od sada ide po prioritetima, pa se
    stari ručni redoslijed (red_ruc) briše s nezavršenih zadataka. Novi ručni pomaci
    (strelice / povlačenje u Radnicima) poslije toga opet imaju prednost."""
    if norme.get_postavka(db, KLJUC_RESET_RED) == "1":
        return
    broj = (db.query(Zadatak)
            .filter(Zadatak.gotovo.is_(False), Zadatak.red_ruc.isnot(None))
            .update({Zadatak.red_ruc: None}, synchronize_session=False))
    db.flush()
    # Stare oznake „čeka potvrdu": mehaničar vidi samo JEDAN zadatak — ostale skini
    # (inače bi zastarjele oznake stajale ispred prioriteta).
    skinuto = 0
    try:
        from .routers.dispecer import _red, radi_na
        for m in db.query(Korisnik).filter(Korisnik.aktivan.is_(True)).all():
            red = _red(db, m)
            if not red:
                continue
            radi = any(radi_na(z, m.id) for (_n, _op, z) in red)
            zadrzi = None if radi else red[0][2]
            for (_n, _op, z) in red:
                if z is not zadrzi and z.ceka_potvrdu and not z.zapoceto and len(z.radnici) <= 1:
                    z.ceka_potvrdu = False
                    skinuto += 1
    except Exception as e:  # noqa: BLE001 — čišćenje oznaka nije kritično
        log.warning("Čišćenje starih oznaka 'čeka potvrdu' nije uspjelo: %s", e)
    norme.set_postavka(db, KLJUC_RESET_RED, "1")
    db.commit()
    log.info("Ručni red mehaničara očišćen (%s zadataka, %s starih 'čeka potvrdu') — red ide po prioritetima.",
             broj, skinuto)
