"""Na odabranom jeziku mora biti SVE (Toni 07.12.2026.) — test pada kad uz drugi jezik
ostane hrvatski tekst:
- mehaničarska stranica (/z/…): HR/EN/UK imaju iste ključeve, a izvan rječnika nema hrvatskog;
- serverske poruke (poruke.py) imaju hr/en/uk s istim {mjestima};
- svaka hrvatska poruka o grešci (HTTPException detail) ima engleski prijevod (poruke_en.py);
- aplikacija: svaki HR ključ ima EN prijevod, a u JSX-u nema hrvatskog teksta mimo t().
Iznimka su PODACI (nazivi kategorija, ključne riječi za prepoznavanje, primjeri imena)."""
import os
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

APP = BACKEND / "app"
FRONT = BACKEND.parent / "frontend" / "src"
DIJAKRITICI = re.compile(r"[čćžšđČĆŽŠĐ]")
# Česte hrvatske riječi bez dijakritika (za tekst u JSX-u / HTML-u).
HR_RIJECI = re.compile(r"\b(nije|nema|sve|ili|za|je|spremi|odustani|obriši|dodaj|zatvori|učitavam|greška|"
                       r"prijava|nalog|vozilo|gotovo|natrag|pošalji)\b", re.I)


# --- mehaničarska stranica ----------------------------------------------------
def _i18n_blokovi(html: str) -> dict[str, set[str]]:
    out = {}
    for jez in ("hr", "en", "uk"):
        m = re.search(r"^\s*" + jez + r":\{(.*)\},?\s*$", html, re.M)
        assert m, f"nema I18N bloka za {jez}"
        out[jez] = set(re.findall(r"(?:^|[{,])(\w+):\"", m.group(1)))
    return out


def test_mehanicarska_stranica_isti_kljucevi_hr_en_uk():
    from app.routers.dispecer import _HTML
    b = _i18n_blokovi(_HTML)
    assert b["hr"] == b["en"] == b["uk"], {
        "fali_en": b["hr"] - b["en"], "fali_uk": b["hr"] - b["uk"]}


def test_mehanicarska_stranica_bez_hrvatskog_mimo_rjecnika():
    from app.routers.dispecer import _HTML
    s = re.sub(r"<style>.*?</style>", "", _HTML, flags=re.S)
    s = re.sub(r"var I18N=\{.*?\n\};", "", s, flags=re.S)        # rječnik prijevoda
    s = re.sub(r"var OPCI_T=\{.*?\n\};", "", s, flags=re.S)      # prijevod općih radova
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)
    s = "\n".join(re.sub(r"(^|\s)//.*$", "", red) for red in s.splitlines())   # JS komentari
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    nadjeno = []
    for m in re.finditer(r"""(['"])((?:(?!\1).)*)\1|>([^<>]+)<""", s):
        tekst = m.group(2) if m.group(2) is not None else m.group(3)
        if tekst and DIJAKRITICI.search(tekst):
            nadjeno.append(tekst.strip()[:80])
    assert not nadjeno, f"Hrvatski tekst na mehaničarskoj stranici mimo T(): {nadjeno}"


def test_opci_radovi_prevedeni():
    from app.routers.dispecer import OPCI_RADOVI, _HTML
    for jez in ("en", "uk"):
        blok = re.search(r"^ " + jez + r":\{(.*)\}", _HTML.split("var OPCI_T={", 1)[1], re.M).group(1)
        for posao in OPCI_RADOVI:
            assert f'"{posao}":' in blok, f"opći rad „{posao}” nema prijevod ({jez})"


# --- serverske poruke ---------------------------------------------------------
def test_poruke_hr_en_uk_ista_mjesta():
    from app.poruke import JEZICI, PORUKE
    for k, p in PORUKE.items():
        for j in JEZICI:
            assert p.get(j), f"{k}: nema {j}"
        mjesta = {j: set(re.findall(r"\{(\w+)\}", p[j])) for j in JEZICI}
        assert mjesta["hr"] == mjesta["en"] == mjesta["uk"], (k, mjesta)


def test_poruke_jezik_i_zamjena():
    from app.poruke import tekst
    assert tekst("uk", "push_dio_stigao") == "Деталь надійшла"
    assert tekst("hi", "push_dio_stigao") == "The part has arrived"     # bez prijevoda → engleski
    assert tekst(None, "wa_novi_zadatak", gb="5", opis="x") == "Novi zadatak: GB 5, x"


def _detalji():
    uzorak = re.compile(r'detail=(f?)"((?:[^"\\]|\\.)*)"')
    for f in sorted(APP.rglob("*.py")):
        if f.name in ("poruke.py", "poruke_en.py"):
            continue
        for m in uzorak.finditer(f.read_text(encoding="utf-8")):
            if not m.group(1):
                yield f.name, m.group(2)


def test_svaka_poruka_o_gresci_ima_engleski():
    from app.poruke_en import EN
    fali = sorted({f"{d} ({f})" for f, d in _detalji() if d not in EN})
    assert not fali, "Poruke o greškama bez engleskog prijevoda (dodaj u poruke_en.py):\n" + "\n".join(fali)


def test_greska_na_jeziku_korisnika():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/api/auth/me", headers={"X-Jezik": "en"})
    assert r.status_code == 401 and r.json()["detail"] == "Missing session token"
    r = c.get("/api/auth/me", headers={"X-Jezik": "hr"})
    assert r.json()["detail"] == "Nedostaje token"


# --- aplikacija (React) ---------------------------------------------------------
_KLJUC = re.compile(r"""['"]([A-Za-z][\w.]*\.[\w.]+)['"]\s*:""")


