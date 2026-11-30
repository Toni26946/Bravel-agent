"""WhatsApp upozorenje vozaču nakon STAJANJA: provjeri je li prikolica zakopčana.

Veljko 28.11.2026. (#459): „svaki vozač ako stoji duže od 10 minuta negdje na
parkingu, benzinskoj pumpi, kod ugostiteljskog objekta i slično, da dobije uputu da
obavezno provjeri da li mu je ispravno zakopčana poluprikolica odnosno prikolica,
tj. da mu nije netko kriomice otkopčao priključno vozilo dok je stajao".

Scheduler prati GPS (Mobilisis): kamion koji stoji (brzina ≤ WHATSAPP_STAJANJE_BRZINA)
neprekidno dulje od WHATSAPP_STAJANJE_MIN minuta, a NIJE u bazi (Pevex, Brezani,
Radiona… — ondje se prikapča namjerno, a odlazak pokriva whatsapp_odlazak), dobije
JEDNOM po stajanju predložak `provjera_prikolice` zadnjem vozaču:

    „Bok Ivan, kamion GB363 stoji više od 10 minuta. Prije nastavka vožnje OBAVEZNO
     provjeri je li prikolica / poluprikolica ispravno zakopčana. Sretan put!"

Poruka stiže DOK kamion još stoji (vozač je pročita prije polaska, ne u vožnji).
Novo stajanje se broji tek kad kamion opet krene.

SIGURNOST / TROŠAK: svaka poruka je naplativi predložak → iza prekidača
WHATSAPP_STAJANJE_ON=1 (default OFF) i najviše jednom u WHATSAPP_STAJANJE_TIHI_MIN
po kamionu (stajanje u koloni, istovar pa pumpa odmah iza…).

Postavke (env):
  WHATSAPP_STAJANJE_ON        "1" = uključeno (default off)
  WHATSAPP_STAJANJE_MIN       koliko dugo stoji da se upozori (default 10 min)
  WHATSAPP_STAJANJE_BRZINA    najveća brzina koja se broji kao stajanje (default 3 km/h)
  WHATSAPP_STAJANJE_TIHI_MIN  min. razmak upozorenja po kamionu (default 60 min)
  WHATSAPP_STAJANJE_POLL_SEC  razmak provjere pozicija (default 120 s)
  WHATSAPP_STAJANJE_SAMO_GB   (test) samo ovi GB-ovi, zarezom; prazno = svi
"""

import os
import threading
import time

import mobilisis
import monitoring
import whatsapp
import whatsapp_odlazak

PREDLOZAK = "provjera_prikolice"


def _log(msg):
    print(f"[wa_stajanje] {msg}", flush=True)


# ---- injektirane ovisnosti iz main.py ----
_db = None
_flota_get = None
_telefon_za_ime = None


