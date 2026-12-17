"""Tko se vodi u evidenciji radnog vremena radione (Toni 17.12.2026.).

PRAVILO (trajno): pristup portalu NIJE isto što i radnik radione. U evidenciju radnog vremena
i u izvoz za obračun ulazi SAMO onaj tko ima oznaku `Korisnik.u_evidenciji` — nikad netko
samo zato što je dobio ulogu skladištara / voditelja da bi vidio podatke (ured, uprava,
mjesto troška 1000 UPRAVA).

  • novi račun mehaničara (uloga radnik) → u evidenciji;
  • novi račun bilo koje druge uloge (skladištar, voditelj, poslovođa…) → NIJE u evidenciji
    dok ga se izričito ne označi (PATCH /korisnici/{id} {"u_evidenciji": true});
  • promjena uloge ne dira oznaku.

Ništa se ne briše: upisani sati ostaju u bazi, samo se osoba bez oznake ne prikazuje i ne računa.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from .models import EvidencijaRV, Korisnik, Uloga

log = logging.getLogger(__name__)


def zadano(uloga: Uloga) -> bool:
    """Oznaka za NOVI račun: u evidenciju sam ulazi samo mehaničar."""
    return uloga == Uloga.radnik


def u_evidenciji(k: Korisnik) -> bool:
    """Vodi li se osoba u evidenciji radnog vremena. Bez oznake (stari redak koji još nije
    označen) vrijedi pravilo za novi račun."""
    if k.u_evidenciji is None:
        return zadano(k.uloga)
    return bool(k.u_evidenciji)


def oznaci_postojece(db: Session) -> int:
    """Pri pokretanju: računima BEZ oznake upiši je (jednom po računu — označene ne dira).

    Postojeći računi zadržavaju stanje kakvo je bilo: u evidenciji ostaje tko je mehaničar,
    tko u evidenciji već ima upisane dane ili je najavljen u `evidencija_od` (počinje raditi
    kasnije). Svi ostali — računi otvoreni samo radi pristupa portalu — izlaze iz evidencije."""
    from .auth import je_samo_evidencija
    from .routers.evidencija import _nisu_radnici, _pocetak, _pocetci

    bez = _nisu_radnici()
    pocetci = _pocetci()
    s_upisom = {kid for (kid,) in db.query(EvidencijaRV.korisnik_id).distinct()}
    n = 0
    for k in db.query(Korisnik).filter(Korisnik.u_evidenciji.is_(None)).all():
        if (k.uloga == Uloga.vozac or je_samo_evidencija(k)
                or (k.korisnicko_ime or "").strip().lower() in bez):
            k.u_evidenciji = False
        else:
            k.u_evidenciji = bool(zadano(k.uloga) or k.id in s_upisom
                                  or _pocetak(k, pocetci) is not None)
        if not k.u_evidenciji and k.aktivan and k.uloga != Uloga.vozac:
            log.info("Evidencija: %s (%s, %s) NIJE radnik radione — ne vodi se u evidenciji.",
                     k.korisnicko_ime, k.ime, k.uloga.value)
        n += 1
    if n:
        db.commit()
        log.info("Evidencija: oznaka „u evidenciji“ upisana za %d računa.", n)
    return n
