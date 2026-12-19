"""🛞 Evidencija guma (Toni 08.12.2026., traži tata Veljko — stiglo puno guma).

Florijan (vulkanizer) zaprima i montira gume: svaka guma = jedan zapis s brojem s bočnice,
dimenzijom, markom, šarom, nova/protektirana, dobavljačem, cijenom i primkom. Gdje je sada:
skladište / vozilo (GB + pozicija na shemi osovina) / protektiranje / otpis. Svaka promjena
ide u povijest (km vozila, dubina šare, tko). Vozilo se veže SAMO po GB-u.
Mehaničarska stranica se ne dira — ovo je zaseban ekran (Vozila → Gume, modul /gume).

18.12.2026. (Toni): montaža, skidanje i zamjena upisuju se uz vozilo — djelatnik vidi samo
vozila oko sebe (gume_polozaj.py; njemu se NIGDJE ne spominje udaljenost ni GPS), km dolazi s
GPS uređaja vozila, a svaka radnja se odmah nakon spremanja može poništiti.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import flota, michelin
from .. import gume_polozaj as GP
from ..auth import trenutni_korisnik
from ..config import settings
from ..database import get_db
from ..models import Guma, GumaDogadaj, GumeShema, Korisnik, Primka, RegistarVozila, Uloga
from ..storage import spremi_sliku

router = APIRouter(prefix="/gume", tags=["gume"])

STATUSI = ("skladiste", "vozilo", "protektiranje", "otpis")

# Poruke djelatniku: bez udaljenosti i bez riječi GPS (Toni 18.12.2026.).
NIJE_NA_POPISU = "Ovo vozilo trenutačno nije na tvom popisu. Javi poslovođi."
BEZ_LOKACIJE = "Uključi lokaciju na mobitelu pa pokušaj ponovno."
PONISTI_SEK = 120   # koliko dugo nakon spremanja radnja ostaje poništiva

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


def _shema_iz(r: RegistarVozila | None, vlastita: GumeShema | None) -> tuple[str, list[str], int, bool]:
    vrsta = ((r.vrsta or r.tip or "") if r else "").upper()
    if vlastita:
        return vrsta, _osovine(vlastita.osovine), vlastita.rezerve, False
    return vrsta, _osovine(ZADANE_SHEME.get(vrsta, "S,T")), 1, True


def shema_vozila(db: Session, gb: str) -> dict:
    r = _registar(db, gb)
    gb_n = r.gb if r else michelin.norm_gb(gb)
    vrsta, osovine, rezerve, zadana = _shema_iz(r, db.get(GumeShema, gb_n))
    km, km_izvor = GP.km_vozila(r)
    return {"gb": gb_n, "vrsta": vrsta or None, "osovine": osovine, "rezerve": rezerve,
            "zadana": zadana, "pozicije": pozicije(osovine, rezerve), "postoji": r is not None,
            "vozilo": r.vozilo if r else None, "reg": r.registracija if r else None,
            "km": km, "km_izvor": km_izvor}


# ── izlaz ──────────────────────────────────────────────────────────────────────

def _out(g: Guma) -> dict:
    return {"id": g.id, "broj": g.broj, "dot": g.dot, "dimenzija": g.dimenzija, "marka": g.marka,
            "model": g.model, "protektirana": bool(g.protektirana),
            "protektirana_puta": g.protektirana_puta or 0, "dobavljac": g.dobavljac,
            "cijena": g.cijena, "datum_primke": g.datum_primke.isoformat() if g.datum_primke else None,
            "primka_id": g.primka_id, "status": g.status, "gb": g.gb, "pozicija": g.pozicija,
            "otpis_razlog": g.otpis_razlog, "dubina_mm": g.dubina_mm, "napomena": g.napomena,
            "foto": g.foto, "kreiran": g.kreiran.isoformat() if g.kreiran else None}


def _dog_out(d: GumaDogadaj, puni: bool = False) -> dict:
    """`puni` = SAMO voditelj (GP.vidi_izvor): vidi i otkud je km te je li upis bio bez provjere blizine.
    Djelatnik ta dva podatka ne dobiva (ne smije znati da se išta provjerava)."""
    out = {"id": d.id, "vrsta": d.vrsta, "gb": d.gb, "pozicija": d.pozicija, "km": d.km,
           "dubina_mm": d.dubina_mm, "napomena": d.napomena, "autor": d.autor,
           "kreiran": d.kreiran.isoformat() if d.kreiran else None}
    if puni:
        out["km_izvor"] = d.km_izvor
        out["bez_provjere"] = bool(d.bez_provjere)
    return out


def _dogadaj(db: Session, g: Guma, vrsta: str, k: Korisnik, **kw) -> None:
    db.add(GumaDogadaj(guma_id=g.id, vrsta=vrsta, autor=_autor(k), **kw))


_POLJA_STANJA = ("status", "gb", "pozicija", "otpis_razlog", "dubina_mm", "protektirana", "protektirana_puta")


class _Radnja:
    """Jedna radnja na ekranu (zamjena, skidanje, mjerenje…) = skupina događaja s istom oznakom.
    Prvi događaj svake gume nosi njeno stanje PRIJE radnje, pa se cijela radnja može poništiti."""

    def __init__(self, db: Session, k: Korisnik, bez_provjere: bool = False):
        self.id = uuid4().hex[:16]
        self.db, self.k, self.bez = db, k, bool(bez_provjere)
        self._prije: dict[int, str] = {}

    def snimi(self, g: Guma | None) -> None:
        """Pozvati PRIJE promjene gume."""
        if g is not None and g.id not in self._prije:
            self._prije[g.id] = json.dumps({p: getattr(g, p) for p in _POLJA_STANJA})

    def dogadaj(self, g: Guma, vrsta: str, **kw) -> None:
        prije = self._prije.get(g.id)
        if prije is not None:
            self._prije[g.id] = None      # samo prvi događaj gume nosi stanje prije
        self.db.add(GumaDogadaj(guma_id=g.id, vrsta=vrsta, autor=_autor(self.k), radnja=self.id,
                                prije=prije, bez_provjere=self.bez or None, **kw))


class PolozajIn(BaseModel):
    lat: float | None = None
    lon: float | None = None
    tocnost: float | None = None


def _provjeri(db: Session, k: Korisnik, gb: str | None, pol: PolozajIn | None) -> bool:
    """Smije li ovaj korisnik sada upisati radnju na tom vozilu. Vraća True kad je upis prošao
    BEZ provjere blizine (voditelj/poslovođa iznimno) — zapis tada dobije oznaku. Djelatnik koji
    nije uz vozilo dobiva neutralnu poruku (bez udaljenosti)."""
    post = GP.postavke(db)
    if not post["provjera"] or not GP.novo_za(k):
        return False
    r = _registar(db, gb) if gb else None
    mob = GP.mobitel(pol.lat, pol.lon, pol.tocnost) if pol else GP.mobitel(None, None)
    if r is not None and GP.uz_vozilo(db, r, mob, post):
        return False
    if GP.bez_provjere(k):
        return True
    raise HTTPException(status_code=409, detail=BEZ_LOKACIJE if mob is None else NIJE_NA_POPISU)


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
    polozaj: PolozajIn | None = None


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
    bez = {gb: _provjeri(db, k, gb, p.polozaj)
           for gb in {michelin.norm_gb(x.gb) for x in p.gume if x.gb and x.pozicija}}
    nove: list[Guma] = []
    for b, x in zip(brojevi, p.gume):
        g = Guma(broj=b, status="skladiste", kreirao_id=k.id)
        _popuni(g, x, db)
        db.add(g)
        db.flush()
        _dogadaj(db, g, "unos", k, dubina_mm=g.dubina_mm, napomena=g.napomena)
        if x.gb and x.pozicija:
            _montiraj(db, g, x.gb, x.pozicija, None, None, k,
                      _Radnja(db, k, bez.get(michelin.norm_gb(x.gb), False)))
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
def detalj(guma_id: int, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    g = _guma(db, guma_id)
    dog = (db.query(GumaDogadaj).filter(GumaDogadaj.guma_id == g.id)
           .order_by(GumaDogadaj.kreiran.desc(), GumaDogadaj.id.desc()).all())
    return {**_out(g), "povijest": [_dog_out(d, GP.vidi_izvor(k)) for d in dog]}


# ── vozilo: shema s trenutnim gumama ──────────────────────────────────────────

def _zaglavlje(v) -> str | None:
    return v if isinstance(v, str) else None   # izravni pozivi (testovi) nemaju zaglavlje


def _pregled(k: Korisnik, v) -> bool:
    """Voditelj može pogledati TOČNO ono što vidi djelatnik koji stoji u dvorištu radione
    (zaglavlje `X-Pregled: djelatnik`). Samo čitanje — popis i ekran vozila; upisi ga ne gledaju."""
    v = _zaglavlje(v)
    return bool(v) and v.strip().lower() == "djelatnik" and k.uloga == Uloga.voditelj


def _mobitel(x_polozaj, pregled: bool):
    if pregled:
        r = GP.radiona()
        return (r[0], r[1], 8.0) if r else None
    return GP.mobitel_iz_zaglavlja(_zaglavlje(x_polozaj))


def _boje(post: dict) -> dict:
    return {"crveno": post["sara_crveno_mm"], "zuto": post["sara_zuto_mm"]}


def _stanje_sare(mm: float | None, post: dict) -> str:
    if mm is None:
        return "nepoznato"
    return "zamijeni" if mm < post["sara_crveno_mm"] else ("uskoro" if mm < post["sara_zuto_mm"] else "dobro")


@router.get("/vozilo/{gb}")
def vozilo(gb: str, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db),
           x_polozaj: str | None = Header(default=None), x_pregled: str | None = Header(default=None)):
    s = shema_vozila(db, gb)
    post = GP.postavke(db)
    pregled = _pregled(k, x_pregled)
    puni = GP.bez_provjere(k) and not pregled
    izvor = GP.vidi_izvor(k) and not pregled
    r = _registar(db, gb)
    if post["provjera"] and not puni and GP.novo_za(k):
        # Djelatnik: ekran vozila postoji samo dok je uz vozilo (isto pravilo kao popis).
        mob = _mobitel(x_polozaj, pregled)
        if r is None or not GP.uz_vozilo(db, r, mob, post):
            raise HTTPException(status_code=409, detail=BEZ_LOKACIJE if mob is None else NIJE_NA_POPISU)
    na = db.query(Guma).filter(Guma.status == "vozilo", Guma.gb == s["gb"]).all()
    po_poz = {g.pozicija: _out(g) for g in na}
    # od kada je guma na toj poziciji i s koliko km je montirana (→ „prešla X km")
    if na:
        zadnja: dict[int, GumaDogadaj] = {}
        for d in (db.query(GumaDogadaj)
                  .filter(GumaDogadaj.vrsta == "montaza", GumaDogadaj.gb == s["gb"],
                          GumaDogadaj.guma_id.in_([g.id for g in na]))
                  .order_by(GumaDogadaj.id.desc()).all()):
            zadnja.setdefault(d.guma_id, d)
        for x in po_poz.values():
            d = zadnja.get(x["id"])
            x["od"] = d.kreiran.isoformat() if d and d.kreiran else None
            x["km_montaze"] = d.km if d else None
    s["gume"] = po_poz
    # guma na poziciji koje više nema u shemi (npr. shema promijenjena) — da se ne izgubi
    s["izvan_sheme"] = [x for p, x in po_poz.items() if p not in s["pozicije"]]
    if not settings.demo:        # demo se pokazuje i proizvođačima guma — bez tog podatka
        s["michelin"] = michelin.za_gb(michelin.mapa(db), s["gb"])
    s["boje"] = _boje(post)
    s["kompozicija"] = GP.par(db, r) if r is not None else {"kamion": None, "prikolica": None}
    s["prikljucno"] = GP.je_prikljucno(r)
    brojevi = dict(db.query(Guma.id, Guma.broj).join(GumaDogadaj, GumaDogadaj.guma_id == Guma.id)
                   .filter(GumaDogadaj.gb == s["gb"]).all())
    s["povijest"] = [{**_dog_out(d, izvor), "broj": brojevi.get(d.guma_id)}
                     for d in (db.query(GumaDogadaj).filter(GumaDogadaj.gb == s["gb"])
                               .order_by(GumaDogadaj.id.desc()).limit(40).all())]
    s["puni"] = puni
    s["izvor"] = izvor          # smije li vidjeti otkud je km/položaj i oznaku „bez provjere" (samo voditelj)
    if not izvor:
        s.pop("km_izvor", None)
    return s


# ── popisi vozila ──────────────────────────────────────────────────────────────

def _kartice(db: Session, vozila: list[tuple[RegistarVozila, dict | None]], post: dict, puni: bool) -> list[dict]:
    """Kartice vozila za popis: shema + dubina šare po poziciji + koliko guma je za zamjenu.
    `puni` (SAMO voditelj) dodaje otkud je položaj i km; djelatnici to NE dobivaju."""
    if not vozila:
        return []
    gbovi = [r.gb for r, _ in vozila]
    sheme = {x.gb: x for x in db.query(GumeShema).filter(GumeShema.gb.in_(gbovi)).all()}
    mm: dict[str, dict] = {}
    for g in db.query(Guma).filter(Guma.status == "vozilo", Guma.gb.in_(gbovi)).all():
        mm.setdefault(g.gb, {})[g.pozicija] = g.dubina_mm
    prikljucna = [r.gb for r, _ in vozila if GP.je_prikljucno(r)]
    kam_prik, prik_kam = GP.kompozicije(db, gbovi) if gbovi else ({}, {})
    out = []
    for r, pol in vozila:
        vrsta, osovine, rezerve, _zadana = _shema_iz(r, sheme.get(r.gb))
        dub = mm.get(r.gb, {})
        stanja = [_stanje_sare(v, post) for v in dub.values()]
        kljuc = r.gb.lstrip("0") or r.gb
        km, km_izvor = GP.km_vozila(r)
        x = {"gb": r.gb, "vrsta": vrsta or None, "vozilo": r.vozilo, "reg": r.registracija,
             "osovine": osovine, "rezerve": rezerve, "mm": dub, "gume": len(dub),
             "za_zamjenu": stanja.count("zamijeni"), "uskoro": stanja.count("uskoro"),
             "prikljucno": r.gb in prikljucna,
             "kamion": prik_kam.get(kljuc) if r.gb in prikljucna else None,
             "prikolica": kam_prik.get(kljuc) if r.gb not in prikljucna else None,
             "km": km}
        if puni:
            x["km_izvor"] = km_izvor
            x["polozaj"] = ({"izvor": pol["izvor"], "vrijeme": pol.get("vrijeme"), "kamion": pol.get("kamion_gb")}
                            if pol else None)
        out.append(x)
    return out


@router.get("/blizu")
def blizu(k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db),
          x_polozaj: str | None = Header(default=None), x_pregled: str | None = Header(default=None)):
    """Vozila oko mobitela, najbliže prvo — BEZ udaljenosti. Daleka vozila se ne vraćaju.
    stanje: ok | bez_lokacije (mobitel nije dao položaj) | ucitavanje (položaji vozila još nisu stigli)."""
    post = GP.postavke(db)
    pregled = _pregled(k, x_pregled)
    if not post["provjera"] or not GP.novo_za(k):      # provjera ugašena → svi biraju s cijelog popisa
        return {"stanje": "sve", "vozila": _sva(db, post, GP.vidi_izvor(k) and not pregled, None), "boje": _boje(post)}
    mob = _mobitel(x_polozaj, pregled)
    if mob is None:
        return {"stanje": "bez_lokacije", "vozila": [], "boje": _boje(post)}
    lista = GP.u_blizini(db, mob, post)
    stanje = "ok"
    if not lista and not settings.demo and flota.konfigurirano() and not flota.zadnje_pozicije():
        stanje = "ucitavanje"
    return {"stanje": stanje, "vozila": _kartice(db, lista, post, False), "boje": _boje(post)}


@router.get("/vozila")
def sva_vozila(q: str | None = None, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    """Sva vozila s gumama (pregled za voditelja/poslovođu; djelatnik koristi /gume/blizu —
    osim kad je provjera blizine ugašena, tad i on bira s cijelog popisa)."""
    post = GP.postavke(db)
    puni = GP.bez_provjere(k)
    if post["provjera"] and not puni and GP.novo_za(k):
        raise HTTPException(status_code=403, detail="Nemate pristup evidenciji guma")
    return {"vozila": _sva(db, post, GP.vidi_izvor(k), q), "boje": _boje(post)}


@router.get("/nacin")
def nacin(k: Korisnik = Depends(_ovlast)):
    """Koji ekran Gume dobiva korisnik: novi (uz vozilo) ili dosadašnji."""
    return {"novo": GP.novo_za(k)}


def _sva(db: Session, post: dict, puni: bool, q: str | None) -> list[dict]:
    vozila = GP._aktivna(db)
    if q and q.strip():
        t = q.strip().upper()
        vozila = [r for r in vozila if t in (r.gb or "").upper() or t in (r.registracija or "").upper()
                  or t in (r.vozilo or "").upper()]
    _, prik_kam = GP.kompozicije(db, [r.gb for r in vozila if GP.je_prikljucno(r)])
    kartice = _kartice(db, [(r, GP.polozaj_vozila(r, post, prik_kam)) for r in vozila], post, puni)

    def red(x):
        return (-x["za_zamjenu"], -x["uskoro"], 0 if x["gume"] else 1,
                int(x["gb"]) if x["gb"].isdigit() else 10**9, x["gb"])
    return sorted(kartice, key=red)


# ── postavke (samo voditelj) ──────────────────────────────────────────────────

def _voditelj(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
    if korisnik.uloga != Uloga.voditelj:
        raise HTTPException(status_code=403, detail="Nemate pristup evidenciji guma")
    return korisnik


class PostavkeIn(BaseModel):
    provjera: bool | None = None
    prag_kamion_m: int | None = None
    prag_prikolica_m: int | None = None
    prikolica_po_kamionu: bool | None = None
    neprikopcana_dvoriste: bool | None = None
    sara_crveno_mm: float | None = None
    sara_zuto_mm: float | None = None


@router.get("/postavke")
def citaj_postavke(_: Korisnik = Depends(_voditelj), db: Session = Depends(get_db)):
    return {**GP.postavke(db), "pusteno": GP.pusteno()}


@router.put("/postavke/spremi")
def spremi_postavke(p: PostavkeIn, _: Korisnik = Depends(_voditelj), db: Session = Depends(get_db)):
    return {**GP.spremi_postavke(db, p.model_dump()), "pusteno": GP.pusteno()}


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

def _skini_staru(rad: _Radnja, stara: Guma, km: int | None, km_izvor: str | None, kamo: str,
                 razlog: str | None, dubina: float | None, napomena: str | None) -> None:
    """Guma silazi s vozila: u skladište, na protektiranje ili u otpis."""
    rad.dogadaj(stara, "demontaza", gb=stara.gb, pozicija=stara.pozicija, km=km, km_izvor=km_izvor,
                dubina_mm=dubina, napomena=napomena)
    if dubina is not None:
        stara.dubina_mm = dubina
    if kamo != "skladiste":
        rad.dogadaj(stara, kamo, dubina_mm=dubina, napomena=_txt(razlog, 300))
    stara.status, stara.gb, stara.pozicija = kamo, None, None
    stara.otpis_razlog = _txt(razlog, 200) if kamo == "otpis" else None


def _montiraj(db: Session, g: Guma, gb: str, pozicija: str, km: int | None, dubina: float | None,
              k: Korisnik, rad: _Radnja | None = None, stara_kamo: str = "skladiste",
              razlog: str | None = None, dubina_stare: float | None = None) -> Guma | None:
    s = shema_vozila(db, gb)
    if not s["postoji"]:
        raise HTTPException(status_code=400, detail=f"Vozilo nije u popisu vozila: GB {michelin.norm_gb(gb)}")
    poz = str(pozicija or "").strip().upper()
    if poz not in s["pozicije"]:
        raise HTTPException(status_code=400, detail=f"Pozicija ne postoji na shemi tog vozila: {poz or '—'}")
    if g.status == "otpis":
        raise HTTPException(status_code=400, detail="Otpisana guma se ne može montirati.")
    if stara_kamo not in ("skladiste", "protektiranje", "otpis"):
        raise HTTPException(status_code=400, detail="Nepoznato odredište gume.")
    rad = rad or _Radnja(db, k)
    km_izvor = "rucno" if km is not None else s["km_izvor"]
    km = km if km is not None else s["km"]
    # Na poziciji već stoji druga guma → ona silazi (zapisano u njenoj povijesti).
    stara = (db.query(Guma).filter(Guma.status == "vozilo", Guma.gb == s["gb"],
                                   Guma.pozicija == poz, Guma.id != g.id).first())
    rad.snimi(g)
    rad.snimi(stara)
    if g.status == "vozilo" and g.gb and (g.gb != s["gb"] or g.pozicija != poz):
        isto = g.gb == s["gb"]
        rad.dogadaj(g, "demontaza", gb=g.gb, pozicija=g.pozicija, km=km if isto else None,
                    km_izvor=km_izvor if isto else None)
    if stara is not None:
        _skini_staru(rad, stara, km, km_izvor, stara_kamo, razlog, dubina_stare,
                     "zamijenjena gumom " + g.broj)
    g.status, g.gb, g.pozicija, g.otpis_razlog = "vozilo", s["gb"], poz, None
    if dubina is not None:
        g.dubina_mm = dubina
    rad.dogadaj(g, "montaza", gb=s["gb"], pozicija=poz, km=km, km_izvor=km_izvor, dubina_mm=dubina)
    return stara


class MontirajIn(BaseModel):
    gb: str
    pozicija: str
    km: int | None = None
    dubina_mm: float | None = None
    polozaj: PolozajIn | None = None


@router.post("/{guma_id}/montiraj")
def montiraj(guma_id: int, p: MontirajIn, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    g = _guma(db, guma_id)
    rad = _Radnja(db, k, _provjeri(db, k, p.gb, p.polozaj))
    stara = _montiraj(db, g, p.gb, p.pozicija, p.km, p.dubina_mm, k, rad)
    db.commit()
    return {"guma": _out(g), "skinuta": _out(stara) if stara else None, "radnja": rad.id}


class ZamijeniIn(BaseModel):
    pozicija: str
    nova_id: int
    stara_kamo: str = "skladiste"     # skladiste | protektiranje | otpis
    razlog: str | None = None
    dubina_stare: float | None = None
    dubina_nove: float | None = None
    polozaj: PolozajIn | None = None


@router.post("/vozilo/{gb}/zamijeni")
def zamijeni(gb: str, p: ZamijeniIn, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    """Jedan dodir na ekranu vozila: guma iz skladišta ide na poziciju; ako je tamo već guma,
    ona u istoj radnji silazi (skladište / protektiranje / otpis). Vraća oznaku radnje za „Poništi"."""
    bez = _provjeri(db, k, gb, p.polozaj)
    g = _guma(db, p.nova_id)
    if g.status != "skladiste":
        raise HTTPException(status_code=400, detail="Ta guma više nije u skladištu.")
    razlog = p.razlog
    if p.stara_kamo == "otpis" and not (razlog or "").strip():
        razlog = "istrošena"
    rad = _Radnja(db, k, bez)
    stara = _montiraj(db, g, gb, p.pozicija, None, p.dubina_nove, k, rad, p.stara_kamo, razlog, p.dubina_stare)
    db.commit()
    mont = (db.query(GumaDogadaj).filter(GumaDogadaj.radnja == rad.id, GumaDogadaj.vrsta == "montaza").first())
    return {"radnja": rad.id, "guma": _out(g), "skinuta": _out(stara) if stara else None,
            "km": mont.km if mont else None}


