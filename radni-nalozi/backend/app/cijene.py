"""Povijest cijena dijelova (Nabava → Cijene dijelova, 08.12.2026.).

Izvori:
  - primke (stavke otpremnica) — stvarne nabavne cijene po dobavljaču i datumu,
  - uvezeni cjenici dobavljača (`CjenikStavka`) — npr. ugovorni cjenik Ciaka.

Isti dio se prepoznaje po NORMALIZIRANOM kataloškom broju (bez razmaka, crtica i točaka,
velika slova), po Apross šifri artikla i po ručno spojenim zamjenskim brojevima
(`ZamjenskiBroj`). Cijene su jedinične, bez PDV-a, u EUR.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from sqlalchemy.orm import Session

from .models import CjenikStavka, Izdatnica, Nalog, NarudzbaDio, Primka, ZamjenskiBroj

# Poznati proizvođači dijelova — brand se pogađa iz naziva kad ga dokument ne navodi.
BRANDOVI = (
    "BOSCH", "MANN", "HENGST", "MAHLE", "KNECHT", "DONALDSON", "FLEETGUARD", "FILTRON", "UFI",
    "WIX", "KNORR", "WABCO", "HALDEX", "FEBI", "SACHS", "TEXTAR", "JURID", "FERODO", "BREMBO",
    "TRW", "LEMFORDER", "LEMFÖRDER", "MEYLE", "DT SPARE", "DIESEL TECHNIC", "SAMPA", "CONTITECH",
    "CONTINENTAL", "GATES", "DAYCO", "SKF", "FAG", "INA", "LUK", "VALEO", "HELLA", "OSRAM",
    "PHILIPS", "NGK", "DENSO", "DELPHI", "VDO", "BERU", "ELRING", "VICTOR REINZ", "REINZ",
    "CORTECO", "FRENKIT", "MICHELIN", "BRIDGESTONE", "GOODYEAR", "PIRELLI", "HANKOOK", "KUMHO",
    "CASTROL", "MOTUL", "SHELL", "MOBIL", "TOTAL", "INA", "VARTA", "EXIDE", "BANNER", "FLEXIBLE",
    "MAN", "VOLVO", "SCANIA", "MERCEDES", "DAF", "IVECO", "RENAULT", "SCHMITZ", "KRONE", "SAF",
    "BPW", "JOST", "HIAB", "PALFINGER", "MEILLER", "BEHR", "NISSENS", "NRF", "PIERBURG", "ZF",
    "VADEN", "PE AUTOMOTIVE", "FEBI BILSTEIN", "ST TEMPLIN", "HELLA PAGID", "LIQUI MOLY",
)

_RE_ZAGRADA = re.compile(r"\(([^()]+)\)\s*$")
# Statistička KPD oznaka (npr. SKUBA „46.72.02") — ista za mnogo različitih artikala, nije kat. broj.
_RE_KPD = re.compile(r"^\s*\d{2}\.\d{2}(\.\d{1,2})?\s*$")


def norm_kat(s) -> str:
    """Kataloški broj → samo slova i znamenke, velika slova („13.0460-2796.2" → „1304602796 2")."""
    return re.sub(r"[^0-9A-Z]", "", str(s or "").upper())


def _je_kat(n: str) -> bool:
    """Liči li normaliziran niz na kataloški broj (a ne na „4L" ili „KOM")?"""
    return len(n) >= 4 and any(c.isdigit() for c in n)


def kat_iz_naziva(artikl: str) -> tuple[str, str | None]:
    """„Disk pločice (13.0460-2796.2)" → („Disk pločice", „13.0460-2796.2")."""
    a = str(artikl or "").strip()
    m = _RE_ZAGRADA.search(a)
    if m and _RE_KPD.match(m.group(1)):
        return a[: m.start()].strip() or a, None
    if m and _je_kat(norm_kat(m.group(1))):
        return a[: m.start()].strip() or a, m.group(1).strip()
    return a, None


