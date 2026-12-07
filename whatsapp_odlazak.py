"""WhatsApp upit vozaču pri ODLASKU s baze: koje priključno vozilo vuče?

Veljko 28.11.2026. (#458): „svaki vozač prilikom napuštanja lokacije BRAVEL parking
(Pevex), Parking Apital, BREZANI radiona (BRAVEL) i Radiona Bravel mora upisati koje
priključno vozilo vuče — da dobije obavijest i dijaloški okvir".

Scheduler prati GPS pozicije svih kamiona (Mobilisis). Kad kamion koji je stajao
UNUTAR jedne od baza (krug oko lokacije) izađe VAN kruga, ZADNJEM vozaču tog kamiona
(Flota OS /api/flota/zadnji-vozac) ide predložak `prikolica_odlazak`:

    „Bok Ivan, kamion GB363 je krenuo s lokacije Radiona Bravel. Koje priključno
     vozilo vučeš? Upiši garažni broj prikolice (npr. 81)."   [Bez prikolice]

Odgovor (broj prikolice ili „bez prikolice") se upisuje u DNEVNIK PRIKAPČANJA
Radnih naloga (preko Flote OS, POST /api/flota/prikapcanje — jedna evidencija za
obje aplikacije; prethodnu prikolicu tog kamiona Radni nalozi otkače sami).
„Bez prikolice" ne upisuje ništa (ne otkačujemo naslijepo).

SIGURNOST / TROŠAK: svaka poruka je naplativi predložak → cijela funkcija je iza
prekidača WHATSAPP_ODLAZAK_ON=1 (default OFF) i javlja se najviše jednom u
WHATSAPP_ODLAZAK_TIHI_MIN po kamionu (prolazak pokraj baze, skretanje na pumpu i
povratak ne smiju spamati vozača).

Baze: zadane koordinate iz baze lokacija Flote OS (data/lokacije.json). „Parking
Apital" tamo NE postoji, pa ga (i bilo koju drugu bazu) treba dodati u
WHATSAPP_ODLAZAK_ZONE: 'Naziv=lat,lon[,radijus_m]; Drugi=lat,lon' — dodaje se na
zadane (isti naziv zamijeni zadanu).

Postavke (env):
  WHATSAPP_ODLAZAK_ON         "1" = uključeno (default off)
  WHATSAPP_ODLAZAK_POLL_SEC   razmak provjere pozicija (default 120 s)
  WHATSAPP_ODLAZAK_TIHI_MIN   min. razmak upita po kamionu (default 180 min)
  WHATSAPP_ODLAZAK_UPIT_SATI  koliko dugo vrijedi otvoreni upit (default 12 h)
  WHATSAPP_ODLAZAK_ZONE       dodatne baze (vidi gore)
  WHATSAPP_ODLAZAK_SAMO_GB    (test) samo ovi GB-ovi, zarezom; prazno = svi
"""

import math
import os
import threading
import time

import mobilisis
import monitoring
import whatsapp

PREDLOZAK = "prikolica_odlazak"

# Zadane baze — koordinate iz Flota OS baze lokacija (data/lokacije.json).
# Radijus je namjerno malen (parkinzi su poligoni od ~100 m); izlazak se broji tek
# kad kamion bude dalje od radijus + _HISTEREZA_M, da GPS skakanje na rubu ne okida.
ZADANE_ZONE = [
    {"naziv": "BRAVEL parking (Pevex)", "lat": 45.8809, "lon": 16.3899, "r": 250},
    {"naziv": "BREZANI radiona (BRAVEL)", "lat": 45.9220, "lon": 16.3348, "r": 250},
    {"naziv": "Radiona Bravel", "lat": 45.8758, "lon": 16.4142, "r": 250},
]
_HISTEREZA_M = 150


def _log(msg):
    print(f"[wa_odlazak] {msg}", flush=True)


