"""Skladište → „Evidencija artikala" (Toni 17.12.2026.): „trebam evidenciju svih artikala i
rezerviranih i izdanih da mogu vidjeti i skinuti".

Jedan redak = jedna stavka (dio) upisana na radni nalog — isti oblik kao evidencija u Aprossu:
Garažni broj · Radnik · Artikl (šifra) · Vrijeme evidentiranja · Vanjski · Količina · Vrijednost,
red „Ukupno" gore, poredano po GB pa artiklu. Uz to status:
  - rezervirano = dio je na nalogu, a još NIJE razdužen u Aprossu (nalog je otvoren ili tek zatvoren),
  - izdano      = razduženo, ima broj izdatnice iz Aprossa,
  - zapelo      = trebalo je otići u Apross, a nije (razlog uz stavku).
„Razduži sada" pošalje JEDNU stavku u Apross odmah (ne čeka zatvaranje naloga). Druga kartica:
po artiklu — stanje (Apross), rezervirano, raspoloživo = stanje − rezervirano.
Ništa se ne briše; jedina izmjena je slanje stavke u Apross na klik skladištara.
"""
import threading
import unicodedata
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import aross
from ..auth import zahtijevaj_uloge
from ..database import get_db
from ..izdatnice_auto import _skladiste_roba, gb_kljuc, napomena_izdatnice, tip_izd
from ..models import Izdatnica, Korisnik, Nalog, Primka, StatusNaloga, Uloga

router = APIRouter(prefix="/evidencija-artikala", tags=["evidencija-artikala"])
skladiste = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)

STATUSI = ("rezervirano", "izdano", "zapelo")
_ZAGREB = ZoneInfo("Europe/Zagreb")
_ZAVRSENI = (StatusNaloga.gotov, StatusNaloga.zatvoren)
# Zatvoren nalog šalje stavke sam nakon 30 min (izdatnice_auto); što i nakon sat vremena
# nije u Aprossu, zapelo je.
_CEKANJE = timedelta(hours=1)
_brava = threading.Lock()   # jedan „Razduži sada" odjednom (dvoklik ne smije poslati dvaput)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)   # SQLite vraća bez zone — u bazi je UTC


def _norm(s) -> str:
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn").replace("đ", "d")


def je_vanjski(i: Izdatnica) -> bool:
    """„Vanjski" = nije artikl s našeg skladišta: nema Apross šifru i nije došao primkom
    (usluga / dio izvana upisan rukom). Takva stavka se ne može razdužiti sa skladišta."""
    return not i.artikl_sifra and not i.primka_id


def status_stavke(i: Izdatnica, nalog: Nalog | None, sada: datetime) -> tuple[str, str | None]:
    """(status, razlog). Razlog je tekst greške iz slanja ili kod „zatvoren"."""
    if i.apross_broj:
        return "izdano", None
    if i.apross_greska:
        return "zapelo", i.apross_greska
    if nalog is not None and nalog.status in _ZAVRSENI:
        zatv = _utc(nalog.zatvoren)
        if zatv is None or sada - zatv > _CEKANJE:
            return "zapelo", "zatvoren"
    return "rezervirano", None


def izuzete_primke(db: Session) -> tuple[set[int], list[str]]:
    """(id-evi primki, imena osoba) čije se primke ne uzimaju u obzir — isto pravilo kao u
    usporedbi cijena (`cijene.BEZ_PRIMKI_KORISNIKA`; Toni 17.12.2026.: „nisi maknul Laurine
    primke, ili stavi opciju da se maknu")."""
    from ..cijene import _izostavljeni_korisnici
    kor = _izostavljeni_korisnici(db)
    if not kor:
        return set(), []
    imena = sorted({ime for (ime,) in db.query(Korisnik.ime).filter(Korisnik.id.in_(kor)).all() if ime}, key=_norm)
    return {pid for (pid,) in db.query(Primka.id).filter(Primka.kreirao_id.in_(kor)).all()}, imena


