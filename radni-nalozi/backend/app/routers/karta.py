"""🗺 Karta radione (Toni 07.12.2026.): ista živa karta kao u Flota OS-u, ali za RADIONU —
BEZ profitabilnosti, cijena, tura i financija.

- Pozicije: keš iz Flota OS-a (/api/flota/pozicije ← bravel-agent), osvježava se u
  nadzornoj petlji (flota.py) — karta ne zove Mobilisis.
- CRVENO (isto pravilo kao Flota #523/#545): u sljedećih 10 dana ističe registracija
  (bilo gdje) ili periodični pregled (samo dok je vozilo u Hrvatskoj). Rokovi su u
  registru Radnih naloga (izvor i za Flotu).
- KAMO IDE: istovar tekuće ture iz Flote (samo mjesto — bez cijene i kupca).
- Klik na kamion → što na njemu treba napraviti: otvoreni nalozi i zadaci, čeka dio,
  servis po km/datumu.
"""
import time
from datetime import date, datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool

from .. import flota
from ..auth import zahtijevaj_uloge
from ..config import settings
from ..database import get_db
from ..models import (Korisnik, Nalog, NarudzbaDio, Operacija, Postavka, RegistarVozila, StatusNaloga, Uloga,
                      Vozilo)

router = APIRouter(prefix="/karta", tags=["karta"])
radiona = zahtijevaj_uloge(Uloga.voditelj, Uloga.poslovodja, Uloga.skladistar)

CRVENO_DANA = 10
_AKTIVNI = (StatusNaloga.otvoren, StatusNaloga.u_radu, StatusNaloga.ceka_dijelove)
# Pojednostavljeni obris Hrvatske [lon, lat] — ISTI kao u Flota OS-u (App.jsx _HR_OBRIS).
_HR_OBRIS = [
    (13.49, 45.49), (13.62, 45.46), (13.90, 45.45), (14.12, 45.48), (14.32, 45.47), (14.55, 45.63),
    (14.70, 45.54), (14.88, 45.47), (15.17, 45.42), (15.30, 45.47), (15.38, 45.63), (15.28, 45.72),
    (15.50, 45.82), (15.68, 45.85), (15.70, 46.05), (15.62, 46.15), (15.80, 46.22), (16.00, 46.31),
    (16.25, 46.38), (16.30, 46.53), (16.60, 46.48), (16.88, 46.38), (17.15, 46.16), (17.35, 46.00),
    (17.65, 45.84), (18.00, 45.79), (18.40, 45.74), (18.65, 45.91), (18.90, 45.93), (18.98, 45.78),
    (19.10, 45.52), (19.00, 45.40), (19.43, 45.23), (19.42, 45.17), (19.10, 44.98), (18.80, 45.08),
    (18.50, 45.07), (18.00, 45.14), (17.50, 45.12), (17.20, 45.15), (16.95, 45.24), (16.55, 45.21),
    (16.35, 45.02), (16.00, 45.20), (15.80, 45.18), (15.76, 44.95), (15.78, 44.72), (16.10, 44.52),
    (16.22, 44.20), (16.45, 43.98), (16.75, 43.72), (17.00, 43.52), (17.28, 43.45), (17.52, 43.20),
    (17.70, 43.05), (17.58, 42.95), (17.70, 42.92), (18.00, 42.78), (18.25, 42.60), (18.53, 42.43),
    (18.45, 42.35), (17.00, 42.62), (16.20, 42.70), (15.90, 42.95), (15.20, 43.40), (14.40, 44.20),
    (13.95, 44.55), (13.70, 44.80), (13.45, 45.10),
]


