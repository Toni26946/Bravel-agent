"""Primke robe — skladištar fotografira otpremnicu dobavljača (1+ stranica), AI izvuče stavke."""
import copy
import os
import threading
import time
import uuid
from datetime import date, datetime
from io import BytesIO

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, Response, UploadFile
from sqlalchemy.orm import Session

from ..ai import ai_dostupan, parsiraj_otpremnicu
from ..auth import zahtijevaj_uloge
from ..config import settings
from ..database import get_db
from ..models import Izdatnica, Korisnik, Primka, Uloga
from ..schemas import (
    IzdatnicaBezNalogaIn,
    IzdatniceSlanjeIn,
    KorisnikOut,
    OtpremnicaProcitana,
    OtpremnicaZahtjev,
    PrimkaCreate,
    PrimkaOut,
    PrimkaStavka,
    PrimkaUpdate,
    RazduzenjeIn,
    StranicaOtpremnice,
)
from ..storage import spremi_sliku
from .evidencija import _servisna_ovlast

router = APIRouter(prefix="/primke", tags=["primke"])

# Skladište: skladištari unose primke; voditelj/poslovođa ih vide i uređuju.
skladiste = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)

_MEDIJ = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
          ".webp": "image/webp", ".gif": "image/gif"}


def _ucitaj_sliku(web_putanja: str) -> tuple[bytes, str] | None:
    """Web putanja '/uploads/xxx.jpg' → (bajtovi, media_type) s diska, ili None."""
    naziv = os.path.basename(web_putanja or "")
    disk = os.path.join(settings.upload_dir, naziv)
    if not naziv or not os.path.isfile(disk):
        return None
    ext = os.path.splitext(naziv)[1].lower()
    with open(disk, "rb") as f:
        return f.read(), _MEDIJ.get(ext, "image/jpeg")


def _parse_datum(s):
    if not s:
        return None
    t = str(s).strip()
    for fmt in ("%d.%m.%Y", "%d.%m.%Y.", "%Y-%m-%d", "%d/%m/%Y", "%d. %m. %Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


def _stavke(sirove) -> list[PrimkaStavka]:
    out: list[PrimkaStavka] = []
    for s in (sirove or []):
        artikl = str(s.get("artikl") or "").strip()
        if not artikl:
            continue
        try:
            kol = float(s.get("kolicina")) if s.get("kolicina") not in (None, "") else 1
        except (TypeError, ValueError):
            kol = 1
        jed = str(s.get("jedinica") or "kom").strip() or "kom"
        try:
            cij = float(s.get("cijena")) if s.get("cijena") not in (None, "") else None
        except (TypeError, ValueError):
            cij = None
        # Rabat s otpremnice (#872): AI vrati cijenu PRIJE rabata i % rabata → stavka sama
        # izračuna cijenu nakon rabata (PrimkaStavka._cijena_nakon_rabata).
        out.append(PrimkaStavka(artikl=artikl, kolicina=kol or 1, jedinica=jed, cijena=cij,
                                rabat=s.get("rabat")))
    return out


@router.post("/stranica", response_model=StranicaOtpremnice)
def stranica(slika: UploadFile = File(...), _: Korisnik = Depends(skladiste)):
    """Spremi jednu stranicu otpremnice (bez AI-ja). Vrati web putanju i dimenzije.
    Neki Androidi kamerom iz preglednika vrate samo 480×640 — na tome AI izmišlja
    stavke, pa ekran po dimenzijama upozori da treba slikati ponovno / iz galerije."""
    foto = spremi_sliku(slika)
    sirina = visina = None
    try:
        from PIL import Image
        with Image.open(os.path.join(settings.upload_dir, os.path.basename(foto))) as im:
            sirina, visina = im.size
    except Exception:  # noqa: BLE001 — dimenzije su samo za upozorenje
        pass
    return StranicaOtpremnice(foto=foto, sirina=sirina, visina=visina)


def _apross_povezan() -> bool:
    from .. import aross
    from ..database import SessionLocal
    db = SessionLocal()
    try:
        return bool(aross.konfigurirano(db))
    except Exception:  # noqa: BLE001
        return False
    finally:
        db.close()


def _uskladi_dobavljaca(procitano: str | None, oib: str | None = None) -> tuple[str | None, int | None]:
    """Pročitani dobavljač → (točan Apross naziv, šifra) ili (None, None) ako nije
    jednoznačno pronađen — dobavljač mora biti POSTOJEĆI partner (Toni 03.12.2026.)."""
    if not (procitano or oib):
        return None, None
    from ..database import SessionLocal
    from ..dobavljaci import partner_za
    db = SessionLocal()
    try:
        p = partner_za(db, procitano, oib)
    finally:
        db.close()
    if not p:
        return None, None
    return (p.get("naziv") or "").strip() or None, p.get("sifra")


def _procitano(podaci: dict) -> OtpremnicaProcitana:
    procitano = (podaci.get("dobavljac") or None)
    naziv, sifra = _uskladi_dobavljaca(procitano, podaci.get("dobavljac_oib"))
    if sifra is None and not _apross_povezan():
        naziv = procitano   # bez Aprossa nema popisa partnera — ostaje pročitani naziv
    return OtpremnicaProcitana(
        dobavljac=naziv,
        dobavljac_sifra=sifra,
        dobavljac_procitano=procitano,
        broj_otpremnice=(podaci.get("broj_otpremnice") or None),
        datum=_parse_datum(podaci.get("datum")),
        stavke=_stavke(podaci.get("stavke")),
        ai=True,
        stranica_ukupno=podaci.get("stranica_ukupno"),
        stranica_procitano=podaci.get("stranica_procitano"),
        upozorenje=_upozorenje_stranica(podaci),
    )


def _upozorenje_stranica(podaci: dict) -> str | None:
    """Jasno upozorenje kad neka stranica nije (cijela) pročitana — umjesto tiho izgubljenih stavki."""
    ukupno = podaci.get("stranica_ukupno")
    neprocitane = podaci.get("stranice_neprocitane") or []
    nepotpune = podaci.get("stranice_nepotpune") or []
    if not ukupno or not (neprocitane or nepotpune):
        return None
    dijelovi = []
    if neprocitane:
        dijelovi.append("nije pročitana str. " + ", ".join(map(str, neprocitane)))
    if nepotpune:
        dijelovi.append("samo djelomično str. " + ", ".join(map(str, nepotpune)))
    return (f"⚠ Pročitano {podaci.get('stranica_procitano', 0)} od {ukupno} stranica — "
            + "; ".join(dijelovi) + ". Provjeri stavke s tih stranica ili ih dopiši ručno / "
            "pročitaj ponovno.")


# --- Čitanje u POZADINI ------------------------------------------------------
# Duga otpremnica (6+ stranica) AI čita i preko minute; mobitel/proxy u međuvremenu
# prekine vezu („Failed to fetch") iako AI uspije. Zato: /procitaj/start odmah vrati
# id posla, čitanje teče u niti, a ekran svake 2-3 s pita /procitaj/posao/{id}.
# Poslovi su u memoriji (jedan stroj); gotovi se čiste nakon 30 min.
_POSLOVI: dict[str, dict] = {}
_POSLOVI_LOCK = threading.Lock()
_POSAO_TTL = 30 * 60


def _pocisti_poslove() -> None:
    sad = time.time()
    with _POSLOVI_LOCK:
        for k in [k for k, v in _POSLOVI.items() if sad - v["ts"] > _POSAO_TTL]:
            _POSLOVI.pop(k, None)


def _radi_posao(posao_id: str, slike: list) -> None:
    try:
        rez = _procitano(parsiraj_otpremnicu(slike))
        stanje = {"status": "gotovo", "rezultat": rez.model_dump(mode="json")}
    except Exception as e:  # noqa: BLE001
        # `detalj` = izvorna poruka greške (bez hrvatskog uvoda) — ekran je prikazuje i
        # korisnicima na drugim jezicima, uz preveden uvod (07.12.2026.)
        stanje = {"status": "greska", "greska": f"AI nije uspio pročitati otpremnicu: {e}",
                  "detalj": str(e)[:500]}
    with _POSLOVI_LOCK:
        if posao_id in _POSLOVI:
            _POSLOVI[posao_id].update(stanje, ts=time.time())


@router.post("/procitaj/start")
def procitaj_start(zahtjev: OtpremnicaZahtjev, _: Korisnik = Depends(skladiste)):
    """Pokreni AI čitanje u pozadini. Vraća {posao_id} ili {ai: false}."""
    if not ai_dostupan():
        return {"ai": False}
    slike = [s for s in (_ucitaj_sliku(p) for p in zahtjev.fotke) if s]
    if not slike:
        raise HTTPException(status_code=400, detail="Nema slika za čitanje.")
    _pocisti_poslove()
    posao_id = uuid.uuid4().hex
    with _POSLOVI_LOCK:
        _POSLOVI[posao_id] = {"status": "radi", "ts": time.time(), "stranica": len(slike)}
    threading.Thread(target=_radi_posao, args=(posao_id, slike), daemon=True).start()
    return {"ai": True, "posao_id": posao_id}


@router.get("/procitaj/posao/{posao_id}")
def procitaj_posao(posao_id: str, _: Korisnik = Depends(skladiste)):
    """Stanje pozadinskog čitanja: {status: radi|gotovo|greska, rezultat?, greska?}."""
    with _POSLOVI_LOCK:
        p = _POSLOVI.get(posao_id)
        p = dict(p) if p else None
    if not p:
        raise HTTPException(status_code=404, detail="Čitanje nije pronađeno (server je možda restartan) — klikni Pročitaj ponovno.")
    p.pop("ts", None)
    return p


@router.post("/procitaj", response_model=OtpremnicaProcitana)
def procitaj(zahtjev: OtpremnicaZahtjev, _: Korisnik = Depends(skladiste)):
    """AI pročita sve priložene stranice otpremnice (uzastopne stranice jednog dokumenta).
    Stari, sinkroni put — ekran sad koristi /procitaj/start + /procitaj/posao."""
    if not ai_dostupan():
        return OtpremnicaProcitana(ai=False)
    slike = [s for s in (_ucitaj_sliku(p) for p in zahtjev.fotke) if s]
    if not slike:
        raise HTTPException(status_code=400, detail="Nema slika za čitanje.")
    try:
        podaci = parsiraj_otpremnicu(slike)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"AI nije uspio pročitati otpremnicu: {e}")
    return _procitano(podaci)


