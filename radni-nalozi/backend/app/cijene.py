"""Povijest cijena dijelova (Nabava → Cijene dijelova, 08.12.2026.).

Izvori:
  - primke (stavke otpremnica) — stvarne nabavne cijene po dobavljaču i datumu,
  - uvezeni cjenici dobavljača (`CjenikStavka`) — npr. ugovorni cjenik Ciaka.

Primke korisnika iz `BEZ_PRIMKI_KORISNIKA` NE ulaze u usporedbu (Toni 16.12.2026.) — vidi `zapisi`.

Isti dio se prepoznaje po NORMALIZIRANOM kataloškom broju (bez razmaka, crtica i točaka,
velika slova), po Apross šifri artikla i po ručno spojenim zamjenskim brojevima
(`ZamjenskiBroj`). Cijene su jedinične, bez PDV-a, u EUR.
"""
from __future__ import annotations

import os
import re
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy.orm import Session

from .models import (ArtiklCijena, CjenikStavka, Izdatnica, Korisnik, NabavaStavka, Nalog, NarudzbaDio, Primka,
                     ZamjenskiBroj)

# Čije primke NE ulaze u usporedbu cijena kod dobavljača (Toni 16.12.2026.: „Laurine primke ne
# uzimati u obzir"). Korisnička imena odvojena zarezom; primke ostaju u skladištu, Aprossu i
# zadnjoj nabavnoj cijeni — izostavljaju se samo iz usporedbe dobavljača i prijedloga za upit.
BEZ_PRIMKI_KORISNIKA = tuple(x.strip().lower() for x in os.environ.get(
    "CIJENE_BEZ_PRIMKI_KORISNIKA", "kraljicek.laura").split(",") if x.strip())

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


def _izostavljeni_korisnici(db: Session) -> set[int]:
    if not BEZ_PRIMKI_KORISNIKA:
        return set()
    return {i for i, ime in db.query(Korisnik.id, Korisnik.korisnicko_ime).all()
            if str(ime or "").strip().lower() in BEZ_PRIMKI_KORISNIKA}


def _ime_kljuc(s) -> frozenset:
    """„Laura Kraljiček" / „Kraljiček Laura" / „kraljicek.laura" → isti ključ (riječi bez kvačica)."""
    return frozenset(x for x in re.split(r"[^a-z0-9]+", _bez_kvacica(s)) if x)


def _izostavljena_imena(db: Session) -> set[frozenset]:
    """Osobe čije se primke ne uzimaju u usporedbu — za uvezenu povijest (stupac „Korisnik obradio")."""
    if not BEZ_PRIMKI_KORISNIKA:
        return set()
    out = {_ime_kljuc(k) for k in BEZ_PRIMKI_KORISNIKA}
    for ime, kor in db.query(Korisnik.ime, Korisnik.korisnicko_ime).all():
        if str(kor or "").strip().lower() in BEZ_PRIMKI_KORISNIKA and ime:
            out.add(_ime_kljuc(ime))
    return {k for k in out if k}


def zadnji_dobavljaci(db: Session) -> dict[int, dict]:
    """{šifra artikla: {dobavljac, dobavljac_sifra, datum}} — kod koga je artikl ZADNJI put kupljen po
    uvezenoj povijesti nabave; bez primki izostavljenih osoba (isto pravilo kao usporedba cijena)."""
    bez = _izostavljena_imena(db)
    out: dict[int, tuple] = {}
    for sif, dob, dsif, dat, obr in db.query(NabavaStavka.artikl_sifra, NabavaStavka.dobavljac, NabavaStavka.dobavljac_sifra,
                                             NabavaStavka.datum, NabavaStavka.obradio).filter(
            NabavaStavka.artikl_sifra.isnot(None)).all():
        if not dob or (obr and _ime_kljuc(obr) in bez):
            continue
        k = dat or date.min
        if sif not in out or k > out[sif][0]:
            out[sif] = (k, dob, dsif)
    return {s: {"dobavljac": d, "dobavljac_sifra": ds, "datum": k.isoformat() if k != date.min else None}
            for s, (k, d, ds) in out.items()}


