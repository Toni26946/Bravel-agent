"""Nesklad stranica mehaničara ↔ Plan radione (Toni 08.12.2026.).

Povod: Ankudy, GB 499 — Plan je pokazivao „Čeka potvrdu" dok mu je mjerač tekao. Ova provjera
SAMO ČITA: za svakog mehaničara usporedi što vidi na svojoj stranici (isti izračun kao
dispečer: zadatak + stanje) sa statusom tog zadatka u Planu (isti `_plan_status` + kome teče
mjerač). Ništa ne mijenja i ne šalje mehaničarima. Zove je GitHub Action svaki sat
(`rn-nesklad.yml`) i javlja Mozgu (sustav „rn-nesklad"); može se pokrenuti i prije objave.
"""
from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session

from .models import Korisnik, Nalog, Uloga
from .routers.dispecer import _je_popisni, _red, _stanje, radi_na
from .routers.plan import _AKTIVNI, _SKRIVENI_GB, _gb, _plan_status

_NAZIV = {"radu": "U tijeku", "ceka": "Čeka potvrdu", "pauza": "Pauza", "plan": "Plan",
          "dijelovi": "Čeka dijelove", "nedostupan": "Nedostupan", "gotovo": "Gotovo"}


def _mehanicari(db: Session) -> list[Korisnik]:
    return (db.query(Korisnik)
            .filter(or_(Korisnik.uloga == Uloga.radnik, Korisnik.radi_na_nalozima.is_(True)),
                    Korisnik.aktivan.is_(True))
            .order_by(Korisnik.ime).all())


def provjeri(db: Session) -> dict:
    nesklad: list[str] = []
    meh = _mehanicari(db)
    for r in meh:
        red = _red(db, r)
        tece = [(n, z) for n, _op, z in red if radi_na(z, r.id)]
        if len(tece) > 1:
            nesklad.append(f"{r.ime}: mjerač teče na {len(tece)} zadatka istovremeno "
                           f"(GB {', '.join(_gb(n) for n, _z in tece)})")
        for n, z in tece:
            s = _plan_status(z)
            if s != "radu":
                nesklad.append(f"{r.ime}: GB {_gb(n)} „{z.opis}” — mjerač teče, a Plan pokazuje „{_NAZIV.get(s, s)}”")
        if _je_popisni(r) or not red:
            continue
        st = _stanje(db, r)
        if tece and st.get("zadatak_id") != tece[0][1].id:
            n0, z0 = tece[0]
            nesklad.append(f"{r.ime}: na stranici je zadatak #{st.get('zadatak_id')}, a mjerač teče na "
                           f"GB {_gb(n0)} „{z0.opis}”")
        elif tece and st.get("stanje") != "radu":
            nesklad.append(f"{r.ime}: GB {st.get('gb')} — mjerač teče, a stranica pokazuje „{st.get('stanje')}”")
        elif not tece and st.get("stanje") == "radu":
            nesklad.append(f"{r.ime}: GB {st.get('gb')} — stranica pokazuje „radi”, a mjerač ne teče")
    # Plan „U tijeku", a nikome od radnika na zadatku ne teče mjerač
    for n in db.query(Nalog).filter(Nalog.status.in_(_AKTIVNI)).all():
        if _gb(n) in _SKRIVENI_GB:
            continue
        for op in n.operacije:
            for z in op.zadaci:
                if not z.gotovo and _plan_status(z) == "radu" and not any(radi_na(z, x.id) for x in z.radnici):
                    imena = ", ".join(x.ime for x in z.radnici) or "—"
                    nesklad.append(f"GB {_gb(n)} „{z.opis}” — Plan „U tijeku”, a mjerač ne teče nikome ({imena})")
    return {"provjereno_mehanicara": len(meh), "ukupno": len(nesklad), "nesklad": nesklad}
