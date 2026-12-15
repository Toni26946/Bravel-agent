# ============================================================
#  CIJENE PO POSTAJI — SLUŽBENI izvori u (gotovo) stvarnom vremenu.
#
#  Zašto: prije se prikazivala JEDNA cijena po lancu (autoportal, datum zadnje PROMJENE), pa je Shell u
#  Austriji pokazivao staru hrvatsku cijenu (15.12.2026.: Anja javila 1,650 umjesto stvarnih 1,435).
#  Pravilo (Toni): ili službena cijena TE postaje s vremenom osvježenja, ili „cijena nije objavljena" —
#  nikad izmišljena, stara ni prenesena s druge postaje/zemlje.
#
#  Izvori:
#    HR — Ministarstvo (mzoe-gor.hr) data.gz: SVE postaje s koordinatama i cijenama po vrsti goriva.
#         Neslužbeni ali stvarni izvor kojim se služi i sam službeni portal; osvježavamo svakih 15 min.
#    AT — E-Control Spritpreisrechner (api.e-control.at), besplatan, bez ključa; najbliža postaja ≤ 300 m.
#    DE — Tankerkönig (MTS-K) ako je postavljen env TANKERKOENIG_KLJUC (besplatan ključ); inače bez cijene.
#    SI i ostalo — nema pouzdanog javnog API-ja → „cijena nije objavljena".
#  Sve funkcije su otporne: greška izvora = cijena None (nikad pad endpointa).
# ============================================================

import gzip
import json
import math
import os
import threading
import time
from datetime import datetime, timezone

import requests

_UA = "Mozilla/5.0 (compatible; BravelAgent/1.0)"
_TTL = 15 * 60
_MZOE_URL = "https://webservis.mzoe-gor.hr/data.gz"
_ECONTROL_URL = "https://api.e-control.at/sprit/1.0/search/gas-stations/by-address"
_TANKER_URL = "https://creativecommons.tankerkoenig.de/json/list.php"
_MAX_M = 300                                   # najbliža postaja izvora mora biti unutar 300 m

_hr = {"ts": 0.0, "postaje": [], "greska": None}
_kes = {}                                      # (izvor, lat3, lon3) -> {"ts", "cijena", "izvor"}
_lock = threading.Lock()


def _sad_iso(ts=None):
    return datetime.fromtimestamp(ts or time.time(), timezone.utc).isoformat()


def _udaljenost_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# ---------------------------------------------------------------- HR (Ministarstvo)

def _hr_parsiraj(d):
    """data.gz → lista postaja naših lanaca: {lat, lon, naziv, grad, lanac, cijene{dizel,eurosuper95,lpg}}."""
    import benzinske as B
    obv = {o["id"]: (o.get("naziv") or "") for o in d.get("obvezniks", [])}
    vrsta_po_gorivu = {g["id"]: g.get("vrsta_goriva_id") for g in d.get("gorivos", [])}
    out = []
    for p in d.get("postajas", []):
        lanac = B._match_brand({"name": p.get("naziv") or "", "operator": obv.get(p.get("obveznik_id"), "")})
        if not lanac:
            continue
        try:
            a, b = float(str(p.get("lat")).replace(",", ".")), float(str(p.get("long")).replace(",", "."))
        except (TypeError, ValueError):
            continue
        # u izvoru su lat/long u pravilu ZAMIJENJENI (a ponegdje ne) → odredi po rasponu HR (lat 42–47, lon 13–20)
        lat, lon = (a, b) if 42 <= a <= 47.5 and 13 <= b <= 20 else (b, a)
        if not (42 <= lat <= 47.5 and 13 <= lon <= 20):
            continue
        po_vrsti = {}
        for c in p.get("cjenici", []):
            v = vrsta_po_gorivu.get(c.get("gorivo_id"))
            if v is None or c.get("cijena") is None:
                continue
            po_vrsti.setdefault(v, []).append(float(c["cijena"]))
        def najniza(*vrste):
            for v in vrste:
                if po_vrsti.get(v):
                    return round(min(po_vrsti[v]), 3)
            return None
        cijene = {"dizel": najniza(8, 7), "eurosuper95": najniza(2, 1), "lpg": najniza(9)}
        out.append({"lat": round(lat, 6), "lon": round(lon, 6), "naziv": p.get("naziv") or "",
                    "grad": (p.get("mjesto") or "").strip(), "lanac": lanac, "zemlja": "HR",
                    "cijene": {k: v for k, v in cijene.items() if v is not None}})
    return out


