# ============================================================
#  WEB API - lagani HTTP server UZ Telegram bot (aiohttp)
#
#  Bot radi u polling modu (sync telebot). Ovaj modul podize aiohttp
#  server u ZASEBNOM daemon threadu s vlastitim asyncio loopom, pa NE
#  blokira Telegram polling ni scheduled jobove.
#
#  Rute:
#    GET /zdrav          -> {"status":"ok"}          (bez kljuca, health check)
#    GET /api/pozicije   -> pozicije vozila (Mobilisis), stiti X-Api-Key
#
#  Zastita: header X-Api-Key mora odgovarati env FLOTA_OS_KEY.
#  Kes: rezultat Mobilisis poziva se kesira 30 s (vise klijenata = 1 poziv).
#  Robusnost: Mobilisis nedostupan -> 503 + zadnji uspjesni rezultat
#             ("zastarjelo": true) ako postoji.
#  CORS: Access-Control-Allow-Origin "*" (demo faza) + OPTIONS preflight.
# ============================================================

import os
import json
import time
import asyncio
import threading
from datetime import datetime, timedelta, timezone

from aiohttp import web

import mobilisis
import benzinske
import podrska
import monitoring
import whatsapp_dostava
import whatsapp_pozivi
import whatsapp_potpis

# ---- Konfiguracija ----
PORT = 8080
CACHE_TTL = 30  # sekundi: unutar ovog prozora posluzujemo iz kesa

# Kod brzog restarta (npr. nakon `fly secrets set`) stari proces moze jos
# drzati port 8080 -> bind pada s OSError. Pokusaj vise puta prije predaje.
_BIND_RETRIES = 6
_BIND_RETRY_DELAY = 2.0  # sekundi izmedu pokusaja

_API_KEY = os.getenv("FLOTA_OS_KEY", "").strip()
# Zaseban ključ za radni-nalozi dispečer (da ne dijelimo FLOTA_OS_KEY s Flotom).
# Oba ključa su ravnopravna na web_api endpointima.
_DISPECER_KEY = os.getenv("DISPECER_KEY", "").strip()

# WhatsApp webhook: verify token (proizvoljan niz koji odaberemo; isti se
# upisuje u Meta App → WhatsApp → Configuration). _on_incoming je callback
# koji main.py registrira da proslijedi dolazne poruke na Telegram.
_WA_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip()
_on_incoming = None
_on_support = None   # callback za dolazne poruke iz živog chata (podrška)
_on_status = None    # callback(neuspjele) — neisporučene WhatsApp poruke (whatsapp_dostava)
# Slike prijedloga izmjena smiju doći SAMO s mozga (potpisani javni link /wa/s/…)
_MOZAK_SLIKE = os.getenv("MOZAK_SLIKE_PREFIKS", "https://moj-mozak.fly.dev/wa/s/").strip()

# ---- Kes zadnjeg uspjesnog dohvata (dijeljen unutar jednog event loopa) ----
#   ts   = time.monotonic() zadnjeg uspjesnog dohvata (za TTL)
#   iso  = ISO8601 UTC vrijeme tog dohvata (za "vrijeme_dohvata")
#   data = lista vozila (za posluzivanje i stale fallback)
_cache = {"ts": 0.0, "iso": None, "data": None}
_fetch_lock = None  # asyncio.Lock; kreira se unutar loopa u _run()


def _log(msg):
    print(f"[web_api] {msg}", flush=True)


def is_configured():
    """Server ima smisla dizati samo ako je zastitni kljuc postavljen."""
    return bool(_API_KEY)


# ==================== POMOCNO ====================

def _json(obj, status=200):
    """JSON odgovor s hrvatskim znakovima (ensure_ascii=False)."""
    return web.json_response(
        obj, status=status,
        dumps=lambda o: json.dumps(o, ensure_ascii=False),
    )


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _check_key(request):
    """Vrati None ako je kljuc ispravan, inace gotov (error) odgovor.
    Prihvaca FLOTA_OS_KEY (Flota OS) ili DISPECER_KEY (radni-nalozi) — ravnopravni."""
    valjani = [k for k in (_API_KEY, _DISPECER_KEY) if k]
    if not valjani:
        # Bez konfiguriranog kljuca nikoga ne mozemo autenticirati -> odbij.
        return _json({"error": "Server nije konfiguriran (FLOTA_OS_KEY)."},
                     status=503)
    if request.headers.get("X-Api-Key", "") not in valjani:
        return _json({"error": "Neispravan ili nedostajući X-Api-Key."},
                     status=401)
    return None


async def _get_positions_cached():
    """Vrati (vozila, iso, iz_kesa). Unutar 30 s posluzuje iz kesa; inace
    dohvaca s Mobilisisa (blokirajuci poziv u executoru). Vise istovremenih
    zahtjeva se serijalizira lockom pa se radi samo JEDAN poziv."""
    now = time.monotonic()
    if _cache["data"] is not None and (now - _cache["ts"]) < CACHE_TTL:
        return _cache["data"], _cache["iso"], True

    async with _fetch_lock:
        # Ponovna provjera: mozda je drugi zahtjev vec osvjezio kes.
        now = time.monotonic()
        if _cache["data"] is not None and (now - _cache["ts"]) < CACHE_TTL:
            return _cache["data"], _cache["iso"], True

        loop = asyncio.get_event_loop()
        data = await loop.run_in_executor(None, mobilisis.all_positions)
        iso = _now_iso()
        _cache.update(ts=time.monotonic(), iso=iso, data=data)
        return data, iso, False


# ==================== RUTE ====================

async def handle_zdrav(request):
    return _json({"status": "ok"})


