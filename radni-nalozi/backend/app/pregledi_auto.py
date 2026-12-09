"""Automatske operacije za periodične zakonske provjere vozila.

Kad se rok približi (≤ PRAG_DANA, zadano 14) ili je prošao, za to vozilo se u
aktivni radni nalog (ili u novootvoreni) sam doda operacija te provjere —
periodički pregled, baždarenje tahografa, PP aparati i registracija — da se vidi
u Planu radione i da joj se može dodijeliti mehaničar (obična operacija, bez
unaprijed dodijeljenog radnika).

Idempotentno: ista vrsta provjere se NE dodaje dvaput dok već postoji na nekom
aktivnom nalogu tog vozila. Kad se operacija dovrši i nalog zatvori, a rok se u
Pregledima pomakne naprijed, idući ciklus je opet doda.

Rokovi su isti kao na kartici „Pregledi vozila": datum zadnje provjere + interval
(mjeseci), a za registraciju izravan datum isteka."""
import asyncio
import calendar
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func

from .config import settings
from .database import SessionLocal
from .models import (
    Korisnik, Nalog, Operacija, RegistarVozila, StatusNaloga, StatusVozila,
    Uloga, Vozilo, Zadatak,
)

log = logging.getLogger("pregledi_auto")

PRAG_DANA = 14              # koliko prije roka se operacija pojavi (~2 tjedna)
_INTERVAL_S = 6 * 3600      # provjera svakih 6 h
_AKTIVNI = (StatusNaloga.otvoren, StatusNaloga.u_radu, StatusNaloga.ceka_dijelove)
# Zadani „pregledar" (radnik koji radi preglede/registracije, modul /pregledi): auto-pregled
# odmah dolazi dodijeljen njemu — SAMO na ove 4 kategorije, nigdje drugdje. prijavljuje_se=false
# pa ga dispatch (WhatsApp) preskače — on radi preglede, ne prima poveznice kao terenski mehaničar.
PREGLEDI_KIME = "karthik.raju"
# Obavijest pregledaru: kad je na vozilu ostalo ≤ ovoliko TUĐIH nezavršenih operacija
# (dakle gotovo je sve osim njegovog), dobije WhatsApp da odradi svoje.
PRAG_OSTALE = 1
_OBAVIJEST_INTERVAL_S = 300


def _pregledar(db):
    return (
        db.query(Korisnik)
        .filter(Korisnik.korisnicko_ime == PREGLEDI_KIME, Korisnik.uloga == Uloga.radnik)
        .first()
    )


def _plus_mj(d: date, n: int) -> date:
    """Datum + n mjeseci (zadrži dan, podreži na kraj kraćeg mjeseca)."""
    if not n:
        return d
    mj = d.month - 1 + int(n)
    god = d.year + mj // 12
    mj = mj % 12 + 1
    dan = min(d.day, calendar.monthrange(god, mj)[1])
    return date(god, mj, dan)


def _rok(datum: date | None, interval_mj: int | None, vrijedi_do: date | None = None) -> date | None:
    """Rok provjere: upisani „vrijedi do" ima prednost; inače datum + interval (stari zapisi)."""
    if vrijedi_do:
        return vrijedi_do
    if not datum:
        return None
    return _plus_mj(datum, int(interval_mj)) if interval_mj else datum


# Zadani intervali (mj.) kad interval nije upisan — isti kao na kartici Pregledi vozila.
ZADANI_INT = {"periodicki": 3, "taho": 24, "pp": 12}


def rok_provjere(r, k: str) -> date | None:
    """Rok za provjeru k ∈ periodicki|taho|pp (s istim zadanim intervalom kao ekran)."""
    return _rok(getattr(r, f"{k}_datum"), getattr(r, f"{k}_int") or ZADANI_INT[k], getattr(r, f"{k}_do"))