def _gb_red(gb: str):
    k = gb_kljuc(gb)
    return (0, int(k), "") if k.isdigit() else (1, 0, k)


def svi_redovi(db: Session, sada: datetime | None = None) -> list[dict]:
    """Sve stavke na nalozima, poredane po GB pa artiklu (kao u Aprossu)."""
    sada = sada or datetime.now(timezone.utc)
    izd = db.query(Izdatnica).all()
    izuzete, _imena = izuzete_primke(db)
    nalozi = {n.id: n for n in db.query(Nalog).filter(Nalog.id.in_({i.nalog_id for i in izd if i.nalog_id is not None})).all()} if izd else {}
    out = []
    for i in izd:
        n = nalozi.get(i.nalog_id)
        status, razlog = status_stavke(i, n, sada)
        vanjski = je_vanjski(i)
        kreiran = _utc(i.kreiran)
        out.append({
            "id": i.id,
            "gb": (i.vozilo_gb or ((n.vozilo.gb if n and n.vozilo else "") or "")).strip(),
            "radnik": (i.kreirao.ime if i.kreirao else None),
            "artikl": i.artikl_naziv, "sifra": i.artikl_sifra, "kataloski": i.kataloski,
            "vrijeme": kreiran.isoformat() if kreiran else None,
            "datum": kreiran.astimezone(_ZAGREB).date().isoformat() if kreiran else None,
            "vanjski": vanjski,
            "primka_izuzeta": bool(i.primka_id and i.primka_id in izuzete),
            "kolicina": i.kolicina, "jmj": i.jmj, "cijena": i.cijena,
            "vrijednost": round((i.kolicina or 0) * i.cijena, 2) if i.cijena is not None else None,
            "status": status, "apross_broj": i.apross_broj, "razlog": razlog,
            "nalog_id": i.nalog_id, "nalog_broj": (n.broj if n else None),
            "nalog_status": (n.status.value if n else None),
            # izdatnica bez naloga (vezana samo uz GB) šalje se s kartice Izdatnice → Bez naloga
            "moze_razduziti": status != "izdano" and bool(i.artikl_sifra) and i.nalog_id is not None,
        })
    out.sort(key=lambda r: (_gb_red(r["gb"]), _norm(r["artikl"]), r["vrijeme"] or "", r["id"]))
    return out


def filtriraj(redovi: list[dict], status: str = "", gb: str = "", radnik: str = "", q: str = "",
              od: date | None = None, do: date | None = None) -> list[dict]:
    gbk = gb_kljuc(gb) if (gb or "").strip() else ""
    qn = _norm(q.strip())
    out = []
    for r in redovi:
        if status and r["status"] != status:
            continue
        if gbk and gb_kljuc(r["gb"]) != gbk:
            continue
        if radnik and (r["radnik"] or "") != radnik:
            continue
        if qn and qn not in _norm(f"{r['artikl']} {r['sifra'] or ''} {r['kataloski'] or ''}"):
            continue
        if (od or do) and not r["datum"]:
            continue
        if od and r["datum"] < od.isoformat():
            continue
        if do and r["datum"] > do.isoformat():
            continue
        out.append(r)
    return out


def _ukupno(redovi: list[dict]) -> dict:
    return {"stavki": len(redovi),
            "kolicina": round(sum(r["kolicina"] or 0 for r in redovi), 3),
            "vrijednost": round(sum(r["vrijednost"] or 0 for r in redovi), 2)}


def bez_izuzetih(redovi: list[dict], bez_primki: bool = True) -> list[dict]:
    return [r for r in redovi if not r["primka_izuzeta"]] if bez_primki else redovi


