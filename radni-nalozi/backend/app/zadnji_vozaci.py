"""Zadnji vozač uz garažni broj — zajednička logika za sve ekrane (Veljko 26.11.2026., #433, #436).

Kamion (i sve što nije priključno): zadnji vozač iz Flota OS-a (keš u `flota`, bez
čekanja mreže; nepoznat GB ide u red pozadinske petlje), rezerva je ime iz registra.
Priključno vozilo: vozač sa ZADNJEG prikapčanja u dnevniku (ili zadnji vozač kamiona
na koji je bilo prikačeno, ako ime nije upisano).

Veljko 28.11.2026. (#463): „to su vozači koji uglavnom više ne rade" — zato se NE uzima
stari jednokratni uvoz iz registra (`RegistarVozila.vozac`, GS „VOZACI DODJELJENI
KAMIONIMA"), Flotin vozač stariji od 60 dana se ne prikazuje (`flota._vozac_svjez`), a
odjavljena vozila (status prodano) nemaju vozača."""
from sqlalchemy.orm import Session

from . import flota
from .models import DnevnikPrikapcanja, RegistarVozila, StatusVozila, VrstaDogadaja, je_prikljucno_vozilo


def _kljuc(gb: str) -> str:
    return gb.lstrip("0") or gb


def za_gbove(db: Session, gbovi, reg_map: dict | None = None) -> dict:
    """{gb: ime zadnjeg vozača} za zadane GB-ove (GB bez vozača se izostavlja)."""
    gbovi = [str(g).strip() for g in dict.fromkeys(gbovi or []) if g and str(g).strip()]
    if not gbovi:
        return {}
    if reg_map is None:
        reg_map = {}
        trazeni = set(gbovi) | {_kljuc(g) for g in gbovi}
        for rv in db.query(RegistarVozila).filter(RegistarVozila.gb.in_(trazeni)).all():
            reg_map[rv.gb] = rv
            reg_map.setdefault(_kljuc(rv.gb), rv)
    out: dict = {}
    prikljucna: list = []
    for gb in gbovi:
        rv = reg_map.get(gb) or reg_map.get(_kljuc(gb))
        if rv is not None and rv.status == StatusVozila.prodano:
            continue   # odjavljeno / izašlo iz flote → nema „zadnjeg vozača"
        if rv is not None and je_prikljucno_vozilo(rv.kategorija):
            prikljucna.append(gb)
            continue
        # Flota ZADUŽENJA (Toni 08.12.2026.: „RN uvijek pokazuje isto što Flota”): kamion koji Flota
        # vodi ima TOČNO njen vozač — i „bez vozača”; zadnji vozač iz vožnji samo za kamione koje ne zna.
        zna, ime = flota.vozac_po_zaduzenju(gb)
        if not zna:
            ime = flota.zadnji_vozac(gb)
        if ime:
            out[gb] = ime
    if prikljucna:
        trazeni = set(prikljucna) | {_kljuc(g) for g in prikljucna}
        zadnji: dict = {}
        for e in (db.query(DnevnikPrikapcanja)
                  .filter(DnevnikPrikapcanja.prikolica_gb.in_(trazeni),
                          DnevnikPrikapcanja.vrsta == VrstaDogadaja.prikaceno)
                  .order_by(DnevnikPrikapcanja.vrijeme.desc(), DnevnikPrikapcanja.id.desc()).all()):
            zadnji.setdefault(_kljuc(e.prikolica_gb), e)
        for gb in prikljucna:
            e = zadnji.get(_kljuc(gb))
            if e is None:
                continue
            zna, ime = flota.vozac_po_zaduzenju(e.kamion_gb) if e.kamion_gb else (False, None)
            if not zna:    # Flota ne zna kamion → upisano ime, pa zadnji vozač kamiona
                ime = (e.vozac or "").strip() or (flota.zadnji_vozac(e.kamion_gb) if e.kamion_gb else None)
            if ime:
                out[gb] = ime
    return out


def svi(db: Session) -> dict:
    """{gb: ime} za sva vozila iz registra (za prikaz na svim ekranima)."""
    redovi = db.query(RegistarVozila).all()
    reg_map: dict = {}
    for rv in redovi:
        reg_map[rv.gb] = rv
        reg_map.setdefault(_kljuc(rv.gb), rv)
    return za_gbove(db, [rv.gb for rv in redovi], reg_map)
