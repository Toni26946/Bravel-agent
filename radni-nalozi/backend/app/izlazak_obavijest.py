"""🚚 „Vozilo je napustilo radionu" — skočni prozor onome tko je ZADNJI radio na operacijama
naloga (WhatsApp #1017, Veljko 19.12.2026.).

Dosad je ta obavijest išla samo kao push voditelju i poslovođi. Sad se uz to zapiše i za
svakog radnika koji je zadnji nešto radio na pojedinoj operaciji tog naloga, a njemu pri
SLJEDEĆEM otvaranju aplikacije (ili mehaničarske poveznice /z/…) iskoči prozor:
„Vozilo 243 je napustilo radionu … Zadnji si radio na: MOTOR. Je li tvoj posao završen?"
Prozor samo pita i vodi na nalog — ništa se ne mijenja sam od sebe.

Bez nove tablice: popis živi u postavci (ključ-vrijednost), najviše MAX_STAVKI zapisa.
Prozor se pokazuje dok ga osoba ne zatvori, i samo dok je nalog još u radu.

Tko je „zadnji radio" na operaciji: najnovije od — tko je kliknuo „gotovo" na zadatku
(`zavrsio_id` + `zavrseno`), tko je počeo mjerenje svog dijela (`ZadatakRadnikVrijeme.zapoceto`),
radnici dodijeljeni zadatku dok mu mjerač radi (`Zadatak.zapoceto`). Operacija na kojoj
nitko nije radio nema nikoga."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .models import Nalog, Postavka, StatusNaloga, ZadatakRadnikVrijeme

log = logging.getLogger("izlazak_obavijest")

KLJUC = "izlazak_obavijesti"
MAX_STAVKI = 300


def _utc(dt: datetime | None) -> datetime | None:
    """SQLite vraća naivno vrijeme (spremljeno je UTC), Postgres s vremenskom zonom."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def zadnji_po_operacijama(db: Session, nalog: Nalog) -> dict[int, list[str]]:
    """{korisnik_id: [nazivi operacija na kojima je on zadnji radio]} za jedan nalog."""
    out: dict[int, list[str]] = {}
    for op in nalog.operacije or []:
        najbolji: tuple[datetime, int] | None = None

        def kandidat(kad, rid):
            nonlocal najbolji
            kad = _utc(kad)
            if kad is None or not rid:
                return
            if najbolji is None or kad > najbolji[0]:
                najbolji = (kad, int(rid))

        for z in op.zadaci or []:
            kandidat(z.zavrseno, z.zavrsio_id)
            if z.zapoceto is not None:
                for r in z.radnici or []:
                    kandidat(z.zapoceto, r.id)
            for v in db.query(ZadatakRadnikVrijeme).filter(ZadatakRadnikVrijeme.zadatak_id == z.id).all():
                kandidat(v.zapoceto, v.radnik_id)
        if najbolji is not None:
            naziv = (op.kategorija or "").strip() or "?"
            lista = out.setdefault(najbolji[1], [])
            if naziv not in lista:
                lista.append(naziv)
    return out


def ucitaj(db: Session) -> list[dict]:
    p = db.get(Postavka, KLJUC)
    if p is None:
        return []
    try:
        popis = json.loads(p.vrijednost or "[]")
    except ValueError:
        return []
    return [x for x in popis if isinstance(x, dict) and x.get("id")]


def _spremi(db: Session, popis: list[dict]) -> None:
    p = db.get(Postavka, KLJUC)
    if p is None:
        p = Postavka(kljuc=KLJUC)
        db.add(p)
    p.vrijednost = json.dumps(popis[-MAX_STAVKI:], ensure_ascii=False)


def dodaj(db: Session, nalog: Nalog, gb: str | None, udaljenost_m: int) -> int:
    """Zapiši skočni prozor za svakog zadnjeg radnika operacija naloga. Ne commita (to radi
    pozivatelj, zajedno s oznakom „javljeno"). Vraća broj osoba."""
    zadnji = zadnji_po_operacijama(db, nalog)
    if not zadnji:
        return 0
    popis = ucitaj(db)
    # Stari, još nezatvoreni prozor iste osobe za isti nalog zamijeni novim (bez duplikata).
    popis = [x for x in popis if not (x.get("nalog_id") == nalog.id and x.get("korisnik_id") in zadnji
                                      and not x.get("zatvoreno"))]
    sljedeci = max([int(x.get("id") or 0) for x in popis] + [0]) + 1
    kada = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for kid, ops in zadnji.items():
        popis.append({"id": sljedeci, "korisnik_id": kid, "nalog_id": nalog.id, "broj": nalog.broj,
                      "gb": str(gb or ""), "udaljenost_m": int(udaljenost_m), "operacije": ops,
                      "kada": kada, "zatvoreno": None})
        sljedeci += 1
    _spremi(db, popis)
    return len(zadnji)


def za_korisnika(db: Session, korisnik_id: int) -> list[dict]:
    """Otvoreni prozori za osobu — samo za naloge koji su još u radu."""
    moji = [x for x in ucitaj(db) if x.get("korisnik_id") == korisnik_id and not x.get("zatvoreno")]
    if not moji:
        return []
    ids = {x.get("nalog_id") for x in moji}
    u_radu = {n.id for n in db.query(Nalog).filter(Nalog.id.in_(ids), Nalog.status == StatusNaloga.u_radu).all()}
    return [{"id": x["id"], "nalog_id": x.get("nalog_id"), "broj": x.get("broj"), "gb": x.get("gb"),
             "udaljenost_m": x.get("udaljenost_m"), "operacije": x.get("operacije") or [], "kada": x.get("kada")}
            for x in moji if x.get("nalog_id") in u_radu]


def zatvori(db: Session, korisnik_id: int, oid: int) -> bool:
    """Osoba je zatvorila prozor („U redu" / „Otvori nalog") — više se ne pokazuje. Commita."""
    popis = ucitaj(db)
    for x in popis:
        if x.get("id") == oid and x.get("korisnik_id") == korisnik_id and not x.get("zatvoreno"):
            x["zatvoreno"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            _spremi(db, popis)
            db.commit()
            return True
    return False