# (kategorija operacije, opis zadatka, funkcija koja vrati rok iz RegistarVozila)
VRSTE = [
    ("PERIODIČKI PREGLED", "Periodični pregled", lambda r: _rok(r.periodicki_datum, r.periodicki_int, r.periodicki_do)),
    ("BAŽDARENJE TAHOGRAFA", "Baždarenje tahografa", lambda r: _rok(r.taho_datum, r.taho_int, r.taho_do)),
    ("PP APARATI", "Servis PP aparata", lambda r: _rok(r.pp_datum, r.pp_int, r.pp_do)),
    ("REGISTRACIJA", "Produženje registracije", lambda r: r.registracija_istek),
]
_KATEGORIJE = {k for (k, _o, _f) in VRSTE}


def _servis_opis(si: dict) -> str:
    """Kratak opis servis-operacije: kad je zadnji servis + koliko još do servisa."""
    z = si.get("servis_zadnji")
    zadnji = f"zadnji {date.fromisoformat(z).strftime('%d.%m.%Y')}" if z else "zadnji nepoznat"
    kmp, dani = si.get("km_preostalo"), si.get("preostalo_dana")
    if kmp is not None:
        do = f"prekoračeno {abs(kmp)} km" if kmp <= 0 else f"još {kmp} km"
    elif dani is not None:
        do = "dospio" if dani <= 0 else f"još {dani} dana"
    else:
        do = "dospio"
    return f"Servis — {zadnji} · {do}"


def _vozilo_za_gb(db, gb: str) -> Vozilo:
    """Dohvati (ili stvori minimalni) Vozilo za garažni broj — treba ga nalog."""
    voz = db.query(Vozilo).filter(Vozilo.gb == gb).first()
    if voz is None:
        g = gb.lstrip("0") or gb
        voz = db.query(Vozilo).filter(Vozilo.gb == g).first()
    if voz is None:
        voz = Vozilo(gb=gb)
        db.add(voz)
        db.flush()
    return voz


def _aktivni_nalog(db, voz: Vozilo, voditelj: Korisnik) -> Nalog:
    """Najnoviji aktivni nalog vozila ili novootvoreni (za upis provjera)."""
    from .routers.nalozi import _sljedeci_broj
    n = (
        db.query(Nalog)
        .filter(Nalog.vozilo_id == voz.id, Nalog.status.in_(_AKTIVNI))
        .order_by(Nalog.kreiran.desc())
        .first()
    )
    if n is None:
        n = Nalog(
            broj=_sljedeci_broj(db), vozilo_id=voz.id, naslov=(voz.gb or "Pregledi"),
            kreirao_id=voditelj.id, voditelj_id=voditelj.id, status=StatusNaloga.otvoren,
        )
        db.add(n)
        db.flush()
    return n


def _vec_na_aktivnom(db, voz_id: int, kategorija: str) -> bool:
    """Postoji li već operacija te kategorije na bilo kojem aktivnom nalogu vozila."""
    return (
        db.query(Operacija.id)
        .join(Nalog, Operacija.nalog_id == Nalog.id)
        .filter(Nalog.vozilo_id == voz_id, Nalog.status.in_(_AKTIVNI),
                func.upper(Operacija.kategorija) == kategorija.upper())
        .first()
        is not None
    )


def _ima_nasu_pregled(nalog: Nalog) -> bool:
    """Ima li nalog NAŠU auto-operaciju pregleda (kategorija pregleda + ' — rok ' u opisu)."""
    for op in nalog.operacije:
        if op.kategorija in _KATEGORIJE:
            if any(" — rok " in (z.opis or "") for z in op.zadaci):
                return True
    return False


