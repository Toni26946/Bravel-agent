"""WhatsApp provjera prikolice pri IZLASKU s parkinga / radione.

Veljko 28.11.2026. (#458) — prva verzija: vozač upiše koju prikolicu vuče.
Toni 08.12.2026. — nova verzija (sve odluke):
  * pita se vozač TEGLJAČA i DIZALIČAR koji u sustavu ima prikolicu (Flota OS odlučuje,
    /api/flota/izlaz-provjera → `pitaj`), UVIJEK (i noću i vikendom), pri izlasku s radione
    ili bilo kojeg od parkinga iz Radnih naloga (Parkirališta);
  * vozač (iz Flotinih zaduženja) dobije predložak na SVOM jeziku (hr/en):
        „Imaš prikopčanu prikolicu GB81?"   [Da] [Druga prikolica] [Bez prikolice]
    ili, kad sustav ne zna ni za jednu, „Jesi prikopčao prikolicu?"   [Da] [Bez prikolice]
  * Da     → potvrđeno prikapčanje (Radni nalozi + Flota);
    Druga  → vozač upiše GB (odmah se ispravi u oba portala, stara prikolica ostaje na tom
             parkingu) ILI stisne „Javi Karthicku" → koordinator prikolica dobije poruku
             (engleski) s linkom na RN Prikapčanje;
    Bez    → kamion otkačen, prikolica ostaje na parkingu;
  * bez odgovora: 2 poruke (0 / 5 min; Toni 15.12.2026., prije 3), pa automatski poziv (Twilio, glas na jeziku
    vozača; tipka 1 = da, 2 = druga → Karthick, 3 = bez). Dok Twilio nije postavljen, poziv se
    preskače i Karthick dobije „vozač nije odgovorio";
  * najviše jedna provjera po izlasku (WHATSAPP_ODLAZAK_TIHI_MIN, zadano 120 min po kamionu).

Sve se upisuje u DNEVNIK PRIKAPČANJA Radnih naloga preko Flote OS (POST /api/flota/prikapcanje);
Flota ga povlači svakih 5 min (kompozicije / zaduženja).

SIGURNOST / TROŠAK: poruke su naplativi predlošci → sve iza prekidača: env WHATSAPP_ODLAZAK_ON=1
ILI postavka u bazi bota `postavi("ukljuceno", "1")` (env ima prednost). U bazi se drže i
`zone` (isti oblik kao WHATSAPP_ODLAZAK_ZONE) i `samo_gb` (proba na par kamiona).

Postavke (env):
  WHATSAPP_ODLAZAK_ON         "1" = uključeno (default off)
  WHATSAPP_ODLAZAK_POLL_SEC   razmak provjere pozicija (default 120 s)
  WHATSAPP_ODLAZAK_TIHI_MIN   min. razmak provjera po kamionu (default 120 min)
  WHATSAPP_ODLAZAK_UPIT_SATI  koliko dugo vrijedi otvoreni upit (default 12 h)
  WHATSAPP_ODLAZAK_PODSJETNIK_MIN  razmak ponovljenih poruka (default 5 min)
  WHATSAPP_ODLAZAK_ZONE       dodatne/ispravljene zone: 'Naziv=lat,lon[,radijus_m]; …'
  WHATSAPP_ODLAZAK_SAMO_GB    (test) samo ovi GB-ovi, zarezom; prazno = svi
  RN_JAVNI_URL                adresa Radnih naloga za link koordinatoru
  TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN / TWILIO_BROJ — glasovni poziv (twilio_poziv.py)
"""

import math
import os
import secrets
import threading
import time

import mobilisis
import monitoring
import twilio_poziv
import whatsapp

PREDLOZAK = "prikolica_izlaz"            # sustav zna koju prikolicu vuče
PREDLOZAK_NOVA = "prikolica_izlaz_nova"  # sustav ne zna ni za jednu
PREDLOZAK_KOORD = "prikolica_koordinator"  # Karthicku (engleski)

# Zone = parkinzi iz Radnih naloga (Parkirališta) + radiona. Naziv je ISTI kao u RN-u, jer
# „Bez prikolice” upisuje lokaciju prikolice (registar RN-a) tim nazivom.
# Radijus je namjerno malen; izlazak se broji tek iza radijus + _HISTEREZA_M (GPS skakanje).
ZADANE_ZONE = [
    {"naziv": "Shopping centar", "lat": 45.8809, "lon": 16.3899, "r": 250},   # parking kod Pevexa
    {"naziv": "Brezani", "lat": 45.9220, "lon": 16.3348, "r": 250},
    {"naziv": "Radiona", "lat": 45.8758, "lon": 16.4142, "r": 250},
    {"naziv": "Bad Soden", "lat": 50.2713, "lon": 9.3788, "r": 250},
    {"naziv": "Apital", "lat": 45.87421, "lon": 16.396589, "r": 250},  # Toni 08.12.2026. (Google pin)
]
_HISTEREZA_M = 150
_MAX_PORUKA = 2   # Toni 15.12.2026.: vozaču najviše 2 poruke, pa jedna Karthicku


def _log(msg):
    print(f"[wa_odlazak] {msg}", flush=True)


# ---- injektirane ovisnosti iz main.py (da izbjegnemo kružni import) ----
_db = None             # tvornica konekcija (main.db)
_flota_get = None      # main._flota_os_get(path, params) -> dict
_flota_post = None     # main._flota_os_post(path, telo) -> dict
_telefon_za_ime = None  # whatsapp_paljenje._telefon_za_ime(ime) -> broj | None (rezerva)


def konfiguriraj(db_factory, flota_get, flota_post, telefon_za_ime):
    """Pozvati JEDNOM iz main.py nakon inicijalizacije baze i Flota OS helpera."""
    global _db, _flota_get, _flota_post, _telefon_za_ime
    _db = db_factory
    _flota_get = flota_get
    _flota_post = flota_post
    _telefon_za_ime = telefon_za_ime
    _init_tablice()


# ==================== POSTAVKE ====================

_POSTAVKE_KES = {"ts": 0.0, "v": {}}


