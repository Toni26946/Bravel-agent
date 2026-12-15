"""Na koje je vozilo / nalog dio vjerojatno otišao (dispečer „Toni odobrio" 15.12.2026.).

Za stavke primki koje stoje „na stanju u Aprossu" bez GB-a i bez naloga: uz svaku stavku nađi
naloge (vozila) na koje je dio najvjerojatnije ugrađen — isto razdoblje, vozilo u radioni kad je dio
stigao, vrsta dijela se uklapa u posao na nalogu, već upisan ugrađeni dio, neraspoređena narudžba.

Ništa se ne mijenja samo od sebe: prijedlog ide u „Za potvrdu" (✅ / ✏️ / „na polici je"), a
razduženje i izdatnica (→ Apross) nastaju tek kad skladištar potvrdi. Čista funkcija `kandidati()`
radi nad rječnicima (testira se bez baze); `ucitaj()` ih puni iz baze.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

# Vrsta dijela → regex po nazivu artikla / tekstu naloga (HR, EN, DE nazivi iz Aprossa).
KATEGORIJE: dict[str, re.Pattern] = {k: re.compile(v, re.I) for k, v in {
    "kocnice": r"kocn|brake|bremse|plocic|brzdov|bubanj|celjust|wabco|haldex|zracni jastuk",
    "gume": r"\bgum[ae]\b|tyre|tire|reifen|felg|naplat|ventil gume",
    "filteri": r"filt",
    "ulje": r"ulje|\boil\b|schmier|antifriz|adblue|mast\b|hladjevin|tekucin",
    "elektrika": r"akumul|batter|alternator|anlasser|starter|zarulj|svjetl|\bfar\b|lampa|\bled\b|kabel|osigur|"
                 r"senzor|sensor|kamera|camera|\becu\b|upravljac|releј|relej|prekidac|bluetooth|radio",
    "motor": r"turbo|\begr\b|brizga|injektor|injector|pumpa|pump|remen|belt|motor|hladnjak|cooler|radiator|termostat|"
             r"vodena|svjecic|kompresor",
    "ovjes": r"amortiz|opruga|mjeh|balon|stabilizator|ovjes|federung|luftfeder|ressort|rucica",
    "mjenjac": r"spojk|kvacil|clutch|kupplung|mjenjac|getriebe|retarder|kardan|diferencijal",
    "kabina": r"vrata|branik|staklo|retrovizor|spiegel|brisac|wischer|haub|maska|blatobran|stepenic|sjedal|sjediste",
    "hidraulika": r"hidraul|cilindar|crijevo|schlauch|\bhose\b|crane|dizal|krak|ventil",
}.items()}

_STOP = {"original", "komad", "komada", "dijelovi", "dio", "novi", "stari", "sa", "set", "kompl", "komplet",
         "radni", "nalog", "popravak", "zamjena", "vozilo", "kamion", "servis", "prikolica", "premier"}


def _bez_dijakritika(s: str) -> str:
    s = (s or "").replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()


def tokeni(tekst: str) -> set[str]:
    """Značajne riječi (≥5 slova, bez brojeva i kataloških oznaka) za usporedbu naziva."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", _bez_dijakritika(tekst)):
        if len(w) >= 5 and not any(c.isdigit() for c in w) and w not in _STOP:
            out.add(w[:7])           # grubi korijen: „kočnice"/„kočnica" → isti prefiks
    return out


def kategorije(tekst: str) -> set[str]:
    t = _bez_dijakritika(tekst)
    return {k for k, rx in KATEGORIJE.items() if rx.search(t)}


