"""AI glasovni agent — RAZGOVARA s vozačem o prikolici pri izlasku (Toni 08.12.2026.).

Twilio ConversationRelay (Twilio sam radi prepoznavanje govora i glas) ↔ naš WebSocket
`/twilio/razgovor?t=<token>` ↔ Claude (kratka odluka iz slobodnog odgovora).

Scenarij: „Bok Ivan, ovdje Bravel. Kamion 363 je izašao s lokacije Radiona. Vučeš li prikolicu 81?”
  * „da”                → prikopčana 81 (isto kao WhatsApp gumb „Da”)
  * „ne, vučem 97”      → 97 prikopčana, 81 ostaje na lokaciji Radiona
  * „bez prikolice”     → kamion bez prikolice, 81 ostaje na lokaciji
  * nejasno / tišina    → pitanje se ponovi JEDNOM, pa „javit ću Karthicku” (predložak kao kod WhatsAppa)
Potvrdi naglas i sam prekine; najviše ~60 s.

PROBA (Toni 08.12.2026.): `pokreni_probu()` zove SAMO Tonijev mobitel (PROBA_BROJ, upisan u kod —
broj se ne može podmetnuti) s izmišljenim slučajem (kamion 363 / Radiona / prikolica 81) i radi
SUHO: ništa se ne upisuje u Prikapčanje i nikome se ne javlja — samo zapiše što BI napravio
(`zadnje_probe()`, GET /api/glas/proba).

Pravi pozivi vozačima idu tek uz postavke `poziv`=1 I `poziv_nacin`=agent (whatsapp_odlazak) —
obje su ISKLJUČENE.

Jezik / glas / prepoznavanje se mogu mijenjati BEZ objave, postavkama u bazi bota
(whatsapp_odlazak.postavi): glas_tts_<j>, glas_voice_<j>, glas_stt_<j>, glas_model_<j>
(<j> = hr | en). Zadano: hr → ElevenLabs glas + Google prepoznavanje (model „long”),
en → Twilijeve zadane postavke. Model za odluku: env GLAS_MODEL (zadano claude-haiku-5-5).
"""

import asyncio
import json
import os
import re
import secrets
import threading
import time
from xml.sax.saxutils import escape

import twilio_poziv

PROBA_BROJ = "385912319141"          # Toni — JEDINI broj na koji smije ići proba
MAX_TRAJANJE_S = 60                  # poziv se sam završi
TISINA_S = 12                        # bez odgovora toliko sekundi → ponovi / Karthick
_SESIJA_VRIJEDI_S = 15 * 60          # token poziva vrijedi 15 min (Twilio se spoji za par sekundi)

_JEZIK = {"hr": "hr-HR", "en": "en-US"}
_ZADANO = {   # (ttsProvider, voice, transcriptionProvider, speechModel); "" = Twilijevo zadano
    "hr": ("ElevenLabs", "", "Google", "long"),
    "en": ("", "", "", ""),
}

