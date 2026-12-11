# ============================================================
#  whatsapp.py — WhatsApp Cloud API (Meta Graph) integracija
#
#  Tajne (fly secrets, SAMO nazivi — vrijednosti nikad u repo/chat):
#    WHATSAPP_TOKEN     — System User token (Bearer)
#    WHATSAPP_PHONE_ID  — Phone number ID (npr. 1270404739480944)
#    WHATSAPP_GRAPH_VERSION — opcionalno, default "v21.0"
#
#  Funkcije:
#    register(pin)                 -> registracija broja na Cloud API
#    send_text(to, text)           -> obična poruka (unutar 24 h prozora)
#    send_template(to, name, ...)  -> predložak (za prvi kontakt / izvan 24 h)
#
#  Sve vraćaju dict {ok, status, data} pa pozivatelj vidi TOČAN odgovor Mete
#  (uključujući poruku greške), bez bacanja iznimke na HTTP grešci.
# ============================================================

import os
import re

import requests

import monitoring

GRAPH_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v21.0")
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"
TIMEOUT = 25  # sekundi


class WhatsAppError(Exception):
    """Konfiguracijska greška (tajna nije postavljena i sl.)."""


def _token():
    t = os.getenv("WHATSAPP_TOKEN", "").strip()
    if not t:
        raise WhatsAppError("WHATSAPP_TOKEN nije postavljen (fly secrets).")
    return t


def _phone_id():
    p = os.getenv("WHATSAPP_PHONE_ID", "").strip()
    if not p:
        raise WhatsAppError("WHATSAPP_PHONE_ID nije postavljen (fly secrets).")
    return p


def _headers():
    return {"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"}


def is_configured():
    """Ima li smisla uopće pokušavati (oba secreta postavljena)."""
    return bool(os.getenv("WHATSAPP_TOKEN", "").strip()
                and os.getenv("WHATSAPP_PHONE_ID", "").strip())


def _slanje_ukljuceno():
    """TVRDI GLOBALNI PREKIDAČ SLANJA. ISKLJUČEN po defaultu: dok se izrijekom ne
    postavi WHATSAPP_SLANJE_ON=1, bot NE ŠALJE NIJEDNU poruku vozačima — nikakav
    predložak, tekst, gumbe, potvrde ni sažetke računa, podsjetnike ni paljenje.
    Prijem (čitanje dolaznih računa) i dalje radi; samo se NE odgovara natrag.
    Za ponovno uključivanje: fly secrets set WHATSAPP_SLANJE_ON=1."""
    return os.getenv("WHATSAPP_SLANJE_ON", "").strip() == "1"


def _samo_brojke(s):
    return re.sub(r"\D", "", str(s or "")).lstrip("0")


def _dispecer_dozvoljen(to):
    """Dispečer (radni-nalozi) smije slati i kad je globalni WHATSAPP_SLANJE_ON
    ugašen — ali SAMO odabranima: brojevima s ručne allowliste WHATSAPP_DISPECER_BROJEVI
    (override/fallback) ILI brojevima AKTIVNIH mehaničara iz IMENIKA (Flota OS,
    izvor istine). Tako dodavanje mehaničara u Imenik odmah propušta slanje, a
    vozači/podsjetnici ostaju blokirani. Na grešci dohvata Imenika → padni natrag
    SAMO na ručnu allowlistu (ne otvaraj slanje svima)."""
    rucni = {_samo_brojke(b) for b in os.getenv("WHATSAPP_DISPECER_BROJEVI", "").split(",") if b.strip()}
    if rucni and _samo_brojke(to) in rucni:
        return True
    # odgovor mozga onome tko je upravo prijavio kvar aplikacije (whatsapp_mozak.py)
    try:
        import whatsapp_mozak
        if whatsapp_mozak.dozvoljen(to):
            return True
    except Exception:
        pass
    try:
        import imenik_flota
        brojevi = imenik_flota.brojevi_mehanicara()
        if brojevi and imenik_flota._norm_broj(to) in brojevi:
            return True
    except Exception:
        pass
    return False


