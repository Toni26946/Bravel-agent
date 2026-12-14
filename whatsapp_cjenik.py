# ============================================================
#  whatsapp_cjenik.py — cjenik kupca poslan na Bravelov WhatsApp
#
#  Ovlaštena osoba (Flota OS provjerava broj u Imeniku) pošalje PDF / sliku / Excel
#  s opisom (caption) „cjenik <kupac>". Privitak se proslijedi Flota OS-u
#  (POST /api/cjenici/wa-uvoz, ključ IMENIK_KLJUC), koji ga pročita i vrati tekst
#  odgovora. Cijene idu samo u Flotu — vozačima se ništa ne šalje.
#  Poruke bez opisa „cjenik…" NE hvata (računi/primke teku kao i dosad).
# ============================================================
import os

import requests

import monitoring
import whatsapp

_TIMEOUT = 150


def _caption(msg):
    tip = msg.get("type")
    if tip not in ("image", "document"):
        return None, None
    d = msg.get(tip) or {}
    return (d.get("caption") or "").strip(), d


def je_cjenik(msg):
    cap, _ = _caption(msg)
    return bool(cap) and cap.lower().startswith("cjenik")


def obradi(frm, ime, msg):
    """True ako je poruka cjenik (obrađena); False = pusti dalje."""
    if not je_cjenik(msg):
        return False
    kljuc = os.getenv("IMENIK_KLJUC", "").strip()
    if not kljuc:
        return False
    cap, d = _caption(msg)
    kupac = cap[len("cjenik"):].strip(" :-")
    try:
        whatsapp.send_text(frm, "🔎 Čitam cjenik… (do 1 min)")
        b, mime = whatsapp.download_media(d.get("id"))
        naziv = d.get("filename") or ("cjenik.jpg" if mime.startswith("image") else "cjenik")
        url = os.getenv("FLOTA_OS_API_URL", "https://bravel-flota-os-api.fly.dev").strip().rstrip("/")
        r = requests.post(f"{url}/api/cjenici/wa-uvoz", headers={"X-Imenik-Kljuc": kljuc},
                          data={"kupac": kupac, "broj": frm}, files={"datoteka": (naziv, b, mime)}, timeout=_TIMEOUT)
        poruka = (r.json() or {}).get("poruka") if r.status_code == 200 else None
        whatsapp.send_text(frm, poruka or "❌ Cjenik nije obrađen. Učitaj ga u portalu: Plan naloga → Cjenici kupaca.")
    except Exception as e:  # noqa: BLE001
        monitoring.warning(f"WhatsApp cjenik: {type(e).__name__}", source="wa_cjenik")
        try:
            whatsapp.send_text(frm, "❌ Cjenik nije obrađen. Učitaj ga u portalu: Plan naloga → Cjenici kupaca.")
        except Exception:  # noqa: BLE001
            pass
    return True
