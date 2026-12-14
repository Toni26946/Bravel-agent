"""Mjerenje točnosti AI čitanja primki (14.12.2026., automatika primki — etapa A).

Uz primku se sprema IZVORNI AI prijedlog (`Primka.ai_prijedlog`) i dnevnik ispravaka
(`Primka.izmjene`). Ovdje: usporedba prijedloga s konačnom primkom i zbroj po polju —
da se vidi što ljudi stvarno ispravljaju (iz toga rastu pravila po dobavljaču).
"""
import json
import re
from collections import defaultdict
from datetime import datetime

MAX_PRIJEDLOG = 300_000   # znakova JSON-a; veće se ne sprema

POLJA_STAVKE = ("artikl", "kolicina", "jedinica", "cijena")


def _n(s) -> str:
    return re.sub(r"[^0-9a-zčćšžđ]", "", str(s or "").casefold())


def _f(x):
    try:
        return round(float(x), 4) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _stavka_polja(s: dict) -> dict:
    return {"artikl": _n(s.get("artikl")), "kolicina": _f(s.get("kolicina")),
            "jedinica": _n(s.get("jedinica")) or "kom", "cijena": _f(s.get("cijena"))}


def sigurni_prijedlog(prijedlog) -> dict | None:
    """Prijedlog iz klijenta → dict koji se smije spremiti (ili None)."""
    if not isinstance(prijedlog, dict):
        return None
    try:
        if len(json.dumps(prijedlog, ensure_ascii=False, default=str)) > MAX_PRIJEDLOG:
            return None
    except (TypeError, ValueError):
        return None
    return prijedlog


def razlike(prijedlog: dict | None, p) -> dict | None:
    """Usporedi AI prijedlog s primkom `p`. None kad prijedloga nema."""
    if not prijedlog:
        return None
    zagl = []
    if prijedlog.get("dobavljac_sifra") != p.dobavljac_sifra:
        zagl.append("dobavljac")
    if _n(prijedlog.get("broj_otpremnice")) != _n(p.broj_otpremnice):
        zagl.append("broj_otpremnice")
    if str(prijedlog.get("datum") or "")[:10] != (p.datum.isoformat() if p.datum else ""):
        zagl.append("datum")
    ai = [s for s in (prijedlog.get("stavke") or []) if isinstance(s, dict)]
    fin = [s for s in (p.stavke or []) if isinstance(s, dict)]
    stavke, dodano, maknuto = [], max(0, len(fin) - len(ai)), max(0, len(ai) - len(fin))
    for i in range(min(len(ai), len(fin))):
        a, b = _stavka_polja(ai[i]), _stavka_polja(fin[i])
        razl = [k for k in POLJA_STAVKE if a[k] != b[k]]
        if razl:
            stavke.append({"idx": i, "polja": razl})
    return {"zaglavlje": zagl, "stavke": stavke, "dodano": dodano, "maknuto": maknuto,
            "cijela_bez_ispravka": not (zagl or stavke or dodano or maknuto)}


def tocnost(primke) -> dict:
    """Zbroj po svim primkama koje imaju AI prijedlog: koliko je cijelih bez ispravka i točnost po polju."""
    ukupno = bez = 0
    zag = defaultdict(int)
    st_uk = 0
    st_polje = defaultdict(int)
    st_dodano = st_maknuto = 0
    for p in primke:
        r = razlike(p.ai_prijedlog, p)
        if r is None:
            continue
        ukupno += 1
        bez += 1 if r["cijela_bez_ispravka"] else 0
        for k in r["zaglavlje"]:
            zag[k] += 1
        st_uk += min(len([s for s in (p.ai_prijedlog.get("stavke") or []) if isinstance(s, dict)]),
                     len(p.stavke or []))
        for s in r["stavke"]:
            for k in s["polja"]:
                st_polje[k] += 1
        st_dodano += r["dodano"]
        st_maknuto += r["maknuto"]
    return {"primki_s_prijedlogom": ukupno, "cijela_bez_ispravka": bez,
            "ispravljeno_zaglavlje": dict(zag), "stavki_usporedeno": st_uk,
            "ispravljeno_stavke": dict(st_polje), "stavki_dodano": st_dodano, "stavki_maknuto": st_maknuto}


def zapis_izmjene(tko: str, polja: list[str]) -> dict:
    return {"kad": datetime.now().astimezone().isoformat(timespec="seconds"), "tko": tko, "polja": polja}