# ---- injektirane ovisnosti iz main.py (da izbjegnemo kružni import) ----
_db = None             # tvornica konekcija (main.db)
_flota_get = None      # main._flota_os_get(path, params) -> dict
_flota_post = None     # main._flota_os_post(path, telo) -> dict
_telefon_za_ime = None  # whatsapp_paljenje._telefon_za_ime(ime) -> broj | None


def konfiguriraj(db_factory, flota_get, flota_post, telefon_za_ime):
    """Pozvati JEDNOM iz main.py nakon inicijalizacije baze i Flota OS helpera."""
    global _db, _flota_get, _flota_post, _telefon_za_ime
    _db = db_factory
    _flota_get = flota_get
    _flota_post = flota_post
    _telefon_za_ime = telefon_za_ime
    _init_tablice()


# ==================== POSTAVKE ====================

def _ukljuceno():
    return os.getenv("WHATSAPP_ODLAZAK_ON", "").strip() == "1"


def _broj_env(ime, zadano, najmanje=0.0):
    try:
        return max(najmanje, float(os.getenv(ime, str(zadano))))
    except ValueError:
        return zadano


def _poll_sec():
    return _broj_env("WHATSAPP_ODLAZAK_POLL_SEC", 120, 60)


def _tihi_s():
    return _broj_env("WHATSAPP_ODLAZAK_TIHI_MIN", 180) * 60.0


def _upit_valjan_s():
    return _broj_env("WHATSAPP_ODLAZAK_UPIT_SATI", 12) * 3600.0


def _samo_gb():
    raw = os.getenv("WHATSAPP_ODLAZAK_SAMO_GB", "")
    return {g.strip().lstrip("0") or g.strip()
            for g in raw.replace(";", ",").split(",") if g.strip()}


def zone():
    """Zadane baze + dodatne iz WHATSAPP_ODLAZAK_ZONE (isti naziv zamijeni zadanu)."""
    po_imenu = {z["naziv"].lower(): dict(z) for z in ZADANE_ZONE}
    raw = os.getenv("WHATSAPP_ODLAZAK_ZONE", "")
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
    """Naziv baze u kojoj je točka (radijus + `rub` metara), ili None."""
    if lat is None or lon is None:
        return None
    for z in (popis if popis is not None else zone()):
        if _udaljenost_m(lat, lon, z["lat"], z["lon"]) <= z["r"] + rub:
            return z["naziv"]
    return None


# ==================== BAZA ====================

