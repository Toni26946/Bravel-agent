"""Samoučenje prijedloga skladišta (Toni 14.12.2026.): pragovi pravila su PARAMETRI, a ne brojke u kodu.

Kako uči (ništa se ne knjiži, ne razdužuje i ne šalje — mijenjaju se samo pragovi prijedloga):
  1. Klik skladištara (✅/✏️) samo upiše zahtjev „treba preračunati" — odgovor se već odmah provjerava
     na podacima (`za_potvrdu._ocijeni`). Ništa teško se ne radi za vrijeme klika.
  2. Noću 22–05 h (HR), najviše jednom u noći (i najmanje jednom tjedno) pokrene se probni račun
     „na suho": pravila se isprobaju nad povijesnim primkama kojima znamo što se stvarno dogodilo.
       • stavka je razdužena na nalog s GB-om (RN zna točno kamo je otišla) → nalog;
       • stavka je na primci označena „skladište" i još visi → polica;
       • odluka skladištara SAMO ako ju je provjera potvrdila na podacima („provjereno") — odgovori koji se
         ne slažu s podacima ili su „na provjeri" NE ulaze u učenje (pravilo Tonija 14.12.2026.).
     Upozorenje „moguća greška u unosu" (sumnjivo) se NE kažnjava povijesnim ishodom — stavka s krivo upisanom
     jedinicom može kasnije ipak biti izdana — nego samo odlukama skladištara; ujedno ne smije označavati
     bitno više stavki nego prije (da se poklapanje ne može „namjestiti" označavanjem svega).
  3. Pragovi se pomiču jedan po jedan unutar dopuštenih vrijednosti (`MREZA`). Nova postavka se PRIMJENJUJE
     samo ako diže poklapanje za ≥ 2 boda i nije lošija na najnovijih 30 % primki; inače se odbacuje s razlogom.
  4. Svako pokretanje je zapis `SamoucenjeVerzija` (povijest + vraćanje na bilo koju verziju).

„Poklapanje" = udio stavki kod kojih prijedlog (nalog / polica / sumnjivo) odgovara onome što se stvarno dogodilo.
Prikaz ide SAMO Floti (`GET /api/flota/samoucenje`); djelatnici to ne vide.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from dataclasses import asdict, fields, replace
from datetime import date, datetime, timedelta, timezone

from .neizdano_prijedlozi import MREZA, ZADANI, Parametri, _kol, predlozi, redovi_iz_primki

log = logging.getLogger("samoucenje")

MIN_UZORAKA = 30        # manje od toga nema smisla učiti
MIN_DOBITAK = 2.0       # novi pragovi se primjenjuju tek uz ≥ 2 boda više poklapanja
HOLDOUT = 0.30          # najnovijih 30 % primki ne smije biti lošije
NOC_OD, NOC_DO = 22, 5  # sati (HR) u kojima smije raditi
NAJVISE_DANA = 7        # i bez klikova — barem jednom tjedno
K_ZAHTJEV = "samoucenje_zahtjev"
K_ZADNJI = "samoucenje_zadnji"
_INTERVAL = 900

NAZIVI = {
    "jedinica_kol_min": ("Ulje „kom“: najmanja količina za sumnju na litre", "Oil “pcs”: minimum quantity to suspect litres"),
    "jedinica_cijena_max": ("Ulje „kom“: cijena ispod koje sumnjamo na litre (€)", "Oil “pcs”: price below which litres are suspected (€)"),
    "dvaput_dana": ("Moguće dvaput: razmak u danima", "Possibly twice: gap in days"),
    "dvaput_iznos_min": ("Moguće dvaput: najmanji iznos stavke (€)", "Possibly twice: minimum line value (€)"),
    "skupo_min": ("Skupo bez namjene: prag iznosa (€)", "Expensive with no purpose: value threshold (€)"),
    "potrosno_cijena_max": ("Potrošni materijal: najveća cijena (€)", "Consumables: maximum price (€)"),
}


# --- parametri (verzije) -------------------------------------------------------------------------
def parametri_iz_json(tekst: str | None) -> Parametri:
    try:
        d = json.loads(tekst) if tekst else {}
    except ValueError:
        d = {}
    ok = {}
    for f in fields(Parametri):
        if f.name in d:
            try:
                ok[f.name] = type(getattr(ZADANI, f.name))(d[f.name])
            except (TypeError, ValueError):
                pass
    return replace(ZADANI, **ok)


def aktivna_verzija(db):
    from .models import SamoucenjeVerzija
    return (db.query(SamoucenjeVerzija).filter(SamoucenjeVerzija.aktivna.is_(True))
            .order_by(SamoucenjeVerzija.id.desc()).first())


def aktivni_parametri(db) -> Parametri:
    """Pragovi koji trenutno vrijede (zadani ako ih samoučenje još nije mijenjalo)."""
    try:
        v = aktivna_verzija(db)
    except Exception:  # noqa: BLE001 — prijedlozi moraju raditi i ako tablica ne postoji
        return ZADANI
    return parametri_iz_json(v.parametri) if v else ZADANI


def razlike(staro: Parametri, novo: Parametri) -> list[dict]:
    return [{"parametar": f.name, "staro": getattr(staro, f.name), "novo": getattr(novo, f.name)}
            for f in fields(Parametri) if getattr(staro, f.name) != getattr(novo, f.name)]


# --- probni račun (čiste funkcije, bez baze) ---------------------------------------------------------
def primjeri(primke: list[dict], visi: set[tuple[int, int]], odluke: list[dict] | None = None) -> list[dict]:
    """Stavke kojima znamo ishod: [{red, istina, izvor}] poredano po datumu.
    `visi` = (primka_id, idx) stavki koje još vise; `odluke` = [{primka_id, idx, istina}] (samo provjerene)."""
    redovi = redovi_iz_primki(primke)
    stavke = {p["id"]: p.get("stavke") or [] for p in primke}
    po_kljucu = {(r["primka_id"], r["idx"]): r for r in redovi}
    izlaz: dict[tuple[int, int], dict] = {}
    for k, r in po_kljucu.items():
        s = stavke[k[0]][k[1]]
        na_nalog = sum(_kol(x.get("kolicina")) for x in (s.get("razduzenja") or [])
                       if isinstance(x, dict) and x.get("gb") and x.get("nalog_id"))
        if na_nalog >= 0.5 * r["primljeno"]:
            istina = "nalog"                # RN točno zna na koji nalog je otišla
        elif k in visi and r["skladiste"]:
            istina = "polica"               # označeno „skladište“ i stoji
        else:
            continue
        izlaz[k] = {"red": r, "istina": istina, "izvor": "povijest"}
    for o in odluke or []:
        k = (o["primka_id"], o["idx"])
        if k in po_kljucu and o.get("istina") in ("nalog", "polica", "sumnjivo"):
            izlaz[k] = {"red": po_kljucu[k], "istina": o["istina"], "izvor": "odluka"}
    return sorted(izlaz.values(), key=lambda x: (x["red"]["datum"], x["red"]["primka_id"], x["red"]["idx"]))


def poklapanje(uzorci: list[dict], primke_po_id: dict, nalozi_po_gb: dict, parametri: Parametri,
               izuzmi: frozenset | None = None) -> tuple[float, float]:
    """(poklapanje %, udio „neutralnih“ %). Neutralno = stavka koja se ne boduje: upozorenje na grešku na stavki
    s povijesnim ishodom (stavka s krivom jedinicom može kasnije ipak biti izdana). `izuzmi` = fiksni skup
    (primka_id, idx) koji se ne boduje bez obzira što pravila sad kažu; None = računa se iz ovih pragova."""
    if not uzorci:
        return 0.0, 0.0
    pred = predlozi([u["red"] for u in uzorci], primke_po_id, nalozi_po_gb, None, parametri)
    po = {(p["primka_id"], p["idx"]): p["vrsta"] for p in pred}
    ok = bodovano = neutralno = 0
    for u in uzorci:
        k = (u["red"]["primka_id"], u["red"]["idx"])
        v = po.get(k)
        if (k in izuzmi) if izuzmi is not None else (v == "sumnjivo" and u["izvor"] == "povijest"):
            neutralno += 1
            continue
        bodovano += 1
        ok += v == u["istina"]
    return (round(100.0 * ok / bodovano, 2) if bodovano else 0.0), round(100.0 * neutralno / len(uzorci), 2)


def isprobaj(uzorci: list[dict], primke_po_id: dict, nalozi_po_gb: dict, pocetni: Parametri) -> dict:
    """Pomiče pragove jedan po jedan (najviše 3 kruga) i odlučuje hoće li se promjena primijeniti.
    Vrati {novi, prije, poslije, promjene, primijenjeno, razlog_hr, razlog_en, holdout_prije, holdout_poslije}."""
    n = len(uzorci)
    if n < MIN_UZORAKA:
        return {"novi": pocetni, "prije": None, "poslije": None, "promjene": [], "primijenjeno": False,
                "razlog_hr": f"Premalo podataka za učenje ({n} stavki s poznatim ishodom, treba ≥ {MIN_UZORAKA}).",
                "razlog_en": f"Not enough data to learn from ({n} lines with a known outcome, need ≥ {MIN_UZORAKA})."}

    # Stavke koje dosadašnja pravila označe kao grešku ne boduju se NI ZA JEDNU kandidatsku postavku:
    # ni „odznačavanje“ ni „označavanje“ povijesnih stavki ne smije dizati poklapanje.
    pred0 = predlozi([u["red"] for u in uzorci], primke_po_id, nalozi_po_gb, None, pocetni)
    izuzmi = frozenset((p["primka_id"], p["idx"]) for p, u in zip(pred0, uzorci)
                       if p["vrsta"] == "sumnjivo" and u["izvor"] == "povijest")

    def ocjena(par: Parametri, skup: list[dict] = uzorci) -> float:
        return poklapanje(skup, primke_po_id, nalozi_po_gb, par, izuzmi)[0]

    prije = ocjena(pocetni)
    trenutni, trenutni_pct = pocetni, prije
    for _ in range(3):
        bolje = False
        for ime, vrijednosti in MREZA.items():
            najbolja = (trenutni_pct, getattr(trenutni, ime))
            for v in vrijednosti:
                if v == getattr(trenutni, ime):
                    continue
                pct = ocjena(replace(trenutni, **{ime: v}))
                if pct > najbolja[0] + 1e-9:
                    najbolja = (pct, v)
            if najbolja[1] != getattr(trenutni, ime):
                trenutni, trenutni_pct, bolje = replace(trenutni, **{ime: najbolja[1]}), najbolja[0], True
        if not bolje:
            break

    poslije = trenutni_pct
    promjene = razlike(pocetni, trenutni)
    rez = {"novi": pocetni, "prije": prije, "poslije": poslije, "promjene": promjene, "primijenjeno": False}
    if not promjene:
        rez.update(razlog_hr="Nijedna promjena pragova ne diže poklapanje — ostaje kako jest.",
                   razlog_en="No threshold change raises the match rate — staying as is.")
        return rez
    dobitak = round(poslije - prije, 2)
    if dobitak < MIN_DOBITAK:
        rez.update(razlog_hr=f"Odbačeno: najbolja promjena diže poklapanje samo {dobitak:g} boda (treba ≥ {MIN_DOBITAK:g}).",
                   razlog_en=f"Rejected: the best change raises the match rate by only {dobitak:g} points (need ≥ {MIN_DOBITAK:g}).")
        return rez
    hold = uzorci[int(n * (1 - HOLDOUT)):]
    h_prije, h_poslije = ocjena(pocetni, hold), ocjena(trenutni, hold)
    rez.update(holdout_prije=h_prije, holdout_poslije=h_poslije)
    if h_poslije + 1e-9 < h_prije:
        rez.update(razlog_hr=f"Odbačeno: na najnovijih {int(HOLDOUT * 100)} % primki bi poklapanje palo ({h_prije:g} % → {h_poslije:g} %).",
                   razlog_en=f"Rejected: on the newest {int(HOLDOUT * 100)} % of receipts the match rate would drop ({h_prije:g} % → {h_poslije:g} %).")
        return rez
    rez.update(novi=trenutni, primijenjeno=True,
               razlog_hr=f"Primijenjeno: poklapanje {prije:g} % → {poslije:g} % (+{dobitak:g} boda) na {n} stavki.",
               razlog_en=f"Applied: match rate {prije:g} % → {poslije:g} % (+{dobitak:g} points) on {n} lines.")
    return rez


# --- baza ----------------------------------------------------------------------------------------------
def ucitaj(db, danas: date | None = None, stanje=True) -> dict | None:
    """Podaci za probni račun iz žive baze; None ako Apross nije dostupan (bez njega ishod nije pouzdan)."""
    from .izdatnice_auto import gb_kljuc
    from .models import Nalog, NeizdanoPrijedlog, Primka
    from .neizdano import neizdani_dijelovi

    rez = neizdani_dijelovi(db, danas, stanje)
    if not rez["apross"]:
        return None
    visi = {(r["primka_id"], r["idx"]) for r in rez["redovi"]}
    primke = []
    for p in db.query(Primka).all():
        if p.je_storno or p.duplikat_od_id:
            continue
        primke.append({"id": p.id, "datum": p.datum or (p.kreiran.date() if p.kreiran else None),
                       "stavke": p.stavke or [], "upisao": None, "dobavljac": p.dobavljac,
                       "broj_otpremnice": p.broj_otpremnice})
    po_gb: dict[str, list[dict]] = defaultdict(list)
    for n in db.query(Nalog).order_by(Nalog.kreiran.desc(), Nalog.id.desc()).all():
        if n.vozilo and n.vozilo.gb:
            po_gb[gb_kljuc(n.vozilo.gb)].append(
                {"id": n.id, "broj": n.broj, "status": getattr(n.status, "value", str(n.status)),
                 "kreiran": n.kreiran.date().isoformat() if n.kreiran else ""})
    odluke, odbaceno = [], 0
    for p in db.query(NeizdanoPrijedlog).filter(NeizdanoPrijedlog.stanje != "ceka").all():
        if p.provjera != "provjereno":
            odbaceno += 1          # ne slaže se s podacima ili je „na provjeri" → ne uči se iz toga
            continue
        istina = {"kriva": "sumnjivo"}.get(p.odluka_vrsta, p.odluka_vrsta)
        odluke.append({"primka_id": p.primka_id, "idx": p.idx, "istina": istina})
    return {"primke": primke, "visi": visi, "nalozi": po_gb, "odluke": odluke, "odbaceno": odbaceno}


def _postavka(db, kljuc: str) -> str:
    from .models import Postavka
    p = db.get(Postavka, kljuc)
    return (p.vrijednost or "").strip() if p and p.vrijednost is not None else ""


def _postavi(db, kljuc: str, vrijednost: str) -> None:
    from .models import Postavka
    p = db.get(Postavka, kljuc)
    if p:
        p.vrijednost = vrijednost
    else:
        db.add(Postavka(kljuc=kljuc, vrijednost=vrijednost))


def zatrazi(db) -> None:
    """Poziva se nakon klika ✅/✏️: samo zapamti da treba preračunati (noću). Ne commita."""
    try:
        _postavi(db, K_ZAHTJEV, datetime.now(timezone.utc).isoformat())
    except Exception:  # noqa: BLE001 — klik skladištara nikad ne smije pasti zbog učenja
        log.exception("samoučenje: zahtjev nije zapisan")


def _zapisi(db, izvor: str, pocetni: Parametri, r: dict, n: int, n_odluke: int, odbaceno: int):
    from .models import SamoucenjeVerzija
    novi = r["novi"] if r["primijenjeno"] else pocetni
    if r["primijenjeno"]:
        db.query(SamoucenjeVerzija).filter(SamoucenjeVerzija.aktivna.is_(True)).update({"aktivna": False})
    v = SamoucenjeVerzija(
        izvor=izvor, parametri=json.dumps(asdict(novi)), prethodni=json.dumps(asdict(pocetni)),
        promjene=json.dumps(r["promjene"], ensure_ascii=False), poklapanje_prije=r["prije"],
        poklapanje_poslije=r["poslije"], uzoraka=n, uzoraka_odluke=n_odluke, odbaceno_odluka=odbaceno,
        primijenjeno=r["primijenjeno"], aktivna=r["primijenjeno"],
        razlog_hr=r["razlog_hr"], razlog_en=r["razlog_en"])
    db.add(v)
    return v


def pokreni(db, izvor: str = "noc", danas: date | None = None, stanje=True):
    """Jedan krug samoučenja. Vrati zapis `SamoucenjeVerzija` (ili None ako Apross nije dostupan)."""
    pod = ucitaj(db, danas, stanje)
    if pod is None:
        log.info("samoučenje: Apross nedostupan — preskačem krug")
        return None
    po_id = {p["id"]: {"datum": p["datum"], "stavke": p["stavke"]} for p in pod["primke"]}
    uz = primjeri(pod["primke"], pod["visi"], pod["odluke"])
    pocetni = aktivni_parametri(db)
    r = isprobaj(uz, po_id, pod["nalozi"], pocetni)
    v = _zapisi(db, izvor, pocetni, r, len(uz), sum(1 for u in uz if u["izvor"] == "odluka"), pod["odbaceno"])
    _postavi(db, K_ZADNJI, datetime.now(timezone.utc).isoformat())
    db.commit()
    log.info("samoučenje (%s): %s", izvor, r["razlog_hr"])
    return v


def vrati(db, verzija_id: int):
    """Vrati pragove na one iz verzije `verzija_id` (nova verzija u povijesti, ništa se ne briše)."""
    from .models import SamoucenjeVerzija
    cilj = db.get(SamoucenjeVerzija, verzija_id)
    if not cilj:
        return None
    trenutni = aktivni_parametri(db)
    novi = parametri_iz_json(cilj.parametri)
    db.query(SamoucenjeVerzija).filter(SamoucenjeVerzija.aktivna.is_(True)).update({"aktivna": False})
    v = SamoucenjeVerzija(
        izvor="vracanje", parametri=json.dumps(asdict(novi)), prethodni=json.dumps(asdict(trenutni)),
        promjene=json.dumps(razlike(trenutni, novi), ensure_ascii=False), primijenjeno=True, aktivna=True,
        razlog_hr=f"Vraćeno na pragove iz verzije #{cilj.id}.", razlog_en=f"Restored the thresholds from version #{cilj.id}.")
    db.add(v)
    db.commit()
    return v


# --- noćna petlja ---------------------------------------------------------------------------------------
def _hr_now():
    from .routers.plan import _hr_now as hr
    return hr()


def _treba(db, sada_utc: datetime) -> bool:
    zadnji, zahtjev = _postavka(db, K_ZADNJI), _postavka(db, K_ZAHTJEV)
    if not zadnji:
        return True
    if zahtjev and zahtjev > zadnji:
        return True
    try:
        return sada_utc - datetime.fromisoformat(zadnji) >= timedelta(days=NAJVISE_DANA)
    except ValueError:
        return True


def _tik(db, hr=None, sada_utc: datetime | None = None):
    from .config import settings
    if settings.demo:
        return None
    hr = hr or _hr_now()
    if not (hr.hour >= NOC_OD or hr.hour < NOC_DO):
        return None
    if not _treba(db, sada_utc or datetime.now(timezone.utc)):
        return None
    return pokreni(db, "noc")


def _krug():
    from .database import SessionLocal
    with SessionLocal() as db:
        return _tik(db)


async def petlja() -> None:
    log.info("Samoučenje prijedloga skladišta pokrenuto (noću %d–%d h).", NOC_OD, NOC_DO)
    while True:
        try:
            await asyncio.to_thread(_krug)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — ne ruši petlju
            log.warning("Samoučenje — iznimka: %s", e)
        await asyncio.sleep(_INTERVAL)


# --- izvještaj za Flotu ------------------------------------------------------------------------------------
def _verzija_out(v) -> dict:
    try:
        promjene = json.loads(v.promjene) if v.promjene else []
    except ValueError:
        promjene = []
    for p in promjene:
        hr, en = NAZIVI.get(p["parametar"], (p["parametar"], p["parametar"]))
        p["naziv_hr"], p["naziv_en"] = hr, en
    return {"id": v.id, "kreirano": v.kreirano.isoformat() if v.kreirano else None, "izvor": v.izvor,
            "primijenjeno": bool(v.primijenjeno), "aktivna": bool(v.aktivna),
            "poklapanje_prije_pct": v.poklapanje_prije, "poklapanje_poslije_pct": v.poklapanje_poslije,
            "uzoraka": v.uzoraka, "uzoraka_odluke": v.uzoraka_odluke, "odbaceno_odluka": v.odbaceno_odluka,
            "promjene": promjene, "razlog": {"hr": v.razlog_hr, "en": v.razlog_en}}


def izvjestaj(db, zadnjih: int = 20) -> dict:
    from .models import SamoucenjeVerzija
    sve = db.query(SamoucenjeVerzija).order_by(SamoucenjeVerzija.id.desc()).limit(zadnjih).all()
    aktivna = aktivna_verzija(db)
    par = aktivni_parametri(db)
    zadnja = sve[0] if sve else None
    trenutno = None
    if zadnja is not None:
        trenutno = zadnja.poklapanje_poslije if zadnja.primijenjeno else zadnja.poklapanje_prije
    zadnji, zahtjev = _postavka(db, K_ZADNJI), _postavka(db, K_ZAHTJEV)
    naucilo = []
    for v in sve:
        if v.primijenjeno and v.izvor != "vracanje":
            for p in _verzija_out(v)["promjene"]:
                naucilo.append({
                    "verzija": v.id, "kreirano": v.kreirano.isoformat() if v.kreirano else None,
                    "hr": f"{p['naziv_hr']}: {p['staro']:g} → {p['novo']:g} (poklapanje {v.poklapanje_prije:g} % → {v.poklapanje_poslije:g} %)",
                    "en": f"{p['naziv_en']}: {p['staro']:g} → {p['novo']:g} (match rate {v.poklapanje_prije:g} % → {v.poklapanje_poslije:g} %)"})
    return {
        "generirano": datetime.now(timezone.utc).isoformat(),
        "okvir": {
            "hr": "Pragovi pravila prijedloga skladišta uče se noću (22–05 h) probnim računom nad povijesnim primkama; "
                  "nova postavka se primjenjuje samo ako diže poklapanje za ≥ 2 boda. Ništa se ne knjiži ni razdužuje bez osobe.",
            "en": "The warehouse-suggestion thresholds are learned at night (22–05 h) by a dry run over historical receipts; "
                  "a new setting is applied only if it raises the match rate by ≥ 2 points. Nothing is booked or issued without a person."},
        "poklapanje_pct": trenutno,
        "aktivna_verzija": aktivna.id if aktivna else None,
        "parametri": [{"kljuc": f.name, "naziv": {"hr": NAZIVI[f.name][0], "en": NAZIVI[f.name][1]},
                       "vrijednost": getattr(par, f.name), "zadano": getattr(ZADANI, f.name),
                       "dopusteno": list(MREZA[f.name])} for f in fields(Parametri)],
        "zadnje_pokretanje": zadnji or None,
        "zahtjev_ceka": bool(zahtjev and (not zadnji or zahtjev > zadnji)),
        "sljedece_pokretanje": {"hr": f"noću {NOC_OD}–{NOC_DO} h", "en": f"at night {NOC_OD}–{NOC_DO} h"},
        "naucilo": naucilo,
        "povijest": [_verzija_out(v) for v in sve],
    }
