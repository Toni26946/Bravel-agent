"""Flota OS → stranica AUTOMATIKA: što automatika Radnih naloga radi i kako na nju odgovaraju djelatnici
(Toni 14.12.2026.). SAMO ČITANJE, SAMO servisni ključ (zaglavlje `X-Servis-Kljuc`, fly secret SERVIS_KLJUC —
isti kojim Flota već čita RN).

`GET /api/flota/automatika?tjedana=8` — po osobi: posao, odgovori na prijedloge (✅/✏️ + tekst, datum),
je li odgovor provjeren na podacima (provjereno | na_provjeri | ne_slaze_se + razlog), broj potvrda i
ispravaka, točnost prijedloga i kretanje po tjednima. Danas jedini izvor je Skladište → „Za potvrdu"
(prijedlozi za „Ušlo, nije izašlo"); novi izvori (primke, narudžbe…) dodaju se u `izvori`.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..auth import SERVIS_KORISNIK, trenutni_korisnik
from ..database import get_db
from ..models import Korisnik, NeizdanoPrijedlog, PraviloNeizdano, Uloga

router = APIRouter(prefix="/flota", tags=["flota-automatika"])

# Djelatnici koji se uvijek prikazuju (i bez ijednog odgovora) — Toni 14.12.2026.
_IMENA = ("akshay", "anamarija", "laura", "karthick")
POSAO_ZA_POTVRDU = {
    "hr": "Skladište: prijedlozi kamo je otišla stavka iz „Ušlo, nije izašlo“ (✅ Dobro / ✏️ Ispravi)",
    "en": "Warehouse: suggestions where each item from “Received, not issued” went (✅ Good / ✏️ Fix)",
}
BEZ_POSLA = {
    "hr": "Zasad nema automatiziranog posla u Radnim nalozima",
    "en": "No automated work in Work Orders yet",
}


def _tjedan(d: datetime) -> str:
    dan = d.date() if isinstance(d, datetime) else d
    return (dan - timedelta(days=dan.weekday())).isoformat()   # ponedjeljak tog tjedna


def _pct(a: int, b: int) -> float | None:
    return round(100.0 * a / b, 1) if b else None


@router.get("/automatika")
def automatika(tjedana: int = Query(default=8, ge=1, le=52), zadnjih: int = Query(default=15, ge=0, le=100),
               korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)) -> dict:
    if korisnik.korisnicko_ime != SERVIS_KORISNIK:
        raise HTTPException(status_code=403, detail="Nemate ovlasti")
    odluke = db.query(NeizdanoPrijedlog).filter(NeizdanoPrijedlog.stanje != "ceka").all()
    cekaju = db.query(NeizdanoPrijedlog).filter(NeizdanoPrijedlog.stanje == "ceka").all()
    po_osobi: dict[int, list[NeizdanoPrijedlog]] = defaultdict(list)
    for p in odluke:
        if p.odlucio_id:
            po_osobi[p.odlucio_id].append(p)

    uvjeti = [Korisnik.ime.ilike(f"%{i}%") for i in _IMENA]
    ljudi = (db.query(Korisnik).filter(Korisnik.aktivan.is_(True))
             .filter(or_(Korisnik.id.in_(list(po_osobi) or [0]), Korisnik.uloga == Uloga.skladistar, *uvjeti))
             .order_by(Korisnik.ime).all())
    ljudi = [k for k in ljudi if k.korisnicko_ime != SERVIS_KORISNIK]

    granica = date.today() - timedelta(weeks=tjedana)
    osobe = []
    for k in ljudi:
        moje = sorted(po_osobi.get(k.id, []), key=lambda p: p.odlucio_vrijeme or p.kreiran, reverse=True)
        potvrde = sum(1 for p in moje if p.stanje == "potvrdjeno")
        ispravci = len(moje) - potvrde
        prov = {"provjereno": 0, "na_provjeri": 0, "ne_slaze_se": 0}
        for p in moje:
            prov[p.provjera or "na_provjeri"] = prov.get(p.provjera or "na_provjeri", 0) + 1
        tjedni: dict[str, dict] = {}
        for p in moje:
            d = p.odlucio_vrijeme or p.kreiran
            if d.date() < granica:
                continue
            t = tjedni.setdefault(_tjedan(d), {"tjedan": _tjedan(d), "potvrde": 0, "ispravci": 0})
            t["potvrde" if p.stanje == "potvrdjeno" else "ispravci"] += 1
        for t in tjedni.values():
            t["tocnost_pct"] = _pct(t["potvrde"], t["potvrde"] + t["ispravci"])
        ima_posao = bool(moje) or k.uloga == Uloga.skladistar
        zadnje = []
        for p in moje[:zadnjih]:
            d = p.odlucio_vrijeme or p.kreiran
            zadnje.append({
                "datum": d.isoformat(), "artikl": p.artikl_snimka, "iznos": p.iznos_snimka, "primka_id": p.primka_id,
                "prijedlog": {"vrsta": p.vrsta, "pouzdanost": p.pouzdanost, "razlog": p.razlog,
                              "tekst": p.tekst, "tekst_en": p.tekst_en},
                "odgovor": {"znak": "✅" if p.stanje == "potvrdjeno" else "✏️", "vrsta": p.odluka_vrsta,
                            "gb": p.odluka_gb, "napomena": p.odluka_napomena},
                "provjera": {"stanje": p.provjera or "na_provjeri", "tekst": p.provjera_hr, "tekst_en": p.provjera_en},
            })
        pravila = [{"sifra": r.sifra, "vrsta": r.vrsta, "opis": r.opis_hr, "stanje": r.stanje,
                    "provjera": r.provjera_hr, "provjera_en": r.provjera_en,
                    "kreiran": r.kreiran.isoformat() if r.kreiran else None}
                   for r in db.query(PraviloNeizdano).filter(PraviloNeizdano.kreirao_id == k.id).all()]
        osobe.append({
            "ime": k.ime, "korisnik": k.korisnicko_ime, "uloga": getattr(k.uloga, "value", str(k.uloga)),
            "posao": POSAO_ZA_POTVRDU if ima_posao else BEZ_POSLA,
            "ima_posla": ima_posao,
            "cekaju_ga": len(cekaju) if k.uloga == Uloga.skladistar else 0,   # zajednički red skladišta
            "odluka": len(moje), "potvrde": potvrde, "ispravci": ispravci,
            "tocnost_pct": _pct(potvrde, potvrde + ispravci),
            "provjera": prov, "tjedni": sorted(tjedni.values(), key=lambda t: t["tjedan"]),
            "zadnje": zadnje, "pravila": pravila,
        })

    sve_p, sve_i = sum(o["potvrde"] for o in osobe), sum(o["ispravci"] for o in osobe)
    return {
        "generirano": datetime.now(timezone.utc).isoformat(),
        "izvori": ["skladiste_za_potvrdu"],
        "sazetak": {
            "ceka": len(cekaju), "odluceno": sve_p + sve_i, "potvrde": sve_p, "ispravci": sve_i,
            "tocnost_pct": _pct(sve_p, sve_p + sve_i),
            # Ništa se ne knjiži/razdužuje bez klika osobe → automatika zasad radi 0 % posve sama.
            "sama_pct": 0.0,
            "sama_napomena": "Ništa se ne razdužuje ni knjiži bez potvrde osobe; ‘sama_pct’ raste tek kad pravilo "
                             "prođe provjeru i osoba ga odobri.",
        },
        "osobe": osobe,
    }


@router.get("/primke-greske")
def primke_greske(dana: int = Query(default=60, ge=1, le=365),
                  korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)) -> dict:
    """Brojač grešaka u unosu primki po osobi koja je primku upisala (Flota OS → Automatika, vidi samo Toni).
    SAMO ČITANJE; ništa se ne mijenja i ništa se nikome ne šalje. Servisni ključ kao /automatika."""
    if korisnik.korisnicko_ime != SERVIS_KORISNIK:
        raise HTTPException(status_code=403, detail="Nemate ovlasti")
    from ..primke_greske import slucajevi
    return {"dana": dana, "slucajevi": slucajevi(db, dana),
            "pravila": ["jedinica: količina × cijena nemoguća (npr. ulje u komadima umjesto litara)",
                        "dvaput: isti artikl nedavno već kupljen za vozila u cijeloj količini",
                        "cijena: jedinična cijena odskače ≥ 10× od uobičajene za istu šifru"]}


def _servis(korisnik: Korisnik) -> None:
    if korisnik.korisnicko_ime != SERVIS_KORISNIK:
        raise HTTPException(status_code=403, detail="Nemate ovlasti")


@router.get("/samoucenje")
def samoucenje_stanje(zadnjih: int = Query(default=20, ge=1, le=100),
                      korisnik: Korisnik = Depends(trenutni_korisnik), db: Session = Depends(get_db)) -> dict:
    """Flota OS → kartica NAUČENO: pragovi pravila prijedloga skladišta koje je sustav sam naučio,
    poklapanje prije/poslije i povijest verzija. SAMO ČITANJE, samo servisni ključ."""
    _servis(korisnik)
    from .. import samoucenje
    return samoucenje.izvjestaj(db, zadnjih)


@router.post("/samoucenje/vrati/{verzija_id}")
def samoucenje_vrati(verzija_id: int, korisnik: Korisnik = Depends(trenutni_korisnik),
                     db: Session = Depends(get_db)) -> dict:
    """Vrati pragove na one iz verzije `verzija_id` (nova verzija u povijesti; ništa se ne briše)."""
    _servis(korisnik)
    from .. import samoucenje
    v = samoucenje.vrati(db, verzija_id)
    if v is None:
        raise HTTPException(status_code=404, detail="Verzija ne postoji")
    return {"ok": True, "verzija": v.id, "razlog": {"hr": v.razlog_hr, "en": v.razlog_en}}