def pregled(db: Session, status: str = "", gb: str = "", radnik: str = "", q: str = "",
            od: date | None = None, do: date | None = None, sada: datetime | None = None,
            bez_primki: bool = True) -> dict:
    sve = svi_redovi(db, sada)
    svi = bez_izuzetih(sve, bez_primki)
    bez_statusa = filtriraj(svi, "", gb, radnik, q, od, do)
    redovi = [r for r in bez_statusa if not status or r["status"] == status]
    brojevi = {"sve": len(bez_statusa)}
    for s in STATUSI:
        brojevi[s] = sum(1 for r in bez_statusa if r["status"] == s)
    return {"redovi": redovi, "ukupno": _ukupno(redovi), "brojevi": brojevi,
            "radnici": sorted({r["radnik"] for r in svi if r["radnik"]}, key=_norm),
            # kvačica „bez primki …": čije se primke izostavljaju i koliko je stavki time skriveno
            "izuzeti": izuzete_primke(db)[1], "izuzeto": len(sve) - len(svi),
            "apross": aross.konfigurirano(db)}


def _stanje_apross(db: Session, skladiste: str | None = None) -> dict | None:
    """{šifra: stanje (zbroj svih skladišta)} ili None kad Apross nije dostupan.
    Uz `skladiste` (naziv, npr. „Roba") samo stanje tog skladišta."""
    try:
        from .narudzbe import _apross_stanje
        mapa = _apross_stanje(db)
    except Exception:  # noqa: BLE001 — bez Aprossa: stanje se ne prikazuje, ostalo radi
        return None
    if mapa is None:
        return None
    samo = (skladiste or "").strip().lower()
    return {s: round(sum(st for naz, st in lista if not samo or str(naz or "").strip().lower() == samo), 3)
            for s, lista in mapa.items()}


def po_artiklu(redovi: list[dict], stanje: dict | None) -> list[dict]:
    """Po artiklu: stanje (Apross), rezervirano (sve što još nije razduženo), raspoloživo,
    izdano. Upozorenje kad je rezervirano više nego što ima na stanju."""
    grupe: dict = {}
    for r in redovi:
        if r["vanjski"]:
            continue   # nije sa skladišta — ne dira stanje
        k = r["sifra"] if r["sifra"] is not None else "n:" + _norm(r["artikl"])
        g = grupe.get(k)
        if g is None:
            g = grupe[k] = {"sifra": r["sifra"], "artikl": r["artikl"], "kataloski": r["kataloski"],
                            "jmj": r["jmj"], "rezervirano": 0.0, "zapelo": 0.0, "izdano": 0.0, "stavki": 0}
        g["stavki"] += 1
        g["kataloski"] = g["kataloski"] or r["kataloski"]
        if r["status"] == "izdano":
            g["izdano"] += r["kolicina"] or 0
        else:
            g["rezervirano"] += r["kolicina"] or 0
            if r["status"] == "zapelo":
                g["zapelo"] += r["kolicina"] or 0
    out = []
    for g in grupe.values():
        for p in ("rezervirano", "zapelo", "izdano"):
            g[p] = round(g[p], 3)
        st = None
        if stanje is not None and g["sifra"] is not None:
            st = stanje.get(int(g["sifra"]), 0.0)
        g["stanje"] = st
        g["raspolozivo"] = round(st - g["rezervirano"], 3) if st is not None else None
        g["upozorenje"] = st is not None and g["rezervirano"] > 0 and g["rezervirano"] > st
        out.append(g)
    out.sort(key=lambda g: (not g["upozorenje"], -g["rezervirano"], _norm(g["artikl"])))
    return out


# --- rute ----------------------------------------------------------------------
def _provjeri_status(status: str) -> str:
    return status if status in STATUSI else ""


