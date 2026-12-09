"""Plan radione na engleskom U CIJELOSTI (Toni 09.12.2026., pravilo „promjena jezika = sve").

plan-demo.html je zasebna stranica (iframe) s vlastitim JS-om. Svaki tekst sučelja mora ići
kroz T("…") (rječnik PLAN_EN u istoj datoteci), statički HTML se prevodi pri učitavanju
(prevediStatiku) — test pada ako:
  1. u skripti ostane hrvatski tekst koji NIJE omotan u T(…),
  2. T("…") ključ nema engleski prijevod u PLAN_EN,
  3. tekst ili title/placeholder/aria-label u statičkom HTML-u nema prijevod,
  4. engleski prijevod i sam sadrži hrvatska slova.
Podaci (opisi naloga, imena, GB) se ne prevode — oni dolaze iz API-ja, nisu u datoteci.
"""
import json
import re
from html.parser import HTMLParser
from pathlib import Path

PLAN = Path(__file__).resolve().parents[2] / "frontend" / "public" / "plan-demo.html"

HR_SLOVA = re.compile(r"[čćžšđČĆŽŠĐ]")
# Česte hrvatske riječi bez dijakritike (sučelje Plana) — da i „Upali", „Nema", „Odustani" padnu.
HR_RIJECI = {
    "nije", "nema", "gotovo", "odustani", "upali", "ugasi", "dodaj", "makni", "radnici", "radnik",
    "radnika", "vozilo", "vozila", "nalog", "naloga", "nalozi", "zadatak", "zadatka", "zadataka",
    "zadaci", "planirano", "tijeku", "danas", "sutra", "jučer", "dana", "dan", "ili", "kad", "kada",
    "samo", "svi", "sve", "nitko", "prijavi", "prijava", "pošalji", "poslano", "otvori", "zatvori",
    "spremi", "spremljeno", "obriši", "uredi", "traži", "dijelovi", "dijelova", "dio", "operacija",
    "operacije", "operaciju", "mehaničar", "mehaničari", "poslovođa", "voditelj", "bez", "već",
    "rade", "radi", "radu", "prekid", "prekršaj", "plan", "plana", "planu", "hitno", "prioriteti",
    "napravljeno", "povijest", "klikanja", "minuta", "sati", "jedan", "jedna", "jednom", "uvijek",
    "odsutan", "odsutni", "godišnji", "bolovanje", "teren", "dostupan", "promjene", "promjena",
    "zaključaj", "otključaj", "zaključano", "greška", "učitavanju", "prikaži", "sakrij", "još",
    "nešto", "tko", "što", "gdje", "koji", "koja", "koje", "za", "na", "od", "do", "se", "je", "su",
    "da", "ne", "i", "u", "uz", "po", "pri", "kao", "ali", "pa", "te", "ga", "mu", "ih",
    "vodi", "majstor", "dodijeli", "preneseno", "arhivirano", "skriveno", "prikazano", "dosad",
    "preko", "poveznice", "radiona", "radione", "radioni", "vani", "prijedlog", "prijedlozi",
    "prihvati", "maknuto", "sada", "preseljen", "slobodnih", "serviser", "jutara",
    "izaberi", "lista", "listu", "pomakni", "veličina", "smanji", "povećaj", "premjesti", "drugom",
    "radniku", "promijeni", "npr", "odsutno", "nastavlja", "kart", "kasno", "prijedloga",
}
# CSS klase koje se lijepe u class="…" (nisu tekst): 'rad-ime'+(nije?' nije':'') …
NIJE_TEKST = {" te", " nije", " hitno", " lane-hitno", " op-nema"}
# Statički HTML: tekst koji se ne prevodi (emoji, brojke, ✕ …)
_BEZ_SLOVA = re.compile(r"^[^A-Za-zČĆŽŠĐčćžšđ]*$")


def html() -> str:
    return PLAN.read_text(encoding="utf-8")


def skripta(h: str) -> str:
    return h[h.index("<script>") + len("<script>"):h.rindex("</script>")]


