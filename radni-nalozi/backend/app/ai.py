"""AI obrada izgovorenog naloga (Claude) → strukturirani radni nalog."""
import base64
import json
import logging

from .config import settings
from .pojmovnik import pojmovnik_blok

log = logging.getLogger("ai")

try:
    import anthropic
except Exception:  # pragma: no cover
    anthropic = None


def ai_dostupan() -> bool:
    return bool(anthropic and settings.anthropic_api_key)


def kandidati_gb(gb) -> list[str]:
    """Mogući garažni brojevi iz diktata, od najvjerojatnijeg. Hrvatski diktafon
    „tisuću tri" piše kao „1.003", „1.03" ili čak „1.3" (gubi nule); GB nikad nema
    decimala, pa je točka/zarez/razmak razdjelnik tisućica → prvo „1003", zatim
    „13" (spojeno) i „1300" (dopunjeno zdesna)."""
    import re
    if gb is None:
        return []
    s = re.sub(r"(?i)^\s*gb\s*", "", str(gb)).strip()
    m = re.fullmatch(r"(\d{1,3})[.,\s](\d{1,3})", s)
    if m:
        a, b = m.group(1), m.group(2)
        return list(dict.fromkeys([a + b.zfill(3), a + b, a + b.ljust(3, "0")]))
    return [s] if s else []


def normaliziraj_gb(gb, postojeci: set[str] | None = None) -> str | None:
    """Garažni broj iz diktata → same znamenke (vidi kandidati_gb). Ako je dan skup
    postojećih GB-ova, vrati prvog kandidata koji stvarno postoji."""
    k = kandidati_gb(gb)
    if not k:
        return None
    if postojeci:
        for x in k:
            if x in postojeci:
                return x
    return k[0]


SUSTAV = (
    "Ti si asistent koji iz izgovorenog teksta (servis kamiona) izvlači "
    "strukturirani radni nalog. Ulazni tekst može biti na BILO KOJEM jeziku "
    "(hrvatski, engleski, hindski, pandžapski…) — razumij ga i svejedno vrati "
    "tražene vrijednosti (kategorije koristi iz danog popisa na hrvatskom). "
    "Vrati ISKLJUČIVO valjani JSON, bez teksta oko njega, točno ovog oblika:\n"
    '{"vozilo_gb": string|null, "voditelj": string|null, "vozac": string|null, '
    '"operacije": [{"kategorija": string, "zadaci": [{"opis": string, "radnik": string|null}]}]}\n'
    "Pravila:\n"
    "- vozilo_gb: garažni broj vozila kako je izgovoren (npr. \"21\"). Ako nije spomenut → null. "
    "Prepiši broj TOČNO kako piše u tekstu, s točkama/zarezima (npr. \"1.3\", \"1.03\", \"1.003\") — "
    "diktafon tako piše tisućice; NE skraćuj ga i ne pretvaraj (\"1.3\" NIJE \"03\" ni \"3\").\n"
    "- voditelj i vozac: odaberi TOČNO ime iz danih popisa koje najbolje odgovara "
    "izgovorenom; ako nije spomenuto ili nema poklapanja → null.\n"
    "- Svaku operaciju svrstaj u NAJBLIŽU kategoriju iz popisa DOZVOLJENE KATEGORIJE i "
    "koristi točan naziv iz tog popisa. Ako baš ništa ne odgovara, koristi izgovorenu riječ.\n"
    "- OSOVINE: mnoge se operacije dijele po osovini — npr. KOČNICE, BLATOBRANI, KOTAČI, "
    "GLAVČINE KOTAČA, DIJELOVI OVJESA/GIBNJEVI/ZRAČNI JASTUCI, DIFERENCIJAL, JASTUCI I ŠTICE. "
    "Ako se rad odnosi na određenu osovinu (npr. \"prva\"/\"1. osovina\", \"druga\", \"treća\", "
    "\"prednja/stražnja osovina\"), RAZDVOJI ga u ZASEBNU operaciju za SVAKU spomenutu osovinu i "
    "nazovi je DOSLJEDNO oblikom \"<OSNOVNA KATEGORIJA> N. OSOVINA\" "
    "(npr. \"KOČNICE 1. OSOVINA\", \"BLATOBRANI 2. OSOVINA\", \"KOTAČI 3. OSOVINA\"). "
    "Ako DOZVOLJENE KATEGORIJE sadrže baš tu varijantu, koristi točno nju; ako ne, svejedno složi "
    "isti oblik \"<kategorija> N. osovina\". Svaki zadatak stavi pod operaciju svoje osovine. "
    "Ako se kaže \"sve osovine\" ili \"sve tri osovine\", napravi zasebne operacije za 1., 2. i 3. osovinu. "
    "Ako osovina nije spomenuta, NE dodavaj oznaku osovine. "
    "VAŽNO: svaki zadatak opisuje posao BAŠ za svoju osovinu — NE kopiraj isti zadatak na više osovina, "
    "osim ako je izričito rečeno da se isti posao radi na svakoj. "
    "Primjer: \"kočnice, prva osovina zamjena pločica, druga osovina kontrola čeljusti\" → "
    "operacija \"KOČNICE 1. OSOVINA\" sa zadatkom \"zamjena pločica\" i operacija \"KOČNICE 2. OSOVINA\" "
    "sa zadatkom \"kontrola čeljusti\".\n"
    "- zadaci: kratki konkretni radovi unutar te operacije. Svaki zadatak je objekt "
    "{opis, radnik}. opis = konkretan rad (npr. \"zamjena ulja\").\n"
    "- radnik: ako je uz taj zadatak (ili operaciju) spomenut radnik/mehaničar koji ga "
    "obavlja, odaberi TOČNO ime iz popisa RADNICI koje najbolje odgovara izgovorenom; "
    "inače null. Ako je radnik spomenut za cijelu operaciju, primijeni ga na sve njezine zadatke.\n"
    "- Ako je spomenut posao bez jasne kategorije, stavi ga pod \"RAZNO\".\n"
    "- Ulaz može sadržavati žargon i germanizme automehaničara (npr. \"lajtung\", "
    "\"pakne\", \"dizna\"). Koristi priloženi RJEČNIK IZRAZA da ih protumačiš u ispravan "
    "naziv dijela/rada — nemoj ih doslovno prepisivati ako imaju poznato značenje.\n"
    "- Ne izmišljaj podatke koji nisu izgovoreni."
)


