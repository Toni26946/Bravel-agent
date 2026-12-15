"""Cijena dijela kad je nema na samoj izdatnici / pri unosu u nalog.

JEDNA cijena svugdje (Toni 15.12.2026.: „cijena svugdje ista = zadnja nabavna cijena"):
  1. ZADNJA NABAVNA — najnovija kupnja tog dijela, bilo iz Tonijevog Apross popisa ulaza
     (izvor „popis", povijest nabave) bilo s primke u Radnim nalozima (izvor „primke").
     Pobjeđuje NOVIJI DATUM; isti dan → popis.
  2. „kocka"  — prosječna nabavna iz izvoza „Kocka stanja" (kad kupnje nema ni u popisu ni na primkama)
  3. „popis_procjena" — popis bez količine (cijena procijenjena iz iznosa retka), samo ako ništa bolje
Istu funkciju koriste: provjera pri unosu dijela (pravilo slike > 50 €), „Cijena oko …" u Nabavi,
pretraga artikala i cijena nove izdatnice. Cijena s primke ili ručno upisana na izdatnici se nikad
ne dira (popunjava se samo prazna).
Popis je povjerljiv za pregovore — interno u portalu je OK, nikad dobavljačima.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from .models import ArtiklCijena, Izdatnica, NabavaStavka, Primka


def _kat(kataloski: str | None, naziv: str | None) -> str | None:
    from .cijene import kat_iz_naziva, norm_kat
    k = kataloski or kat_iz_naziva(naziv or "")[1]
    k = norm_kat(k) if k else None
    return k if k and len(k) >= 4 else None


def _sifra(x) -> int | None:
    try:
        return int(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


class ZadnjeCijene:
    """Zadnja nabavna cijena za više dijelova odjednom (primke se pročitaju samo jednom)."""

    def __init__(self, db: Session):
        self.db = db
        self._po_sifri: dict[int, tuple] | None = None
        self._po_kat: dict[str, tuple] = {}

    def _primke(self) -> None:
        if self._po_sifri is not None:
            return
        self._po_sifri = {}
        for p in self.db.query(Primka).order_by(Primka.id.desc()).limit(3000):
            d = p.datum or (p.kreiran.date() if p.kreiran else None) or date.min
            for s in (p.stavke or []):
                try:
                    c, kol = float(s.get("cijena") or 0), float(s.get("kolicina") or 0)
                except (TypeError, ValueError, AttributeError):
                    continue
                if c <= 0 or kol < 0:
                    continue
                zapis = ((d, p.id), {"cijena": round(c, 4), "izvor": "primke", "datum": d if d != date.min else None,
                                     "dobavljac": p.dobavljac})
                sif, kat = _sifra(s.get("sifra")), _kat(None, s.get("artikl"))
                if sif is not None and (sif not in self._po_sifri or zapis[0] > self._po_sifri[sif][0]):
                    self._po_sifri[sif] = zapis
                if kat and (kat not in self._po_kat or zapis[0] > self._po_kat[kat][0]):
                    self._po_kat[kat] = zapis

    def _popis(self, sifra: int | None, kat: str | None, tocne: bool):
        q = self.db.query(NabavaStavka).filter(NabavaStavka.cijena > 0)
        if tocne:
            q = q.filter(NabavaStavka.procjena.is_(False))
        red = None
        poredak = (NabavaStavka.datum.desc().nullslast(), NabavaStavka.id.desc())
        if sifra:
            red = q.filter(NabavaStavka.artikl_sifra == sifra).order_by(*poredak).first()
        if red is None and kat:
            red = q.filter(NabavaStavka.kat == kat).order_by(*poredak).first()
        return red

    def nadji(self, sifra: int | None, kataloski: str | None, naziv: str | None) -> dict | None:
        """{cijena, izvor, datum, dobavljac} zadnje kupnje ili None kad dio nikad nije kupljen."""
        sifra, kat = _sifra(sifra), _kat(kataloski, naziv)
        kand = []
        red = self._popis(sifra, kat, True)
        if red is not None:
            kand.append(((red.datum or date.min, 1), {"cijena": round(red.cijena, 4), "izvor": "popis",
                                                      "datum": red.datum, "dobavljac": red.dobavljac or None}))
        if sifra or kat:
            self._primke()
            pr = (self._po_sifri.get(sifra) if sifra else None) or (self._po_kat.get(kat) if kat else None)
            if pr is not None:
                kand.append(((pr[0][0], 0), pr[1]))
        return max(kand, key=lambda x: x[0])[1] if kand else None

    def procijeni(self, sifra: int | None, kataloski: str | None, naziv: str | None) -> tuple[float, str] | None:
        zn = self.nadji(sifra, kataloski, naziv)
        if zn is not None:
            return zn["cijena"], zn["izvor"]
        sifra = _sifra(sifra)
        if sifra:
            a = self.db.get(ArtiklCijena, sifra)
            if a is not None and (a.cijena or 0) > 0:
                return round(a.cijena, 4), "kocka"
        # Popis bez stupca količine → cijena je procjena (kod jedne kupnje = iznos cijelog retka,
        # npr. bačva tekućine 144 €). Takva ide tek ZADNJA.
        red = self._popis(sifra, _kat(kataloski, naziv), False)
        return (round(red.cijena, 4), "popis_procjena") if red is not None else None


def zadnja_nabavna(db: Session, sifra: int | None, kataloski: str | None, naziv: str | None) -> dict | None:
    return ZadnjeCijene(db).nadji(sifra, kataloski, naziv)


def procijeni(db: Session, sifra: int | None, kataloski: str | None, naziv: str | None) -> tuple[float, str] | None:
    return ZadnjeCijene(db).procijeni(sifra, kataloski, naziv)


def popuni(db: Session, i: Izdatnica) -> bool:
    """Upiši cijenu i izvor praznoj izdatnici. Vraća True ako je upisano."""
    if i.cijena is not None:
        return False
    r = procijeni(db, i.artikl_sifra, i.kataloski, i.artikl_naziv)
    if r is None:
        return False
    i.cijena, i.cijena_izvor = r
    return True