T = {
    "hr": {
        "pozdrav": "Bok {ime}, ovdje Bravel. Kamion {k} je izašao s lokacije {z}. Vučeš li prikolicu {p}?",
        "pozdrav_nova": "Bok {ime}, ovdje Bravel. Kamion {k} je izašao s lokacije {z}. "
                        "Koju prikolicu vučeš? Reci broj prikolice ili bez prikolice.",
        "ponovi": "Nisam te dobro razumio. Vučeš li prikolicu {p}? Reci da, broj druge prikolice, ili bez prikolice.",
        "ponovi_nova": "Nisam te dobro razumio. Reci broj prikolice koju vučeš, ili bez prikolice.",
        "koji_broj": "Koji je broj ili registracija prikolice koju vučeš?",
        "tocno": "Prikolica {p}. Je li to točno?",
        "nepoznata_reg": "Tu registraciju ne nalazim. Reci broj prikolice ili registraciju još jednom.",
        "svoj_kamion": "{k} je broj kamiona. Koji je broj prikolice?",
        "potvrdeno": "Zapisao sam: kamion {k} vuče prikolicu {p}. Hvala, sretan put!",
        "bez": "Zapisao sam: kamion {k} vozi bez prikolice.{ostaje} Hvala, sretan put!",
        "ostaje": " Prikolica {p} ostaje na lokaciji {z}.",
        "karthick": "U redu, javit ću Karthicku da provjeri prikolicu. Hvala, doviđenja!",
        "greska": "Nisam uspio zapisati prikolicu, javit ću Karthicku. Hvala, doviđenja!",
    },
    "en": {
        "pozdrav": "Hi {ime}, this is Bravel. Truck {k} has left {z}. Are you pulling trailer {p}?",
        "pozdrav_nova": "Hi {ime}, this is Bravel. Truck {k} has left {z}. "
                        "Which trailer are you pulling? Say the trailer number, or no trailer.",
        "ponovi": "Sorry, I did not understand. Are you pulling trailer {p}? Say yes, the other trailer number, "
                  "or no trailer.",
        "ponovi_nova": "Sorry, I did not understand. Say the number of the trailer you are pulling, or no trailer.",
        "koji_broj": "What is the number or the registration of the trailer you are pulling?",
        "tocno": "Trailer {p}. Is that correct?",
        "nepoznata_reg": "I cannot find that registration. Say the trailer number or registration once more.",
        "svoj_kamion": "{k} is the truck number. What is the trailer number?",
        "potvrdeno": "Saved: truck {k} is pulling trailer {p}. Thank you, have a safe trip!",
        "bez": "Saved: truck {k} is driving without a trailer.{ostaje} Thank you, have a safe trip!",
        "ostaje": " Trailer {p} stays at {z}.",
        "karthick": "OK, I will tell Karthick to check the trailer. Thank you, goodbye!",
        "greska": "I could not save the trailer, I will tell Karthick. Thank you, goodbye!",
    },
}


def _t(jezik, kljuc, **kw):
    j = jezik if jezik in T else "hr"
    return T[j][kljuc].format(**kw)


def _log(msg):
    print(f"[glas] {msg}", flush=True)


def _br(gb):
    g = str(gb or "").strip()
    return g[2:].strip() if g.upper().startswith("GB") else g


def _v(gb, jezik):
    """Broj vozila za glas: „363, registracija ze, ge, jedan, …” (vozači ne znaju garažne brojeve,
    Toni 08.12.2026.); bez registracije u šifrarniku samo broj."""
    if not gb:
        return ""
    try:
        import whatsapp_odlazak
        return whatsapp_odlazak.vozilo_govor(gb, jezik)
    except Exception:
        return _br(gb)


def _isti(a, b):
    return bool(a) and bool(b) and (str(a).strip().lstrip("0") or "0") == (str(b).strip().lstrip("0") or "0")


# ==================== SESIJE (u memoriji procesa weba) ====================

_SESIJE = {}
_PROBE = []          # zadnjih 10 proba (što je rečeno i što BI bilo upisano)
_LOCK = threading.Lock()


def _nova_sesija(**podaci):
    token = secrets.token_urlsafe(18)
    s = {"token": token, "ts": time.time(), "ponovljeno": 0, "ceka_broj": False, "gotovo": False,
         "razgovor": [], "radnje": [], "ishod": None, **podaci}
    with _LOCK:
        for k in [k for k, v in _SESIJE.items() if time.time() - v["ts"] > _SESIJA_VRIJEDI_S]:
            _SESIJE.pop(k, None)
        _SESIJE[token] = s
    return s


def sesija(token):
    with _LOCK:
        s = _SESIJE.get(str(token or ""))
    if s and time.time() - s["ts"] <= _SESIJA_VRIJEDI_S:
        return s
    return None


def zadnje_probe():
    with _LOCK:
        return [dict(p) for p in _PROBE]


def _zapamti_probu(s):
    if not s.get("suho"):
        return
    zapis = {k: s.get(k) for k in ("token", "jezik", "gb", "zona", "ocekivana", "ishod", "razgovor", "radnje",
                                   "poziv", "pocetak", "kraj")}
    zapis["token"] = (zapis["token"] or "")[:6]
    with _LOCK:
        _PROBE[:] = ([p for p in _PROBE if p.get("token") != zapis["token"]] + [zapis])[-10:]