async def handle_pozicije(request):
    err = _check_key(request)
    if err is not None:
        return err

    try:
        vozila, iso, iz_kesa = await _get_positions_cached()
    except Exception as e:
        _log(f"pozicije GRESKA: {e}")
        monitoring.error("Web API: dohvat pozicija nije uspio",
                         source="web_api", exc=e)
        body = {"error": f"Mobilisis trenutno nedostupan: {e}"}
        # Stale fallback: zadnji uspjesni rezultat ako postoji.
        if _cache["data"] is not None:
            body["zastarjelo"] = True
            body["vrijeme_dohvata"] = _cache["iso"]
            body["iz_kesa"] = True
            body["vozila"] = _cache["data"]
        return _json(body, status=503)

    return _json({
        "vrijeme_dohvata": iso,
        "iz_kesa": iz_kesa,
        "vozila": vozila,
    })


async def handle_gps_uredaji(request):
    """GET /api/gps-uredaji — svi GPS uređaji iz Mobilisisa i njihov GB (štiti X-Api-Key)."""
    err = _check_key(request)
    if err is not None:
        return err
    try:
        loop = asyncio.get_event_loop()
        lista = await loop.run_in_executor(None, mobilisis.uredaji_s_gb)
    except Exception as e:  # noqa: BLE001
        _log(f"gps-uredaji GRESKA: {e}")
        return _json({"error": f"Mobilisis nedostupan: {e}"}, status=503)
    return _json({"uredaji": lista})


async def handle_gps_uredaj_veza(request):
    """POST /api/gps-uredaji {id, gb, naziv?} — ručno poveži uređaj s GB-om (gb "" = odspoji)."""
    err = _check_key(request)
    if err is not None:
        return err
    try:
        body = await request.json()
    except Exception:
        return _json({"ok": False, "error": "Neispravan JSON."}, status=400)
    uid = str(body.get("id") or "").strip()
    gb = str(body.get("gb") or "").strip()
    if not uid:
        return _json({"ok": False, "error": "Nedostaje id uređaja."}, status=400)
    if gb and not gb.isdigit():
        return _json({"ok": False, "error": "GB mora biti broj."}, status=400)
    import gps_uredaji
    veza = gps_uredaji.zapamti(uid, gb, "rucno", str(body.get("naziv") or ""))
    _cache["ts"] = 0.0   # da se nova veza odmah vidi u pozicijama
    _log(f"gps-uredaj {uid} → GB {gb or '—'} (ručno)")
    return _json({"ok": True, "veza": veza})


async def handle_putanja(request):
    """Ruta (povijest kretanja) jednog vozila za zadnjih 'sati' sati.
    GET /api/putanja?reg=<registracija>&sati=<broj>  (štiti X-Api-Key)."""
    err = _check_key(request)
    if err is not None:
        return err

    reg = (request.query.get("reg") or "").strip()
    if not reg:
        return _json({"error": "Nedostaje parametar 'reg'."}, status=400)
    try:
        sati = float(request.query.get("sati", "6"))
    except ValueError:
        sati = 6.0
    sati = max(0.5, min(sati, 336.0))  # ograniči raspon (0.5 h – 14 dana)

    # Opcionalno APSOLUTNI raspon: od/do u ms (UTC epoch). Bez toga stari tjedan (> 14 dana
    # unatrag) nije bio dohvatljiv jer „zadnjih N sati" staje na 14 dana (kvar 09.12.2026.).
    # Najviše 31 dan po zahtjevu (Mobilisis dohvaćamo u 24-satnim prozorima).
    frm = to = None
    try:
        od_ms = request.query.get("od")
        do_ms = request.query.get("do")
        if od_ms:
            frm = datetime.fromtimestamp(float(od_ms) / 1000, tz=timezone.utc)
            to = datetime.fromtimestamp(float(do_ms) / 1000, tz=timezone.utc) if do_ms else None
    except (ValueError, OverflowError, OSError):
        return _json({"error": "Neispravan 'od'/'do' (ms)."}, status=400)
    if frm is not None:
        kraj = to or datetime.now(timezone.utc)
        if kraj <= frm:
            return _json({"error": "'do' mora biti nakon 'od'."}, status=400)
        if kraj - frm > timedelta(days=31):
            frm = kraj - timedelta(days=31)

    try:
        loop = asyncio.get_event_loop()
        rez = await loop.run_in_executor(
            None, lambda: mobilisis.putanja_za_reg(reg, sati, frm, to))
    except Exception as e:
        _log(f"putanja GRESKA: {e}")
        monitoring.error("Web API: dohvat putanje nije uspio",
                         source="web_api", exc=e)
        return _json({"error": f"Putanja nedostupna: {e}"}, status=503)

    return _json(rez)