def _izvuci_json(tekst: str) -> dict:
    t = tekst.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if "\n" in t:
            t = t.split("\n", 1)[1]
        if t.lstrip().startswith("json"):
            t = t.lstrip()[4:]
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j >= 0:
        t = t[i:j + 1]
    return json.loads(t)


def parsiraj(
    tekst: str, kategorije: list[str], voditelji: list[str],
    vozaci: list[str], radnici: list[str] | None = None,
) -> dict:
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    rjecnik = pojmovnik_blok()
    korisnicki = (
        f"IZGOVORENO:\n{tekst}\n\n"
        f"DOZVOLJENE KATEGORIJE:\n{', '.join(kategorije) or '(nema)'}\n\n"
        f"VODITELJI:\n{', '.join(voditelji) or '(nema)'}\n\n"
        f"VOZAČI:\n{', '.join(vozaci) or '(nema)'}\n\n"
        f"RADNICI:\n{', '.join(radnici or []) or '(nema)'}"
        + (f"\n\n{rjecnik}" if rjecnik else "")
    )
    poruka = client.messages.create(
        model=settings.anthropic_model,
        max_tokens=1500,
        temperature=0,
        system=SUSTAV,
        messages=[{"role": "user", "content": korisnicki}],
    )
    sirovo = "".join(getattr(b, "text", "") for b in poruka.content).strip()
    return _izvuci_json(sirovo)


# --- Procjena štete ----------------------------------------------------------
SUSTAV_STETA = (
    "Ti si iskusni procjenitelj troškova popravka teretnih vozila (kamiona i prikolica) "
    "u Hrvatskoj. Na temelju opisa oštećenja procijeni PRIBLIŽAN trošak popravka "
    "(dijelovi + rad) u eurima (EUR). Vrati ISKLJUČIVO valjani JSON, bez teksta okolo, "
    "točno ovog oblika:\n"
    '{"procjena": number, "stavke": [{"naziv": string, "cijena": number}], "obrazlozenje": string}\n'
    "Pravila:\n"
    "- procjena: ukupan procijenjeni trošak u EUR (približan zbroj svih stavki).\n"
    "- stavke: razloži trošak na pojedine dijelove i radove s približnom cijenom svakoga u EUR "
    "(npr. {\"naziv\": \"Prednji far\", \"cijena\": 180}). Uključi i stavku za rad/radne sate.\n"
    "- Koristi realne prosječne cijene za servis teretnih vozila u Hrvatskoj.\n"
    "- obrazlozenje: jedna kratka rečenica na hrvatskom kako si došao do procjene.\n"
    "- Ako je opis nejasan, procijeni najbolje što možeš i navedi pretpostavku u obrazloženju.\n"
    "- Ne izmišljaj oštećenja koja nisu spomenuta. Vrati samo JSON."
)


