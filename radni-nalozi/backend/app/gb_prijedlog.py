"""Prijedlog GB (garažnog broja) za stavke primke (14.12.2026., automatika primki — etapa C).

Ručno se GB upisuje na ~36 % primki. Prijedlog se NIKAD ne primjenjuje sam — skladištar ga vidi kao
„💡 Predloženo: GB …" s razlogom i klikne „Primijeni". Izvori (redom pouzdanosti):
  1. tekst na otpremnici uz stavku/dokument („GB 174", „za kamion ZG 1234 AB") — registracija se
     pretvara u GB iz matičnog popisa (NIKAD obrnuto, i nikad pogađanje: samo točan pogodak);
  2. otvoreni radni nalozi koji ČEKAJU DIJELOVE (nalog „čeka dijelove" ili zadatak „Nemam dijelova"):
     kataloški broj ili ≥3 zajedničke riječi stavke i opisa — samo kad je jedan nalog jasno najbolji.
Narudžbe (treći izvor) već rješava /narudzbe/prijedlog-spajanja.
Vozilo = GB, nikad registracija: registracija služi samo kao ključ za traženje GB-a.
"""
import re

from sqlalchemy.orm import Session

from .models import Nalog, RegistarVozila, StatusNaloga, Zadatak

_GB_OZNAKA = re.compile(r"(?:\bG\.?\s?B\.?|\bgara[zž]\w*(?:\s+(?:br\.?|broj))?)\s*[:#.\-]?\s*(\d{1,4})\b", re.IGNORECASE)
_TABLICA = re.compile(r"\b([A-ZČĆŠŽĐ]{2})[\s\-]?(\d{3,4})[\s\-]?([A-ZČĆŠŽĐ]{1,2})\b", re.IGNORECASE)
_OPCE = {"komad", "kom", "set", "dio", "dijelovi", "nema", "treba", "zamjena", "zamijeniti", "popravak"}


def _gbk(gb) -> str:
    return re.sub(r"^0+(?=\d)", "", re.sub(r"\s+", "", str(gb or "").upper()))


def _reg(r) -> str:
    return re.sub(r"[^0-9A-ZČĆŠŽĐ]", "", str(r or "").upper())


def indeks_vozila(db: Session) -> tuple[dict[str, str], dict[str, str]]:
    """(ključ GB-a → GB, normalizirana registracija → GB) iz matičnog popisa vozila."""
    po_gb: dict[str, str] = {}
    po_reg: dict[str, str] = {}
    for v in db.query(RegistarVozila.gb, RegistarVozila.registracija).all():
        po_gb[_gbk(v.gb)] = v.gb
        if v.registracija and _reg(v.registracija):
            po_reg.setdefault(_reg(v.registracija), v.gb)
    return po_gb, po_reg


def gb_iz_teksta(tekst: str | None, po_gb: dict[str, str], po_reg: dict[str, str]) -> tuple[str, dict] | None:
    """Tekst s otpremnice → (GB, razlog-kod) ili None. Samo jednoznačan pogodak u matičnom popisu."""
    t = str(tekst or "")
    if not t.strip():
        return None
    nadjeni = {po_gb[_gbk(m)] for m in _GB_OZNAKA.findall(t) if _gbk(m) in po_gb}
    if len(nadjeni) == 1:
        gb = next(iter(nadjeni))
        return gb, {"kod": "otpremnica_gb"}
    if nadjeni:
        return None
    reg = {po_reg[_reg("".join(m))] for m in _TABLICA.findall(t) if _reg("".join(m)) in po_reg}
    if len(reg) == 1:
        gb = next(iter(reg))
        return gb, {"kod": "otpremnica_reg"}
    return None


def _rijeci(s: str | None) -> set[str]:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return {w for w in re.split(r"[^a-z0-9]+", t) if len(w) >= 4 and w not in _OPCE and not w.isdigit()}


def _norm(s) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", t)


def nalozi_koji_cekaju(db: Session) -> list[dict]:
    """Otvoreni nalozi koji čekaju dijelove: [{gb, broj, tekst}]."""
    out = []
    nalozi = db.query(Nalog).filter(Nalog.status.in_((StatusNaloga.otvoren, StatusNaloga.u_radu, StatusNaloga.ceka_dijelove))).all()
    for n in nalozi:
        dijelovi = [z.opis for op in n.operacije for z in op.zadaci
                    if isinstance(z, Zadatak) and not z.gotovo and z.razlog_prekida == "dijelovi"]
        tekstovi = list(dijelovi)
        if n.status == StatusNaloga.ceka_dijelove:
            tekstovi += [n.naslov or "", n.opis or ""]
            tekstovi += [z.opis for op in n.operacije for z in op.zadaci if not z.gotovo]
        if tekstovi and n.vozilo is not None:
            out.append({"gb": n.vozilo.gb, "broj": n.broj, "tekst": " ".join(x for x in tekstovi if x)})
    return out


def gb_iz_naloga(artikl: str, cekaju: list[dict]) -> tuple[str, dict] | None:
    """Stavka → (GB, razlog-kod) ako je JEDAN nalog koji čeka dijelove jasno najbolji pogodak."""
    from .routers.integracije import _kandidati_kat
    kat = [k for k in _kandidati_kat(artikl) if len(k) >= 5]
    rijeci = _rijeci(artikl)
    ocjene = []
    for n in cekaju:
        nt = _norm(n["tekst"])
        bod, razlog = 0, None
        if any(k.lower() in nt for k in kat):
            bod, razlog = 100, {"kod": "nalog_kat"}
        else:
            zajednicke = rijeci & _rijeci(n["tekst"])
            if len(zajednicke) >= 3:
                bod, razlog = 20 * len(zajednicke), {"kod": "nalog_opis", "rijeci": ", ".join(sorted(zajednicke)[:3])}
        if bod:
            ocjene.append((bod, n, razlog))
    if not ocjene:
        return None
    ocjene.sort(key=lambda x: -x[0])
    if len(ocjene) > 1 and ocjene[1][1]["gb"] != ocjene[0][1]["gb"] and ocjene[1][0] == ocjene[0][0]:
        return None   # dva jednako dobra vozila — ne pogađaj
    bod, n, razlog = ocjene[0]
    return n["gb"], {**razlog, "nalog": n["broj"]}


def prijedlozi_gb(db: Session, stavke: list[dict], tekst_dokumenta: str | None = None) -> list[dict]:
    """[{idx, gb, izvor, razlog:{kod,…}}] — samo za stavke za koje postoji prijedlog (razlog su KODOVI, ekran prevodi)."""
    po_gb, po_reg = indeks_vozila(db)
    cekaju = None
    out = []
    for i, s in enumerate(stavke):
        nadjen = gb_iz_teksta(s.get("vozilo"), po_gb, po_reg) or gb_iz_teksta(tekst_dokumenta, po_gb, po_reg)
        izvor = "otpremnica"
        if not nadjen:
            if cekaju is None:
                cekaju = nalozi_koji_cekaju(db)
            nadjen, izvor = gb_iz_naloga(str(s.get("artikl") or ""), cekaju), "nalog"
        if nadjen:
            out.append({"idx": i, "gb": nadjen[0], "izvor": izvor, "razlog": nadjen[1]})
    return out