def literali(js: str):
    """(početak, kraj, vrijednost) za svaki '…'/"…" literal u JS-u (preskače komentare i regexe)."""
    i, n = 0, len(js)
    prosli = ""          # zadnji ne-razmak znak koda (za razlikovanje regexa od dijeljenja)
    while i < n:
        c = js[i]
        if c == "/" and js[i + 1:i + 2] == "/":
            i = js.find("\n", i)
            i = n if i < 0 else i
            continue
        if c == "/" and js[i + 1:i + 2] == "*":
            i = js.index("*/", i) + 2
            continue
        if c == "/" and (prosli in "(,=:[!&|?{};+" or prosli == ""):
            j = i + 1
            u_klasi = False
            while j < n:
                if js[j] == "\\":
                    j += 2
                    continue
                if js[j] == "[":
                    u_klasi = True
                elif js[j] == "]":
                    u_klasi = False
                elif js[j] == "/" and not u_klasi:
                    break
                j += 1
            i = j + 1
            prosli = "x"
            continue
        if c in "'\"":
            j = i + 1
            while js[j] != c:
                j += 2 if js[j] == "\\" else 1
            yield i, j + 1, js[i + 1:j]
            i = j + 1
            prosli = "x"
            continue
        if not c.isspace():
            prosli = c if not (c.isalnum() or c in "_$") else "x"
            # ključne riječi iza kojih slijedi regex
            if c.isalpha():
                m = re.match(r"[A-Za-z_$]+", js[i:])
                if m.group(0) in ("return", "typeof", "case"):
                    prosli = "("
                i += len(m.group(0))
                continue
        i += 1


_ATR_TEKST = re.compile(r'\b(?:title|placeholder|aria-label)=(?:\\?["\'])([^"\'\\]*)')


def tekst_iz(s: str) -> str:
    """Vidljivi tekst literala: tekst izvan HTML oznaka + title/placeholder/aria-label unutar
    oznaka. Literal je često KOMAD HTML-a (počinje ili završava usred oznake) — ako se prvi '>'
    pojavi prije prvog '<', literal počinje unutar oznake."""
    s = re.sub(r"\\u[0-9a-fA-F]{4}|\\[nrt]", " ", s)
    dijelovi, i = [], 0
    a, b = s.find("<"), s.find(">")
    u_oznaci = (b >= 0 and (a < 0 or b < a)) or (a < 0 and b < 0 and bool(re.search(r'[\w-]=\\?["\']', s)))
    # literal počinje usred vrijednosti atributa: ' m od radione. Prikolice…"><input …'
    m = re.match(r'^([^"=<>]*?)\\?"', s) if u_oznaci else None
    if m:
        dijelovi.append(m.group(1))
    while i < len(s):
        if u_oznaci:
            j = s.find(">", i)
            j = len(s) if j < 0 else j
            dijelovi += _ATR_TEKST.findall(s[i:j])
            # literal završava usred title="… (bez zatvorenog navodnika)
            m = re.search(r'\b(?:title|placeholder|aria-label)=\\?["\']([^"\']*)$', s[i:j])
            if m and j == len(s):
                dijelovi.append(m.group(1))
            i, u_oznaci = j + 1, False
        else:
            j = s.find("<", i)
            j = len(s) if j < 0 else j
            dijelovi.append(s[i:j])
            i, u_oznaci = j + 1, True
    t = " ".join(dijelovi)
    t = re.sub(r"&[a-z]+;|&#\d+;", " ", t)
    return re.sub(r"\{[a-z]+\}", " ", t)


def je_kod(t: str) -> bool:
    """Putanja, ključ, CSS klasa, selektor, HTTP metoda — nije tekst sučelja."""
    if t != t.strip():          # " kart." / " dan " — razmak oko riječi = tekst uz broj
        return False
    if re.match(r"^[#.][\w-]", t) or (re.match(r"^[a-z-]+:", t) and ";" in t):   # selektor / CSS
        return True
    return bool(t) and " " not in t and (bool(re.search(r"[/_.#?=\[\]-]", t)) or t.isupper())


def je_hrvatski(s: str) -> bool:
    if s in NIJE_TEKST:
        return False
    t = tekst_iz(s)
    if je_kod(t):
        return False
    if HR_SLOVA.search(t):
        return True
    rijeci = re.findall(r"[A-Za-z]+", t)
    if not rijeci:
        return False
    # Jedna mala riječ bez razmaka = kod (status, ključ, CSS klasa) — nije tekst sučelja.
    # (" dan " s razmacima oko riječi je tekst koji se lijepi uz broj.)
    if len(rijeci) == 1 and t == t.lower() and " " not in t:
        return False
    return any(r.lower() in HR_RIJECI for r in rijeci)