SUSTAV_STETA_GOVOR = (
    "Iz izgovorenog teksta (servis kamiona) izvuci prijavu štete koju je napravio vozač. "
    "Ulazni tekst može biti na BILO KOJEM jeziku (hrvatski, engleski, hindski, pandžapski…) "
    "— razumij ga; polje 'opis' napiši na hrvatskom. "
    "Vrati ISKLJUČIVO valjani JSON, bez teksta okolo, točno ovog oblika:\n"
    '{"vozilo_gb": string|null, "vozac": string|null, "opis": string}\n'
    "Pravila:\n"
    "- vozilo_gb: garažni broj kamiona kako je izgovoren (npr. \"122\"). Ako nije spomenut → null. "
    "Prepiši broj TOČNO kako piše u tekstu, s točkama/zarezima (npr. \"1.3\", \"1.003\") — ne skraćuj ga.\n"
    "- vozac: odaberi TOČNO ime iz danog popisa vozača koje najbolje odgovara izgovorenom; "
    "ako nije spomenuto ili nema poklapanja → null.\n"
    "- opis: jasan, sažet opis onoga što je oštećeno/potrgano (bez garažnog broja i imena vozača).\n"
    "- Ulaz može sadržavati žargon/germanizme (npr. \"lajtung\", \"pakne\"); koristi priloženi "
    "RJEČNIK IZRAZA da ih protumačiš u ispravan naziv u opisu.\n"
    "- Ne izmišljaj podatke koji nisu izgovoreni. Vrati samo JSON."
)


def parsiraj_stetu_govor(tekst: str, vozaci: list[str]) -> dict:
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    rjecnik = pojmovnik_blok()
    korisnicki = f"IZGOVORENO:\n{tekst}\n\nVOZAČI:\n{', '.join(vozaci) or '(nema)'}"
    if rjecnik:
        korisnicki += f"\n\n{rjecnik}"
    poruka = client.messages.create(
        model=settings.anthropic_model,
        max_tokens=800,
        temperature=0,
        system=SUSTAV_STETA_GOVOR,
        messages=[{"role": "user", "content": korisnicki}],
    )
    sirovo = "".join(getattr(b, "text", "") for b in poruka.content).strip()
    return _izvuci_json(sirovo)