def tik(db) -> int:
    """Jedan prolaz: dodaj operacije za provjere kojima je rok ≤ PRAG_DANA.
    Vraća broj dodanih operacija. Bez aktivnog voditelja ne radi ništa."""
    voditelj = (
        db.query(Korisnik)
        .filter(Korisnik.uloga == Uloga.voditelj, Korisnik.aktivan.is_(True))
        .order_by(Korisnik.id)
        .first()
    )
    if not voditelj:
        return 0
    danas = date.today()
    prag = danas + timedelta(days=PRAG_DANA)
    # Novi auto-nalozi/operacije idu na KRAJ plana (da budu vidljivi, ali ne na vrhu).
    mx = db.query(func.max(Nalog.plan_rang)).filter(Nalog.status.in_(_AKTIVNI)).scalar()
    sljedeci_rang = (mx if mx is not None else -1) + 1
    pregledar = _pregledar(db)   # Karthik — pregledi mu se odmah dodijele (SAMO ove kategorije)
    dodano = 0
    promjena = False
    # SAMO kamioni — mali auti/prikolice NE idu u plan (gušili su ga auto-pregledima).
    # "kamion" je ista oznaka kategorije koju koristi ostatak app-a (servisi, spremne…).
    vozila = (
        db.query(RegistarVozila)
        .filter(RegistarVozila.status != StatusVozila.prodano,
                RegistarVozila.kategorija == "kamion")
        .all()
    )
    from .routers.vozila import _servis_info
    for r in vozila:
        # Samo NADOLAZEĆI rokovi (danas → +14 dana). Davno dospjele (stari/zaostali
        # datumi) namjerno preskačemo da ne poplave plan — hvatamo svaki ~2 tj. prije.
        dospjele = [(kat, opis, rok) for (kat, opis, fn) in VRSTE
                    if (rok := fn(r)) and danas <= rok <= prag]
        si = _servis_info(r, danas)
        servis_treba = si["status"] in ("dospjelo", "uskoro")   # dospio ili uskoro (vrijeme/km)
        if not dospjele and not servis_treba:
            continue
        voz = _vozilo_za_gb(db, r.gb)
        nalog = _aktivni_nalog(db, voz, voditelj)
        for kat, opis, rok in dospjele:
            if _vec_na_aktivnom(db, voz.id, kat):
                continue
            op = Operacija(kategorija=kat, redoslijed=len(nalog.operacije))
            nalog.operacije.append(op)
            z = Zadatak(opis=f"{opis} — rok {rok.strftime('%d.%m.%Y')}", redoslijed=0)
            if pregledar:
                z.radnici = [pregledar]   # odmah dodijeljen pregledaru (bez mjerača)
            op.zadaci.append(z)
            db.flush()
            dodano += 1
            promjena = True
        # SERVIS (običan posao, NE pregledarov) — operacija u planu, bez dodijeljenog radnika.
        if servis_treba and not _vec_na_aktivnom(db, voz.id, "SERVIS"):
            op = Operacija(kategorija="SERVIS", redoslijed=len(nalog.operacije))
            nalog.operacije.append(op)
            op.zadaci.append(Zadatak(opis=_servis_opis(si), redoslijed=0))
            db.flush()
            dodano += 1
            promjena = True
        # Dodijeli pregledara i postojećim pregled-operacijama bez radnika (npr. one iz ranije).
        if pregledar:
            for op in nalog.operacije:
                if op.kategorija in _KATEGORIJE:
                    for z in op.zadaci:
                        if " — rok " in (z.opis or "") and not z.radnici:
                            z.radnici = [pregledar]
                            promjena = True
        # Da se VIDI U PLANU: ako nalog ima našu pregled- ili servis-operaciju, dodaj ga na kraj.
        ima_servis = any(op.kategorija == "SERVIS" for op in nalog.operacije)
        if nalog.plan_rang is None and (_ima_nasu_pregled(nalog) or ima_servis):
            nalog.plan_rang = sljedeci_rang
            sljedeci_rang += 1
            promjena = True
    if promjena:
        db.commit()
    return dodano


