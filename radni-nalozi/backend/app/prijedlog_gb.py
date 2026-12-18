"""Prijedlog GB-a uz stavke primki koje se vode zasebno (Toni 18.12.2026.).

Osoba čije se primke vode zasebno zna vozilo samo usmeno, pa program uz SVAKU stavku ponudi
najbolji GB koji ima i jasno kaže koliko mu se može vjerovati:

  1. narudzba – dio je (šifra / kataloški) naručen za to vozilo do 7 dana prije primke → JAK (💡)
  2. nalog    – vozilo je oko datuma primke (±2 dana) imalo otvoren nalog s poslom koji odgovara
                vrsti dijela (kočnice, servis, ovjes…)                                  → slab (❔)
  3. zadnji   – isti dio je zadnji put razdužen / naručen za taj GB                    → slab (❔)
  4. radiona  – ništa od navedenog: vozilo kojem je nalog otvoren najbliže datumu primke → slab (❔)

Test na suho 18.12.2026. (6705 stavki, izdatnice 01.03.–19.11.2026.): 2 → 0,4 %, 3 → 0,7 %,
4 → 0,2 %, sve zajedno 0,8 % točnih; za 1 nema povijesti (narudžbe postoje od 12/2026.).
Zato je JAK samo signal 1, a sve ostalo je „slab" — osoba ga gleda, ispravlja ili miče (✕).
Prijedlog ništa ne sprema: GB postaje upis tek kad ga osoba potvrdi ili razduži.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from .izdatnice_auto import gb_kljuc
from .skupine import _bez_dijakritika, skupina_kategorije

NARUDZBA_DANA = 7      # narudžba do toliko dana prije primke (i dan poslije — primka upisana sutradan)
NALOG_DANA = 2         # nalog otvoren ± toliko dana oko primke

# Vrsta dijela po nazivu artikla → skupina poslova (ključevi iz skupine.py). Prvo poklapanje pobjeđuje.
DIO_SKUPINA: list[tuple[str, tuple[str, ...]]] = [
    ("kocnice", ("DISK", "PAKN", "PLOCIC", "CELJUST", "KOCION", "KOCNIC", "OBLOG", "DOT ", "DOT4", "TRISTOP")),
    ("servis", ("FILTER", "5W", "0W", "10W", "15W", "ULJE", "ANTIFRIZ")),
    ("ovjes", ("AMORTIZ", "SPONA", "STABILIZ", "OPRUG", "KRAJNIK", "KUGLA", "VILICA", "LEZAJ", "MANZET",
               "HOMOKIN", "GLAVCIN", "GIBANJ", "JASTUK ZRAC")),
    ("elektrika", ("ZARULJ", "SENZOR", "AKUMULATOR", "ALTERNATOR", "ANLASER", "RELEJ", "OSIGURAC", "LAMPA",
                   "FAR ", "SVJETLO")),
    ("motor", ("SVJECIC", "REMEN", "NATEZAC", "PUMPA", "HLADNJAK", "TERMOSTAT", "GRIJAC", "SPOJK", "ZAMASNJAK",
               "HIDROPODIZAC", "TURBO", "AUSPUH", "SEMERING", "ATF", "INJEKTOR", "DIZN")),
]


def skupina_dijela(naziv: str | None) -> str | None:
    t = _bez_dijakritika(str(naziv or "")).upper() + " "
    for kljuc, uzorci in DIO_SKUPINA:
        if any(u in t for u in uzorci):
            return kljuc
    return None


def _norm(k) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(k or "").upper())


def kataloski_iz_naziva(artikl: str | None) -> str:
    """Kataloški broj iz naziva „Filter zraka (20-02-262)" → „2002262" ('' ako ga nema / prekratak)."""
    m = re.search(r"\(([^()]*)\)\s*$", artikl or "")
    k = _norm(m.group(1)) if m else ""
    return k if len(k) >= 4 else ""


def _dan(x) -> date | None:
    if x is None:
        return None
    if isinstance(x, date) and not hasattr(x, "hour"):
        return x
    try:
        return x.date()
    except AttributeError:
        try:
            return date.fromisoformat(str(x)[:10])
        except ValueError:
            return None


def _ucitaj(db, dani: list[date]) -> dict:
    """Sve što treba za prijedloge, jednim prolazom (narudžbe, nalozi oko datuma primki, povijest dijela)."""
    from .models import NarudzbaDio, Nalog, Primka

    nar_sif: dict[int, list] = {}
    nar_kat: dict[str, list] = {}
    for n in db.query(NarudzbaDio).filter(NarudzbaDio.vozilo_gb != "").all():
        if n.skladiste or not (n.vozilo_gb or "").strip():
            continue
        z = {"gb": n.vozilo_gb.strip(), "dan": _dan(n.trazeno), "nalog": n.nalog_id}
        if z["dan"] is None:
            continue
        if n.sifra:
            nar_sif.setdefault(int(n.sifra), []).append(z)
        k = _norm(n.kataloski)
        if len(k) >= 4:
            nar_kat.setdefault(k, []).append(z)

    nalozi = []
    if dani:
        od, do = min(dani) - timedelta(days=NALOG_DANA), max(dani) + timedelta(days=NALOG_DANA)
        for n in db.query(Nalog).all():
            k, z = _dan(n.kreiran), _dan(n.zatvoren)
            gb = (n.vozilo.gb if n.vozilo else "") or ""
            if not gb.strip() or k is None or k > do or (z is not None and z < od):
                continue
            sk: dict[str, str] = {}
            for o in n.operacije:
                s = skupina_kategorije(o.kategorija)
                if s and s not in sk:
                    sk[s] = o.kategorija
            nalozi.append({"gb": gb.strip(), "od": k, "do": z, "broj": n.broj, "skupine": sk})

    zad_sif: dict[int, tuple] = {}
    zad_kat: dict[str, tuple] = {}
    for p in db.query(Primka).all():
        if p.je_storno or p.duplikat_od_id:
            continue
        d = p.datum or _dan(p.kreiran)
        if d is None:
            continue
        for s in p.stavke or []:
            if not isinstance(s, dict):
                continue
            gbs = [r.get("gb") for r in (s.get("razduzenja") or []) if isinstance(r, dict) and r.get("gb")]
            gbs += [z.get("gb") for z in (s.get("za") or [])
                    if isinstance(z, dict) and z.get("gb") and not z.get("skladiste")]
            if not gbs:
                continue
            zapis = (d, p.id, str(gbs[-1]).strip())
            try:
                sif = int(s.get("sifra")) if s.get("sifra") not in (None, "") else None
            except (TypeError, ValueError):
                sif = None
            if sif and zapis > zad_sif.get(sif, (date.min, 0, "")):
                zad_sif[sif] = zapis
            k = kataloski_iz_naziva(s.get("artikl"))
            if k and zapis > zad_kat.get(k, (date.min, 0, "")):
                zad_kat[k] = zapis
    return {"nar_sif": nar_sif, "nar_kat": nar_kat, "nalozi": nalozi, "zad_sif": zad_sif, "zad_kat": zad_kat}


def _otvoreni(nalozi: list[dict], d: date) -> list[dict]:
    a, b = d - timedelta(days=NALOG_DANA), d + timedelta(days=NALOG_DANA)
    return [n for n in nalozi if n["od"] <= b and (n["do"] is None or n["do"] >= a)]


def _najblizi(lista: list[dict], d: date) -> dict:
    """Nalog otvoren najbliže datumu primke (pri istoj udaljenosti onaj otvoren prije primke)."""
    return min(lista, key=lambda n: (abs((n["od"] - d).days), n["od"] > d, n["broj"] or ""))


def jedan(red: dict, pod: dict, otvoreni_kes: dict) -> dict | None:
    """Prijedlog za jednu stavku: {gb, jak, vrsta, datum, nalog, posao} ili None (nema nikakvog oslonca)."""
    d = _dan(red.get("datum"))
    if d is None:
        return None
    sif = red.get("sifra")
    kat = kataloski_iz_naziva(red.get("artikl"))
    vlastita = red.get("primka_id")

    # 1) narudžba za vozilo, isti dio, do 7 dana prije primke
    nar = list(pod["nar_sif"].get(sif, []) if sif else []) + list(pod["nar_kat"].get(kat, []) if kat else [])
    nar = [n for n in nar if -1 <= (d - n["dan"]).days <= NARUDZBA_DANA]
    if nar:
        n = min(nar, key=lambda n: abs((d - n["dan"]).days))
        return {"gb": n["gb"], "jak": True, "vrsta": "narudzba", "datum": n["dan"].isoformat(),
                "nalog": None, "posao": None}

    if d not in otvoreni_kes:
        otvoreni_kes[d] = _otvoreni(pod["nalozi"], d)
    otv = otvoreni_kes[d]

    # 2) otvoren nalog s poslom koji odgovara vrsti dijela
    sk = skupina_dijela(red.get("artikl"))
    if sk:
        odg = [n for n in otv if sk in n["skupine"]]
        if odg:
            n = _najblizi(odg, d)
            return {"gb": n["gb"], "jak": False, "vrsta": "nalog", "datum": n["od"].isoformat(),
                    "nalog": n["broj"], "posao": n["skupine"][sk]}

    # 3) isti dio zadnji put na GB (ne iz iste primke — to bi bio vlastiti upis)
    for z in ((pod["zad_sif"].get(sif) if sif else None), (pod["zad_kat"].get(kat) if kat else None)):
        if z and z[1] != vlastita and z[0] <= d:
            return {"gb": z[2], "jak": False, "vrsta": "zadnji", "datum": z[0].isoformat(),
                    "nalog": None, "posao": None}

    # 4) bilo koje vozilo kojem je nalog otvoren tih dana
    if otv:
        n = _najblizi(otv, d)
        return {"gb": n["gb"], "jak": False, "vrsta": "radiona", "datum": n["od"].isoformat(),
                "nalog": n["broj"], "posao": None}
    return None


def dopuni(db, redovi: list[dict], odbijeni: set[tuple[int, int]] | None = None) -> int:
    """Uz svaki red koji još nema GB upiši `prijedlog` (ili None). Vraća broj prijedloga.
    `odbijeni` = (primka_id, idx) stavki kojima je osoba prijedlog maknula (✕)."""
    odbijeni = odbijeni or set()
    ciljni = [r for r in redovi if not r.get("za_gb") and (r["primka_id"], r["idx"]) not in odbijeni]
    for r in redovi:
        r["prijedlog"] = None
    if not ciljni:
        return 0
    pod = _ucitaj(db, [d for d in (_dan(r.get("datum")) for r in ciljni) if d])
    kes: dict = {}
    n = 0
    for r in ciljni:
        p = jedan(r, pod, kes)
        if p and gb_kljuc(p["gb"]):
            r["prijedlog"] = p
            n += 1
    return n
