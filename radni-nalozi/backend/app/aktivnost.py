"""👥 TKO ŠTO RADI — sirovi podaci Radnih naloga za karticu „Tko što radi" (Toni 08.12.2026.).

Izračun statusa (🟢/🟡/🔴, pragovi, uloge) je na JEDNOM mjestu: Flota OS (`tko_sto_radi.py`).
Ovdje samo brojimo što je tko upisao (danas / ovaj tjedan / zadnji put), što čeka i gdje
stoje stavke u tijeku rada radione i dijelova — bez iznosa, telefona i lozinki. Flota ovo čita
servisnim ključem (`GET /api/aktivnost/tko-sto-radi`), a naša stranica prikazuje Flotin rezultat.

Ništa se NE upisuje novo: brojevi dolaze iz postojećih tablica (primke, narudžbe, prikapčanje,
pregledi, zaduženja, nalozi, povijest statusa, zadaci). Jedina dopuna je `korisnici.zadnje_viden`
(kad je korisnik zadnji put otvorio aplikaciju).
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session, joinedload

from .models import (
    DnevnikPrikapcanja, Dodjela, Izdatnica, Korisnik, Nalog, NarudzbaDio, PovijestPregleda,
    PovijestStatusa, Prijava, Primka, StatusNaloga, StatusPrijave, Uloga, Zadatak, Zaduzenje,
)

SERVIS = ("flota-os", "nocni-test")
MAX_STAVKI = 30          # koliko stavki po koraku tijeka ide u odgovor (klik na kućicu)


def _zg():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Zagreb")
    except Exception:  # noqa: BLE001 — Windows bez tzdata: zimsko vrijeme je dovoljno za brojanje
        return timezone(timedelta(hours=1))


def utc(dt: datetime | None) -> datetime | None:
    """SQLite vraća naivno vrijeme (spremljeno je UTC), Postgres s vremenskom zonom."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    d = utc(dt)
    return d.isoformat(timespec="seconds") if d else None


def granice(sada: datetime | None = None) -> tuple[datetime, datetime, datetime]:
    """(sada UTC, početak današnjeg dana, početak tjedna — ponedjeljak) po zagrebačkom vremenu."""
    sada = utc(sada) or datetime.now(timezone.utc)
    lok = sada.astimezone(_zg())
    dan = lok.replace(hour=0, minute=0, second=0, microsecond=0)
    tjedan = dan - timedelta(days=lok.weekday())
    return sada, dan.astimezone(timezone.utc), tjedan.astimezone(timezone.utc)


DET = "_det"          # kartica osobe: današnji upisi po vremenu, upisi po danu, parovi za reakciju
MAX_DNEVNIK = 80


class _Brojac:
    """{kljuc_osobe: {mjera: {danas, tjedan, zadnje}, "_det": {dnevnik, dani, reakcija}}}"""

    def __init__(self, dan: datetime, tjedan: datetime):
        self.dan, self.tjedan, self.po = dan, tjedan, {}

    def _det(self, osoba) -> dict:
        return self.po.setdefault(osoba, {}).setdefault(DET, {"dnevnik": [], "dani": {}, "reakcija": {}})

    def dodaj(self, osoba, mjera: str, kada: datetime | None, opis: str | None = None):
        kada = utc(kada)
        if osoba is None or kada is None:
            return
        d = self._det(osoba)
        dan_lok = kada.astimezone(_zg()).date().isoformat()
        d["dani"][dan_lok] = d["dani"].get(dan_lok, 0) + 1
        if kada >= self.dan and len(d["dnevnik"]) < MAX_DNEVNIK:
            d["dnevnik"].append({"t": kada.isoformat(timespec="seconds"), "m": mjera,
                                 "o": " ".join(str(opis or "").split())[:120] or None})
        if kada < self.tjedan and kada < self.dan - timedelta(days=7):
            return        # stariji upis služi samo za graf 7 radnih dana
        m = self.po[osoba].setdefault(mjera, {"danas": 0, "tjedan": 0, "zadnje": None})
        if kada >= self.dan:
            m["danas"] += 1
        if kada >= self.tjedan:
            m["tjedan"] += 1
        if m["zadnje"] is None or kada.isoformat() > m["zadnje"]:
            m["zadnje"] = kada.isoformat(timespec="seconds")

    def reakcija(self, osoba, mjera: str, od: datetime | None, do: datetime | None):
        """Par (stiglo, riješeno) — Flota iz njih računa prosjek u RADNIM satima."""
        od, do = utc(od), utc(do)
        if osoba is None or od is None or do is None or do < od:
            return
        r = self._det(osoba)["reakcija"].setdefault(mjera, [])
        if len(r) < 200:
            r.append([od.isoformat(timespec="seconds"), do.isoformat(timespec="seconds")])