@router.get("", response_model=list[PrimkaOut])
def popis(_: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    return db.query(Primka).order_by(Primka.kreiran.desc()).all()


@router.get("/narucitelji", response_model=list[KorisnikOut])
def narucitelji(_: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Korisnici označeni kao naručitelji (kvačica u šifrarniku) — za dropdown."""
    return (
        db.query(Korisnik)
        .filter(Korisnik.aktivan.is_(True), Korisnik.narucitelj.is_(True))
        .order_by(Korisnik.ime)
        .all()
    )


def _kol_cij(s: dict):
    try:
        kol = float(s.get("kolicina")) if s.get("kolicina") not in (None, "") else None
    except (TypeError, ValueError):
        kol = None
    try:
        cij = float(s.get("cijena")) if s.get("cijena") not in (None, "") else None
    except (TypeError, ValueError):
        cij = None
    iznos = round((kol or 0) * cij, 2) if cij is not None else None
    return kol, cij, iznos


def _xlsx_odgovor(wb, naziv: str) -> Response:
    sigurno = "".join(c if (c.isalnum() or c in " -_.") else "_" for c in (naziv or "primka")) or "primka"
    buf = BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{sigurno}.xlsx"'},
    )


@router.get("/izvoz.xlsx")
def izvoz(_: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Izvoz SVIH primki u Excel — jedan red po stavci (ravna tablica za analizu)."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Primke"
    ws.append(["Dobavljač", "Broj otpremnice", "Datum", "Artikl",
               "Količina", "Jedinica", "Cijena (EUR)", "Iznos (EUR)"])
    for c in ws[1]:
        c.font = c.font.copy(bold=True)
    for p in db.query(Primka).order_by(Primka.kreiran.desc()).all():
        stavke = p.stavke or []
        if not stavke:
            ws.append([p.dobavljac, p.broj_otpremnice, p.datum, None, None, None, None, None])
            continue
        for s in stavke:
            kol, cij, iznos = _kol_cij(s)
            ws.append([p.dobavljac, p.broj_otpremnice, p.datum, s.get("artikl"),
                       kol, s.get("jedinica"), cij, iznos])
    for red in ws.iter_rows(min_row=2, min_col=3, max_col=3):
        red[0].number_format = "DD.MM.YYYY"
    for stupac, sirina in zip("ABCDEFGH", (26, 18, 12, 44, 10, 10, 13, 13)):
        ws.column_dimensions[stupac].width = sirina
    return _xlsx_odgovor(wb, "primke")


# --- Trošak dijelova po vozilu (iz razduženja primki) ------------------------
# Izvor istine za Flotu: koliko je dijelova (u €) otišlo na koji GB. Trošak stavke
# na vozilo = razduženje.kolicina × stavka.cijena. Zamjenjuje Flotin REZERVNI
# DIJELOVI.xlsx / rezervni_mjesecno.py.
def _parse_d(s):
    if not s:
        return None
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def _trosak_po_vozilu(db: Session, od: date | None = None, do: date | None = None) -> list[dict]:
    agg: dict[str, dict] = {}
    for p in db.query(Primka).all():
        d = p.datum or (p.kreiran.date() if p.kreiran else None)
        if od and d and d < od:
            continue
        if do and d and d > do:
            continue
        for s in (p.stavke or []):
            try:
                cij = float(s.get("cijena")) if s.get("cijena") not in (None, "") else None
            except (TypeError, ValueError):
                cij = None
            for r in (s.get("razduzenja") or []):
                gb = str(r.get("gb") or "").strip()
                if not gb:
                    continue
                try:
                    kol = float(r.get("kolicina") or 0)
                except (TypeError, ValueError):
                    kol = 0.0
                iznos = round(kol * cij, 2) if cij is not None else None
                a = agg.setdefault(gb, {"gb": gb, "iznos": 0.0, "stavki": 0, "stavke": []})
                if iznos is not None:
                    a["iznos"] = round(a["iznos"] + iznos, 2)
                a["stavki"] += 1
                a["stavke"].append({
                    "artikl": s.get("artikl"), "kolicina": kol, "cijena": cij, "iznos": iznos,
                    "datum": d.isoformat() if d else None, "primka_id": p.id, "dobavljac": p.dobavljac,
                    "izvor": "primka",
                })
    # Izdatnice (utrošeni dijelovi na nalozima) — vezane izravno na vozilo (GB).
    for iz in db.query(Izdatnica).all():
        d = iz.kreiran.date() if iz.kreiran else None
        if od and d and d < od:
            continue
        if do and d and d > do:
            continue
        gb = (iz.vozilo_gb or "").strip()
        if not gb:
            continue
        kol = float(iz.kolicina or 0)
        iznos = round(kol * iz.cijena, 2) if iz.cijena is not None else None
        a = agg.setdefault(gb, {"gb": gb, "iznos": 0.0, "stavki": 0, "stavke": []})
        if iznos is not None:
            a["iznos"] = round(a["iznos"] + iznos, 2)
        a["stavki"] += 1
        a["stavke"].append({
            "artikl": iz.artikl_naziv, "kolicina": kol, "cijena": iz.cijena, "iznos": iznos,
            "datum": d.isoformat() if d else None, "nalog_id": iz.nalog_id, "izvor": "izdatnica",
        })
    return sorted(agg.values(), key=lambda x: -x["iznos"])


@router.get("/trosak-po-vozilu")
def trosak_po_vozilu(od: str | None = Query(default=None), do: str | None = Query(default=None),
                     _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Trošak dijelova po vozilu (GB) iz razduženja primki. Opcijski raspon od/do (YYYY-MM-DD)."""
    redovi = _trosak_po_vozilu(db, _parse_d(od), _parse_d(do))
    ukupno = round(sum(r["iznos"] for r in redovi), 2)
    return {"od": od, "do": do, "ukupno_eur": ukupno, "redovi": redovi}


@router.get("/neizdano")
def neizdano(dani: int = Query(default=0, ge=0, le=3650), prijedlozi: bool = False,
             _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """„Ušlo, nije izašlo" (Toni 09.12.2026.): stavke primki koje još nisu izdane na nalog,
    starije od `dani` dana (0 = sve). Vidi app/neizdano.py.
    `prijedlozi=1`: uz stavke primki koje se vode zasebno dodaj `prijedlozi` — GB + količina +
    koliko je pouzdan + zašto, za svaki dio količine koji još nema upisan GB (više komada se dijeli
    na više vozila) — vidi app/prijedlog_gb.py. Ništa se ne sprema."""
    from ..neizdano import neizdani_dijelovi
    rez = neizdani_dijelovi(db, s_os=True)
    svi = [r for r in rez["redovi"] if r["dani"] > dani] if dani else rez["redovi"]
    redovi = [r for r in svi if not r["os"]]
    if prijedlozi:
        from ..prijedlog_gb import dopuni
        dopuni(db, [r for r in redovi if r.get("izuzeta")])
    # Stavke označene kao osnovno sredstvo ne broje se; šalju se zasebno da se oznaka može vratiti.
    return {"redovi": redovi, "os_redovi": [r for r in svi if r["os"]], "apross": rez["apross"], "prijedlozi": bool(prijedlozi),
            "stavki": len(redovi), "iznos": round(sum(r["iznos"] or 0 for r in redovi), 2)}


@router.get("/izdatnice")
def izdatnice_sve(_: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Sve izdatnice (utrošeni dijelovi na nalozima) skupno, po nalogu — za karticu
    Skladište → Izdatnice. Najnovije prvo."""
    from ..models import Nalog
    # Izdatnice bez naloga imaju svoj popis (/izdatnice-bez-naloga).
    red = (db.query(Izdatnica).filter(Izdatnica.nalog_id.isnot(None))
           .order_by(Izdatnica.kreiran.desc(), Izdatnica.id.desc()).all())
    nalozi = {n.id: n for n in db.query(Nalog).filter(Nalog.id.in_({i.nalog_id for i in red})).all()} if red else {}
    po_nalogu: dict[int, dict] = {}
    for i in red:
        n = nalozi.get(i.nalog_id)
        g = po_nalogu.get(i.nalog_id)
        if g is None:
            g = po_nalogu[i.nalog_id] = {
                "nalog_id": i.nalog_id, "broj_naloga": (n.broj if n else None),
                "gb": i.vozilo_gb or ((n.vozilo.gb if n and n.vozilo else "") or ""),
                "zadnja": i.kreiran.isoformat() if i.kreiran else None,
                "iznos": 0.0, "stavke": [], "neposlano": 0, "apross_brojevi": [],
            }
        iznos = round((i.kolicina or 0) * i.cijena, 2) if i.cijena is not None else None
        if iznos is not None:
            g["iznos"] = round(g["iznos"] + iznos, 2)
        if i.apross_broj:
            if i.apross_broj not in g["apross_brojevi"]:
                g["apross_brojevi"].append(i.apross_broj)
        else:
            g["neposlano"] += 1
        g["stavke"].append({
            "id": i.id, "artikl": i.artikl_naziv, "sifra": i.artikl_sifra, "kataloski": i.kataloski,
            "kolicina": i.kolicina, "jmj": i.jmj, "cijena": i.cijena, "iznos": iznos,
            "cijena_izvor": i.cijena_izvor or (("primka" if i.primka_id else "rucno") if i.cijena is not None else None),
            "apross_broj": i.apross_broj, "kreirao": (i.kreirao.ime if i.kreirao else None),
            "kreiran": i.kreiran.isoformat() if i.kreiran else None,
        })
    return list(po_nalogu.values())


# --- Izdatnice BEZ NALOGA (Toni 17.12.2026.) — vezane samo uz GB; skladištar ih označi i pošalje ---
def _bez_naloga_out(i: Izdatnica, primke: dict) -> dict:
    from ..izdatnice_auto import dan_izdatnice, tip_izd
    p = primke.get(i.primka_id)
    return {
        "id": i.id, "gb": i.vozilo_gb, "artikl": i.artikl_naziv, "sifra": i.artikl_sifra,
        "kolicina": i.kolicina, "jmj": i.jmj, "cijena": i.cijena,
        "iznos": round((i.kolicina or 0) * i.cijena, 2) if i.cijena is not None else None,
        "tip": tip_izd(i), "primka_id": i.primka_id,
        "broj_otpremnice": (p.broj_otpremnice if p else None), "dobavljac": (p.dobavljac if p else None),
        "kreirao": (i.kreirao.ime if i.kreirao else None),
        "kreiran": i.kreiran.isoformat() if i.kreiran else None, "datum": dan_izdatnice(i).isoformat(),
        "apross_broj": i.apross_broj, "apross_greska": i.apross_greska,
    }


def _bez_naloga(db: Session, izd_id: int) -> Izdatnica:
    i = db.get(Izdatnica, izd_id)
    if not i or i.nalog_id is not None:
        raise HTTPException(status_code=404, detail="Izdatnica ne postoji")
    return i


@router.get("/izdatnice-bez-naloga")
def izdatnice_bez_naloga(_: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Izdatnice koje nisu vezane uz radni nalog: `ceka` (još nisu u Aprossu — označe se i pošalju)
    i zadnjih 200 poslanih. `os_gb` = zadani GB za osnovno sredstvo (ako takvo vozilo postoji)."""
    from .. import aross
    from ..izdatnice_auto import os_gb
    red = (db.query(Izdatnica).filter(Izdatnica.nalog_id.is_(None))
           .order_by(Izdatnica.kreiran.desc(), Izdatnica.id.desc()).all())
    ids = {i.primka_id for i in red if i.primka_id}
    primke = {p.id: p for p in db.query(Primka).filter(Primka.id.in_(ids)).all()} if ids else {}
    return {
        "os_gb": os_gb(db), "apross": bool(aross.konfigurirano(db)),
        "ceka": [_bez_naloga_out(i, primke) for i in red if not i.apross_broj],
        "poslano": [_bez_naloga_out(i, primke) for i in red if i.apross_broj][:200],
    }


@router.post("/izdatnice-bez-naloga/posalji")
def izdatnice_bez_naloga_posalji(podaci: IzdatniceSlanjeIn, _: Korisnik = Depends(skladiste),
                                 db: Session = Depends(get_db)):
    """Označene izdatnice bez naloga → Apross (po vozilu, danu razduživanja i tipu)."""
    from .. import aross
    from ..izdatnice_auto import posalji_bez_naloga
    if not podaci.ids:
        raise HTTPException(status_code=400, detail="Označi barem jednu stavku.")
    if not aross.konfigurirano(db):
        raise HTTPException(status_code=400, detail="Apross nije povezan — izdatnice se ne mogu poslati.")
    return posalji_bez_naloga(db, podaci.ids)


@router.patch("/izdatnice-bez-naloga/{izd_id}")
def izdatnica_bez_naloga_uredi(izd_id: int, podaci: IzdatnicaBezNalogaIn, _: Korisnik = Depends(skladiste),
                               db: Session = Depends(get_db)):
    """Tip (dijelovi / osnovno sredstvo) i GB izdatnice bez naloga — dok nije u Aprossu."""
    from ..izdatnice_auto import TIPOVI, poznati_gb
    i = _bez_naloga(db, izd_id)
    if i.apross_broj:
        raise HTTPException(status_code=409, detail="Već poslano u Apross — ne može se mijenjati.")
    if podaci.tip is not None:
        if podaci.tip not in TIPOVI:
            raise HTTPException(status_code=400, detail="Nepoznat tip izdatnice.")
        i.tip = podaci.tip
    if podaci.gb is not None:
        gb = poznati_gb(db, podaci.gb.strip())
        if gb is None:
            raise HTTPException(status_code=400, detail="GB nije u registru vozila: " + podaci.gb.strip())
        i.vozilo_gb = gb
        p = db.get(Primka, i.primka_id) if i.primka_id else None
        if p is not None:       # i razduženje na primki pokazuje novi GB
            stavke = copy.deepcopy(list(p.stavke or []))
            for s in stavke:
                for r in (s.get("razduzenja") or []) if isinstance(s, dict) else []:
                    if isinstance(r, dict) and r.get("izdatnica_id") == i.id:
                        r["gb"] = gb
            p.stavke = stavke
    i.apross_greska = None
    db.commit()
    db.refresh(i)
    p = db.get(Primka, i.primka_id) if i.primka_id else None
    return _bez_naloga_out(i, {p.id: p} if p else {})


@router.delete("/izdatnice-bez-naloga/{izd_id}", status_code=204)
def izdatnica_bez_naloga_vrati(izd_id: int, _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """„Vrati": izdatnica bez naloga se briše, a dio na primki opet čeka razduživanje."""
    from ..izdatnice_auto import ukloni_razduzenje
    i = _bez_naloga(db, izd_id)
    if i.apross_broj:
        raise HTTPException(status_code=409, detail="Već poslano u Apross — ne može se mijenjati.")
    ukloni_razduzenje(db, i)
    db.delete(i)
    db.commit()


@router.get("/dijelovi-po-vozilu")
def dijelovi_po_vozilu(_: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Koji je dio otišao na koje vozilo (Toni 15.12.2026.): svaka izdatnica i svako razduženje
    primke kao jedan red, s KATALOŠKIM brojem (izdatnica → naziv u zagradi → stavka primke →
    Apross šifrarnik). Vozilo = GB; uz njega broj šasije i model iz registra."""
    from ..cijene import kat_iz_naziva, norm_kat
    from ..izdatnice_auto import gb_kljuc
    from ..models import Nalog, RegistarVozila
    apross_kat: dict[str, str] = {}
    try:
        from .. import aross
        from .integracije import _artikli_mapa
        if aross.konfigurirano(db):
            apross_kat = {str(a.get("sifra")): a.get("kataloskiBroj") for a in _artikli_mapa(db).values()
                          if a.get("sifra") is not None and a.get("kataloskiBroj")}
    except Exception:  # noqa: BLE001 — bez Aprossa: kataloški samo iz naših podataka
        pass
    primke = {p.id: p for p in db.query(Primka).all()}

    def _kat(kataloski, naziv, sifra, primka_id=None, idx=None):
        k = (kataloski or "").strip() or kat_iz_naziva(naziv or "")[1]
        if not k and primka_id in primke and idx is not None:
            st = primke[primka_id].stavke or []
            if 0 <= idx < len(st) and isinstance(st[idx], dict):
                k = kat_iz_naziva(str(st[idx].get("artikl") or ""))[1]
        if not k and sifra is not None:
            k = apross_kat.get(str(sifra))
        return (k or "").strip() or None

    redovi = []
    izd = db.query(Izdatnica).order_by(Izdatnica.kreiran.desc(), Izdatnica.id.desc()).all()
    nalozi = {n.id: n.broj for n in db.query(Nalog).filter(Nalog.id.in_({i.nalog_id for i in izd})).all()} if izd else {}
    for i in izd:
        gb = (i.vozilo_gb or "").strip()
        if not gb:
            continue
        k = _kat(i.kataloski, i.artikl_naziv, i.artikl_sifra, i.primka_id, i.primka_idx)
        redovi.append({
            "datum": i.kreiran.date().isoformat() if i.kreiran else None, "gb": gb,
            "nalog_id": i.nalog_id, "broj_naloga": nalozi.get(i.nalog_id),
            "artikl": kat_iz_naziva(i.artikl_naziv or "")[0] or i.artikl_naziv, "sifra": i.artikl_sifra,
            "kataloski": k, "kat": norm_kat(k) if k else None,
            "kolicina": i.kolicina, "jmj": i.jmj, "cijena": i.cijena,
            "iznos": round((i.kolicina or 0) * i.cijena, 2) if i.cijena is not None else None,
            "apross_broj": i.apross_broj, "izvor": "izdatnica",
        })
    # Starija razduženja primki koja nemaju izdatnicu (da vozilo ne ostane bez tih dijelova).
    for p in primke.values():
        d = p.datum or (p.kreiran.date() if p.kreiran else None)
        for s in (p.stavke or []):
            if not isinstance(s, dict):
                continue
            for r in (s.get("razduzenja") or []):
                if not isinstance(r, dict) or r.get("izdatnica_id"):
                    continue
                gb = str(r.get("gb") or "").strip()
                if not gb:
                    continue
                try:
                    kol = float(r.get("kolicina") or 0)
                    cij = float(s.get("cijena")) if s.get("cijena") not in (None, "") else None
                except (TypeError, ValueError):
                    continue
                art = str(s.get("artikl") or "")
                k = _kat(None, art, s.get("sifra"))
                redovi.append({
                    "datum": d.isoformat() if d else None, "gb": gb, "nalog_id": r.get("nalog_id"),
                    "broj_naloga": None, "artikl": kat_iz_naziva(art)[0] or art, "sifra": s.get("sifra"),
                    "kataloski": k, "kat": norm_kat(k) if k else None,
                    "kolicina": kol, "jmj": s.get("jedinica") or "kom", "cijena": cij,
                    "iznos": round(kol * cij, 2) if cij is not None else None,
                    "apross_broj": None, "izvor": "primka", "primka_id": p.id,
                })
    redovi.sort(key=lambda x: x["datum"] or "", reverse=True)
    reg = {gb_kljuc(r.gb): r for r in db.query(RegistarVozila).all()}
    vozila = {}
    for gb in {x["gb"] for x in redovi}:
        r = reg.get(gb_kljuc(gb))
        vozila[gb] = {"sasija": (r.broj_sasije if r else None) or None,
                      "vozilo": ((r.vozilo or r.tip) if r else None) or None}
    return {"redovi": redovi, "vozila": vozila}


@router.get("/servis/trosak-po-vozilu")
def servis_trosak_po_vozilu(od: str | None = Query(default=None), do: str | None = Query(default=None),
                            _: bool = Depends(_servisna_ovlast), db: Session = Depends(get_db)):
    """Trošak dijelova po vozilu — za Flota OS (M2M, X-Servis-Kljuc). Kompaktan oblik."""
    redovi = _trosak_po_vozilu(db, _parse_d(od), _parse_d(do))
    return [{"gb": r["gb"], "iznos_eur": r["iznos"], "stavki": r["stavki"]} for r in redovi]


@router.get("/{primka_id}", response_model=PrimkaOut)
def dohvati(primka_id: int, _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    p = db.get(Primka, primka_id)
    if not p:
        raise HTTPException(status_code=404, detail="Primka ne postoji")
    return p


@router.get("/{primka_id}/izvoz.xlsx")
def izvoz_jedne(primka_id: int, _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Izvoz JEDNE primke u Excel (zaglavlje + stavke s iznosom + ukupno)."""
    from openpyxl import Workbook

    p = db.get(Primka, primka_id)
    if not p:
        raise HTTPException(status_code=404, detail="Primka ne postoji")

    wb = Workbook()
    ws = wb.active
    ws.title = "Primka"
    ws.append(["Dobavljač", p.dobavljac or ""])
    ws.append(["Broj otpremnice", p.broj_otpremnice or ""])
    ws.append(["Datum", p.datum])
    if p.napomena:
        ws.append(["Napomena", p.napomena])
    ws["B3"].number_format = "DD.MM.YYYY"
    ws.append([])
    red_zaglavlja = ws.max_row + 1
    ws.append(["Šifra", "Artikl", "Količina", "Jedinica", "Cijena (EUR)", "Iznos (EUR)", "Za vozilo (GB) / skladište"])
    for c in ws[red_zaglavlja]:
        c.font = c.font.copy(bold=True)

    ukupno = 0.0
    ima = False
    for s in (p.stavke or []):
        kol, cij, iznos = _kol_cij(s)
        ws.append([s.get("sifra"), s.get("artikl"), kol, s.get("jedinica"), cij, iznos, _za_tekst(s)])
        if iznos is not None:
            ukupno += iznos
            ima = True
    if ima:
        ws.append(["", "", "", "", "Ukupno", round(ukupno, 2)])
        for c in ws[ws.max_row]:
            c.font = c.font.copy(bold=True)

    for stupac, sirina in zip("ABCDEFG", (9, 46, 10, 10, 13, 13, 24)):
        ws.column_dimensions[stupac].width = sirina
    return _xlsx_odgovor(wb, f"primka-{p.broj_otpremnice or p.id}")


def _za_tekst(s: dict) -> str:
    """„174 ×2, P12 ×1, skladište ×1" — za Excel."""
    za = s.get("za") or ([{"gb": s.get("za_gb"), "kolicina": s.get("kolicina")}] if s.get("za_gb") else [])
    dijelovi = []
    for z in za:
        kol = z.get("kolicina")
        try:
            kol_t = f"{float(kol):g}".replace(".", ",")
        except (TypeError, ValueError):
            kol_t = str(kol or "")
        naziv = "skladište" if z.get("skladiste") else (z.get("gb") or "")
        dijelovi.append(f"{naziv} ×{kol_t}")
    return ", ".join(dijelovi)


def _norm_broj(s: str | None) -> str:
    return "".join(c for c in (s or "").upper() if c.isalnum())


def _ista_otpremnica(db: Session, broj: str):
    """Postojeća primka s istim brojem otpremnice (bez razmaka/crtica), ili None."""
    n = _norm_broj(broj)
    if not n:
        return None
    for p in db.query(Primka).filter(Primka.broj_otpremnice.isnot(None)).all():
        if _norm_broj(p.broj_otpremnice) == n:
            return p
    return None


@router.post("", response_model=PrimkaOut, status_code=201)
def kreiraj(podaci: PrimkaCreate, korisnik: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    stavke = [x.model_dump() for x in podaci.stavke if x.artikl.strip()]
    fotografije = [f for f in (podaci.fotografije or []) if f]
    if not fotografije and podaci.foto:            # kompatibilnost sa starim klijentom
        fotografije = [podaci.foto]
    if not (podaci.dobavljac or podaci.broj_otpremnice or stavke or fotografije):
        raise HTTPException(status_code=400, detail="Primka je prazna — dodaj barem dobavljača, broj otpremnice ili stavku.")
    # Ista otpremnica dvaput (test 20.11.2026.: 6409-03-261 upisana i 26.10.) — Apross bi je
    # ionako odbio („već zaprimljena"), a robu bismo lokalno brojali dvaput.
    if podaci.broj_otpremnice and not podaci.dupli:
        isti = _ista_otpremnica(db, podaci.broj_otpremnice)
        if isti is not None:
            kad = isti.datum.strftime("%d.%m.%Y.") if isti.datum else "ranije"
            raise HTTPException(status_code=409, detail=(
                f"Otpremnica {podaci.broj_otpremnice} je već upisana ({isti.dobavljac or 'primka'}, {kad}"
                + (f", u Aprossu #{isti.apross_broj}" if isti.apross_broj else "") + ")."))
    dob, dob_sifra = (podaci.dobavljac or None), podaci.dobavljac_sifra
    if dob and dob_sifra is None:
        # Stari klijent / ručno upisan naziv → ipak pokušaj spojiti s Apross partnerom.
        n, s = _uskladi_dobavljaca(dob)
        if s is not None:
            dob, dob_sifra = n, s
    p = Primka(
        dobavljac=dob,
        dobavljac_sifra=dob_sifra,
        broj_otpremnice=(podaci.broj_otpremnice or None),
        datum=podaci.datum,
        napomena=(podaci.napomena or None),
        foto_putanja=(fotografije[0] if fotografije else None),
        fotografije=fotografije or None,
        stavke=stavke,
        kreirao_id=korisnik.id,
    )
    db.add(p)
    db.flush()
    from .narudzbe import uskladi_s_primkom
    uskladi_s_primkom(db, p)   # dijelovi s narudžbi → „stiglo" + GB iz narudžbe
    db.commit()
    db.refresh(p)
    return p


@router.patch("/{primka_id}", response_model=PrimkaOut)
def azuriraj(primka_id: int, podaci: PrimkaUpdate, _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    p = db.get(Primka, primka_id)
    if not p:
        raise HTTPException(status_code=404, detail="Primka ne postoji")
    izmjene = podaci.model_dump(exclude_unset=True)
    if izmjene.get("stavke") is not None:
        izmjene["stavke"] = [s for s in izmjene["stavke"] if (s.get("artikl") or "").strip()]
    for polje, vrijednost in izmjene.items():
        setattr(p, polje, vrijednost)
    if "stavke" in izmjene:
        from .narudzbe import uskladi_s_primkom
        uskladi_s_primkom(db, p)
    db.commit()
    db.refresh(p)
    return p


@router.post("/{primka_id}/storno-obradjeno", response_model=PrimkaOut)
def storno_obradjeno(primka_id: int, ponisti: bool = Query(default=False),
                     korisnik: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Storno / odobrenje (povrat dobavljaču) upisan u Apross ručno → zapis da je obrađeno."""
    p = db.get(Primka, primka_id)
    if not p:
        raise HTTPException(status_code=404, detail="Primka ne postoji")
    if not ponisti and not p.je_storno:
        raise HTTPException(status_code=400, detail="Ova primka nije storno ni odobrenje.")
    p.storno_obradjen = None if ponisti else datetime.now().astimezone()
    p.storno_obradio_id = None if ponisti else korisnik.id
    db.commit()
    db.refresh(p)
    return p


@router.post("/uskladi-dobavljace")
def uskladi_dobavljace(_: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Postojeće primke bez Apross šifre dobavljača: naziv kako ga je AI pročitao
    zamijeni pravim Apross partnerom (kad je pogodak jednoznačan)."""
    promijenjeno, nije = [], []
    for p in db.query(Primka).filter(Primka.dobavljac_sifra.is_(None), Primka.dobavljac.isnot(None)).all():
        naziv, sifra = _uskladi_dobavljaca(p.dobavljac)
        if sifra is None:
            nije.append({"id": p.id, "dobavljac": p.dobavljac})
            continue
        promijenjeno.append({"id": p.id, "bilo": p.dobavljac, "sad": naziv, "sifra": sifra})
        p.dobavljac, p.dobavljac_sifra = naziv, sifra
    db.commit()
    return {"promijenjeno": promijenjeno, "nije_pronadjeno": nije}


@router.delete("/{primka_id}", status_code=204)
def obrisi(primka_id: int, _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    p = db.get(Primka, primka_id)
    if not p:
        raise HTTPException(status_code=404, detail="Primka ne postoji")
    p.stavke = []
    from .narudzbe import uskladi_s_primkom
    uskladi_s_primkom(db, p)   # narudžbe s ove primke vraćaju se na „naručeno"
    db.delete(p)
    db.commit()


# --- Dashboard skladišta: naručitelj po dijelu + razduženje na vozila ---------
def _stavke_kopija(p: Primka, idx: int) -> list[dict]:
    stavke = [dict(s) for s in (p.stavke or [])]
    if idx < 0 or idx >= len(stavke):
        raise HTTPException(status_code=404, detail="Stavka ne postoji")
    return stavke


@router.patch("/{primka_id}/stavka/{idx}", response_model=PrimkaOut)
def uredi_stavku(primka_id: int, idx: int, podaci: dict = Body(default={}),
                 _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Uredi stavku: naručitelj (`narucio_id`), za koji kamion je naručena (`za_gb`) i/ili
    oznaka „osnovno sredstvo" (`os`). Mijenja se samo poslano polje."""
    p = db.get(Primka, primka_id)
    if not p:
        raise HTTPException(status_code=404, detail="Primka ne postoji")
    stavke = _stavke_kopija(p, idx)
    izmjena: dict = {}
    if "narucio_id" in podaci:
        v = podaci.get("narucio_id")
        try:
            izmjena["narucio_id"] = int(v) if v not in (None, "") else None
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Neispravan naručitelj.")
    if "os" in podaci:   # osnovno sredstvo — izdaje se u Aprossu, ne na nalog (Toni 17.12.2026.)
        izmjena["os"] = podaci.get("os") in (True, 1, "1", "true")
        if not izmjena["os"]:
            izmjena["os_gb"] = None
    if "os_gb" in podaci and izmjena.get("os", stavke[idx].get("os")):
        # GB uz osnovno sredstvo (Toni 18.12.2026.): popis „Za osnovno sredstvo" po GB-u; u Apross ništa samo.
        from ..izdatnice_auto import poznati_gb
        v = str(podaci.get("os_gb") or "").strip()
        gb_n = poznati_gb(db, v) if v else None
        if v and gb_n is None:
            raise HTTPException(status_code=400, detail="GB nije u registru vozila.")
        izmjena["os_gb"] = gb_n
    if "sifra" in podaci:
        v = str(podaci.get("sifra") or "").strip()
        if v and not v.isdigit():
            raise HTTPException(status_code=400, detail="Šifra artikla mora biti broj.")
        izmjena["sifra"] = int(v) if v else None
    if "artikl" in podaci:   # ispravak naziva (npr. AI je u naziv upisao brojeve drugih dokumenata)
        naziv = " ".join(str(podaci.get("artikl") or "").split())[:300]
        if not naziv:
            raise HTTPException(status_code=400, detail="Naziv artikla ne smije biti prazan.")
        izmjena["artikl"] = naziv
    if "za" in podaci:
        from ..schemas import ocisti_za
        try:
            izmjena["za"] = ocisti_za(podaci.get("za"))
        except ValueError:
            raise HTTPException(status_code=400, detail="Neispravan raspored po vozilima.")
        izmjena["za_gb"] = None
    elif "za_gb" in podaci:   # stari klijent: jedan GB za cijelu količinu
        gb = str(podaci.get("za_gb") or "").strip().upper() or None
        izmjena["za_gb"] = None
        izmjena["za"] = [{"gb": gb, "skladiste": False, "kolicina": stavke[idx].get("kolicina") or 1}] if gb else []
    stavke[idx] = {**stavke[idx], **izmjena}
    p.stavke = stavke
    if "za" in izmjena:
        from .narudzbe import uskladi_s_primkom
        uskladi_s_primkom(db, p)
    if izmjena.get("sifra"):   # već razduženi dijelovi s ove stavke dobiju šifru
        from ..izdatnice_auto import upisi_sifru_izdatnicama
        upisi_sifru_izdatnicama(db, p.id, idx, izmjena["sifra"])
    db.commit()
    db.refresh(p)
    return p


@router.post("/{primka_id}/stavka/{idx}/razduzenje", response_model=PrimkaOut)
def dodaj_razduzenje(primka_id: int, idx: int, podaci: RazduzenjeIn,
                     korisnik: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Dio je otišao na vozilo (GB) u nekoj količini → izdatnica na OTVORENOM nalogu tog GB-a
    (pa sama ide u Apross kad se nalog zatvori). Toni 02.12.2026.: bez rupe u lancu.
    Bez otvorenog naloga (i za primke koje se vode zasebno) → izdatnica bez naloga, čeka slanje
    na Skladište → Izdatnice (Toni 17.12.2026.)."""
    from ..izdatnice_auto import TIPOVI, os_gb
    if podaci.tip is not None and podaci.tip not in TIPOVI:
        raise HTTPException(status_code=400, detail="Nepoznat tip izdatnice.")
    gb = (podaci.gb or "").strip()
    if not gb and podaci.tip == "osnovno":      # osnovno sredstvo koje nije za vozilo → radiona
        gb = os_gb(db) or ""
    if not gb:
        raise HTTPException(status_code=400, detail="Upiši garažni broj (GB).")
    try:
        kol = float(podaci.kolicina)
    except (TypeError, ValueError):
        kol = 0
    if kol <= 0:
        raise HTTPException(status_code=400, detail="Količina mora biti veća od 0.")
    p = db.get(Primka, primka_id)
    if not p:
        raise HTTPException(status_code=404, detail="Primka ne postoji")
    _stavke_kopija(p, idx)   # provjera da stavka postoji (404)
    from ..izdatnice_auto import razduzi_na_nalog
    try:
        razduzi_na_nalog(db, p, idx, gb, kol, korisnik, tip=podaci.tip)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    db.refresh(p)
    return p


@router.delete("/{primka_id}/stavka/{idx}/razduzenje/{rid}", response_model=PrimkaOut)
def obrisi_razduzenje(primka_id: int, idx: int, rid: int,
                      _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    p = db.get(Primka, primka_id)
    if not p:
        raise HTTPException(status_code=404, detail="Primka ne postoji")
    stavke = _stavke_kopija(p, idx)
    razd = list(stavke[idx].get("razduzenja") or [])
    if rid < 0 or rid >= len(razd):
        raise HTTPException(status_code=404, detail="Razduženje ne postoji")
    # Razduženje napravljeno na nalogu („✓ Ugrađeno") → obriši i izdatnicu, ako nije poslana.
    izd_id = razd[rid].get("izdatnica_id") if isinstance(razd[rid], dict) else None
    if izd_id:
        izd = db.get(Izdatnica, izd_id)
        if izd and izd.apross_broj:
            raise HTTPException(status_code=409, detail=f"Već poslano u Apross (izdatnica #{izd.apross_broj}) — ne može se poništiti.")
        if izd:
            db.delete(izd)
    razd.pop(rid)
    stavke[idx] = {**stavke[idx], "razduzenja": razd}
    p.stavke = stavke
    db.commit()
    db.refresh(p)
    return p


# --- Skupno razduživanje primki koje se vode zasebno (Toni 18.12.2026.) ---------------------
# Osoba čije se primke vode zasebno ima zbirne račune s po 200 stavki. GB se upiše uz više stavki
# odjednom (polje „Naručeno za"), pa „Potvrdi sve" razduži sve stavke s upisanim GB-om: nastaju
# izdatnice BEZ NALOGA koje čekaju ručno slanje (postojeći tok) — u Apross se ništa ne šalje samo.
# Sve se može poništiti dok izdatnica nije poslana. Program GB NE pogađa (test na suho 18.12.2026.:
# „zadnji GB za isti dio" točan je u 1 % slučajeva).
SKUPNO_MAX = 2000


def _skupne_stavke(podaci: dict) -> list[dict]:
    lista = podaci.get("stavke") if isinstance(podaci, dict) else None
    if not isinstance(lista, list) or not lista:
        raise HTTPException(status_code=400, detail="Nije označena nijedna stavka.")
    if len(lista) > SKUPNO_MAX:
        raise HTTPException(status_code=400, detail="Previše stavki odjednom.")
    out = []
    for x in lista:
        try:
            out.append({**x, "primka_id": int(x["primka_id"]), "idx": int(x["idx"])})
        except (TypeError, ValueError, KeyError):
            raise HTTPException(status_code=400, detail="Neispravan popis stavki.")
    return out


@router.post("/gb-skupno")
def gb_skupno(podaci: dict = Body(default={}), _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Isti GB uz više stavki odjednom (prazan GB briše upis). Samo „za koje vozilo" — ništa se
    ne razdužuje i ništa ne ide u Apross. `bez_prijedloga` uz prazan GB: osoba je maknula (✕)
    i programov prijedlog, pa se uz te stavke više ne nudi. `zadrzi_upis` (uz prazan GB): miču se
    samo prijedlozi, već upisani GB-ovi ostaju („Makni slabe")."""
    from ..izdatnice_auto import poznati_gb
    from .narudzbe import uskladi_s_primkom
    trazene = _skupne_stavke(podaci)
    v = str(podaci.get("gb") or "").strip()
    gb_n = poznati_gb(db, v) if v else None
    if v and gb_n is None:
        raise HTTPException(status_code=400, detail="GB nije u registru vozila.")
    po_primki: dict[int, list[int]] = {}
    for x in trazene:
        po_primki.setdefault(x["primka_id"], []).append(x["idx"])
    n = 0
    for pid, idxs in po_primki.items():
        p = db.get(Primka, pid)
        if not p:
            continue
        stavke = [dict(s) if isinstance(s, dict) else s for s in (p.stavke or [])]
        for idx in idxs:
            if 0 <= idx < len(stavke) and isinstance(stavke[idx], dict):
                kol = stavke[idx].get("kolicina") or 1
                if gb_n or not podaci.get("zadrzi_upis"):
                    stavke[idx] = {**stavke[idx], "za_gb": None,
                                   "za": ([{"gb": gb_n, "skladiste": False, "kolicina": kol}] if gb_n else [])}
                else:
                    stavke[idx] = dict(stavke[idx])
                if not gb_n and podaci.get("bez_prijedloga") is not None:
                    stavke[idx]["bez_prijedloga"] = bool(podaci.get("bez_prijedloga"))
                n += 1
        p.stavke = stavke
        uskladi_s_primkom(db, p)
    db.commit()
    return {"postavljeno": n, "gb": gb_n}


@router.post("/raspored")
def raspored_stavke(podaci: dict = Body(default={}), _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Količina po GB-u uz JEDNU stavku (Toni 18.12.2026., „komadno"): `raspored` = [{gb, kolicina}]
    je sve što je osoba upisala za količinu koja još nije razdužena (prazno = ništa upisano).
    `bez_gb` = GB-ovi koje je uz tu stavku odbila (program ih više ne nudi), `bez_prijedloga` =
    za ostatak ne nudi ništa. Samo „za koje vozilo" — ništa se ne razdužuje i ništa ne ide u Apross."""
    from ..izdatnice_auto import gb_kljuc, poznati_gb
    from .narudzbe import uskladi_s_primkom
    try:
        p = db.get(Primka, int(podaci.get("primka_id")))
        idx = int(podaci.get("idx"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Neispravan popis stavki.")
    if not p:
        raise HTTPException(status_code=404, detail="Primka ne postoji")
    stavke = _stavke_kopija(p, idx)
    s = stavke[idx]
    lista = podaci.get("raspored")
    if not isinstance(lista, list) or len(lista) > 50:
        raise HTTPException(status_code=400, detail="Neispravan raspored po vozilima.")
    novo: dict[str, dict] = {}
    for x in lista:
        if not isinstance(x, dict):
            raise HTTPException(status_code=400, detail="Neispravan raspored po vozilima.")
        kol = _broj(x.get("kolicina"))
        v = str(x.get("gb") or "").strip()
        if kol <= 0 or not v:
            continue
        gb_n = poznati_gb(db, v)
        if gb_n is None:
            raise HTTPException(status_code=400, detail="GB nije u registru vozila.")
        k = gb_kljuc(gb_n)
        novo[k] = {"gb": gb_n, "skladiste": False, "kolicina": round(novo.get(k, {}).get("kolicina", 0) + kol, 4)}
    razd: dict[str, dict] = {}
    for r in (s.get("razduzenja") or []):
        if isinstance(r, dict) and r.get("gb"):
            k = gb_kljuc(r.get("gb"))
            razd[k] = {"gb": str(r.get("gb")), "kolicina": razd.get(k, {}).get("kolicina", 0) + _broj(r.get("kolicina"))}
    ostalo = _broj(s.get("kolicina")) - sum(x["kolicina"] for x in razd.values())
    if sum(x["kolicina"] for x in novo.values()) > ostalo + 1e-6:
        raise HTTPException(status_code=400, detail="Količina po vozilima je veća od količine stavke.")
    # U rasporedu ostaje i ono što je na isti GB već razduženo (inače bi se novi upis „pojeo").
    za = [z for z in (s.get("za") or []) if isinstance(z, dict) and z.get("skladiste")]
    for k in list(razd) + [k for k in novo if k not in razd]:
        kol = round((razd[k]["kolicina"] if k in razd and k in novo else 0) + (novo[k]["kolicina"] if k in novo else 0), 4)
        if k in novo:
            za.append({"gb": novo[k]["gb"], "skladiste": False, "kolicina": kol})
    izmjena: dict = {"za": za, "za_gb": None}
    if isinstance(podaci.get("bez_gb"), list):
        izmjena["bez_gb"] = sorted({gb_kljuc(g) for g in list(s.get("bez_gb") or []) + podaci["bez_gb"] if gb_kljuc(g)})[:50]
    if podaci.get("bez_prijedloga") is not None:
        izmjena["bez_prijedloga"] = bool(podaci.get("bez_prijedloga"))
    stavke[idx] = {**s, **izmjena}
    p.stavke = stavke
    uskladi_s_primkom(db, p)
    db.commit()
    return {"raspored": [{"gb": x["gb"], "kolicina": x["kolicina"]} for x in novo.values()]}


@router.post("/razduzi-skupno")
def razduzi_skupno(podaci: dict = Body(default={}), korisnik: Korisnik = Depends(skladiste),
                   db: Session = Depends(get_db)):
    """Razduži više stavki odjednom, svaku na svoj GB: [{primka_id, idx, gb, kolicina}]. Samo za
    primke koje se vode zasebno → izdatnice bez naloga (čekaju ručno slanje). Vraća što je
    razduženo (s `izdatnica_id` za „Poništi") i što nije, s razlogom (`kod`)."""
    from ..izdatnice_auto import razduzi_na_nalog
    razduzeno, greske = [], []
    for x in _skupne_stavke(podaci):
        p = db.get(Primka, x["primka_id"])
        idx = x["idx"]
        s = (p.stavke or [])[idx] if p and 0 <= idx < len(p.stavke or []) else None
        red = {"primka_id": x["primka_id"], "idx": idx, "artikl": (s or {}).get("artikl") if isinstance(s, dict) else None}
        if not isinstance(s, dict):
            greske.append({**red, "kod": "stavka"})
            continue
        if not p.izuzeta or s.get("os"):
            greske.append({**red, "kod": "nije_zasebna"})
            continue
        gb = str(x.get("gb") or "").strip()
        try:
            kol = float(x.get("kolicina"))
        except (TypeError, ValueError):
            kol = 0.0
        ostalo = _broj(s.get("kolicina")) - sum(_broj(r.get("kolicina")) for r in (s.get("razduzenja") or [])
                                                 if isinstance(r, dict))
        if not gb:
            greske.append({**red, "kod": "gb"})
            continue
        if kol <= 0 or kol > ostalo + 1e-9:
            greske.append({**red, "kod": "kolicina"})
            continue
        try:
            i = razduzi_na_nalog(db, p, idx, gb, kol, korisnik)
        except ValueError:
            db.rollback()
            greske.append({**red, "kod": "gb", "gb": gb})
            continue
        razduzeno.append({**red, "gb": i.vozilo_gb, "kolicina": kol, "izdatnica_id": i.id,
                          "iznos": round(kol * _broj(s.get("cijena")), 2)})
    return {"razduzeno": razduzeno, "greske": greske}


@router.post("/razduzi-skupno/ponisti")
def ponisti_skupno(podaci: dict = Body(default={}), _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """„Poništi" nakon skupnog razduženja: briše izdatnice bez naloga (po id-u) i njihova
    razduženja na primkama. Što je već poslano u Apross ostaje (broji se u `poslano`)."""
    from ..izdatnice_auto import ukloni_razduzenje
    ids = podaci.get("izdatnice") if isinstance(podaci, dict) else None
    if not isinstance(ids, list) or not ids or len(ids) > SKUPNO_MAX:
        raise HTTPException(status_code=400, detail="Neispravan popis stavki.")
    ponisteno = poslano = 0
    for iid in ids:
        try:
            izd = db.get(Izdatnica, int(iid))
        except (TypeError, ValueError):
            izd = None
        if not izd or not izd.primka_id or izd.nalog_id is not None:
            continue
        if izd.apross_broj:
            poslano += 1
            continue
        ukloni_razduzenje(db, izd)
        db.delete(izd)
        ponisteno += 1
    db.commit()
    return {"ponisteno": ponisteno, "poslano": poslano}


def _broj(x) -> float:
    try:
        return float(str(x).replace(",", ".")) if x not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0
