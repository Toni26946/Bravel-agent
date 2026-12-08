# ===================================================================
#  AI NADZORNIK — popis osoba čije WhatsApp ODGOVORE preuzima mozak (Toni 08.12.2026.)
#
#  Flota OS (tko_sto_radi → nadzornik) šalje podsjetnik zaposleniku koji je 🔴 na kartici
#  „Tko što radi" (zasad samo Karthick). Njegovi odgovori NE idu vlasnicima na Telegram, nego
#  mozgu (whatsapp_mozak.ponudi s poljem „nadzor") → zadatak agentu u oblaku, koji upiše
#  odgovor u portal i potvrdi mu.
#
#  Flota prijavi osobu: POST /api/nadzor/osoba {broj, osoba} (X-Api-Key) ili uz slanje
#  podsjetnika (/api/vozac/nalog s poljem „nadzor"). Zapis vrijedi 30 dana od zadnje prijave.
#  Spremamo samo broj → ime osobe i tekst zadnjeg podsjetnika (kontekst za agenta).
# ===================================================================
import json
import os
import threading
import time

_TRAJANJE = 30 * 86400
_DATOTEKA = "/data/wa_nadzor.json" if os.path.isdir("/data") else "wa_nadzor.json"
_lock = threading.Lock()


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


def zapamti(broj, osoba, poruka=None):
    """Prijavi (ili osvježi) osobu pod nadzorom. `poruka` = tekst zadnjeg podsjetnika (ako je poslan)."""
    b = _norm(broj)
    osoba = " ".join(str(osoba or "").split())[:80]
    if not b or not osoba:
        return False
    with _lock:
        d = _ucitaj()
        sad = time.time()
        d = {k: v for k, v in d.items() if isinstance(v, dict) and sad - float(v.get("t") or 0) < _TRAJANJE}
        z = d.get(b) or {}
        z.update({"osoba": osoba, "t": sad})
        if poruka:
            z["zadnja"] = str(poruka)[:900]
            z["zadnja_t"] = sad
        d[b] = z
        try:
            with open(_DATOTEKA, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
        except Exception:
            return False
    return True


def osoba_za(broj):
    """{osoba, zadnja, zadnja_t} za broj pod nadzorom, inače None."""
    z = _ucitaj().get(_norm(broj))
    if not isinstance(z, dict) or time.time() - float(z.get("t") or 0) >= _TRAJANJE:
        return None
    return {"osoba": z.get("osoba") or "", "zadnja": z.get("zadnja") or "", "zadnja_t": z.get("zadnja_t")}