def obavijesti_pregledara(db, base_url: str) -> int:
    """Kad je vozilo gotovo OSIM pregledarovih operacija (ostalo ≤ PRAG_OSTALE tuđih
    nezavršenih) → pošalji pregledaru (Karthik) WhatsApp poveznicu da odradi svoje
    (registracija/baždar/periodički/PP). Šalje jednom po operaciji — `ceka_potvrdu`
    služi kao oznaka da je poslano, pa se ne ponavlja."""
    pregledar = _pregledar(db)
    if not pregledar:
        return 0
    from .routers.dispecer import posalji_poveznicu
    from .push import obavijesti_korisnika
    poslano = 0
    promjena = False
    for n in db.query(Nalog).filter(Nalog.status.in_(_AKTIVNI)).all():
        njegove, tudje_nezavrsene, tudje_ukupno = [], 0, 0
        for op in n.operacije:
            for z in op.zadaci:
                je_njegov = op.kategorija in _KATEGORIJE and any(r.id == pregledar.id for r in z.radnici)
                if je_njegov:
                    if not z.gotovo:
                        njegove.append(z)
                else:
                    tudje_ukupno += 1
                    if not z.gotovo:
                        tudje_nezavrsene += 1
        if not njegove:
            continue
        # Nalog koji ima SAMO pregled (nema drugog posla) → ne obavještavaj (vozilo nije bilo
        # na popravku). Usput poništi eventualno pogrešno postavljen „čeka potvrdu".
        if tudje_ukupno == 0:
            for z in njegove:
                if z.ceka_potvrdu:
                    z.ceka_potvrdu = False
                    promjena = True
            continue
        if tudje_nezavrsene > PRAG_OSTALE:
            continue
        z = next((x for x in njegove if not x.ceka_potvrdu), None)
        if z is None:
            continue   # već poslano (čeka potvrdu) → ne dupliciraj
        gb = (n.vozilo.gb if n.vozilo else "") or ""
        z.ceka_potvrdu = True
        z.razlog_prekida = None
        promjena = True
        from .poruke import jezik_od, tekst
        jez = jezik_od(pregledar)   # poruka na jeziku pregledara (07.12.2026.)
        opis_cist = (z.opis or "").replace("{", "(").replace("}", ")")   # override ide kroz .format(url=)
        override = tekst(jez, "wa_vozilo_spremno", gb=gb, opis=opis_cist) + " {url}"
        posalji_poveznicu(db, pregledar, gb, z.opis or "", base_url, poruka_override=override)
        try:
            obavijesti_korisnika(db, pregledar.id, tekst(jez, "push_vozilo_spremno"), f"GB {gb}: {z.opis}", "/moja-radiona")
        except Exception:  # noqa: BLE001
            pass
        poslano += 1
    if promjena:
        db.commit()
    return poslano


def _obavijesti_sesija() -> None:
    with SessionLocal() as db:
        obavijesti_pregledara(db, settings.javni_url)


def _tik_sesija() -> int:
    with SessionLocal() as db:
        return tik(db)


async def petlja_obavijesti() -> None:
    log.info("Pregledar-obavijest pokrenuta (interval %ss, prag ostalih %s).", _OBAVIJEST_INTERVAL_S, PRAG_OSTALE)
    while True:
        try:
            # u niti — sinkroni upiti u glavnoj petlji zaustave cijeli RN (09.12.2026., #653)
            await asyncio.to_thread(_obavijesti_sesija)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — ne ruši petlju
            log.warning("Pregledar-obavijest tik greška: %s", e)
        await asyncio.sleep(_OBAVIJEST_INTERVAL_S)


