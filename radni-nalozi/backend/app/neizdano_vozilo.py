"""Na koje je vozilo / nalog dio vjerojatno otišao (dispečer „Toni odobrio" 15.12.2026.).

Za stavke primki koje stoje „na stanju u Aprossu" bez GB-a i bez naloga: uz svaku stavku nađi
naloge (vozila) na koje je dio najvjerojatnije ugrađen — isto razdoblje, vozilo u radioni kad je dio
stigao, vrsta dijela se uklapa u posao na nalogu, već upisan ugrađeni dio, neraspoređena narudžba.

Dva stroga pravila (Toni/dispečer 15.12.2026., nakon pregleda na stvarnim podacima — djelatnik ne smije
dobiti krivo vozilo): (1) ako naziv ili kataloški broj dijela nosi MARKU (MAN, Volvo, „-OEMAN"…), vozilo
druge ili nepoznate marke nije kandidat; (2) nudi se NAJVIŠE JEDNO vozilo i samo kad je jednoznačno
najbolje — kad su dva izjednačena, ne nudi se ništa.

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


# Marka: riječ u nazivu (dijela ili vozila) → marka. Modeli koji jednoznačno znače marku idu uz nju.
_MARKA_RIJEC = {
    "MAN": "MAN", "TGX": "MAN", "TGS": "MAN", "TGA": "MAN",
    "VOLVO": "VOLVO", "DAF": "DAF", "SCANIA": "SCANIA", "RENAULT": "RENAULT",
    "MERCEDES": "MERCEDES", "MB": "MERCEDES", "ACTROS": "MERCEDES", "AROCS": "MERCEDES",
    "ATEGO": "MERCEDES", "AXOR": "MERCEDES",
    "IVECO": "IVECO", "STRALIS": "IVECO", "TRAKKER": "IVECO",
}
_MARKA_RX = re.compile(r"(?<![A-Z])(" + "|".join(sorted(_MARKA_RIJEC, key=len, reverse=True)) + r")(?![A-Z])")
# Kataloški broj originalnog dijela iz Aprossa završava oznakom proizvođača vozila: „(8163730693-OEMAN)".
_MARKA_OE = {"MAN": "MAN", "MER": "MERCEDES", "MB": "MERCEDES", "VOL": "VOLVO", "DAF": "DAF",
             "IVE": "IVECO", "SCA": "SCANIA", "REN": "RENAULT"}
_OE_RX = re.compile(r"-OE(" + "|".join(sorted(_MARKA_OE, key=len, reverse=True)) + r")(?![A-Z])")

MARKA_NAZIV = {"MAN": "MAN", "VOLVO": "Volvo", "DAF": "DAF", "SCANIA": "Scania", "RENAULT": "Renault",
               "MERCEDES": "Mercedes", "IVECO": "Iveco"}


def marke_dijela(naziv: str) -> set[str]:
    """Marke vozila koje dio nosi u nazivu ili kataloškom broju (prazno = dio nije vezan uz marku)."""
    t = _bez_dijakritika(naziv).upper()
    return {_MARKA_RIJEC[m] for m in _MARKA_RX.findall(t)} | {_MARKA_OE[m] for m in _OE_RX.findall(t)}


def marka_vozila(tekst: str) -> str | None:
    """Marka vozila iz opisa („MAN TGS 26.440", „ACTROS MERCEDES ACTROS 963"); prikolice i nepoznato → None."""
    m = _MARKA_RX.search(_bez_dijakritika(tekst).upper())
    return _MARKA_RIJEC[m.group(1)] if m else None


# Pragovi bodova (sve je na dispečerovom „vjerojatno", ne „sigurno"): ispod MIN nema kandidata.
# MIN je 6 (ne 4): „vozilo u radioni + naziv se spominje na nalogu" (4 boda) je na povijesnim primkama s
# poznatim vozilom (15.12.2026., 71 stavka) kao jedini prijedlog pogodio pravo vozilo 1 od 9 puta.
MIN_KANDIDAT = 6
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
    # Dio vezan uz marku (naziv ili „-OEMAN" u kataloškom broju) ne ide na vozilo druge ili nepoznate marke.
    marke = marke_dijela(red.get("artikl") or "")
    if marke and n.get("marka") not in marke:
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
    if marke:
        ime = MARKA_NAZIV.get(n["marka"], n["marka"])
        hr.append(f"dio je za marku vozila ({ime})")
        en.append(f"the part is for this vehicle make ({ime})")
    return bod, hr, en


def kandidati(red: dict, nalozi: list[dict], danas: date) -> list[dict]:
    """NAJVIŠE JEDAN nalog za stavku — [{gb, nalog_id, nalog_broj, bodovi, razmak, razlog_hr, razlog_en}] — i samo
    kad je to vozilo jednoznačno najbolje (strogo više bodova od idućeg vozila). Kad su dva vozila
    izjednačena, ne nudi se ništa: bolje bez prijedloga nego krivo vozilo."""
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
    viden, po_vozilu = set(), []
    for o in ocjene:
        if o[2]["gb"] in viden:
            continue
        viden.add(o[2]["gb"])
        po_vozilu.append(o)
    if not po_vozilu:
        return []
    bod, _id, n, hr, en = po_vozilu[0]
    drugi = po_vozilu[1][0] if len(po_vozilu) > 1 else 0
    if len(po_vozilu) > 1 and drugi >= bod:
        return []
    return [{"gb": n["gb"], "nalog_id": n["id"], "nalog_broj": n["broj"], "bodovi": bod, "razmak": bod - drugi,
             "razlog_hr": "; ".join(hr), "razlog_en": "; ".join(en)}]


def pouzdanost(kand: list[dict]) -> str | None:
    """visoka | srednja | niska | None — ovisi o bodovima kandidata i razmaku prema idućem vozilu."""
    if not kand:
        return None
    b, razmak = kand[0]["bodovi"], kand[0].get("razmak", kand[0]["bodovi"])
    if b >= MIN_VISOKA and razmak >= 3:
        return "visoka"
    if b >= MIN_NALOG and razmak >= 1:
        return "srednja"
    return "niska"


def ucitaj(db, danas: date, od: date) -> list[dict]:
    """Nalozi (od datuma `od`) s tekstom posla, ugrađenim dijelovima, narudžbama i izdanim šiframa."""
    from collections import defaultdict

    from .izdatnice_auto import gb_kljuc
    from .models import Dio, Izdatnica, NarudzbaDio, Nalog, Operacija, RegistarVozila, StatusNaloga, Zadatak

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

    registar = {gb_kljuc(gb): (opis or "") for gb, opis in db.query(RegistarVozila.gb, RegistarVozila.vozilo).all() if gb}

    out = []
    for n in nalozi:
        if not (n.vozilo and n.vozilo.gb) or not n.kreiran:
            continue
        marka = (marka_vozila(" ".join(x for x in (n.vozilo.marka, n.vozilo.model) if x))
                 or marka_vozila(registar.get(gb_kljuc(n.vozilo.gb), "")))
        zavrsen = n.status in (StatusNaloga.gotov, StatusNaloga.zatvoren)
        kraj = (n.zatvoren or n.azuriran).date() if zavrsen and (n.zatvoren or n.azuriran) else danas
        sav = " ".join([n.naslov or "", n.opis or ""] + tekst.get(n.id, []))
        out.append({"id": n.id, "broj": n.broj, "gb": n.vozilo.gb, "gb_kljuc": gb_kljuc(n.vozilo.gb),
                    "status": getattr(n.status, "value", str(n.status)), "marka": marka,
                    "kreiran": n.kreiran.date(), "kraj": kraj,
                    "kategorije": kategorije(sav), "tokeni": tokeni(sav),
                    "dijelovi_tokeni": tokeni(" ".join(dio_naziv.get(n.id, []))),
                    "narudzbe": narudzbe.get(n.id, []), "izdano": dict(izdano.get(n.id, {}))})
    return out