# ==================== TwiML ====================

def _postavka(kljuc):
    try:
        import whatsapp_odlazak
        return str(whatsapp_odlazak.postavke().get(kljuc) or "").strip()
    except Exception:
        return ""


def _glas_postavke(jezik):
    j = jezik if jezik in _ZADANO else "hr"
    tts, voice, stt, model = _ZADANO[j]
    return {
        "ttsProvider": _postavka(f"glas_tts_{j}") or tts,
        "voice": _postavka(f"glas_voice_{j}") or voice,
        "transcriptionProvider": _postavka(f"glas_stt_{j}") or stt,
        "speechModel": _postavka(f"glas_model_{j}") or model,
    }


def ws_url(token):
    javni = twilio_poziv.javni_url()
    return re.sub(r"^http", "ws", javni) + f"/twilio/razgovor?t={token}"


def twiml_razgovor(s):
    """<Connect><ConversationRelay>: Twilio pročita pozdrav, sluša i šalje nam tekst."""
    j = s["jezik"]
    attr = {
        "url": ws_url(s["token"]),
        "welcomeGreeting": _pozdrav(s),
        "welcomeGreetingInterruptible": "none",
        "language": _JEZIK.get(j, "hr-HR"),
        "interruptible": "speech",
        "hints": "prikolica, prikolicu, bez prikolice, da, ne, kamion" if j == "hr"
                 else "trailer, no trailer, yes, no, truck",
    }
    attr.update({k: v for k, v in _glas_postavke(j).items() if v})
    atributi = " ".join(f'{k}="{escape(str(v), {chr(34): "&quot;"})}"' for k, v in attr.items())
    return ('<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
            f'<ConversationRelay {atributi}/></Connect></Response>')


def _pozdrav(s):
    kw = {"ime": s.get("ime") or "", "k": _v(s["gb"], s["jezik"]), "z": s["zona"],
          "p": _v(s.get("ocekivana"), s["jezik"])}
    return _t(s["jezik"], "pozdrav" if s.get("ocekivana") else "pozdrav_nova", **kw)


# ==================== POKRETANJE POZIVA ====================

def pokreni_probu(jezik="hr", ime="Toni"):
    """Probni poziv SAMO na PROBA_BROJ, izmišljen slučaj, SUHO (ništa se ne upisuje ni ne šalje)."""
    j = "en" if jezik == "en" else "hr"
    s = _nova_sesija(broj=PROBA_BROJ, gb="363", zona="Radiona", ocekivana="81", vozac=f"{ime} (proba)",
                     ime=ime, jezik=j, suho=True, upit=None, pocetak=time.strftime("%d.%m.%Y %H:%M:%S"))
    res = twilio_poziv.nazovi(PROBA_BROJ, twiml_razgovor(s))
    data = res.get("data") if isinstance(res.get("data"), dict) else {}
    s["poziv"] = {"ok": bool(res.get("ok")), "status": res.get("status"),
                  "greska": None if res.get("ok") else (data.get("message") or str(res.get("data"))[:200]),
                  "kod": data.get("code")}
    _zapamti_probu(s)
    _log(f"probni razgovor {'krenuo' if res.get('ok') else 'NIJE krenuo'} ({j}).")
    return {"ok": bool(res.get("ok")), "poziv": s["poziv"], "token": s["token"][:6], "suho": True}


def nazovi_vozaca(u):
    """Pravi razgovor s vozačem (upit iz whatsapp_odlazak). Zove se samo kad su uključeni i
    `poziv` i `poziv_nacin`=agent."""
    vozac = u.get("vozac") or ""
    s = _nova_sesija(broj=u["broj"], gb=u["gb"], zona=u["zona"], ocekivana=(u.get("ocekivana") or None),
                     vozac=vozac, ime=(vozac.split()[0] if vozac.split() else vozac),
                     jezik=u.get("jezik") or "hr", suho=False, upit=dict(u),
                     pocetak=time.strftime("%d.%m.%Y %H:%M:%S"))
    res = twilio_poziv.nazovi(u["broj"], twiml_razgovor(s))
    _log(f"GB{u['gb']}: razgovor s vozačem {'krenuo' if res.get('ok') else 'NIJE krenuo'}.")
    return bool(res.get("ok"))