def ocisti_jednokratno(db) -> None:
    """Jednokratno: makni auto-operacije pregleda koje je PRVA verzija stvorila i za
    davno dospjele rokove (poplava od 146). Briše operacije tih kategorija čiji zadatak
    ima ' — rok ' u opisu, pa prazne auto-naloge nastale u zadnja 24 h. Pokreće se
    jednom (zastavica na volumenu); redovni tik (nadolazeći rokovi) radi dalje normalno."""
    zastavica = Path(settings.upload_dir).parent / ".ocisti_auto_preglede_v1"
    if zastavica.exists():
        return
    ops = db.query(Operacija).filter(Operacija.kategorija.in_(_KATEGORIJE)).all()
    obrisano = 0
    dirnuti: set[int] = set()
    for op in ops:
        zs = op.zadaci
        if len(zs) == 1 and " — rok " in (zs[0].opis or ""):
            dirnuti.add(op.nalog_id)
            db.delete(op)
            obrisano += 1
    db.flush()
    granica = datetime.now(timezone.utc) - timedelta(hours=24)
    naloga = 0
    for nid in dirnuti:
        n = db.get(Nalog, nid)
        if not n:
            continue
        kreiran = n.kreiran if n.kreiran.tzinfo else n.kreiran.replace(tzinfo=timezone.utc)
        if (not n.operacije and not n.radni_sati and not n.dijelovi and not n.fotografije
                and n.prijava_id is None and n.plan_rang is None and kreiran >= granica):
            db.delete(n)
            naloga += 1
    db.commit()
    zastavica.parent.mkdir(parents=True, exist_ok=True)
    zastavica.write_text("done", encoding="utf-8")
    log.info("Očišćeno auto-pregleda (prva verzija): %d operacija, %d praznih naloga.", obrisano, naloga)


def _je_kamion(db, gb: str | None) -> bool:
    """Je li vozilo (po garažnom broju) kamion u registru — i s vodećim nulama."""
    if not gb:
        return False
    r = db.get(RegistarVozila, gb)
    if r is None:
        g = gb.lstrip("0") or gb
        r = db.get(RegistarVozila, g)
    return bool(r and (r.kategorija or "") == "kamion")


def ocisti_ne_kamione(db) -> None:
    """Jednokratno: makni auto-operacije pregleda koje su se nakalemile na male aute i
    druga NE-kamion vozila (prije filtra „samo kamioni"). Briše operacije kategorija
    pregleda (zadatak s ' — rok ') na vozilima koja NISU kamioni, pa prazne auto-naloge."""
    zastavica = Path(settings.upload_dir).parent / ".ocisti_pregledi_ne_kamion_v1"
    if zastavica.exists():
        return
    ops = db.query(Operacija).filter(Operacija.kategorija.in_(_KATEGORIJE)).all()
    obrisano = 0
    dirnuti: set[int] = set()
    for op in ops:
        zs = op.zadaci
        if not (len(zs) == 1 and " — rok " in (zs[0].opis or "")):
            continue
        n = db.get(Nalog, op.nalog_id)
        gb = (n.vozilo.gb if (n and n.vozilo) else None)
        if _je_kamion(db, gb):
            continue   # kamion → ostaje
        dirnuti.add(op.nalog_id)
        db.delete(op)
        obrisano += 1
    db.flush()
    naloga = 0
    for nid in dirnuti:
        n = db.get(Nalog, nid)
        if not n:
            continue
        # Prazan auto-nalog (nastao samo radi pregleda) → makni i iz plana.
        if (not n.operacije and not n.radni_sati and not n.dijelovi and not n.fotografije
                and n.prijava_id is None):
            db.delete(n)
            naloga += 1
    db.commit()
    zastavica.parent.mkdir(parents=True, exist_ok=True)
    zastavica.write_text("done", encoding="utf-8")
    log.info("Očišćeno auto-pregleda na ne-kamionima: %d operacija, %d praznih naloga.", obrisano, naloga)


async def petlja() -> None:
    log.info("Auto-pregledi pokrenut (prag %s dana, interval %s h).", PRAG_DANA, _INTERVAL_S // 3600)
    while True:
        try:
            n = await asyncio.to_thread(_tik_sesija)
            if n:
                log.info("Auto-pregledi: dodano %s operacija u naloge.", n)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — ne ruši petlju
            log.warning("Auto-pregledi tik greška: %s", e)
        await asyncio.sleep(_INTERVAL_S)