@router.get("")
def evidencija(status: str = Query(default="", max_length=20), gb: str = Query(default="", max_length=40),
               radnik: str = Query(default="", max_length=120), q: str = Query(default="", max_length=100),
               od: date | None = None, do: date | None = None, bez_primki: bool = True,
               _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Stavke na nalozima s filtrima (status, GB, radnik, artikl, datum od–do) + red Ukupno."""
    return pregled(db, _provjeri_status(status), gb, radnik, q, od, do, bez_primki=bez_primki)


@router.get("/po-artiklu")
def evidencija_po_artiklu(q: str = Query(default="", max_length=100), bez_primki: bool = True,
                          _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Po artiklu: stanje iz Aprossa, rezervirano na nalozima, raspoloživo."""
    stanje = _stanje_apross(db)
    redovi = bez_izuzetih(svi_redovi(db), bez_primki)
    return {"artikli": po_artiklu(filtriraj(redovi, q=q), stanje), "apross": stanje is not None,
            "izuzeti": izuzete_primke(db)[1]}


class RazduziIn(BaseModel):
    izdatnica_id: int


@router.post("/razduzi")
def razduzi_sada(p: RazduziIn, _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """„Razduži sada": jedna stavka naloga odmah ide u Apross kao izdatnica na mjesto troška = GB
    (ne čeka zatvaranje naloga). Kad nalog kasnije bude gotov, automatika šalje samo ostatak."""
    if not aross.konfigurirano(db):
        raise HTTPException(status_code=503, detail="APROSS nije povezan.")
    with _brava:
        i = db.get(Izdatnica, p.izdatnica_id)
        if i is None:
            raise HTTPException(status_code=404, detail="Stavka ne postoji.")
        db.refresh(i)
        if i.apross_broj:
            raise HTTPException(status_code=409, detail="Stavka je već u Aprossu.")
        if not i.artikl_sifra:
            raise HTTPException(status_code=400, detail="Stavka nema Apross šifru artikla — ne može se razdužiti.")
        if i.nalog_id is None:
            raise HTTPException(status_code=400,
                                detail="Stavka nije na radnom nalogu — šalje se s kartice Izdatnice, Bez naloga.")
        nalog = db.get(Nalog, i.nalog_id)
        if nalog is None:
            raise HTTPException(status_code=404, detail="Nalog ne postoji")
        from .integracije import _nadji_mjesto_troska
        gb = (nalog.vozilo.gb if nalog.vozilo else "") or i.vozilo_gb or ""
        try:
            mt = _nadji_mjesto_troska(db, nalog)
            if not mt:
                raise aross.ArossGreska("mjesto troška (GB) nije pronađeno u Aprossu")
            kad = (_utc(nalog.zatvoren) or datetime.now(timezone.utc)).astimezone(_ZAGREB).date().isoformat()
            rez = aross.kreiraj_izdatnicu(
                f"N{nalog.id}-{i.id}", kad, _skladiste_roba(db), int(mt.get("sifra")),
                [{"sifraArtikla": i.artikl_sifra, "kolicina": i.kolicina}],
                napomena_izdatnice(tip_izd(i), f"Radni nalog {nalog.broj}" + (f", GB {gb}" if gb else "")), db=db)
            erp = rez[0].get("erpBrojIzdatnice") if isinstance(rez, list) and rez and isinstance(rez[0], dict) else None
            if erp is None:
                raise aross.ArossGreska(f"Apross nije vratio broj izdatnice: {str(rez)[:150]}")
        except Exception as e:  # noqa: BLE001 — razlog ostaje uz stavku („zapelo") i ide korisniku
            i.apross_greska = str(e)[:250]
            db.commit()
            raise HTTPException(status_code=502, detail=str(e)[:250])
        i.apross_broj = int(erp)
        i.apross_greska = None
        db.commit()
        return {"ok": True, "id": i.id, "apross_broj": int(erp)}


# --- Excel ---------------------------------------------------------------------
_XL = {
    "hr": {"list1": "Evidencija", "list2": "Po artiklu", "ukupno": "Ukupno", "da": "DA", "ne": "NE",
           "z1": ["Garažni broj", "Radnik", "Artikl", "Šifra", "Vrijeme evidentiranja", "Vanjski", "Količina",
                  "JM", "Vrijednost (EUR)", "Status", "Apross br. izdatnice", "Radni nalog", "Razlog"],
           "z2": ["Šifra", "Artikl", "Kataloški broj", "JM", "Stanje (Apross)", "Rezervirano", "Raspoloživo", "Izdano"],
           "rezervirano": "rezervirano", "izdano": "izdano", "zapelo": "zapelo",
           "zatvoren": "nalog je zatvoren, a stavka nije otišla u Apross"},
    "en": {"list1": "Records", "list2": "By item", "ukupno": "Total", "da": "YES", "ne": "NO",
           "z1": ["Fleet no.", "Worker", "Item", "Code", "Recorded on", "External", "Quantity",
                  "Unit", "Value (EUR)", "Status", "Apross issue no.", "Work order", "Reason"],
           "z2": ["Code", "Item", "Catalogue no.", "Unit", "Stock (Apross)", "Reserved", "Available", "Issued"],
           "rezervirano": "reserved", "izdano": "issued", "zapelo": "stuck",
           "zatvoren": "the work order is closed, but the item did not reach Apross"},
}


def izgradi_excel(redovi: list[dict], artikli: list[dict], jezik: str = "hr"):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    x = _XL["hr" if (jezik or "hr").lower().startswith("hr") else "en"]
    debelo, siva = Font(bold=True), PatternFill("solid", fgColor="E8EEF7")
    wb = Workbook()
    ws = wb.active
    ws.title = x["list1"]
    ws.append(x["z1"])
    u = _ukupno(redovi)
    ws.append([x["ukupno"], None, None, None, None, None, u["kolicina"], None, u["vrijednost"], None, None, None, None])
    for red in (ws[1], ws[2]):
        for c in red:
            c.font = debelo
    for c in ws[2]:
        c.fill = siva
    for r in redovi:
        kad = datetime.fromisoformat(r["vrijeme"]).astimezone(_ZAGREB).replace(tzinfo=None) if r["vrijeme"] else None
        razlog = x["zatvoren"] if r["razlog"] == "zatvoren" else r["razlog"]
        ws.append([r["gb"], r["radnik"], f"{r['artikl']} ({r['sifra']})" if r["sifra"] else r["artikl"], r["sifra"],
                   kad, x["da"] if r["vanjski"] else x["ne"], r["kolicina"], r["jmj"], r["vrijednost"],
                   x[r["status"]], r["apross_broj"], r["nalog_broj"], razlog])
    for red in ws.iter_rows(min_row=3, min_col=5, max_col=5):
        red[0].number_format = "DD.MM.YYYY HH:MM"
    for red in ws.iter_rows(min_row=2, min_col=9, max_col=9):
        red[0].number_format = "#,##0.00"
    for stupac, sirina in zip("ABCDEFGHIJKLM", (13, 24, 48, 9, 19, 9, 10, 7, 15, 13, 18, 16, 44)):
        ws.column_dimensions[stupac].width = sirina
    ws.freeze_panes = "A3"

    wa = wb.create_sheet(x["list2"])
    wa.append(x["z2"])
    for c in wa[1]:
        c.font = debelo
    for a in artikli:
        wa.append([a["sifra"], a["artikl"], a["kataloski"], a["jmj"], a["stanje"], a["rezervirano"],
                   a["raspolozivo"], a["izdano"]])
    for stupac, sirina in zip("ABCDEFGH", (9, 48, 20, 7, 15, 13, 13, 10)):
        wa.column_dimensions[stupac].width = sirina
    wa.freeze_panes = "A2"
    return wb


@router.get("/izvoz.xlsx")
def izvoz(request: Request, status: str = Query(default="", max_length=20), gb: str = Query(default="", max_length=40),
          radnik: str = Query(default="", max_length=120), q: str = Query(default="", max_length=100),
          od: date | None = None, do: date | None = None, bez_primki: bool = True,
          _: Korisnik = Depends(skladiste), db: Session = Depends(get_db)):
    """Excel onoga što je na ekranu (isti filtri i kvačica): list „Evidencija" + list „Po artiklu"."""
    from .primke import _xlsx_odgovor
    redovi = pregled(db, _provjeri_status(status), gb, radnik, q, od, do, bez_primki=bez_primki)["redovi"]
    artikli = po_artiklu(redovi, _stanje_apross(db))
    wb = izgradi_excel(redovi, artikli, request.headers.get("x-jezik") or "hr")
    return _xlsx_odgovor(wb, "evidencija-artikala")