# --- Čitanje otpremnice (fotografija → stavke) -------------------------------
SUSTAV_OTPREMNICA = (
    "Ti si precizan asistent u skladištu servisa teretnih vozila. Na fotografijama je JEDNA "
    "otpremnica / dostavnica / račun dobavljača (hrvatski ili strani jezik). Ako je više slika, "
    "to su UZASTOPNE STRANICE ISTOG dokumenta (npr. 'Stranica 1/4') — obradi ih kao cjelinu. "
    "Vrati ISKLJUČIVO valjani JSON, bez teksta okolo, točno ovog oblika:\n"
    '{"dobavljac": string|null, "dobavljac_oib": string|null, "broj_otpremnice": string|null, "datum": string|null, '
    '"ukupno_bez_pdv": number|null, "ukupno_s_pdv": number|null, "vozilo": string|null, '
    '"stavke": [{"artikl": string, "kolicina": number, "jedinica": string, "cijena": number|null, "vozilo": string|null}]}\n'
    "Pravila:\n"
    "- dobavljac: tvrtka koja ISPORUČUJE robu (pošiljatelj/dobavljač, obično uz logo na vrhu), NE primatelj/kupac. Ako ne piše → null.\n"
    "- dobavljac_oib: OIB (11 znamenki) ili PDV/VAT broj DOBAVLJAČA, NE kupca (Bravel d.o.o., OIB 22560308450 je kupac). Ako ga nema → null.\n"
    "- broj_otpremnice: broj dokumenta (otpremnice/dostavnice/računa). Ako ga nema → null.\n"
    "- datum: datum dokumenta (datum izdavanja/otpreme) u formatu DD.MM.GGGG. Ako ga nema → null.\n"
    "- stavke: stavke robe iz tablice, SVE sa SVIH stranica, istim redoslijedom.\n"
    "  VAŽNO o formatu retka: jedan artikl često zauzima DVA reda — u gornjem redu su šifra/kod, "
    "barcode, količina i cijene, a naziv artikla je u DRUGOM redu (odmah ISPOD šifre istog rednog broja). "
    "Šifra i naziv tog istog rednog broja pripadaju ISTOM artiklu — NE pomiči naziv na susjedni red. "
    "Provjeri po rednom broju (Red.br/RB) i poravnaj točno.\n"
    "  artikl = STVARNI naziv artikla (opisni tekst) + šifra u zagradi, npr. \"Disk pločice (13.0460-2796.2)\". "
    "Naziv je gotovo UVIJEK napisan (najčešće u retku ISPOD šifre) — OBAVEZNO ga pročitaj; "
    "NIKAD ne vraćaj samo golu šifru kao naziv (npr. \"131-04-181\" bez teksta je pogrešno — pronađi pripadni naziv). "
    "Tek ako naziv doista ne postoji nigdje na dokumentu, iznimno stavi samo šifru.\n"
    "  kolicina = iz stupca Količina (može biti >1). Ako je dokument STORNO RAČUN / ODOBRENJE / povrat robe, "
    "količine vrati kao NEGATIVNE (npr. -1). jedinica =iz stupca Mj/jedinica (kom, kg, l, m, pak, set…); zadano \"kom\".\n"
    "  cijena = JEDINIČNA cijena u EUR (po jednom komadu), iz stupca jedinične cijene (Cijena/JM, VPC ili Cijena), "
    "a NE ukupna vrijednost retka (Vrijednost). Ako su cijene u kunama (kn), preračunaj nije potrebno — uzmi stupac u EUR (€). Ako cijene nema → null.\n"
    "  CIJENA NAKON POPUSTA: ako tablica ima stupac popusta/rabata (Rabat, Popust, %), cijena je jedinična cijena "
    "NAKON popusta (neto — iznos koji se stvarno plaća po komadu = Vrijednost retka / količina), NE cjenikova (bruto) cijena. "
    "Ako je cijena navedena za 100 komada (\"cijena za 100\", \"per 100\", JM 100), podijeli je sa 100 da dobiješ cijenu po komadu.\n"
    "- vozilo (zaglavlje i uz stavku): SAMO ako na dokumentu piše za koje vozilo je roba — garažni broj (\"GB 174\") ili registarska "
    "oznaka (\"ZG 1234 AB\"), npr. u napomeni, komisiji, polju \"Vozilo/Reg. oznaka/Kommission\" ili uz redak. Prepiši točno kako piše; "
    "ako ne piše → null. NIKAD ne uzimaj registraciju dostavnog vozila dobavljača niti adresu.\n"
    "- ukupno_bez_pdv: ukupni iznos dokumenta BEZ PDV-a iz podnožja (Osnovica / Ukupno bez PDV / Netto). ukupno_s_pdv: "
    "ukupni iznos S PDV-om (Za platiti / Ukupno / Gesamt). Što ne piše → null. Brojevi kao 1234.56 (točka decimalna, bez tisućica).\n"
    "- Preskoči zaglavlje, podnožje, poreze, zbrojeve i dostavne napomene — samo artikle iz tablice.\n"
    "- Reci s pozivima na druge dokumente unutar tablice (npr. \"Br. otpremnice L26-169156 od 19.11.26\", "
    "\"Br. narudžbe A26-160523\", \"Br. naloga kupca ...\") NISU dio naziva artikla — izostavi ih. "
    "Izostavi i statističke oznake tipa \"KPD: 46.85.02\". Naziv = samo opis robe + šifra/kataloški broj "
    "u zagradi, npr. \"GOR KAHUNA K(30)LCS KONICA PREM R510 (6116.0952)\".\n"
    "- Prepiši TOČNO ono što piše; NE izmišljaj artikle, šifre ni brojeve. Ako je redak nečitak, radije ga izostavi nego pogodi.\n"
    "- U NAZIVIMA ne koristi znak dvostrukog navodnika (\") — za cole/inče napiši \"col\" ili izostavi taj znak; "
    "inače razbiješ JSON. Vrati STROGO ISPRAVAN, KOMPAKTAN JSON (bez nepotrebnih razmaka i novih redova).\n"
    "- Ako na slikama nema prepoznatljive otpremnice, vrati prazne vrijednosti (stavke: [])."
)


def _izvuci_json_otpremnica(sirovo: str) -> dict:
    """Kao _izvuci_json, ali spašava odrezan/nepotpun JSON (dugačke otpremnice).

    Ako cijeli JSON ne prođe, pokuša zatvoriti polje `stavke` na zadnjoj cijeloj stavci
    (stavke su zadnje polje), pa vrati barem ono što je pročitano."""
    try:
        return _izvuci_json(sirovo)
    except Exception:
        t = sirovo.strip()
        if t.startswith("```"):
            t = t.strip("`")
            if t.lstrip().lower().startswith("json"):
                t = t.lstrip()[4:]
        i = t.find("{")
        if i < 0:
            raise
        t = t[i:]
        poz = t.rfind("}")           # zadnji zatvoreni objekt (stavka)
        if poz > 0:
            for zavrsetak in ("]}", "}"):
                try:
                    return json.loads(t[:poz + 1] + zavrsetak)
                except Exception:
                    continue
        raise


# Duga otpremnica (07.12.2026., Laura: 9 stranica, zadnje 2-3 nisu učitane): sve stranice u
# JEDNOM pozivu daju odgovor dulji od max_tokens → JSON se odreže, a spašavanje odrezanog JSON-a
# je TIHO bacilo stavke sa zadnjih stranica. Sad se svaka stranica čita ZASEBNO (paralelno),
# odrezan odgovor se ponovi s većim limitom, a nepročitane stranice se javljaju korisniku.
# 07.12.2026. (skladištar: „ne prolaze primke"): Sonnet 5.5 po zadanome razmišlja na naporu
# high, pa je stranica s 8000 tokena često bila odrezana → ponovni poziv s 16000 → čitanje
# je trajalo dulje od 6 min koliko ekran čeka. Sad: napor „low" i odmah 16000 tokena.
# Više od ~21000 tokena stari SDK (bez streama) odbija, pa drugog, većeg pokušaja nema.
OTPREMNICA_MAX_TOKENS = (16000,)
OTPREMNICA_PARALELNO = 3
NAPOR_CITANJA = "low"


