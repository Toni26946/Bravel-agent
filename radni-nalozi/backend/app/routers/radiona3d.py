"""3D radiona s kamerama — prikaz u portalu, i na mobitelu (Toni 07.12.2026.).

Računalo u uredu (projekt radiona-vizualizacija, `kamere/uzivo.py`) ŠALJE ovamo stanje mjesta,
GB-ove i sličice kamera; ovdje se čuva samo ZADNJE stanje. Kad je to računalo ugašeno, portal
pokazuje zadnje poznato stanje s vremenom. Živi video kamera NE ide van (kamere nemaju lozinku).

- slanje (POST/PUT): samo s ključem `X-Radiona-Kljuc` (isti kao GET /plan/radiona; ovdje je samo sažetak)
- gledanje (GET): samo prijavljeni vlasnik / voditelj / poslovođa (`smije_gledati`)
- stranica (HTML) dolazi iz repoa (kroz PR), NE šalje se ključem — tuđi HTML s ključem bi se
  inače izvršavao s prijavom korisnika portala. Ključem se šalju samo podaci (JSON, JPEG, modeli).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from ..auth import je_vlasnik, trenutni_korisnik
from ..config import settings
from ..database import get_db
from ..models import Korisnik, RegistarVozila, Uloga
from .plan import _radiona_kljuc_ok

router = APIRouter(prefix="/radiona3d", tags=["radiona3d"])

MODUL = "/radiona-3d"


def smije_gledati(k: Korisnik) -> bool:
    """Vlasnik uvijek; voditelj/poslovođa po zadanom, a onaj kojem je vlasnik složio vlastiti
    popis kartica (Moduli) samo ako mu je dodijelio i ovu — slike kamera ne idu svakome."""
    if je_vlasnik(k):
        return True
    if k.uloga not in (Uloga.voditelj, Uloga.poslovodja):
        return False
    mod = k.moduli
    return not isinstance(mod, (list, tuple)) or MODUL in mod


def gleda(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
    if not smije_gledati(korisnik):
        raise HTTPException(status_code=403, detail="Nemate pristup 3D radioni")
    return korisnik

STRANICA = Path(__file__).resolve().parents[1] / "data" / "radiona3d.html"
MAX_STANJE = 400_000          # JSON stanja je ~15 KB
MAX_SLIKA = 400_000           # sličica kamere (podstream) je 15–60 KB
MAX_DATOTEKA = 12_000_000     # dijelovi skena dvorišta su po 9 MB
# Modeli koje 3D stranica učitava (podaci, ne kod) — šalje ih računalo u uredu jednom, ključem.
DATOTEKE = {"tegljac_eu.glb.txt", "okolica_1.wasm", "okolica_2.wasm", "okolica_3.wasm"}
_KAM = re.compile(r"^CH\d{2}$")


def _mapa() -> Path:
    """Uz bazu na trajnom volumenu, ali IZVAN /uploads (ta mapa se poslužuje javno)."""
    m = Path(settings.upload_dir).resolve().parent / "radiona3d"
    m.mkdir(parents=True, exist_ok=True)
    return m


def _kljuc(x_radiona_kljuc: str | None = Header(default=None)) -> None:
    if not _radiona_kljuc_ok(x_radiona_kljuc):
        raise HTTPException(status_code=401, detail="Nevažeći ključ")


async def _tijelo(request: Request, najvise: int) -> bytes:
    try:
        najavljeno = int(request.headers.get("content-length") or 0)
    except ValueError:
        najavljeno = 0
    if najavljeno > najvise:
        raise HTTPException(status_code=413, detail="Preveliko")
    komadi, ukupno = [], 0
    async for k in request.stream():
        ukupno += len(k)
        if ukupno > najvise:
            raise HTTPException(status_code=413, detail="Preveliko")
        komadi.append(k)
    return b"".join(komadi)


def _zapisi(put: Path, podaci: bytes) -> None:
    """Prvo u privremenu datoteku pa zamjena — čitatelj nikad ne vidi napola zapisano."""
    tmp = put.with_name(put.name + ".tmp")
    tmp.write_bytes(podaci)
    os.replace(tmp, put)


# --- slanje s računala u uredu (ključ) ---------------------------------------
@router.post("/stanje")
async def primi_stanje(request: Request, _: None = Depends(_kljuc)):
    """Zadnje stanje: {"kamere": {...}, "zauzetost": {...}, "pogledi": {...}}."""
    sirovo = await _tijelo(request, MAX_STANJE)
    try:
        d = json.loads(sirovo)
    except ValueError:
        raise HTTPException(status_code=400, detail="Nije JSON")
    if not isinstance(d, dict):
        raise HTTPException(status_code=400, detail="Očekujem objekt")
    cisto = {k: d[k] for k in ("kamere", "zauzetost", "pogledi") if isinstance(d.get(k), dict)}
    cisto["primljeno"] = time.time()
    _zapisi(_mapa() / "stanje.json", json.dumps(cisto, ensure_ascii=False).encode("utf-8"))
    return {"ok": True}


@router.post("/slika/{kam}")
async def primi_sliku(kam: str, request: Request, _: None = Depends(_kljuc)):
    """Sličica jedne kamere (JPEG) — čuva se samo zadnja."""
    if not _KAM.match(kam):
        raise HTTPException(status_code=400, detail="Nepoznata kamera")
    slika = await _tijelo(request, MAX_SLIKA)
    if slika[:2] != b"\xff\xd8":
        raise HTTPException(status_code=400, detail="Nije JPEG")
    _zapisi(_mapa() / f"{kam}.jpg", slika)
    return {"ok": True}


@router.put("/datoteka/{ime}")
async def primi_datoteku(ime: str, request: Request, _: None = Depends(_kljuc)):
    """Model za 3D stranicu (tegljač, sken dvorišta) — samo imena s popisa."""
    if ime not in DATOTEKE:
        raise HTTPException(status_code=400, detail="Nepoznata datoteka")
    podaci = await _tijelo(request, MAX_DATOTEKA)
    if not podaci:
        raise HTTPException(status_code=400, detail="Prazno")
    _zapisi(_mapa() / ime, podaci)
    return {"ok": True, "velicina": len(podaci)}


# --- gledanje u portalu (prijava) ---------------------------------------------
@router.get("/stanje")
def stanje(_: Korisnik = Depends(gleda), db: Session = Depends(get_db)):
    """Zadnje primljeno stanje + koliko je staro (računalo u uredu šalje svakih ~20 s)."""
    if settings.demo:   # demo nema kamere: vozila s demo naloga u radu stoje na mjestima u hali
        from ..demo import radiona3d_uzivo
        return radiona3d_uzivo(db, _plan_iz_kesa(db))
    m = _mapa()
    try:
        d = json.loads((m / "stanje.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    primljeno = d.get("primljeno")
    slike = {}
    for p in m.glob("CH*.jpg"):
        if _KAM.match(p.stem):
            slike[p.stem] = {"t": int(p.stat().st_mtime * 1000)}
    return {
        "primljeno": int(primljeno * 1000) if primljeno else None,
        "starost_s": round(time.time() - primljeno, 1) if primljeno else None,
        "kamere": d.get("kamere") or {},
        "zauzetost": d.get("zauzetost"),
        "pogledi": d.get("pogledi") or {},
        "slike": slike,
        "datoteke": sorted(i for i in DATOTEKE if (m / i).is_file()),
    }


# --- kad kamere ne rade: vozila po planu i GPS-u (Toni 08.12.2026.) -----------
# Laptop u radioni ugašen ili računalo u uredu ne šalje → 3D se ne smije crtati prazan. Stranica tada
# pita ovo: vozila na kojima se po planu upravo radi + vozila s otvorenim nalogom koja GPS vidi kod
# radione. SAMO ČITANJE, i ne tvrdi se na kojem je mjestu u hali koje vozilo (to znaju samo kamere).
BLIZU_M = 200          # „kod radione" po GPS-u
DALEKO_M = 1000        # mjerač teče, a GPS vidi vozilo dalje od ovoga → nije u radioni
PLAN_KES_S = 30        # stranica pita svakih ~30 s po gledatelju; plan se slaže najviše jednom u toliko
_plan_kes: dict = {"t": 0.0, "vozila": None}


def _vozila_po_planu(db: Session, svi: bool = False) -> list[dict]:
    """`svi` = sva vozila s otvorenim nalogom, i ona koja nisu kod radione (demo: razina „Dvorište")."""
    from .plan import plan as plan_sve
    po_gb: dict[str, dict] = {}
    for n in plan_sve(None, db)["nalozi"]:
        gb = (n.get("gb") or "").strip()
        if not gb:
            continue
        radu = any(o.get("status") == "radu" for o in n["ops"])
        prik = n.get("prik") or None            # priključno vozilo: gdje je kamion koji ga vuče
        u = n.get("udaljenostM")
        if u is None and prik:
            u = prik.get("udaljenostM")
        v = po_gb.get(gb)
        if v is None:
            v = po_gb[gb] = {"gb": gb, "vozilo": n.get("vozNaziv") or n.get("vozilo") or "", "reg": n.get("reg") or "",
                             "udaljenostM": u, "radu": False, "rucno": False, "tip": "", "kategorija": "", "nalog": None}
        v["rucno"] = v["rucno"] or bool(n.get("uRadioniRucno"))
        if v["nalog"] is None or (radu and not v["radu"]):   # jedan GB može imati više naloga → onaj na kojem se radi
            v["nalog"] = {"id": n["id"], "gb": gb, "vozilo": v["vozilo"], "reg": v["reg"], "rang": n["rang"],
                          "hitno": n["hitno"], "cekaDijelove": n["cekaDijelove"],
                          "ops": [{"naziv": o["naziv"], "kat": o["kat"], "status": o["status"],
                                   "mehanicari": [m["ime"] for m in o["mehovi"]]} for o in n["ops"]]}
        v["radu"] = v["radu"] or radu

    def _tu(v: dict) -> bool:
        u = v["udaljenostM"]
        if v["rucno"]:                           # ručno označeno „u radioni" (GPS griješi)
            return True
        if u is not None and u > DALEKO_M:
            return False
        return v["radu"] or (u is not None and u <= BLIZU_M)

    tu = [v for v in po_gb.values() if svi or _tu(v)]
    if tu:   # vrsta vozila iz registra (dizalica / tegljač / šlepa / prikolica) — da 3D nacrta pravi oblik
        kljucevi = {v["gb"] for v in tu} | {v["gb"].lstrip("0") or v["gb"] for v in tu}
        reg = {}
        for rv in db.query(RegistarVozila).filter(RegistarVozila.gb.in_(kljucevi)).all():
            reg[rv.gb] = rv
            reg.setdefault(rv.gb.lstrip("0") or rv.gb, rv)
        for v in tu:
            rv = reg.get(v["gb"]) or reg.get(v["gb"].lstrip("0") or v["gb"])
            if rv is not None:
                v["tip"] = f"{rv.vrsta or ''} {rv.tip or ''}".strip()
                v["kategorija"] = rv.kategorija or ""
    tu.sort(key=lambda v: (not v["radu"], v["udaljenostM"] if v["udaljenostM"] is not None else 10 ** 9, v["gb"]))
    return tu


def _plan_iz_kesa(db: Session) -> list[dict]:
    sad = time.time()
    if _plan_kes["vozila"] is None or sad - _plan_kes["t"] > PLAN_KES_S:
        _plan_kes["vozila"], _plan_kes["t"] = _vozila_po_planu(db), sad
    return _plan_kes["vozila"]


@router.get("/plan")
def po_planu(_: Korisnik = Depends(gleda), db: Session = Depends(get_db)):
    """Vozila za prikaz „po planu, bez kamere": u radu po planu ili do 200 m od radione po GPS-u."""
    vozila = _plan_iz_kesa(db)
    return {"vrijeme": int(_plan_kes["t"] * 1000), "granicaM": BLIZU_M, "vozila": vozila}


@router.get("/slika/{kam}")
def slika(kam: str, _: Korisnik = Depends(gleda)):
    if not _KAM.match(kam):
        raise HTTPException(status_code=404, detail="Nema slike")
    p = _mapa() / f"{kam}.jpg"
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Nema slike")
    return Response(content=p.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/datoteka/{ime}")
def datoteka(ime: str, _: Korisnik = Depends(gleda)):
    if ime not in DATOTEKE:
        raise HTTPException(status_code=404, detail="Nema datoteke")
    p = _mapa() / ime
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Nema datoteke")
    # veliki i rijetko se mijenjaju → preglednik ih smije čuvati (samo taj korisnik), uz provjeru ETag-a
    return FileResponse(p, media_type="application/octet-stream",
                        headers={"Cache-Control": "private, max-age=86400"})


@router.get("/stranica")
def stranica(_: Korisnik = Depends(gleda)):
    """3D stranica (HTML iz repoa). Portal je stavi u okvir; podatke dohvaća s /api/radiona3d uz prijavu."""
    if not STRANICA.is_file():
        raise HTTPException(status_code=404, detail="3D stranica nije objavljena")
    html = STRANICA.read_text(encoding="utf-8")
    demo_js = demo_css = ""
    if settings.demo:
        # DEMO (prodaja; Toni 16.12.2026.: 3D se vidi i u demu): ista hala, ali općenita vozila sa sandukom,
        # bez loga i naziva firme, bez opreme za posebni teret — vidi demo.radiona3d().
        from ..demo import radiona3d as _demo_stranica
        html = _demo_stranica(html)
        demo_js = "window.RN_DEMO=true;"
        # demo nema slika kamera ni snimke dvorišta: te kartice i gumbi se ne prikazuju
        demo_css = "#tg-kam,#tg-okolica,section.card:has(#kgrid){display:none!important}"
    glava = ('<!doctype html><meta charset="utf-8">'
             '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
             '<style>body{margin:0}' + demo_css + '</style><script>window.RN_BAZA="/api/radiona3d";' + demo_js + '</script>')
    return Response(content=glava + html, media_type="text/html", headers={"Cache-Control": "no-store"})