def u_hrvatskoj(lat, lon) -> bool:
    if lat is None or lon is None:
        return False
    unutra, j = False, len(_HR_OBRIS) - 1
    for i, (xi, yi) in enumerate(_HR_OBRIS):
        xj, yj = _HR_OBRIS[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            unutra = not unutra
        j = i
    return unutra


def _dana_do(d: date | None, danas: date) -> int | None:
    return (d - danas).days if d else None


def crveno(r: RegistarVozila | None, lat, lon, danas: date) -> list[dict]:
    """Razlozi crvenog (prazno = nije crveno): [{vrsta: registracija|pregled, datum, dana}]."""
    if r is None:
        return []
    out = []
    dr = _dana_do(r.registracija_istek, danas)
    if dr is not None and dr <= CRVENO_DANA:
        out.append({"vrsta": "registracija", "datum": r.registracija_istek.isoformat(), "dana": dr})
    dp = _dana_do(r.periodicki_do, danas)
    if dp is not None and dp <= CRVENO_DANA and u_hrvatskoj(lat, lon):
        out.append({"vrsta": "pregled", "datum": r.periodicki_do.isoformat(), "dana": dp})
    return out


def _udalj_km(a: dict, b: dict) -> float:
    return flota.udaljenost_m(a["lat"], a["lon"], b["lat"], b["lon"]) / 1000.0


def kamo_ide(poz: dict, tura: dict | None, danas: date) -> dict | None:
    """Odredište tekuće ture — isto kao Flota: samo dok vozi (motor upaljen), tura ≤ 2,5 dana,
    a kamion još nije na istovaru (> 2 km). Bez cijene i kupca, samo mjesto."""
    if not tura or not poz or not poz.get("motor"):
        return None
    try:
        d = date.fromisoformat(str(tura.get("datum") or "")[:10])
    except ValueError:
        return None
    if (danas - d).days > 2:
        return None
    ist = tura["istovar"]
    if _udalj_km(poz, ist) < 2:
        return None
    return {"ime": ist["ime"], "lat": ist["lat"], "lon": ist["lon"]}


def _norm_gb(gb) -> str:
    g = str(gb or "").strip()
    return g.lstrip("0") or g


def _prikolice(db: Session) -> dict:
    """{kamion_gb: prikolica_gb} — zadnji događaj u dnevniku prikapčanja je „prikačeno"."""
    from .vozila import _trenutno
    out = {}
    for x in _trenutno(db, None):          # samo prikolice — vozač iz Flote ovdje ne treba
        if x.get("kamion_gb"):
            out[_norm_gb(x["kamion_gb"])] = x["prikolica_gb"]
    return out


def _otvoreno_po_gb(db: Session) -> dict:
    """{gb: {nalozi, zadaci, ceka_dio}} — samo brojevi za ikonu i popis."""
    out: dict = {}
    # selectinload: 3 upita umjesto jednog po nalogu/operaciji (prije stotine upita → RN je stajao)
    nalozi = (db.query(Nalog).filter(Nalog.status.in_(_AKTIVNI))
              .options(selectinload(Nalog.vozilo),
                       selectinload(Nalog.operacije).selectinload(Operacija.zadaci)).all())
    for n in nalozi:
        gb = _norm_gb(n.vozilo.gb if n.vozilo else "")
        if not gb:
            continue
        x = out.setdefault(gb, {"nalozi": 0, "zadaci": 0, "ceka_dio": 0})
        x["nalozi"] += 1
        for op in n.operacije:
            for z in op.zadaci:
                if not z.gotovo:
                    x["zadaci"] += 1
                    if z.razlog_prekida == "dijelovi":
                        x["ceka_dio"] += 1
    return out


@router.get("")
async def karta(_: Korisnik = Depends(radiona), db: Session = Depends(get_db)):
    """Sva vozila s pozicijom za kartu radione (bez novca).

    09.12.2026.: upiti na bazu idu u NIT — u async ruti su blokirali cijeli RN 5–30 s (karta se
    osvježava stalno), pa su padali i /health i svi pozivi iz Flota OS-a („RN nedostupan”)."""
    ture = await flota.tekuce_ture()
    ture = {_norm_gb(k): v for k, v in ture.items()}
    return await run_in_threadpool(_karta_sastavi, db, ture)


def _karta_sastavi(db: Session, ture: dict) -> dict:
    danas = date.today()
    poz = flota.zadnje_pozicije() or {}
    reg = {_norm_gb(r.gb): r for r in db.query(RegistarVozila).all()}
    prik = _prikolice(db)
    otv = _otvoreno_po_gb(db)
    vozila = []
    for gb_sirov, p in poz.items():
        gb = _norm_gb(gb_sirov)
        r = reg.get(gb)
        lat, lon = p.get("lat"), p.get("lon")
        vozila.append({
            "gb": gb,
            "reg": (r.registracija if r else None) or p.get("registracija"),
            "naziv": (r.vozilo or r.tip) if r else None,
            "kategorija": r.kategorija if r else None,
            "lat": lat, "lon": lon,
            "brzina": p.get("brzina"), "smjer": p.get("smjer"), "motor": bool(p.get("motor")),
            "vrijeme": p.get("vrijeme"),
            "vozac": flota.zadnji_vozac(gb),
            "prikolica": prik.get(gb),
            "crveno": crveno(r, lat, lon, danas),
            "kamo": kamo_ide(p, ture.get(gb), danas),
            "otvoreno": otv.get(gb),
        })
    vozila.sort(key=lambda v: (len(v["gb"]), v["gb"]))
    zast = any(p.get("zastarjelo") for p in poz.values())
    return {
        "vozila": vozila,
        "radiona": {"lat": settings.radiona_lat, "lon": settings.radiona_lon} if settings.radiona_lat else None,
        "gps": flota.gps_ucitan(), "zastarjelo": zast,
        "osvjezeno": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/vozilo/{gb}")
def vozilo(gb: str, _: Korisnik = Depends(radiona), db: Session = Depends(get_db)):
    """Prozorčić kamiona: što na njemu treba napraviti + rokovi + servis (bez novca)."""
    from .vozila import _servis_info
    g = _norm_gb(gb)
    if not g:
        raise HTTPException(status_code=404, detail="Vozilo ne postoji")
    danas = date.today()
    r = next((x for x in db.query(RegistarVozila).all() if _norm_gb(x.gb) == g), None)
    poz = (flota.zadnje_pozicije() or {}).get(gb) or (flota.zadnje_pozicije() or {}).get(g) or {}
    nalozi = []
    vozila_ids = [v.id for v in db.query(Vozilo).all() if _norm_gb(v.gb) == g]
    if vozila_ids:
        for n in (db.query(Nalog).filter(Nalog.vozilo_id.in_(vozila_ids), Nalog.status.in_(_AKTIVNI))
                  .order_by(Nalog.id.desc()).all()):
            zadaci = []
            for op in n.operacije:
                for z in op.zadaci:
                    if z.gotovo:
                        continue
                    zadaci.append({
                        "id": z.id, "kategorija": op.kategorija, "opis": z.opis,
                        "ceka_dio": z.razlog_prekida == "dijelovi",
                        "u_radu": z.zapoceto is not None,
                        "radnici": [k.ime for k in z.radnici],
                    })
            nalozi.append({"id": n.id, "broj": n.broj, "status": n.status.value, "naslov": n.naslov,
                           "zadaci": zadaci})
    dijelovi = [
        {"id": d.id, "naziv": d.naziv or d.kataloski or "", "kolicina": d.kolicina, "jmj": d.jmj,
         "status": d.status, "nalog_id": d.nalog_id}
        for d in db.query(NarudzbaDio).filter(NarudzbaDio.status.notin_(("stiglo", "za_izdati", "izdano"))).all()
        if _norm_gb(d.vozilo_gb) == g
    ]
    servis = _servis_info(r, danas) if r is not None and r.kategorija == "kamion" else None
    return {
        "gb": g,
        "reg": (r.registracija if r else None) or poz.get("registracija"),
        "naziv": (r.vozilo or r.tip) if r else None,
        "vozac": flota.zadnji_vozac(g),
        "prikolica": _prikolice(db).get(g),
        "udaljenost_m": flota.udaljenost_od_radione(g),
        "mjesto": flota.mjesto_vozila(g),
        "registracija_istek": r.registracija_istek.isoformat() if r and r.registracija_istek else None,
        "periodicki_do": r.periodicki_do.isoformat() if r and r.periodicki_do else None,
        "crveno": crveno(r, poz.get("lat"), poz.get("lon"), danas),
        "nalozi": nalozi,
        "dijelovi": dijelovi,
        "servis": servis,
    }


# ---------------------------------------------------------------- 🗺 Google podloga (#606 / #704)
# Isto kao Flota OS (/api/karta/google-sesija): server napravi sesiju pločica, preglednik vuče
# https://tile.googleapis.com/v1/2dtiles/{z}/{x}/{y}?session=…&key=… i svakih 20 s javi koliko je
# pločica povukao. Iznad mjesečnog praga sesija se više ne daje → karta ostaje na besplatnoj Esri.
_google_sesija: dict = {}


def _kljuc_potrosnje(ym: str | None = None) -> str:
    return "google_plocice_" + (ym or date.today().strftime("%Y-%m"))


def google_potroseno(db: Session, ym: str | None = None) -> int:
    p = db.get(Postavka, _kljuc_potrosnje(ym))
    try:
        return int(p.vrijednost) if p and p.vrijednost else 0
    except ValueError:
        return 0


def google_dodaj(db: Session, n: int) -> int:
    k = _kljuc_potrosnje()
    p = db.get(Postavka, k)
    if p is None:
        p = Postavka(kljuc=k, vrijednost="0")
        db.add(p)
    try:
        staro = int(p.vrijednost or 0)
    except ValueError:
        staro = 0
    p.vrijednost = str(staro + n)
    db.commit()
    return staro + n


class GooglePotrosnja(BaseModel):
    n: int = 0


@router.get("/google-sesija")
async def google_sesija(_: Korisnik = Depends(radiona), db: Session = Depends(get_db)):
    """{kljuc, session, iskoristeno, prag} ili {greska: nekonfigurirano|kvota|kljuc|google|veza}."""
    kljuc = settings.google_maps_kljuc
    if not kljuc:
        return {"greska": "nekonfigurirano"}
    prag = settings.google_plocice_prag
    potroseno = await run_in_threadpool(google_potroseno, db)
    stanje = {"iskoristeno": potroseno, "prag": prag}
    if potroseno >= prag:
        return {"greska": "kvota", **stanje}
    sad = time.time()
    s = _google_sesija.get("roadmap")
    if s and s["istek"] - sad > 86400:
        return {"kljuc": kljuc, "session": s["session"], **stanje}
    tijelo = {"mapType": "roadmap", "language": "hr-HR", "region": "HR", "scale": "scaleFactor1x", "highDpi": True}
    # Ključ je u Google Cloudu ograničen na adrese portala; ovaj poziv ide sa SERVERA pa Referer šaljemo sami.
    referer = (settings.javni_url or "https://bravel-radni-nalozi.fly.dev").rstrip("/") + "/"
    try:
        async with httpx.AsyncClient(timeout=15) as klijent:
            r = await klijent.post(f"https://tile.googleapis.com/v1/createSession?key={kljuc}",
                                   json=tijelo, headers={"Referer": referer})
        if r.status_code != 200:
            print(f"[GOOGLE] createSession {r.status_code}", flush=True)
            return {"greska": "kljuc" if r.status_code in (400, 401, 403) else "google", **stanje}
        d = r.json()
        _google_sesija["roadmap"] = {"session": d["session"], "istek": float(d.get("expiry") or sad + 86400 * 13)}
        return {"kljuc": kljuc, "session": d["session"], **stanje}
    except Exception as e:  # noqa: BLE001
        print(f"[GOOGLE] createSession greška: {type(e).__name__}", flush=True)
        return {"greska": "veza", **stanje}


@router.post("/google-potrosnja")
async def google_potrosnja(z: GooglePotrosnja, _: Korisnik = Depends(radiona), db: Session = Depends(get_db)):
    """Preglednik javlja koliko je Google pločica povukao od zadnje dojave (najviše 5000 odjednom)."""
    n = max(0, min(int(z.n or 0), 5000))
    potroseno = await run_in_threadpool(google_dodaj, db, n) if n else await run_in_threadpool(google_potroseno, db)
    return {"iskoristeno": potroseno, "prag": settings.google_plocice_prag,
            "preostalo": max(0, settings.google_plocice_prag - potroseno)}
