"""🛞 Gume — upis uz vozilo (Toni 18.12.2026.).

Montaža, skidanje i zamjena gume upisuju se samo kad je mobitel onoga tko upisuje blizu
vozila. Položaj vozila = zadnji poznati GPS (i kad je uređaj ugašen); priključno vozilo bez
GPS-a = položaj kamiona na koji je prikopčano (dnevnik prikapčanja); neprikopčano = dvorište
radione. Prag je podesiv (kamioni 300 m, priključna 500 m).

VAŽNO (Toni 18.12.2026.): djelatnik NE SMIJE vidjeti da se išta provjerava — njemu se
jednostavno prikazuju samo vozila oko njega, bez udaljenosti i bez riječi GPS. Zato ovaj
modul udaljenost nikad ne vraća u odgovoru za djelatnika; postavke vidi samo voditelj.

Samo čita bazu i keš GPS-a — nikad ne čeka mrežu.
"""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from . import flota
from .config import settings
from .models import Korisnik, Postavka, RegistarVozila, StatusVozila, Uloga, je_prikljucno_vozilo
from .prikolica_kamion import kompozicije

KLJUC = "gume_postavke"
ZADANO = {
    "provjera": True,               # upis samo uz vozilo (ugašeno = bez provjere, svi vide sva vozila)
    "prag_kamion_m": 300,
    "prag_prikolica_m": 500,
    "prikolica_po_kamionu": True,   # priključno bez GPS-a → položaj kamiona na koji je prikopčano
    "neprikopcana_dvoriste": True,  # neprikopčano priključno → dvorište radione
    "sara_crveno_mm": 3.0,          # ispod ovoga: zamijeni
    "sara_zuto_mm": 6.0,            # ispod ovoga: uskoro
}
PRAG_MIN, PRAG_MAX = 100, 1000
# Lošija točnost mobitela od ovoga nije „položaj" (računalo po Wi-Fi-ju/IP-u javlja kilometre).
TOCNOST_MAX_M = 500
# Koliko netočnosti mobitela opraštamo (u hali GPS zna promašiti 50–100 m).
TOCNOST_POPUST_M = 100


def postavke(db: Session) -> dict:
    p = db.get(Postavka, KLJUC)
    out = dict(ZADANO)
    if p and p.vrijednost:
        try:
            out.update({k: v for k, v in json.loads(p.vrijednost).items() if k in ZADANO})
        except (ValueError, AttributeError):
            pass
    return out


