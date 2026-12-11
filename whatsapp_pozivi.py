# ============================================================
#  whatsapp_pozivi.py — PROBA WhatsApp Business Calling API (korak 0: samo slušanje)
#
#  Cilj (Toni 11.12.2026.): prevedeni poziv dispečer (hrvatski) ↔ strani vozač preko
#  WhatsAppa, bez Twilija. Ovaj korak NE prihvaća, NE odbija i NE započinje pozive i
#  NIŠTA ne šalje — samo bilježi (maskirano) događaje poziva iz webhooka (polje `calls`),
#  da se vidi stiže li SDP ponuda i koje kodeke WhatsApp nudi (PCMU 8 kHz = isti format
#  kao Flotin glasovni lanac glas_tok.py).
#
#  Zastavica (fly secret / env), ISKLJUČENO po defaultu:
#    WA_POZIVI_PROBA=1   -> bilježi događaje poziva (zadnjih 50 u memoriji + log)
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

_ZADNJI = deque(maxlen=50)
_LOCK = threading.Lock()


def ukljuceno():
    """Tvrdi prekidač probe — bez WA_POZIVI_PROBA=1 modul ništa ne radi."""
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


def obradi(value):
    """Pozovi za svaki webhook `value`. Vrati listu sažetaka (prazno ako proba nije uključena
    ili nema poziva). Nikad ne baca iznimku prema webhooku."""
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
    return rez


def zadnji():
    """Zadnjih do 50 sažetaka (za /api/whatsapp/pozivi-proba)."""
    with _LOCK:
        return list(_ZADNJI)