_FLOTA_AUTOR = re.compile(r"\(Flota OS · ([^)]+)\)\s*$")


def _norm(s) -> str:
    t = str(s or "").lower().replace("đ", "d")
    t = "".join(ch for ch in unicodedata.normalize("NFD", t) if unicodedata.category(ch) != "Mn")
    return " ".join(t.split())


def _sati(od: datetime | None, sada: datetime) -> float | None:
    od = utc(od)
    return round((sada - od).total_seconds() / 3600, 1) if od else None


def _stavka(opis: str, od: datetime | None, sada: datetime, **kw) -> dict:
    return {"opis": opis[:160], "od": _iso(od), "sati": _sati(od, sada), **kw}


def _korak(kljuc: str, stavke: list[dict], zavrsni: bool = False) -> dict:
    stavke = sorted(stavke, key=lambda s: s.get("od") or "")
    return {"kljuc": kljuc, "broj": len(stavke), "zavrsni": zavrsni,
            "najstarije": None if zavrsni else (stavke[0]["od"] if stavke else None),
            "stavke": stavke[:MAX_STAVKI]}


def _gb(n: Nalog) -> str:
    return (n.vozilo.gb if n.vozilo else "") or "?"


def tok_radiona(db: Session, sada: datetime) -> list[dict]:
    """Vozilo prijavljeno → nalog otvoren → dodijeljen → u radu → čeka dio → gotovo (čeka zatvaranje)."""
    prijave = [_stavka(f"GB {p.vozilo.gb if getattr(p, 'vozilo', None) else '?'} · {p.opis or ''}", p.kreirana, sada)
               for p in db.query(Prijava).options(joinedload(Prijava.vozilo))
               .filter(Prijava.status == StatusPrijave.nova).all()]
    s_dodjelom = {r[0] for r in db.query(Dodjela.nalog_id).distinct().all()}
    # joinedload: bez njega je svaki n.vozilo novi upit (N+1) — na Postgresu je odgovor trajao ~50 s
    aktivni = db.query(Nalog).options(joinedload(Nalog.vozilo)).filter(Nalog.status.in_([StatusNaloga.otvoren, StatusNaloga.u_radu,
                                                        StatusNaloga.ceka_dijelove, StatusNaloga.gotov])).all()
    po: dict[str, list] = {"otvoren": [], "dodijeljen": [], "u_radu": [], "ceka_dio": [], "gotov": []}
    for n in aktivni:
        opis = f"GB {_gb(n)} · {n.broj} · {n.naslov or ''}"
        if n.status == StatusNaloga.otvoren:
            po["dodijeljen" if n.id in s_dodjelom else "otvoren"].append(_stavka(opis, n.kreiran, sada))
        elif n.status == StatusNaloga.u_radu:
            po["u_radu"].append(_stavka(opis, n.azuriran, sada))
        elif n.status == StatusNaloga.ceka_dijelove:
            po["ceka_dio"].append(_stavka(opis, n.azuriran, sada))
        else:
            po["gotov"].append(_stavka(opis, n.azuriran, sada))
    return [_korak("prijavljeno", prijave), _korak("otvoren", po["otvoren"]),
            _korak("dodijeljen", po["dodijeljen"]), _korak("u_radu", po["u_radu"]),
            _korak("ceka_dio", po["ceka_dio"]), _korak("gotov", po["gotov"])]


