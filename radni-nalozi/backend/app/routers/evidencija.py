"""Evidencija radnog vremena — mjesečna, po radniku i danu.

Skladištar vodi za cijelu ekipu: upiše dolazak (OD) i odlazak (DO), a aplikacija
izračuna redovne i prekovremene sate (standardni dan = 8 h, iznad = prekovremeni).
Umjesto sati dan se može označiti kodom: GO (godišnji), BO (bolovanje),
PD (plaćeni dopust), OD (odjava). Teren se upisuje zasebno (sati na terenu).
"""
import calendar
from datetime import date
from io import BytesIO

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import evidencija_radnici
from ..auth import SERVIS_KORISNIK, je_samo_evidencija, trenutni_korisnik, zahtijevaj_uloge
from ..config import settings
from ..database import get_db
from ..models import EvidencijaRV, Korisnik, PrivatnoUzimanje, Uloga
from ..schemas import (
    EvidencijaDan, EvidencijaMjesec, EvidencijaRadnik, EvidencijaUnos,
    PrivatnoUzimanjeCreate, PrivatnoUzimanjeOut,
)

router = APIRouter(prefix="/evidencija", tags=["evidencija"])

# Evidenciju vode skladištari; voditelj/poslovođa je također vide i uređuju.
evidencija_pristup = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)


def evidencija_citanje(korisnik: Korisnik = Depends(trenutni_korisnik)) -> Korisnik:
    """ČITANJE evidencije (prikaz + Excel): uloge iznad ILI korisnik s modulom „samo evidencija"
    (npr. Sofija — plaće, Toni 09.12.2026.). Takav korisnik NE smije ništa upisivati."""
    if korisnik.uloga in (Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja) or je_samo_evidencija(korisnik):
        return korisnik
    raise HTTPException(status_code=403, detail="Nemate ovlasti za ovu radnju")

KODOVI_ODSUTNOST = {"GO", "BO", "PD", "OD"}   # dan bez sati (odsutnost/odjava)
KODOVI = KODOVI_ODSUTNOST | {"TER"}           # svi dopušteni kodovi (TER = teren)
STANDARDNI_DAN = 8.0  # sati nakon kojih počinju prekovremeni
PRAG_2H = 2.0         # dan se broji u "2h+" ako je prekovremenih ≥ ovoliko sati


def _nisu_radnici() -> set[str]:
    """Korisnička imena koja NISU radnici radione (uprava, korisnici portala) — ne
    pojavljuju se u evidenciji ni u izvozu za obračun (settings.evidencija_bez)."""
    return {u.strip().lower() for u in (settings.evidencija_bez or "").split(",") if u.strip()}


_ORD_ASCII = str.maketrans({
    "č": "c", "ć": "c", "š": "s", "ž": "z", "đ": "d",
    "Č": "c", "Ć": "c", "Š": "s", "Ž": "z", "Đ": "d",
})


def _ord_tokeni(ime: str) -> set[str]:
    return set((ime or "").translate(_ORD_ASCII).lower().replace(".", " ").split())


# Redoslijed prikaza radnika u evidenciji (Tonijev popis). Po jednom razlikovnom
# tokenu imena/prezimena. Radnici kojih nema ovdje idu PRVI (abecedno), pa popis.
_REDOSLIJED = [
    "svecnjak", "kahlina", "bacek", "poslon", "kuzmic", "hasan", "pavliukh", "baranov",
    "borovyk", "liushnenko", "serniak", "elson", "konathukatiil", "ankudy",
    "antony", "gmitrovic", "balasko", "jambrac", "ronquillo", "kovacevic",
    "bahal", "haver", "tsviathcok", "zvonimir", "tunjic", "scancar",
]


def _red_kljuc(k: Korisnik):
    # Radnici kojih NEMA na popisu idu prvi (abecedno), pa onda popis redom.
    t = _ord_tokeni(k.ime)
    for i, tok in enumerate(_REDOSLIJED):
        if tok in t:
            return (1, i, "")
    return (0, 0, (k.ime or "").lower())