def _post(path, payload):
    """POST na Graph; vrati (status_code, dict). Ne baca na HTTP grešci —
    tijelo greške je dio odgovora koji zovemo želi vidjeti."""
    # Blokiraj SVAKO slanje poruke (…/messages) dok slanje nije izrijekom uključeno.
    # IZUZETAK: dispečerski linkovi smiju ići brojevima s WHATSAPP_DISPECER_BROJEVI
    # allowliste i kad je globalno ugašeno (vozači/podsjetnici ostaju blokirani).
    # register i ostali ne-message pozivi prolaze (ne šalju ništa vozaču).
    if str(path).endswith("/messages") and not _slanje_ukljuceno():
        if not _dispecer_dozvoljen((payload or {}).get("to")):
            print("[whatsapp] SLANJE BLOKIRANO (WHATSAPP_SLANJE_ON≠1) — poruka NIJE poslana",
                  flush=True)
            return 0, {"blocked": True,
                       "error": "WhatsApp slanje isključeno (WHATSAPP_SLANJE_ON≠1)"}
    url = f"{GRAPH_BASE}/{path}"
    r = requests.post(url, headers=_headers(), json=payload, timeout=TIMEOUT)
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text}
    if str(path).endswith("/messages") and r.status_code == 200 and isinstance(data, dict) \
            and data.get("messages"):
        # Zapamti svaku predanu poruku (i iz drugih procesa) — da se kasniji „failed"
        # (npr. 131047, zatvoren 24 h prozor) može povezati i sam ponoviti predloškom.
        try:
            import whatsapp_dostava
            whatsapp_dostava.zabiljezi_slanje(payload, data)
        except Exception as e:
            print(f"[whatsapp] bilježenje dostave nije uspjelo: {type(e).__name__}", flush=True)
        # kopija naše poruke u mozak (/razgovori) — fire-and-forget (mozak_kopija.py)
        try:
            import mozak_kopija
            mozak_kopija.odlazna(payload, data)
        except Exception:
            pass
    return r.status_code, data


def _posalji_poruku(payload, reply_to=None):
    """POST …/messages; uz reply_to (wamid) poruka ide kao WhatsApp ODGOVOR s citatom
    (context.message_id, kao „Odgovori" u aplikaciji). Ako Meta odbije poruku s citatom
    (4xx, npr. prestara/nepoznata poruka ili predložak bez podrške), pošalje se ista
    poruka bez citata — odbijena poruka nije isporučena, pa nema duplikata."""
    put = f"{_phone_id()}/messages"
    rt = str(reply_to or "").strip()
    if rt:
        status, data = _post(put, {**payload, "context": {"message_id": rt}})
        if not (400 <= int(status or 0) < 500):
            return status, data
    return _post(put, payload)


def register(pin):
    """Registriraj broj na Cloud API (postavlja i dvokoračni PIN ako ga nema).
    Vrati {ok, status, data}. Meta na uspjeh vraća {"success": true}."""
    pin = str(pin).strip()
    status, data = _post(
        f"{_phone_id()}/register",
        {"messaging_product": "whatsapp", "pin": pin},
    )
    ok = status == 200 and isinstance(data, dict) and data.get("success") is True
    if not ok:
        monitoring.warning(f"WhatsApp register nije uspio: HTTP {status} {data}",
                           source="whatsapp")
    return {"ok": ok, "status": status, "data": data}


def send_template(to, name, lang_code="en_US", components=None, reply_to=None):
    """Pošalji predložak (jedini dopušten za prvi kontakt / izvan 24 h prozora).
    `components` (opcionalno) = lista Graph 'components' za varijable predloška.
    reply_to = wamid poruke koju citira (ako Meta odbije citat, ide bez njega)."""
    tmpl = {"name": name, "language": {"code": lang_code}}
    if components:
        tmpl["components"] = components
    status, data = _posalji_poruku(
        {"messaging_product": "whatsapp", "to": str(to), "type": "template", "template": tmpl},
        reply_to)
    ok = status == 200 and isinstance(data, dict) and "messages" in data
    if not ok:
        monitoring.warning(f"WhatsApp send_template nije uspio: HTTP {status} {data}",
                           source="whatsapp")
    return {"ok": ok, "status": status, "data": data}


def send_text(to, text, reply_to=None):
    """Pošalji običnu tekstualnu poruku. RADI SAMO unutar 24 h otkako je
    korisnik zadnji pisao; inače Meta vrati grešku (tad ide send_template).
    reply_to = wamid poruke koju citira (WhatsApp „Odgovori")."""
    status, data = _posalji_poruku(
        {"messaging_product": "whatsapp", "to": str(to), "type": "text",
         "text": {"body": text}},
        reply_to)
    ok = status == 200 and isinstance(data, dict) and "messages" in data
    if not ok:
        monitoring.warning(f"WhatsApp send_text nije uspio: HTTP {status} {data}",
                           source="whatsapp")
    return {"ok": ok, "status": status, "data": data}


