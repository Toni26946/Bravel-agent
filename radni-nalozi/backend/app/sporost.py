"""Upozorenje za spore naloge (Veljko 13.12.2026., #760): „ako je prošlo puno vremena od
kreiranja naloga, a ništa se ili se jako sporo nešto poduzima oko popravka".

Samo ČITA postojeće zapise naloga (ništa ne mijenja). Zadnja aktivnost = najnovije od:
kreiranje naloga, promjena statusa, upisani sati, dodan dio, slika, zadatak (dodan,
pokrenut, prekinut, završen) i događaj u planu radione. Dok mjerač nekog zadatka teče,
na nalogu se radi — nema upozorenja.

Pragovi (u satima, da vikend ne okine odmah crveno):
- ⚠ narančasto: aktivan nalog bez ikakvog rada ≥ 48 h, ili traje ≥ 10 dana;
- 🔴 crveno: bez ikakvog rada ≥ 96 h, ili nalog nitko nije ni počeo ≥ 72 h.
"""
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from .models import (
    Dio,
    Fotografija,
    Operacija,
    PlanDogadaj,
    PovijestStatusa,
    RadniSat,
    StatusNaloga,
    Zadatak,
)

AKTIVNI = (StatusNaloga.otvoren, StatusNaloga.u_radu, StatusNaloga.ceka_dijelove)

SATI_UPOZORENJE = 48      # bez rada → narančasto
SATI_ALARM = 96           # bez rada → crveno
SATI_NIJE_POCEO = 72      # otvoren, a nitko ništa → crveno
DANA_DUGO = 10            # nalog traje predugo (i kad se nešto pomalo radi) → narančasto


def _utc(t):
    """SQLite vraća vremena bez zone — smatraj ih UTC-om."""
    if t is None:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _najkasnije(*vremena):
    v = [_utc(t) for t in vremena if t is not None]
    return max(v) if v else None


def zadnje_aktivnosti(db: Session, nalog_ids: list[int]) -> dict[int, datetime]:
    """Najnovije vrijeme zapisa po nalogu iz tablica koje popis naloga ne učitava
    (povijest statusa, sati, dijelovi, slike, plan). Jedan zbirni upit po tablici."""
    out: dict[int, datetime] = {}
    if not nalog_ids:
        return out
    izvori = (
        (PovijestStatusa.nalog_id, PovijestStatusa.kreiran),
        (RadniSat.nalog_id, RadniSat.kreiran),
        (Dio.nalog_id, Dio.kreiran),
        (Fotografija.nalog_id, Fotografija.kreiran),
        (PlanDogadaj.nalog_id, PlanDogadaj.vrijeme),
    )
    for kol_id, kol_vr in izvori:
        redovi = (
            db.query(kol_id, func.max(kol_vr))
            .filter(kol_id.in_(nalog_ids))
            .group_by(kol_id)
            .all()
        )
        for nid, t in redovi:
            t = _utc(t)
            if nid is not None and t is not None and (nid not in out or t > out[nid]):
                out[nid] = t
    return out


def _iz_zadataka(nalog) -> tuple[datetime | None, bool, bool]:
    """(najnovije vrijeme iz zadataka, radi li se upravo sada, je li išta ikad počelo)."""
    zadnje, radi, poceo = None, False, False
    for op in (nalog.operacije or []):
        zadnje = _najkasnije(zadnje, getattr(op, "kreiran", None))
        for z in (op.zadaci or []):
            if z.zapoceto is not None and not z.gotovo:
                radi = True
            if z.zapoceto or z.zavrseno or z.gotovo or (z.utroseno_sek or 0) > 0:
                poceo = True
            zadnje = _najkasnije(zadnje, z.kreiran, z.zapoceto, z.zavrseno, z.prekid_vrijeme)
            for v in (z.vremena or []):
                if v.zapoceto is not None:
                    radi = True
                    poceo = True
                    zadnje = _najkasnije(zadnje, v.zapoceto)
                if (v.utroseno_sek or 0) > 0:
                    poceo = True
    return zadnje, radi, poceo


def procijeni(nalog, dodatno: datetime | None, sada: datetime | None = None) -> dict:
    """Vrati {zadnja_aktivnost, sporo}; `sporo` je None ili
    {razina: 'upozorenje'|'alarm', razlog: 'bez_rada'|'nije_poceo'|'dugo',
     sati_bez_rada, dana_otvoren}."""
    sada = _utc(sada) or datetime.now(timezone.utc)
    iz_zad, radi, poceo = _iz_zadataka(nalog)
    kreiran = _utc(nalog.kreiran)
    zadnja = _najkasnije(kreiran, iz_zad, dodatno)
    rez = {"zadnja_aktivnost": zadnja, "sporo": None}
    if nalog.status not in AKTIVNI or radi or kreiran is None:
        return rez
    # promjena statusa (npr. u „u radu") ili upisani sati / dijelovi isto znače da je krenulo
    if nalog.status != StatusNaloga.otvoren or (dodatno is not None and dodatno > kreiran):
        poceo = True
    sati_bez = max(0.0, (sada - zadnja).total_seconds() / 3600)
    sati_otvoren = max(0.0, (sada - kreiran).total_seconds() / 3600)
    dana_otvoren = int(sati_otvoren // 24)
    razina = razlog = None
    if not poceo and sati_otvoren >= SATI_NIJE_POCEO:
        razina, razlog = "alarm", "nije_poceo"
    elif sati_bez >= SATI_ALARM:
        razina, razlog = "alarm", "bez_rada"
    elif sati_bez >= SATI_UPOZORENJE:
        razina, razlog = "upozorenje", "bez_rada"
    elif dana_otvoren >= DANA_DUGO:
        razina, razlog = "upozorenje", "dugo"
    if razina:
        rez["sporo"] = {
            "razina": razina,
            "razlog": razlog,
            "sati_bez_rada": round(sati_bez, 1),
            "dana_otvoren": dana_otvoren,
        }
    return rez