def postavke():
    """Postavke iz baze bota (tablica odlazak_postavke) — da se funkcija može uključiti i zone
    dopuniti BEZ fly secretsa. Env ima prednost. Keš 60 s."""
    if _db is None:
        return {}
    if time.time() - _POSTAVKE_KES["ts"] > 60:
        try:
            with _db() as c:
                _POSTAVKE_KES["v"] = {r["kljuc"]: r["vrijednost"] for r in
                                      c.execute("SELECT kljuc, vrijednost FROM odlazak_postavke")}
            _POSTAVKE_KES["ts"] = time.time()
        except Exception:
            pass
    return _POSTAVKE_KES["v"]


def postavi(kljuc, vrijednost):
    """Upiši postavku (npr. ('ukljuceno','1'), ('zone','Apital=45.88,16.39,200'))."""
    with _db() as c:
        c.execute("INSERT INTO odlazak_postavke (kljuc, vrijednost) VALUES (?,?) "
                  "ON CONFLICT(kljuc) DO UPDATE SET vrijednost=excluded.vrijednost",
                  (kljuc, "" if vrijednost is None else str(vrijednost)))
    _POSTAVKE_KES["ts"] = 0.0


def _ukljuceno():
    env = os.getenv("WHATSAPP_ODLAZAK_ON", "").strip()
    if env:
        return env == "1"
    return str(postavke().get("ukljuceno") or "").strip() == "1"


def _poziv_ukljucen():
    """Upozoravajući poziv ide tek kad ga se izričito uključi (postavka `poziv`=1) I kad je Twilio
    postavljen — Toni 08.12.2026.: „ne uključuj poziv dok ne javim broj”."""
    return str(postavke().get("poziv") or "").strip() == "1" and twilio_poziv.konfiguriran()


def _broj_env(ime, zadano, najmanje=0.0):
    try:
        return max(najmanje, float(os.getenv(ime, str(zadano))))
    except ValueError:
        return zadano


def _poll_sec():
    return _broj_env("WHATSAPP_ODLAZAK_POLL_SEC", 120, 60)


def _tihi_s():
    return _broj_env("WHATSAPP_ODLAZAK_TIHI_MIN", 120) * 60.0


def _upit_valjan_s():
    return _broj_env("WHATSAPP_ODLAZAK_UPIT_SATI", 12) * 3600.0


def _podsjetnik_s():
    return _broj_env("WHATSAPP_ODLAZAK_PODSJETNIK_MIN", 5, 1) * 60.0


def _rn_url():
    return os.getenv("RN_JAVNI_URL", "https://bravel-radni-nalozi.fly.dev").rstrip("/")


def _samo_gb():
    raw = os.getenv("WHATSAPP_ODLAZAK_SAMO_GB", "") or str(postavke().get("samo_gb") or "")
    return {g.strip().lstrip("0") or g.strip()
            for g in raw.replace(";", ",").split(",") if g.strip()}


def zone():
    """Zadane zone + dodatne iz WHATSAPP_ODLAZAK_ZONE (isti naziv zamijeni zadanu)."""
    po_imenu = {z["naziv"].lower(): dict(z) for z in ZADANE_ZONE}
    raw = str(postavke().get("zone") or "") + ";" + os.getenv("WHATSAPP_ODLAZAK_ZONE", "")
    for dio in raw.replace("\n", ";").split(";"):
        if "=" not in dio:
            continue
        naziv, koord = dio.split("=", 1)
        naziv = naziv.strip()
        try:
            brojevi = [float(x) for x in koord.replace(" ", "").split(",") if x]
        except ValueError:
            _log(f"neispravna zona u WHATSAPP_ODLAZAK_ZONE: {naziv!r}")
            continue
        if not naziv or len(brojevi) < 2:
            continue
        r = brojevi[2] if len(brojevi) > 2 else 250
        po_imenu[naziv.lower()] = {"naziv": naziv, "lat": brojevi[0], "lon": brojevi[1], "r": r}
    return list(po_imenu.values())


# ==================== GEOMETRIJA ====================