def konfiguriraj(db_factory, flota_get, telefon_za_ime):
    """Pozvati JEDNOM iz main.py nakon inicijalizacije baze i Flota OS helpera."""
    global _db, _flota_get, _telefon_za_ime
    _db = db_factory
    _flota_get = flota_get
    _telefon_za_ime = telefon_za_ime
    with _db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS stajanje_stanje (
                gb          TEXT PRIMARY KEY,
                stoji_od    REAL,     -- otkad kamion neprekidno stoji (NULL = vozi)
                javljeno    INTEGER,  -- 1 = za ovo stajanje je upozorenje već poslano
                zadnje_ts   REAL      -- kad je zadnji put poslano upozorenje
            )
        """)


# ==================== POSTAVKE ====================

def _ukljuceno():
    return os.getenv("WHATSAPP_STAJANJE_ON", "").strip() == "1"


def _broj_env(ime, zadano, najmanje=0.0):
    try:
        return max(najmanje, float(os.getenv(ime, str(zadano))))
    except ValueError:
        return zadano


def _min_s():
    return _broj_env("WHATSAPP_STAJANJE_MIN", 10, 1) * 60.0


def _brzina():
    return _broj_env("WHATSAPP_STAJANJE_BRZINA", 3)


def _tihi_s():
    return _broj_env("WHATSAPP_STAJANJE_TIHI_MIN", 60) * 60.0


def _poll_sec():
    return _broj_env("WHATSAPP_STAJANJE_POLL_SEC", 120, 60)


def _samo_gb():
    raw = os.getenv("WHATSAPP_STAJANJE_SAMO_GB", "")
    return {g.strip().lstrip("0") or g.strip()
            for g in raw.replace(";", ",").split(",") if g.strip()}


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


def _stanja():
    with _db() as c:
        rows = c.execute("SELECT gb, stoji_od, javljeno, zadnje_ts FROM stajanje_stanje").fetchall()
    return {r["gb"]: r for r in rows}


def _spremi(gb, stoji_od, javljeno, zadnje_ts):
    with _db() as c:
        c.execute(
            "INSERT INTO stajanje_stanje (gb, stoji_od, javljeno, zadnje_ts) VALUES (?,?,?,?) "
            "ON CONFLICT(gb) DO UPDATE SET stoji_od=excluded.stoji_od, "
            "javljeno=excluded.javljeno, zadnje_ts=excluded.zadnje_ts",
            (gb, stoji_od, javljeno, zadnje_ts))


def obradi_ciklus(pozicije=None, sada=None):
    """Jedan prolaz. Best-effort; nikad ne baca."""
    if _db is None:
        return
    if pozicije is None:
        try:
            pozicije = mobilisis.all_positions()
        except Exception as e:
            monitoring.warning(f"Stajanje: pozicije nedostupne: {e}", source="wa_stajanje")
            return
    try:
        now = sada if sada is not None else time.time()
        prag, brz_max, tihi = _min_s(), _brzina(), _tihi_s()
        samo = _samo_gb()
        zone = whatsapp_odlazak.zone()
        stanja = _stanja()
        for p in pozicije:
            gb = str(p.get("gb") or "").strip()
            brzina = p.get("brzina")
            if not gb or brzina is None:
                continue
            if samo and (gb.lstrip("0") or gb) not in samo:
                continue
            prosli = stanja.get(gb)
            zadnje = prosli["zadnje_ts"] if prosli else None

            if brzina > brz_max:
                # Vozi → novo stajanje se broji ispočetka.
                if prosli is None or prosli["stoji_od"] is not None:
                    _spremi(gb, None, 0, zadnje)
                continue

            # Stoji.
            if prosli is None or prosli["stoji_od"] is None:
                _spremi(gb, now, 0, zadnje)
                continue
            if prosli["javljeno"]:
                continue
            if now - prosli["stoji_od"] < prag:
                continue
            # U bazi se prikapča namjerno — tamo ne upozoravamo.
            if whatsapp_odlazak.zona_za(p.get("lat"), p.get("lon"), zone):
                _spremi(gb, prosli["stoji_od"], 1, zadnje)
                continue
            if zadnje is not None and now - zadnje < tihi:
                _spremi(gb, prosli["stoji_od"], 1, zadnje)
                continue
            poslano = _posalji(gb)
            _spremi(gb, prosli["stoji_od"], 1, now if poslano else zadnje)
    except Exception as e:
        monitoring.error("Stajanje: ciklus", source="wa_stajanje", exc=e)


def _posalji(gb):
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
    minuta = int(round(_min_s() / 60))
    res = whatsapp.send_template(
        broj, PREDLOZAK, "hr",
        components=[{"type": "body", "parameters": [
            {"type": "text", "text": ime_kratko},
            {"type": "text", "text": whatsapp_odlazak._fmt_gb(gb)},
            {"type": "text", "text": str(minuta)},
        ]}])
    if res.get("ok"):
        _log(f"GB{gb}: poslano upozorenje o prikolici nakon stajanja.")
        return True
    _log(f"GB{gb}: slanje upozorenja nije uspjelo: {res.get('data')}")
    return False