def _blok(tekst, ime):
    i = tekst.find(f"const {ime} = {{")
    j = tekst.index("{", i)
    dubina = 0
    for k in range(j, len(tekst)):
        dubina += {"{": 1, "}": -1}.get(tekst[k], 0)
        if dubina == 0:
            return set(_KLJUC.findall(tekst[j:k]))
    return set()


def test_aplikacija_svaki_hr_kljuc_ima_en():
    i18n = (FRONT / "i18n.jsx").read_text(encoding="utf-8")
    hr, en = _blok(i18n, "HR"), _blok(i18n, "EN")
    for f in (FRONT / "prijevodi").glob("*.js"):
        t = f.read_text(encoding="utf-8")
        ih, ie = t.find("hr: {"), t.find("en: {")
        assert ih >= 0 and ie >= 0, f"{f.name}: treba hr i en"
        a, b = (t[ih:ie], t[ie:]) if ih < ie else (t[ih:], t[ie:ih])
        hr |= set(_KLJUC.findall(a))
        en |= set(_KLJUC.findall(b))
    assert len(hr) > 1000
    assert not (hr - en), f"HR ključevi bez EN prijevoda: {sorted(hr - en)[:30]}"


# Dopušteni hrvatski tekst u kodu aplikacije = PODACI, ne tekst sučelja.
_DOPUSTENO_DATOTEKE = {"shemaMapiranje.js", "imenik.js", "push.js"}   # ključne riječi / konzola
_DOPUSTENO = [
    "replace(/[^a-z0-9čćžšđ]/gi",      # normalizacija za usporedbu
    "replace(/đ/g, 'd')",
    "[^0-9A-ZČĆŠŽĐ]",
    "naručen dio:",                    # oznaka u opisu zadatka (podatak sa servera)
    "prikolic|šlep|slep",
    "NAZIV_RADIONA",                   # naziv sabirnog naloga GB 400 (podatak)
    "Zagrebačka 146",                  # adresa tvrtke na ispisu
    "TEGLJAČ / DIZALICA",              # primjer vrijednosti sektora (podatak)
    "Kobeščak Davor",                  # primjer imena
    "'TEGLJAČ', 'Vozila.vrstaTegljac'", "['ŠLEPA', 'Vozila.vrstaSlepa']",
    "'MJENJAČ'", "'KOTAČI'", "ČIŠĆENJE", "'BOČNA", "KOČNICE", "ŠASIJA", "'Škare", "'Čišćenje",   # KATEGORIJE (podaci)
    "'LIMOVI PODA ŠLEPE'", "'GLAVČINE", "'IZRADA HIDRAULIČNIH", "'REPARATURA ČELJUSTI'", "'Brzi posmaci",
    "'Prikopčavanje,", "'PODEŠAVANJE", "'AUSPUH-ISPUŠNI", "'POSLOVOĐE'", "'GETRIBA DEMONTAŽA", "'ŠPUR'",
    "'KONTROLA KOMPRESORA", "'PRANJE VEŠA'", "'KAMERE'", "'Kuka za vuču", "'Gablec'", "'HLADNJAK VODE",
    "<strong key={i}>", "<b key={i}", "i < MAX_KORAKA",   # JSX bez teksta (lažni pogodak)
    "sluša",                             # CSS klasa
]


def test_aplikacija_bez_hrvatskog_mimo_t():
    nadjeno = []
    for f in list(FRONT.rglob("*.jsx")) + list(FRONT.rglob("*.js")):
        if "prijevodi" in f.parts or f.name == "i18n.jsx" or f.name in _DOPUSTENO_DATOTEKE:
            continue
        for br, red in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            s = red.strip()
            if s.startswith(("//", "/*", "*")) or any(d in s for d in _DOPUSTENO):
                continue
            s = re.sub(r"\{/\*.*?\*/\}", "", s)
            s = re.sub(r"(^|\s)//.*$", "", s)
            jsx = re.findall(r">([^<>{}]*[A-Za-zčćžšđ][^<>{}]*)<", s)
            jsx += re.findall(r"""\b(?:aria-label|title|placeholder|alt)="([^"{]+)\"""", s)   # natpisi gumba/polja
            nizovi = [m.group(2) for m in re.finditer(r"""(['"`])((?:(?!\1).)*)\1""", s)]
            if any(DIJAKRITICI.search(x) or HR_RIJECI.search(x) for x in jsx) \
                    or any(DIJAKRITICI.search(x) for x in nizovi):
                nadjeno.append(f"{f.relative_to(FRONT)}:{br}: {s[:110]}")
    assert not nadjeno, "Hrvatski tekst mimo t() (prevedi ga ili, ako je podatak, dodaj u _DOPUSTENO):\n" + "\n".join(nadjeno)


def test_mehanicar_jezik_se_pamti_i_greske_na_njegovom_jeziku():
    import pytest
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base
    from app.models import Korisnik, MehanicarLink, Uloga
    from app.routers import dispecer as d
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    m = Korisnik(ime="Taras", korisnicko_ime="taras", lozinka_hash="x", uloga=Uloga.radnik)
    db.add(m); db.commit()
    db.add(MehanicarLink(radnik_id=m.id, token="tok123", aktivan=True)); db.commit()
    with pytest.raises(HTTPException) as e:
        d._ucitaj(db, "krivi", "uredjaj-1", "uk")
    assert e.value.detail == "Посилання недійсне або вимкнене"
    d._ucitaj(db, "tok123", "uredjaj-1", "uk")
    db.commit()
    db.refresh(m)
    assert m.jezik == "uk"
    from app.poruke import jezik_od, tekst
    assert tekst(jezik_od(m), "wa_novi_zadatak", gb="174", opis="kočnice") == "Нове завдання: GB 174, kočnice"