def _pocetci() -> dict[str, date]:
    """settings.evidencija_od → {oznaka: datum početka}; neispravni zapisi se preskaču."""
    out: dict[str, date] = {}
    for dio in (settings.evidencija_od or "").split(","):
        if ":" not in dio:
            continue
        oznaka, _, dat = dio.partition(":")
        try:
            out[oznaka.strip().lower()] = date.fromisoformat(dat.strip())
        except ValueError:
            continue
    return out


def _pocetak(k: Korisnik, pocetci: dict[str, date]) -> date | None:
    """Datum početka rada za korisnika (po korisničkom imenu ili tokenu imena), inače None."""
    kor = (k.korisnicko_ime or "").strip().lower()
    tokeni = _ord_tokeni(k.ime)
    for oznaka, d in pocetci.items():
        if oznaka == kor or oznaka in tokeni:
            return d
    return None


def _radnici(db: Session, do_dana: date | None = None, s_upisom: set[int] | None = None) -> list[Korisnik]:
    """Radnici radione koji se vode u evidenciji (oznaka `u_evidenciji`), Tonijevim redoslijedom.

    Pristup portalu NIJE isto što i radnik radione (Toni 17.12.2026.): netko s ulogom
    skladištara/voditelja samo radi uvida u podatke (ured, uprava) ovdje NE ulazi — vidi
    `evidencija_radnici`. Isto vrijedi za izvoz u Excel i za obračun (svi čitaju ovaj popis).
    Servisni (M2M) račun „Flota OS" se izostavlja — nije osoba koja evidentira sate.
    Izostavlja se i uprava / korisnici portala (settings.evidencija_bez, npr. Toni, Velimir).
    Poredak: radnici izvan _REDOSLIJED prvi (abecedno), pa _REDOSLIJED redom.
    """
    bez = _nisu_radnici()
    lista = [
        k for k in (
            db.query(Korisnik)
            .filter(
                Korisnik.aktivan.is_(True),
                Korisnik.uloga != Uloga.vozac,
                Korisnik.korisnicko_ime != SERVIS_KORISNIK,
            )
            .all()
        )
        if evidencija_radnici.u_evidenciji(k)
        and (k.korisnicko_ime or "").strip().lower() not in bez
        and not je_samo_evidencija(k)   # tko evidenciju samo gleda (plaće) nije radnik radione
    ]
    # Tko tek počinje raditi (settings.evidencija_od) ne prikazuje se u mjesecima koji
    # završavaju prije njegovog početka — osim ako u tom mjesecu već ima upisane sate.
    if do_dana is not None:
        pocetci = _pocetci()
        if pocetci:
            upis = s_upisom or set()
            lista = [
                k for k in lista
                if k.id in upis or (p := _pocetak(k, pocetci)) is None or p <= do_dana
            ]
    return sorted(lista, key=_red_kljuc)


def _minute(hhmm: str | None) -> int | None:
    if not hhmm:
        return None
    try:
        h, m = str(hhmm).strip().split(":")
        return int(h) * 60 + int(m)
    except (ValueError, AttributeError):
        return None


def _sati(od: str | None, do: str | None) -> float:
    """Neto sati između OD i DO (ako DO < OD pretpostavi prelazak ponoći)."""
    a, b = _minute(od), _minute(do)
    if a is None or b is None:
        return 0.0
    if b < a:
        b += 24 * 60
    return round(max(0, b - a) / 60.0, 2)


_SUBOTA = 5           # date.weekday(): ponedjeljak=0 … subota=5
_FAKTOR_SUBOTA = 1.5


