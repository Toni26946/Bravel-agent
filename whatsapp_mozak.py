# ===================================================================
#  WHATSAPP → MOZAK: prijave kvarova / izmjena aplikacija (16.11.2026.)
#
#  Tonijevi ljudi (popis brojeva vodi MOZAK na moj-mozak.fly.dev/whatsapp)
#  pišu na Bravelov WhatsApp kad nešto ne radi u aplikacijama. Bot svaku
#  TEKSTUALNU dolaznu poruku prvo ponudi mozgu:
#    POST {MOZAK_WA_URL}  (X-Mozak-WA = MOZAK_WA_KLJUC)  {od, ime, tekst, id}
#    ← {"preuzeto": bool, "odgovor": str|None}
#  preuzeto=True  → mozak je to uzeo (zadatak agentu / čeka Tonija); bot pošalje
#                   „odgovor" pošiljatelju i NE nastavlja svojim tokom.
#  preuzeto=False → bot radi kao i dosad (računi, obavijest vlasnicima).
#
#  Kad agent popravi, mozak javi pošiljatelju preko POST /api/whatsapp/posalji
#  (web_api.py) — dopušteno SAMO brojevima koje je mozak preuzeo u zadnjih
#  7 dana (zapis u /data/wa_mozak.json), pa ključ ne može slati drugima.
#  Bez MOZAK_WA_KLJUC je sve isključeno (bot radi točno kao prije).
#
#  Gumbi (WhatsApp asistent, 10.12.2026.): /api/whatsapp/posalji smije uz tekst
#  poslati do 3 ponuđena odgovora kao reply-gumbe (id „mozak_1…3"). Klik na takav
#  gumb vraća se mozgu kao obična tekstualna poruka s tekstom gumba. Gumbi ostalih
#  tokova bota (paljenje, prikolica, računi) mozak ne dira.
# ===================================================================
import json
import os
import threading
import time

import requests

_URL = os.getenv("MOZAK_WA_URL", "https://moj-mozak.fly.dev/api/whatsapp/bravel").strip()
_TRAJANJE = 7 * 86400
_DATOTEKA = "/data/wa_mozak.json" if os.path.isdir("/data") else "wa_mozak.json"
_lock = threading.Lock()


def kljuc():
    return os.getenv("MOZAK_WA_KLJUC", "").strip()


def ukljuceno():
    return bool(kljuc())


def _norm(broj):
    d = "".join(c for c in str(broj or "") if c.isdigit())
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("0"):
        d = "385" + d[1:]
    return d


