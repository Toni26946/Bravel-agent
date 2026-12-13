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
    DnevnikPrikapcanja, Dodjela, Izdatnica, Korisnik, Nalog, NarudzbaDio, Operacija, PovijestPregleda,
    PovijestStatusa, Prijava, Primka, StatusNaloga, StatusPrijave, Uloga, Zadatak, Zaduzenje,
    zadatak_radnici,
)

SERVIS = ("flota-os", "nocni-test")
MAX_STAVKI = 100         # koliko stavki po koraku tijeka ide u odgovor (klik na kućicu) — najstarije prve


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

    def __init__(self, dan: datetime, tjedan: datetime, kraj: datetime | None = None):
        # `kraj` = gornja granica (pregled PROŠLOG dana: ono što je upisano poslije tog dana se ne broji)
        self.dan, self.tjedan, self.kraj, self.po = dan, tjedan, kraj, {}

    def _det(self, osoba) -> dict:
        return self.po.setdefault(osoba, {}).setdefault(DET, {"dnevnik": [], "dani": {}, "reakcija": {}})

    def dodaj(self, osoba, mjera: str, kada: datetime | None, opis: str | None = None):
        kada = utc(kada)
        if osoba is None or kada is None or (self.kraj is not None and kada > self.kraj):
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


# Sistemski upisi se NE broje (noćna provjera 08.12.2026., vlasnik: „samo upisi korisnika"):
# - povijest statusa: „Nalog kreiran" / otvoren prijenosom (stari status prazan — nalog se već broji kao
#   „otvoreni radni nalozi"), automatski status prema zadacima (posljedica gotovog zadatka), zadatak
#   vraćen u plan, spajanje novog unosa u postojeći nalog i „promjena" bez promjene;
# - prikapčanje: automatsko otkačivanje prethodne prikolice i „Spremno (radionica)" (posljedica statusa
#   vozila) te prijenosi iz GS (servisni račun ih ionako ne broji).
_AUTO_STATUS = ("Automatski status", "Zadatak vraćen u plan", "Spojen novi unos")
_AUTO_PRIKAPCANJE = ("Automatski otkačeno", "Spremno (radionica)", "prijenos iz GS")


def rucna_promjena_statusa(p) -> bool:
    if p.stari_status is None or p.stari_status == p.novi_status:
        return False
    return not str(p.napomena or "").startswith(_AUTO_STATUS)


def korisnicko_prikapcanje(napomena) -> bool:
    return not str(napomena or "").startswith(_AUTO_PRIKAPCANJE)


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