def _kol(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


# Pragovi bodova (sve je na dispečerovom „vjerojatno", ne „sigurno"): ispod MIN nema kandidata.
MIN_KANDIDAT = 4
MIN_NALOG = 6      # srednja: prijedlog postaje „nalog" (✅ razdužuje)
MIN_VISOKA = 9


def ocijeni(red: dict, n: dict, danas: date) -> tuple[int, list[str], list[str]] | None:
    """Bodovi da je dio `red` otišao na nalog `n` + razlozi (HR, EN). None = nalog ne dolazi u obzir."""
    try:
        d = date.fromisoformat(red["datum"])
    except (KeyError, TypeError, ValueError):
        return None
    kreiran, kraj = n["kreiran"], n.get("kraj") or danas
    if kreiran > d + timedelta(days=21) or kraj < d - timedelta(days=2):
        return None
    bod, hr, en = 0, [], []
    if kreiran <= d + timedelta(days=2) and kraj >= d - timedelta(days=2):
        bod += 2
        hr.append("vozilo je bilo u radioni kad je dio stigao")
        en.append("the vehicle was in the workshop when the part arrived")
    else:
        bod += 1
        dana = (kreiran - d).days
        hr.append(f"nalog je otvoren {dana} d. nakon primke")
        en.append(f"the work order was opened {dana} d. after the receipt")

    naziv = red.get("artikl") or ""
    zajednicke = kategorije(naziv) & n.get("kategorije", set())
    if zajednicke:
        bod += 3 + min(len(zajednicke) - 1, 1)
        hr.append("posao na nalogu se uklapa (" + ", ".join(sorted(zajednicke)) + ")")
        en.append("the job on the order fits (" + ", ".join(sorted(zajednicke)) + ")")
    tok = tokeni(naziv)
    if tok & n.get("tokeni", set()):
        bod += 2
        hr.append("naziv se spominje na nalogu")
        en.append("the name is mentioned on the order")
    if tok & n.get("dijelovi_tokeni", set()):
        bod += 3
        hr.append("sličan dio je već upisan kao ugrađen")
        en.append("a similar part is already logged as fitted")
    sif = red.get("sifra")
    for nar in n.get("narudzbe", []):
        if (sif and nar.get("sifra") == sif) or (tok and tok & nar.get("tokeni", set())):
            bod += 4
            hr.append("za ovaj nalog je tražena narudžba istog dijela")
            en.append("a purchase request for the same part exists for this order")
            break
    if sif and n.get("izdano", {}).get(sif, 0) >= _kol(red.get("primljeno")) > 0:
        bod -= 3
        hr.append("ista šifra je na nalogu već izdana")
        en.append("the same item code was already issued on this order")
    return bod, hr, en


def kandidati(red: dict, nalozi: list[dict], danas: date, najvise: int = 3) -> list[dict]:
    """Najbolji nalozi za stavku, od najvjerojatnijeg: [{gb, nalog_id, nalog_broj, bodovi, razlog_hr, razlog_en}]."""
    ocjene = []
    for n in nalozi:
        o = ocijeni(red, n, danas)
        if o is None:
            continue
        bod, hr, en = o
        # Samo vrijeme nije dovoljno: mora postojati barem jedan signal iz sadržaja naloga.
        if bod >= MIN_KANDIDAT and bod - (2 if "u radioni" in hr[0] else 1) > 0:
            ocjene.append((bod, n["id"], n, hr, en))
    ocjene.sort(key=lambda x: (-x[0], -x[1]))
    # Isto vozilo samo jednom (najbolji nalog tog GB-a).
    viden, out = set(), []
    for bod, _id, n, hr, en in ocjene:
        if n["gb"] in viden:
            continue
        viden.add(n["gb"])
        out.append({"gb": n["gb"], "nalog_id": n["id"], "nalog_broj": n["broj"], "bodovi": bod,
                    "razlog_hr": "; ".join(hr), "razlog_en": "; ".join(en)})
        if len(out) >= najvise:
            break
    return out


def pouzdanost(kand: list[dict]) -> str | None:
    """visoka | srednja | niska | None — ovisi o bodovima prvog i razmaku prema drugom kandidatu."""
    if not kand:
        return None
    b = kand[0]["bodovi"]
    razmak = b - (kand[1]["bodovi"] if len(kand) > 1 else 0)
    if b >= MIN_VISOKA and razmak >= 3:
        return "visoka"
    if b >= MIN_NALOG and razmak >= 1:
        return "srednja"
    return "niska"


def ucitaj(db, danas: date, od: date) -> list[dict]:
    """Nalozi (od datuma `od`) s tekstom posla, ugrađenim dijelovima, narudžbama i izdanim šiframa."""
    from collections import defaultdict

    from .izdatnice_auto import gb_kljuc
    from .models import Dio, Izdatnica, NarudzbaDio, Nalog, Operacija, StatusNaloga, Zadatak

    nalozi = (db.query(Nalog).filter(Nalog.kreiran >= od.isoformat()).all())
    ids = [n.id for n in nalozi]
    if not ids:
        return []
    tekst: dict[int, list[str]] = defaultdict(list)
    for nid, kat, opis in (db.query(Operacija.nalog_id, Operacija.kategorija, Zadatak.opis)
                           .outerjoin(Zadatak, Zadatak.operacija_id == Operacija.id)
                           .filter(Operacija.nalog_id.in_(ids)).all()):
        tekst[nid].extend(x for x in (kat, opis) if x)
    dio_naziv: dict[int, list[str]] = defaultdict(list)
    for nid, naziv in db.query(Dio.nalog_id, Dio.naziv).filter(Dio.nalog_id.in_(ids)).all():
        dio_naziv[nid].append(naziv or "")
    narudzbe: dict[int, list[dict]] = defaultdict(list)
    for x in db.query(NarudzbaDio).filter(NarudzbaDio.nalog_id.in_(ids), NarudzbaDio.primka_id.is_(None)).all():
        narudzbe[x.nalog_id].append({"sifra": x.sifra, "tokeni": tokeni(x.naziv or "")})
    izdano: dict[int, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    for nid, sif, kol in (db.query(Izdatnica.nalog_id, Izdatnica.artikl_sifra, Izdatnica.kolicina)
                          .filter(Izdatnica.nalog_id.in_(ids), Izdatnica.artikl_sifra.isnot(None)).all()):
        izdano[nid][int(sif)] += _kol(kol)

    out = []
    for n in nalozi:
        if not (n.vozilo and n.vozilo.gb) or not n.kreiran:
            continue
        zavrsen = n.status in (StatusNaloga.gotov, StatusNaloga.zatvoren)
        kraj = (n.zatvoren or n.azuriran).date() if zavrsen and (n.zatvoren or n.azuriran) else danas
        sav = " ".join([n.naslov or "", n.opis or ""] + tekst.get(n.id, []))
        out.append({"id": n.id, "broj": n.broj, "gb": n.vozilo.gb, "gb_kljuc": gb_kljuc(n.vozilo.gb),
                    "status": getattr(n.status, "value", str(n.status)),
                    "kreiran": n.kreiran.date(), "kraj": kraj,
                    "kategorije": kategorije(sav), "tokeni": tokeni(sav),
                    "dijelovi_tokeni": tokeni(" ".join(dio_naziv.get(n.id, []))),
                    "narudzbe": narudzbe.get(n.id, []), "izdano": dict(izdano.get(n.id, {}))})
    return out