def _novi_model(model: str) -> bool:
    """Modeli 5. generacije (Sonnet/Opus 5.x, Fable) — odbijaju `temperature`, a primaju
    napor razmišljanja (`output_config.effort`). Haiku 4.5 i stariji ostaju na temperature=0."""
    m = (model or "").lower()
    return any(k in m for k in ("sonnet-5", "opus-5", "fable"))


def _poziv_modela(client, model: str, **kw):
    """Poziv prilagođen modelu: novi modeli dobiju napor „low" (razmišljanje ostaje
    adaptivno, BEZ temperature i bez gašenja razmišljanja); stari temperature=0, a ako je
    odbiju (400) — ponovi bez nje, istim modelom."""
    kw["model"] = model
    if _novi_model(model):
        # SDK 0.40 ne zna parametar output_config → šalje se kroz extra_body
        return client.messages.create(extra_body={"output_config": {"effort": NAPOR_CITANJA}}, **kw)
    try:
        return client.messages.create(temperature=0, **kw)
    except Exception as e:  # noqa: BLE001
        if "temperature" not in str(e).lower():
            raise
        return client.messages.create(**kw)


def _modeli_otpremnica() -> list[str]:
    modeli: list[str] = []
    if settings.anthropic_vision_model:
        modeli.append(settings.anthropic_vision_model)
    if settings.anthropic_model and settings.anthropic_model not in modeli:
        modeli.append(settings.anthropic_model)  # fallback ako vizualni model nije dostupan
    return modeli


def _tekst_odgovora(poruka) -> str:
    """Samo tekstualni blokovi odgovora — noviji modeli prije teksta vrate i blok
    razmišljanja (bez `text`), na kojem je stari `"".join(...)` pucao."""
    dijelovi = []
    for b in poruka.content:
        if getattr(b, "type", "text") != "text":
            continue
        t = getattr(b, "text", None)
        if isinstance(t, str):
            dijelovi.append(t)
    return "".join(dijelovi).strip()


def _poziv_otpremnica(client, model: str, sadrzaj: list[dict], max_tokens: int):
    """Jedan poziv modela za stranicu otpremnice (vidi `_poziv_modela`)."""
    from .dobavljac_pravila import upute_za_prompt   # pravila broja otpremnice po dobavljaču (14.12.2026.)
    return _poziv_modela(client, model, max_tokens=max_tokens, system=SUSTAV_OTPREMNICA + upute_za_prompt(),
                         messages=[{"role": "user", "content": sadrzaj}])


def _procitaj_stranicu(client, slika: tuple[bytes, str], br: int, ukupno: int) -> tuple[dict, bool]:
    """Pročitaj JEDNU stranicu. Vrati (podaci, potpuno) — potpuno=False ako je odgovor i
    s većim limitom odrezan (tad su stavke samo do mjesta reza)."""
    bajtovi, mt = slika
    sadrzaj: list[dict] = []
    if ukupno > 1:
        sadrzaj.append({"type": "text", "text": (
            f"Ovo je STRANICA {br} od {ukupno} iste otpremnice. Vrati SVE stavke s OVE stranice. "
            "Zaglavlje (dobavljač, OIB, broj, datum) često piše samo na prvoj stranici — ako ga "
            "na ovoj nema, vrati null.")})
    sadrzaj.append({"type": "image", "source": {
        "type": "base64", "media_type": mt, "data": base64.standard_b64encode(bajtovi).decode()}})
    sadrzaj.append({"type": "text", "text": "Pročitaj ovu stranicu otpremnice i vrati tražene podatke kao JSON."})

    zadnja_greska: Exception | None = None
    for model in _modeli_otpremnica():
        try:
            for max_tok in OTPREMNICA_MAX_TOKENS:
                poruka = _poziv_otpremnica(client, model, sadrzaj, max_tok)
                sirovo = _tekst_odgovora(poruka)
                if getattr(poruka, "stop_reason", None) != "max_tokens":
                    return _izvuci_json_otpremnica(sirovo), True
                log.warning("Otpremnica str. %s/%s: odgovor odrezan na %s tokena (%s)", br, ukupno, max_tok, model)
            return _izvuci_json_otpremnica(sirovo), False
        except Exception as e:  # noqa: BLE001 — probaj sljedeći model
            log.warning("Čitanje otpremnice str. %s/%s modelom %s nije uspjelo: %s", br, ukupno, model, e)
            zadnja_greska = e
    raise zadnja_greska or RuntimeError("Nema dostupnog modela za čitanje otpremnice")