# ==================== ODLUKA IZ ODGOVORA ====================

_BROJ = re.compile(r"\b(?:gb\s*)?(\d{1,5})\b", re.I)
_DA = {"da", "je", "jesam", "vučem", "vucem", "da vučem", "da vucem", "imam", "točno", "tocno", "yes",
       "yes i am", "yeah", "correct", "da da", "je je", "ja", "da točno", "da tocno", "to je", "je točno",
       "je tocno", "yes correct", "that is correct", "that s correct", "yes that s right", "right"}
_BEZ = ("bez prikolice", "bez šlepe", "bez slepe", "nemam prikolicu", "ne vučem ništa", "ne vucem nista",
        "solo", "no trailer", "without trailer", "without a trailer", "nemam ništa", "nemam nista")


def _norm(t):
    return " ".join(re.sub(r"[^\wčćžšđ ]", " ", str(t or "").lower()).split())


_TABLICE = (
    re.compile(r"\b([a-zčćžšđ]{1,3})[\s-]*(\d{2,4})[\s-]*([a-zčćžšđ]{1,2})\b", re.I),   # ZG 5678 CD
    re.compile(r"\b([a-zäöü]{1,3})[\s-]+([a-z]{1,2})[\s-]*(\d{1,4})\b", re.I),        # DBL AB 123
)


def _gb_za_tablicu(reg):
    try:
        import whatsapp_odlazak
        return whatsapp_odlazak._gb_za_tablicu(reg)
    except Exception:
        return None


def _gb_iz_tablice_u_tekstu(tekst):
    """Registracija u prepoznatom govoru → GB, ali SAMO ako je šifrarnik zna (inače bi „ne 97 ne”
    ispalo tablica)."""
    for rx in _TABLICE:
        for m in rx.finditer(str(tekst or "")):
            gb = _gb_za_tablicu("".join(m.groups()))
            if gb:
                return gb
    return None


def brza_odluka(tekst, s):
    """Jasni odgovori bez modela: (odluka, prikolica) ili None.
    odluka: da | druga | bez | nejasno."""
    low = _norm(tekst)
    if not low:
        return ("nejasno", None)
    gb_reg = _gb_iz_tablice_u_tekstu(tekst)          # „vučem ZG 5678 CD” → GB iz šifrarnika
    if gb_reg and not _isti(gb_reg, s["gb"]):
        return ("da" if _isti(gb_reg, s.get("ocekivana")) else "druga", gb_reg)
    brojevi = [b for b in _BROJ.findall(low) if not _isti(b, s["gb"])]
    if any(len(b) >= 4 for b in brojevi):
        return None                                  # „zagreb 4570 FP” = dio tablice, ne GB → model
    if len(set(brojevi)) == 1:
        b = brojevi[0]
        if s.get("ocekivana") and _isti(b, s["ocekivana"]):
            return ("da", b)
        return ("druga", b)
    if low in _DA:
        return ("da", None)
    if low in ("ne", "nije", "no", "nope", "ne ne") and s.get("ocekivana") and not s.get("ceka_broj"):
        return ("druga", None)
    if any(f in low for f in _BEZ):
        return ("bez", None)
    return None


_SUSTAV = """Ti si dio telefonskog poziva prijevozničke firme. Vozač je upravo izašao kamionom s parkinga.
Pitali smo ga vuče li prikolicu. Iz njegovog odgovora (prepoznati govor, može imati greške) odluči:
- "da"      = potvrđuje da vuče prikolicu koju smo spomenuli
- "druga"   = vuče neku DRUGU prikolicu; ako je rekao njen broj, upiši ga u "prikolica" (samo znamenke)
- "bez"     = vozi bez prikolice
- "nejasno" = ne može se zaključiti (pitanje, šala, nešto drugo, nepotpuno)
Brojeve izgovorene riječima pretvori u znamenke ("osamdeset jedan" → "81"). Broj kamiona NIJE broj prikolice.
Ako je vozač rekao REGISTRACIJU (tablicu) prikolice, upiši je u "registracija" bez razmaka, velikim
slovima; izgovorena slova pretvori u slova ("ze ge pet šest sedam osam ce de" → "ZG5678CD"),
izgovoreni grad u oznaku ("zagreb 4570 ef pe" → "ZG4570FP", "varaždin" → "VŽ").
Samo "ne" bez ičega drugog znači "druga" bez broja.
Odgovori SAMO JSON-om: {"odluka": "da|druga|bez|nejasno", "prikolica": "97" ili null, "registracija": "ZG5678CD" ili null}"""