@router.post("/radnja/{radnja}/ponisti")
def ponisti(radnja: str, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    """„Poništi" odmah nakon spremanja: gume se vraćaju u stanje prije radnje, a njeni zapisi
    brišu iz povijesti. Samo vlastita radnja, samo kratko nakon spremanja i samo dok je zadnja."""
    dog = db.query(GumaDogadaj).filter(GumaDogadaj.radnja == radnja).order_by(GumaDogadaj.id).all()
    if not dog:
        raise HTTPException(status_code=404, detail="Nema se što poništiti.")
    if any(d.autor != _autor(k) for d in dog):
        raise HTTPException(status_code=403, detail="Poništiti možeš samo svoj upis.")
    zadnji = max(d.kreiran for d in dog if d.kreiran)
    if zadnji.tzinfo is None:
        zadnji = zadnji.replace(tzinfo=timezone.utc)
    if (datetime.now(timezone.utc) - zadnji).total_seconds() > PONISTI_SEK:
        raise HTTPException(status_code=409, detail="Poništavanje više nije moguće — ispravi ručno.")
    ids = {d.id for d in dog}
    gume_ids = {d.guma_id for d in dog}
    kasniji = (db.query(GumaDogadaj.id).filter(GumaDogadaj.guma_id.in_(gume_ids),
                                               GumaDogadaj.id > max(ids)).first())
    if kasniji:
        raise HTTPException(status_code=409, detail="Poništavanje više nije moguće — ispravi ručno.")
    for d in dog:
        if not d.prije:
            continue
        g = db.get(Guma, d.guma_id)
        if g is None:
            continue
        for polje, v in json.loads(d.prije).items():
            if polje in _POLJA_STANJA:
                setattr(g, polje, v)
    for d in dog:
        db.delete(d)
    db.commit()
    return {"ok": True, "gume": sorted(gume_ids)}


class SkiniIn(BaseModel):
    kamo: str = "skladiste"   # skladiste | protektiranje | otpis
    razlog: str | None = None
    uz_vozilo: bool = False
    km: int | None = None
    dubina_mm: float | None = None
    polozaj: PolozajIn | None = None


@router.post("/{guma_id}/skini")
def skini(guma_id: int, p: SkiniIn, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    """Skini s vozila ili premjesti: u skladište, na protektiranje ili u otpis (s razlogom)."""
    g = _guma(db, guma_id)
    if p.kamo not in ("skladiste", "protektiranje", "otpis"):
        raise HTTPException(status_code=400, detail="Nepoznato odredište gume.")
    na_vozilu = g.status == "vozilo" and bool(g.gb)
    if p.kamo == "otpis" and not (p.razlog or "").strip():
        if not (p.uz_vozilo and na_vozilu):
            raise HTTPException(status_code=400, detail="Upiši razlog otpisa.")
        p.razlog = "istrošena"       # ekran uz vozilo: jedan dodir, razlog kao kod zamjene
    rad = _Radnja(db, k, _provjeri(db, k, g.gb, p.polozaj) if na_vozilu else False)
    rad.snimi(g)
    if na_vozilu:
        s = shema_vozila(db, g.gb)
        km, km_izvor = (p.km, "rucno") if p.km is not None else (s["km"], s["km_izvor"])
        _skini_staru(rad, g, km, km_izvor, p.kamo, p.razlog, p.dubina_mm, None)
        db.commit()
        return {**_out(g), "radnja": rad.id}
    if p.dubina_mm is not None:
        g.dubina_mm = p.dubina_mm
    if p.kamo == "skladiste" and g.status == "protektiranje":
        # vraćena s protektiranja → protektirana još jedan put
        g.protektirana = True
        g.protektirana_puta = (g.protektirana_puta or 0) + 1
    rad.dogadaj(g, p.kamo, dubina_mm=p.dubina_mm, napomena=_txt(p.razlog, 300))
    g.status, g.gb, g.pozicija = p.kamo, None, None
    g.otpis_razlog = _txt(p.razlog, 200) if p.kamo == "otpis" else None
    db.commit()
    return {**_out(g), "radnja": rad.id}


class MjerenjeIn(BaseModel):
    dubina_mm: float
    km: int | None = None
    napomena: str | None = None
    polozaj: PolozajIn | None = None


@router.post("/{guma_id}/mjerenje")
def mjerenje(guma_id: int, p: MjerenjeIn, k: Korisnik = Depends(_ovlast), db: Session = Depends(get_db)):
    g = _guma(db, guma_id)
    if p.dubina_mm < 0 or p.dubina_mm > 40:
        raise HTTPException(status_code=400, detail="Dubina šare mora biti između 0 i 40 mm.")
    na_vozilu = g.status == "vozilo" and bool(g.gb)
    rad = _Radnja(db, k, _provjeri(db, k, g.gb, p.polozaj) if na_vozilu else False)
    rad.snimi(g)
    km, km_izvor = (p.km, "rucno") if p.km is not None else (None, None)
    if km is None and na_vozilu:
        s = shema_vozila(db, g.gb)
        km, km_izvor = s["km"], s["km_izvor"]
    g.dubina_mm = p.dubina_mm
    rad.dogadaj(g, "mjerenje", gb=g.gb, pozicija=g.pozicija, km=km, km_izvor=km_izvor,
                dubina_mm=p.dubina_mm, napomena=_txt(p.napomena, 300))
    db.commit()
    return {**_out(g), "radnja": rad.id}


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