def parsiraj_otpremnicu(slike: list[tuple[bytes, str]]) -> dict:
    """Pročitaj jednu ili više stranica otpremnice preko Claude vision.

    slike: lista (bajtovi, media_type). Više slika = uzastopne stranice istog dokumenta.
    Svaka stranica se čita zasebno (paralelno), pa se spoji: zaglavlje s prve stranice koja ga
    ima, stavke redom stranica. Uz podatke vraća `stranica_ukupno`, `stranica_procitano` i
    `stranice_nepotpune` / `stranice_neprocitane` (brojevi stranica) za upozorenje korisniku.
    """
    from concurrent.futures import ThreadPoolExecutor

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    n = len(slike)

    def jedna(i: int):
        try:
            return _procitaj_stranicu(client, slike[i], i + 1, n), None
        except Exception as e:  # noqa: BLE001
            return None, e

    with ThreadPoolExecutor(max_workers=max(1, min(OTPREMNICA_PARALELNO, n))) as ex:
        rezultati = list(ex.map(jedna, range(n)))

    if n and all(r is None for r, _ in rezultati):
        raise rezultati[-1][1] or RuntimeError("Nijedna stranica nije pročitana")

    out: dict = {"dobavljac": None, "dobavljac_oib": None, "broj_otpremnice": None, "datum": None,
                 "ukupno_bez_pdv": None, "ukupno_s_pdv": None,
                 "stavke": [], "stranica_ukupno": n, "stranice_nepotpune": [], "stranice_neprocitane": []}
    for i, (r, _) in enumerate(rezultati, 1):
        if r is None:
            out["stranice_neprocitane"].append(i)
            continue
        podaci, potpuno = r
        if not potpuno:
            out["stranice_nepotpune"].append(i)
        for k in ("dobavljac", "dobavljac_oib", "broj_otpremnice", "datum", "vozilo"):
            if not out.get(k) and podaci.get(k):
                out[k] = podaci.get(k)
        for k in ("ukupno_bez_pdv", "ukupno_s_pdv"):   # podnožje je na ZADNJOJ stranici koja ga ima
            if podaci.get(k) is not None:
                out[k] = podaci.get(k)
        out["stavke"].extend(s for s in (podaci.get("stavke") or []) if isinstance(s, dict))
    out["stranica_procitano"] = n - len(out["stranice_neprocitane"]) - len(out["stranice_nepotpune"])
    return out


# --- Narudžba dijelova iz poruke / maila / slike (skladištar, 07.12.2026.) ----
SUSTAV_NARUDZBA = (
    "Ti si asistent skladištara u servisu teretnih vozila. Dobit ćeš tekst poruke, maila ili "
    "slike (snimka ekrana web trgovine, WhatsApp poruke, ponude) kojom je NARUČEN rezervni dio. "
    "Izvuci što je naručeno. Vrati ISKLJUČIVO valjani JSON, bez teksta okolo:\n"
    '{"dobavljac": string|null, "rok": string|null, "stavke": [{"naziv": string, "kataloski": string|null, '
    '"kolicina": number, "jmj": string, "gb": string|null}]}\n'
    "Pravila:\n"
    "- dobavljac: tvrtka KOD KOJE se naručuje (prodavatelj/trgovina), NE Bravel. Ako ne piše → null.\n"
    "- rok: očekivani datum isporuke ako je naveden (DD.MM.GGGG); inače null.\n"
    "- naziv: opis dijela kako piše (bez cijene). kataloski: kataloški/OE broj ili šifra dijela ako postoji.\n"
    "- kolicina: broj komada (zadano 1). jmj: kom, l, kg, m, set… (zadano \"kom\").\n"
    "- gb: garažni broj vozila ako je spomenut uz dio (npr. \"za 438\", \"GB 438\", \"kamion 438\"); inače null. "
    "NIKAD ne pretvaraj registarsku oznaku u GB.\n"
    "- Preskoči pozdrave, adrese, cijene, dostavu i zbrojeve. NE izmišljaj dijelove.\n"
    "- U nazivima ne koristi znak dvostrukog navodnika."
)


def parsiraj_narudzbu(tekst: str | None, slike: list[tuple[bytes, str]] | None = None) -> dict:
    """Tekst (zalijepljena poruka/mail) i/ili slike → {dobavljac, rok, stavke:[…]}."""
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    sadrzaj: list[dict] = []
    for bajtovi, mt in (slike or []):
        sadrzaj.append({"type": "image", "source": {
            "type": "base64", "media_type": mt, "data": base64.standard_b64encode(bajtovi).decode()}})
    if (tekst or "").strip():
        sadrzaj.append({"type": "text", "text": f"PORUKA / MAIL:\n{tekst.strip()[:12000]}"})
    sadrzaj.append({"type": "text", "text": "Izvuci naručene dijelove i vrati JSON."})
    zadnja: Exception | None = None
    for model in _modeli_otpremnica():
        try:
            poruka = _poziv_modela(client, model, max_tokens=16000, system=SUSTAV_NARUDZBA,
                                   messages=[{"role": "user", "content": sadrzaj}])
            return _izvuci_json_otpremnica(_tekst_odgovora(poruka))
        except Exception as e:  # noqa: BLE001
            log.warning("Čitanje narudžbe modelom %s nije uspjelo: %s", model, e)
            zadnja = e
    raise zadnja or RuntimeError("Nema dostupnog modela")