def _model_odluka(tekst, s):
    """Claude za slobodan odgovor. Na grešku / spor odgovor → nejasno."""
    try:
        import anthropic
        c = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"), timeout=8.0, max_retries=0)
        pitanje = (f"Kamion: {_br(s['gb'])}. Spomenuta prikolica: {_br(s.get('ocekivana')) or 'nijedna'}.\n"
                   f"Zadnje pitanje: {s['razgovor'][-1]['tekst'] if s['razgovor'] else _pozdrav(s)}\n"
                   f"Vozačev odgovor: {tekst}")
        # Haiku 5.5 prvo razmišlja (~300 tokena) — s max_tokens=60 je vraćao PRAZAN odgovor
        r = c.messages.create(model=os.getenv("GLAS_MODEL", "claude-haiku-5-5"), max_tokens=800,
                              system=_SUSTAV, messages=[{"role": "user", "content": pitanje}])
        txt = "".join(getattr(b, "text", "") for b in r.content)
        m = re.search(r"\{.*\}", txt, re.S)
        d = json.loads(m.group(0)) if m else {}
        odluka = d.get("odluka") if d.get("odluka") in ("da", "druga", "bez", "nejasno") else "nejasno"
        p = "".join(ch for ch in str(d.get("prikolica") or "") if ch.isdigit()) or None
        reg = "".join(ch for ch in str(d.get("registracija") or "").upper() if ch.isalnum())
        if reg and not p:
            p = _gb_za_tablicu(reg)
            if not p:
                return ("nepoznata_reg", None)
        if p and _isti(p, s["gb"]):
            p = None
        return (odluka, p)
    except Exception as e:
        _log(f"model nije odgovorio: {type(e).__name__}")
        return ("nejasno", None)


def odluci(tekst, s):
    return brza_odluka(tekst, s) or _model_odluka(tekst, s)


# ==================== RADNJE (upis kao WhatsApp gumbi) ====================

def _upisi(s, vrsta, prikolica, lokacija=None, napomena=""):
    """Upis u dnevnik prikapčanja (preko Flote, isto kao WhatsApp). U probi SAMO zapis."""
    radnja = {"vrsta": vrsta, "prikolica": _br(prikolica), "kamion": _br(s["gb"])}
    if lokacija:
        radnja["lokacija"] = lokacija
    s["radnje"].append(radnja)
    if s.get("suho"):
        return True
    import whatsapp_odlazak
    return bool(whatsapp_odlazak._upisi(vrsta, prikolica, s["upit"], lokacija=lokacija, napomena=napomena))


def _zatvori_upit(s, prikolica_kamiona="__nista__"):
    if s.get("suho"):
        return
    try:
        import whatsapp_odlazak
        whatsapp_odlazak._obrisi_upit(s["broj"])
    except Exception:
        pass
    if prikolica_kamiona != "__nista__":
        try:
            import whatsapp_paljenje
            whatsapp_paljenje.zapamti_prikolicu(s["gb"], prikolica_kamiona)
        except Exception:
            pass


def _karthick(s, razlog):
    s["radnje"].append({"vrsta": "javi_karthicku", "razlog": razlog})
    if s.get("suho"):
        return
    try:
        import whatsapp_odlazak
        whatsapp_odlazak._javi_koordinatoru(s["upit"], razlog)
    except Exception as e:
        _log(f"Karthicku nije javljeno: {type(e).__name__}")
    _zatvori_upit(s)