async def handle_vozac_nalog(request):
    """POST /api/vozac/nalog — Flota OS (Plan naloga → 📨) šalje vozaču nalog s linkom na rutu.

    Tijelo: {"vozac": "Prezime Ime", "poruka": "jedna linija s linkom", "broj": "385…" (opcionalno)}.
    Broj: zadani iz Flote OS, inače iz WHATSAPP_DRIVERS po imenu. Šalje se VEĆ ODOBRENI predložak
    `poruka_dispecera` ({{1}} ime, {{2}} poruka) → radi i izvan 24 h prozora. Štiti X-Api-Key.
    Opcionalno: "slobodno": true → običan tekst (131047 → sam ponovi predloškom), "jezik": "hr"|"en",
    "opis" — čitljiv opis za praćenje dostave."""
    err = _check_key(request)
    if err is not None:
        return err
    try:
        body = await request.json()
    except Exception:
        return _json({"ok": False, "error": "Neispravan JSON."}, status=400)
    vozac = " ".join(str(body.get("vozac") or "").split())[:120]
    # parametar predloška ne smije imati novi red / tab / >4 razmaka (Meta pravilo)
    poruka = " ".join(str(body.get("poruka") or "").split())[:900]
    if not poruka:
        return _json({"ok": False, "error": "Poruka je prazna."}, status=400)
    try:
        import whatsapp
        import whatsapp_paljenje
        import whatsapp_racuni
        if not whatsapp.is_configured():
            return _json({"ok": False, "error": "WhatsApp nije konfiguriran na bravel-agentu."}, status=503)
        broj = whatsapp_racuni._norm_broj(body.get("broj")) if body.get("broj") else None
        if not broj:
            broj = whatsapp_paljenje._telefon_za_ime(vozac)
        if not broj:
            return _json({"ok": False, "error": f"Vozač „{vozac}” nema WhatsApp broj (WHATSAPP_DRIVERS) — upiši broj u Floti OS.",
                          "bez_broja": True}, status=404)
        ime = vozac.split()[-1] if len(vozac.split()) > 1 else (vozac or "vozaču")   # „Prezime Ime" → Ime
        jezik = body.get("jezik") if body.get("jezik") in ("hr", "en") else None
        loop = asyncio.get_event_loop()
        if body.get("slobodno"):
            # Slobodan tekst (bez hrvatskog okvira predloška) — npr. podsjetnik skladištaru na
            # engleskom (inventura, 09.12.2026.). Ako je 24 h prozor zatvoren (131047),
            # whatsapp_dostava isti sadržaj sam ponovi predloškom na jeziku primatelja.
            res = await loop.run_in_executor(None, lambda: whatsapp.send_text(broj, poruka))
        else:
            res = await loop.run_in_executor(None, lambda: whatsapp.send_template(
                broj, "poruka_dispecera", "hr",
                components=[{"type": "body", "parameters": [{"type": "text", "text": ime},
                                                            {"type": "text", "text": poruka}]}]))
        maska = broj[:5] + "…" + broj[-3:] if len(broj) > 8 else broj
        if res.get("ok"):
            # Meta je samo PRIMILA poruku; isporuku javlja kasnije webhookom (whatsapp_dostava)
            mid = whatsapp_dostava.id_iz_odgovora(res)
            opis = str(body.get("opis") or f"nalog vozaču {vozac}")[:200]
            whatsapp_dostava.zapamti(mid, opis, broj, jezik)
            _log(f"{opis} ({maska}) predan Meti")
            nadzor = body.get("nadzor") if isinstance(body.get("nadzor"), dict) else None
            if nadzor and nadzor.get("osoba"):
                # AI nadzornik: odgovore ove osobe preuzima mozak (agent), ne Telegram
                import whatsapp_nadzor
                whatsapp_nadzor.zapamti(broj, nadzor.get("osoba"), poruka)
            return _json({"ok": True, "broj": maska, "kanal": "whatsapp", "id": mid})
        return _json({"ok": False, "broj": maska, "error": whatsapp.opisi_gresku(res)}, status=502)
    except Exception as e:
        _log(f"vozac/nalog GRESKA: {e}")
        monitoring.error("Web API: slanje naloga vozaču nije uspjelo", source="web_api", exc=e)
        return _json({"ok": False, "error": f"Greška: {e}"}, status=500)


async def handle_nadzor_osoba(request):
    """POST /api/nadzor/osoba — Flota OS (AI nadzornik) prijavi osobu pod nadzorom BEZ slanja poruke.
    Tijelo {"broj", "osoba"}; X-Api-Key. Od tada odgovore s tog broja preuzima mozak (agent), ne
    Telegram (whatsapp_nadzor). Ne šalje se ništa."""
    err = _check_key(request)
    if err is not None:
        return err
    try:
        body = await request.json()
    except Exception:
        return _json({"ok": False, "error": "Neispravan JSON."}, status=400)
    import whatsapp_nadzor
    if not whatsapp_nadzor.zapamti(body.get("broj"), body.get("osoba")):
        return _json({"ok": False, "error": "Nedostaje broj ili osoba."}, status=400)
    return _json({"ok": True})


async def handle_wa_posalji_mozak(request):
    """POST /api/whatsapp/posalji — moj-mozak javlja prijavitelju kvara da je riješeno.
    Tijelo {"broj", "tekst", "gumbi"?, "slika"?}; X-Api-Key = MOZAK_WA_KLJUC. Šalje SAMO
    brojevima koje je mozak preuzeo u zadnjih 7 dana (whatsapp_mozak.dozvoljen) — nikome drugome.
    gumbi = do 3 teksta (svaki ≤ 20 znakova) → interaktivni reply-gumbi; klik se vraća mozgu
    kao obična poruka. slika (samo uz gumbe) = link s mozga, ide kao zaglavlje poruke.
    Citat (11.12.2026.): "odgovor_na" (wamid) ili "zadatak" (id koji je mozak vratio pri
    preuzimanju) → poruka ide kao WhatsApp „Odgovori" na tu prijavu. Isto za /slika i /obavijest."""
    import whatsapp
    import whatsapp_mozak
    if not whatsapp_mozak.ukljuceno():
        return _json({"ok": False, "error": "MOZAK_WA_KLJUC nije postavljen."}, status=503)
    if request.headers.get("X-Api-Key", "") != whatsapp_mozak.kljuc():
        return _json({"ok": False, "error": "Neispravan X-Api-Key."}, status=401)
    try:
        body = await request.json()
    except Exception:
        return _json({"ok": False, "error": "Neispravan JSON."}, status=400)
    broj = whatsapp_mozak._norm(body.get("broj"))
    tekst = str(body.get("tekst") or "").strip()[:3500]
    if not broj or not tekst:
        return _json({"ok": False, "error": "Nedostaje broj ili tekst."}, status=400)
    # Opcionalno (10.12.2026.): do 3 ponuđena odgovora kao WhatsApp gumbi, i slika s mozga
    # kao zaglavlje. Bez „gumbi" je sve kao dosad (obična tekstualna poruka).
    naslovi, greska = whatsapp_mozak.provjeri_gumbe(body.get("gumbi"))
    if greska:
        return _json({"ok": False, "error": greska}, status=400)
    slika = str(body.get("slika") or "").strip() if naslovi else ""
    if slika and not slika.startswith(_MOZAK_SLIKE):
        return _json({"ok": False, "error": "Dopuštene su samo slike s mozga."}, status=400)
    if not whatsapp_mozak.dozvoljen(broj):
        return _json({"ok": False, "error": "Taj broj nije prijavio kvar mozgu (7 dana)."}, status=403)
    citat = whatsapp_mozak.citat_za(broj, body.get("zadatak"), body.get("odgovor_na"))
    loop = asyncio.get_event_loop()
    if naslovi:
        res = await loop.run_in_executor(
            None, lambda: whatsapp_mozak.posalji_s_gumbima(broj, tekst, naslovi, slika or None,
                                                           reply_to=citat))
    else:
        res = await loop.run_in_executor(None, lambda: whatsapp.send_text(broj, tekst, reply_to=citat))
    if res.get("ok"):
        return _json({"ok": True})
    return _json({"ok": False, "error": whatsapp.opisi_gresku(res)}, status=502)