def zapisi(db: Session) -> list[dict]:
    """Svi zapisi cijena (primke + cjenici), svaki s ključevima dijela za spajanje.
    Primke korisnika iz `BEZ_PRIMKI_KORISNIKA` se izostavljaju — i ista kupnja iz uvezene
    povijesti nabave (inače bi se vratila na stražnja vrata)."""
    out: list[dict] = []
    bez = _izostavljeni_korisnici(db)
    bez_imena = _izostavljena_imena(db)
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
                "izostavi": p.kreirao_id in bez,
            })
    # Uvezena povijest nabave (Apross) — preskoči retke koji su ista kupnja kao primka u RN-u
    # (isti artikl, dobavljač, ±10 dana, ista vrijednost), da se ne broje dvaput.
    primke_po_sifri: dict[tuple[str, str], list[tuple]] = defaultdict(list)
    for z in out:
        for kk in z["kljucevi"]:
            if kk.startswith("S:") and z["datum"]:
                primke_po_sifri[(kk, z["dob"])].append((date.fromisoformat(z["datum"]), z["cijena"] * (z["kolicina"] or 1)))
    nabava = db.query(NabavaStavka).all()
    # Stari izvoz bez količine zna imati JEDAN redak za više stavki istog dana; kad za isti artikl,
    # dobavljača i dan postoje točni retci (novi izvoz s količinom), procjena se ne broji uz njih.
    tocni = {(n.artikl_sifra, dk(n.dobavljac, n.dobavljac_sifra), n.datum)
             for n in nabava if not n.procjena and n.artikl_sifra}
    for n in nabava:
        if n.obradio and _ime_kljuc(n.obradio) in bez_imena:
            continue   # primku je u Aprossu obradila izostavljena osoba (Toni 16.12.2026.)
        if n.procjena and n.artikl_sifra and (n.artikl_sifra, dk(n.dobavljac, n.dobavljac_sifra), n.datum) in tocni:
            continue
        kljucevi = []
        if n.artikl_sifra:
            kljucevi.append(f"S:{n.artikl_sifra}")
        if n.kat:
            kljucevi.append("K:" + n.kat)
        if not kljucevi:
            kljucevi.append("N:" + _norm_naziv(n.naziv or ""))
        dob = dk(n.dobavljac, n.dobavljac_sifra)
        if n.artikl_sifra and n.datum and any(
                abs((d - n.datum).days) <= 10 and abs(v - n.vrijednost) <= max(0.05, 0.02 * n.vrijednost)
                for d, v in primke_po_sifri.get((f"S:{n.artikl_sifra}", dob), [])):
            continue
        out.append({
            "izvor": "nabava", "kljucevi": kljucevi, "kat": n.kat, "naziv": n.naziv or "?",
            "brand": pogodi_brand(n.naziv), "dobavljac": n.dobavljac, "dob": dob,
            "datum": n.datum.isoformat() if n.datum else None, "cijena": round(n.cijena, 4),
            "kolicina": n.kolicina, "vrijednost": n.vrijednost, "procjena": bool(n.procjena),
            "jedinica": "kom", "rabat": None, "gb": [], "nalozi": [], "sifra": n.artikl_sifra,
            "uvoz_id": n.uvoz_id, "izvor_datoteka": n.izvor,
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
    # izostavljene primke su gore poslužile samo da se ista kupnja ne vrati iz povijesti nabave
    return [z for z in out if not z.pop("izostavi", False)]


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


KUPNJE = ("primka", "nabava")   # stvarne kupnje (RN primke + uvezena povijest nabave)


def _iznos(z: dict) -> float:
    """Vrijednost kupnje: iz izvoza točna NV retka, inače cijena × količina."""
    if z.get("vrijednost") is not None:
        return z["vrijednost"]
    return z["cijena"] * (z["kolicina"] or 0)


def _posto(a: float, b: float) -> float | None:
    return round((a - b) / b * 100, 1) if b else None


def sazetak_dijela(kljuc: str, zz: list[dict]) -> dict:
    kupnje = sorted([z for z in zz if z["izvor"] in KUPNJE], key=lambda z: (z["datum"] or "", z.get("primka_id") or 0))
    # po dobavljaču: zadnja kupovna, najniža, broj kupnji, cjenik; „tekuća" = najnovija od toga
    po_dob: dict[str, dict] = {}
    for z in sorted(zz, key=lambda z: (z["datum"] or "", 0 if z["izvor"] == "cjenik" else 1)):
        d = po_dob.setdefault(z["dob"], {"dobavljac": z["dobavljac"], "kljuc": z["dob"], "ciak": je_ciak(z["dobavljac"]),
                                         "zadnja": None, "zadnji_datum": None, "najniza": None, "kupnji": 0,
                                         "kolicina": 0.0, "iznos": 0.0, "cjenik": None, "cjenik_datum": None,
                                         "tekuca": None, "tekuca_izvor": None, "procjena": False})
        d["dobavljac"] = z["dobavljac"]
        if z["izvor"] in KUPNJE:
            d["zadnja"], d["zadnji_datum"] = z["cijena"], z["datum"]
            d["najniza"] = z["cijena"] if d["najniza"] is None else min(d["najniza"], z["cijena"])
            d["kupnji"] += 1
            d["kolicina"] += z["kolicina"] or 0
            d["iznos"] = round(d["iznos"] + _iznos(z), 2)
        else:
            d["cjenik"], d["cjenik_datum"] = z["cijena"], z["datum"]
        d["tekuca"], d["tekuca_izvor"] = z["cijena"], z["izvor"]   # zadnji po datumu pobjeđuje
        d["procjena"] = bool(z.get("procjena"))
        if not z.get("procjena"):   # pouzdana cijena (primka, cjenik, izvoz s količinom)
            d["pouzdana"] = z["cijena"]
    dob = sorted(po_dob.values(), key=lambda d: (d["tekuca"] is None, d["tekuca"] or 0))
    s_cijenom = [d for d in dob if d["tekuca"] is not None]
    najj = s_cijenom[0] if s_cijenom else None
    kol = sum(z["kolicina"] or 0 for z in kupnje)
    prosjek = round(sum(_iznos(z) for z in kupnje) / kol, 2) if kol else None
    # Ciljna cijena za pregovaranje: najniža jedinična cijena kod BILO KOJEG dobavljača u zadnjih
    # 12 mjeseci — iz pouzdanih cijena; procijenjene samo ako drugih nema. Povjerljivo, samo za nas.
    granica = (date.today() - timedelta(days=365)).isoformat()
    nedavno = [z for z in zz if (z["datum"] or "") >= granica] or zz
    pouzdano = [z for z in nedavno if not z.get("procjena")]
    cilj_z = min(pouzdano or nedavno, key=lambda z: z["cijena"]) if nedavno else None
    trend = _posto(kupnje[-1]["cijena"], kupnje[0]["cijena"]) if len(kupnje) >= 2 else None
    # Ciak naspram najboljeg drugog: pouzdane cijene; inače procjena (bez količine u izvozu)
    # samo kad su cijene istog reda veličine (≤ 3×) — inače su to vjerojatno različita pakiranja.
    ciak_razlika = None
    ciak = next((d for d in s_cijenom if d["ciak"]), None)
    if ciak:
        ostali_p = [d for d in s_cijenom if not d["ciak"] and d.get("pouzdana") is not None]
        if ciak.get("pouzdana") is not None and ostali_p:
            najb = min(ostali_p, key=lambda d: d["pouzdana"])
            ciak_razlika = {"posto": _posto(ciak["pouzdana"], najb["pouzdana"]), "ciak": ciak["pouzdana"],
                            "drugi": najb["pouzdana"], "drugi_dobavljac": najb["dobavljac"], "procjena": False}
        else:
            ostali = [d for d in s_cijenom if not d["ciak"]]
            if ostali:
                najb = min(ostali, key=lambda d: d["tekuca"])
                omjer = ciak["tekuca"] / najb["tekuca"] if najb["tekuca"] else 0
                if 1 / 3 <= omjer <= 3:
                    ciak_razlika = {"posto": _posto(ciak["tekuca"], najb["tekuca"]), "ciak": ciak["tekuca"],
                                    "drugi": najb["tekuca"], "drugi_dobavljac": najb["dobavljac"], "procjena": True}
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
        "iznos": round(sum(_iznos(z) for z in kupnje), 2),
        "ciljna": cilj_z["cijena"] if cilj_z else None,
        "ciljna_dobavljac": cilj_z["dobavljac"] if cilj_z else None,
        "ciljna_datum": cilj_z["datum"] if cilj_z else None,
        "ciljna_procjena": bool(cilj_z and cilj_z.get("procjena")),
        "procjena": any(z.get("procjena") for z in zz),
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
        if samo_kupljeno and not q and not any(z["izvor"] in KUPNJE for z in zz):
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
    if ime.endswith(".xls"):   # stari Excel (Apross izvoz)
        import xlrd
        wb = xlrd.open_workbook(file_contents=data)
        najbolji: list[list] = []
        for sh in wb.sheets():
            redovi = []
            for i in range(sh.nrows):
                red = []
                for c in sh.row(i):
                    if c.ctype == xlrd.XL_CELL_DATE:
                        red.append(xlrd.xldate.xldate_as_datetime(c.value, wb.datemode).date())
                    else:
                        red.append(c.value)
                redovi.append(red)
            if len(redovi) > len(najbolji):
                najbolji = redovi
        return najbolji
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


# --- Uvoz povijesti nabave (Apross „artikli po dobavljačima") --------------------------
_RE_SIFRA_KRAJ = re.compile(r"^(.*?)\s*\((\d+)\)\s*$")


def _datum_celije(v) -> date | None:
    if isinstance(v, date):
        return v.date() if hasattr(v, "date") else v   # xlsx daje datetime → samo datum
    if isinstance(v, (int, float)) and 20000 < v < 80000:   # Excel serijski datum
        return date(1899, 12, 30) + timedelta(days=int(v))
    if isinstance(v, str) and v.strip():
        for fmt in ("%d.%m.%Y", "%d.%m.%Y.", "%Y-%m-%d", "%d.%m.%y"):
            try:
                from datetime import datetime
                return datetime.strptime(v.strip(), fmt).date()
            except ValueError:
                continue
    return None


def zaglavlje_povijesti(redovi: list[list]) -> tuple[int, dict] | None:
    """Prepoznaj izvoz povijesti nabave: stupci Datum, Dobavljač, Artikl i vrijednost (NV/iznos)."""
    for i, red in enumerate(redovi[:25]):
        u: dict[str, int] = {}
        for j, c in enumerate(red):
            h = _bez_kvacica(c) if isinstance(c, str) else ""
            if not h or h.startswith(("mjesto", "broj dok", "skladi")):
                continue
            if "vrsta dok" in h:
                u.setdefault("vrsta", j)
            elif "obradio" in h:
                u.setdefault("obr", j)
            elif "sifra artikla" in h or h == "sifra":
                u.setdefault("sif", j)
            elif "katal" in h:
                u.setdefault("kat", j)
            elif h in ("jmj", "jm", "j.m."):
                u.setdefault("jmj", j)
            elif "datum" in h and "datum" not in u:
                u["datum"] = j
            elif ("dobavlja" in h or "partner" in h) and "dob" not in u:
                u["dob"] = j
            elif ("artikl" in h or "naziv" in h) and "art" not in u:
                u["art"] = j
            elif (h.startswith("nv") or "vrijednost" in h or "iznos" in h or "nabavna" in h) and "nv" not in u:
                u["nv"] = j
            elif h.startswith("kol") and "kol" not in u:
                u["kol"] = j
            elif "cijena" in h and "cij" not in u:
                u["cij"] = j
        if {"datum", "dob", "art"} <= set(u) and ({"nv", "cij"} & set(u)):
            return i, u
    return None


def _procijeni_jedinicnu(vrijednosti: list[float]) -> float:
    """Bez količine: jedinična cijena = najveći iznos kojem su sve vrijednosti višekratnik
    (npr. 32,10 / 96,30 / 160,50 → 32,10). Ne uspije li, najmanja vrijednost."""
    m = min(vrijednosti)
    for k in range(1, 13):
        u = m / k
        if u < 0.01:
            break
        if all(abs(x - round(x / u) * u) <= max(0.011, 0.004 * x) and round(x / u) <= 500 for x in vrijednosti):
            return u
    return m


def parse_povijest(redovi: list[list], preskoci: tuple[str, ...] = ()) -> tuple[list[dict], int]:
    z = zaglavlje_povijesti(redovi)
    if not z:
        return [], len(redovi)
    hi, u = z
    sirovi, presk = [], 0
    for red in redovi[hi + 1:]:
        def pol(k):
            j = u.get(k)
            return red[j] if j is not None and j < len(red) else None
        d = _datum_celije(pol("datum"))
        if "otkup" in _bez_kvacica(pol("vrsta") or ""):   # otkup trupaca nije nabava dijelova
            presk += 1
            continue
        dob_txt, art_txt = str(pol("dob") or "").strip(), str(pol("art") or "").strip()
        nv, kol, cij = parse_broj(pol("nv")), parse_broj(pol("kol")), parse_broj(pol("cij"))
        if not d or not dob_txt or not art_txt or any(p.upper() in (art_txt + " " + dob_txt).upper() for p in preskoci):
            presk += 1
            continue
        if nv is None and cij is not None and kol:
            nv = round(cij * kol, 2)
        if not nv or nv <= 0:   # povrat / storno / nula
            presk += 1
            continue
        md = _RE_SIFRA_KRAJ.match(dob_txt)
        sif = parse_broj(pol("sif")) if "sif" in u else None
        if sif:   # šifra je u svom stupcu → naziv ostaje cijeli (zagrada na kraju nije šifra)
            ma, naziv, artikl_sifra = None, art_txt, int(sif)
        else:
            ma = _RE_SIFRA_KRAJ.match(art_txt)
            naziv, artikl_sifra = (ma.group(1).strip() if ma else art_txt), (int(ma.group(2)) if ma else None)
        kat = str(pol("kat") or "").strip() or kat_iz_naziva(naziv)[1]
        sirovi.append({"datum": d, "dobavljac": md.group(1).strip() if md else dob_txt,
                       "dobavljac_sifra": int(md.group(2)) if md else None,
                       "artikl_sifra": artikl_sifra, "naziv": naziv[:300],
                       "obradio": (str(pol("obr") or "").strip()[:120] or None),
                       "jmj": (str(pol("jmj") or "").strip().lower()[:20] or None),
                       "kat": norm_kat(kat) if kat else None, "vrijednost": round(nv, 2),
                       "kolicina": kol if kol and kol > 0 else None,
                       "cijena": cij if cij and cij > 0 else None})
    # jedinična cijena: iz stupca, iz NV ÷ količina, ili PROCJENA po artiklu i dobavljaču
    grupe: dict[tuple, list[dict]] = defaultdict(list)
    for s in sirovi:
        if s["cijena"] is None and s["kolicina"]:
            s["cijena"] = round(s["vrijednost"] / s["kolicina"], 4)
        if s["cijena"] is None:
            grupe[(s["artikl_sifra"] or s["naziv"], s["dobavljac"])].append(s)
        s["procjena"] = s["cijena"] is None
    for zz in grupe.values():
        jed = _procijeni_jedinicnu([s["vrijednost"] for s in zz])
        for s in zz:
            k = max(1, round(s["vrijednost"] / jed))
            s["kolicina"], s["cijena"] = float(k), round(s["vrijednost"] / k, 4)
    return sirovi, presk


def spoji_povijest(db: Session, stavke: list[dict], izvor: str | None, korisnik_id: int | None) -> dict:
    """Uvoz povijesti nabave koji SPAJA s već uvezenim (Toni 17.12.2026.: samo dodaj novo i dopuni
    prazno, ništa ne gazi i ne briši). Ista kupnja = isti artikl, dobavljač, datum i vrijednost retka:
      - postoji s procijenjenom cijenom, a novi izvoz ima količinu → upiše se točna količina i cijena;
      - prazan kataloški broj / tko je obradio / šifra artikla → dopuni se;
      - ne postoji → doda se kao nova kupnja.
    Artikl koji nema nikakvu nabavnu cijenu (`ArtiklCijena`) dobije cijenu zadnje kupnje; postojeće
    cijene se ne diraju. Vraća {uvoz_id, novo, dopunjeno, isto, cijena_novih}."""
    import uuid

    def kljuc(sifra, naziv, dat, dob, dob_sifra, vrijednost):
        return (sifra or "N:" + _norm_naziv(naziv or ""), dat, dob_kljuc(dob, dob_sifra), round((vrijednost or 0) * 100))

    postoji: dict[tuple, list[NabavaStavka]] = defaultdict(list)
    for e in db.query(NabavaStavka).all():
        postoji[kljuc(e.artikl_sifra, e.naziv, e.datum, e.dobavljac, e.dobavljac_sifra, e.vrijednost)].append(e)
    uvoz_id = uuid.uuid4().hex[:16]
    novi, dopunjeno, isto = [], 0, 0
    for s in stavke:
        k = kljuc(s.get("artikl_sifra"), s.get("naziv"), s["datum"], s["dobavljac"], s.get("dobavljac_sifra"), s["vrijednost"])
        e = None
        for pomak in (0, -1, 1):   # zaokruživanje na cent
            lista = postoji.get(k[:3] + (k[3] + pomak,))
            if lista:
                e = lista.pop()
                break
        if e is None:
            novi.append(NabavaStavka(uvoz_id=uvoz_id, izvor=(izvor or "")[:300] or None, uvezao_id=korisnik_id,
                                     **{p: s.get(p) for p in ("datum", "dobavljac", "dobavljac_sifra", "artikl_sifra",
                                                               "naziv", "kat", "vrijednost", "kolicina", "cijena",
                                                               "procjena", "obradio")}))
            continue
        promjena = False
        if e.procjena and not s.get("procjena") and s.get("kolicina") and s.get("cijena"):
            e.kolicina, e.cijena, e.procjena, promjena = s["kolicina"], s["cijena"], False, True
        for polje in ("kat", "obradio", "artikl_sifra", "dobavljac_sifra"):
            if not getattr(e, polje) and s.get(polje):
                setattr(e, polje, s[polje])
                promjena = True
        dopunjeno += 1 if promjena else 0
        isto += 0 if promjena else 1
    if novi:
        db.bulk_save_objects(novi)
    # artikli bez ikakve nabavne cijene → cijena zadnje kupnje (postojeće cijene ostaju)
    zadnja: dict[int, dict] = {}
    for s in stavke:
        sif = s.get("artikl_sifra")
        if sif and not s.get("procjena") and (s.get("cijena") or 0) > 0 and (sif not in zadnja or s["datum"] >= zadnja[sif]["datum"]):
            zadnja[sif] = s
    ima = {x for (x,) in db.query(ArtiklCijena.sifra).all()}
    nove_cijene = [ArtiklCijena(sifra=sif, naziv=(s.get("naziv") or "")[:200] or None, jmj=s.get("jmj"), cijena=round(s["cijena"], 4))
                   for sif, s in zadnja.items() if sif not in ima]
    if nove_cijene:
        db.bulk_save_objects(nove_cijene)
    db.commit()
    return {"uvoz_id": uvoz_id if novi else None, "novo": len(novi), "dopunjeno": dopunjeno, "isto": isto,
            "cijena_novih": len(nove_cijene)}


def spremi_povijest(db: Session, stavke: list[dict], izvor: str | None, korisnik_id: int | None) -> str:
    return spoji_povijest(db, stavke, izvor, korisnik_id)["uvoz_id"]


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
    out = [{"uvoz_id": u, "vrsta": "cjenik", "dobavljac": d, "izvor": i, "vrijedi_od": v.isoformat() if v else None,
            "uvezeno": t.isoformat() if t else None, "stavki": n} for u, d, i, v, t, n in redovi]
    for u, i, od, do, t, n, nd in (db.query(NabavaStavka.uvoz_id, NabavaStavka.izvor, func.min(NabavaStavka.datum),
                                            func.max(NabavaStavka.datum), func.min(NabavaStavka.uvezeno),
                                            func.count(NabavaStavka.id), func.count(func.distinct(NabavaStavka.dobavljac)))
                                   .group_by(NabavaStavka.uvoz_id, NabavaStavka.izvor).all()):
        out.append({"uvoz_id": u, "vrsta": "povijest", "dobavljac": None, "dobavljaca": nd, "izvor": i,
                    "od": od.isoformat() if od else None, "do": do.isoformat() if do else None,
                    "uvezeno": t.isoformat() if t else None, "stavki": n})
    return sorted(out, key=lambda x: x["uvezeno"] or "", reverse=True)
