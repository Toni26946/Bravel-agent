# ===================================================================
#  KOPIJA WHATSAPP RAZGOVORA U MOZAK (Toni 10.12.2026.)
#
#  Svaka DOLAZNA poruka (djelatnik/vozač piše na Bravelov broj) i svaka naša
#  ODLAZNA poruka (uspješno predana Meti) ide kao kopija u moj-mozak:
#    POST {MOZAK_RAZGOVOR_URL}  (X-Mozak-WA = MOZAK_WA_KLJUC)
#    {broj, ime, smjer: ulaz|izlaz, izvor: whatsapp, tekst, id, vrijeme}
#  pa Toni i dispečer na moj-mozak.fly.dev/razgovori za 2 s vide cijeli razgovor.
#
#  Fire-and-forget: zaseban thread, timeout 3 s, svaka greška se proguta (samo
#  kratak zapis BEZ broja i sadržaja). Bez MOZAK_WA_KLJUC je isključeno.
#  Slika/glas/dokument → „[slika]“ / „[glasovna]“ / „[dokument]“ (+ opis ako ga ima).
# ===================================================================
import os
import threading
import time

import requests

_URL = os.getenv("MOZAK_RAZGOVOR_URL", "https://moj-mozak.fly.dev/api/kod/wa-poruka").strip()
_TIMEOUT = 3


def _kljuc():
    return os.getenv("MOZAK_WA_KLJUC", "").strip()


def _vrijeme(ts=None):
    t = float(ts) if ts not in (None, "") else time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def tekst_dolazne(msg):
    """Meta poruka → tekst za razgovor."""
    if not isinstance(msg, dict):
        return ""
    v = str(msg.get("type") or "")
    if v == "text":
        return str((msg.get("text") or {}).get("body") or "")
    if v == "interactive":
        i = msg.get("interactive") or {}
        r = i.get("button_reply") or i.get("list_reply") or {}
        return f"[gumb] {r.get('title') or ''}".strip()
    if v == "button":
        return f"[gumb] {(msg.get('button') or {}).get('text') or ''}".strip()
    oznake = {"image": "[slika]", "audio": "[glasovna]", "voice": "[glasovna]", "video": "[video]",
              "document": "[dokument]", "sticker": "[naljepnica]", "location": "[lokacija]",
              "contacts": "[kontakt]", "reaction": "[reakcija]"}
    oz = oznake.get(v, f"[{v or 'poruka'}]")
    if v == "location":
        lok = msg.get("location") or {}
        return f"{oz} {lok.get('latitude', '')},{lok.get('longitude', '')} {lok.get('name') or ''}".strip()
    if v == "reaction":
        return f"{oz} {(msg.get('reaction') or {}).get('emoji') or ''}".strip()
    med = msg.get(v) or {}
    opis = med.get("caption") or med.get("filename") or "" if isinstance(med, dict) else ""
    return f"{oz} {opis}".strip()


def _posalji(poruka):
    try:
        requests.post(_URL, json=poruka, headers={"X-Mozak-WA": _kljuc()}, timeout=_TIMEOUT)
    except Exception as e:
        print(f"[mozak_kopija] nije poslano: {type(e).__name__}", flush=True)   # bez broja i sadržaja


def _u_pozadini(poruka):
    if not _kljuc() or not poruka.get("tekst"):
        return
    try:
        threading.Thread(target=_posalji, args=(poruka,), daemon=True).start()
    except Exception:
        pass


def dolazna(broj, ime, msg):
    """Poziva webhook za svaku dolaznu poruku. Nikad ne baca iznimku."""
    try:
        ime = "" if not ime or str(ime) == str(broj) else str(ime)
        _u_pozadini({"broj": str(broj or ""), "ime": ime[:60], "smjer": "ulaz", "izvor": "whatsapp",
                     "tekst": tekst_dolazne(msg)[:4000], "id": str(msg.get("id") or "") or None,
                     "vrijeme": _vrijeme(msg.get("timestamp")),
                     "meta": {"vrsta": str(msg.get("type") or "")}})
    except Exception as e:
        print(f"[mozak_kopija] dolazna greška: {type(e).__name__}", flush=True)


def odlazna(payload, data):
    """Poziva whatsapp._post nakon USPJEŠNO predane poruke. Nikad ne baca iznimku."""
    try:
        if not isinstance(payload, dict):
            return
        import whatsapp_dostava
        vrsta, tekst, opis = whatsapp_dostava._sadrzaj(payload)
        if vrsta == "template":
            tmpl = payload.get("template") or {}
            param = []
            for k in tmpl.get("components") or []:
                param += [str(p.get("text") or "") for p in k.get("parameters") or [] if p.get("type") == "text"]
            tekst = f"[{opis}] " + " | ".join(p for p in param if p)
        elif vrsta == "image":
            tekst = "[slika] " + str((payload.get("image") or {}).get("caption") or "")
        if not (tekst or "").strip():
            tekst = f"[{opis}]"
        try:
            mid = (data or {}).get("messages", [{}])[0].get("id")
        except Exception:
            mid = None
        broj = str(payload.get("to") or "")
        ime = ""
        try:
            k = whatsapp_dostava._jedan("SELECT ime FROM wa_kontakt WHERE broj=?", (broj,))
            ime = (k or {}).get("ime") or ""
        except Exception:
            pass
        _u_pozadini({"broj": broj, "ime": ime, "smjer": "izlaz", "izvor": "whatsapp",
                     "tekst": tekst.strip()[:4000], "id": f"izlaz:{mid}" if mid else None,
                     "vrijeme": _vrijeme(), "meta": {"vrsta": vrsta}})
    except Exception as e:
        print(f"[mozak_kopija] odlazna greška: {type(e).__name__}", flush=True)
