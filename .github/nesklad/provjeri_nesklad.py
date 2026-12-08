"""Satna provjera nesklada stranica mehaničara ↔ Plan radione (Toni 08.12.2026.).

Prijava bez lozinke: GitHubov OIDC token → račun „nocni-test" (samo čita). Pita
GET /api/paznja/nesklad i javlja Mozgu (sustav „rn-nesklad"): „ok" ili „greska" s popisom,
da ga agent popravi. Mehaničarske stranice, poruke i obavijesti se ne diraju.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

BASE = os.environ.get("APP_URL", "https://bravel-radni-nalozi.fly.dev")
MOZAK = "https://moj-mozak.fly.dev/api/javi"


def _zahtjev(url: str, zaglavlja: dict | None = None, tijelo: dict | None = None, timeout: int = 60) -> dict:
    podaci = json.dumps(tijelo).encode() if tijelo is not None else None
    req = urllib.request.Request(url, data=podaci, headers={"Content-Type": "application/json", **(zaglavlja or {})},
                                 method="POST" if tijelo is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def _prijava() -> str:
    url, tok = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"], os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
    gh = _zahtjev(url + "&audience=bravel-radni-nalozi", {"Authorization": "bearer " + tok})["value"]
    return _zahtjev(BASE + "/api/auth/nocni-test", tijelo={"token": gh})["access_token"]


def main() -> int:
    try:
        r = _zahtjev(BASE + "/api/paznja/nesklad", {"Authorization": "Bearer " + _prijava()}, timeout=120)
        if r.get("ukupno"):
            status = "greska"
            poruka = f"⚠ {r['ukupno']} nesklada stranica mehaničara ↔ Plan: " + "; ".join(r["nesklad"])
        else:
            status = "ok"
            poruka = f"✅ Stranice mehaničara i Plan se slažu ({r.get('provjereno_mehanicara', 0)} mehaničara)."
    except Exception as e:  # noqa: BLE001
        status, poruka = "greska", f"❌ Provjera nesklada nije prošla: {type(e).__name__}: {e}"
    print(status, poruka)
    t = os.environ.get("MOZAK_JAVI_TOKEN", "")
    if t:
        try:
            _zahtjev(MOZAK, {"X-Mozak-Token": t},
                     {"sustav": "rn-nesklad", "naziv": "RN — stranica mehaničara ↔ Plan radione",
                      "status": status, "poruka": poruka[:900], "interval_min": 180}, timeout=30)
            print("Mozak: javljeno")
        except Exception as e:  # noqa: BLE001
            print("::warning::Mozak nedostupan:", e)
    else:
        print("::warning::MOZAK_JAVI_TOKEN nije postavljen")
    return 0


if __name__ == "__main__":
    sys.exit(main())