def _upisi_drugu(s, prik, napomena):
    """Potvrđena prikolica (≠ očekivana): stara ostaje na lokaciji, nova se prikopča."""
    j, k, ocek = s["jezik"], _br(s["gb"]), s.get("ocekivana")
    if ocek and not _isti(ocek, prik):
        _upisi(s, "otkaceno", ocek, lokacija=s["zona"],
               napomena=f"{napomena} — vozač uzeo drugu prikolicu ({_br(prik)})")
    if _upisi(s, "prikaceno", prik, napomena=napomena):
        s["ishod"] = f"druga prikolica {_br(prik)}" if ocek else f"prikačena {_br(prik)}"
        _zatvori_upit(s, prik)
        return _t(j, "potvrdeno", k=k, p=_v(prik, j)), True
    s["ishod"] = "upis nije uspio → Karthick"
    _karthick(s, f"call: driver said trailer {_br(prik)}, saving failed")
    return _t(j, "greska"), True


def sljedeci_korak(s, tekst):
    """Obradi jedan odgovor vozača. Vrati (rečenica_za_reći, kraj)."""
    j = s["jezik"]
    k = _br(s["gb"])
    ocek = s.get("ocekivana")
    napomena = f"Poziv: vozač pri izlasku s lokacije {s['zona']}"
    odluka, prik = odluci(tekst, s)

    # Vozač je rekao broj / registraciju DRUGE prikolice → „Prikolica 97, registracija …. Je li to točno?”
    # (Toni 08.12.2026.). Tek na „da” se upisuje.
    pred = s.get("predlozena")
    if pred and not (prik and not _isti(prik, pred)):
        s["predlozena"] = None
        if odluka == "da" or (prik and _isti(prik, pred)):
            return _upisi_drugu(s, pred, napomena)
        s["ceka_broj"] = True
        return _nejasno(s)

    if odluka == "nepoznata_reg":
        s["ceka_broj"] = True
        if s["ponovljeno"] < 1:
            s["ponovljeno"] += 1
            return _t(j, "nepoznata_reg"), False
        return _nejasno(s)
    if s.get("ceka_broj") and odluka == "da" and not prik:
        odluka = "nejasno"      # „da” na „koji je broj?” nije broj

    if prik and not _isti(prik, ocek):
        s["predlozena"] = prik
        return _t(j, "tocno", p=_v(prik, j)), False

    if odluka in ("da", "druga") and prik:
        odluka = "da"           # rekao baš očekivanu prikolicu

    if odluka == "da" and ocek:
        if _upisi(s, "prikaceno", ocek, napomena=napomena):
            s["ishod"] = f"prikačena {_br(ocek)}"
            _zatvori_upit(s, ocek)
            return _t(j, "potvrdeno", k=k, p=_v(ocek, j)), True
        s["ishod"] = "upis nije uspio → Karthick"
        _karthick(s, f"call: driver said trailer {_br(ocek)}, saving failed")
        return _t(j, "greska"), True

    if odluka == "bez":
        ostaje = ""
        if ocek:
            _upisi(s, "otkaceno", ocek, lokacija=s["zona"], napomena=f"{napomena} — vozi bez prikolice")
            ostaje = _t(j, "ostaje", p=_v(ocek, j), z=s["zona"])
        s["ishod"] = "bez prikolice"
        _zatvori_upit(s, None)
        return _t(j, "bez", k=k, ostaje=ostaje), True

    if (odluka in ("druga", "da")) and not s.get("ceka_broj"):
        s["ceka_broj"] = True   # „ne” / „drugu vučem” bez broja → pitaj broj (ne troši ponavljanje)
        return _t(j, "koji_broj"), False

    return _nejasno(s)


def _nejasno(s):
    j = s["jezik"]
    if s["ponovljeno"] < 1:
        s["ponovljeno"] += 1
        if s.get("ceka_broj"):
            return _t(j, "koji_broj"), False
        return _t(j, "ponovi" if s.get("ocekivana") else "ponovi_nova", p=_v(s.get("ocekivana"), j)), False
    s["ishod"] = "nejasno → Karthick"
    _karthick(s, "call: driver answer unclear")
    return _t(j, "karthick"), True