def _kratko(s, n: int = 70) -> str:
    t = " ".join(str(s or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _kvar(n: Nalog, kategorije: list[str]) -> str:
    """Kratki opis kvara. Naslov je često samo GB („293") — tada opis naloga ili kategorije operacija."""
    gb = _gb(n)
    naslov = " ".join(str(n.naslov or "").split())
    if naslov and _norm(naslov) not in {_norm(gb), _norm(f"GB {gb}"), _norm(n.broj)}:
        return _kratko(naslov)
    if (n.opis or "").strip():
        return _kratko(n.opis.strip().splitlines()[0])
    return _kratko(", ".join(dict.fromkeys(k for k in kategorije if k)))


def tok_radiona(db: Session, sada: datetime) -> list[dict]:
    """Vozilo prijavljeno → nalog otvoren → dodijeljen → u radu → čeka dio → gotovo (čeka zatvaranje).

    Vrijeme u koraku = od ZADNJEG ulaska u trenutni status (povijest statusa), ne `azuriran`
    (Toni 08.12.2026.: „U radu" je pokazivao „1 min" jer je masovna izmjena dirnula `azuriran`).
    Nalog bez povijesti za taj status (npr. odmah stvoren kao otvoren) → vrijeme kreiranja.
    """
    prijave = []
    for p in (db.query(Prijava).options(joinedload(Prijava.vozilo))
              .filter(Prijava.status == StatusPrijave.nova).all()):
        gb = p.vozilo.gb if getattr(p, "vozilo", None) else "?"
        reg = (p.vozilo.registracija if getattr(p, "vozilo", None) else None) or None
        prijave.append(_stavka(f"GB {gb}{f' ({reg})' if reg else ''} · {_kratko(p.opis)}", p.kreirana, sada,
                               gb=gb, reg=reg, kvar=_kratko(p.opis), tko=None, broj=None, nalog_id=None))
    s_dodjelom = {r[0] for r in db.query(Dodjela.nalog_id).distinct().all()}
    # joinedload: bez njega je svaki n.vozilo novi upit (N+1) — na Postgresu je odgovor trajao ~50 s
    aktivni = db.query(Nalog).options(joinedload(Nalog.vozilo)).filter(Nalog.status.in_([StatusNaloga.otvoren, StatusNaloga.u_radu,
                                                        StatusNaloga.ceka_dijelove, StatusNaloga.gotov])).all()
    ids = [n.id for n in aktivni]
    # zadnji ulazak u svaki status + tko ga je postavio (jedan upit, bez JSON stupaca)
    ulaz: dict[tuple[int, str], tuple[datetime, int | None]] = {}
    if ids:
        for nid, novi, kada, tko in (db.query(PovijestStatusa.nalog_id, PovijestStatusa.novi_status,
                                              PovijestStatusa.kreiran, PovijestStatusa.promijenio_id)
                                     .filter(PovijestStatusa.nalog_id.in_(ids)).all()):
            k = (nid, novi)
            if kada is not None and (k not in ulaz or utc(kada) > utc(ulaz[k][0])):
                ulaz[k] = (kada, tko)
    # tko drži nalog: mehaničari na nezavršenim zadacima; kategorije operacija za opis kvara
    radnici: dict[int, list[str]] = {}
    kategorije: dict[int, list[str]] = {}
    if ids:
        for nid, kat in db.query(Operacija.nalog_id, Operacija.kategorija).filter(Operacija.nalog_id.in_(ids)).all():
            kategorije.setdefault(nid, []).append(kat)
        for nid, ime in (db.query(Operacija.nalog_id, Korisnik.ime)
                         .join(Zadatak, Zadatak.operacija_id == Operacija.id)
                         .join(zadatak_radnici, zadatak_radnici.c.zadatak_id == Zadatak.id)
                         .join(Korisnik, Korisnik.id == zadatak_radnici.c.radnik_id)
                         .filter(Operacija.nalog_id.in_(ids), Zadatak.gotovo.is_(False)).all()):
            lst = radnici.setdefault(nid, [])
            if ime and ime not in lst:
                lst.append(ime)
    imena = {k.id: k.ime for k in db.query(Korisnik.id, Korisnik.ime).all()}
    po: dict[str, list] = {"otvoren": [], "dodijeljen": [], "u_radu": [], "ceka_dio": [], "gotov": []}
    for n in aktivni:
        gb = _gb(n)
        reg = (n.vozilo.registracija if n.vozilo else None) or None
        kvar = _kvar(n, kategorije.get(n.id, []))
        st = n.status.value
        od, tko_id = ulaz.get((n.id, st), (None, None))
        if od is None:
            od = n.kreiran
        if n.status == StatusNaloga.gotov:
            tko = f"završio {imena[tko_id]}" if tko_id in imena else None
        else:
            tko = ", ".join(radnici.get(n.id, [])) or None
        opis = " · ".join(x for x in (f"GB {gb}{f' ({reg})' if reg else ''}", n.broj, kvar) if x)
        s = _stavka(opis, od, sada, nalog_id=n.id, broj=n.broj, gb=gb, reg=reg, kvar=kvar or None, tko=tko)
        if n.status == StatusNaloga.otvoren:
            po["dodijeljen" if n.id in s_dodjelom else "otvoren"].append(s)
        elif n.status == StatusNaloga.u_radu:
            po["u_radu"].append(s)
        elif n.status == StatusNaloga.ceka_dijelove:
            po["ceka_dio"].append(s)
        else:
            po["gotov"].append(s)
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


def izracunaj(db: Session, sada: datetime | None = None, do_kraja: bool = False) -> dict:
    """`do_kraja` = `sada` je kraj PROŠLOG dana: upisi poslije njega se ne broje (Tko što radi → izbor dana)."""
    sada, dan, tjedan = granice(sada)
    od = min(tjedan, sada - timedelta(days=14))      # 14 dana = graf zadnjih 7 radnih dana
    od30 = sada - timedelta(days=30)                  # prosječno vrijeme reakcije
    kraj = sada if do_kraja else None
    b = _Brojac(dan, tjedan, kraj)
    flota = _Brojac(dan, tjedan, kraj)      # događaji upisani iz Flota OS-a (servisni račun) → po Flotinom autoru
    gbt = lambda g: f"GB {g}" if g else "skladište"  # noqa: E731

    for p in db.query(Primka).filter(Primka.kreiran >= od).all():
        b.dodaj(p.kreirao_id, "rn_primke", p.kreiran, f"primka · {p.dobavljac or ''}")
    # Izdavanje dijelova na naloge (Toni 09.12.2026.: skladištaru se broji SAV rad osim narudžbi).
    for i in db.query(Izdatnica).filter(Izdatnica.kreiran >= od).all():
        b.dodaj(i.kreirao_id, "rn_izdavanje", i.kreiran, f"GB {i.vozilo_gb} · {i.artikl_naziv}")
    for z in db.query(NarudzbaDio).filter(NarudzbaDio.naruceno >= min(od, od30)).all():
        if utc(z.naruceno) >= utc(od):
            b.dodaj(z.obradio_id, "rn_narudzbe", z.naruceno, f"{gbt(z.vozilo_gb)} · {z.naziv}")
        b.reakcija(z.obradio_id, "rn_narudzbe", z.trazeno, z.naruceno)
    servis_id = {k.id for k in db.query(Korisnik).filter(Korisnik.korisnicko_ime.in_(SERVIS)).all()}
    for d in db.query(DnevnikPrikapcanja).filter(DnevnikPrikapcanja.vrijeme >= od).all():
        if not korisnicko_prikapcanje(d.napomena):
            continue
        opis = f"{'GB ' + d.kamion_gb + ' + ' if d.kamion_gb else ''}prikolica {d.prikolica_gb} " \
               f"({getattr(d.vrsta, 'value', d.vrsta)})"
        if d.kreirao_id in servis_id:
            m = _FLOTA_AUTOR.search(d.napomena or "")
            if m:
                flota.dodaj(m.group(1).strip(), "rn_prikapcanje", d.vrijeme, opis)
        else:
            b.dodaj(d.kreirao_id, "rn_prikapcanje", d.vrijeme, opis)
    for p in db.query(PovijestPregleda).filter(PovijestPregleda.kreiran >= od).all():
        if (p.izvor or "ekran") != "ekran":
            continue      # prijenos iz GS / generirano iz naloga — nije upis korisnika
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
        if not rucna_promjena_statusa(p):
            continue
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
