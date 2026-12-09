"""Skladište u 3D + inventura (Toni 04.12.2026.).

Skladištar (Akshay) sam upisuje regale (oznaka kako piše na regalu, položaj u prostoriji,
broj polica) i ide po policama brojati: upiše šifru artikla, policu i količinu.
Zadnje brojanje istog artikla na istoj polici zamijeni prethodno. Sve se vidi u 3D
prikazu skladišta u kartici Skladište → Inventura.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import aross
from ..auth import zahtijevaj_uloge
from ..database import get_db
from ..models import InventuraStavka, Korisnik, SkladisteRegal, Uloga
from .poslovodja import vlasnik_ili_mozak

router = APIRouter(prefix="/inventura", tags=["inventura"])

skladiste = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)

# Prostorija „ured + spremište" po nacrtu izvedenog stanja (svijetla mjera, metri).
SOBA = {"w": 4.6, "d": 12.34, "h": 2.7}
OKRENUT = ("E", "W", "N", "S")


def _pocetni_regali() -> list[dict]:
    """Početni raspored (procjena iz videa) — skladištar ga ispravlja na licu mjesta."""
    out: list[dict] = []

    def red(prvi, x, z0, duz, n, d, okrenut, opis):
        w = duz / n
        for i in range(n):
            out.append(dict(oznaka=f"R{prvi + i}", x=x, z=round(z0 + (i + 0.5) * w, 3), sirina=round(w, 3),
                            dubina=d, visina=2.4, police=6, okrenut=okrenut, vrsta="drvo", opis=opis))
    red(1, 0.30, 6.5, 5.7, 5, 0.5, "E", "uz zapadni zid (hodnik)")
    red(6, 2.02, 7.2, 3.8, 5, 0.55, "W", "otok, zapadna strana")
    red(11, 2.58, 7.2, 3.8, 5, 0.55, "E", "otok, istočna strana")
    red(16, 4.30, 7.2, 4.9, 5, 0.5, "W", "uz istočni zid (servis kamiona)")
    out.append(dict(oznaka="R21", x=2.95, z=12.1, sirina=0.9, dubina=0.45, visina=1.5, police=5,
                    okrenut="S", vrsta="metal", opis="plavi metalni regal ispod južnog prozora"))
    return out


def _osiguraj_regale(db: Session) -> None:
    if db.query(SkladisteRegal).count() == 0:
        db.add_all([SkladisteRegal(**r) for r in _pocetni_regali()])
        db.commit()


def _regal_out(r: SkladisteRegal) -> dict:
    return {"id": r.id, "oznaka": r.oznaka, "opis": r.opis, "x": r.x, "z": r.z, "sirina": r.sirina,
            "dubina": r.dubina, "visina": r.visina, "police": r.police, "okrenut": r.okrenut,
            "vrsta": r.vrsta, "izmijenio": r.izmijenio}


def _stavka_out(s: InventuraStavka) -> dict:
    return {"id": s.id, "sifra": s.sifra, "naziv": s.naziv, "kataloski": s.kataloski, "jmj": s.jmj,
            "regal_id": s.regal_id, "polica": s.polica,
            "lokacija": f"{s.regal.oznaka}-P{s.polica}" if s.regal else None,
            "kolicina": s.kolicina, "upisao": s.upisao,
            "upisano": s.upisano.isoformat() if s.upisano else None}


def _sve(db: Session) -> dict:
    _osiguraj_regale(db)
    # abecedno, brojevi kao brojevi: R1, R2 … R10 (Toni 04.12.2026.)
    regali = sorted(db.query(SkladisteRegal).all(),
                    key=lambda r: [int(d) if d.isdigit() else d.lower() for d in re.split(r"(\d+)", r.oznaka or "")])
    stavke = db.query(InventuraStavka).order_by(InventuraStavka.upisano.desc()).all()
    return {"soba": SOBA, "regali": [_regal_out(r) for r in regali], "stavke": [_stavka_out(s) for s in stavke]}


@router.get("")
def popis(db: Session = Depends(get_db), _: Korisnik = Depends(skladiste)):
    """Regali + sve prebrojane stavke (za 3D i popis)."""
    return _sve(db)


@router.get("/napredak")
def napredak(db: Session = Depends(get_db), _: Korisnik | None = Depends(vlasnik_ili_mozak)):
    """Koliko je inventure gotovo + stanje dnevnog podsjetnika (vlasnik ili Moj mozak, samo čitanje)."""
    from ..inventura_podsjetnik import stanje
    _osiguraj_regale(db)
    return stanje(db)


# --- Brojanje ---------------------------------------------------------------
class StavkaIn(BaseModel):
    sifra: int = Field(gt=0)
    regal_id: int
    polica: int = Field(ge=1, le=20)
    kolicina: float = Field(ge=0, le=1_000_000)


def _artikl(db: Session, sifra: int) -> dict:
    from .integracije import _artikli_mapa
    if not aross.konfigurirano(db):
        raise HTTPException(status_code=503, detail="Apross nije povezan — šifra se ne može provjeriti.")
    try:
        mapa = _artikli_mapa(db)
        a = mapa.get(sifra)
        if a is None:   # možda je artikl tek otvoren u Aprossu → jednom osvježi šifrarnik
            a = _artikli_mapa(db, osvjezi=True).get(sifra)
    except aross.ArossGreska as e:
        raise HTTPException(status_code=502, detail=str(e))
    if a is None:
        raise HTTPException(status_code=404, detail=f"Šifra {sifra} ne postoji u Aprossu.")
    return a


@router.post("/stavke")
def upisi(p: StavkaIn, db: Session = Depends(get_db), korisnik: Korisnik = Depends(skladiste)):
    """Upiši prebrojanu količinu artikla na polici. Isti artikl na istoj polici → nova
    količina zamijeni staru (vraća i staru, da se vidi „bilo X")."""
    r = db.get(SkladisteRegal, p.regal_id)
    if not r:
        raise HTTPException(status_code=404, detail="Regal ne postoji.")
    if p.polica > r.police:
        raise HTTPException(status_code=400, detail=f"Regal {r.oznaka} ima {r.police} polica.")
    a = _artikl(db, p.sifra)
    s = (db.query(InventuraStavka)
         .filter_by(sifra=p.sifra, regal_id=r.id, polica=p.polica).first())
    bilo = s.kolicina if s else None
    if s is None:
        s = InventuraStavka(sifra=p.sifra, regal_id=r.id, polica=p.polica)
        db.add(s)
    s.naziv = (a.get("naziv") or f"Artikl {p.sifra}")[:300]
    s.kataloski = (a.get("kataloskiBroj") or None)
    s.jmj = (a.get("jmj") or "kom")[:20]
    s.kolicina = p.kolicina
    s.upisao = korisnik.ime
    db.commit()
    db.refresh(s)
    return {"stavka": _stavka_out(s), "bilo": bilo}


class PremjestiIn(BaseModel):
    regal_id: int
    polica: int = Field(ge=1, le=20)
    kolicina: float | None = Field(default=None, ge=0, le=1_000_000)   # None = sve što je na polici


@router.put("/stavke/{sid}/premjesti")
def premjesti(sid: int, p: PremjestiIn, db: Session = Depends(get_db), korisnik: Korisnik = Depends(skladiste)):
    """Premjesti prebrojani artikl na drugu policu (Toni 08.12.2026.). Ako je isti artikl već
    na toj polici, količine se zbroje. Uz `kolicina` seli se samo dio (ostatak ostaje gdje je
    bio) — time aplikacija i poništava premještanje koje je zbrojeno s postojećim."""
    s = db.get(InventuraStavka, sid)
    if not s:
        raise HTTPException(status_code=404, detail="Stavka ne postoji.")
    r = db.get(SkladisteRegal, p.regal_id)
    if not r:
        raise HTTPException(status_code=404, detail="Regal ne postoji.")
    if p.polica > r.police:
        raise HTTPException(status_code=400, detail=f"Regal {r.oznaka} ima {r.police} polica.")
    if p.kolicina is not None and p.kolicina > s.kolicina + 1e-9:
        raise HTTPException(status_code=400, detail=f"Na polici je samo {s.kolicina:g} {s.jmj}.")
    prije = {"regal_id": s.regal_id, "polica": s.polica,
             "lokacija": f"{s.regal.oznaka}-P{s.polica}" if s.regal else None}
    if (s.regal_id, s.polica) == (r.id, p.polica):
        return {"stavka": _stavka_out(s), "prije": prije, "premjesteno": 0, "spojeno": False}
    kol = s.kolicina if p.kolicina is None else min(p.kolicina, s.kolicina)
    cijela = p.kolicina is None or p.kolicina >= s.kolicina - 1e-9
    cilj = db.query(InventuraStavka).filter_by(sifra=s.sifra, regal_id=r.id, polica=p.polica).first()
    spojeno = cilj is not None
    if cilj is None and cijela:
        s.regal_id, s.polica, s.upisao = r.id, p.polica, korisnik.ime
        cilj = s
    else:
        if cilj is None:
            cilj = InventuraStavka(sifra=s.sifra, naziv=s.naziv, kataloski=s.kataloski, jmj=s.jmj,
                                   regal_id=r.id, polica=p.polica, kolicina=0)
            db.add(cilj)
        cilj.kolicina = round(cilj.kolicina + kol, 4)
        cilj.upisao = korisnik.ime
        if cijela:
            db.delete(s)
        else:
            s.kolicina = round(s.kolicina - kol, 4)
    db.commit()
    db.refresh(cilj)
    return {"stavka": _stavka_out(cilj), "prije": prije, "premjesteno": kol, "spojeno": spojeno}


@router.delete("/stavke/{sid}", status_code=204)
def obrisi_stavku(sid: int, db: Session = Depends(get_db), _: Korisnik = Depends(skladiste)):
    s = db.get(InventuraStavka, sid)
    if not s:
        raise HTTPException(status_code=404, detail="Stavka ne postoji.")
    db.delete(s)
    db.commit()


# --- Regali (pozicije upisuje skladištar) -----------------------------------
class RegalIn(BaseModel):
    oznaka: str = Field(min_length=1, max_length=20)
    opis: str | None = Field(default=None, max_length=200)
    x: float = Field(ge=0, le=SOBA["w"])
    z: float = Field(ge=0, le=SOBA["d"])
    sirina: float = Field(gt=0.1, le=6)
    dubina: float = Field(gt=0.1, le=2)
    visina: float = Field(gt=0.3, le=4)
    police: int = Field(ge=1, le=20)
    okrenut: str = "E"
    vrsta: str = "drvo"


def _spremi_regal(r: SkladisteRegal, p: RegalIn, db: Session, korisnik: Korisnik) -> dict:
    oznaka = p.oznaka.strip().upper()
    if p.okrenut not in OKRENUT:
        raise HTTPException(status_code=400, detail="Strana mora biti E, W, N ili S.")
    dupli = db.query(SkladisteRegal).filter(SkladisteRegal.oznaka == oznaka, SkladisteRegal.id != (r.id or 0)).first()
    if dupli:
        raise HTTPException(status_code=409, detail=f"Regal {oznaka} već postoji.")
    if r.id:
        visi = (db.query(InventuraStavka)
                .filter(InventuraStavka.regal_id == r.id, InventuraStavka.polica > p.police).count())
        if visi:
            raise HTTPException(status_code=409,
                                detail=f"Na policama iznad P{p.police} ima {visi} prebrojanih artikala — prvo ih premjesti.")
    for k, v in p.model_dump().items():
        setattr(r, k, v)
    r.oznaka = oznaka
    r.vrsta = "metal" if p.vrsta == "metal" else "drvo"
    r.izmijenio = korisnik.ime
    if not r.id:
        db.add(r)
    db.commit()
    db.refresh(r)
    return _regal_out(r)


@router.post("/regali")
def novi_regal(p: RegalIn, db: Session = Depends(get_db), korisnik: Korisnik = Depends(skladiste)):
    return _spremi_regal(SkladisteRegal(), p, db, korisnik)


@router.put("/regali/{rid}")
def uredi_regal(rid: int, p: RegalIn, db: Session = Depends(get_db), korisnik: Korisnik = Depends(skladiste)):
    r = db.get(SkladisteRegal, rid)
    if not r:
        raise HTTPException(status_code=404, detail="Regal ne postoji.")
    return _spremi_regal(r, p, db, korisnik)


@router.delete("/regali/{rid}", status_code=204)
def obrisi_regal(rid: int, db: Session = Depends(get_db), _: Korisnik = Depends(skladiste)):
    r = db.get(SkladisteRegal, rid)
    if not r:
        raise HTTPException(status_code=404, detail="Regal ne postoji.")
    n = db.query(InventuraStavka).filter_by(regal_id=rid).count()
    if n:
        raise HTTPException(status_code=409, detail=f"Na regalu {r.oznaka} je {n} prebrojanih artikala — prvo ih obriši ili premjesti.")
    db.delete(r)
    db.commit()


# --- Samo čitanje za vanjski 3D prikaz radione (isti ključ kao /plan/radiona) ---
@router.get("/radiona")
def za_radionu(x_radiona_kljuc: str | None = Header(default=None), db: Session = Depends(get_db)):
    from .plan import _radiona_kljuc_ok
    if not _radiona_kljuc_ok(x_radiona_kljuc):
        raise HTTPException(status_code=401, detail="Nevažeći ključ")
    return _sve(db)