def _preracun(od: str | None, do: str | None, kod: str | None,
              datum: date | None = None) -> tuple[float, float]:
    """Vrati (redovni, prekovremeni) sate; kod (odsutnost) poništava sate.

    Subota u radioni (Toni, 22.10.2026.): nema prekovremenih — SVI sati su redovni ×1,5
    (7 h → 10,5; 11 h → 16,5). Tako se i SPREMA u bazu (isto kao uvoz iz GS), pa ga
    obračun i prikaz uzimaju 1:1 i nigdje se ne množi drugi put."""
    if kod:
        return 0.0, 0.0
    uk = _sati(od, do)
    if datum is not None and datum.weekday() == _SUBOTA:
        return round(uk * _FAKTOR_SUBOTA, 2), 0.0
    redovni = min(uk, STANDARDNI_DAN)
    prekovremeni = round(max(0.0, uk - STANDARDNI_DAN), 2)
    return round(redovni, 2), prekovremeni


def _prazno(u: EvidencijaUnos) -> bool:
    return not (u.od or u.do or (u.teren or 0) or (u.kod or "").strip() or (u.napomena or "").strip())


@router.get("", response_model=EvidencijaMjesec)
def dohvati_mjesec(
    godina: int = Query(..., ge=2000, le=2100),
    mjesec: int = Query(..., ge=1, le=12),
    _: Korisnik = Depends(evidencija_citanje),
    db: Session = Depends(get_db),
):
    dana = calendar.monthrange(godina, mjesec)[1]
    prvi = date(godina, mjesec, 1)
    zadnji = date(godina, mjesec, dana)

    zapisi = (
        db.query(EvidencijaRV)
        .filter(EvidencijaRV.datum >= prvi, EvidencijaRV.datum <= zadnji)
        .all()
    )
    po_radniku: dict[int, list[EvidencijaRV]] = {}
    for z in zapisi:
        po_radniku.setdefault(z.korisnik_id, []).append(z)

    radnici_out: list[EvidencijaRadnik] = []
    for k in _radnici(db, do_dana=zadnji, s_upisom=set(po_radniku)):
        r = EvidencijaRadnik(korisnik_id=k.id, ime=k.ime, uloga=k.uloga.value, funkcija=k.funkcija)
        for z in po_radniku.get(k.id, []):
            kljuc = z.datum.isoformat()
            r.dani[kljuc] = EvidencijaDan(
                datum=z.datum, od=z.od, do=z.do,
                redovni=z.redovni or 0, prekovremeni=z.prekovremeni or 0,
                teren=z.teren or 0, kod=z.kod, napomena=z.napomena,
            )
            r.redovno += z.redovni or 0
            r.prekovremeni += z.prekovremeni or 0
            r.teren += z.teren or 0
            if (z.redovni or 0) > 0 or (z.prekovremeni or 0) > 0 or (z.teren or 0) > 0:
                r.radni_dani += 1
            if (z.prekovremeni or 0) >= PRAG_2H:
                r.prekovremeni_2h += 1
            if z.kod == "GO":
                r.go += 1
            elif z.kod == "BO":
                r.bo += 1
            elif z.kod == "PD":
                r.pd += 1
        r.redovno = round(r.redovno, 2)
        r.prekovremeni = round(r.prekovremeni, 2)
        r.teren = round(r.teren, 2)
        r.ukupno_redovnih = r.redovno
        radnici_out.append(r)

    return EvidencijaMjesec(godina=godina, mjesec=mjesec, dana_u_mjesecu=dana, radnici=radnici_out)


