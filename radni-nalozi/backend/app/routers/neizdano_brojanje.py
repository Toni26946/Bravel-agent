"""Inventura neizdanih dijelova (Toni 14.12.2026.).

~675 stavki primki stoji kao „ušlo, nije izašlo" (u Aprossu su na stanju, nitko ih nije izdao).
Skladištar s mobitelom prođe policama i za svaki artikl upiše koliko ga STVARNO ima na polici,
ili klikne „nema — ugrađeno na vozilo (GB)". Popis je po artiklu (šifri), poredan po polici
(lokacija iz Inventure/regala), pa po iznosu. Ovdje se samo BILJEŽI: ništa se ne knjiži u Apross
i ne razdužuje — razlike (`/razlike`) prvo pregleda vlasnik.
"""
from __future__ import annotations

from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import zahtijevaj_uloge
from ..database import get_db
from ..models import InventuraStavka, Korisnik, NeizdanoBrojanje, RegistarVozila, Uloga

router = APIRouter(prefix="/neizdano-brojanje", tags=["neizdano-brojanje"])

skladiste = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)


def _lokacije(db: Session) -> dict[int, list[str]]:
    """šifra → ['R5-P2', …] iz Inventure (gdje je artikl već prebrojan/smješten)."""
    out: dict[int, list[str]] = defaultdict(list)
    for s in db.query(InventuraStavka).all():
        if s.regal is not None:
            out[s.sifra].append(f"{s.regal.oznaka}-P{s.polica}")
    return out


def _kljuc_lokacije(lok: list[str]):
    """Razvrstavanje: prvo oni s lokacijom (R1-P1 … R10-P2, brojevi kao brojevi), pa bez lokacije."""
    import re
    if not lok:
        return (1, [], "")
    prva = sorted(lok, key=lambda x: [int(d) if d.isdigit() else d for d in re.split(r"(\d+)", x)])[0]
    return (0, [int(d) if d.isdigit() else d for d in re.split(r"(\d+)", prva)], prva)


def popis_za_brojanje(db: Session) -> list[dict]:
    """Po artiklu (šifra): koliko je neizdano ukupno, iznos, iz kojih primki, lokacija, već prebrojano."""
    from ..neizdano import neizdani_dijelovi
    redovi = neizdani_dijelovi(db)["redovi"]
    po = {}
    for r in redovi:
        if not r.get("sifra"):
            continue
        a = po.setdefault(r["sifra"], {"sifra": r["sifra"], "artikl": r["artikl"], "jedinica": r["jedinica"],
                                       "neizdano": 0.0, "iznos": 0.0, "primki": set(), "dobavljac": r["dobavljac"],
                                       "najstarije": r["datum"], "za_gb": set()})
        a["neizdano"] = round(a["neizdano"] + r["neizdano"], 4)
        a["iznos"] = round(a["iznos"] + (r["iznos"] or 0), 2)
        a["primki"].add(r["primka_id"])
        a["najstarije"] = min(a["najstarije"], r["datum"])
        a["za_gb"].update(r.get("za_gb") or [])
    lok = _lokacije(db)
    brojano = {b.sifra: b for b in db.query(NeizdanoBrojanje).all()}
    out = []
    for sifra, a in po.items():
        b = brojano.get(sifra)
        out.append({
            "sifra": sifra, "artikl": a["artikl"], "jedinica": a["jedinica"], "neizdano": a["neizdano"],
            "iznos": a["iznos"], "primki": len(a["primki"]), "dobavljac": a["dobavljac"],
            "najstarije": a["najstarije"], "za_gb": sorted(a["za_gb"]),
            "lokacija": ", ".join(sorted(lok.get(sifra, []))) or None,
            "brojano": None if b is None else {"stvarno": b.stvarno, "gb": b.gb, "upisao": b.upisao,
                                              "upisano": b.upisano.isoformat() if b.upisano else None,
                                              "ocekivano": b.ocekivano},
        })
    out.sort(key=lambda x: (_kljuc_lokacije(lok.get(x["sifra"], [])), -x["iznos"]))
    return out