async def handle_wa_slika_mozak(request):
    """POST /api/whatsapp/slika — moj-mozak šalje prijavitelju screenshot prijedloga izmjene.
    Tijelo {"broj", "url", "opis"}; X-Api-Key = MOZAK_WA_KLJUC. url mora biti HTTPS slika s
    moj-mozak.fly.dev (potpisani javni link). Isto ograničenje kao /posalji: samo brojevi
    koje je mozak preuzeo u zadnjih 7 dana."""
    import whatsapp
    import whatsapp_mozak
    if not whatsapp_mozak.ukljuceno():
        return _json({"ok": False, "error": "MOZAK_WA_KLJUC nije postavljen."}, status=503)
    if request.headers.get("X-Api-Key", "") != whatsapp_mozak.kljuc():
        return _json({"ok": False, "error": "Neispravan X-Api-Key."}, status=401)
    try:
        body = await request.json()
    except Exception:
        return _json({"ok": False, "error": "Neispravan JSON."}, status=400)
    broj = whatsapp_mozak._norm(body.get("broj"))
    url = str(body.get("url") or "").strip()
    opis = str(body.get("opis") or "").strip()[:1000]
    if not broj or not url:
        return _json({"ok": False, "error": "Nedostaje broj ili url."}, status=400)
    if not url.startswith(_MOZAK_SLIKE):
        return _json({"ok": False, "error": "Dopuštene su samo slike s mozga."}, status=400)
    naslovi, greska = whatsapp_mozak.provjeri_gumbe(body.get("gumbi"))
    if greska:
        return _json({"ok": False, "error": greska}, status=400)
    if not whatsapp_mozak.dozvoljen(broj):
        return _json({"ok": False, "error": "Taj broj nije prijavio kvar mozgu (7 dana)."}, status=403)
    citat = whatsapp_mozak.citat_za(broj, body.get("zadatak"), body.get("odgovor_na"))
    loop = asyncio.get_event_loop()
    if naslovi:   # slika kao zaglavlje, opis kao tijelo, ispod gumbi
        res = await loop.run_in_executor(
            None, lambda: whatsapp_mozak.posalji_s_gumbima(broj, opis or "👇", naslovi, url,
                                                           reply_to=citat))
    else:
        res = await loop.run_in_executor(None, lambda: whatsapp.send_image(broj, url, opis,
                                                                           reply_to=citat))
    if res.get("ok"):
        return _json({"ok": True})
    return _json({"ok": False, "error": whatsapp.opisi_gresku(res)}, status=502)


async def handle_wa_obavijest_mozak(request):
    """POST /api/whatsapp/obavijest — moj-mozak šalje Tonijevu obavijest prijaviteljima kvarova
    (npr. „kvarove pišite na ovaj broj"). Tijelo {"broj", "ime", "tekst"}; X-Api-Key = MOZAK_WA_KLJUC.
    Ide kao odobreni predložak `poruka_dispecera` (radi i izvan 24 h prozora); broj se zapamti
    pa mu mozak kasnije smije i odgovarati (whatsapp_mozak.dozvoljen)."""
    import whatsapp
    import whatsapp_mozak
    if not whatsapp_mozak.ukljuceno():
        return _json({"ok": False, "error": "MOZAK_WA_KLJUC nije postavljen."}, status=503)
    if request.headers.get("X-Api-Key", "") != whatsapp_mozak.kljuc():
        return _json({"ok": False, "error": "Neispravan X-Api-Key."}, status=401)
    try:
        body = await request.json()
    except Exception:
        return _json({"ok": False, "error": "Neispravan JSON."}, status=400)
    broj = whatsapp_mozak._norm(body.get("broj"))
    ime = " ".join(str(body.get("ime") or "").split())[:60] or "kolega"
    # parametar predloška ne smije imati novi red / tab / >4 razmaka (Meta pravilo)
    tekst = " ".join(str(body.get("tekst") or "").split())[:900]
    if not broj or not tekst:
        return _json({"ok": False, "error": "Nedostaje broj ili tekst."}, status=400)
    whatsapp_mozak._zapamti(broj)
    citat = whatsapp_mozak.citat_za(broj, body.get("zadatak"), body.get("odgovor_na"))
    loop = asyncio.get_event_loop()
    res = await loop.run_in_executor(None, lambda: whatsapp.send_template(
        broj, "poruka_dispecera", "hr",
        components=[{"type": "body", "parameters": [{"type": "text", "text": ime},
                                                    {"type": "text", "text": tekst}]}],
        reply_to=citat))
    if res.get("ok"):
        return _json({"ok": True})
    return _json({"ok": False, "error": whatsapp.opisi_gresku(res)}, status=502)


