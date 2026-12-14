# ============================================================
#  Postavi WHATSAPP_APP_SECRET na fly app bravel-agent (dvoklik: postavi_wa_app_secret.bat)
#
#  Tajna se upisuje NEVIDLJIVO (getpass), prvo se provjeri kod Mete da je ispravna
#  (krivi App Secret bi blokirao SVE prave WhatsApp poruke — 403), tek onda
#  `flyctl secrets set` (bot se sam restarta i provjera potpisa je uključena).
#  Tajna se nigdje ne ispisuje ni sprema.
# ============================================================
import getpass
import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

APP = "bravel-agent"
META_APP_ID = "910214341385042"   # Meta app „Bravel" (STANJE_PROJEKTA.md)


def _kraj(kod):
    input("\nPritisni Enter za zatvaranje...")
    sys.exit(kod)


def _provjeri_kod_mete(tajna):
    """True ako Meta prihvati App ID + App Secret (client_credentials)."""
    upit = urllib.parse.urlencode({"client_id": META_APP_ID, "client_secret": tajna,
                                   "grant_type": "client_credentials"})
    try:
        with urllib.request.urlopen(
                "https://graph.facebook.com/oauth/access_token?" + upit, timeout=20) as r:
            return "access_token" in json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError:
        return False


def main():
    print("Meta App Secret za WhatsApp (developers.facebook.com → app „Bravel” →")
    print("App settings → Basic → App secret → Show). Zalijepi ga (ne vidi se) pa Enter.\n")
    tajna = getpass.getpass("App Secret: ").strip()
    if not tajna:
        print("Ništa nije upisano — prekid.")
        _kraj(1)
    print("Provjeravam kod Mete...")
    try:
        ok = _provjeri_kod_mete(tajna)
    except Exception as e:
        print(f"Provjera kod Mete nije uspjela ({type(e).__name__}) — ništa nije postavljeno.")
        _kraj(1)
    if not ok:
        print("Meta NE prihvaća ovaj App Secret — ništa nije postavljeno. Provjeri i pokušaj ponovno.")
        _kraj(1)
    print("Ispravan. Postavljam na fly (bot se restarta ~30 s)...")
    r = subprocess.run(["flyctl", "secrets", "set", f"WHATSAPP_APP_SECRET={tajna}", "-a", APP],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("flyctl nije uspio:")
        print((r.stderr or r.stdout).replace(tajna, "***"))
        _kraj(1)
    print("\nGOTOVO — provjera potpisa WhatsApp poruka je uključena.")
    _kraj(0)


if __name__ == "__main__":
    main()