def send_image(to, link, caption="", reply_to=None):
    """Pošalji sliku po javnom HTTPS linku (Meta je sama preuzme). Radi samo unutar
    24 h prozora (kao send_text). Koristi mozak za screenshotove prijedloga izmjena."""
    slika = {"link": str(link)}
    if caption:
        slika["caption"] = str(caption)[:1024]
    status, data = _posalji_poruku(
        {"messaging_product": "whatsapp", "to": str(to), "type": "image", "image": slika},
        reply_to)
    ok = status == 200 and isinstance(data, dict) and "messages" in data
    if not ok:
        monitoring.warning(f"WhatsApp send_image nije uspio: HTTP {status} {data}",
                           source="whatsapp")
    return {"ok": ok, "status": status, "data": data}


def download_media(media_id):
    """Preuzmi medij (npr. sliku računa) po media_id. Vrati (bytes, mime_type).
    Dvokorak: GET /{id} → {url, mime_type}; pa GET url (isti Bearer) → bajtovi."""
    r = requests.get(f"{GRAPH_BASE}/{media_id}",
                     headers={"Authorization": f"Bearer {_token()}"}, timeout=TIMEOUT)
    r.raise_for_status()
    meta = r.json()
    url = meta.get("url")
    mime = meta.get("mime_type") or "image/jpeg"
    if not url:
        raise WhatsAppError("Media URL nedostupan u odgovoru.")
    # Skidanje s lookaside.fbsbx.com traži isti Authorization header.
    r2 = requests.get(url, headers={"Authorization": f"Bearer {_token()}"}, timeout=TIMEOUT)
    r2.raise_for_status()
    # mime zna doći kao "image/jpeg; codecs=..." → uzmi samo tip
    return r2.content, mime.split(";")[0].strip()


def send_buttons(to, body, buttons, header_image=None, reply_to=None):
    """Interaktivna poruka s do 3 reply-gumba. buttons = [(id, naslov), …].
    header_image = javni HTTPS link slike koja ide iznad teksta (opcionalno).
    Radi samo unutar 24 h prozora (kao i send_text)."""
    btns = [{"type": "reply", "reply": {"id": bid, "title": naslov[:20]}}
            for bid, naslov in buttons[:3]]
    inter = {"type": "button", "body": {"text": body[:1024]},
             "action": {"buttons": btns}}
    if header_image:
        inter["header"] = {"type": "image", "image": {"link": str(header_image)}}
    status, data = _posalji_poruku(
        {"messaging_product": "whatsapp", "to": str(to), "type": "interactive",
         "interactive": inter},
        reply_to)
    ok = status == 200 and isinstance(data, dict) and "messages" in data
    if not ok:
        monitoring.warning(f"WhatsApp send_buttons nije uspio: HTTP {status} {data}",
                           source="whatsapp")
    return {"ok": ok, "status": status, "data": data}


def send_list(to, body, button_label, rows, header=None):
    """Interaktivni IZBORNIK (list) s do 10 stavki — više od 3 gumba.
    rows = [(id, naslov, opis), …] (opis može biti ""). Radi unutar 24 h prozora.
    Naslov stavke max 24 znaka, opis max 72, gumb max 20."""
    r = [{"id": str(rid)[:200], "title": naslov[:24],
          **({"description": opis[:72]} if opis else {})}
         for rid, naslov, opis in rows[:10]]
    inter = {"type": "list",
             "body": {"text": body[:1024]},
             "action": {"button": button_label[:20],
                        "sections": [{"title": "Opcije", "rows": r}]}}
    if header:
        inter["header"] = {"type": "text", "text": header[:60]}
    status, data = _post(
        f"{_phone_id()}/messages",
        {"messaging_product": "whatsapp", "to": str(to), "type": "interactive",
         "interactive": inter},
    )
    ok = status == 200 and isinstance(data, dict) and "messages" in data
    if not ok:
        monitoring.warning(f"WhatsApp send_list nije uspio: HTTP {status} {data}",
                           source="whatsapp")
    return {"ok": ok, "status": status, "data": data}


def debug_token():
    """Provjeri metapodatke WHATSAPP_TOKEN-a preko Graph /debug_token — BEZ
    otkrivanja samog tokena. Vrati {ok, status, data}. Ključno u data['data']:
      expires_at == 0            -> token NIKAD ne istječe (permanentni System User)
      expires_at == <timestamp>  -> istječe (privremeni token, treba zamjena)
      type / is_valid / scopes   -> vrsta, valjanost, dodijeljene dozvole
    Self-debug (isti token kao input i access) radi za System User tokene te app.
    """
    t = _token()
    r = requests.get(f"{GRAPH_BASE}/debug_token",
                     params={"input_token": t, "access_token": t}, timeout=TIMEOUT)
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text}
    ok = (r.status_code == 200 and isinstance(data, dict)
          and isinstance(data.get("data"), dict))
    if not ok:
        monitoring.warning(f"WhatsApp debug_token nije uspio: HTTP {r.status_code} {data}",
                           source="whatsapp")
    return {"ok": ok, "status": r.status_code, "data": data}