@router.put("", response_model=EvidencijaDan)
def upsert(podaci: EvidencijaUnos, korisnik: Korisnik = Depends(evidencija_pristup), db: Session = Depends(get_db)):
    if not db.get(Korisnik, podaci.korisnik_id):
        raise HTTPException(status_code=404, detail="Radnik ne postoji")
    kod = (podaci.kod or "").strip().upper() or None
    if kod and kod not in KODOVI:
        raise HTTPException(status_code=400, detail="Nepoznat kod (TER/GO/BO/PD/OD)")

    z = (
        db.query(EvidencijaRV)
        .filter(EvidencijaRV.korisnik_id == podaci.korisnik_id, EvidencijaRV.datum == podaci.datum)
        .first()
    )
    # Prazan unos → obriši postojeći redak (ako ga ima).
    if _prazno(podaci):
        if z:
            db.delete(z)
            db.commit()
        return EvidencijaDan(datum=podaci.datum)

    od = (podaci.od or "").strip() or None
    do = (podaci.do or "").strip() or None
    if kod == "TER":
        # Teren: cijeli odrađeni raspon (od–do) broji se kao teren; bez redovnih/prekovremenih.
        teren = _sati(od, do)
        redovni, prekovremeni = 0.0, 0.0
    elif kod == "OD":
        # Odjava: nema sati ni terena.
        od = do = None
        teren = 0.0
        redovni, prekovremeni = 0.0, 0.0
    else:
        # Prazan kod ILI GO/BO/PD → zadrži odrađene sate. GO/BO/PD se i dalje
        # plaćaju (isto kao redovni), a oznaka služi evidenciji izostanka uz sate.
        teren = 0.0
        redovni, prekovremeni = _preracun(od, do, None, podaci.datum)

    napomena = (podaci.napomena or "").strip() or None

    def _upisi(zapis):
        zapis.od, zapis.do, zapis.teren, zapis.kod = od, do, teren, kod
        zapis.redovni, zapis.prekovremeni = redovni, prekovremeni
        zapis.napomena = napomena

    if not z:
        z = EvidencijaRV(korisnik_id=podaci.korisnik_id, datum=podaci.datum, kreirao_id=korisnik.id)
        db.add(z)
    _upisi(z)
    try:
        db.commit()
    except IntegrityError:
        # Dva spremanja istog NOVOG dana u isto vrijeme (OD pa odmah DO): drugi INSERT
        # padne na uq_evidrv_korisnik_datum → Error 500 (Akshay 09.12.2026.). Redak je
        # upravo upisao prvi zahtjev — dohvati ga i samo ga ažuriraj.
        db.rollback()
        z = (
            db.query(EvidencijaRV)
            .filter(EvidencijaRV.korisnik_id == podaci.korisnik_id, EvidencijaRV.datum == podaci.datum)
            .first()
        )
        if not z:
            raise
        _upisi(z)
        db.commit()
    db.refresh(z)
    return EvidencijaDan(
        datum=z.datum, od=z.od, do=z.do, redovni=z.redovni, prekovremeni=z.prekovremeni,
        teren=z.teren, kod=z.kod, napomena=z.napomena,
    )


def _obr_redovni(dan) -> float:
    """Obračunski REDOVNI sati za jedan dan u radioni (bez koda). Subota je u bazi VEĆ
    spremljena ×1,5 (_preracun), pa se ovdje više ne množi."""
    if dan is None or dan.kod:
        return 0.0
    return float(dan.redovni or 0) if (dan.redovni or 0) > 0 else 0.0


@router.get("/izvoz.xlsx")
def izvoz(
    godina: int = Query(..., ge=2000, le=2100),
    mjesec: int = Query(..., ge=1, le=12),
    _: Korisnik = Depends(evidencija_citanje),
    db: Session = Depends(get_db),
):
    """Mjesečni Excel: redak po radniku, zbirni stupci + po danu OD/DO/redovni/prekovremeni/teren.
    'Redovno' uključuje subotu ×1,5 (isto kao prikaz u aplikaciji)."""
    from openpyxl import Workbook

    podaci = dohvati_mjesec(godina, mjesec, _, db)  # ponovno iskoristi logiku dohvata
    dana = podaci.dana_u_mjesecu

    wb = Workbook()
    ws = wb.active
    ws.title = f"{godina}-{mjesec:02d}"

    zbirni = ["RB", "Radnik", "Redovno", "Prekovremeni", "2h+", "Teren", "Radni dani", "GO", "BO", "PD", "Ukupno redovnih"]
    po_danu = ["OD", "DO", "Redovni", "Prekovremeni", "Teren"]
    zaglavlje1 = list(zbirni) + []
    zaglavlje2 = [""] * len(zbirni)
    for d in range(1, dana + 1):
        zaglavlje1 += [str(d)] + [""] * (len(po_danu) - 1)
        zaglavlje2 += po_danu
    ws.append(zaglavlje1)
    ws.append(zaglavlje2)
    for red in (ws[1], ws[2]):
        for c in red:
            c.font = c.font.copy(bold=True)

    for i, r in enumerate(podaci.radnici, start=1):
        red_obr = round(sum(_obr_redovni(d) for d in r.dani.values()), 2)   # Redovno sa subotom ×1,5
        red = [i, r.ime, red_obr, r.prekovremeni, r.prekovremeni_2h, r.teren, r.radni_dani, r.go, r.bo, r.pd, red_obr]
        for d in range(1, dana + 1):
            kljuc = date(godina, mjesec, d).isoformat()
            dan = r.dani.get(kljuc)
            if dan is None:
                red += ["", "", "", "", ""]
            elif dan.kod == "TER":
                red += [dan.od or "", dan.do or "", "", "", dan.teren or ""]
            elif dan.kod:
                red += [dan.kod, "", "", "", ""]
            else:
                red += [dan.od or "", dan.do or "", _obr_redovni(dan) or "", dan.prekovremeni or "", dan.teren or ""]
        ws.append(red)

    ws.column_dimensions["B"].width = 28
    buf = BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="evidencija-{godina}-{mjesec:02d}.xlsx"'},
    )