# --- Bočnica gume → podaci gume (Evidencija guma, 08.12.2026.) ---------------------
SUSTAV_GUMA = (
    "Ti si asistent vulkanizera u servisu teretnih vozila. Dobit ćeš sliku BOČNICE jedne gume "
    "kamiona ili prikolice. Pročitaj što piše na gumi. Vrati ISKLJUČIVO valjani JSON, bez teksta okolo:\n"
    '{"broj": string|null, "dot": string|null, "dimenzija": string|null, "marka": string|null, '
    '"model": string|null, "protektirana": boolean}\n'
    "Pravila:\n"
    "- broj: jedinstveni SERIJSKI broj gume ako je utisnut ili na naljepnici (često uz natpis "
    "SERIAL/S/N, ili dugi niz brojki/slova odvojen od DOT-a). Ako serijskog broja nema, vrati cijeli DOT kod.\n"
    "- dot: cijeli DOT kod kako piše (npr. \"DOT B6 0R 59X 2321\"), zadnje 4 znamenke su tjedan i godina.\n"
    "- dimenzija: npr. \"385/65 R22.5\", \"315/70 R22.5\", \"13 R22.5\" (zapiši u tom obliku).\n"
    "- marka: proizvođač (Michelin, Continental, Bridgestone, Goodyear, Hankook, Pirelli…).\n"
    "- model: model/šara (npr. \"X Multi T2\", \"HT3\").\n"
    "- protektirana: true ako piše RETREAD, REMIX, protektirano ili se vidi oznaka protektiranja.\n"
    "- Što se ne vidi ili nije čitljivo → null. NE izmišljaj znakove.\n"
    "- Ne koristi znak dvostrukog navodnika unutar vrijednosti."
)


def procitaj_gumu(slika: tuple[bytes, str]) -> dict:
    """Jedna slika bočnice → {broj, dot, dimenzija, marka, model, protektirana}."""
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    bajtovi, mt = slika
    sadrzaj = [
        {"type": "image", "source": {"type": "base64", "media_type": mt,
                                     "data": base64.standard_b64encode(bajtovi).decode()}},
        {"type": "text", "text": "Pročitaj podatke s bočnice ove gume i vrati JSON."},
    ]
    zadnja: Exception | None = None
    for model in _modeli_otpremnica():
        try:
            poruka = _poziv_modela(client, model, max_tokens=4000, system=SUSTAV_GUMA,
                                   messages=[{"role": "user", "content": sadrzaj}])
            return _izvuci_json(_tekst_odgovora(poruka))
        except Exception as e:  # noqa: BLE001
            log.warning("Čitanje gume modelom %s nije uspjelo: %s", model, e)
            zadnja = e
    raise zadnja or RuntimeError("Nema dostupnog modela")


# --- Cjenik dobavljača iz PDF-a / slike (Nabava → Cijene dijelova, 08.12.2026.) ---
SUSTAV_CJENIK = (
    "Ti si asistent nabave u servisu teretnih vozila. Dobit ćeš CJENIK ili PONUDU dobavljača "
    "rezervnih dijelova (PDF ili slika). Izvuci sve artikle s cijenama. Vrati ISKLJUČIVO valjani, "
    "KOMPAKTAN JSON, bez teksta okolo:\n"
    '{"dobavljac": string|null, "vrijedi_od": string|null, "stavke": [{"kat": string, "naziv": string|null, '
    '"brand": string|null, "cijena": number|null, "rabat": number|null, "neto": number|null, "jmj": string|null}]}\n'
    "Pravila:\n"
    "- dobavljac: tvrtka koja IZDAJE cjenik/ponudu (NE Bravel d.o.o. — Bravel je kupac). vrijedi_od: datum cjenika DD.MM.GGGG ili null.\n"
    "- kat: kataloški broj / šifra dijela TOČNO kako piše. Stavke bez kataloškog broja ili šifre izostavi.\n"
    "- cijena: jedinična cijena BEZ PDV-a u EUR (cjenik/VPC). rabat: postotak popusta ako je naveden (npr. 25). "
    "neto: jedinična cijena nakon rabata bez PDV-a ako je navedena; inače null.\n"
    "- Ako su navedene samo cijene S PDV-om, podijeli ih s 1,25.\n"
    "- Preskoči zaglavlja, zbrojeve, dostavu i uvjete plaćanja. NE izmišljaj artikle ni brojeve.\n"
    "- U nazivima ne koristi znak dvostrukog navodnika."
)