def _waba_id():
    """WABA ID iz env-a; fallback na poznati (nije osjetljivo, u STANJE_PROJEKTA)."""
    return os.getenv("WHATSAPP_WABA_ID", "1482419453685574").strip()


def list_templates(waba_id=None):
    """Popis predložaka i njihov status s Graph API-ja (scope
    whatsapp_business_management). Vrati {ok, status, data}; data['data'] je
    lista {name, status, category, language}. Status: APPROVED/PENDING/REJECTED…
    waba_id: ako se ne zada, koristi _waba_id() (env/fallback)."""
    waba = (waba_id or _waba_id()).strip()
    if not waba:
        raise WhatsAppError("WHATSAPP_WABA_ID nije postavljen.")
    r = requests.get(
        f"{GRAPH_BASE}/{waba}/message_templates",
        headers={"Authorization": f"Bearer {_token()}"},
        params={"fields": "name,status,category,language", "limit": 200},
        timeout=TIMEOUT)
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text}
    ok = (r.status_code == 200 and isinstance(data, dict)
          and isinstance(data.get("data"), list))
    if not ok:
        monitoring.warning(f"WhatsApp list_templates nije uspio: HTTP {r.status_code} {data}",
                           source="whatsapp")
    return {"ok": ok, "status": r.status_code, "data": data}


def list_wabas():
    """Sve WABA-e dodijeljene ovom (System User) tokenu — da vidimo GDJE su
    predlošci i kojoj WABA-i pripada broj. Vrati {ok, status, wabas:[{id,name}]}.
    Koristi /me?fields=assigned_whatsapp_business_accounts (System User node)."""
    r = requests.get(
        f"{GRAPH_BASE}/me",
        headers={"Authorization": f"Bearer {_token()}"},
        params={"fields": "id,name,assigned_whatsapp_business_accounts.limit(50){id,name}"},
        timeout=TIMEOUT)
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text}
    wabas = []
    if isinstance(data, dict):
        awba = data.get("assigned_whatsapp_business_accounts")
        if isinstance(awba, dict):
            wabas = [w for w in (awba.get("data") or []) if isinstance(w, dict)]
    ok = r.status_code == 200 and bool(wabas)
    if not ok:
        monitoring.warning(f"WhatsApp list_wabas nije uspio/prazan: HTTP {r.status_code} {data}",
                           source="whatsapp")
    return {"ok": ok, "status": r.status_code, "wabas": wabas, "data": data}


def create_template(name, category, language, components, waba_id=None):
    """Kreiraj Message Template na WABA-i (scope whatsapp_business_management).
    category: 'UTILITY'/'MARKETING'/'AUTHENTICATION'; language npr. 'hr'.
    components: Graph lista (BODY/FOOTER/…). Vrati {ok, status, data}; Meta na
    uspjeh vraća {id, status:'PENDING', category}. Ne baca na HTTP grešci."""
    waba = (waba_id or _waba_id()).strip()
    if not waba:
        raise WhatsAppError("WHATSAPP_WABA_ID nije postavljen.")
    payload = {"name": name, "language": language,
               "category": category, "components": components}
    r = requests.post(f"{GRAPH_BASE}/{waba}/message_templates",
                      headers=_headers(), json=payload, timeout=TIMEOUT)
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text}
    ok = (r.status_code == 200 and isinstance(data, dict)
          and (data.get("id") or data.get("status")))
    if not ok:
        monitoring.warning(f"WhatsApp create_template '{name}' nije uspio: "
                           f"HTTP {r.status_code} {data}", source="whatsapp")
    return {"ok": bool(ok), "status": r.status_code, "data": data}


def opisi_gresku(res):
    """Pretvori {ok,status,data} u čitljiv sažetak (za Telegram/log)."""
    d = res.get("data") if isinstance(res, dict) else None
    err = d.get("error", {}) if isinstance(d, dict) else {}
    if not isinstance(err, dict):
        err = {}
    dijelovi = [f"HTTP {res.get('status')}"]
    if err.get("message"):
        dijelovi.append(f"poruka: {err['message']}")
    if err.get("code") is not None:
        sub = err.get("error_subcode")
        dijelovi.append(f"kod: {err['code']}" + (f"/{sub}" if sub else ""))
    ed = err.get("error_data")
    if isinstance(ed, dict) and ed.get("details"):
        dijelovi.append(f"detalji: {ed['details']}")
    return " · ".join(dijelovi)