@router.get("")
def popis(db: Session = Depends(get_db), _: Korisnik = Depends(skladiste)):
    """Popis artikala za brojanje (poredano po polici, pa po iznosu) + napredak."""
    redovi = popis_za_brojanje(db)
    gotovo = [r for r in redovi if r["brojano"]]
    return {"redovi": redovi, "ukupno": len(redovi), "prebrojano": len(gotovo),
            "iznos": round(sum(r["iznos"] for r in redovi), 2),
            "iznos_prebrojano": round(sum(r["iznos"] for r in gotovo), 2)}


class BrojanjeIn(BaseModel):
    stvarno: float = Field(ge=0, le=1_000_000)
    gb: str | None = Field(default=None, max_length=40)   # „nema — ugrađeno na vozilo (GB)"


@router.post("/{sifra}")
def upisi(sifra: int, p: BrojanjeIn, db: Session = Depends(get_db), korisnik: Korisnik = Depends(skladiste)):
    """Upiši prebrojano za artikl. `gb` (vozilo = GB, ne registracija) mora postojati u popisu vozila."""
    red = next((r for r in popis_za_brojanje(db) if r["sifra"] == sifra), None)
    b = db.query(NeizdanoBrojanje).filter_by(sifra=sifra).first()
    if red is None and b is None:
        raise HTTPException(status_code=404, detail="Artikl nije na popisu neizdanih dijelova.")
    gb = (p.gb or "").strip() or None
    if gb:
        v = db.get(RegistarVozila, gb)
        if v is None:
            raise HTTPException(status_code=400, detail=f"GB {gb} ne postoji u popisu vozila.")
    if b is None:
        b = NeizdanoBrojanje(sifra=sifra, naziv=(red["artikl"] if red else "")[:300], ocekivano=red["neizdano"] if red else 0)
        db.add(b)
    elif red is not None:
        b.ocekivano = red["neizdano"]
    b.stvarno, b.gb, b.upisao = p.stvarno, gb, korisnik.ime
    db.commit()
    return {"ok": True, "sifra": sifra, "stvarno": b.stvarno, "gb": b.gb}


@router.delete("/{sifra}")
def ponisti(sifra: int, db: Session = Depends(get_db), _: Korisnik = Depends(skladiste)):
    """Makni brojanje (npr. krivi unos) — artikl se vraća na popis za brojanje."""
    b = db.query(NeizdanoBrojanje).filter_by(sifra=sifra).first()
    if b is not None:
        db.delete(b)
        db.commit()
    return {"ok": True}


@router.get("/razlike")
def razlike(db: Session = Depends(get_db), _: Korisnik = Depends(skladiste)):
    """Prebrojano ≠ očekivano (na polici manje/više ili ugrađeno na GB). SAMO pregled — ništa se ne knjiži."""
    cijene = {r["sifra"]: (r["iznos"] / r["neizdano"] if r["neizdano"] else 0) for r in popis_za_brojanje(db)}
    out = []
    for b in db.query(NeizdanoBrojanje).order_by(NeizdanoBrojanje.upisano.desc()).all():
        razlika = round(b.stvarno - b.ocekivano, 4)
        if abs(razlika) < 1e-9:
            continue
        out.append({"sifra": b.sifra, "artikl": b.naziv, "ocekivano": b.ocekivano, "stvarno": b.stvarno,
                    "razlika": razlika, "gb": b.gb, "iznos_razlike": round(razlika * cijene.get(b.sifra, 0), 2),
                    "upisao": b.upisao, "upisano": b.upisano.isoformat() if b.upisano else None})
    ukupno = db.query(NeizdanoBrojanje).count()
    return {"prebrojano": ukupno, "s_razlikom": len(out), "bez_razlike": ukupno - len(out), "razlike": out}