def _ucitaj():
    try:
        with open(_DATOTEKA, encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _zapamti(broj):
    """Mozak je preuzeo poruku s ovog broja → smije mu odgovoriti idućih 7 dana."""
    with _lock:
        d = _ucitaj()
        sad = time.time()
        d = {b: t for b, t in d.items() if sad - t < _TRAJANJE}
        d[_norm(broj)] = sad
        try:
            with open(_DATOTEKA, "w", encoding="utf-8") as f:
                json.dump(d, f)
        except Exception:
            pass


# Citat izvorne poruke (Toni 11.12.2026.): odgovori mozga idu kao WhatsApp „Odgovori"
# na prijaviteljevu poruku. Bot pamti koju je poruku (wamid) mozak pretvorio u koji
# zadatak, pa „Riješeno" / pitanje agenta za taj zadatak citira izvornu prijavu.
_CITATI = "/data/wa_mozak_citati.json" if os.path.isdir("/data") else "wa_mozak_citati.json"


def _ucitaj_citate():
    try:
        with open(_CITATI, encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def zapamti_citat(zadatak, broj, wamid):
    """Zadatak (iz mozga) → izvorna poruka prijavitelja. Ne prepisuje postojeći zapis:
    prva poruka koja je otvorila zadatak ostaje ona koju „Riješeno" citira."""
    if not zadatak or not str(wamid or "").startswith("wamid."):
        return
    with _lock:
        d = _ucitaj_citate()
        sad = time.time()
        d = {k: v for k, v in d.items() if sad - (v.get("t") or 0) < _TRAJANJE}
        d.setdefault(str(zadatak), {"broj": _norm(broj), "wamid": str(wamid), "t": sad})
        try:
            with open(_CITATI, "w", encoding="utf-8") as f:
                json.dump(d, f)
        except Exception:
            pass


def citat_za(broj, zadatak=None, odgovor_na=None):
    """wamid koji poruka mozga treba citirati: izričit „odgovor_na", inače izvorna poruka
    zadatka (samo ako je s istog broja). Ništa → None (poruka ide bez citata)."""
    on = str(odgovor_na or "").strip()
    if on.startswith("wamid."):
        return on
    if zadatak:
        z = _ucitaj_citate().get(str(zadatak)) or {}
        if z.get("broj") == _norm(broj) and time.time() - (z.get("t") or 0) < _TRAJANJE:
            return z.get("wamid")
    return None


def dozvoljen(broj):
    """Smije li mozak (i globalno ugašeno slanje) poslati poruku ovom broju."""
    if not ukljuceno():
        return False
    t = _ucitaj().get(_norm(broj))
    return bool(t) and time.time() - t < _TRAJANJE


GUMB_PREFIKS = "mozak_"
MAX_GUMBA = 3
MAX_GUMB_ZNAKOVA = 20   # Meta: naslov reply-gumba najviše 20 znakova
MAX_TIJELO = 1024       # Meta: tijelo interaktivne poruke najviše 1024 znaka


def je_gumb_mozga(msg):
    """Je li poruka klik na gumb koji je poslao mozak (id „mozak_…")."""
    if msg.get("type") != "interactive":
        return False
    br = (msg.get("interactive") or {}).get("button_reply") or {}
    return str(br.get("id") or "").startswith(GUMB_PREFIKS)


def provjeri_gumbe(gumbi):
    """Vrati (lista_naslova, None) ili (None, greška). Prazno/None → ([], None)."""
    if gumbi in (None, "", []):
        return [], None
    if not isinstance(gumbi, list):
        return None, "gumbi moraju biti lista tekstova."
    naslovi = [" ".join(str(g or "").split()) for g in gumbi]
    if len(naslovi) > MAX_GUMBA:
        return None, f"Najviše {MAX_GUMBA} gumba."
    if any(not n for n in naslovi):
        return None, "Gumb ne smije biti prazan."
    if any(len(n) > MAX_GUMB_ZNAKOVA for n in naslovi):
        return None, f"Tekst gumba najviše {MAX_GUMB_ZNAKOVA} znakova."
    if len({n.lower() for n in naslovi}) != len(naslovi):
        return None, "Gumbi moraju biti različiti."
    return naslovi, None


def posalji_s_gumbima(broj, tekst, naslovi, slika=None, reply_to=None):
    """Pošalji tekst s reply-gumbima (i slikom kao zaglavljem). Predug tekst ide prvo
    kao obična poruka, a gumbi odmah iza nje (tijelo interaktivne poruke max 1024)."""
    import whatsapp
    gumbi = [(f"{GUMB_PREFIKS}{i}", n) for i, n in enumerate(naslovi, 1)]
    tijelo = tekst
    if len(tekst) > MAX_TIJELO:
        res = whatsapp.send_text(broj, tekst, reply_to=reply_to)
        if not res.get("ok"):
            return res
        tijelo = "👇"
        reply_to = None     # citat je već na tekstu iznad
    return whatsapp.send_buttons(broj, tijelo, gumbi, header_image=slika, reply_to=reply_to)


def _tekst_i_slika(msg):
    """(tekst, media_id) — tekst poruke, ili slika (s opisom ili bez). Mozak sam odluči:
    slike od NEPOZNATIH brojeva vrati (preuzeto=False) pa idu kao i dosad."""
    tip = msg.get("type")
    if tip == "text":
        return ((msg.get("text") or {}).get("body") or "").strip(), None
    if je_gumb_mozga(msg):
        # klik na gumb koji je poslao mozak → mozgu kao obična poruka s tekstom gumba
        br = (msg.get("interactive") or {}).get("button_reply") or {}
        return str(br.get("title") or "").strip(), None
    if tip in ("image", "document", "video"):
        m = msg.get(tip) or {}
        if tip == "document" and not str(m.get("mime_type") or "").startswith(("image/", "video/")):
            return "", None
        if m.get("id"):
            return (m.get("caption") or "").strip(), m["id"]
    return "", None


def _je_video(msg):
    """Video poruka (ili dokument s video/* tipom) – Toni 19.11.2026.: tatin video se izgubio."""
    tip = msg.get("type")
    return tip == "video" or (tip == "document" and
                              str((msg.get("document") or {}).get("mime_type") or "").startswith("video/"))


def _posalji_sliku(zid, media_id):
    """Skini sliku s WhatsAppa i priloži je zadatku u mozgu (best-effort)."""
    try:
        import whatsapp
        sadrzaj, mime = whatsapp.download_media(media_id)
        url = _URL.rstrip("/") + f"/slika/{zid}"
        # video: mozak ga spremi i izvuče sličice (traje dulje od slike)
        requests.post(url, timeout=120 if mime.startswith("video/") else 40,
                      headers={"X-Mozak-WA": kljuc(), "Content-Type": mime},
                      data=sadrzaj)
    except Exception:
        pass


def ponudi(frm, ime, msg):
    """Ponudi poruku (tekst, ili sliku s opisom) mozgu. Vrati True ako ju je mozak preuzeo
    (tada je odgovor već poslan). Bilo kakva greška → False (bot nastavlja kao prije)."""
    if not ukljuceno():
        return False
    tekst, media_id = _tekst_i_slika(msg)
    if not tekst and not media_id:
        return False
    tijelo = {"od": frm, "ime": ime, "tekst": tekst, "id": msg.get("id") or "",
              "slika": bool(media_id), "video": bool(media_id) and _je_video(msg)}
    try:
        # AI nadzornik (08.12.2026.): osoba pod nadzorom → mozak preuzima njen odgovor (ne Telegram)
        import whatsapp_nadzor
        nadzor = whatsapp_nadzor.osoba_za(frm)
        if nadzor:
            tijelo["nadzor"] = nadzor
    except Exception:
        pass
    try:
        r = requests.post(_URL, timeout=25, headers={"X-Mozak-WA": kljuc()}, json=tijelo)
        if r.status_code != 200:
            return False
        rez = r.json()
    except Exception:
        return False
    if not rez.get("preuzeto"):
        return False
    _zapamti(frm)
    wamid = msg.get("id") or ""
    if rez.get("zadatak"):
        zapamti_citat(rez["zadatak"], frm, wamid)
    if media_id and rez.get("zadatak"):
        _posalji_sliku(rez["zadatak"], media_id)
    odgovor = (rez.get("odgovor") or "").strip()
    if odgovor:
        # „Zaprimljeno" / „Hvala, predano agentu" citira baš poruku na koju odgovara
        try:
            import whatsapp
            whatsapp.send_text(_norm(frm), odgovor, reply_to=wamid or None)
        except Exception:
            pass
    return True