def parsiraj_cjenik(datoteka: bytes, media_type: str) -> dict:
    """PDF ili slika cjenika → {dobavljac, vrijedi_od, stavke:[…], nepotpuno}."""
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    b64 = base64.standard_b64encode(datoteka).decode()
    if media_type == "application/pdf":
        blok = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}}
    else:
        blok = {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": b64}}
    sadrzaj = [blok, {"type": "text", "text": "Izvuci sve artikle cjenika i vrati JSON."}]
    zadnja: Exception | None = None
    for model in _modeli_otpremnica():
        try:
            poruka = _poziv_modela(client, model, max_tokens=16000, system=SUSTAV_CJENIK,
                                   messages=[{"role": "user", "content": sadrzaj}])
            out = _izvuci_json_otpremnica(_tekst_odgovora(poruka))
            out["nepotpuno"] = getattr(poruka, "stop_reason", None) == "max_tokens"
            return out
        except Exception as e:  # noqa: BLE001
            log.warning("Čitanje cjenika modelom %s nije uspjelo: %s", model, e)
            zadnja = e
    raise zadnja or RuntimeError("Nema dostupnog modela")


# --- Dijelovi potrebni za posao (kad nema povijesti; Toni 07.12.2026.) ---------
SUSTAV_DIJELOVI_POSLA = (
    "Ti si iskusni skladištar u servisu teretnih vozila (kamioni, tegljači, dizalice za trupce, "
    "prikolice i poluprikolice). Za zadani POSAO na vozilu nabroji rezervne dijelove i potrošni "
    "materijal koje tipično treba NARUČITI. Vrati ISKLJUČIVO valjani JSON, bez teksta okolo:\n"
    '{"dijelovi": [{"naziv": string, "trazi": [string], "kolicina": number}]}\n'
    "Pravila:\n"
    "- Najviše 6 dijelova, najvažniji prvi. Samo ono što se stvarno mijenja/troši za TAJ posao.\n"
    "- naziv: kratko, hrvatski, kako se dio zove u skladištu (npr. \"Disk pločice\", \"Kočioni disk\", "
    "\"Senzor istrošenosti pločica\").\n"
    "- trazi: 1–3 kratke ključne riječi za pretragu šifrarnika (npr. [\"pločice\", \"ploc\"]).\n"
    "- kolicina: uobičajena količina za jedan takav posao (npr. pločice za jednu osovinu = 1 set).\n"
    "- Bez alata, rada i usluga. U nazivima ne koristi znak dvostrukog navodnika."
)


def predlozi_dijelove(posao: str, vozilo: str | None = None) -> list[dict]:
    """Opis posla (+ vozilo) → [{naziv, trazi:[…], kolicina}] — tek prijedlog za skladištara."""
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    tekst = f"POSAO: {posao.strip()[:600]}"
    if (vozilo or "").strip():
        tekst += f"\nVOZILO: {vozilo.strip()[:120]}"
    zadnja: Exception | None = None
    for model in [m for m in (settings.anthropic_model, settings.anthropic_vision_model) if m]:
        kw = dict(model=model, max_tokens=1200, system=SUSTAV_DIJELOVI_POSLA,
                  messages=[{"role": "user", "content": tekst}])
        try:
            try:
                poruka = client.messages.create(temperature=0, **kw)
            except Exception as e:  # noqa: BLE001 — noviji modeli odbijaju temperature
                if "temperature" not in str(e).lower():
                    raise
                poruka = client.messages.create(**kw)
            d = _izvuci_json_otpremnica(_tekst_odgovora(poruka))
            return [x for x in (d.get("dijelovi") or []) if isinstance(x, dict)][:8]
        except Exception as e:  # noqa: BLE001
            log.warning("Prijedlog dijelova modelom %s nije uspio: %s", model, e)
            zadnja = e
    raise zadnja or RuntimeError("Nema dostupnog modela")


def procijeni_stetu(opis: str, vozilo_opis: str | None = None) -> dict:
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    korisnicki = f"OŠTEĆENJE:\n{opis}"
    if vozilo_opis:
        korisnicki += f"\n\nVOZILO:\n{vozilo_opis}"
    rjecnik = pojmovnik_blok()
    if rjecnik:
        korisnicki += f"\n\n{rjecnik}"
    poruka = client.messages.create(
        model=settings.anthropic_model,
        max_tokens=1200,
        temperature=0,
        system=SUSTAV_STETA,
        messages=[{"role": "user", "content": korisnicki}],
    )
    sirovo = "".join(getattr(b, "text", "") for b in poruka.content).strip()
    return _izvuci_json(sirovo)
