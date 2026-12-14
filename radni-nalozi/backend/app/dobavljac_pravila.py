"""Pravila po dobavljaču za BROJ OTPREMNICE (14.12.2026., automatika primki — etapa A).

Izvedeno iz 140 stvarnih primki (30.11.–14.12.2026.): AI je kod CIAK TRUCK-a uzimao broj RAČUNA
(83320-07045762-26) umjesto otpremnice (34877-06-900), a kod Förcha/Frenuma gubio nastavak
(/1/1, -01-261). Pravila služe na tri mjesta:
  1. upute u promptu za čitanje otpremnice (`upute_za_prompt`),
  2. dopuna nastavka koji dobavljač uvijek ima (Förch „/1/1", Frenum „-01-261") — uz upozorenje,
  3. upozorenje kad broj ne odgovara obliku tog dobavljača.
Tablica raste iz ispravaka: novi dobavljač = novi redak u PRAVILA.
Upozorenja su KODOVI (ne tekst) — ekran ih prevodi na jezik korisnika.
"""
import re

# naziv = dijelovi imena (mala slova) po kojima se dobavljač prepoznaje; oblik = regex cijelog broja;
# dopuna = (regex „golog" broja, nastavak koji se dodaje) — samo kad je nastavak uvijek isti.
PRAVILA: list[dict] = [
    {"kljuc": "ciak_truck", "naziv": ("ciak truck", "c.i.a.k. truck"), "oblik": r"\d{5}-06-900",
     "primjer": "34877-06-900", "nije": "broj računa oblika 83320-07045762-26"},
    {"kljuc": "ciak_auto", "naziv": ("c.i.a.k. auto", "ciak auto"), "oblik": r"\d{4}-19-900",
     "primjer": "3655-19-900", "nije": "broj računa"},
    {"kljuc": "frenum", "naziv": ("frenum",), "oblik": r"\d{3,5}-0\d-261",
     "primjer": "2867-01-261", "dopuna": (r"\d{4}", "-01-261")},
    {"kljuc": "forch", "naziv": ("forch", "förch"), "oblik": r"R\d{2}-\d{6}/1/1",
     "primjer": "R26-063715/1/1", "dopuna": (r"R\d{2}-\d{6}", "/1/1")},
    {"kljuc": "top_color", "naziv": ("top color",), "oblik": r"\d+/1/1", "primjer": "25814/1/1"},
    {"kljuc": "keller", "naziv": ("keller",), "oblik": r"\d{6}/1/1", "primjer": "010596/1/1"},
    {"kljuc": "cavlic", "naziv": ("čavlić", "cavlic"), "oblik": r"\d+/4/14", "primjer": "19916/4/14"},
    {"kljuc": "skuba", "naziv": ("skuba",), "oblik": r"\d{7}-005-005", "primjer": "1505870-005-005"},
    {"kljuc": "auto_hrvatska", "naziv": ("auto hrvatska",), "oblik": r"\d{4}-81-900", "primjer": "1317-81-900"},
    {"kljuc": "jeklotehna", "naziv": ("jeklotehna",), "oblik": r"\d+/12/1121", "primjer": "460/12/1121"},
]


def _cisti(broj: str | None) -> str:
    return re.sub(r"\s+", "", (broj or "").strip())


def pravilo_za(*nazivi: str | None) -> dict | None:
    """Pravilo za dobavljača — po bilo kojem od zadanih naziva (Apross naziv, pročitani naziv)."""
    for naziv in nazivi:
        n = (naziv or "").casefold()
        if not n:
            continue
        for p in PRAVILA:
            if any(k in n for k in p["naziv"]):
                return p
    return None


def primijeni(broj: str | None, *nazivi: str | None) -> tuple[str | None, list[dict]]:
    """(broj nakon pravila, upozorenja). Upozorenje: {"kod": "broj_dopunjen"|"broj_oblik", ...}."""
    p = pravilo_za(*nazivi)
    b = _cisti(broj)
    if not p or not b:
        return broj, []
    if re.fullmatch(p["oblik"], b, flags=re.IGNORECASE):
        return b, []
    dop = p.get("dopuna")
    if dop and re.fullmatch(dop[0], b, flags=re.IGNORECASE):
        novo = b + dop[1]
        if re.fullmatch(p["oblik"], novo, flags=re.IGNORECASE):
            return novo, [{"kod": "broj_dopunjen", "staro": b, "novo": novo, "primjer": p["primjer"]}]
    return broj, [{"kod": "broj_oblik", "broj": b, "primjer": p["primjer"]}]


def upute_za_prompt() -> str:
    """Dodatak uputi za čitanje otpremnice: kako izgleda broj otpremnice kod poznatih dobavljača."""
    redovi = []
    for p in PRAVILA:
        red = f"{p['naziv'][0].upper()}: broj otpremnice ima oblik poput \"{p['primjer']}\""
        if p.get("nije"):
            red += f" (NE {p['nije']})"
        redovi.append("  - " + red)
    return ("\n- broj_otpremnice po dobavljaču (na dokumentu može biti više brojeva — uzmi onaj koji "
            "odgovara obliku):\n" + "\n".join(redovi) + "\n  Za ostale dobavljače: broj otpremnice/dostavnice.")
