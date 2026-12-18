"""Prijedlog GB-a uz stavke primki koje se vode zasebno (Toni 18.12.2026.).

Osoba čije se primke vode zasebno zna vozilo samo usmeno, pa program uz SVAKU stavku ponudi
najbolji GB koji ima i jasno kaže koliko mu se može vjerovati:

  1. narudzba – dio je (šifra / kataloški) naručen za to vozilo do 7 dana prije primke → JAK (💡)
  2. nalog    – vozilo je oko datuma primke (±2 dana) imalo otvoren nalog s poslom koji odgovara
                vrsti dijela (kočnice, servis, ovjes…)                                  → slab (❔)
  3. zadnji   – isti dio je zadnji put razdužen / naručen za taj GB                    → slab (❔)
  4. radiona  – ništa od navedenog: vozilo kojem je nalog otvoren najbliže datumu primke → slab (❔)
  5. najblizi – tih dana nema nijednog naloga: vozila s nalogom najbližim datumu primke → slab (❔)
                (Toni 18.12.2026.: prijedlog uz SVAKU stavku — prazno ostaje samo kad ga osoba makne)

KOMADNO (Toni 18.12.2026.): stavka s više komada ne ide sva na jedan GB — količina koja još nema
upisan GB dijeli se na najviše 4 vozila s popisa kandidata (4 kom, 3 kandidata → 2 + 1 + 1);
narudžba prvo dobije onoliko komada koliko je naručeno. Litre, metri, kilogrami i necijele
količine se ne dijele same: jedan prijedlog za cijelu količinu (osoba količinu po GB-u upiše sama).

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
NAJVISE_VOZILA = 4     # stavka s više komada dijeli se na najviše toliko vozila
# Jedinice koje se broje na komade (sve ostalo — l, m, kg… — ne dijeli se samo).
KOMADNE = {"", "kom", "komad", "komada", "kos", "pcs", "pc", "st", "stk", "set", "grt", "gar", "garn", "par", "pak"}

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
        z = {"gb": n.vozilo_gb.strip(), "dan": _dan(n.trazeno), "nalog": n.nalog_id, "kol": n.kolicina}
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
        for n in db.query(Nalog).all():   # svi nalozi: i oni izvan ± 2 dana trebaju za zadnji oslonac (5)
            k, z = _dan(n.kreiran), _dan(n.zatvoren)
            gb = (n.vozilo.gb if n.vozilo else "") or ""
            if not gb.strip() or k is None:
                continue
            sk: dict[str, str] = {}
            # poslovi trebaju samo nalozima koji mogu biti otvoreni oko neke primke (štedi upite)
            for o in (n.operacije if k <= do and (z is None or z >= od) else []):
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


def _kljuc_blizine(d: date):
    return lambda n: (abs((n["od"] - d).days), n["od"] > d, n["broj"] or "")


def kandidati(red: dict, pod: dict, kes: dict, najvise: int = 0) -> list[dict]:
    """GB-ovi koje program može ponuditi uz stavku, od najboljeg; svaki GB jednom; `najvise` > 0
    = najviše toliko. Zapis: {gb, jak, vrsta, datum, nalog, posao} (+ `kol` = naručena količina)."""
    d = _dan(red.get("datum"))
    if d is None:
        return []
    sif = red.get("sifra")
    kat = kataloski_iz_naziva(red.get("artikl"))
    vlastita = red.get("primka_id")
    out: list[dict] = []
    vec: set[str] = set()

    def dodaj(z: dict) -> None:
        k = gb_kljuc(z["gb"])
        if k and k not in vec and not (najvise and len(out) >= najvise):
            vec.add(k)
            out.append(z)

    # 1) narudžba za vozilo, isti dio, do 7 dana prije primke
    nar = list(pod["nar_sif"].get(sif, []) if sif else []) + list(pod["nar_kat"].get(kat, []) if kat else [])
    for n in sorted((n for n in nar if -1 <= (d - n["dan"]).days <= NARUDZBA_DANA),
                    key=lambda n: abs((d - n["dan"]).days)):
        dodaj({"gb": n["gb"], "jak": True, "vrsta": "narudzba", "datum": n["dan"].isoformat(),
               "nalog": None, "posao": None, "kol": n.get("kol")})

    if d not in kes:
        otv = sorted(_otvoreni(pod["nalozi"], d), key=_kljuc_blizine(d))
        najblizi = [] if otv else sorted(pod["nalozi"], key=_kljuc_blizine(d))[:NAJVISE_VOZILA * 3]
        kes[d] = (otv, najblizi)
    otv, najblizi = kes[d]

    # 2) otvoren nalog s poslom koji odgovara vrsti dijela
    sk = skupina_dijela(red.get("artikl"))
    if sk:
        for n in otv:
            if sk in n["skupine"]:
                dodaj({"gb": n["gb"], "jak": False, "vrsta": "nalog", "datum": n["od"].isoformat(),
                       "nalog": n["broj"], "posao": n["skupine"][sk]})

    # 3) isti dio zadnji put na GB (ne iz iste primke — to bi bio vlastiti upis)
    for z in ((pod["zad_sif"].get(sif) if sif else None), (pod["zad_kat"].get(kat) if kat else None)):
        if z and z[1] != vlastita and z[0] <= d:
            dodaj({"gb": z[2], "jak": False, "vrsta": "zadnji", "datum": z[0].isoformat(),
                   "nalog": None, "posao": None})

    # 4) bilo koje vozilo kojem je nalog otvoren tih dana
    for n in otv:
        if najvise and len(out) >= najvise:
            break
        dodaj({"gb": n["gb"], "jak": False, "vrsta": "radiona", "datum": n["od"].isoformat(),
               "nalog": n["broj"], "posao": None})

    # 5) tih dana nema nijednog naloga → vozila s nalogom najbližim datumu primke
    if not out:
        for n in najblizi:
            dodaj({"gb": n["gb"], "jak": False, "vrsta": "najblizi", "datum": n["od"].isoformat(),
                   "nalog": n["broj"], "posao": None})
    return out


def jedan(red: dict, pod: dict, otvoreni_kes: dict) -> dict | None:
    """Najbolji prijedlog za stavku: {gb, jak, vrsta, datum, nalog, posao} ili None (nema nijednog naloga)."""
    k = kandidati(red, pod, otvoreni_kes)
    return {x: v for x, v in k[0].items() if x != "kol"} if k else None


def _cijeli(x: float) -> bool:
    return abs(x - round(x)) < 1e-6


def raspodijeli(ostatak: float, jedinica: str | None, kand: list[dict], upisanih: int = 0) -> list[dict]:
    """Podijeli količinu bez GB-a na kandidate: [{…kandidat, kolicina}].
    Komadi: narudžba dobije koliko je naručeno, ostalo ravnomjerno na najviše 4 vozila ukupno
    (zajedno s već upisanim linijama). Ostale jedinice / necijele količine: sve na prvog kandidata."""
    if ostatak <= 1e-9 or not kand:
        return []
    cist = lambda k, kol: {**{x: v for x, v in k.items() if x != "kol"}, "kolicina": kol}  # noqa: E731
    komadno = str(jedinica or "").strip().lower().rstrip(".") in KOMADNE and _cijeli(ostatak) and ostatak > 1
    if not komadno:
        return [cist(kand[0], round(ostatak, 4))]
    n = int(round(ostatak))
    out: list[dict] = []
    ostali = []
    for k in kand:
        if k.get("jak") and n > 0 and len(out) + upisanih < NAJVISE_VOZILA:
            try:
                q = int(float(k.get("kol") or 1))
            except (TypeError, ValueError):
                q = 1
            q = max(1, min(q, n))
            out.append(cist(k, q))
            n -= q
        elif not k.get("jak"):
            ostali.append(k)
    if n > 0:
        if not ostali and not out:
            out.append(cist(kand[0], n))
        elif not ostali:                     # sve što je ostalo ide zadnjoj narudžbi
            out[-1]["kolicina"] += n
        else:
            mjesta = max(1, NAJVISE_VOZILA - upisanih - len(out))
            br = min(n, len(ostali), mjesta)
            osn, vis = divmod(n, br)
            out += [cist(k, osn + (1 if i < vis else 0)) for i, k in enumerate(ostali[:br])]
    return out


def dopuni(db, redovi: list[dict], odbijeni: set[tuple[int, int]] | None = None) -> int:
    """Uz svaki red upiši `prijedlozi` — linije {gb, kolicina, jak, vrsta, datum, nalog, posao} za
    količinu koja još nema upisan GB (red["raspored"]) — i `prijedlog` (prva linija kad uz stavku
    nije upisan nijedan GB; stariji klijent). Vraća broj redova s prijedlogom.
    `odbijeni` = (primka_id, idx) stavki kojima je osoba prijedloge maknula (✕); isto vrijedi za
    red["bez_prijedloga"]. red["bez_gb"] = GB-ovi koje je osoba uz tu stavku odbila."""
    odbijeni = odbijeni or set()
    for r in redovi:
        r["prijedlog"] = None
        r["prijedlozi"] = []

    def ostatak(r: dict) -> float:
        return float(r.get("neizdano") or 0) - sum(float(x.get("kolicina") or 0) for x in (r.get("raspored") or []))

    ciljni = [r for r in redovi if not r.get("bez_prijedloga") and (r["primka_id"], r["idx"]) not in odbijeni
              and ostatak(r) > 1e-9]
    if not ciljni:
        return 0
    pod = _ucitaj(db, [d for d in (_dan(r.get("datum")) for r in ciljni) if d])
    kes: dict = {}
    n = 0
    for r in ciljni:
        upisani = r.get("raspored") or []
        bez = {gb_kljuc(x.get("gb")) for x in upisani} | {gb_kljuc(g) for g in (r.get("bez_gb") or [])}
        kand = [k for k in kandidati(r, pod, kes, NAJVISE_VOZILA + len(bez) + 1) if gb_kljuc(k["gb"]) not in bez]
        linije = raspodijeli(ostatak(r), r.get("jedinica"), kand, len(upisani))
        if linije:
            r["prijedlozi"] = linije
            if not upisani:
                r["prijedlog"] = {x: v for x, v in linije[0].items() if x != "kolicina"}
            n += 1
    return n