async def handle_benzinske(request):
    """GET /api/benzinske — registar benzinskih lanaca s lokacijama i zadnjim
    cijenama goriva + zabiljezena promjena. Stiti X-Api-Key. Cita iz baze
    (cijene puni scheduled scraper), pa je poziv brz i bez vanjskih poziva."""
    err = _check_key(request)
    if err is not None:
        return err
    try:
        loop = asyncio.get_event_loop()
        podaci = await loop.run_in_executor(None, benzinske.trenutno)
    except Exception as e:
        _log(f"benzinske GRESKA: {e}")
        monitoring.error("Web API: dohvat benzinskih nije uspio",
                         source="web_api", exc=e)
        return _json({"error": f"Benzinske trenutno nedostupne: {e}"}, status=503)
    return _json({"vrijeme_dohvata": _now_iso(), "lanci": podaci})


async def handle_podrska_ws(request):
    """WebSocket živog chata (podrška). Štiti ?key=FLOTA_OS_KEY (isti kao API);
    zatim delegira na podrska.ws_handler."""
    if not _API_KEY:
        return _json({"error": "Server nije konfiguriran (FLOTA_OS_KEY)."}, status=503)
    if request.query.get("key", "") != _API_KEY:
        return _json({"error": "Neispravan ili nedostajući key."}, status=401)
    return await podrska.ws_handler(request)


async def handle_podrska_demo(request):
    """Demo/test chat stranica (bez frontenda). Ključ se upisuje u samoj stranici."""
    return await podrska.handle_demo(request)


# ==================== WhatsApp webhook ====================

async def handle_wa_webhook_verify(request):
    """GET — Meta verifikacija pretplate. Vrati hub.challenge (plain text)
    ako se hub.verify_token slaže s WHATSAPP_VERIFY_TOKEN; inače 403."""
    mode = request.query.get("hub.mode")
    token = request.query.get("hub.verify_token")
    challenge = request.query.get("hub.challenge", "")
    if mode == "subscribe" and _WA_VERIFY_TOKEN and token == _WA_VERIFY_TOKEN:
        _log("WhatsApp webhook verificiran")
        return web.Response(text=challenge, status=200)
    _log("WhatsApp webhook verifikacija odbijena (mode/token se ne slažu)")
    return web.Response(text="Forbidden", status=403)


def _ponovi_neuspjele(neuspjele):
    try:
        whatsapp_dostava.rijesi_neuspjele(neuspjele)
    except Exception as e:
        monitoring.warning(f"Ponavljanje predloškom nije uspjelo: {e}", source="web_api")


def _kljuc_mozga_ili_flote(request):
    """X-Api-Key = FLOTA_OS_KEY / DISPECER_KEY ili MOZAK_WA_KLJUC (moj-mozak). None = OK."""
    k = request.headers.get("X-Api-Key", "")
    try:
        import whatsapp_mozak
        if whatsapp_mozak.ukljuceno() and k and k == whatsapp_mozak.kljuc():
            return None
    except Exception:
        pass
    return _check_key(request)


async def handle_wa_neisporuceno(request):
    """GET /api/whatsapp/neisporuceno?sati=24 — neriješene neisporuke WhatsApp poruka (i nakon
    ponavljanja predloškom). Čita moj-mozak jutarnji pregled. Brojevi samo maskirani."""
    err = _kljuc_mozga_ili_flote(request)
    if err is not None:
        return err
    try:
        sati = max(1.0, min(float(request.query.get("sati", "24")), 168.0))
    except ValueError:
        sati = 24.0
    loop = asyncio.get_event_loop()
    stavke = await loop.run_in_executor(None, lambda: whatsapp_dostava.neisporuceno(sati))
    return _json({"sati": sati, "broj": len(stavke), "stavke": stavke})


async def handle_wa_dostava(request):
    """GET /api/whatsapp/dostava?id=wamid1,wamid2 — stvarno stanje poslanih poruka (Flota OS):
    isporuceno | poslano | nije_isporuceno | nepoznato (uzima u obzir zamjenu predloškom)."""
    err = _kljuc_mozga_ili_flote(request)
    if err is not None:
        return err
    idovi = [i.strip() for i in (request.query.get("id") or "").split(",") if i.strip()][:100]
    loop = asyncio.get_event_loop()
    rez = await loop.run_in_executor(
        None, lambda: {i: whatsapp_dostava.stvarno_stanje(i) for i in idovi})
    return _json({"poruke": rez})


async def handle_wa_pozivi_proba(request):
    """GET /api/whatsapp/pozivi-proba — zadnji zabilježeni događaji poziva (maskirano).
    Radi samo uz WA_POZIVI_PROBA=1; inače 404."""
    err = _kljuc_mozga_ili_flote(request)
    if err is not None:
        return err
    if not whatsapp_pozivi.ukljuceno():
        return web.Response(text="Not found", status=404)
    return _json({"pozivi": whatsapp_pozivi.zadnji()})


