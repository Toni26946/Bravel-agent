"""Nabava → Cijene dijelova (08.12.2026.): povijest nabavnih cijena iz primki + uvezeni
cjenici dobavljača, usporedba dobavljača (Ciak naspram ostalih) i izvoz u Excel.
Samo čitanje primki; jedino se upisuju cjenici i ručno spojeni zamjenski brojevi.
NIŠTA se ne šalje dobavljačima."""
import os
import threading
import time
import uuid

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from .. import cijene as C
from ..ai import ai_dostupan, parsiraj_cjenik
from ..database import SessionLocal, get_db
from ..models import CjenikStavka, Korisnik, NabavaStavka, Uloga
from ..auth import zahtijevaj_uloge
from .primke import _parse_datum, _xlsx_odgovor

router = APIRouter(prefix="/cijene", tags=["cijene"])

nabava = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)

MAX_DATOTEKA = 20 * 1024 * 1024
_SLIKE = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


@router.get("/dijelovi")
def dijelovi(q: str = Query(default=""), sve: bool = Query(default=False), dobavljac: str = Query(default=""),
             _: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Dijelovi s cijenama po dobavljaču. Bez pretrage samo kupljeni dijelovi (ne cijeli cjenik)."""
    return C.dijelovi(db, q=q, samo_kupljeno=not sve, dobavljac=dobavljac)


@router.get("/dio")
def dio(kljuc: str = Query(...), _: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    d = C.dio(db, kljuc)
    if not d:
        raise HTTPException(status_code=404, detail="Dio nije pronađen.")
    return d


@router.get("/dobavljaci")
def dobavljaci(_: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    return C.dobavljaci(db)


@router.post("/spoji")
def spoji(podaci: dict = Body(...), k: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Ručno spoji dva dijela (zamjenski brojevi) → cijene se uspoređuju kao isti dio."""
    a, b = str(podaci.get("a") or "").strip(), str(podaci.get("b") or "").strip()
    if not a or not b:
        raise HTTPException(status_code=400, detail="Odaberi dva dijela.")
    C.spoji(db, a, b, k.id)
    return C.dio(db, a)


@router.post("/razdvoji")
def razdvoji(podaci: dict = Body(...), _: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    return {"maknuto": C.razdvoji(db, str(podaci.get("kljuc") or ""))}


# --- Cjenici -------------------------------------------------------------------
@router.get("/cjenici")
def cjenici(_: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    return C.cjenici(db)


@router.delete("/cjenik/{uvoz_id}")
def obrisi_cjenik(uvoz_id: str, _: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    n = db.query(CjenikStavka).filter(CjenikStavka.uvoz_id == uvoz_id).delete(synchronize_session=False)
    n += db.query(NabavaStavka).filter(NabavaStavka.uvoz_id == uvoz_id).delete(synchronize_session=False)
    db.commit()
    return {"obrisano": n}


def _dobavljac(naziv: str) -> tuple[str, int | None]:
    """Upisani dobavljač → točan Apross naziv i šifra (ako je Apross povezan), inače kako je upisan."""
    from .primke import _uskladi_dobavljaca
    try:
        tocan, sifra = _uskladi_dobavljaca(naziv)
    except Exception:  # noqa: BLE001
        tocan, sifra = None, None
    return (tocan or naziv.strip()), sifra


_POSLOVI: dict[str, dict] = {}
_LOCK = threading.Lock()


def _ai_uvoz(posao_id: str, data: bytes, mt: str, ime: str, dobavljac: str, vrijedi_od, korisnik_id: int):
    db = SessionLocal()
    try:
        r = parsiraj_cjenik(data, mt)
        stavke = []
        for s in (r.get("stavke") or []):
            if not isinstance(s, dict):
                continue
            k = C.norm_kat(s.get("kat"))
            cijena, rabat, neto = C.parse_broj(s.get("cijena")), C.parse_broj(s.get("rabat")), C.parse_broj(s.get("neto"))
            if neto is None and cijena is not None:
                neto = round(cijena * (1 - (rabat or 0) / 100), 4)
            if k and neto and neto > 0:
                stavke.append({"kat": k, "kat_izvorni": str(s.get("kat")).strip(), "naziv": s.get("naziv"),
                               "brand": s.get("brand") or C.pogodi_brand(s.get("naziv")), "cijena": cijena,
                               "rabat": rabat, "neto": neto, "jmj": s.get("jmj")})
        dob = (dobavljac or r.get("dobavljac") or "").strip()
        if not dob:   # ekran prevodi po kodu
            with _LOCK:
                if posao_id in _POSLOVI:
                    _POSLOVI[posao_id].update({"status": "greska", "kod": "dobavljac", "greska": ""}, ts=time.time())
            return
        naziv, sifra = _dobavljac(dob)
        vod = vrijedi_od or _parse_datum(r.get("vrijedi_od"))
        uvoz_id = C.spremi_cjenik(db, stavke, naziv, sifra, ime, vod, korisnik_id) if stavke else None
        stanje = {"status": "gotovo", "uvoz_id": uvoz_id, "stavki": len(stavke), "dobavljac": naziv,
                  "nepotpuno": bool(r.get("nepotpuno"))}
    except Exception as e:  # noqa: BLE001
        stanje = {"status": "greska", "greska": str(e)[:500]}
    finally:
        db.close()
    with _LOCK:
        if posao_id in _POSLOVI:
            _POSLOVI[posao_id].update(stanje, ts=time.time())


@router.post("/cjenik")
async def uvezi_cjenik(datoteka: UploadFile = File(...), dobavljac: str = Form(default=""),
                       vrijedi_od: str = Form(default=""), k: Korisnik = Depends(nabava),
                       db: Session = Depends(get_db)):
    """Uvoz cjenika: Excel/CSV odmah; PDF ili slika čita AI u pozadini ({posao_id})."""
    data = await datoteka.read()
    if len(data) > MAX_DATOTEKA:
        raise HTTPException(status_code=413, detail="Datoteka je prevelika (najviše 20 MB).")
    ime = datoteka.filename or "cjenik"
    ext = os.path.splitext(ime.lower())[1]
    vod = _parse_datum(vrijedi_od)
    if ext == ".pdf" or ext in _SLIKE:
        if not ai_dostupan():
            raise HTTPException(status_code=503, detail="AI čitanje nije dostupno.")
        mt = "application/pdf" if ext == ".pdf" else _SLIKE[ext]
        posao_id = uuid.uuid4().hex
        with _LOCK:
            for kk in [kk for kk, v in _POSLOVI.items() if time.time() - v["ts"] > 1800]:
                _POSLOVI.pop(kk, None)
            _POSLOVI[posao_id] = {"status": "radi", "ts": time.time()}
        threading.Thread(target=_ai_uvoz, args=(posao_id, data, mt, ime, dobavljac, vod, k.id), daemon=True).start()
        return {"posao_id": posao_id}
    try:
        redovi = C.redovi_iz_datoteke(ime, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:  # noqa: BLE001 — oštećena / nije pravi Excel
        raise HTTPException(status_code=400, detail="Datoteku nije moguće pročitati.")
    if C.zaglavlje_povijesti(redovi):
        # Povijest nabave (datum, dobavljač, artikl, vrijednost) — dobavljač je u svakom retku
        stavke, presk = C.parse_povijest(redovi)
        if not stavke:
            raise HTTPException(status_code=400, detail="U datoteci nisu pronađeni stupci kataloški broj/šifra i cijena.")
        # spaja s već uvezenim (bez dupliranja); baza u niti da veliki izvoz ne zaustavi ostale zahtjeve
        rez = await run_in_threadpool(C.spoji_povijest, db, stavke, ime, k.id)
        return {"status": "gotovo", "vrsta": "povijest", **rez, "stavki": len(stavke),
                "preskoceno": presk, "dobavljaca": len({s["dobavljac"] for s in stavke}),
                "od": min(s["datum"] for s in stavke).isoformat(), "do": max(s["datum"] for s in stavke).isoformat(),
                "procjena": sum(1 for s in stavke if s["procjena"])}
    if not dobavljac.strip():
        raise HTTPException(status_code=400, detail="Upiši dobavljača.")
    stavke, presk = C.parse_tablicu(redovi)
    if not stavke:
        raise HTTPException(status_code=400, detail="U datoteci nisu pronađeni stupci kataloški broj/šifra i cijena.")
    naziv, sifra = _dobavljac(dobavljac)
    uvoz_id = C.spremi_cjenik(db, stavke, naziv, sifra, ime, vod, k.id)
    return {"status": "gotovo", "uvoz_id": uvoz_id, "stavki": len(stavke), "preskoceno": presk, "dobavljac": naziv}


@router.get("/cjenik/posao/{posao_id}")
def cjenik_posao(posao_id: str, _: Korisnik = Depends(nabava)):
    with _LOCK:
        p = dict(_POSLOVI.get(posao_id) or {})
    if not p:
        raise HTTPException(status_code=404, detail="Čitanje nije pronađeno — pošalji datoteku ponovno.")
    p.pop("ts", None)
    return p


# --- Izvoz ----------------------------------------------------------------------
@router.get("/izvoz.xlsx")
def izvoz(q: str = Query(default=""), _: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    dd = C.dijelovi(db, q=q)
    wb = Workbook()
    ws = wb.active
    ws.title = "Dijelovi"
    ws.append(["Kataloški broj", "Naziv", "Brand", "Kupnji", "Količina", "Ukupno (EUR)", "Zadnja cijena",
               "Zadnji datum", "Najniža cijena", "Najjeftiniji dobavljač", "Prosjek", "Trend %", "Dobavljača",
               "Ciak skuplji %", "Ciak cijena", "Najbolji drugi", "Ciljna cijena", "Ciljna — kod koga", "Ciljna — datum",
               "Procjena cijene", "GB"])
    crveno = PatternFill("solid", fgColor="FDE2E1")
    for s in dd:
        c = s["ciak"] or {}
        ws.append([s["kat"], s["naziv"], s["brand"], s["kupnji"], s["kolicina"], s["iznos"], s["zadnja"],
                   s["zadnji_datum"], s["najniza"], s["najniza_dobavljac"], s["prosjek"], s["trend"], s["dobavljaca"],
                   c.get("posto"), c.get("ciak"), c.get("drugi_dobavljac"), s["ciljna"], s["ciljna_dobavljac"],
                   s["ciljna_datum"], "DA" if s["procjena"] else "", ", ".join(s["gb"])])
        if (c.get("posto") or 0) > 0:
            for cel in ws[ws.max_row]:
                cel.fill = crveno
    w2 = wb.create_sheet("Povijest")
    w2.append(["Datum", "Kataloški broj", "Naziv", "Dobavljač", "Cijena bez PDV (EUR)", "Količina", "Jedinica",
               "Rabat %", "Izvor", "Otpremnica", "GB", "Nalog", "Procjena cijene"])
    svi = C.zapisi(db)
    kljucevi = {s["kljuc"] for s in dd}
    grupe = C._grupiraj(db, svi)
    for kljuc in kljucevi:
        for z in sorted(grupe.get(kljuc, []), key=lambda z: z["datum"] or ""):
            w2.append([z["datum"], z["kat"], z["naziv"], z["dobavljac"], z["cijena"], z["kolicina"], z["jedinica"],
                       z["rabat"], z["izvor"], z.get("broj_otpremnice") or z.get("izvor_datoteka"), ", ".join(z["gb"]),
                       ", ".join(str(n["broj"] or n["id"]) for n in z["nalozi"]), "DA" if z.get("procjena") else ""])
    w3 = wb.create_sheet("Dobavljači")
    w3.append(["Dobavljač", "Ukupno (EUR)", "Stavki", "Dijelova", "Usporedivih dijelova", "Najjeftiniji (puta)",
               "Prosječno skuplji %", "Stavki u cjeniku", "Zadnja kupnja"])
    for a in C.dobavljaci(db):
        w3.append([a["dobavljac"], a["ukupno"], a["stavki"], a["dijelova"], a["usporedivih"], a["najjeftiniji"],
                   a["prosjecno_skuplji"], a["cjenik_stavki"], a["zadnja_kupnja"]])
    w4 = wb.create_sheet("Napomena")
    w4.append(["POVJERLJIVO — interna podloga za pregovaranje. Ne prikazivati i ne slati dobavljačima."])
    w4.append(["Cijene su jedinične, bez PDV-a, EUR. „Procjena cijene = DA“: izvoz nije imao količinu, "
               "jedinična je procijenjena iz vrijednosti retka."])
    w4.append(["Ciljna cijena = najniža jedinična cijena kod bilo kojeg dobavljača u zadnjih 12 mjeseci."])
    w4["A1"].font = Font(bold=True, color="B3261E")
    w4.column_dimensions["A"].width = 110
    for w in (ws, w2, w3):
        for cel in w[1]:
            cel.font = Font(bold=True)
        w.freeze_panes = "A2"
        for stupac in w.columns:
            w.column_dimensions[stupac[0].column_letter].width = min(48, max(10, max(len(str(c.value or "")) for c in stupac[:200]) + 2))
    return _xlsx_odgovor(wb, "cijene-dijelova")
