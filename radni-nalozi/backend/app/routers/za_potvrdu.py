"""Skladište → „Za potvrdu" (Toni 14.12.2026.): sustav predloži kamo je otišla svaka stavka
koja visi u „Ušlo, nije izašlo", a skladištar jednim dodirom potvrdi (✅) ili ispravi (✏️).

Ništa se ne briše i ne mijenja bez osobe. ✅ „nalog" razdužuje stavku na predloženi nalog
(izdatnica → postojeće automatsko slanje u Apross kad nalog bude gotov), ✅ „polica" samo
bilježi da je roba na polici, ✏️ upiše što je stvarno. Ispravak „na policu" postaje pravilo
po šifri artikla za sve iduće stavke. Logika prijedloga: app/neizdano_prijedlozi.py.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import samoucenje
from ..auth import zahtijevaj_uloge
from ..database import get_db
from ..models import Korisnik, NeizdanoPrijedlog, PraviloNeizdano, Primka, Uloga

router = APIRouter(prefix="/skladiste/za-potvrdu", tags=["za-potvrdu"])
skladiste = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)

_VRSTE_ISPRAVKA = ("nalog", "polica", "kriva")


def _now():
    return datetime.now(timezone.utc)


def _raspored(p: NeizdanoPrijedlog) -> list[dict]:
    try:
        return json.loads(p.raspored) if p.raspored else []
    except ValueError:
        return []


def _kandidati(p: NeizdanoPrijedlog) -> list[dict]:
    try:
        return json.loads(p.kandidati) if p.kandidati else []
    except ValueError:
        return []


def sinkroniziraj(db: Session) -> tuple[dict, int]:
    """Stvori prijedlog za svaku stavku koja visi, osvježi one koji još čekaju i makni one
    čije stavke više ne vise (čekaju = nitko ništa nije odlučio). Vrati ({ključ: red}, novih)."""
    from ..neizdano_prijedlozi import izgradi_s_redovima
    pred, redovi = izgradi_s_redovima(db)
    rd = {(r["primka_id"], r["idx"]): r for r in redovi}
    postoji = {(p.primka_id, p.idx): p for p in db.query(NeizdanoPrijedlog).all()}
    novih = 0
    for x in pred:
        k = (x["primka_id"], x["idx"])
        p = postoji.get(k)
        sirov = json.dumps(x.get("raspored") or [], ensure_ascii=False) if x.get("raspored") else None
        kand = json.dumps(x.get("kandidati") or [], ensure_ascii=False) if x.get("kandidati") else None
        if p is None:
            db.add(NeizdanoPrijedlog(primka_id=x["primka_id"], idx=x["idx"], vrsta=x["vrsta"],
                                     pouzdanost=x["pouzdanost"], razlog=x["razlog"], tekst=x["tekst"],
                                     tekst_en=x.get("tekst_en"), raspored=sirov, kandidati=kand))
            novih += 1
        elif p.stanje == "ceka":
            p.vrsta, p.pouzdanost, p.razlog = x["vrsta"], x["pouzdanost"], x["razlog"]
            p.tekst, p.tekst_en, p.raspored, p.kandidati = x["tekst"], x.get("tekst_en"), sirov, kand
    for k, p in postoji.items():
        if p.stanje == "ceka" and k not in rd:
            db.delete(p)
    db.commit()
    return rd, novih


def _stavka_out(p: NeizdanoPrijedlog, r: dict | None) -> dict:
    return {
        "id": p.id, "primka_id": p.primka_id, "idx": p.idx, "vrsta": p.vrsta,
        "pouzdanost": p.pouzdanost, "razlog": p.razlog, "tekst": p.tekst, "tekst_en": p.tekst_en,
        "greska_unosa": p.vrsta == "sumnjivo" and p.razlog in ("jedinica", "dvaput"),
        "raspored": _raspored(p), "kandidati": _kandidati(p), "stanje": p.stanje,
        "odluka_vrsta": p.odluka_vrsta, "odluka_gb": p.odluka_gb, "odluka_napomena": p.odluka_napomena,
        "odlucio": (p.odlucio.ime if p.odlucio else None),
        "odlucio_vrijeme": p.odlucio_vrijeme.isoformat() if p.odlucio_vrijeme else None,
        "artikl": (r.get("artikl") if r else p.artikl_snimka), "sifra": r.get("sifra") if r else None,
        "dobavljac": r.get("dobavljac") if r else None, "datum": r.get("datum") if r else None,
        "dani": r.get("dani") if r else None, "broj_otpremnice": r.get("broj_otpremnice") if r else None,
        "jedinica": r.get("jedinica") if r else None, "primljeno": r.get("primljeno") if r else None,
        "neizdano": r.get("neizdano") if r else None, "cijena": r.get("cijena") if r else None,
        "iznos": (r.get("iznos") if r else p.iznos_snimka),
    }


@router.get("")
def popis(stanje: str = Query(default="ceka", pattern="^(ceka|odluceno|sve)$"),
          vrsta: str = Query(default="", max_length=20),
          pouzdanost: str = Query(default="", max_length=10),
          limit: int = Query(default=300, ge=1, le=1000),
          _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    rd, _novih = sinkroniziraj(db)
    sve = db.query(NeizdanoPrijedlog).all()
    sazetak: dict = {"ceka": {"n": 0, "eur": 0.0}, "odluceno": {"n": 0, "eur": 0.0},
                     "po_vrsti": {}, "po_pouzdanosti": {}}
    izlaz = []
    for p in sve:
        r = rd.get((p.primka_id, p.idx))
        eur = ((r.get("iznos") if r else p.iznos_snimka) or 0.0)
        grupa = "ceka" if p.stanje == "ceka" else "odluceno"
        sazetak[grupa]["n"] += 1
        sazetak[grupa]["eur"] += eur
        if p.stanje == "ceka":
            for kljuc, ime in ((p.vrsta, "po_vrsti"), (p.pouzdanost, "po_pouzdanosti")):
                e = sazetak[ime].setdefault(kljuc, {"n": 0, "eur": 0.0})
                e["n"] += 1
                e["eur"] += eur
        if stanje == "ceka" and p.stanje != "ceka":
            continue
        if stanje == "odluceno" and p.stanje == "ceka":
            continue
        if vrsta and p.vrsta != vrsta:
            continue
        if pouzdanost and p.pouzdanost != pouzdanost:
            continue
        izlaz.append(_stavka_out(p, r))
    # Prvo greške u podacima primke (krivo upisana jedinica, moguće dvaput upisano), zatim ostale
    # sumnjive, pa najveći iznos (Toni/dispečer 14.12.2026.: ulje 410 kom, akumulatori).
    izlaz.sort(key=lambda x: (not x["greska_unosa"], x["vrsta"] != "sumnjivo", -(x["iznos"] or 0)))
    for g in ("ceka", "odluceno"):
        sazetak[g]["eur"] = round(sazetak[g]["eur"], 2)
    for ime in ("po_vrsti", "po_pouzdanosti"):
        for e in sazetak[ime].values():
            e["eur"] = round(e["eur"], 2)
    return {"sazetak": sazetak, "stavke": izlaz[:limit], "ukupno": len(izlaz)}


def _dohvati(db: Session, pid: int) -> NeizdanoPrijedlog:
    p = db.get(NeizdanoPrijedlog, pid)
    if not p:
        raise HTTPException(status_code=404, detail="Prijedlog ne postoji")
    if p.stanje != "ceka":
        raise HTTPException(status_code=409, detail="O ovom prijedlogu je već odlučeno.")
    return p


def _red(db: Session, p: NeizdanoPrijedlog) -> dict | None:
    from ..neizdano import neizdani_dijelovi
    for r in neizdani_dijelovi(db)["redovi"]:
        if r["primka_id"] == p.primka_id and r["idx"] == p.idx:
            return r
    return None


def _ostalo(db: Session, p: NeizdanoPrijedlog) -> float:
    r = _red(db, p)
    return float(r["neizdano"] or 0) if r else 0.0


def _snimi(db: Session, p: NeizdanoPrijedlog) -> None:
    """Zapamti što je stavka bila prije odluke (poslije razduženja nestaje s popisa)."""
    r = _red(db, p)
    if r:
        p.artikl_snimka, p.iznos_snimka = (r.get("artikl") or "")[:300], r.get("iznos")


def _razduzi(db: Session, p: NeizdanoPrijedlog, dijelovi: list[tuple], korisnik: Korisnik) -> None:
    """`dijelovi`: [(gb, količina)] ili [(gb, količina, nalog_id)] — s nalog_id ide na TAJ nalog."""
    from ..izdatnice_auto import razduzi_na_nalog
    prim = db.get(Primka, p.primka_id)
    if not prim:
        raise HTTPException(status_code=404, detail="Primka ne postoji")
    ostalo = _ostalo(db, p)
    if ostalo <= 0:
        raise HTTPException(status_code=409, detail="Ta stavka više ne visi — osvježi popis.")
    _snimi(db, p)
    for dio in dijelovi:
        gb, kol = dio[0], dio[1]
        nalog_id = dio[2] if len(dio) > 2 else None
        kol = min(kol, ostalo)
        if kol <= 0:
            continue
        try:
            razduzi_na_nalog(db, prim, p.idx, gb, kol, korisnik, nalog_id)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        ostalo -= kol


def _ocijeni(db: Session, p: NeizdanoPrijedlog, odluka: str, gb: str | None, red: dict | None) -> None:
    """Odgovor osobe se provjerava na stvarnim podacima (pravilo Tonija 14.12.2026.) i rezultat
    sprema uz odluku: provjereno | na_provjeri | ne_slaze_se (+ razlog s brojkama, HR i EN).
    Čitaju ga Flota OS (Automatika) i skladištar."""
    za_gb = list((red or {}).get("za_gb") or [])
    prijedlog_gb = {str(x.get("gb")) for x in _raspored(p) if x.get("gb")}

    def spremi(st: str, hr: str, en: str) -> None:
        p.provjera, p.provjera_hr, p.provjera_en = st, hr, en

    if odluka == "nalog":
        from ..models import Izdatnica
        izd = (db.query(Izdatnica).filter(Izdatnica.primka_id == p.primka_id, Izdatnica.primka_idx == p.idx)
               .order_by(Izdatnica.id.desc()).first())
        if gb and za_gb and gb not in {g.upper() for g in za_gb} and gb not in prijedlog_gb:
            spremi("ne_slaze_se",
                   f"Primka je naručena za GB {', '.join(za_gb)}, a odgovor kaže GB {gb}.",
                   f"The receipt was ordered for GB {', '.join(za_gb)}, but the answer says GB {gb}.")
        elif izd:
            gdje_hr, gdje_en = (("na nalogu", "on the work order") if izd.nalog_id
                                else ("bez naloga — čeka slanje", "without a work order — waiting to be sent"))
            spremi("provjereno", f"Izdatnica #{izd.id} stvorena {gdje_hr} (GB {izd.vozilo_gb}, {izd.kolicina:g} {izd.jmj}).",
                   f"Issue slip #{izd.id} created {gdje_en} (GB {izd.vozilo_gb}, {izd.kolicina:g} {izd.jmj}).")
        else:
            spremi("na_provjeri", "Razduženje na nalog nije pronađeno u izdatnicama.",
                   "The issue to the work order was not found among the issue slips.")
    elif odluka == "polica":
        if za_gb and p.vrsta == "nalog":
            spremi("ne_slaze_se",
                   f"Primka je naručena za GB {', '.join(za_gb)} (postoji nalog), a odgovor kaže: na polici.",
                   f"The receipt was ordered for GB {', '.join(za_gb)} (a work order exists), but the answer says: on the shelf.")
        elif red and red.get("izvor") == "apross":
            spremi("provjereno", f"Apross potvrđuje zalihu: {red.get('neizdano'):g} {red.get('jedinica') or 'kom'}.",
                   f"Apross confirms the stock: {red.get('neizdano'):g} {red.get('jedinica') or 'pcs'}.")
        else:
            spremi("na_provjeri", "Apross ne potvrđuje zalihu za ovu stavku (nije vezana na Apross primku).",
                   "Apross does not confirm stock for this line (not linked to an Apross receipt).")
    elif odluka == "sumnjivo":
        spremi("na_provjeri", "Potvrđeno da je unos sumnjiv; primka još nije ispravljena.",
               "Confirmed that the entry is suspicious; the receipt has not been corrected yet.")
    else:  # kriva
        spremi("na_provjeri", "Primka označena kao krivo upisana; ispravak čeka.",
               "Receipt flagged as wrongly entered; the correction is pending.")


@router.post("/{pid}/potvrdi")
def potvrdi(pid: int, korisnik: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """✅ Dobro. „nalog" → razduži na predložene naloge (izdatnica); „polica"/„sumnjivo" → samo zabilježi."""
    p = _dohvati(db, pid)
    red = _red(db, p)
    if p.vrsta == "nalog":
        dijelovi = [(x["gb"], float(x.get("kolicina") or 0), x["nalog_id"]) for x in _raspored(p) if x.get("nalog_id")]
        if not dijelovi or any(not x.get("nalog_id") for x in _raspored(p)):
            raise HTTPException(status_code=400, detail="Za neki GB nema radnog naloga — ispravi (✏️).")
        _razduzi(db, p, dijelovi, korisnik)
    else:
        _snimi(db, p)
    p.stanje, p.odluka_vrsta = "potvrdjeno", p.vrsta
    p.odlucio_id, p.odlucio_vrijeme = korisnik.id, _now()
    _ocijeni(db, p, p.vrsta, None, red)
    samoucenje.zatrazi(db)   # samo bilješka; učenje ide noću
    db.commit()
    return {"ok": True, "stanje": p.stanje}