async def handle_wa_poziv_akcija(request):
    """POST /api/whatsapp/poziv-akcija {call_id, radnja: pre_accept|accept|reject|terminate, sdp?}
    — Flota OS odgovara na WhatsApp poziv koji je VOZAČ započeo (prevedeni poziv). Samo uz
    WA_POZIVI_PROBA=1 (inače 404). Odlaznih poziva nema."""
    # samo Flota (FLOTA_OS_KEY), ne radni-nalozi dispečer
    if not _API_KEY or request.headers.get("X-Api-Key", "") != _API_KEY:
        return _json({"error": "Neispravan ključ."}, status=401)
    if not whatsapp_pozivi.ukljuceno():
        return web.Response(text="Not found", status=404)
    try:
        d = await request.json()
    except Exception:
        return _json({"ok": False, "greska": "neispravan JSON"}, status=400)
    if not isinstance(d, dict):
        return _json({"ok": False, "greska": "neispravan JSON"}, status=400)
    loop = asyncio.get_event_loop()
    rez = await loop.run_in_executor(
        None, lambda: whatsapp_pozivi.akcija(d.get("call_id"), d.get("radnja"), d.get("sdp")))
    _log(f"WhatsApp POZIV akcija {d.get('radnja')}: HTTP {rez['status']} ok={rez['ok']}")
    return _json(rez, status=200 if rez["ok"] else 502 if rez["status"] >= 500 else 400)


def _obradi_wa_event(data):
    """Izvuci dolazne poruke iz Meta payloada i proslijedi ih _on_incoming."""
    if not isinstance(data, dict):
        return
    for entry in data.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            ime_po_broju = {}
            for c in value.get("contacts", []) or []:
                wa = c.get("wa_id")
                if wa:
                    ime_po_broju[wa] = (c.get("profile") or {}).get("name")
            # Statusi isporuke (sent/delivered/read/failed). 131047 (zatvoren 24 h prozor) →
            # sustav SAM ponovi isti sadržaj predloškom; Telegram se NE šalje (Toni 09.12.2026.),
            # neriješeno čita mozak jutarnji pregled (GET /api/whatsapp/neisporuceno).
            try:
                neuspjele = whatsapp_dostava.obradi_statuse(value)
            except Exception as e:
                neuspjele = []
                monitoring.warning(f"WhatsApp statusi nisu obrađeni: {e}", source="web_api")
            # Prevedeni pozivi (WA_POZIVI_PROBA=1): događaj poziva bilježi i prosljeđuje Floti.
            try:
                for p in whatsapp_pozivi.obradi(value):
                    _log(f"WhatsApp POZIV (proba): {p['dogadaj']} {p['smjer']} {p['od']} "
                         f"sdp={p['ima_sdp']} kodeki={','.join(p['kodeki'])}")
            except Exception as e:
                monitoring.warning(f"WhatsApp proba poziva: {e}", source="web_api")
            for n in neuspjele:
                _log(f"WhatsApp NIJE isporučeno: {n['opis']} ({n['maska']}): {n['greska']}")
            if any(n.get("kod") == whatsapp_dostava.KOD_24H for n in neuspjele):
                # slanje je blokirajuće → zaseban thread (webhook mora odmah vratiti 200)
                threading.Thread(target=_ponovi_neuspjele, args=(neuspjele,), daemon=True).start()
            if neuspjele and _on_status:
                try:
                    _on_status(neuspjele)
                except Exception as e:
                    monitoring.warning(f"Dojava neisporučenih poruka nije uspjela: {e}", source="web_api")
            for m in value.get("messages", []) or []:
                frm = m.get("from")
                ime = ime_po_broju.get(frm) or frm
                try:
                    whatsapp_dostava.zapamti_kontakt(frm, ime_po_broju.get(frm))
                except Exception:
                    pass
                # kopija u mozak (/razgovori) — fire-and-forget, nikad ne ruši obradu
                try:
                    import mozak_kopija
                    mozak_kopija.dolazna(frm, ime_po_broju.get(frm), m)
                except Exception:
                    pass
                if _on_incoming:
                    # Obrada (vision, SharePoint, slanje) je BLOKIRAJUĆA — u zaseban
                    # thread da ne blokira aiohttp loop i da webhook odmah vrati 200
                    # (inače Meta misli da je pao i ponavlja isporuku → duplikati).
                    threading.Thread(target=_on_incoming, args=(frm, ime, m),
                                     daemon=True).start()


async def handle_wa_webhook_event(request):
    """POST — dolazne poruke i statusi dostave. Meta očekuje brz 200 (inače
    ponavlja isporuku), pa nikad ne vraćamo grešku prema Meti — osim kad potpis
    (X-Hub-Signature-256, WHATSAPP_APP_SECRET) ne valja: tada 403 (nije Meta)."""
    try:
        tijelo = await request.read()
    except Exception:
        return web.Response(text="EVENT_RECEIVED", status=200)
    ok, razlog = whatsapp_potpis.provjeri(tijelo, request.headers.get(whatsapp_potpis.ZAGLAVLJE))
    if not ok:
        # bez tijela, brojeva i potpisa u logu — samo razlog
        _log(f"WhatsApp webhook ODBIJEN (403): {razlog}")
        return web.Response(text="Forbidden", status=403)
    try:
        data = json.loads(tijelo.decode("utf-8"))
    except Exception:
        return web.Response(text="EVENT_RECEIVED", status=200)
    try:
        _obradi_wa_event(data)
    except Exception as e:
        monitoring.warning(f"WhatsApp webhook obrada nije uspjela: {e}", source="web_api")
    return web.Response(text="EVENT_RECEIVED", status=200)


# ==================== Pravila privatnosti (za Meta Live mode) ====================

