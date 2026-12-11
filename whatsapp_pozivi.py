# ============================================================
#  whatsapp_pozivi.py — PREVEDENI WhatsApp POZIVI (vozač ↔ dispečer Nikola)
#
#  Toni 11.12.2026. („Može, gradi"): strani vozač nazove Bravelov WhatsApp, Nikola se
#  javi u Floti (preglednik), a AI prevodi oba smjera. Bez Twilija — WhatsApp Business
#  Calling API (Cloud API). Ovdje je SAMO „poštar" između Mete i Flote:
#
#    Meta webhook (polje `calls`)  ──►  obradi(value)  ──►  Flota OS POST /api/wa-pozivi/dogadaj
#    Flota OS  ──►  POST /api/whatsapp/poziv-akcija  ──►  akcija()  ──►  Graph POST /{phone_id}/calls
#
#  Zvuk (WebRTC), prijevod i Nikolin ekran su u Floti (backend/app/wa_poziv.py).
#
#  SIGURNOST / BRANE
#    - Zastavica WA_POZIVI_PROBA=1 (fly secret / env), ISKLJUČENO po defaultu: bez nje se
#      ništa ne prosljeđuje i nijedna akcija se ne šalje Meti.
#    - Dopuštene akcije su SAMO odgovori na poziv koji je VOZAČ započeo: pre_accept,
#      accept, reject, terminate. Odlazni poziv („connect") ovdje NE postoji.
#    - Ne snima se ništa; broj u logu je maskiran; SDP se ne logira.
#
#  Preduvjeti na Meti (NE radi ih ovaj kod):
#    - na broju uključen Calling (POST /{phone_id}/settings {"calling":{"status":"ENABLED"}})
#    - u Meta appu „Bravel" uključeno webhook polje `calls`
# ============================================================

import os
import re
import threading
import time
from collections import deque

import requests

_ZADNJI = deque(maxlen=50)
_LOCK = threading.Lock()
AKCIJE = ("pre_accept", "accept", "reject", "terminate")
_TIMEOUT = 15


def ukljuceno():
    """Tvrdi prekidač — bez WA_POZIVI_PROBA=1 modul ništa ne radi."""
    return os.getenv("WA_POZIVI_PROBA", "").strip() == "1"


def _maska(broj):
    b = re.sub(r"\D", "", str(broj or ""))
    return b[:5] + "…" + b[-3:] if len(b) > 8 else b


def _kodeki(sdp):
    """Nazivi audio kodeka iz SDP-a (a=rtpmap:<pt> <naziv>/<takt>) — bez ostatka SDP-a."""
    if not isinstance(sdp, str):
        return []
    return sorted({m.group(1).upper() for m in re.finditer(r"a=rtpmap:\d+\s+([A-Za-z0-9\-]+)/", sdp)})


def sazetak_poziva(c):
    """Iz jednog elementa value['calls'] složi siguran sažetak (bez punog broja i SDP-a)."""
    session = c.get("session") or {}
    sdp = session.get("sdp")
    return {
        "vrijeme": int(time.time()),
        "id": str(c.get("id") or "")[-12:],
        "dogadaj": c.get("event"),             # connect | terminate | …
        "smjer": c.get("direction"),           # USER_INITIATED | BUSINESS_INITIATED
        "od": _maska(c.get("from")),
        "status": c.get("status"),
        "trajanje_s": c.get("duration"),
        "ima_sdp": bool(sdp),
        "sdp_vrsta": session.get("sdp_type"),
        "kodeki": _kodeki(sdp),
    }


# ==================== prosljeđivanje Floti ====================

def _flota_url():
    base = os.getenv("FLOTA_OS_API_URL", "https://bravel-flota-os-api.fly.dev").strip().rstrip("/")
    return f"{base}/api/wa-pozivi/dogadaj"


def _ime_iz_kontakata(value, c):
    """Ime s WhatsApp profila pozivatelja (contacts[].profile.name) — Floti za prikaz."""
    frm = c.get("from")
    for k in value.get("contacts", []) or []:
        if isinstance(k, dict) and (k.get("wa_id") == frm or len(value.get("contacts") or []) == 1):
            return (k.get("profile") or {}).get("name")
    return None


def proslijedi_floti(poziv, ime=None):
    """Jedan događaj poziva → Flota (X-Api-Key = FLOTA_OS_KEY, isti ključ kojim Flota zove nas).
    Vrati True/False; nikad ne baca."""
    kljuc = os.getenv("FLOTA_OS_KEY", "").strip()
    if not kljuc:
        return False
    try:
        r = requests.post(_flota_url(), headers={"X-Api-Key": kljuc},
                          json={"poziv": poziv, "ime": ime}, timeout=_TIMEOUT)
        return r.status_code == 200
    except Exception:
        return False


def obradi(value, proslijedi=True):
    """Pozovi za svaki webhook `value`. Vrati listu sažetaka (prazno ako zastavica nije uključena
    ili nema poziva). Događaje šalje Floti u zasebnoj niti (webhook mora odmah vratiti 200).
    Nikad ne baca iznimku prema webhooku."""
    if not ukljuceno() or not isinstance(value, dict):
        return []
    pozivi = value.get("calls") or []
    if not isinstance(pozivi, list):
        return []
    rez = []
    for c in pozivi:
        if not isinstance(c, dict):
            continue
        try:
            s = sazetak_poziva(c)
        except Exception:
            continue
        rez.append(s)
        with _LOCK:
            _ZADNJI.append(s)
        if proslijedi:
            threading.Thread(target=proslijedi_floti, args=(c, _ime_iz_kontakata(value, c)),
                             daemon=True).start()
    return rez


def zadnji():
    """Zadnjih do 50 sažetaka (za /api/whatsapp/pozivi-proba)."""
    with _LOCK:
        return list(_ZADNJI)


# ==================== akcije prema Meti ====================

def akcija(call_id, radnja, sdp=None):
    """Odgovor na poziv koji je vozač započeo: pre_accept | accept (uz SDP answer) | reject | terminate.
    Vrati {ok, status, data}. Ne šalje ništa ako zastavica nije uključena ili je radnja nepoznata."""
    if not ukljuceno():
        return {"ok": False, "status": 403, "data": {"greska": "WA_POZIVI_PROBA nije uključen"}}
    if radnja not in AKCIJE:
        return {"ok": False, "status": 400, "data": {"greska": "nepoznata radnja"}}
    call_id = str(call_id or "").strip()
    if not call_id.startswith("wacid."):
        return {"ok": False, "status": 400, "data": {"greska": "neispravan call_id"}}
    if radnja in ("pre_accept", "accept") and not (isinstance(sdp, str) and sdp.startswith("v=0")):
        return {"ok": False, "status": 400, "data": {"greska": "fali SDP answer"}}
    import whatsapp   # kasni uvoz: token i phone id iz fly secreta
    tijelo = {"messaging_product": "whatsapp", "call_id": call_id, "action": radnja}
    if radnja in ("pre_accept", "accept"):
        tijelo["session"] = {"sdp_type": "answer", "sdp": sdp}
    try:
        r = requests.post(f"{whatsapp.GRAPH_BASE}/{whatsapp._phone_id()}/calls",
                          headers=whatsapp._headers(), json=tijelo, timeout=_TIMEOUT)
        try:
            data = r.json()
        except ValueError:
            data = {"raw": r.text[:300]}
        ok = r.status_code == 200 and isinstance(data, dict) and bool(data.get("success"))
        return {"ok": ok, "status": r.status_code, "data": data}
    except Exception as e:
        return {"ok": False, "status": 502, "data": {"greska": type(e).__name__}}