def tok_dijelovi(db: Session, sada: datetime, tjedan_dana: datetime) -> list[dict]:
    """Zahtjev za dio → naručeno (čeka isporuku) → stiglo / primka → izdano na nalog (zadnjih 7 dana)."""
    od7 = sada - timedelta(days=7)
    trazeno, naruceno, stiglo = [], [], []
    danas = sada.astimezone(_zg()).date()
    for z in db.query(NarudzbaDio).filter(NarudzbaDio.status.in_(["trazeno", "naruceno"])).all():
        opis = f"{'GB ' + z.vozilo_gb if z.vozilo_gb else 'skladište'} · {z.naziv}"
        if z.status == "trazeno":
            trazeno.append(_stavka(opis, z.trazeno, sada))
        else:
            naruceno.append(_stavka(opis, z.naruceno or z.trazeno, sada,
                                    kasni=bool(z.rok and z.rok < danas)))
    for z in db.query(NarudzbaDio).filter(NarudzbaDio.status == "stiglo", NarudzbaDio.stiglo >= od7).all():
        stiglo.append(_stavka(f"{'GB ' + z.vozilo_gb if z.vozilo_gb else 'skladište'} · {z.naziv}", z.stiglo, sada))
    izdano = [_stavka(f"GB {i.vozilo_gb} · {i.artikl_naziv}", i.kreiran, sada)
              for i in db.query(Izdatnica).filter(Izdatnica.kreiran >= od7).all()]
    return [_korak("zahtjev", trazeno), _korak("naruceno", naruceno),
            _korak("stiglo", stiglo, zavrsni=True), _korak("izdano", izdano, zavrsni=True)]


def prikapcanje_trenutno(db: Session) -> dict[str, str]:
    """{kamion_gb: prikolica_gb} — zadnji događaj po prikolici je „prikačeno"."""
    zadnje: dict[str, DnevnikPrikapcanja] = {}
    for d in db.query(DnevnikPrikapcanja).order_by(DnevnikPrikapcanja.vrijeme).all():
        zadnje[d.prikolica_gb] = d
    return {d.kamion_gb: p for p, d in zadnje.items()
            if getattr(d.vrsta, "value", d.vrsta) == "prikaceno" and d.kamion_gb}


