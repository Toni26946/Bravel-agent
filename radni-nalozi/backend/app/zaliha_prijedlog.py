"""Prijedlog „zaliha je ispod uobičajene" za „📦 Naruči za skladište" (Toni 17.12.2026.).

Program usporedi stanje u Aprossu s onim što se inače troši: „inače držimo" = potrošnja artikla
u zadnja 3 mjeseca (izdatnice na nalozima), osim ako ga je skladištar ispravio (ispravak se pamti;
0 = ne predlaži više). Predlaže se SAMO roba za policu — artikl koji je u ta 3 mjeseca izdan barem
2 različita dana na barem 2 vozila (test na suho 17.12.2026.: bez tog pravila 39 prijedloga, većinom
dijelovi koji su jednom otišli na jedno vozilo; s pravilom 3 smislena). Ništa se ne naručuje samo.
"""
import math
from datetime import date, timedelta

DANA = 90          # „zadnja 3 mjeseca"
MIN_DANA = 2       # izdano barem toliko različitih dana …
MIN_VOZILA = 2     # … na barem toliko vozila (inače nije roba za policu)
NAJVISE = 12
# Gleda se samo glavno skladište radione (Toni 17.12.2026.): zaliha u Njemačkoj/Znojmu ne pokriva policu ovdje.
SKLADISTE = "Roba"       # prijedloga odjednom


def _cijelo(x: float) -> float:
    return float(math.ceil(x - 1e-9))


def izracunaj(redovi: list[dict], stanje: dict, pragovi: dict, naruceno: dict, danas: date) -> list[dict]:
    """`redovi` = stavke na nalozima (evidencija artikala), `stanje` = {šifra: stanje u Aprossu},
    `pragovi` = {šifra: {"drzimo", "naziv", "kataloski", "jmj"}} (ispravci skladištara),
    `naruceno` = {šifra: već naručeno za skladište, a još nije stiglo}."""
    od = (danas - timedelta(days=DANA)).isoformat()
    po: dict[int, dict] = {}
    for r in redovi:
        if r.get("vanjski") or r.get("sifra") is None or not r.get("datum") or r["datum"] < od:
            continue
        a = po.setdefault(int(r["sifra"]), {"kol": 0.0, "dani": set(), "gb": set(), "naziv": "", "kataloski": None, "jmj": ""})
        a["kol"] += r.get("kolicina") or 0
        a["dani"].add(r["datum"])
        if (r.get("gb") or "").strip():
            a["gb"].add(r["gb"].strip().upper())
        a["naziv"] = r.get("artikl") or a["naziv"]
        a["kataloski"] = a["kataloski"] or r.get("kataloski")
        a["jmj"] = r.get("jmj") or a["jmj"]
    out = []
    for s in set(po) | set(pragovi):
        a = po.get(s)
        prag = pragovi.get(s)
        if prag is not None:
            if not (prag["drzimo"] or 0) > 0:      # skladištar: ovaj artikl ne predlaži
                continue
            drzimo = float(prag["drzimo"])
        else:
            if len(a["dani"]) < MIN_DANA or len(a["gb"]) < MIN_VOZILA:
                continue
            drzimo = _cijelo(a["kol"])
        na_stanju = float(stanje.get(s, 0.0) or 0.0)
        nar = float(naruceno.get(s, 0.0) or 0.0)
        fali = drzimo - na_stanju - nar
        if fali <= 1e-9:
            continue
        out.append({
            "sifra": s,
            "naziv": (a["naziv"] if a else "") or (prag or {}).get("naziv") or "",
            "kataloski": (a["kataloski"] if a else None) or (prag or {}).get("kataloski"),
            "jmj": ((a["jmj"] if a else "") or (prag or {}).get("jmj") or "kom").lower(),
            "stanje": round(na_stanju, 3), "drzimo": round(drzimo, 3), "drzimo_rucno": prag is not None,
            "potrosnja": round(a["kol"], 3) if a else 0.0, "dana": len(a["dani"]) if a else 0,
            "vozila": len(a["gb"]) if a else 0, "naruceno": round(nar, 3), "prijedlog": _cijelo(fali),
        })
    out.sort(key=lambda x: (-x["dana"], -x["vozila"], x["naziv"]))
    return out[:NAJVISE]
