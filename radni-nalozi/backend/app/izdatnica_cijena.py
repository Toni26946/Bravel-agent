"""Cijena izdatnice kad je nema (Toni 08.12.2026.: „za početak vuci cijene iz popisa artikala").

Apross izdatnicu vrednuje sam, ali vrijednost ne vraća — pa izdatnica bez cijene s primke
ili ručno upisane dobije cijenu redom:
  1. „popis"  — zadnja nabavna iz Tonijevog Apross popisa ulaza (povijest nabave, Cijene dijelova)
  2. „kocka"  — prosječna nabavna iz izvoza „Kocka stanja"
  3. „primke" — zadnja cijena tog artikla na primkama
  4. „popis_procjena" — popis bez količine (cijena procijenjena iz iznosa retka), samo ako ništa bolje
Cijena s primke ili ručno upisana se nikad ne dira (popunjava se samo prazna).
Popis je povjerljiv za pregovore — interno u portalu je OK, nikad dobavljačima.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from .models import ArtiklCijena, Izdatnica, NabavaStavka, Primka


def _kat(kataloski: str | None, naziv: str | None) -> str | None:
    from .cijene import kat_iz_naziva, norm_kat
    k = kataloski or kat_iz_naziva(naziv or "")[1]
    k = norm_kat(k) if k else None
    return k if k and len(k) >= 4 else None


def procijeni(db: Session, sifra: int | None, kataloski: str | None, naziv: str | None) -> tuple[float, str] | None:
    kat = _kat(kataloski, naziv)
    def _zadnja(samo_tocne: bool):
        q = db.query(NabavaStavka).filter(NabavaStavka.cijena > 0)
        if samo_tocne:
            q = q.filter(NabavaStavka.procjena.is_(False))
        red = None
        if sifra:
            red = q.filter(NabavaStavka.artikl_sifra == sifra).order_by(NabavaStavka.datum.desc(), NabavaStavka.id.desc()).first()
        if red is None and kat:
            red = q.filter(NabavaStavka.kat == kat).order_by(NabavaStavka.datum.desc(), NabavaStavka.id.desc()).first()
        return red

    red = _zadnja(True)
    if red is not None:
        return round(red.cijena, 4), "popis"
    # Popis bez stupca količine → cijena je procjena (kod jedne kupnje = iznos cijelog retka,
    # npr. bačva tekućine 144 €). Takva ide tek ZADNJA, iza Kocke i primki.
    red = _zadnja(False)
    procjena = (round(red.cijena, 4), "popis_procjena") if red is not None else None
    if sifra:
        a = db.get(ArtiklCijena, sifra)
        if a is not None and (a.cijena or 0) > 0:
            return round(a.cijena, 4), "kocka"
    if sifra or kat:
        for p in db.query(Primka).order_by(Primka.id.desc()).limit(3000):
            for s in (p.stavke or []):
                try:
                    c, kol = float(s.get("cijena") or 0), float(s.get("kolicina") or 0)
                except (TypeError, ValueError, AttributeError):
                    continue
                if c <= 0 or kol < 0:
                    continue
                if (sifra and s.get("sifra") == sifra) or (kat and _kat(None, s.get("artikl")) == kat):
                    return round(c, 4), "primke"
    return procjena


def popuni(db: Session, i: Izdatnica) -> bool:
    """Upiši cijenu i izvor praznoj izdatnici. Vraća True ako je upisano."""
    if i.cijena is not None:
        return False
    r = procijeni(db, i.artikl_sifra, i.kataloski, i.artikl_naziv)
    if r is None:
        return False
    i.cijena, i.cijena_izvor = r
    return True