def _init_tablice():
    with _db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS odlazak_stanje (
                gb          TEXT PRIMARY KEY,
                zona        TEXT,     -- baza u kojoj je kamion zadnji put viđen (NULL = vani)
                zadnji_upit REAL      -- kad smo zadnji put pitali za ovaj kamion
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS odlazak_upit (
                broj   TEXT PRIMARY KEY,  -- vozačev telefon (385…)
                gb     TEXT,             -- kamion koji je krenuo
                vozac  TEXT,             -- ime vozača kojeg smo pitali
                zona   TEXT,             -- s koje baze je krenuo
                ts     REAL
            )
        """)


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


def _postavi_upit(broj, gb, vozac, zona):
    with _db() as c:
        c.execute(
            "INSERT INTO odlazak_upit (broj, gb, vozac, zona, ts) VALUES (?,?,?,?,?) "
            "ON CONFLICT(broj) DO UPDATE SET gb=excluded.gb, vozac=excluded.vozac, "
            "zona=excluded.zona, ts=excluded.ts",
            (broj, gb, vozac, zona, time.time()))


def _dohvati_upit(broj):
    with _db() as c:
        r = c.execute("SELECT broj, gb, vozac, zona, ts FROM odlazak_upit WHERE broj=?",
                      (broj,)).fetchone()
    if not r:
        return None
    if time.time() - (r["ts"] or 0) > _upit_valjan_s():
        _obrisi_upit(broj)
        return None
    return r


def _obrisi_upit(broj):
    with _db() as c:
        c.execute("DELETE FROM odlazak_upit WHERE broj=?", (broj,))


def _fmt_gb(gb):
    g = str(gb or "").strip()
    return g if (not g or g.upper().startswith("GB")) else f"GB{g}"


# ==================== SCHEDULER ====================

_zadnji_poll = 0.0


def tick():
    """Pozvati često (iz check_reminders). Ne blokira — teški dio ide u nit."""
    global _zadnji_poll
    if not _ukljuceno():
        return
    now = time.time()
    if now - _zadnji_poll < _poll_sec():
        return
    _zadnji_poll = now
    threading.Thread(target=obradi_ciklus, daemon=True).start()


def obradi_ciklus(pozicije=None):
    """Jedan prolaz: otkrij kamione koji su izašli iz baze i pitaj vozača za
    prikolicu. Best-effort; nikad ne baca."""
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
                # Bio u bazi: je li još unutra (s histerezom, da rub ne okida)?
                if zona_za(lat, lon, popis_zona, rub=_HISTEREZA_M):
                    sad = zona_za(lat, lon, popis_zona)
                    if sad and sad != bila:          # prešao u drugu (blisku) bazu
                        _spremi_stanje(gb, sad, zadnji_upit)
                    continue
                # IZAŠAO iz baze.
                if zadnji_upit is None or now - zadnji_upit >= tihi:
                    poslano = _posalji_upit(gb, bila)
                    _spremi_stanje(gb, None, now if poslano else zadnji_upit)
                else:
                    _log(f"GB{gb} izašao iz '{bila}' — nedavno pitan, preskačem.")
                    _spremi_stanje(gb, None, zadnji_upit)
                continue

            # Bio vani (ili prvi put viđen): ulazak u bazu samo zapamti.
            # Prvi put viđen kamion izvan baze se ne pita (nismo vidjeli odlazak).
            sad = zona_za(lat, lon, popis_zona)
            if prosli is None or sad:
                _spremi_stanje(gb, sad, zadnji_upit)
    except Exception as e:
        monitoring.error("Odlazak: ciklus", source="wa_odlazak", exc=e)


def _posalji_upit(gb, zona):
    """Zadnjem vozaču kamiona pošalji predložak. Vrati True ako je poslano."""
    odg = _flota_get("/api/flota/zadnji-vozac", {"gb": gb}) or {}
    vozac = odg.get("vozac")
    if not vozac:
        _log(f"GB{gb}: nema zadnjeg vozača (Flota OS) — preskačem.")
        return False
    broj = _telefon_za_ime(vozac) if _telefon_za_ime else None
    if not broj:
        _log(f"GB{gb}: vozač nema WhatsApp broj (WHATSAPP_DRIVERS) — preskačem.")
        return False
    ime_kratko = vozac.split()[0] if vozac.split() else vozac
    res = whatsapp.send_template(
        broj, PREDLOZAK, "hr",
        components=[{"type": "body", "parameters": [
            {"type": "text", "text": ime_kratko},
            {"type": "text", "text": _fmt_gb(gb)},
            {"type": "text", "text": zona},
        ]}])
    if res.get("ok"):
        _postavi_upit(broj, gb, vozac, zona)
        _log(f"GB{gb}: upit o prikolici poslan (odlazak s '{zona}').")
        return True
    _log(f"GB{gb}: slanje upita o prikolici nije uspjelo: {res.get('data')}")
    return False


# ==================== ODGOVOR VOZAČA ====================

_BEZ = {"bez prikolice", "bez", "nema", "nemam", "ništa", "nista", "-", "ne", "solo",
        "bez prikolice.", "nijedna", "nijednu"}


def parse_prikolica(tekst):
    """„81", „GB 81", „gb81", „prikolica 81" → '81'; inače None."""
    t = " ".join(str(tekst or "").lower().split())
    for prefiks in ("prikolica", "prikolicu", "šlepa", "slepa", "šlepu", "slepu"):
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


def lici_na_odgovor(frm, tekst):
    """Upit o prikolici smije „pojesti" SAMO poruku koja liči na odgovor: garažni broj,
    tablica ili „bez prikolice". Sve ostalo (potvrda paljenja, račun, pitanje…) ide
    dalje normalno (tjedni pregled 07.12.2026.: prije je 12 h gutao SVE poruke)."""
    low = " ".join(str(tekst or "").lower().split()).strip(" .!")
    if parse_prikolica(tekst) or _je_tablica(tekst):
        return True
    if low in _BEZ:
        # „ne" je i odgovor na upit o paljenju — tad ga prepusti paljenju.
        return not (low == "ne" and _paljenje_ceka(frm))
    return False


def _tekst_poruke(msg):
    tip = msg.get("type")
    if tip == "button":
        return (msg.get("button") or {}).get("text", "")
    if tip == "interactive":
        inter = msg.get("interactive") or {}
        return ((inter.get("button_reply") or {}).get("title")
                or (inter.get("button_reply") or {}).get("id")
                or (inter.get("list_reply") or {}).get("title") or "")
    if tip == "text":
        return (msg.get("text") or {}).get("body", "")
    return None   # slika/dokument/… → nije odgovor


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
    tekst = _tekst_poruke(msg)
    if tekst is None or not lici_na_odgovor(frm, tekst):
        return False   # nije odgovor na upit — upit ostaje otvoren, poruka ide dalje
    try:
        _rijesi(frm, upit, tekst)
    except Exception as e:
        monitoring.error("Odlazak: obrada odgovora", source="wa_odlazak", exc=e)
    return True


def _rijesi(frm, upit, tekst):
    gb, vozac, zona = upit["gb"], upit["vozac"], upit["zona"]
    low = " ".join(str(tekst or "").lower().split()).strip(" .!")
    prikolica = parse_prikolica(tekst)

    if prikolica and prikolica.lstrip("0") == str(gb).lstrip("0"):
        whatsapp.send_text(frm, f"{_fmt_gb(gb)} je tvoj kamion. Upiši garažni broj "
                                "PRIKOLICE koju vučeš (npr. 81) ili „bez prikolice”.")
        return

    if prikolica:
        odg = _flota_post("/api/flota/prikapcanje", {
            "prikolica_gb": prikolica,
            "vrsta": "prikaceno",
            "kamion_gb": str(gb),
            "vozac": vozac,
            "napomena": f"WhatsApp: vozač pri odlasku s lokacije {zona}",
        }) or {}
        if odg.get("ok"):
            _obrisi_upit(frm)
            try:   # paljenje (#469) zna da kamion ima prikolicu → ne pita ga pri svakom paljenju
                import whatsapp_paljenje
                whatsapp_paljenje.zapamti_prikolicu(gb, prikolica)
            except Exception:
                pass
            whatsapp.send_text(frm, f"✅ Zabilježeno: kamion {_fmt_gb(gb)} vuče prikolicu "
                                    f"{_fmt_gb(prikolica)}. Hvala!")
        else:
            _log(f"GB{gb}: upis prikolice nije uspio: {odg.get('greska') or odg}")
            monitoring.warning(f"Odlazak: upis prikolice GB{prikolica} na GB{gb} nije uspio",
                               source="wa_odlazak")
            whatsapp.send_text(frm, f"⚠️ Prikolicu {_fmt_gb(prikolica)} nisam uspio zabilježiti "
                                    "(možda broj ne postoji). Provjeri broj i upiši ga ponovno.")
        return

    if low in _BEZ:
        _obrisi_upit(frm)
        whatsapp.send_text(frm, f"✅ U redu, zabilježeno: kamion {_fmt_gb(gb)} vozi bez prikolice. Hvala!")
        _log(f"GB{gb}: vozač javio da vozi bez prikolice.")
        return

    whatsapp.send_text(frm, "Upiši garažni broj prikolice koju vučeš (npr. 81), "
                            "ili napiši „bez prikolice”.")