def pogodi_brand(naziv: str | None) -> str | None:
    t = " " + re.sub(r"[^0-9A-ZČĆŽŠĐÖ]+", " ", str(naziv or "").upper()) + " "
    for b in BRANDOVI:
        if f" {b} " in t:
            return b
    return None


def _norm_naziv(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^0-9A-ZČĆŽŠĐ ]", " ", str(s or "").upper())).strip()


def dob_kljuc(naziv: str | None, sifra: int | None = None) -> str:
    if sifra:
        return f"P:{sifra}"
    t = _norm_naziv(naziv or "")
    t = re.sub(r"\b(D O O|DOO|D D|J D O O|GMBH|SRL|SPA)\b", "", t).strip()
    return "D:" + (t or "?")


def je_ciak(naziv: str | None) -> bool:
    return "CIAK" in str(naziv or "").upper()


def _broj(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


class _Unija:
    def __init__(self):
        self.r: dict[str, str] = {}

    def nadji(self, x: str) -> str:
        self.r.setdefault(x, x)
        while self.r[x] != x:
            self.r[x] = self.r[self.r[x]]
            x = self.r[x]
        return x

    def spoji(self, a: str, b: str) -> None:
        ra, rb = self.nadji(a), self.nadji(b)
        if ra != rb:
            # stabilan predstavnik: K: < N: < S: po abecedi, pa manji niz
            if (ra[0], ra) > (rb[0], rb):
                ra, rb = rb, ra
            self.r[rb] = ra


def _veze_naloga(db: Session) -> dict[tuple[int, int], set[int]]:
    """(primka_id, idx) → nalozi na koje je dio otišao (narudžba ili izdatnica)."""
    veze: dict[tuple[int, int], set[int]] = defaultdict(set)
    for pid, idx, nid in db.query(NarudzbaDio.primka_id, NarudzbaDio.primka_idx, NarudzbaDio.nalog_id).filter(
            NarudzbaDio.primka_id.isnot(None)).all():
        if nid and idx is not None:
            veze[(pid, idx)].add(nid)
    for pid, idx, nid in db.query(Izdatnica.primka_id, Izdatnica.primka_idx, Izdatnica.nalog_id).filter(
            Izdatnica.primka_id.isnot(None)).all():
        if nid and idx is not None:
            veze[(pid, idx)].add(nid)
    return veze


def zapisi(db: Session) -> list[dict]:
    """Svi zapisi cijena (primke + cjenici), svaki s ključevima dijela za spajanje."""
    out: list[dict] = []
    veze = _veze_naloga(db)
    brojevi = dict(db.query(Nalog.id, Nalog.broj).all()) if veze else {}
    primke = db.query(Primka).all()
    # isti dobavljač ponekad bez Apross šifre (stare primke) → veži po nazivu na šifru
    sifra_po_nazivu = {dob_kljuc(p.dobavljac): p.dobavljac_sifra for p in primke if p.dobavljac_sifra}

    def dk(naziv, sifra):
        return dob_kljuc(naziv, sifra or sifra_po_nazivu.get(dob_kljuc(naziv)))

    for p in primke:
        d = p.datum or (p.kreiran.date() if p.kreiran else None)
        for idx, s in enumerate(p.stavke or []):
            cij = _broj(s.get("cijena"))
            if cij is None or cij <= 0:
                continue
            naziv, kat = kat_iz_naziva(s.get("artikl"))
            kljucevi = []
            if kat:
                kljucevi.append("K:" + norm_kat(kat))
            if s.get("sifra"):
                kljucevi.append(f"S:{s.get('sifra')}")
            if not kljucevi:
                kljucevi.append("N:" + _norm_naziv(naziv))
            gbs = []
            for z in (s.get("za") or []):
                g = str(z.get("gb") or "").strip().upper()
                if g and not z.get("skladiste") and g not in gbs:
                    gbs.append(g)
            for r in (s.get("razduzenja") or []):
                g = str(r.get("gb") or "").strip().upper()
                if g and not r.get("sa_skladista") and g not in gbs:
                    gbs.append(g)
            nalozi = sorted(veze.get((p.id, idx), set()))
            out.append({
                "izvor": "primka", "kljucevi": kljucevi, "kat": kat, "naziv": naziv,
                "brand": s.get("brand") or pogodi_brand(naziv),
                "dobavljac": p.dobavljac or "?", "dob": dk(p.dobavljac, p.dobavljac_sifra),
                "datum": d.isoformat() if d else None, "cijena": round(cij, 4),
                "kolicina": _broj(s.get("kolicina")) or 1, "jedinica": s.get("jedinica") or "kom",
                "rabat": _broj(s.get("rabat")), "gb": gbs,
                "nalozi": [{"id": n, "broj": brojevi.get(n)} for n in nalozi],
                "primka_id": p.id, "idx": idx, "broj_otpremnice": p.broj_otpremnice,
            })
    for c in db.query(CjenikStavka).all():
        d = c.vrijedi_od or (c.uvezeno.date() if c.uvezeno else None)
        out.append({
            "izvor": "cjenik", "kljucevi": ["K:" + c.kat], "kat": c.kat_izvorni or c.kat,
            "naziv": c.naziv or c.kat_izvorni or c.kat, "brand": c.brand or pogodi_brand(c.naziv),
            "dobavljac": c.dobavljac, "dob": dk(c.dobavljac, c.dobavljac_sifra),
            "datum": d.isoformat() if d else None, "cijena": round(c.neto, 4), "cjenik_cijena": c.cijena,
            "kolicina": None, "jedinica": c.jmj or "kom", "rabat": c.rabat, "gb": [], "nalozi": [],
            "uvoz_id": c.uvoz_id, "izvor_datoteka": c.izvor,
        })
    return out


def _grupiraj(db: Session, svi: list[dict]) -> dict[str, list[dict]]:
    u = _Unija()
    for z in svi:
        k0 = z["kljucevi"][0]
        u.nadji(k0)
        for k in z["kljucevi"][1:]:
            u.spoji(k0, k)
    for a, b in db.query(ZamjenskiBroj.kljuc_a, ZamjenskiBroj.kljuc_b).all():
        u.spoji(a, b)
    grupe: dict[str, list[dict]] = defaultdict(list)
    for z in svi:
        grupe[u.nadji(z["kljucevi"][0])].append(z)
    return grupe


def _posto(a: float, b: float) -> float | None:
    return round((a - b) / b * 100, 1) if b else None


def sazetak_dijela(kljuc: str, zz: list[dict]) -> dict:
    kupnje = sorted([z for z in zz if z["izvor"] == "primka"], key=lambda z: (z["datum"] or "", z.get("primka_id") or 0))
    # po dobavljaču: zadnja kupovna, najniža, broj kupnji, cjenik; „tekuća" = najnovija od toga
    po_dob: dict[str, dict] = {}
    for z in sorted(zz, key=lambda z: (z["datum"] or "", 0 if z["izvor"] == "cjenik" else 1)):
        d = po_dob.setdefault(z["dob"], {"dobavljac": z["dobavljac"], "kljuc": z["dob"], "ciak": je_ciak(z["dobavljac"]),
                                         "zadnja": None, "zadnji_datum": None, "najniza": None, "kupnji": 0,
                                         "kolicina": 0.0, "iznos": 0.0, "cjenik": None, "cjenik_datum": None,
                                         "tekuca": None, "tekuca_izvor": None})
        d["dobavljac"] = z["dobavljac"]
        if z["izvor"] == "primka":
            d["zadnja"], d["zadnji_datum"] = z["cijena"], z["datum"]
            d["najniza"] = z["cijena"] if d["najniza"] is None else min(d["najniza"], z["cijena"])
            d["kupnji"] += 1
            d["kolicina"] += z["kolicina"] or 0
            d["iznos"] = round(d["iznos"] + z["cijena"] * (z["kolicina"] or 0), 2)
        else:
            d["cjenik"], d["cjenik_datum"] = z["cijena"], z["datum"]
        d["tekuca"], d["tekuca_izvor"] = z["cijena"], z["izvor"]   # zadnji po datumu pobjeđuje
    dob = sorted(po_dob.values(), key=lambda d: (d["tekuca"] is None, d["tekuca"] or 0))
    s_cijenom = [d for d in dob if d["tekuca"] is not None]
    najj = s_cijenom[0] if s_cijenom else None
    kol = sum(z["kolicina"] or 0 for z in kupnje)
    prosjek = round(sum(z["cijena"] * (z["kolicina"] or 0) for z in kupnje) / kol, 2) if kol else None
    trend = _posto(kupnje[-1]["cijena"], kupnje[0]["cijena"]) if len(kupnje) >= 2 else None
    ciak = next((d for d in s_cijenom if d["ciak"]), None)
    ostali = [d for d in s_cijenom if not d["ciak"]]
    ciak_razlika = None
    if ciak and ostali:
        najb = min(ostali, key=lambda d: d["tekuca"])
        ciak_razlika = {"posto": _posto(ciak["tekuca"], najb["tekuca"]), "ciak": ciak["tekuca"],
                        "drugi": najb["tekuca"], "drugi_dobavljac": najb["dobavljac"]}
    zadnji = (kupnje or sorted(zz, key=lambda z: z["datum"] or ""))[-1]
    kat = next((z["kat"] for z in reversed(kupnje) if z["kat"]), None) or next((z["kat"] for z in zz if z["kat"]), None)
    gbs: list[str] = []
    for z in kupnje:
        for g in z["gb"]:
            if g not in gbs:
                gbs.append(g)
    return {
        "kljuc": kljuc, "kat": kat, "naziv": zadnji["naziv"],
        "nazivi": sorted({z["naziv"] for z in zz if z["naziv"]})[:6],
        "kat_brojevi": sorted({z["kat"] for z in zz if z["kat"]})[:8],
        "brand": next((z["brand"] for z in reversed(zz) if z["brand"]), None),
        "kupnji": len(kupnje), "kolicina": round(kol, 3),
        "iznos": round(sum(z["cijena"] * (z["kolicina"] or 0) for z in kupnje), 2),
        "zadnja": kupnje[-1]["cijena"] if kupnje else None,
        "zadnji_datum": kupnje[-1]["datum"] if kupnje else zadnji["datum"],
        "najniza": najj["tekuca"] if najj else None, "najniza_dobavljac": najj["dobavljac"] if najj else None,
        "najniza_kupljena": min((z["cijena"] for z in kupnje), default=None),
        "prosjek": prosjek, "trend": trend, "dobavljaca": len(s_cijenom),
        "dobavljaci": dob, "ciak": ciak_razlika, "gb": gbs[:20],
        "iz_cjenika": any(z["izvor"] == "cjenik" for z in zz),
    }


def _odgovara(sz: dict, zz: list[dict], q: str) -> bool:
    if not q:
        return True
    qu, qk = q.strip().upper(), norm_kat(q)
    if len(qk) >= 3 and any(qk in norm_kat(z["kat"]) for z in zz if z["kat"]):
        return True
    if any(qu in str(z["naziv"] or "").upper() for z in zz):
        return True
    if any(qu == g for g in sz["gb"]):
        return True
    return any(qu in str(z.get("brand") or "").upper() for z in zz)


def dijelovi(db: Session, q: str = "", samo_kupljeno: bool = True, dobavljac: str = "") -> list[dict]:
    grupe = _grupiraj(db, zapisi(db))
    out = []
    for k, zz in grupe.items():
        if samo_kupljeno and not q and not any(z["izvor"] == "primka" for z in zz):
            continue   # dio samo iz cjenika (nikad kupljen) — vidi se tek pretragom
        sz = sazetak_dijela(k, zz)
        if not _odgovara(sz, zz, q):
            continue
        if dobavljac and not any(d["kljuc"] == dobavljac for d in sz["dobavljaci"]):
            continue
        out.append(sz)
    def redoslijed(s):   # prvo gdje je Ciak skuplji (najveća razlika), pa najčešće kupovani
        c = s["ciak"]["posto"] if s["ciak"] and (s["ciak"]["posto"] or 0) > 0 else None
        return (c is None, -(c or 0), -s["kupnji"], -s["iznos"])
    out.sort(key=redoslijed)
    return out[:500] if q else out


def dio(db: Session, kljuc: str) -> dict | None:
    grupe = _grupiraj(db, zapisi(db))
    zz = grupe.get(kljuc)
    if zz is None:   # možda je dan član grupe, a ne predstavnik
        for k, g in grupe.items():
            if any(kljuc in z["kljucevi"] for z in g):
                kljuc, zz = k, g
                break
    if zz is None:
        return None
    sz = sazetak_dijela(kljuc, zz)
    sz["povijest"] = sorted([dict(z) for z in zz],
                            key=lambda z: (z["datum"] or "", z.get("primka_id") or 0), reverse=True)
    sz["clanovi"] = sorted({k for z in zz for k in z["kljucevi"]})
    return sz


def dobavljaci(db: Session) -> list[dict]:
    grupe = _grupiraj(db, zapisi(db))
    agg: dict[str, dict] = {}
    for k, zz in grupe.items():
        sz = sazetak_dijela(k, zz)
        usporedivo = sz["dobavljaca"] >= 2
        for d in sz["dobavljaci"]:
            a = agg.setdefault(d["kljuc"], {"kljuc": d["kljuc"], "dobavljac": d["dobavljac"], "ciak": d["ciak"],
                                            "ukupno": 0.0, "stavki": 0, "dijelova": 0, "usporedivih": 0,
                                            "najjeftiniji": 0, "skuplji_posto_zbroj": 0.0, "cjenik_stavki": 0,
                                            "zadnja_kupnja": None})
            a["dobavljac"] = d["dobavljac"]
            a["ukupno"] = round(a["ukupno"] + d["iznos"], 2)
            a["stavki"] += d["kupnji"]
            a["dijelova"] += 1 if d["kupnji"] else 0
            a["cjenik_stavki"] += 1 if d["cjenik"] is not None else 0
            if d["zadnji_datum"] and (not a["zadnja_kupnja"] or d["zadnji_datum"] > a["zadnja_kupnja"]):
                a["zadnja_kupnja"] = d["zadnji_datum"]
            if usporedivo and d["tekuca"] is not None:
                a["usporedivih"] += 1
                if sz["najniza"] is not None and d["tekuca"] <= sz["najniza"] + 1e-9:
                    a["najjeftiniji"] += 1
                elif sz["najniza"]:
                    a["skuplji_posto_zbroj"] += (d["tekuca"] - sz["najniza"]) / sz["najniza"] * 100
    out = []
    for a in agg.values():
        skuplji = a["usporedivih"] - a["najjeftiniji"]
        a["prosjecno_skuplji"] = round(a.pop("skuplji_posto_zbroj") / skuplji, 1) if skuplji else None
        out.append(a)
    return sorted(out, key=lambda a: -a["ukupno"])


def spoji(db: Session, a: str, b: str, korisnik_id: int | None = None) -> None:
    if a == b:
        return
    db.add(ZamjenskiBroj(kljuc_a=a, kljuc_b=b, kreirao_id=korisnik_id))
    db.commit()


def razdvoji(db: Session, kljuc: str) -> int:
    """Makni sve ručne veze u kojima je ključ (dio se vraća u svoju grupu)."""
    q = db.query(ZamjenskiBroj).filter((ZamjenskiBroj.kljuc_a == kljuc) | (ZamjenskiBroj.kljuc_b == kljuc))
    n = q.count()
    q.delete(synchronize_session=False)
    db.commit()
    return n


# --- Uvoz cjenika -------------------------------------------------------------
def parse_broj(v) -> float | None:
    """„12.345,67 €" / „12,5" / „1,234.50" / 12.5 → float."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = re.sub(r"[^0-9,.\-]", "", str(v))
    if not t or t in "-.,":
        return None
    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")   # 12.345,67
        else:
            t = t.replace(",", "")                       # 12,345.67
    elif "," in t:
        t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def _bez_kvacica(s: str) -> str:
    return (str(s or "").lower().replace("č", "c").replace("ć", "c").replace("ž", "z")
            .replace("š", "s").replace("đ", "d").strip())


def _uloga_stupca(h: str) -> str | None:
    h = _bez_kvacica(h)
    if not h:
        return None
    if "pdv" in h and not any(x in h for x in ("bez pdv", "bez-pdv", "bezpdv")):
        return "s_pdv"
    if "mpc" in h:
        return "s_pdv"
    if any(x in h for x in ("rabat", "popust", "discount")):
        return "rabat"
    if any(x in h for x in ("neto", "net price", "nakon rabat", "s rabat", "sa rabat", "netto")):
        return "neto"
    if any(x in h for x in ("cijena", "vpc", "price", "preis")):
        return "cijena"
    if any(x in h for x in ("katal", "kat. br", "kat br", "oem", "part n", "part no", "teilenummer", "broj dijela")):
        return "kat"
    if any(x in h for x in ("brand", "proizv", "marka", "manufact", "hersteller")):
        return "brand"
    if h in ("jm", "jmj", "mj", "j.m.", "unit", "jed.", "jedinica", "jed. mj."):
        return "jmj"
    if any(x in h for x in ("naziv", "opis", "descr", "bezeichnung", "proizvod", "name")):
        return "naziv"
    if any(x in h for x in ("sifra", "šifra", "code", "kod", "artikl br", "broj artikla", "article")):
        return "sifra"
    if h == "artikl":
        return "naziv"
    return None


def parse_tablicu(redovi: list[list]) -> tuple[list[dict], int]:
    """Redovi tablice (Excel/CSV) → stavke cjenika. Zaglavlje se traži u prvih 25 redova.
    Vraća (stavke, preskočeno)."""
    zaglavlje, uloge = None, {}
    for i, red in enumerate(redovi[:25]):
        u: dict[str, int] = {}
        for j, c in enumerate(red):
            r = _uloga_stupca(c) if isinstance(c, str) else None
            if r and r not in u:
                u[r] = j
        if ("kat" in u or "sifra" in u or "naziv" in u) and ({"cijena", "neto"} & set(u)):
            zaglavlje, uloge = i, u
            break
    if zaglavlje is None:
        return [], len(redovi)
    kat_stupac = uloge.get("kat", uloge.get("sifra"))
    out, presk = [], 0
    for red in redovi[zaglavlje + 1:]:
        def pol(r):
            j = uloge.get(r)
            return red[j] if j is not None and j < len(red) else None
        naziv = str(pol("naziv") or "").strip() or None
        kat_izv = str(red[kat_stupac]).strip() if kat_stupac is not None and kat_stupac < len(red) and red[kat_stupac] not in (None, "") else None
        if isinstance(kat_izv, str) and kat_izv.endswith(".0") and kat_izv[:-2].isdigit():
            kat_izv = kat_izv[:-2]   # Excel broj 123456.0
        if not kat_izv and naziv:
            naziv, kat_izv = kat_iz_naziva(naziv)
        cijena, neto, rabat = parse_broj(pol("cijena")), parse_broj(pol("neto")), parse_broj(pol("rabat"))
        if rabat is not None and 0 < rabat < 1:
            rabat = round(rabat * 100, 4)   # 0,25 → 25 %
        if neto is None and cijena is not None:
            neto = round(cijena * (1 - (rabat or 0) / 100), 4)
        k = norm_kat(kat_izv)
        if not k or not neto or neto <= 0:
            presk += 1
            continue
        out.append({"kat": k, "kat_izvorni": kat_izv, "naziv": naziv,
                    "brand": (str(pol("brand")).strip() if pol("brand") else None) or pogodi_brand(naziv),
                    "cijena": cijena, "rabat": rabat, "neto": neto,
                    "jmj": (str(pol("jmj")).strip() or None) if pol("jmj") else None})
    return out, presk


def redovi_iz_datoteke(ime: str, data: bytes) -> list[list]:
    ime = (ime or "").lower()
    if ime.endswith((".xlsx", ".xlsm")):
        from io import BytesIO

        from openpyxl import load_workbook
        wb = load_workbook(BytesIO(data), read_only=True, data_only=True)
        najbolji: list[list] = []
        for ws in wb.worksheets:   # list s najviše prepoznatih stavki
            redovi = [list(r) for r in ws.iter_rows(values_only=True)]
            if len(parse_tablicu(redovi)[0]) > len(parse_tablicu(najbolji)[0]):
                najbolji = redovi
        return najbolji
    if ime.endswith((".csv", ".txt")):
        import csv
        from io import StringIO
        for kod in ("utf-8-sig", "cp1250", "latin-1"):
            try:
                tekst = data.decode(kod)
                break
            except UnicodeDecodeError:
                continue
        prvi = tekst.splitlines()[0] if tekst else ""
        delim = max((";", ",", "\t"), key=prvi.count)
        return [list(r) for r in csv.reader(StringIO(tekst), delimiter=delim)]
    raise ValueError("Podržani su Excel (.xlsx), CSV i PDF/slika.")


def spremi_cjenik(db: Session, stavke: list[dict], dobavljac: str, dobavljac_sifra: int | None,
                  izvor: str | None, vrijedi_od: date | None, korisnik_id: int | None) -> str:
    import uuid
    uvoz_id = uuid.uuid4().hex[:16]
    for s in stavke:
        db.add(CjenikStavka(uvoz_id=uvoz_id, dobavljac=dobavljac, dobavljac_sifra=dobavljac_sifra,
                            kat=s["kat"][:100], kat_izvorni=(s.get("kat_izvorni") or "")[:100] or None,
                            naziv=(s.get("naziv") or "")[:300] or None, brand=(s.get("brand") or "")[:100] or None,
                            cijena=s.get("cijena"), rabat=s.get("rabat"), neto=s["neto"],
                            jmj=(s.get("jmj") or "")[:20] or None, vrijedi_od=vrijedi_od,
                            izvor=(izvor or "")[:300] or None, uvezao_id=korisnik_id))
    db.commit()
    return uvoz_id


def cjenici(db: Session) -> list[dict]:
    from sqlalchemy import func
    redovi = (db.query(CjenikStavka.uvoz_id, CjenikStavka.dobavljac, CjenikStavka.izvor,
                       func.min(CjenikStavka.vrijedi_od), func.min(CjenikStavka.uvezeno), func.count(CjenikStavka.id))
              .group_by(CjenikStavka.uvoz_id, CjenikStavka.dobavljac, CjenikStavka.izvor).all())
    return sorted([{"uvoz_id": u, "dobavljac": d, "izvor": i, "vrijedi_od": v.isoformat() if v else None,
                    "uvezeno": t.isoformat() if t else None, "stavki": n} for u, d, i, v, t, n in redovi],
                  key=lambda x: x["uvezeno"] or "", reverse=True)