def _servisna_ovlast(
    x_servis_kljuc: str | None = Header(default=None),
    x_obracun_kljuc: str | None = Header(default=None),
    kljuc: str | None = Query(default=None),
) -> bool:
    """Pristup ključem (header X-Obracun-Kljuc / X-Servis-Kljuc ili ?kljuc=).

    Prihvaća zaseban read-only OBRACUN_KLJUC (za vanjski obračun) ili opći
    SERVIS_KLJUC (Flota OS M2M). Dovoljno je da se poklopi bilo koji postavljen.
    """
    dani = (x_obracun_kljuc or x_servis_kljuc or kljuc or "").strip()
    valjani = {k for k in (settings.obracun_kljuc, settings.servis_kljuc) if k}
    if not dani or dani not in valjani:
        raise HTTPException(status_code=401, detail="Nevažeći ključ")
    return True


@router.get("/obracun")
def za_obracun(
    godina: int = Query(..., ge=2000, le=2100),
    mjesec: int = Query(..., ge=1, le=12),
    _: bool = Depends(_servisna_ovlast),
    db: Session = Depends(get_db),
):
    """Servisni izvod evidencije za VANJSKI obračun (bravel-obracun).

    Vraća i sirove sate (po danu) i GOTOVE obračunske zbrojeve po radniku:
    `redovno_obr` je redovni rad sa subotom ×1,5 (isto što app prikazuje u
    stupcu „Redovno") — obračun ga uzima 1:1 i ne računa subote ponovno. GO/BO/PD
    se vode kao dani (obračun ih dodaje kao plaćenih 8 h; BO na 70 %). Teren se i
    dalje vodi po danu (satnica ovisi o duljini putovanja). Pristup: servisni
    ključ u headeru X-Servis-Kljuc ili query parametru ?kljuc=.
    """
    mj = dohvati_mjesec(godina, mjesec, None, db)
    # Isključi upravu (vlasnika) iz servisnog obračuna radione — nije na satnici.
    # (Velimir Jendriš je već deaktiviran pa ionako ne ulazi; ostaje samo vlasnik.)
    uprava_ids: set[int] = set()
    vlasnik_uname = (settings.ai_poslovodja_user or "").strip()
    if vlasnik_uname:
        v = db.query(Korisnik.id).filter(Korisnik.korisnicko_ime == vlasnik_uname).first()
        if v:
            uprava_ids.add(v[0])
    # Privatna uzimanja (odbitak od plaće) za mjesec — po radniku.
    uzimanja_po_radniku: dict[int, list[PrivatnoUzimanje]] = {}
    for u in (
        db.query(PrivatnoUzimanje)
        .filter(PrivatnoUzimanje.godina == godina, PrivatnoUzimanje.mjesec == mjesec)
        .all()
    ):
        uzimanja_po_radniku.setdefault(u.korisnik_id, []).append(u)
    radnici = []
    for r in mj.radnici:
        if r.korisnik_id in uprava_ids:
            continue
        dani = []
        for d in sorted(r.dani.values(), key=lambda x: x.datum):
            dani.append({
                "datum": d.datum.isoformat(),
                "dow": d.datum.weekday(),          # 0=pon … 5=sub, 6=ned
                "subota": d.datum.weekday() == 5,
                "od": d.od,
                "do": d.do,
                "redovni": round(d.redovni or 0, 2),
                "prekovremeni": round(d.prekovremeni or 0, 2),
                "teren": round(d.teren or 0, 2),
                "kod": d.kod,                       # None | GO | BO | PD | OD | TER
            })
        uz = uzimanja_po_radniku.get(r.korisnik_id, [])
        radnici.append({
            "korisnik_id": r.korisnik_id,
            "ime": r.ime,
            "zbroj": {
                "redovno": r.redovno,                 # redovni sati (subota već ×1,5)
                "redovno_obr": round(sum(_obr_redovni(d) for d in r.dani.values()), 2),  # = redovno bez izostanaka (isto kao app "Redovno")
                "prekovremeni": r.prekovremeni,
                "teren": r.teren,
                "radni_dani": r.radni_dani,
                "prekovremeni_2h": r.prekovremeni_2h,
                "go": r.go,
                "bo": r.bo,
                "pd": r.pd,
                "uzimanja": round(sum(x.iznos or 0 for x in uz), 2),   # privatna uzimanja (odbitak), EUR
            },
            "uzimanja": [{"opis": x.opis, "iznos": round(x.iznos or 0, 2)} for x in uz],
            "dani": dani,
        })
    return {
        "godina": godina,
        "mjesec": mjesec,
        "dana_u_mjesecu": mj.dana_u_mjesecu,
        "radnici": radnici,
    }