def _udaljenost_m(la1, lo1, la2, lo2):
    """Haversine, metri."""
    r = 6371000.0
    f1, f2 = math.radians(la1), math.radians(la2)
    df = math.radians(la2 - la1)
    dl = math.radians(lo2 - lo1)
    a = math.sin(df / 2) ** 2 + math.cos(f1) * math.cos(f2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def zona_za(lat, lon, popis=None, rub=0.0):
    """Naziv zone u kojoj je točka (radijus + `rub` metara), ili None."""
    if lat is None or lon is None:
        return None
    for z in (popis if popis is not None else zone()):
        if _udaljenost_m(lat, lon, z["lat"], z["lon"]) <= z["r"] + rub:
            return z["naziv"]
    return None


# ==================== TEKSTOVI (hr / en) ====================

T = {
    "hr": {
        "potvrdeno": "✅ Zabilježeno: kamion {k} vuče prikolicu {p}. Hvala!",
        "bez": "✅ U redu, zabilježeno: kamion {k} vozi bez prikolice.{ostaje} Hvala!",
        "ostaje": " Prikolica {p} ostaje na lokaciji {z}.",
        "upisi_gb": "Upiši broj ili registraciju prikolice koju vučeš (npr. 81 ili ZG 1234 AB) "
                    "ili stisni „Javi Karthicku”.",
        "nepoznata_tablica": "⚠️ Registraciju {r} ne nalazim u popisu vozila. Provjeri je i upiši ponovno "
                             "(broj ili registraciju prikolice) ili stisni „Javi Karthicku”.",
        "tocno": "Prikolica {p} — točno?",
        "gumb_tocno": "Da, točno",
        "gumb_netocno": "Ne",
        "gumb_koord": "Javi Karthicku",
        "javljeno": "✅ Javio sam Karthicku, on će ispraviti prikolicu u sustavu. Ako znaš broj ili registraciju prikolice, slobodno ih upiši ovdje. Hvala!",
        "svoj_kamion": "{k} je tvoj kamion. Upiši broj ili registraciju PRIKOLICE (npr. 81) ili „bez prikolice”.",
        "nije_upisano": "⚠️ Prikolicu {p} nisam uspio zabilježiti (možda broj ne postoji). "
                        "Provjeri broj i upiši ga ponovno.",
        "nepoznato": "Odgovori gumbom ili upiši broj ili registraciju prikolice (npr. 81) ili „bez prikolice”.",
        # Poziv je SAMO UPOZORENJE, bez pitanja i tipki (Toni 08.12.2026.).
        "poziv": "Bravel. Kamion {k} je izašao s lokacije {z}. Provjeri prikolicu i odgovori na WhatsApp poruku.",
        "poziv_hvala": "Hvala. Sretan put!",
    },
    "en": {
        "potvrdeno": "✅ Saved: truck {k} is pulling trailer {p}. Thank you!",
        "bez": "✅ OK, saved: truck {k} is driving without a trailer.{ostaje} Thank you!",
        "ostaje": " Trailer {p} stays at {z}.",
        "upisi_gb": "Type the number or the registration of the trailer you are pulling (e.g. 81 or ZG 1234 AB) "
                    "or press “Tell Karthick”.",
        "nepoznata_tablica": "⚠️ I cannot find registration {r} in the vehicle list. Check it and type it again "
                             "(trailer number or registration) or press “Tell Karthick”.",
        "tocno": "Trailer {p} — correct?",
        "gumb_tocno": "Yes, correct",
        "gumb_netocno": "No",
        "gumb_koord": "Tell Karthick",
        "javljeno": "✅ I told Karthick, he will fix the trailer in the system. If you know the trailer number or registration, just type it here. Thank you!",
        "svoj_kamion": "{k} is your truck. Type the number or registration of the TRAILER (e.g. 81) or “no trailer”.",
        "nije_upisano": "⚠️ I could not save trailer {p} (maybe the number does not exist). "
                        "Check the number and type it again.",
        "nepoznato": "Answer with a button or type the trailer number or registration (e.g. 81) or “no trailer”.",
        "poziv": "Bravel. Truck {k} has left {z}. Check your trailer and answer the WhatsApp message.",
        "poziv_hvala": "Thank you. Have a safe trip!",
    },
}


def _t(jezik, kljuc, **kw):
    j = jezik if jezik in T else "hr"
    return T[j][kljuc].format(**kw)


# ==================== BAZA ====================

_STUPCI = {   # dodani 08.12.2026. (nova verzija) — ALTER na postojećoj tablici
    "ocekivana": "TEXT", "jezik": "TEXT", "poslano": "INTEGER", "zadnje": "REAL",
    "faza": "TEXT", "token": "TEXT", "koord_ime": "TEXT", "koord_tel": "TEXT",
    "predlozena": "TEXT",   # prikolica koju je vozač upisao, čeka „točno?” (faza potvrda)
    "koord_ts": "REAL",     # kad je javljeno Karthicku (10.12.2026.: upit tada ostaje otvoren još sat)
}

# Nakon „Javi Karthicku” upit ostaje otvoren još ovoliko: vozač zna naknadno upisati broj ili
# registraciju (Stipo Lujić 10.12.2026.: „DBL 507” 7 min poslije, pa je završilo na Telegramu).
NAKNADNO_S = 3600
_PORUKE_DANA = 60


def _init_tablice():
    with _db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS odlazak_stanje (
                gb          TEXT PRIMARY KEY,
                zona        TEXT,     -- zona u kojoj je kamion zadnji put viđen (NULL = vani)
                zadnji_upit REAL      -- kad smo zadnji put pitali za ovaj kamion
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS odlazak_upit (
                broj   TEXT PRIMARY KEY,  -- vozačev telefon (385…)
                gb     TEXT,             -- kamion koji je krenuo
                vozac  TEXT,             -- ime vozača kojeg smo pitali
                zona   TEXT,             -- s koje zone je krenuo
                ts     REAL              -- prva poruka
            )
        """)
        c.execute("CREATE TABLE IF NOT EXISTS odlazak_postavke (kljuc TEXT PRIMARY KEY, vrijednost TEXT)")
        # Tekst svake dolazne poruke vozača dok mu je provjera prikolice otvorena (10.12.2026.:
        # prije se nigdje nije bilježilo pa se nije moglo reći što je vozač odgovorio).
        c.execute("""
            CREATE TABLE IF NOT EXISTS odlazak_poruke (
                id     INTEGER PRIMARY KEY AUTOINCREMENT,
                ts     REAL,
                broj   TEXT,     -- samo u bazi, nikad u logu
                gb     TEXT,
                vozac  TEXT,
                zona   TEXT,
                faza   TEXT,     -- faza upita kad je poruka stigla (pitano / ceka_gb / potvrda / koord …)
                tekst  TEXT,
                gumb   INTEGER,
                ishod  TEXT      -- odgovor (obrađeno) | nije_odgovor (poruka ide dalje)
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS odlazak_poruke_gb ON odlazak_poruke(gb, ts)")
        postoje = {r[1] for r in c.execute("PRAGMA table_info(odlazak_upit)").fetchall()}
        for ime, tip in _STUPCI.items():
            if ime not in postoje:
                c.execute(f"ALTER TABLE odlazak_upit ADD COLUMN {ime} {tip}")


def _stanja():
    with _db() as c:
        rows = c.execute("SELECT gb, zona, zadnji_upit FROM odlazak_stanje").fetchall()
    return {r["gb"]: r for r in rows}


def _spremi_stanje(gb, zona, zadnji_upit):
    with _db() as c:
        c.execute(
            "INSERT INTO odlazak_stanje (gb, zona, zadnji_upit) VALUES (?,?,?) "
            "ON CONFLICT(gb) DO UPDATE SET zona=excluded.zona, zadnji_upit=excluded.zadnji_upit",
            (gb, zona, zadnji_upit))


def _postavi_upit(broj, gb, vozac, zona, ocekivana, jezik, koord_ime, koord_tel):
    now = time.time()
    with _db() as c:
        c.execute("DELETE FROM odlazak_upit WHERE broj=?", (broj,))
        c.execute(
            "INSERT INTO odlazak_upit (broj, gb, vozac, zona, ts, ocekivana, jezik, poslano, zadnje, "
            "faza, token, koord_ime, koord_tel) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (broj, gb, vozac, zona, now, ocekivana or "", jezik or "hr", 1, now, "pitano",
             secrets.token_urlsafe(16), koord_ime or "", koord_tel or ""))


def _azuriraj(broj, **polja):
    if not polja:
        return
    with _db() as c:
        c.execute("UPDATE odlazak_upit SET " + ", ".join(f"{k}=?" for k in polja) + " WHERE broj=?",
                  (*polja.values(), broj))


def _dohvati_upit(broj):
    with _db() as c:
        r = c.execute("SELECT * FROM odlazak_upit WHERE broj=?", (broj,)).fetchone()
    if not r:
        return None
    sad = time.time()
    istekao = sad - (r["ts"] or 0) > _upit_valjan_s() or (r["faza"] or "pitano") == "gotovo"
    if r["faza"] == "koord" and sad - (r["koord_ts"] or r["ts"] or 0) > NAKNADNO_S:
        istekao = True           # Karthick javljen prije više od sata → vozač više ne odgovara na ovo
    if istekao:
        _obrisi_upit(broj)
        return None
    return dict(r)


def _zapisi_poruku(broj, upit, tekst, gumb, ishod):
    """Spremi tekst dolazne poruke uz provjeru (ne baca)."""
    try:
        sad = time.time()
        with _db() as c:
            c.execute("INSERT INTO odlazak_poruke (ts, broj, gb, vozac, zona, faza, tekst, gumb, ishod) "
                      "VALUES (?,?,?,?,?,?,?,?,?)",
                      (sad, broj, upit.get("gb"), upit.get("vozac"), upit.get("zona"),
                       upit.get("faza") or "pitano", str(tekst or "")[:1000], 1 if gumb else 0, ishod))
            c.execute("DELETE FROM odlazak_poruke WHERE ts < ?", (sad - _PORUKE_DANA * 86400,))
    except Exception as e:
        _log(f"GB{upit.get('gb')}: poruka vozača nije spremljena ({type(e).__name__}).")


def poruke(gb=None, limit=50):
    """Zadnje poruke vozača uz provjeru prikolice (najnovije prve), bez brojeva telefona."""
    with _db() as c:
        if gb:
            rows = c.execute("SELECT ts, gb, vozac, zona, faza, tekst, gumb, ishod FROM odlazak_poruke "
                             "WHERE gb=? ORDER BY ts DESC LIMIT ?", (str(gb), int(limit))).fetchall()
        else:
            rows = c.execute("SELECT ts, gb, vozac, zona, faza, tekst, gumb, ishod FROM odlazak_poruke "
                             "ORDER BY ts DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def _upit_po_tokenu(token):
    if not token:
        return None
    with _db() as c:
        r = c.execute("SELECT * FROM odlazak_upit WHERE token=?", (str(token),)).fetchone()
    return dict(r) if r else None


def _obrisi_upit(broj):
    with _db() as c:
        c.execute("DELETE FROM odlazak_upit WHERE broj=?", (broj,))


def _fmt_gb(gb):
    """„GB81” — samo za Karthicka i napomene u RN-u."""
    g = str(gb or "").strip()
    return g if (not g or g.upper().startswith("GB")) else f"GB{g}"


def _br(gb):
    """Broj vozila u porukama VOZAČU je bez „GB” (Toni 08.12.2026.: „kamion 363”, „prikolica 81”)."""
    g = str(gb or "").strip()
    return g[2:].strip() if g.upper().startswith("GB") else g


_REG_KES = {}          # gb → (registracija | None, ts)
_REG_KES_S = 600


def zapamti_reg(gb, reg):
    g = _br(gb).lstrip("0") or _br(gb)
    if g:
        _REG_KES[g] = (("".join(ch for ch in str(reg or "").upper() if ch.isalnum()) or None), time.time())


def _reg(gb):
    """Registracija iz Flotinog šifrarnika Garažni brojevi (keš 10 min); None kad je nema."""
    g = _br(gb).lstrip("0") or _br(gb)
    if not g:
        return None
    v = _REG_KES.get(g)
    if v and time.time() - v[1] < _REG_KES_S:
        return v[0]
    reg = None
    try:
        reg = ((_flota_get("/api/flota/registracija", {"gb": g}) or {}) if _flota_get else {}).get("reg")
    except Exception:
        reg = None
    zapamti_reg(g, reg)
    return _REG_KES[g][0]


def _gb_za_tablicu(tekst):
    """Vozač je upisao registraciju → GB iz šifrarnika (samo kad je jednoznačno)."""
    try:
        return ((_flota_get("/api/flota/registracija", {"reg": tekst}) or {}) if _flota_get else {}).get("gb")
    except Exception:
        return None


def fmt_reg(reg):
    """„ZG1234AB” → „ZG 1234 AB” (skupine slova i brojki)."""
    r = "".join(ch for ch in str(reg or "").upper() if ch.isalnum())
    if not r:
        return ""
    dijelovi, tren = [], r[0]
    for ch in r[1:]:
        if ch.isdigit() == tren[-1].isdigit():
            tren += ch
        else:
            dijelovi.append(tren)
            tren = ch
    return " ".join(dijelovi + [tren])


def _vozilo(gb):
    """Broj vozila za poruku vozaču: „363 (ZG 1234 AB)”, ili samo „363” kad registracije nema
    (Toni 08.12.2026.: vozači ne znaju garažne brojeve)."""
    reg = _reg(gb)
    return f"{_br(gb)} ({fmt_reg(reg)})" if reg else _br(gb)


_SLOVA = {
    "hr": {"A": "a", "B": "be", "C": "ce", "Č": "če", "Ć": "će", "D": "de", "Đ": "đe", "E": "e", "F": "ef",
           "G": "ge", "H": "ha", "I": "i", "J": "je", "K": "ka", "L": "el", "M": "em", "N": "en", "O": "o",
           "P": "pe", "Q": "ku", "R": "er", "S": "es", "Š": "eš", "T": "te", "U": "u", "V": "ve",
           "W": "dvostruko ve", "X": "iks", "Y": "ipsilon", "Z": "ze", "Ž": "že"},
}
_ZNAMENKE = {"hr": ["nula", "jedan", "dva", "tri", "četiri", "pet", "šest", "sedam", "osam", "devet"],
             "en": ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]}


def reg_govor(reg, jezik="hr"):
    """Registracija za glas, slovo po slovo i znamenka po znamenka: „ze, ge, jedan, dva, …”."""
    j = "en" if jezik == "en" else "hr"
    r = "".join(ch for ch in str(reg or "").upper() if ch.isalnum())
    out = []
    for ch in r:
        if ch.isdigit():
            out.append(_ZNAMENKE[j][int(ch)])
        else:
            out.append(_SLOVA.get(j, {}).get(ch, ch))
    return ", ".join(out)


def vozilo_govor(gb, jezik="hr"):
    """„363, registracija ze, ge, jedan, …” — za glasovni poziv."""
    reg = _reg(gb)
    if not reg:
        return _gb_govor(gb)
    return f"{_gb_govor(gb)}, {'registration' if jezik == 'en' else 'registracija'} {reg_govor(reg, jezik)}"


def _isti_gb(a, b):
    return bool(a) and bool(b) and (str(a).strip().lstrip("0") or "0") == (str(b).strip().lstrip("0") or "0")


# ==================== SCHEDULER ====================

_zadnji_poll = 0.0
_zadnji_podsjetnik = 0.0


def tick():
    """Pozvati često (iz check_reminders). Ne blokira — teški dio ide u nit."""
    global _zadnji_poll, _zadnji_podsjetnik
    if not _ukljuceno():
        return
    now = time.time()
    if now - _zadnji_podsjetnik >= 30:
        _zadnji_podsjetnik = now
        threading.Thread(target=obradi_podsjetnike, daemon=True).start()
    if now - _zadnji_poll < _poll_sec():
        return
    _zadnji_poll = now
    threading.Thread(target=obradi_ciklus, daemon=True).start()


def obradi_ciklus(pozicije=None):
    """Jedan prolaz: otkrij kamione koji su izašli iz zone i pitaj vozača za prikolicu.
    Best-effort; nikad ne baca."""
    if _db is None:
        return
    if pozicije is None:
        try:
            pozicije = mobilisis.all_positions()
        except Exception as e:
            monitoring.warning(f"Odlazak: pozicije nedostupne: {e}", source="wa_odlazak")
            return
    try:
        popis_zona = zone()
        samo = _samo_gb()
        tihi = _tihi_s()
        now = time.time()
        stanja = _stanja()
        for p in pozicije:
            gb = str(p.get("gb") or "").strip()
            lat, lon = p.get("lat"), p.get("lon")
            if not gb or lat is None or lon is None:
                continue
            if samo and (gb.lstrip("0") or gb) not in samo:
                continue
            prosli = stanja.get(gb)
            bila = prosli["zona"] if prosli else None
            zadnji_upit = prosli["zadnji_upit"] if prosli else None

            if bila:
                # Bio u zoni: je li još unutra (s histerezom, da rub ne okida)?
                if zona_za(lat, lon, popis_zona, rub=_HISTEREZA_M):
                    sad = zona_za(lat, lon, popis_zona)
                    if sad and sad != bila:          # prešao u drugu (blisku) zonu
                        _spremi_stanje(gb, sad, zadnji_upit)
                    continue
                # IZAŠAO iz zone.
                if zadnji_upit is None or now - zadnji_upit >= tihi:
                    poslano = _posalji_upit(gb, bila)
                    _spremi_stanje(gb, None, now if poslano else zadnji_upit)
                else:
                    _log(f"GB{gb} izašao iz '{bila}' — nedavno pitan, preskačem.")
                    _spremi_stanje(gb, None, zadnji_upit)
                continue

            # Bio vani (ili prvi put viđen): ulazak u zonu samo zapamti.
            # Prvi put viđen kamion izvan zone se ne pita (nismo vidjeli izlazak).
            sad = zona_za(lat, lon, popis_zona)
            if prosli is None or sad:
                _spremi_stanje(gb, sad, zadnji_upit)
    except Exception as e:
        monitoring.error("Odlazak: ciklus", source="wa_odlazak", exc=e)


def _podaci_izlaza(gb):
    """Flota OS: vozač, telefon, jezik, očekivana prikolica, koordinator. Rezerva za stariju
    Flotu: zadnji vozač + WHATSAPP_DRIVERS."""
    odg = _flota_get("/api/flota/izlaz-provjera", {"gb": gb}) or {}
    if "pitaj" not in odg:
        z = _flota_get("/api/flota/zadnji-vozac", {"gb": gb}) or {}
        odg = {"vozac": z.get("vozac"), "pitaj": True, "jezik": "hr", "prikolica": None,
               "koordinator": {}}
    if odg.get("vozac") and not odg.get("telefon") and _telefon_za_ime:
        odg["telefon"] = _telefon_za_ime(odg["vozac"])
    if "kamion_reg" in odg:            # Flota već šalje registracije → bez dodatnog upita
        zapamti_reg(gb, odg.get("kamion_reg"))
        if odg.get("prikolica"):
            zapamti_reg(odg["prikolica"], odg.get("prikolica_reg"))
    return odg


def _komponente(jezik, ime, gb, zona, prikolica):
    par = [ime, _vozilo(gb), zona] + ([_vozilo(prikolica)] if prikolica else [])
    return [{"type": "body", "parameters": [{"type": "text", "text": str(v)} for v in par]}]


def _posalji_predlozak(broj, jezik, vozac, gb, zona, prikolica):
    ime = vozac.split()[0] if vozac and vozac.split() else (vozac or "")
    return whatsapp.send_template(
        broj, PREDLOZAK if prikolica else PREDLOZAK_NOVA, "en" if jezik == "en" else "hr",
        components=_komponente(jezik, ime, gb, zona, prikolica))


def _posalji_upit(gb, zona):
    """Vozaču kamiona pošalji provjeru prikolice. Vrati True ako je poslano."""
    odg = _podaci_izlaza(gb)
    if not odg.get("pitaj", True):
        _log(f"GB{gb}: ne pitam ({odg.get('razlog') or 'Flota kaže ne'}).")
        return False
    vozac = odg.get("vozac")
    if not vozac:
        _log(f"GB{gb}: nema vozača (Flota OS) — preskačem.")
        return False
    broj = "".join(ch for ch in str(odg.get("telefon") or "") if ch.isdigit())
    if not broj:
        _log(f"GB{gb}: vozač nema broj telefona (Flota imenik / kontakt) — preskačem.")
        return False
    jezik = "en" if odg.get("jezik") == "en" else "hr"
    prikolica = str(odg.get("prikolica") or "").strip() or None
    res = _posalji_predlozak(broj, jezik, vozac, gb, zona, prikolica)
    if res.get("ok"):
        k = odg.get("koordinator") or {}
        _postavi_upit(broj, str(gb), vozac, zona, prikolica, jezik, k.get("ime"), k.get("telefon"))
        _log(f"GB{gb}: provjera prikolice poslana (izlazak s '{zona}', očekivana {prikolica or '—'}).")
        return True
    _log(f"GB{gb}: slanje provjere prikolice nije uspjelo: {res.get('data')}")
    return False


def obradi_podsjetnike():
    """Bez odgovora: ponovi poruku svakih 5 min (ukupno 3), pa poziv / javi koordinatoru."""
    if _db is None:
        return
    try:
        with _db() as c:
            redovi = [dict(r) for r in c.execute(
                "SELECT * FROM odlazak_upit WHERE COALESCE(faza,'pitano') IN ('pitano','zvano')").fetchall()]
        now = time.time()
        korak = _podsjetnik_s()
        for u in redovi:
            if now - (u["ts"] or 0) > _upit_valjan_s():
                _obrisi_upit(u["broj"])
                continue
            poslano = u.get("poslano") or 1
            proslo = now - (u.get("zadnje") or u["ts"] or now)
            if u.get("faza") == "zvano":
                if proslo >= 2 * korak:          # ni nakon upozoravajućeg poziva nema odgovora → koordinator
                    _javi_koordinatoru(u, f"no answer (WhatsApp ×{_MAX_PORUKA} + warning call)")
                    _obrisi_upit(u["broj"])
                continue
            if proslo < korak:
                continue
            if poslano < _MAX_PORUKA:
                res = _posalji_predlozak(u["broj"], u.get("jezik"), u["vozac"], u["gb"], u["zona"],
                                         u.get("ocekivana") or None)
                _azuriraj(u["broj"], poslano=poslano + 1, zadnje=now)
                _log(f"GB{u['gb']}: podsjetnik {poslano + 1}/{_MAX_PORUKA} "
                     f"{'poslan' if res.get('ok') else 'NIJE poslan'}.")
                continue
            # _MAX_PORUKA poruka bez odgovora → upozoravajući poziv (ako je uključen), inače koordinator.
            # Odgovor i dalje stiže na WhatsApp; poziv samo upozori vozača.
            if _poziv_ukljucen() and _nazovi(u):
                _azuriraj(u["broj"], faza="zvano", zadnje=now)
            else:
                _javi_koordinatoru(u, f"no answer ({_MAX_PORUKA} WhatsApp messages)")
                _obrisi_upit(u["broj"])
    except Exception as e:
        monitoring.error("Odlazak: podsjetnici", source="wa_odlazak", exc=e)


# ==================== POZIV (Twilio) ====================

def _poziv_tekst(u):
    """Upozorenje bez pitanja: „Bravel. Kamion 372 je izašao s lokacije Radiona. Provjeri prikolicu…”."""
    j = u.get("jezik") or "hr"
    return _t(j, "poziv", k=vozilo_govor(u["gb"], j), z=u["zona"])


def _gb_govor(gb):
    """Glas čita samo broj („GB372” → „372”)."""
    return str(gb or "").strip().upper().removeprefix("GB")


def _nazovi(u):
    if str(postavke().get("poziv_nacin") or "").strip() == "agent":   # AI razgovor (glasovni_agent)
        import glasovni_agent
        return glasovni_agent.nazovi_vozaca(u)
    twiml = twilio_poziv.twiml_upozorenje(u.get("jezik") or "hr", _poziv_tekst(u))
    res = twilio_poziv.nazovi(u["broj"], twiml)
    _log(f"GB{u['gb']}: upozoravajući poziv vozaču {'krenuo' if res.get('ok') else 'NIJE uspio'}.")
    return res.get("ok")


def twilio_odgovor(token, tipka):
    """Poziv više nema tipki (Toni 08.12.2026.) — stari Gather ili slučajna tipka samo dobije „Hvala”,
    ništa se ne bilježi; odgovor ide preko WhatsAppa."""
    u = _upit_po_tokenu(token)
    j = (u or {}).get("jezik") or "hr"
    return twilio_poziv.twiml_reci(j, _t(j, "poziv_hvala"))


# ==================== KOORDINATOR (Karthick) ====================

def _javi_koordinatoru(u, odgovor):
    """Koordinator prikolica dobije poruku na engleskom s linkom na RN Prikapčanje."""
    tel = "".join(ch for ch in str(u.get("koord_tel") or "") if ch.isdigit())
    tekst_sustav = _fmt_gb(u.get("ocekivana")) if u.get("ocekivana") else "none"
    if not tel:
        _log(f"GB{u['gb']}: koordinator nema broj — ne mogu javiti ({odgovor}).")
        monitoring.warning(f"Odlazak: koordinator prikolica nema broj (GB{u['gb']}, {odgovor})",
                           source="wa_odlazak")
        return False
    res = whatsapp.send_template(tel, PREDLOZAK_KOORD, "en", components=[{
        "type": "body", "parameters": [{"type": "text", "text": str(v)} for v in (
            _fmt_gb(u["gb"]), u["zona"], u.get("vozac") or "?", tekst_sustav, odgovor,
            f"{_rn_url()}/prikapcanje")]}])
    _log(f"GB{u['gb']}: koordinatoru {'javljeno' if res.get('ok') else 'NIJE javljeno'} ({odgovor}).")
    return bool(res.get("ok"))


# ==================== ODGOVOR VOZAČA ====================

_BEZ = {"bez prikolice", "bez", "nema", "nemam", "ništa", "nista", "-", "ne", "solo",
        "bez prikolice.", "nijedna", "nijednu", "no trailer", "without trailer", "none"}
_DA = {"da", "yes", "da, prikopčao sam", "da prikopčao sam", "imam", "ok da"}
_DRUGA = {"druga prikolica", "druga", "drugu", "other trailer", "different trailer", "other"}
_KOORD = {"javi karthicku", "tell karthick", "karthick", "__koord__"}
_TOCNO = {"__tocno__", "da, točno", "da točno", "yes, correct", "yes correct", "točno", "tocno", "correct"}
_NETOCNO = {"__netocno__", "ne", "no", "nije", "netočno", "netocno", "wrong"}


def parse_prikolica(tekst):
    """„81", „GB 81", „gb81", „prikolica 81" → '81'; inače None."""
    t = " ".join(str(tekst or "").lower().split())
    for prefiks in ("prikolica", "prikolicu", "šlepa", "slepa", "šlepu", "slepu", "trailer"):
        if t.startswith(prefiks):
            t = t[len(prefiks):].strip()
    if t.startswith("gb"):
        t = t[2:].strip()
    t = t.replace(" ", "").strip(".")
    if t and t.isdigit() and len(t) <= 5:
        return t
    return None


def _je_tablica(tekst):
    """Liči li tekst na registarsku tablicu (npr. „ZG 1234-AB", „DBL-AB 123")."""
    t = "".join(ch for ch in str(tekst or "").upper() if ch not in " -.")
    if not (5 <= len(t) <= 10) or not t.isalnum() or not t[0].isalpha():
        return False
    return any(ch.isdigit() for ch in t) and len(str(tekst).split()) <= 3


def _paljenje_ceka(frm):
    """Ima li vozač otvoreni upit o PALJENJU (tad „Da/Ne" pripada njemu, ne ovom upitu)."""
    try:
        import whatsapp_paljenje
        return bool(whatsapp_paljenje._dohvati_upit(frm))
    except Exception:
        return False


def _norm(tekst):
    return " ".join(str(tekst or "").lower().split()).strip(" .!")


def lici_na_odgovor(frm, tekst, gumb=False, faza=None):
    """Upit o prikolici smije „pojesti" SAMO poruku koja liči na odgovor: gumb, garažni broj,
    tablica, „da”/„druga”/„bez prikolice”. Sve ostalo ide dalje normalno (tjedni pregled
    07.12.2026.). „Da”/„Ne” utipkani dok čeka i upit o PALJENJU pripadaju paljenju.
    Nakon „Javi Karthicku” (faza koord) vrijedi samo broj ili registracija prikolice."""
    low = _norm(tekst)
    if parse_prikolica(tekst) or _je_tablica(tekst):
        return True
    if faza == "koord":
        return False
    if low in _DRUGA or low in _KOORD or low in ("__tocno__", "__netocno__"):
        return True
    if low in _TOCNO:
        return True
    if low in _DA or low in _BEZ:
        if gumb:
            return True
        return not (low in ("da", "ne") and _paljenje_ceka(frm))
    return False


def _tekst_poruke(msg):
    """(tekst, je_gumb) ili (None, False) za sliku/dokument/…"""
    tip = msg.get("type")
    if tip == "button":
        b = msg.get("button") or {}
        return (b.get("text") or b.get("payload") or ""), True
    if tip == "interactive":
        inter = msg.get("interactive") or {}
        br = inter.get("button_reply") or {}
        if str(br.get("id") or "").startswith("mozak_"):
            return None, False      # gumb koji je poslao mozak (whatsapp_mozak) — nije odgovor o prikolici
        if br.get("id") == "prikolica_koord":
            return "__koord__", True
        if br.get("id") == "prikolica_tocno":
            return "__tocno__", True
        if br.get("id") == "prikolica_netocno":
            return "__netocno__", True
        return (br.get("title") or br.get("id")
                or (inter.get("list_reply") or {}).get("title") or ""), True
    if tip == "text":
        return (msg.get("text") or {}).get("body", ""), False
    return None, False


def obradi_odgovor(frm, ime, msg):
    """Ako za ovaj broj stoji otvoreni upit o prikolici, obradi odgovor i vrati
    True (poruka je „potrošena"). Inače False (ide dalje)."""
    if _db is None:
        return False
    try:
        upit = _dohvati_upit(frm)
    except Exception as e:
        monitoring.warning(f"Odlazak: čitanje upita: {e}", source="wa_odlazak")
        return False
    if not upit:
        return False
    tekst, gumb = _tekst_poruke(msg)
    if tekst is None or not lici_na_odgovor(frm, tekst, gumb, upit.get("faza")):
        if tekst is not None:
            _zapisi_poruku(frm, upit, tekst, gumb, "nije_odgovor")
        return False   # nije odgovor na upit — upit ostaje otvoren, poruka ide dalje
    _zapisi_poruku(frm, upit, tekst, gumb, "odgovor")
    try:
        _rijesi(frm, upit, tekst)
    except Exception as e:
        monitoring.error("Odlazak: obrada odgovora", source="wa_odlazak", exc=e)
    return True


def _upisi(vrsta, prikolica, upit, lokacija=None, napomena=""):
    telo = {"prikolica_gb": str(prikolica), "vrsta": vrsta, "kamion_gb": str(upit["gb"]),
            "vozac": upit["vozac"], "napomena": napomena}
    if lokacija:
        telo["lokacija"] = lokacija
    return (_flota_post("/api/flota/prikapcanje", telo) or {}).get("ok")


def _rijesi(frm, upit, tekst, kanal="WhatsApp"):
    gb, zona = upit["gb"], upit["zona"]
    j = upit.get("jezik") or "hr"
    ocek = (upit.get("ocekivana") or "").strip() or None
    low = _norm(tekst)
    prikolica = parse_prikolica(tekst)
    javi = kanal == "WhatsApp"
    napomena = f"{kanal}: vozač pri izlasku s lokacije {zona}"

    def posalji(t):
        if javi:
            whatsapp.send_text(frm, t)

    if low in _KOORD:
        ok = _javi_koordinatoru(upit, "driver says: DIFFERENT trailer, needs check")
        if ok:   # upit ostaje otvoren još NAKNADNO_S — vozač zna naknadno upisati broj/registraciju
            _azuriraj(frm, faza="koord", koord_ts=time.time(), predlozena="")
        else:
            _obrisi_upit(frm)
        posalji(_t(j, "javljeno") if ok else _t(j, "upisi_gb"))
        return

    # Naknadni odgovor nakon „Javi Karthicku”: upiše se odmah (bez „točno?”), Karthick dobije
    # obavijest da je vozač javio i da samo potvrdi.
    naknadno = upit.get("faza") == "koord" or bool(upit.get("koord_ts"))

    def pitaj_ponovno(t):
        _azuriraj(frm, faza="ceka_gb", predlozena="")
        if javi:
            whatsapp.send_buttons(frm, t, [("prikolica_koord", _t(j, "gumb_koord"))])

    # Vozač je upisao prikolicu pa dobio „Prikolica 81 (ZG 5678 CD) — točno?” (Toni 08.12.2026.).
    potvrdeno = False
    if upit.get("faza") == "potvrda" and upit.get("predlozena"):
        if low in _TOCNO or low in _DA or tekst == "__DA__":
            prikolica, potvrdeno = upit["predlozena"], True
        elif low in _NETOCNO:
            pitaj_ponovno(_t(j, "upisi_gb"))
            return

    if not prikolica and _je_tablica(tekst) and low not in _BEZ and low not in _DA:
        # Vozač je upisao REGISTRACIJU (ne zna garažni broj) → GB iz šifrarnika, dalje sve po GB-u.
        prikolica = _gb_za_tablicu(tekst)
        if not prikolica:
            pitaj_ponovno(_t(j, "nepoznata_tablica", r=fmt_reg(tekst)))
            return
        zapamti_reg(prikolica, tekst)
    upisao = bool(prikolica) and not potvrdeno and not naknadno   # broj/registracija iz teksta → prvo „točno?”
    if naknadno and prikolica:
        napomena += " — vozač javio nakon „Javi Karthicku”, Karthick potvrdi"

    if prikolica and _isti_gb(prikolica, gb):
        posalji(_t(j, "svoj_kamion", k=_vozilo(gb)))
        return

    if (low in _DA or tekst == "__DA__") and not potvrdeno:
        if not ocek:            # sustav ne zna koju → neka upiše broj
            _azuriraj(frm, faza="ceka_gb")
            if javi:
                whatsapp.send_buttons(frm, _t(j, "upisi_gb"),
                                      [("prikolica_koord", _t(j, "gumb_koord"))])
            return
        prikolica = ocek

    if low in _DRUGA:
        _azuriraj(frm, faza="ceka_gb")
        whatsapp.send_buttons(frm, _t(j, "upisi_gb"), [("prikolica_koord", _t(j, "gumb_koord"))])
        return

    if prikolica and upisao and not _isti_gb(prikolica, ocek):
        _azuriraj(frm, faza="potvrda", predlozena=str(prikolica))
        if javi:
            whatsapp.send_buttons(frm, _t(j, "tocno", p=_vozilo(prikolica)),
                                  [("prikolica_tocno", _t(j, "gumb_tocno")),
                                   ("prikolica_netocno", _t(j, "gumb_netocno"))])
        return

    if prikolica:
        # Druga prikolica od one koju sustav zna → stara ostaje na parkingu s kojeg je krenuo.
        if ocek and not _isti_gb(ocek, prikolica):
            _upisi("otkaceno", ocek, upit, lokacija=zona,
                   napomena=f"{napomena} — vozač uzeo drugu prikolicu ({_fmt_gb(prikolica)})")
        if _upisi("prikaceno", prikolica, upit, napomena=napomena):
            _obrisi_upit(frm)
            try:   # paljenje (#469) zna da kamion ima prikolicu → ne pita ga pri svakom paljenju
                import whatsapp_paljenje
                whatsapp_paljenje.zapamti_prikolicu(gb, prikolica)
            except Exception:
                pass
            posalji(_t(j, "potvrdeno", k=_vozilo(gb), p=_vozilo(prikolica)))
            if naknadno:
                _javi_koordinatoru(upit, f"UPDATE: driver wrote “{str(tekst).strip()[:40]}” → "
                                         f"saved {_fmt_gb(prikolica)} on {_fmt_gb(gb)}, please just confirm")
        else:
            _log(f"GB{gb}: upis prikolice {prikolica} nije uspio.")
            monitoring.warning(f"Odlazak: upis prikolice GB{prikolica} na GB{gb} nije uspio",
                               source="wa_odlazak")
            posalji(_t(j, "nije_upisano", p=_br(prikolica)))
        return

    if low in _BEZ or tekst == "__BEZ__":
        ostaje = ""
        if ocek:
            _upisi("otkaceno", ocek, upit, lokacija=zona, napomena=f"{napomena} — vozi bez prikolice")
            ostaje = _t(j, "ostaje", p=_vozilo(ocek), z=zona)
        _obrisi_upit(frm)
        try:
            import whatsapp_paljenje
            whatsapp_paljenje.zapamti_prikolicu(gb, None)
        except Exception:
            pass
        posalji(_t(j, "bez", k=_vozilo(gb), ostaje=ostaje))
        _log(f"GB{gb}: vozač javio da vozi bez prikolice.")
        return

    posalji(_t(j, "nepoznato"))