def _broj(v, zadano: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return zadano


def spremi_postavke(db: Session, novo: dict) -> dict:
    p = postavke(db)
    for k in ("provjera", "prikolica_po_kamionu", "neprikopcana_dvoriste"):
        if k in novo and novo[k] is not None:
            p[k] = bool(novo[k])
    for k in ("prag_kamion_m", "prag_prikolica_m"):
        if novo.get(k) is not None:
            p[k] = int(_broj(novo[k], ZADANO[k], PRAG_MIN, PRAG_MAX))
    if novo.get("sara_crveno_mm") is not None:
        p["sara_crveno_mm"] = round(_broj(novo["sara_crveno_mm"], 3.0, 0.5, 10.0), 1)
    if novo.get("sara_zuto_mm") is not None:
        p["sara_zuto_mm"] = round(_broj(novo["sara_zuto_mm"], 6.0, 1.0, 16.0), 1)
    if p["sara_zuto_mm"] < p["sara_crveno_mm"]:
        p["sara_zuto_mm"] = p["sara_crveno_mm"]
    z = db.get(Postavka, KLJUC)
    if z is None:
        z = Postavka(kljuc=KLJUC)
        db.add(z)
    z.vrijednost = json.dumps(p)
    db.commit()
    return p


def pusteno() -> bool:
    """Je li novi ekran (upis samo uz vozilo) pušten i djelatnicima. Demo ga uvijek ima."""
    return bool(settings.demo or settings.gume_uz_vozilo_svima)


def novo_za(k: Korisnik) -> bool:
    """Vrijedi li za ovog korisnika novi način. Dok nije pušteno: samo voditelj — ostalima sve kao prije."""
    return pusteno() or k.uloga == Uloga.voditelj


def bez_provjere(k: Korisnik) -> bool:
    """Voditelj i poslovođa smiju upisati i kad nisu uz vozilo (zapis dobije oznaku)."""
    return k.uloga in (Uloga.voditelj, Uloga.poslovodja)


def vidi_izvor(k: Korisnik) -> bool:
    """Otkud je položaj i km (GPS, po kamionu…) te oznaku „bez provjere" vidi SAMO voditelj.
    Djelatnicima — ni vulkanizeru ni poslovođi — to se nigdje ne šalje (Toni 18.12.2026.)."""
    return k.uloga == Uloga.voditelj


# ── položaj mobitela ───────────────────────────────────────────────────────────

def radiona() -> tuple[float, float] | None:
    if settings.demo:
        from .demo import RADIONA_LAT, RADIONA_LON
        return RADIONA_LAT, RADIONA_LON
    if settings.radiona_lat and settings.radiona_lon:
        return float(settings.radiona_lat), float(settings.radiona_lon)
    return None


def mobitel(lat, lon, tocnost=None) -> tuple[float, float, float] | None:
    """(lat, lon, točnost u m) ili None kad mobitel nije dao upotrebljiv položaj.
    DEMO: posjetitelj može biti bilo gdje u svijetu → stoji u dvorištu demo radione."""
    if settings.demo:
        r = radiona()
        return (r[0], r[1], 8.0) if r else None
    try:
        la, lo = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (-90 <= la <= 90 and -180 <= lo <= 180) or (la == 0 and lo == 0):
        return None
    try:
        t = abs(float(tocnost)) if tocnost is not None else 0.0
    except (TypeError, ValueError):
        t = 0.0
    if t > TOCNOST_MAX_M:
        return None
    return la, lo, t


def mobitel_iz_zaglavlja(v) -> tuple[float, float, float] | None:
    """Zaglavlje `X-Polozaj: lat,lon,tocnost` (GET zahtjevi — koordinate ne idu u URL)."""
    if settings.demo:
        return mobitel(None, None)
    if not isinstance(v, str) or not v.strip():
        return None
    d = [x.strip() for x in v.split(",")]
    if len(d) < 2:
        return None
    return mobitel(d[0], d[1], d[2] if len(d) > 2 else None)


# ── položaj vozila ─────────────────────────────────────────────────────────────

def _gps(gb: str | None) -> dict | None:
    if not gb:
        return None
    kes = flota.zadnje_pozicije()
    g = str(gb)
    p = kes.get(g) or kes.get(g.lstrip("0") or g)
    if not p or p.get("lat") is None or p.get("lon") is None:
        return None
    return p


def je_prikljucno(r: RegistarVozila | None) -> bool:
    if r is None:
        return False
    if je_prikljucno_vozilo(r.kategorija):
        return True
    t = f"{r.vrsta or ''} {r.tip or ''}".upper()
    return any(x in t for x in ("ŠLEP", "PRIKOLIC", "PRIKLJUČ"))


def polozaj_vozila(r: RegistarVozila, post: dict, prik_kam: dict) -> dict | None:
    """{lat, lon, izvor (gps|kamion|dvoriste), kamion_gb, vrijeme, prag_m} ili None kad se
    ne zna gdje je vozilo. `prik_kam` = prikolica→kamion (ključ bez vodećih nula)."""
    prikljucno = je_prikljucno(r)
    prag = post["prag_prikolica_m"] if prikljucno else post["prag_kamion_m"]
    p = _gps(r.gb)
    if p:
        return {"lat": p["lat"], "lon": p["lon"], "izvor": "gps", "kamion_gb": None,
                "vrijeme": p.get("vrijeme"), "prag_m": prag}
    if not prikljucno:
        return None
    kamion = prik_kam.get(r.gb.lstrip("0") or r.gb)
    if kamion:
        pk = _gps(kamion) if post["prikolica_po_kamionu"] else None
        if pk:
            return {"lat": pk["lat"], "lon": pk["lon"], "izvor": "kamion", "kamion_gb": kamion,
                    "vrijeme": pk.get("vrijeme"), "prag_m": prag}
        return None
    rad = radiona() if post["neprikopcana_dvoriste"] else None
    if rad:
        return {"lat": rad[0], "lon": rad[1], "izvor": "dvoriste", "kamion_gb": None,
                "vrijeme": None, "prag_m": prag}
    return None


def _je_blizu(pol: dict, mob: tuple[float, float, float]) -> tuple[bool, float]:
    d = flota.udaljenost_m(mob[0], mob[1], pol["lat"], pol["lon"])
    return d - min(mob[2], TOCNOST_POPUST_M) <= pol["prag_m"], d


def _aktivna(db: Session) -> list[RegistarVozila]:
    return (db.query(RegistarVozila)
            .filter(RegistarVozila.status != StatusVozila.prodano).all())


def u_blizini(db: Session, mob: tuple[float, float, float], post: dict) -> list[tuple[RegistarVozila, dict]]:
    """Vozila oko mobitela, najbliže prvo. Udaljenost ostaje ovdje — ne ide u odgovor."""
    vozila = _aktivna(db)
    _, prik_kam = kompozicije(db, [r.gb for r in vozila if je_prikljucno(r)])
    out = []
    for r in vozila:
        pol = polozaj_vozila(r, post, prik_kam)
        if not pol:
            continue
        ok, d = _je_blizu(pol, mob)
        if ok:
            # redoslijed: vozila s vlastitim položajem (najbliže prvo, u koracima od 50 m), priključno
            # odmah iza svog kamiona; neprikopčana iz dvorišta na kraju
            skupina = str(pol.get("kamion_gb") or r.gb)
            out.append(((1 if pol["izvor"] == "dvoriste" else 0, int(d // 50), skupina.zfill(8),
                         1 if je_prikljucno(r) else 0, r.gb), r, pol))
    out.sort(key=lambda x: x[0])
    return [(r, pol) for _k, r, pol in out]


def uz_vozilo(db: Session, r: RegistarVozila, mob: tuple[float, float, float] | None, post: dict) -> bool:
    """Je li mobitel dovoljno blizu ovog vozila."""
    if mob is None:
        return False
    _, prik_kam = kompozicije(db, [r.gb]) if je_prikljucno(r) else ({}, {})
    pol = polozaj_vozila(r, post, prik_kam)
    return bool(pol) and _je_blizu(pol, mob)[0]


def par(db: Session, r: RegistarVozila) -> dict:
    """Kompozicija: {kamion: GB na koji je priključno prikopčano, prikolica: GB koji kamion vuče}."""
    kam_prik, prik_kam = kompozicije(db, [r.gb])
    k = r.gb.lstrip("0") or r.gb
    return {"kamion": prik_kam.get(k) if je_prikljucno(r) else None,
            "prikolica": kam_prik.get(k) if not je_prikljucno(r) else None}


# ── km ─────────────────────────────────────────────────────────────────────────

def km_vozila(r: RegistarVozila | None) -> tuple[int | None, str | None]:
    """(km, izvor): brojčanik s GPS uređaja ako ga vozilo ima, inače zadnji poznati iz registra."""
    if r is None:
        return None, None
    p = _gps(r.gb)
    odo = p.get("odometar") if p else None
    if isinstance(odo, (int, float)) and not isinstance(odo, bool) and odo > 0:
        if odo > 5_000_000:      # uređaj javlja metre → km (nijedno vozilo nema 5 mil. km)
            odo = odo / 1000
        return int(round(odo)), "gps"
    if r.km_trenutni is not None:
        return r.km_trenutni, "registar"
    return None, None