def _regija(js: str, ime: str) -> tuple[int, int]:
    a = js.find(f"var {ime} = {{")
    if a < 0:
        return (0, 0)
    return a, js.index("\n  };", a)


def omotano(js: str, a: int) -> bool:
    return re.search(r"\bT\(\s*$", js[max(0, a - 10):a]) is not None


def neomotani(js: str) -> list[str]:
    preskoci = [_regija(js, x) for x in ("PRIK_T", "PRIO_T", "PLAN_EN")]
    out = []
    for a, b, v in literali(js):
        if any(p <= a < q for p, q in preskoci):
            continue
        if je_hrvatski(v) and not omotano(js, a):
            red = js.count("\n", 0, a) + 1
            out.append(f"red {red}: {v[:90]}")
    return out


def rjecnik(js: str) -> dict:
    a, b = _regija(js, "PLAN_EN")
    assert a, "nema var PLAN_EN = {…} u plan-demo.html"
    return json.loads(js[js.index("{", a):b + len("\n  }")])


def js_vrijednost(raw: str) -> str:
    """Sadržaj JS literala kako ga vidi preglednik (\\n, \\', \\", \\uXXXX …)."""
    zam = {"n": "\n", "t": "\t", "r": "\r"}
    return re.sub(r"\\(u[0-9a-fA-F]{4}|.)",
                  lambda m: chr(int(m.group(1)[1:], 16)) if len(m.group(1)) == 5 else zam.get(m.group(1), m.group(1)),
                  raw)


def t_kljucevi(js: str) -> set[str]:
    return {js_vrijednost(v) for a, b, v in literali(js) if omotano(js, a)}


class _Statika(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tekstovi, self._u_skripti, self._u_stilu = [], False, False

    def handle_starttag(self, tag, attrs):
        self._u_skripti |= tag == "script"
        self._u_stilu |= tag == "style"
        for k, v in attrs:
            if k in ("title", "placeholder", "aria-label") and v and not _BEZ_SLOVA.match(v):
                self.tekstovi.append(v.strip())

    def handle_endtag(self, tag):
        if tag == "script":
            self._u_skripti = False
        if tag == "style":
            self._u_stilu = False

    def handle_data(self, data):
        if not (self._u_skripti or self._u_stilu) and data.strip() and not _BEZ_SLOVA.match(data.strip()):
            self.tekstovi.append(" ".join(data.split()))


def staticki_tekstovi(h: str) -> list[str]:
    p = _Statika()
    p.feed(h[h.index("<body>"):h.index("<script>")])
    p.feed(h[h.index("<title>"):h.index("</title>") + 8])
    return p.tekstovi


# --- testovi --------------------------------------------------------------------------------
def test_nema_neomotanog_hrvatskog_teksta():
    ostalo = neomotani(skripta(html()))
    assert not ostalo, "Hrvatski tekst bez T(…) na Planu radione:\n" + "\n".join(ostalo[:40])


def test_svaki_t_kljuc_ima_engleski():
    js = skripta(html())
    en = rjecnik(js)
    fali = sorted(k for k in t_kljucevi(js) if k not in en)
    assert not fali, "T(…) bez engleskog u PLAN_EN:\n" + "\n".join(fali[:40])


def test_staticki_html_preveden():
    h = html()
    en = rjecnik(skripta(h))
    fali = [x for x in staticki_tekstovi(h) if x not in en]
    assert not fali, "Statički tekst Plana bez prijevoda:\n" + "\n".join(fali)


def test_skupine_poslova_prevedene():
    from app.skupine import KLJUCEVI
    m = re.search(r"var SKUPINE_EN = (\{.*?\});", skripta(html()))
    assert m, "nema var SKUPINE_EN u plan-demo.html"
    en = json.loads(re.sub(r"(\w+):", r'"\1":', m.group(1)))
    fali = [k for k in KLJUCEVI if k not in en]
    assert not fali, "Skupina poslova bez engleskog naziva u SKUPINE_EN: " + ", ".join(fali)


def test_engleski_bez_hrvatskih_slova():
    en = rjecnik(skripta(html()))
    krivo = [f"{k} → {v}" for k, v in en.items() if HR_SLOVA.search(tekst_iz(v))]
    assert not krivo, "Engleski prijevod sadrži hrvatska slova:\n" + "\n".join(krivo[:20])
