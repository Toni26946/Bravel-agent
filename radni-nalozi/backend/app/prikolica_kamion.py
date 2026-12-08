"""Priključno vozilo na Planu radione: na kojem je kamionu i gdje je (Toni 08.12.2026.).

Kamion = ZADNJI događaj u dnevniku prikapčanja (izvor istine; Flota OS kompozicije se
sinkroniziraju u isti dnevnik). Lokacija = GPS kamiona na koji je prikolica prikopčana
(prikolice nemaju GPS): „u radioni" ako je ≤ PRAG_U_RADIONI_M, inače mjesto iz GPS keša
ili udaljenost od radione. Otkopčana prikolica → zadnja poznata lokacija (parking iz
dnevnika otkapčanja ili registra), ako postoji.

Samo čita bazu i keš GPS-a — nikad ne čeka mrežu (plan se osvježava često)."""
from sqlalchemy.orm import Session

from . import flota
from .models import DnevnikPrikapcanja, VrstaDogadaja

PRAG_U_RADIONI_M = 200


def _kljuc(gb: str) -> str:
    return gb.lstrip("0") or gb


def lokacija_kamiona(kamion_gb: str | None) -> dict:
    """{uRadioni, udaljenostM, mjesto} po GPS-u kamiona (None vrijednosti ako nema GPS-a)."""
    if not kamion_gb:
        return {"uRadioni": None, "udaljenostM": None, "mjesto": None}
    udalj = flota.udaljenost_od_radione(kamion_gb)
    return {
        "uRadioni": (udalj <= PRAG_U_RADIONI_M) if udalj is not None else None,
        "udaljenostM": udalj,
        "mjesto": flota.mjesto_vozila(kamion_gb) if udalj is not None else None,
    }


def kompozicije(db: Session, gbovi) -> tuple[dict, dict]:
    """Trenutne kompozicije za zadane GB-ove (Toni 08.12.2026., prioriteti):
    vraća (kamion→prikolica, prikolica→kamion), oboje po ključu GB-a bez vodećih nula.
    Izvor = ZADNJI događaj u dnevniku po prikolici (prikačeno = na tom kamionu).
    Ako kamion vuče više prikolica, za kamion vrijedi ZADNJE prikapčanje."""
    gbovi = [str(g).strip() for g in dict.fromkeys(gbovi or []) if g and str(g).strip()]
    if not gbovi:
        return {}, {}
    trazeni = set(gbovi) | {_kljuc(g) for g in gbovi}
    # Kandidati: sve prikolice koje su ikad bile vezane uz te GB-ove (kao prikolica ili kamion).
    kandidati = {
        e.prikolica_gb for e in db.query(DnevnikPrikapcanja.prikolica_gb)
        .filter((DnevnikPrikapcanja.prikolica_gb.in_(trazeni)) | (DnevnikPrikapcanja.kamion_gb.in_(trazeni)))
        .distinct().all() if e.prikolica_gb
    }
    if not kandidati:
        return {}, {}
    zadnji: dict = {}
    for e in (db.query(DnevnikPrikapcanja)
              .filter(DnevnikPrikapcanja.prikolica_gb.in_(kandidati))
              .order_by(DnevnikPrikapcanja.vrijeme.desc(), DnevnikPrikapcanja.id.desc()).all()):
        zadnji.setdefault(_kljuc(e.prikolica_gb or ""), e)
    # Najnovija prikapčanja prva → kamion dobiva zadnje prikopčanu prikolicu.
    aktivni = sorted((e for e in zadnji.values()
                      if e.vrsta == VrstaDogadaja.prikaceno and (e.kamion_gb or "").strip()),
                     key=lambda e: (e.vrijeme, e.id), reverse=True)
    kam_prik: dict = {}
    prik_kam: dict = {}
    for e in aktivni:
        p, k = _kljuc(e.prikolica_gb.strip()), _kljuc(e.kamion_gb.strip())
        prik_kam[p] = k
        kam_prik.setdefault(k, p)
    return kam_prik, prik_kam


def za_prikolice(db: Session, gbovi, reg_map: dict) -> dict:
    """{gb: {kamionGb, prikacena, uRadioni, udaljenostM, mjesto, lokacija}} za zadane
    GB-ove priključnih vozila. `reg_map` = {gb: RegistarVozila} (za zadnji parking)."""
    gbovi = [str(g).strip() for g in dict.fromkeys(gbovi or []) if g and str(g).strip()]
    if not gbovi:
        return {}
    trazeni = set(gbovi) | {_kljuc(g) for g in gbovi}
    zadnji: dict = {}          # ključ → zadnji događaj (bilo koji)
    for e in (db.query(DnevnikPrikapcanja)
              .filter(DnevnikPrikapcanja.prikolica_gb.in_(trazeni))
              .order_by(DnevnikPrikapcanja.vrijeme.desc(), DnevnikPrikapcanja.id.desc()).all()):
        zadnji.setdefault(_kljuc(e.prikolica_gb or ""), e)
    out: dict = {}
    for gb in gbovi:
        k = _kljuc(gb)
        e = zadnji.get(k)
        if e is not None and e.vrsta == VrstaDogadaja.prikaceno and (e.kamion_gb or "").strip():
            kamion = e.kamion_gb.strip()
            out[gb] = {"kamionGb": kamion, "prikacena": True, "lokacija": None,
                       **lokacija_kamiona(kamion)}
            continue
        rv = reg_map.get(gb) or reg_map.get(k)
        # Zadnja poznata lokacija: parking upisan pri otkapčanju, inače registar (isto
        # polje koje otkapčanje s lokacijom ažurira).
        lok = ((e.lokacija or "").strip() if (e is not None and e.vrsta == VrstaDogadaja.otkaceno) else "") \
            or ((rv.lokacija or "").strip() if rv is not None else "") or None
        out[gb] = {"kamionGb": None, "prikacena": False, "uRadioni": None,
                   "udaljenostM": None, "mjesto": None, "lokacija": lok}
    return out
