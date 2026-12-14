# ============================================================
#  WHATSAPP POTPIS — provjera da dolazni webhook stvarno šalje Meta
#
#  Meta svaki POST na /whatsapp/webhook potpisuje zaglavljem
#      X-Hub-Signature-256: sha256=<hex HMAC-SHA256(tijelo, App Secret)>
#  App Secret = Meta app „Bravel" → App settings → Basic → App secret,
#  na fly-u kao tajna WHATSAPP_APP_SECRET (postavlja se postavi_wa_app_secret.bat).
#
#  Ponašanje (Toni 14.12.2026.):
#    - tajna postavljena  → potpis MORA odgovarati, inače 403 (lažne poruke odbijene)
#    - tajna NIJE postavljena → propušta, ali u log jednom upozorenje (da ne prekine
#      prave prijave dok tajna ne stigne)
#  U log nikad ne idu tijelo poruke, brojevi ni potpis — samo razlog odbijanja.
#  Čisti stdlib (testira se bez aiohttp-a).
# ============================================================

import hashlib
import hmac
import os

ZAGLAVLJE = "X-Hub-Signature-256"
_PREFIKS = "sha256="

_upozoreno_bez_tajne = False


def tajna():
    """App Secret iz okoline (čita se svaki put — testovi ga mijenjaju)."""
    return os.getenv("WHATSAPP_APP_SECRET", "").strip()


def ukljuceno():
    return bool(tajna())


def izracunaj(tijelo, kljuc):
    """Očekivana vrijednost zaglavlja za dano tijelo (bytes) i tajnu."""
    return _PREFIKS + hmac.new(kljuc.encode("utf-8"), tijelo, hashlib.sha256).hexdigest()


def provjeri(tijelo, zaglavlje, kljuc=None):
    """Vrati (ok, razlog). razlog je kratak tekst za log (bez korisničkih podataka).
    Bez tajne → (True, "bez_tajne")."""
    global _upozoreno_bez_tajne
    kljuc = tajna() if kljuc is None else kljuc
    if not kljuc:
        if not _upozoreno_bez_tajne:
            _upozoreno_bez_tajne = True
            print("[web_api] UPOZORENJE: WHATSAPP_APP_SECRET nije postavljen — potpis "
                  "WhatsApp webhooka se NE provjerava (postavi tajnu da se uključi).", flush=True)
        return True, "bez_tajne"
    if not zaglavlje:
        return False, "nema potpisa"
    zaglavlje = zaglavlje.strip()
    if not zaglavlje.lower().startswith(_PREFIKS):
        return False, "krivi oblik potpisa"
    ocekivano = izracunaj(tijelo or b"", kljuc)
    # usporedba u konstantnom vremenu; hex usporedi bez obzira na velika/mala slova
    if hmac.compare_digest(ocekivano.lower(), zaglavlje.lower()):
        return True, "ok"
    return False, "potpis se ne slaže"