_PRIVATNOST_HTML = """<!doctype html>
<html lang="hr"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pravila privatnosti — Bravel d.o.o.</title>
<style>
 body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.65;
   color:#1c2333;max-width:760px;margin:0 auto;padding:32px 20px;background:#fff}
 h1{font-size:26px;margin:0 0 4px} h2{font-size:18px;margin:28px 0 8px;color:#0f4c81}
 .datum{color:#667085;font-size:14px;margin-bottom:24px}
 ul{padding-left:20px} li{margin:4px 0} a{color:#0f4c81}
 footer{margin-top:36px;padding-top:16px;border-top:1px solid #e4e7ec;color:#667085;font-size:13px}
</style></head><body>
<h1>Pravila privatnosti</h1>
<div class="datum">Bravel d.o.o. · zadnje ažuriranje: 15. srpnja 2026.</div>

<p>Ova pravila objašnjavaju koje osobne podatke Bravel d.o.o. („mi") prikuplja
i obrađuje putem svojih internih alata za upravljanje flotom (Telegram bot,
WhatsApp poslovni broj, praćenje vozila) te u koju svrhu.</p>

<h2>1. Voditelj obrade</h2>
<p>Bravel d.o.o., Republika Hrvatska. Zahtjeve vezane uz privatnost možete
uputiti društvu Bravel d.o.o.</p>

<h2>2. Koje podatke prikupljamo i zašto</h2>
<ul>
 <li><b>Telegram:</b> identifikator računa i sadržaj poruka te fotografije
   računa/primki — radi evidencije troškova i dokumenata poslovanja.</li>
 <li><b>WhatsApp:</b> telefonski broj i sadržaj poruka — radi poslovne
   komunikacije, obavijesti i potvrda.</li>
 <li><b>Lokacija vozila (GPS):</b> pozicija, brzina i status vozila flote —
   radi operativnog upravljanja i nadzora prijevoza.</li>
</ul>
<p>Ne prikupljamo podatke u marketinške svrhe i ne prodajemo osobne podatke.</p>

<h2>3. Gdje se podaci pohranjuju i tko ih obrađuje</h2>
<p>Podaci se pohranjuju u poslovnom okruženju Microsoft 365 (SharePoint) i na
poslužiteljima naših pružatelja usluga. Kao izvršitelji obrade koriste se:
Meta Platforms (WhatsApp Business Platform), Mobilisis (GPS praćenje),
Microsoft (pohrana i Graph API) te Anthropic (obrada teksta i slika računa).
Podaci se ne dijele s trećim stranama izvan navedenih izvršitelja.</p>

<h2>4. Rok čuvanja</h2>
<p>Podatke čuvamo dok traje poslovna svrha odnosno koliko nalažu zakonski
propisi (npr. računovodstveni rokovi), nakon čega se brišu ili anonimiziraju.</p>

<h2>5. Vaša prava (GDPR)</h2>
<p>Imate pravo na pristup, ispravak, brisanje i ograničenje obrade svojih
podataka te na prigovor. Zahtjev možete uputiti društvu Bravel d.o.o.</p>

<h2>6. Izmjene</h2>
<p>Ova pravila možemo povremeno ažurirati; nova verzija objavljuje se na ovoj
adresi s ažuriranim datumom.</p>

<footer>© Bravel d.o.o. Sva prava pridržana.</footer>
</body></html>"""


async def handle_twilio_prikolica(request):
    """Twilio javlja tipku koju je vozač pritisnuo na pozivu o prikolici (whatsapp_odlazak).
    Potpis (X-Twilio-Signature) se provjerava na JAVNOJ adresi (fly proxy mijenja https→http)."""
    import twilio_poziv
    import whatsapp_odlazak
    podaci = dict(await request.post())
    url = twilio_poziv.javni_url() + request.path_qs
    if not twilio_poziv.potpis_ispravan(url, podaci, request.headers.get("X-Twilio-Signature")):
        _log("twilio: neispravan potpis — odbijeno")
        return web.Response(status=403, text="forbidden")
    loop = asyncio.get_running_loop()
    xml = await loop.run_in_executor(None, lambda: whatsapp_odlazak.twilio_odgovor(
        request.query.get("t"), podaci.get("Digits")))
    return web.Response(text=xml, content_type="text/xml")


async def handle_twilio_razgovor(request):
    """WebSocket Twilio ConversationRelay — AI razgovor s vozačem o prikolici (glasovni_agent).
    Zaštita: jednokratni token poziva u ?t= (nasumičan, vrijedi 15 min)."""
    import glasovni_agent
    return await glasovni_agent.ws_handler(request)


async def handle_glas_proba(request):
    """POST — probni AI poziv SAMO na Tonijev mobitel (broj je u kodu), izmišljen slučaj, SUHO.
    Tijelo {"jezik": "hr"|"en"}. GET — zadnje probe (što je rečeno i što BI bilo upisano). X-Api-Key."""
    err = _check_key(request)
    if err:
        return err
    import glasovni_agent
    if request.method == "GET":
        return _json({"probe": glasovni_agent.zadnje_probe()})
    try:
        telo = await request.json()
    except Exception:
        telo = {}
    jezik = "en" if str((telo or {}).get("jezik") or "").lower() == "en" else "hr"
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, lambda: glasovni_agent.pokreni_probu(jezik))
    return _json(res)


async def handle_privatnost(request):
    """Javna stranica s pravilima privatnosti (Privacy Policy URL za Meta)."""
    return web.Response(text=_PRIVATNOST_HTML, content_type="text/html", charset="utf-8")


# ==================== CORS ====================

@web.middleware
async def _cors_mw(request, handler):
    # OPTIONS preflight -> odgovori odmah (bez trazenja rute/kljuca).
    if request.method == "OPTIONS":
        resp = web.Response(status=204)
    else:
        resp = await handler(request)
    # WebSocket odgovor je vec pripremljen (upgrade) — ne diraj mu headere.
    if isinstance(resp, web.WebSocketResponse) or getattr(resp, "prepared", False):
        return resp
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "X-Api-Key, Content-Type"
    resp.headers["Access-Control-Max-Age"] = "86400"
    return resp


# ==================== POKRETANJE ====================