def izracunaj(db: Session, sada: datetime | None = None) -> dict:
    sada, dan, tjedan = granice(sada)
    od = min(tjedan, sada - timedelta(days=14))      # 14 dana = graf zadnjih 7 radnih dana
    od30 = sada - timedelta(days=30)                  # prosječno vrijeme reakcije
    b = _Brojac(dan, tjedan)
    flota = _Brojac(dan, tjedan)      # događaji upisani iz Flota OS-a (servisni račun) → po Flotinom autoru
    gbt = lambda g: f"GB {g}" if g else "skladište"  # noqa: E731

    for p in db.query(Primka).filter(Primka.kreiran >= od).all():
        b.dodaj(p.kreirao_id, "rn_primke", p.kreiran, f"primka · {p.dobavljac or ''}")
    for z in db.query(NarudzbaDio).filter(NarudzbaDio.naruceno >= min(od, od30)).all():
        if utc(z.naruceno) >= utc(od):
            b.dodaj(z.obradio_id, "rn_narudzbe", z.naruceno, f"{gbt(z.vozilo_gb)} · {z.naziv}")
        b.reakcija(z.obradio_id, "rn_narudzbe", z.trazeno, z.naruceno)
    servis_id = {k.id for k in db.query(Korisnik).filter(Korisnik.korisnicko_ime.in_(SERVIS)).all()}
    for d in db.query(DnevnikPrikapcanja).filter(DnevnikPrikapcanja.vrijeme >= od).all():
        opis = f"{'GB ' + d.kamion_gb + ' + ' if d.kamion_gb else ''}prikolica {d.prikolica_gb} " \
               f"({getattr(d.vrsta, 'value', d.vrsta)})"
        if d.kreirao_id in servis_id:
            m = _FLOTA_AUTOR.search(d.napomena or "")
            if m:
                flota.dodaj(m.group(1).strip(), "rn_prikapcanje", d.vrijeme, opis)
        else:
            b.dodaj(d.kreirao_id, "rn_prikapcanje", d.vrijeme, opis)
    for p in db.query(PovijestPregleda).filter(PovijestPregleda.kreiran >= od).all():
        b.dodaj(p.korisnik_id, "rn_pregledi", p.kreiran, f"GB {p.gb} · {p.polje}")
    for z in db.query(Zaduzenje).filter(Zaduzenje.kreiran >= od).all():
        b.dodaj(z.kreirao_id, "rn_zaduzenja", z.kreiran, f"{gbt(z.kamion_gb)} · {z.vozac or ''}")
    prijave = {p.id: p.kreirana for p in db.query(Prijava).filter(Prijava.kreirana >= od30 - timedelta(days=30)).all()}
    for n in db.query(Nalog).options(joinedload(Nalog.vozilo)).filter(Nalog.kreiran >= min(od, od30)).all():
        if utc(n.kreiran) >= utc(od):
            b.dodaj(n.kreirao_id, "rn_nalozi", n.kreiran, f"{n.broj} · GB {_gb(n)} · {n.naslov or ''}")
        if n.prijava_id in prijave:
            b.reakcija(n.kreirao_id, "rn_nalozi", prijave[n.prijava_id], n.kreiran)
    povijest = db.query(PovijestStatusa).filter(PovijestStatusa.kreiran >= od).all()
    brojevi = {i: br for i, br in db.query(Nalog.id, Nalog.broj)
               .filter(Nalog.id.in_({p.nalog_id for p in povijest if p.nalog_id} or {-1})).all()}
    for p in povijest:
        b.dodaj(p.promijenio_id, "rn_statusi", p.kreiran, f"{brojevi.get(p.nalog_id, '')} → {p.novi_status}")
    for z in db.query(Zadatak).filter(Zadatak.gotovo.is_(True), Zadatak.zavrseno >= od).all():
        b.dodaj(z.zavrsio_id, "rn_zadaci", z.zavrseno, z.opis)

    korisnici = []
    for k in db.query(Korisnik).filter(Korisnik.aktivan.is_(True)).all():
        if k.korisnicko_ime in SERVIS:
            continue
        ods = None
        if k.odsutnost_vrsta and k.odsutnost_od and k.odsutnost_do:
            ods = {"vrsta": k.odsutnost_vrsta, "od": k.odsutnost_od.isoformat(), "do": k.odsutnost_do.isoformat()}
        korisnici.append({
            "korisnicko_ime": k.korisnicko_ime, "ime": k.ime, "uloga": getattr(k.uloga, "value", k.uloga),
            "funkcija": k.funkcija, "prijavljuje_se": bool(k.prijavljuje_se),
            "zadnje_viden": _iso(getattr(k, "zadnje_viden", None)), "odsutnost": ods,
            "mjere": b.po.get(k.id, {}),
        })

    trazeno = [z.trazeno for z in db.query(NarudzbaDio).filter(NarudzbaDio.status == "trazeno").all()]
    trazeno = sorted(utc(t) for t in trazeno if t)
    return {
        "sada": _iso(sada),
        "korisnici": korisnici,
        "autori_flota": flota.po,
        "cekanja": {"c_narudzbe": {"broj": len(trazeno), "najstarije": trazeno[0].isoformat(timespec="seconds") if trazeno else None}},
        "tokovi": {"radiona": tok_radiona(db, sada), "dijelovi": tok_dijelovi(db, sada, tjedan)},
        "prikapcanje": prikapcanje_trenutno(db),
    }


_ZADNJE_VIDEN: dict[int, float] = {}


def zabiljezi_viden(db: Session, korisnik: Korisnik) -> None:
    """Kad je korisnik zadnji put otvorio aplikaciju — najviše jednom u 5 min, nikad ne ruši."""
    import time
    if not getattr(korisnik, "id", None) or korisnik.korisnicko_ime in SERVIS:
        return
    if time.time() - _ZADNJE_VIDEN.get(korisnik.id, 0) < 300:
        return
    _ZADNJE_VIDEN[korisnik.id] = time.time()
    try:
        korisnik.zadnje_viden = datetime.now(timezone.utc)
        db.add(korisnik)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
