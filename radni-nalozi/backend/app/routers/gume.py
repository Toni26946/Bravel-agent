"""🛞 Evidencija guma (Toni 08.12.2026., traži tata Veljko — stiglo puno guma).

Florijan (vulkanizer) zaprima i montira gume: svaka guma = jedan zapis s brojem s bočnice,
dimenzijom, markom, šarom, nova/protektirana, dobavljačem, cijenom i primkom. Gdje je sada:
skladište / vozilo (GB + pozicija na shemi osovina) / protektiranje / otpis. Svaka promjena
ide u povijest (km vozila iz registra, dubina šare, tko). Vozilo se veže SAMO po GB-u.
Mehaničarska stranica se ne dira — ovo je zaseban ekran (Vozila → Gume, modul /gume).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import michelin
from ..auth import trenutni_korisnik
from ..database import get_db
from ..models import Guma, GumaDogadaj, GumeShema, Korisnik, Primka, RegistarVozila, Uloga
from ..storage import spremi_sliku

router = APIRouter(prefix="/gume", tags=["gume"])

STATUSI = ("skladiste", "vozilo", "protektiranje", "otpis")

# Zadani raspored osovina po vrsti vozila (S = jednostruka guma, T = udvojene). Po vozilu se
# može promijeniti (GumeShema) — npr. dizalica s 2 ili 3 osovine.
ZADANE_SHEME = {
    "TEGLJAČ": "S,T",
    "DIZALICA": "S,T,T",
    "ŠLEPA": "S,S,S",
    "PRIKOLICA": "S,S",
    "AUTO": "S,S",
}


def _ovlast(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
    """Voditelj/poslovođa, ili korisnik kojem je dodijeljen modul /gume (npr. Florijan)."""
    if korisnik.uloga in (Uloga.voditelj, Uloga.poslovodja):
        return korisnik
    if "/gume" in (korisnik.moduli or []):
        return korisnik
    raise HTTPException(status_code=403, detail="Nemate pristup evidenciji guma")


def _autor(k: Korisnik) -> str:
    return (k.ime or k.korisnicko_ime or "").strip()[:120]


def _txt(v, n: int) -> str | None:
    s = str(v or "").strip()
    return s[:n] or None


def _norm_broj(v) -> str:
    return " ".join(str(v or "").upper().split())[:60]


# ── sheme osovina ──────────────────────────────────────────────────────────────

def _osovine(s: str | None) -> list[str]:
    out = [x.strip().upper() for x in str(s or "").split(",") if x.strip()]
    return [x if x in ("S", "T") else "S" for x in out][:8]


def pozicije(osovine: list[str], rezerve: int) -> list[str]:
    """Kodovi pozicija: 1L/1D (jednostruka), 2LV/2LU/2DU/2DV (udvojene: vanjska/unutarnja), R1…"""
    out: list[str] = []
    for i, o in enumerate(osovine, 1):
        out += [f"{i}L", f"{i}D"] if o == "S" else [f"{i}LV", f"{i}LU", f"{i}DU", f"{i}DV"]
    out += [f"R{i}" for i in range(1, max(0, min(rezerve, 4)) + 1)]
    return out


def _registar(db: Session, gb: str) -> RegistarVozila | None:
    g = michelin.norm_gb(gb)
    r = db.get(RegistarVozila, g)
    if r is None and g.isdigit():   # „45" i „045" su isto vozilo
        r = (db.query(RegistarVozila)
             .filter(func.ltrim(RegistarVozila.gb, "0") == g).first())
    return r


def shema_vozila(db: Session, gb: str) -> dict:
    r = _registar(db, gb)
    gb_n = r.gb if r else michelin.norm_gb(gb)
    vlastita = db.get(GumeShema, gb_n)
    vrsta = ((r.vrsta or r.tip or "") if r else "").upper()
    if vlastita:
        osovine, rezerve, zadana = _osovine(vlastita.osovine), vlastita.rezerve, False
    else:
        osovine, rezerve, zadana = _osovine(ZADANE_SHEME.get(vrsta, "S,T")), 1, True
    return {"gb": gb_n, "vrsta": vrsta or None, "osovine": osovine, "rezerve": rezerve,
            "zadana": zadana, "pozicije": pozicije(osovine, rezerve), "postoji": r is not None,
            "vozilo": r.vozilo if r else None, "reg": r.registracija if r else None,
            "km": r.km_trenutni if r else None}


# ── izlaz ──────────────────────────────────────────────────────────────────────

def _out(g: Guma) -> dict:
    return {"id": g.id, "broj": g.broj, "dot": g.dot, "dimenzija": g.dimenzija, "marka": g.marka,
            "model": g.model, "protektirana": bool(g.protektirana),
            "protektirana_puta": g.protektirana_puta or 0, "dobavljac": g.dobavljac,
            "cijena": g.cijena, "datum_primke": g.datum_primke.isoformat() if g.datum_primke else None,
            "primka_id": g.primka_id, "status": g.status, "gb": g.gb, "pozicija": g.pozicija,
            "otpis_razlog": g.otpis_razlog, "dubina_mm": g.dubina_mm, "napomena": g.napomena,
            "foto": g.foto, "kreiran": g.kreiran.isoformat() if g.kreiran else None}


def _dog_out(d: GumaDogadaj) -> dict:
    return {"id": d.id, "vrsta": d.vrsta, "gb": d.gb, "pozicija": d.pozicija, "km": d.km,
            "dubina_mm": d.dubina_mm, "napomena": d.napomena, "autor": d.autor,
            "kreiran": d.kreiran.isoformat() if d.kreiran else None}


def _dogadaj(db: Session, g: Guma, vrsta: str, k: Korisnik, **kw) -> None:
    db.add(GumaDogadaj(guma_id=g.id, vrsta=vrsta, autor=_autor(k), **kw))


# ── unos ───────────────────────────────────────────────────────────────────────

class GumaIn(BaseModel):
    broj: str
    dot: str | None = None
    dimenzija: str | None = None
    marka: str | None = None
    model: str | None = None
    protektirana: bool = False
    protektirana_puta: int = 0
    dobavljac: str | None = None
    cijena: float | None = None
    datum_primke: date | None = None
    primka_id: int | None = None
    napomena: str | None = None
    foto: str | None = None
    dubina_mm: float | None = None
    # odmah montiraj (neobavezno)
    gb: str | None = None
    pozicija: str | None = None


class UnosIn(BaseModel):
    gume: list[GumaIn]


def _popuni(g: Guma, p: GumaIn, db: Session) -> None:
    g.dot = _txt(p.dot, 40)
    g.dimenzija = _txt(p.dimenzija, 40)
    g.marka = _txt(p.marka, 60)
    g.model = _txt(p.model, 80)
    g.protektirana = bool(p.protektirana)
    g.protektirana_puta = max(0, int(p.protektirana_puta or 0)) if p.protektirana else 0
    if g.protektirana and not g.protektirana_puta:
        g.protektirana_puta = 1
    g.dobavljac = _txt(p.dobavljac, 120)
    g.cijena = p.cijena if (p.cijena is None or p.cijena >= 0) else None
    g.datum_primke = p.datum_primke
    g.napomena = _txt(p.napomena, 300)
    if p.foto:
        g.foto = _txt(p.foto, 300)
    if p.dubina_mm is not None:
        g.dubina_mm = p.dubina_mm
    g.primka_id = None
    if p.primka_id:
        pr = db.get(Primka, p.primka_id)
        if pr is None:
            raise HTTPException(status_code=400, detail=f"Primka ne postoji: #{p.primka_id}")
        g.primka_id = pr.id
        g.dobavljac = g.dobavljac or _txt(pr.dobavljac, 120)
        if not g.datum_primke and pr.datum:
            g.datum_primke = pr.datum if isinstance(pr.datum, date) else None


@router.post("", status_code=201)
def unos(p: UnosIn, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    """Jedna ili više guma odjednom (masovni unos). Sve ili ništa: ako je ijedan broj
    prazan ili već postoji, ništa se ne sprema i javlja se koji."""
    if not p.gume:
        raise HTTPException(status_code=400, detail="Nema guma za spremiti.")
    brojevi = [_norm_broj(x.broj) for x in p.gume]
    if any(not b for b in brojevi):
        raise HTTPException(status_code=400, detail="Svaka guma mora imati broj (s bočnice).")
    dupli = sorted({b for b in brojevi if brojevi.count(b) > 1})
    if dupli:
        raise HTTPException(status_code=400, detail=f"Isti broj gume upisan dvaput: {', '.join(dupli)}")
    postoje = [b for (b,) in db.query(Guma.broj).filter(Guma.broj.in_(brojevi)).all()]
    if postoje:
        raise HTTPException(status_code=400, detail=f"Guma s tim brojem već postoji: {', '.join(sorted(postoje))}")
    nove: list[Guma] = []
    for b, x in zip(brojevi, p.gume):
        g = Guma(broj=b, status="skladiste", kreirao_id=k.id)
        _popuni(g, x, db)
        db.add(g)
        db.flush()
        _dogadaj(db, g, "unos", k, dubina_mm=g.dubina_mm, napomena=g.napomena)
        if x.gb and x.pozicija:
            _montiraj(db, g, x.gb, x.pozicija, None, None, k)
        nove.append(g)
    db.commit()
    return [_out(g) for g in nove]


@router.put("/{guma_id}")
def uredi(guma_id: int, p: GumaIn, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    g = _guma(db, guma_id)
    b = _norm_broj(p.broj)
    if not b:
        raise HTTPException(status_code=400, detail="Svaka guma mora imati broj (s bočnice).")
    if b != g.broj and db.query(Guma.id).filter(Guma.broj == b).first():
        raise HTTPException(status_code=400, detail=f"Guma s tim brojem već postoji: {b}")
    g.broj = b
    _popuni(g, p, db)
    _dogadaj(db, g, "ispravak", k)
    db.commit()
    return _out(g)


@router.delete("/{guma_id}")
def obrisi(guma_id: int, _: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    """Brisanje krivo upisane gume (s cijelom poviješću). Stvarno skinuta guma ide u otpis."""
    g = _guma(db, guma_id)
    db.query(GumaDogadaj).filter(GumaDogadaj.guma_id == g.id).delete()
    db.delete(g)
    db.commit()
    return {"ok": True}


def _guma(db: Session, guma_id: int) -> Guma:
    g = db.get(Guma, guma_id)
    if g is None:
        raise HTTPException(status_code=404, detail="Guma ne postoji.")
    return g


# ── popis ──────────────────────────────────────────────────────────────────────

@router.get("")
def popis(q: str | None = None, status: str | None = None, gb: str | None = None,
          _: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    upit = db.query(Guma)
    if status in STATUSI:
        upit = upit.filter(Guma.status == status)
    if gb:
        upit = upit.filter(Guma.gb == michelin.norm_gb(gb))
    if q and q.strip():
        t = f"%{q.strip().upper()}%"
        upit = upit.filter(or_(func.upper(Guma.broj).like(t), func.upper(Guma.dimenzija).like(t),
                               func.upper(Guma.marka).like(t), func.upper(Guma.model).like(t),
                               func.upper(Guma.dot).like(t), func.upper(Guma.gb).like(t),
                               func.upper(Guma.dobavljac).like(t)))
    gume = upit.order_by(Guma.kreiran.desc(), Guma.id.desc()).limit(2000).all()
    brojilo = dict(db.query(Guma.status, func.count(Guma.id)).group_by(Guma.status).all())
    return {"gume": [_out(g) for g in gume], "brojilo": {s: brojilo.get(s, 0) for s in STATUSI}}


@router.get("/stavka/{guma_id}")
def detalj(guma_id: int, _: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    g = _guma(db, guma_id)
    dog = (db.query(GumaDogadaj).filter(GumaDogadaj.guma_id == g.id)
           .order_by(GumaDogadaj.kreiran.desc(), GumaDogadaj.id.desc()).all())
    return {**_out(g), "povijest": [_dog_out(d) for d in dog]}


# ── vozilo: shema s trenutnim gumama ──────────────────────────────────────────

@router.get("/vozilo/{gb}")
def vozilo(gb: str, _: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    s = shema_vozila(db, gb)
    na = db.query(Guma).filter(Guma.status == "vozilo", Guma.gb == s["gb"]).all()
    po_poz = {g.pozicija: _out(g) for g in na}
    s["gume"] = po_poz
    # guma na poziciji koje više nema u shemi (npr. shema promijenjena) — da se ne izgubi
    s["izvan_sheme"] = [x for p, x in po_poz.items() if p not in s["pozicije"]]
    s["michelin"] = michelin.za_gb(michelin.mapa(db), s["gb"])
    return s


class ShemaIn(BaseModel):
    osovine: str
    rezerve: int = 1


@router.put("/vozilo/{gb}/shema")
def postavi_shemu(gb: str, p: ShemaIn, _: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    osovine = _osovine(p.osovine)
    if not osovine:
        raise HTTPException(status_code=400, detail="Shema mora imati barem jednu osovinu.")
    s = shema_vozila(db, gb)
    z = db.get(GumeShema, s["gb"])
    if z is None:
        z = GumeShema(gb=s["gb"], osovine=",".join(osovine))
        db.add(z)
    z.osovine = ",".join(osovine)
    z.rezerve = max(0, min(int(p.rezerve or 0), 4))
    db.commit()
    return shema_vozila(db, gb)


# ── kretanje gume ──────────────────────────────────────────────────────────────

def _montiraj(db: Session, g: Guma, gb: str, pozicija: str, km: int | None, dubina: float | None,
              k: Korisnik) -> Guma | None:
    s = shema_vozila(db, gb)
    if not s["postoji"]:
        raise HTTPException(status_code=400, detail=f"Vozilo nije u popisu vozila: GB {michelin.norm_gb(gb)}")
    poz = str(pozicija or "").strip().upper()
    if poz not in s["pozicije"]:
        raise HTTPException(status_code=400, detail=f"Pozicija ne postoji na shemi tog vozila: {poz or '—'}")
    if g.status == "otpis":
        raise HTTPException(status_code=400, detail="Otpisana guma se ne može montirati.")
    km = km if km is not None else s["km"]
    if g.status == "vozilo" and g.gb and (g.gb != s["gb"] or g.pozicija != poz):
        _dogadaj(db, g, "demontaza", k, gb=g.gb, pozicija=g.pozicija, km=km if g.gb == s["gb"] else None)
    # Na poziciji već stoji druga guma → ona ide u skladište (zapisano u njenoj povijesti).
    stara = (db.query(Guma).filter(Guma.status == "vozilo", Guma.gb == s["gb"],
                                   Guma.pozicija == poz, Guma.id != g.id).first())
    if stara is not None:
        _dogadaj(db, stara, "demontaza", k, gb=stara.gb, pozicija=stara.pozicija, km=km,
                 napomena="zamijenjena gumom " + g.broj)
        stara.status, stara.gb, stara.pozicija = "skladiste", None, None
    g.status, g.gb, g.pozicija, g.otpis_razlog = "vozilo", s["gb"], poz, None
    if dubina is not None:
        g.dubina_mm = dubina
    _dogadaj(db, g, "montaza", k, gb=s["gb"], pozicija=poz, km=km, dubina_mm=dubina)
    return stara


class MontirajIn(BaseModel):
    gb: str
    pozicija: str
    km: int | None = None
    dubina_mm: float | None = None


@router.post("/{guma_id}/montiraj")
def montiraj(guma_id: int, p: MontirajIn, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    g = _guma(db, guma_id)
    stara = _montiraj(db, g, p.gb, p.pozicija, p.km, p.dubina_mm, k)
    db.commit()
    return {"guma": _out(g), "skinuta": _out(stara) if stara else None}


class SkiniIn(BaseModel):
    kamo: str = "skladiste"   # skladiste | protektiranje | otpis
    razlog: str | None = None
    km: int | None = None
    dubina_mm: float | None = None


@router.post("/{guma_id}/skini")
def skini(guma_id: int, p: SkiniIn, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    """Skini s vozila ili premjesti: u skladište, na protektiranje ili u otpis (s razlogom)."""
    g = _guma(db, guma_id)
    if p.kamo not in ("skladiste", "protektiranje", "otpis"):
        raise HTTPException(status_code=400, detail="Nepoznato odredište gume.")
    if p.kamo == "otpis" and not (p.razlog or "").strip():
        raise HTTPException(status_code=400, detail="Upiši razlog otpisa.")
    if p.dubina_mm is not None:
        g.dubina_mm = p.dubina_mm
    if g.status == "vozilo" and g.gb:
        km = p.km if p.km is not None else (shema_vozila(db, g.gb)["km"])
        _dogadaj(db, g, "demontaza", k, gb=g.gb, pozicija=g.pozicija, km=km, dubina_mm=p.dubina_mm)
    if p.kamo == "skladiste" and g.status == "protektiranje":
        # vraćena s protektiranja → protektirana još jedan put
        g.protektirana = True
        g.protektirana_puta = (g.protektirana_puta or 0) + 1
    if p.kamo != "skladiste" or g.status != "vozilo":
        _dogadaj(db, g, p.kamo, k, dubina_mm=p.dubina_mm, napomena=_txt(p.razlog, 300))
    g.status, g.gb, g.pozicija = p.kamo, None, None
    g.otpis_razlog = _txt(p.razlog, 200) if p.kamo == "otpis" else None
    db.commit()
    return _out(g)


class MjerenjeIn(BaseModel):
    dubina_mm: float
    km: int | None = None
    napomena: str | None = None


@router.post("/{guma_id}/mjerenje")
def mjerenje(guma_id: int, p: MjerenjeIn, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    g = _guma(db, guma_id)
    if p.dubina_mm < 0 or p.dubina_mm > 40:
        raise HTTPException(status_code=400, detail="Dubina šare mora biti između 0 i 40 mm.")
    km = p.km if p.km is not None else (shema_vozila(db, g.gb)["km"] if g.gb else None)
    g.dubina_mm = p.dubina_mm
    _dogadaj(db, g, "mjerenje", k, gb=g.gb, pozicija=g.pozicija, km=km, dubina_mm=p.dubina_mm,
             napomena=_txt(p.napomena, 300))
    db.commit()
    return _out(g)


# ── slika bočnice → AI ─────────────────────────────────────────────────────────

@router.post("/foto")
def foto(slika: UploadFile = File(...), _: Korisnik = Depends(_ovlast)):
    return {"foto": spremi_sliku(slika)}


class ProcitajIn(BaseModel):
    fotke: list[str]


@router.post("/procitaj")
def procitaj(p: ProcitajIn, _: Korisnik = Depends(_ovlast)):
    """Slika bočnice (jedna slika = jedna guma) → prijedlog broja, DOT-a, dimenzije, marke i
    šare. Ništa ne sprema — Florijan provjeri i potvrdi."""
    from ..ai import ai_dostupan, procitaj_gumu
    from .primke import _ucitaj_sliku
    if not p.fotke:
        raise HTTPException(status_code=400, detail="Dodaj sliku bočnice gume.")
    if not ai_dostupan():
        return {"ai": False, "gume": [{"foto": f} for f in p.fotke]}
    fotke = p.fotke[:30]

    def jedna(f: str) -> dict:
        s = _ucitaj_sliku(f)
        if not s:
            return {"foto": f, "greska": "slika"}
        try:
            d = procitaj_gumu(s)
        except Exception:  # noqa: BLE001 — jedna nepročitana slika ne ruši ostale
            return {"foto": f, "greska": "ai"}
        return {"foto": f, "broj": _norm_broj(d.get("broj")) or None, "dot": _txt(d.get("dot"), 40),
                "dimenzija": _txt(d.get("dimenzija"), 40), "marka": _txt(d.get("marka"), 60),
                "model": _txt(d.get("model"), 80), "protektirana": bool(d.get("protektirana"))}

    with ThreadPoolExecutor(max_workers=4) as ex:
        gume = list(ex.map(jedna, fotke))
    return {"ai": True, "gume": gume}


@router.get("/primke")
def primke_za_gume(q: str | None = Query(default=None), _: Korisnik = Depends(_ovlast),
                   db: Session = Depends(get_db)):
    """Zadnje primke (za vezu gume na primku) — broj, dobavljač, datum."""
    upit = db.query(Primka)
    if q and q.strip():
        t = f"%{q.strip().upper()}%"
        upit = upit.filter(or_(func.upper(Primka.dobavljac).like(t), func.upper(Primka.broj_otpremnice).like(t)))
    return [{"id": x.id, "dobavljac": x.dobavljac, "broj_otpremnice": x.broj_otpremnice,
             "datum": x.datum.isoformat() if getattr(x, "datum", None) else None}
            for x in upit.order_by(Primka.id.desc()).limit(40).all()]
