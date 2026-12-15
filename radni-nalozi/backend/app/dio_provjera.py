"""Tok dijelova (Toni 15.12.2026.) — pravila pri unosu dijela u radni nalog.

1. SLIKA: dio skuplji od 50 € (jedinična cijena iz popisa nabave / Kocke stanja / zadnje
   primke) mora imati sliku. Potrošni materijal (ulja, maziva, filteri, sitni potrošni) je
   bez slike. Dio kojem cijenu ne znamo tretira se kao skup (slika obavezna) — bolje jedna
   slika viška nego skupi dio naručen naslijepo.
2. SKLADIŠTE PRVO: prije narudžbe se po kataloškom broju gleda ima li dijela na stanju
   (vidi `routers/narudzbe.py: provjera_dijela`); na popis za narudžbu ide samo ono čega nema.

Vrijedi za SVE koji upisuju dio u nalog — mehaničar, skladištar, poslovođa, voditelj
(Toni 15.12.2026.: „dio u nalog može unijeti mehaničar ili skladištar, isti unos, isto pravilo slike").
"""
from __future__ import annotations

from sqlalchemy.orm import Session

SLIKA_PRAG_EUR = 50.0


def je_potrosno(naziv: str | None) -> bool:
    """Potrošni materijal po nazivu (ista lista kao u prijedlozima skladišta)."""
    from .neizdano_prijedlozi import _KONZUMNO
    return bool(_KONZUMNO.search(str(naziv or "")))


def cijena_dijela(db: Session, sifra: int | None, kataloski: str | None,
                  naziv: str | None) -> tuple[float | None, str | None]:
    """(jedinična cijena u EUR bez PDV-a, izvor) ili (None, None) kad je ne znamo."""
    from .izdatnica_cijena import procijeni
    r = procijeni(db, sifra, kataloski, naziv)
    return (r[0], r[1]) if r else (None, None)


def pravilo_slike(db: Session, sifra: int | None, kataloski: str | None, naziv: str | None) -> dict:
    """{cijena, cijena_izvor, potrosno, slika_obavezna, slika_razlog}.
    slika_razlog: potrosno | skupo | nepoznata_cijena | jeftino"""
    potrosno = je_potrosno(naziv)
    cijena, izvor = cijena_dijela(db, sifra, kataloski, naziv)
    if potrosno:
        obavezna, razlog = False, "potrosno"
    elif cijena is None:
        obavezna, razlog = True, "nepoznata_cijena"
    elif cijena > SLIKA_PRAG_EUR:
        obavezna, razlog = True, "skupo"
    else:
        obavezna, razlog = False, "jeftino"
    return {"cijena": cijena, "cijena_izvor": izvor, "potrosno": potrosno,
            "slika_obavezna": obavezna, "slika_razlog": razlog, "slika_prag": SLIKA_PRAG_EUR}