class IspravakIn(BaseModel):
    vrsta: str                    # nalog | polica | kriva
    gb: str | None = None         # za „nalog"
    nalog_id: int | None = None   # za „nalog": točno taj nalog (kandidat „na koje je vozilo otišlo")
    napomena: str | None = None


@router.post("/{pid}/ispravi")
def ispravi(pid: int, podaci: IspravakIn, korisnik: Korisnik = Depends(skladiste),
            db: Session = Depends(get_db)):
    """✏️ Ispravi: osoba kaže što je stvarno. „nalog" + GB → razduži na taj nalog; „polica" → na
    policu (+ pravilo za tu šifru); „kriva" → primka je pogrešno upisana (samo bilješka)."""
    if podaci.vrsta not in _VRSTE_ISPRAVKA:
        raise HTTPException(status_code=400, detail="Neispravna vrsta ispravka.")
    p = _dohvati(db, pid)
    napomena = (podaci.napomena or "").strip()[:500] or None
    provjera = None
    red = _red(db, p)
    gb = (podaci.gb or "").strip().upper() or None
    if podaci.vrsta == "nalog":
        if not gb:
            raise HTTPException(status_code=400, detail="Upiši garažni broj (GB).")
        _razduzi(db, p, [(gb, _ostalo(db, p), podaci.nalog_id)], korisnik)
    else:
        if podaci.vrsta == "kriva" and not napomena:
            raise HTTPException(status_code=400, detail="Napiši što je krivo upisano.")
        _snimi(db, p)
    if podaci.vrsta == "polica":
        prim = db.get(Primka, p.primka_id)
        stavka = (prim.stavke or [])[p.idx] if prim and p.idx < len(prim.stavke or []) else {}
        try:
            sif = int(stavka.get("sifra")) if stavka.get("sifra") not in (None, "") else None
        except (TypeError, ValueError):
            sif = None
        if sif and not db.query(PraviloNeizdano).filter(PraviloNeizdano.sifra == sif).first():
            # Odgovor osobe NIJE pravilo naslijepo: prvo provjera na stvarnim podacima (Apross zaliha).
            from ..neizdano import neizdani_dijelovi
            from ..neizdano_prijedlozi import provjeri_polica
            st, hr, en = provjeri_polica(neizdani_dijelovi(db)["redovi"], sif)
            db.add(PraviloNeizdano(sifra=sif, vrsta="polica", kreirao_id=korisnik.id,
                                   opis_hr="ova šifra ide na policu (zaliha)",
                                   opis_en="this item code goes on the shelf (stock)",
                                   stanje=st, provjera_hr=hr, provjera_en=en))
            provjera = {"stanje": st, "tekst": hr, "tekst_en": en}
    p.stanje, p.odluka_vrsta, p.odluka_gb, p.odluka_napomena = "ispravljeno", podaci.vrsta, gb, napomena
    p.odlucio_id, p.odlucio_vrijeme = korisnik.id, _now()
    _ocijeni(db, p, podaci.vrsta, gb, red)
    samoucenje.zatrazi(db)   # samo bilješka; učenje ide noću
    db.commit()
    return {"ok": True, "stanje": p.stanje, "provjera": provjera}


@router.get("/pravila")
def pravila(_: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Naučena pravila iz ispravaka i je li svako provjereno na podacima (provjereno | na_provjeri)."""
    return [{"sifra": r.sifra, "vrsta": r.vrsta, "opis": r.opis_hr, "stanje": r.stanje,
             "provjera": r.provjera_hr, "provjera_en": r.provjera_en,
             "kreirao": r.kreirao.ime if getattr(r, "kreirao", None) else None,
             "kreiran": r.kreiran.isoformat() if r.kreiran else None}
            for r in db.query(PraviloNeizdano).order_by(PraviloNeizdano.id).all()]
