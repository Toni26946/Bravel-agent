"""Glasovni poziv preko Twilija (Toni 08.12.2026.): vozač koji ne odgovori na 3 WhatsApp poruke
o prikolici dobije automatski poziv; glas mu pročita pitanje na njegovom jeziku, a on odgovori
tipkom (1 / 2 / 3). Tipku Twilio javi na POST /twilio/prikolica?t=<token> (web_api.py).

Dok ove tajne nisu postavljene (fly secrets na bravel-agent), poziva NEMA — `konfiguriran()`
je False i whatsapp_odlazak umjesto poziva javi koordinatoru prikolica:
  TWILIO_ACCOUNT_SID   „AC…” s Twilio Console naslovnice
  TWILIO_AUTH_TOKEN    „Auth Token” s iste stranice (i za provjeru potpisa dolaznog poziva)
  TWILIO_BROJ          kupljeni Twilio broj, npr. +38512345678 (ili bilo koji Voice broj)
  TWILIO_GLAS_HR / TWILIO_GLAS_EN   (neobavezno) glas, zadano Google hr-HR / en-US
  AGENT_JAVNI_URL      (neobavezno) javna adresa bota, zadano https://bravel-agent.fly.dev
"""

import base64
import hashlib
import hmac
import os
from urllib.parse import quote
from xml.sax.saxutils import escape

import requests

TIMEOUT = 20
_JEZIK = {"hr": "hr-HR", "en": "en-US"}
_GLAS = {"hr": "Google.hr-HR-Standard-A", "en": "Google.en-US-Standard-C"}


def _env(ime):
    return os.getenv(ime, "").strip()


def konfiguriran():
    return bool(_env("TWILIO_ACCOUNT_SID") and _env("TWILIO_AUTH_TOKEN") and _env("TWILIO_BROJ"))


def javni_url():
    return (_env("AGENT_JAVNI_URL") or "https://bravel-agent.fly.dev").rstrip("/")


def akcija_url(token):
    return f"{javni_url()}/twilio/prikolica?t={quote(str(token or ''))}"


def _glas(jezik):
    j = jezik if jezik in _JEZIK else "hr"
    return _env(f"TWILIO_GLAS_{j.upper()}") or _GLAS[j], _JEZIK[j]


def _say(jezik, tekst):
    glas, lang = _glas(jezik)
    return f'<Say voice="{escape(glas)}" language="{lang}">{escape(tekst)}</Say>'


def twiml_pitanje(jezik, tekst, akcija, ponovi_tekst=""):
    """Pročitaj pitanje i čekaj jednu tipku; bez tipke pitanje se ponovi jednom."""
    a = escape(akcija, {'"': "&quot;"})
    gather = (f'<Gather numDigits="1" timeout="8" action="{a}" method="POST">'
              f'{_say(jezik, tekst)}</Gather>')
    return ('<?xml version="1.0" encoding="UTF-8"?><Response>'
            f'{gather}{gather}{_say(jezik, ponovi_tekst) if ponovi_tekst else ""}</Response>')


def twiml_upozorenje(jezik, tekst):
    """Samo upozorenje, bez pitanja i tipki (Toni 08.12.2026.) — pročitaj dvaput pa prekini."""
    return (f'<?xml version="1.0" encoding="UTF-8"?><Response>{_say(jezik, tekst)}'
            f'<Pause length="1"/>{_say(jezik, tekst)}<Hangup/></Response>')


def twiml_reci(jezik, tekst):
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{_say(jezik, tekst)}<Hangup/></Response>'


def nazovi(broj, twiml):
    """Pokreni poziv. `broj` = znamenke (385…) ili +385…. Vrati {ok, status, data}."""
    if not konfiguriran():
        return {"ok": False, "status": None, "data": "Twilio nije postavljen"}
    sid = _env("TWILIO_ACCOUNT_SID")
    na = str(broj or "").strip()
    na = na if na.startswith("+") else "+" + "".join(ch for ch in na if ch.isdigit())
    try:
        r = requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json",
            data={"To": na, "From": _env("TWILIO_BROJ"), "Twiml": twiml},
            auth=(sid, _env("TWILIO_AUTH_TOKEN")), timeout=TIMEOUT)
        try:
            data = r.json()
        except ValueError:
            data = {"raw": r.text[:300]}
        ok = r.status_code in (200, 201) and isinstance(data, dict) and bool(data.get("sid"))
        if not ok:   # bez broja vozača i tokena u logu
            print(f"[twilio] poziv nije uspio: HTTP {r.status_code} "
                  f"{(data or {}).get('code')} {(data or {}).get('message')}", flush=True)
        return {"ok": ok, "status": r.status_code, "data": data}
    except Exception as e:
        print(f"[twilio] poziv nije uspio: {e}", flush=True)
        return {"ok": False, "status": None, "data": str(e)}


def potpis_ispravan(url, parametri, potpis):
    """Twilio X-Twilio-Signature: base64(HMAC-SHA1(auth_token, url + Σ sortirano ključ+vrijednost))."""
    token = _env("TWILIO_AUTH_TOKEN")
    if not token or not potpis:
        return False
    s = url + "".join(k + str(parametri[k]) for k in sorted(parametri))
    ocek = base64.b64encode(hmac.new(token.encode(), s.encode("utf-8"), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(ocek, str(potpis))