def tisina(s):
    """Vozač ništa ne kaže: ponovi jednom, pa Karthick."""
    return _nejasno(s)


# ==================== WEBSOCKET (aiohttp) ====================

def _trajanje_govora(tekst):
    return 1.5 + 0.42 * len(str(tekst).split())


async def ws_handler(request):
    from aiohttp import web, WSMsgType
    s = sesija(request.query.get("t"))
    if not s or s.get("gotovo"):
        _log("razgovor: nepoznat ili istekao token — odbijeno")
        return web.Response(status=403, text="forbidden")
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    loop = asyncio.get_running_loop()
    pocetak = time.time()
    stanje = {"zadnje": time.time() + _trajanje_govora(_pozdrav(s)), "kraj": False, "zauzet": False}
    s["razgovor"].append({"tko": "agent", "tekst": _pozdrav(s)})

    async def reci(tekst):
        s["razgovor"].append({"tko": "agent", "tekst": tekst})
        await ws.send_str(json.dumps({"type": "text", "token": tekst, "last": True}, ensure_ascii=False))
        stanje["zadnje"] = time.time() + _trajanje_govora(tekst)

    async def zavrsi(tekst=None):
        if stanje["kraj"]:
            return
        stanje["kraj"] = True
        if tekst:
            await reci(tekst)
            await asyncio.sleep(_trajanje_govora(tekst))
        s["gotovo"] = True
        s["kraj"] = time.strftime("%d.%m.%Y %H:%M:%S")
        _zapamti_probu(s)
        try:
            await ws.send_str(json.dumps({"type": "end", "handoffData": json.dumps(
                {"ishod": s.get("ishod")}, ensure_ascii=False)}, ensure_ascii=False))
        except Exception:
            pass
        _log(f"GB{s['gb']}: razgovor gotov — {s.get('ishod')}{' (SUHO)' if s.get('suho') else ''}.")

    async def korak(fn, *arg):
        stanje["zauzet"] = True
        try:
            tekst, kraj = await loop.run_in_executor(None, fn, *arg)
        finally:
            stanje["zauzet"] = False
        if kraj:
            await zavrsi(tekst)
        else:
            await reci(tekst)

    async def cuvar():
        """Tišina i najdulje trajanje poziva."""
        while not stanje["kraj"] and not ws.closed:
            await asyncio.sleep(1)
            if stanje["zauzet"] or stanje["kraj"]:
                continue
            if time.time() - pocetak > MAX_TRAJANJE_S:
                s["ishod"] = s.get("ishod") or "predugo → Karthick"
                await loop.run_in_executor(None, _karthick, s, "call: no clear answer within 60 s")
                await zavrsi(_t(s["jezik"], "karthick"))
            elif time.time() - stanje["zadnje"] > TISINA_S:
                s["razgovor"].append({"tko": "vozač", "tekst": "(tišina)"})
                await korak(tisina, s)

    zadatak = asyncio.ensure_future(cuvar())
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                d = json.loads(msg.data)
            except ValueError:
                continue
            tip = d.get("type")
            if tip == "prompt" and d.get("last", True) and not stanje["kraj"]:
                tekst = str(d.get("voicePrompt") or "").strip()
                s["razgovor"].append({"tko": "vozač", "tekst": tekst})
                stanje["zadnje"] = time.time()
                await korak(sljedeci_korak, s, tekst)
            elif tip == "error":
                _log(f"Twilio javlja grešku: {str(d.get('description'))[:200]}")
                s["razgovor"].append({"tko": "twilio", "tekst": str(d.get("description"))[:200]})
            if stanje["kraj"]:
                break
    finally:
        zadatak.cancel()
        if not stanje["kraj"]:     # vozač spustio slušalicu prije odgovora
            s["ishod"] = s.get("ishod") or "prekinuto bez odgovora"
            s["gotovo"] = True
            _zapamti_probu(s)
            if not s.get("suho") and s.get("upit"):
                _log(f"GB{s['gb']}: vozač prekinuo poziv — upit ostaje na WhatsAppu/Karthicku.")
    return ws