def hr_postaje(force=False):
    """Službene HR postaje naših lanaca s cijenama (keš 15 min). Greška → zadnji dobar keš ili []."""
    with _lock:
        if not force and _hr["postaje"] and time.time() - _hr["ts"] < _TTL:
            return _hr["postaje"]
    try:
        r = requests.get(_MZOE_URL, headers={"User-Agent": _UA}, timeout=60)
        r.raise_for_status()
        lista = _hr_parsiraj(json.loads(gzip.decompress(r.content)))
        if len(lista) < 50:                    # nepotpun odgovor → ne prepisuj dobar keš
            raise RuntimeError(f"premalo postaja ({len(lista)})")
        with _lock:
            _hr.update(ts=time.time(), postaje=lista, greska=None)
    except Exception as e:                      # noqa: BLE001
        with _lock:
            _hr["greska"] = str(e)[:200]
    with _lock:
        return list(_hr["postaje"])


def hr_stanje():
    with _lock:
        return {"vrijeme": _sad_iso(_hr["ts"]) if _hr["ts"] else None, "broj": len(_hr["postaje"]), "greska": _hr["greska"]}


def hr_lanac_min(lanac):
    """Najniža HR cijena lanca po gorivu {gorivo: cijena} + vrijeme osvježenja (samo informativno, NIJE cijena postaje)."""
    m = {}
    for p in hr_postaje():
        if p["lanac"] != lanac:
            continue
        for g, c in p["cijene"].items():
            if g not in m or c < m[g]:
                m[g] = c
    with _lock:
        ts = _hr["ts"]
    return m, (_sad_iso(ts) if ts else None)


# ---------------------------------------------------------------- AT (E-Control) i DE (Tankerkönig)

def _at(lat, lon):
    r = requests.get(_ECONTROL_URL, params={"latitude": lat, "longitude": lon, "fuelType": "DIE", "includeClosed": "true"},
                     headers={"User-Agent": _UA}, timeout=30)
    r.raise_for_status()
    naj = None
    for s in r.json():
        loc = s.get("location") or {}
        if loc.get("latitude") is None:
            continue
        d = _udaljenost_m(lat, lon, loc["latitude"], loc["longitude"])
        if d <= _MAX_M and (naj is None or d < naj[0]):
            cij = next((x.get("amount") for x in (s.get("prices") or []) if x.get("fuelType") == "DIE"), None)
            naj = (d, cij)
    return naj[1] if naj and naj[1] else None


def _de(lat, lon):
    kljuc = os.getenv("TANKERKOENIG_KLJUC", "").strip()
    if not kljuc:
        return None
    r = requests.get(_TANKER_URL, params={"lat": lat, "lng": lon, "rad": 1, "type": "diesel", "apikey": kljuc, "sort": "dist"},
                     headers={"User-Agent": _UA}, timeout=30)
    r.raise_for_status()
    for s in (r.json().get("stations") or []):
        if s.get("price") and s.get("isOpen", True) and (s.get("dist") or 0) * 1000 <= _MAX_M:
            return float(s["price"])
    return None


_IZVORI = {"AT": ("E-Control (službeno)", _at), "DE": ("Tankerkönig / MTS-K (službeno)", _de)}


def cijena_iz_kesa(t):
    """Cijena točke izvan HR iz keša (bez mreže): {"cijena", "izvor", "vrijeme"} ili None."""
    iz = _IZVORI.get(str(t.get("zemlja") or "").upper())
    if not iz:
        return None
    e = _kes.get((iz[0], round(t["lat"], 3), round(t["lon"], 3)))
    if not e or time.time() - e["ts"] > 3 * _TTL or e["cijena"] is None:
        return None
    return {"cijena": e["cijena"], "izvor": iz[0], "vrijeme": _sad_iso(e["ts"])}


def osvjezi_strane(tocke, max_poziva=400, pauza=0.15):
    """Osvježi keš cijena za točke izvan HR (poziva se iz pozadinske petlje, ne iz zahtjeva). Vrati broj dohvaćenih."""
    n = 0
    for t in tocke:
        iz = _IZVORI.get(str(t.get("zemlja") or "").upper())
        if not iz or n >= max_poziva:
            continue
        k = (iz[0], round(t["lat"], 3), round(t["lon"], 3))
        e = _kes.get(k)
        if e and time.time() - e["ts"] < _TTL:
            continue
        try:
            cij = iz[1](t["lat"], t["lon"])
            _kes[k] = {"ts": time.time(), "cijena": cij}
        except Exception:                       # noqa: BLE001
            pass                                # izvor pao → ostaje stari zapis (istječe nakon 45 min)
        n += 1
        time.sleep(pauza)
    return n