def _bind_site(loop, runner):
    """Startaj TCPSite na 0.0.0.0:PORT uz retry na OSError (port jos zauzet
    od starog procesa kod brzog restarta). Baca zadnju gresku ako ne uspije."""
    last = None
    for attempt in range(1, _BIND_RETRIES + 1):
        site = web.TCPSite(runner, "0.0.0.0", PORT)
        try:
            loop.run_until_complete(site.start())
            return
        except OSError as e:
            last = e
            _log(f"bind na :{PORT} nije uspio "
                 f"(pokušaj {attempt}/{_BIND_RETRIES}): {e}")
            if attempt < _BIND_RETRIES:
                loop.run_until_complete(asyncio.sleep(_BIND_RETRY_DELAY))
    raise last or OSError(f"bind na :{PORT} nije uspio")


def _run():
    # VAZNO: cijeli thread je u try/except. Bez toga bi iznimka (npr. bind na
    # zauzet port) otisla u threading.excepthook koji monitoring.install()
    # zamjenjuje -> prijavljuje SAMO monitoringu i NISTA ne ispisuje u fly
    # logove (thread "tiho umre"). Ovdje gresku logiramo GLASNO: i u logger
    # (vidljivo u `fly logs`) i u monitoring.
    global _fetch_lock
    try:
        _log(f"pokrećem HTTP server na 0.0.0.0:{PORT}…")
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        _fetch_lock = asyncio.Lock()

        # Živi chat (podrška): dajemo mu ovaj loop (za thread-safe predaju
        # poruka) i callback prema Telegramu.
        podrska.configure(loop, _on_support)

        app = web.Application(middlewares=[_cors_mw])
        app.router.add_get("/zdrav", handle_zdrav)
        app.router.add_get("/api/pozicije", handle_pozicije)
        app.router.add_get("/api/putanja", handle_putanja)
        app.router.add_get("/api/gps-uredaji", handle_gps_uredaji)
        app.router.add_post("/api/gps-uredaji", handle_gps_uredaj_veza)
        app.router.add_get("/api/benzinske", handle_benzinske)
        app.router.add_get("/api/podrska/ws", handle_podrska_ws)
        app.router.add_get("/api/podrska", handle_podrska_demo)
        app.router.add_get("/whatsapp/webhook", handle_wa_webhook_verify)
        app.router.add_post("/whatsapp/webhook", handle_wa_webhook_event)
        app.router.add_get("/privatnost", handle_privatnost)
        app.router.add_post("/twilio/prikolica", handle_twilio_prikolica)
        app.router.add_get("/twilio/razgovor", handle_twilio_razgovor)
        app.router.add_post("/api/glas/proba", handle_glas_proba)
        app.router.add_get("/api/glas/proba", handle_glas_proba)
        app.router.add_post("/api/vozac/nalog", handle_vozac_nalog)
        app.router.add_post("/api/nadzor/osoba", handle_nadzor_osoba)
        app.router.add_post("/api/whatsapp/posalji", handle_wa_posalji_mozak)
        app.router.add_post("/api/whatsapp/obavijest", handle_wa_obavijest_mozak)
        app.router.add_post("/api/whatsapp/slika", handle_wa_slika_mozak)
        app.router.add_get("/api/whatsapp/neisporuceno", handle_wa_neisporuceno)
        app.router.add_get("/api/whatsapp/dostava", handle_wa_dostava)
        app.router.add_get("/api/whatsapp/pozivi-proba", handle_wa_pozivi_proba)
        app.router.add_post("/api/whatsapp/poziv-akcija", handle_wa_poziv_akcija)

        runner = web.AppRunner(app)
        loop.run_until_complete(runner.setup())
        _bind_site(loop, runner)

        _log(f"HTTP server sluša na 0.0.0.0:{PORT} "
             f"(rute: /zdrav, /api/pozicije, /api/putanja, /api/benzinske, "
             f"/api/podrska(+/ws), /whatsapp/webhook, /privatnost)")
        monitoring.info(f"Web API pokrenut na portu {PORT}", source="web_api")
        loop.run_forever()
    except Exception as e:
        _log(f"GREŠKA: HTTP server se NIJE podigao / ugasio se: {e}")
        monitoring.error("Web API se ugasio (thread umro)",
                         source="web_api", exc=e)


def start(on_incoming=None, on_support=None, on_status=None):
    """UVIJEK diže HTTP server u zasebnom daemon threadu. Server mora slušati
    na portu 8080 da Fly health/smoke check kod deploya prođe (fly.toml ima
    [http_service]) i da /zdrav odgovara. Ako FLOTA_OS_KEY nije postavljen,
    server i dalje radi, ali /api/pozicije vraća 503 dok se tajna ne postavi.

    Sve je omotano u try/except s glasnim logiranjem (logger + monitoring) da
    se problem s pokretanjem NIKAD ne izgubi tiho.

    on_incoming(from, ime, msg) — opcionalni callback za dolazne WhatsApp
    poruke; msg je cijeli message dict (tip, text, image, interactive…).
    main.py ga veže na dispatcher (obrada računa / obavijest vlasniku).

    on_support(session_id, ime, tekst) — opcionalni callback za dolazne poruke
    iz živog chata (podrška); main.py javi vlasnicima na Telegram."""
    global _on_incoming, _on_support, _on_status
    _on_incoming = on_incoming
    if on_status is not None:
        _on_status = on_status
    if on_support is not None:
        _on_support = on_support
    try:
        if not is_configured():
            _log("UPOZORENJE: FLOTA_OS_KEY nije postavljen — /api/pozicije vraća 503 "
                 "dok se tajna ne postavi. /zdrav i HTTP server rade normalno.")
            monitoring.warning("Web API: FLOTA_OS_KEY nije postavljen (/api/pozicije = 503).",
                               source="web_api")
        threading.Thread(target=_run, daemon=True, name="web-api").start()
        _log("web-api thread pokrenut")
    except Exception as e:
        _log(f"GREŠKA pri pokretanju web-api threada: {e}")
        monitoring.error("Web API: start() nije uspio", source="web_api", exc=e)