# --- Privatna uzimanja (odbitak od plaće) ------------------------------------

def _uzimanje_out(u: PrivatnoUzimanje) -> PrivatnoUzimanjeOut:
    return PrivatnoUzimanjeOut(
        id=u.id, korisnik_id=u.korisnik_id,
        ime=(u.korisnik.ime if u.korisnik else None),
        godina=u.godina, mjesec=u.mjesec, opis=u.opis, iznos=u.iznos,
    )


@router.get("/uzimanja", response_model=list[PrivatnoUzimanjeOut])
def uzimanja_popis(
    godina: int = Query(..., ge=2000, le=2100),
    mjesec: int = Query(..., ge=1, le=12),
    _: Korisnik = Depends(evidencija_pristup),
    db: Session = Depends(get_db),
):
    stavke = (
        db.query(PrivatnoUzimanje)
        .filter(PrivatnoUzimanje.godina == godina, PrivatnoUzimanje.mjesec == mjesec)
        .order_by(PrivatnoUzimanje.kreiran)
        .all()
    )
    return [_uzimanje_out(u) for u in stavke]


@router.post("/uzimanja", response_model=PrivatnoUzimanjeOut, status_code=201)
def uzimanje_dodaj(
    podaci: PrivatnoUzimanjeCreate,
    korisnik: Korisnik = Depends(evidencija_pristup),
    db: Session = Depends(get_db),
):
    if not db.get(Korisnik, podaci.korisnik_id):
        raise HTTPException(status_code=404, detail="Radnik ne postoji")
    u = PrivatnoUzimanje(
        korisnik_id=podaci.korisnik_id, godina=podaci.godina, mjesec=podaci.mjesec,
        opis=(podaci.opis or "").strip() or None, iznos=float(podaci.iznos or 0),
        kreirao_id=korisnik.id,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return _uzimanje_out(u)


@router.delete("/uzimanja/{uzimanje_id}", status_code=204)
def uzimanje_obrisi(
    uzimanje_id: int,
    _: Korisnik = Depends(evidencija_pristup),
    db: Session = Depends(get_db),
):
    u = db.get(PrivatnoUzimanje, uzimanje_id)
    if u:
        db.delete(u)
        db.commit()
    return Response(status_code=204)
