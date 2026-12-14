# ============================================================
#  MOBILISIS - klijent za Mobilisis Fleet (GPS pozicije vozila)
#
#  API: https://fleet2.mobilisis.hr/geocodeAndZoneAPI/api/v1
#    POST /positions/getSessionKey  -> token (traje 24h, produzuje se koristenjem)
#    GET  /positions/devices        -> lista uredaja {Id, Name(=registracija)}
#    GET  /positions/position       -> trenutne pozicije svih uredaja
#  (putanje potvrdene prema swaggeru: .../geocodeAndZoneAPI/swagger/docs/v1)
#
#  - Token se kesira u memoriji (modul-level). Ako bilo koji poziv vrati 401,
#    napravi se novi login i poziv se ponovi JEDNOM.
#  - Header: Authorization: Bearer <token>
#  - Timeout 15s, retry 2x (mrezne greske / 5xx).
#
#  Mapiranje GB <-> REG: iz Excela "GARAŽNI BROJEVI.xlsx" na istom SharePoint
#  siteu/biblioteci kao Racuni_terena (preko graph_client). Kes 24h.
#
#  Kredencijali iz okoline:
#    MOBILISIS_USER, MOBILISIS_PASS  (obavezno)
#    MOBILISIS_APP_ID                (opcionalno; swagger loginData.applicationId)
# ============================================================

import io
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

import graph_client
import monitoring

# ---- Konfiguracija ----
BASE_URL = "https://fleet2.mobilisis.hr/geocodeAndZoneAPI/api/v1"
POSITIONS_PATH = "/positions/position"   # GET trenutne pozicije (Positions_GetPositions)

_USER = os.getenv("MOBILISIS_USER", "").strip()
_PASS = os.getenv("MOBILISIS_PASS", "").strip()
_APP_ID = os.getenv("MOBILISIS_APP_ID", "").strip()  # opcionalno

_TIMEOUT = 15
_RETRIES = 2

MAP_FILE = "GARAŽNI BROJEVI.xlsx"
MAP_TTL = 24 * 3600   # osvjezi mapiranje ako je starije od 24h

# ---- Kes tokena ----
_token = None
_token_lock = threading.Lock()

# ---- Kes mapiranja GB<->REG ----
_map = {"ts": 0.0, "gb2reg": {}, "reg2gb": {}, "regs": []}
_map_lock = threading.Lock()


class MobilisisError(Exception):
    pass


def is_configured():
    return bool(_USER and _PASS)


def _log(msg):
    print(f"[mobilisis] {msg}", flush=True)


# ==================== POMOCNE ====================

def _txt(v):
    return "" if v is None else str(v).strip()


def norm_reg(s):
    """Registracija: ukloni razmake i crtice, uppercase.
    'ZG 5267-KM' -> 'ZG5267KM'."""
    return re.sub(r"[\s\-]+", "", _txt(s)).upper()


def norm_gb(s):
    """GB kao string bez vodecih nula. Excel float '12.0' -> '12', '007' -> '7'."""
    t = _txt(s)
    if not t:
        return ""
    m = re.fullmatch(r"(\d+)(?:\.0+)?", t)
    if m:
        t = m.group(1)
    return t.lstrip("0") or "0"


def _num_dot(v):
    """Broj (int/float) ili None. String sa zarezom -> tocka."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    s = _txt(v).replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def ignition_on(v):
    """Je li motor upaljen (ignitionState raznih oblika) -> bool."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return _txt(v).lower() in ("1", "true", "on", "yes", "upaljen",
                               "ignition_on", "ignitionon")


def _as_list(data, *keys):
    """Izvuci listu iz odgovora koji moze biti lista ili omotan u dict."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys + ("value", "data", "Data", "result", "Result", "items"):
            v = data.get(k)
            if isinstance(v, list):
                return v
    return []


def parse_utc(s):
    """Parsiraj Mobilisis dateTime (UTC!) u aware datetime u UTC, ili None."""
    t = _txt(s)
    if not t:
        return None
    dt = None
    try:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S",
                    "%Y-%m-%d %H:%M:%S"):
            try:
                dt = datetime.strptime(t, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


# ==================== HTTP ====================

def _http(method, url, **kw):
    """requests s timeoutom i retryjem (2x) na mrezne greske / 5xx."""
    kw.setdefault("timeout", _TIMEOUT)
    last = None
    for attempt in range(_RETRIES + 1):
        try:
            resp = requests.request(method, url, **kw)
            if resp.status_code >= 500 and attempt < _RETRIES:
                time.sleep(1 + attempt)
                continue
            return resp
        except requests.RequestException as e:
            last = e
            if attempt < _RETRIES:
                time.sleep(1 + attempt)
                continue
    raise MobilisisError(f"Mrežna greška prema Mobilisisu: {last}")


# ==================== AUTENTIKACIJA ====================

def _extract_token(resp):
    """Izvuci token iz odgovora getSessionKey (string ili dict s poljem)."""
    try:
        data = resp.json()
    except ValueError:
        return _txt(resp.text).strip('"') or None
    if isinstance(data, str):
        return data.strip().strip('"') or None
    if isinstance(data, dict):
        for k in ("sessionKey", "SessionKey", "sessionkey", "token", "Token",
                  "access_token", "accessToken", "key", "Key"):
            v = data.get(k)
            if v:
                return str(v)
    return None


def _login_request(include_app_id):
    """Jedan POST getSessionKey. include_app_id -> doda applicationId iz env-a."""
    body = {"username": _USER, "password": _PASS}
    if include_app_id and _APP_ID.isdigit():
        body["applicationId"] = int(_APP_ID)
    return _http("POST", f"{BASE_URL}/positions/getSessionKey", json=body)


def _needs_app_id(resp):
    """True ako login odgovor sugerira da treba applicationId: 401 ili poruka o
    nedostajucem/obaveznom polju (applicationId)."""
    if resp.status_code == 401:
        return True
    txt = _txt(resp.text).lower()
    return ("applicationid" in txt or "application id" in txt
            or "missing" in txt or "required" in txt
            or "nedostaje" in txt or "obavezno" in txt or "obavezan" in txt)


def login():
    """POST /positions/getSessionKey -> token (24h). Salje SAMO user/pass;
    tek ako login vrati 401 ili gresku o nedostajucem polju, a MOBILISIS_APP_ID
    je postavljen, ponavlja s applicationId. Sprema token u modul-kes."""
    if not is_configured():
        raise MobilisisError(
            "Mobilisis kredencijali nisu postavljeni (MOBILISIS_USER/PASS).")
    global _token
    _log("login: getSessionKey…")
    resp = _login_request(include_app_id=False)

    if resp.status_code != 200 and _APP_ID.isdigit() and _needs_app_id(resp):
        _log(f"login (user/pass) -> {resp.status_code}; ponavljam s MOBILISIS_APP_ID")
        resp = _login_request(include_app_id=True)

    if resp.status_code != 200:
        raise MobilisisError(
            f"Login nije uspio ({resp.status_code}): {_txt(resp.text)[:200]}")
    token = _extract_token(resp)
    if not token:
        raise MobilisisError("Login: token nije pronađen u odgovoru.")
    with _token_lock:
        _token = token
    _log("login: OK")
    return token


def _auth_request(method, path, params=None, json_body=None, _retried=False):
    """Autenticirani poziv (GET s params ili POST s json_body). Na 401 -> relogin
    i JEDAN ponovni pokušaj."""
    with _token_lock:
        tok = _token
    if not tok:
        tok = login()
    kw = {"headers": {"Authorization": f"Bearer {tok}"}}
    if params is not None:
        kw["params"] = params
    if json_body is not None:
        kw["json"] = json_body
    resp = _http(method, f"{BASE_URL}{path}", **kw)
    if resp.status_code == 401 and not _retried:
        _log("401 -> relogin i ponovni pokušaj")
        login()
        return _auth_request(method, path, params, json_body, _retried=True)
    if resp.status_code != 200:
        raise MobilisisError(
            f"{method} {path} -> {resp.status_code}: {_txt(resp.text)[:200]}")
    return resp


# ==================== API POZIVI ====================

def get_devices():
    """GET /positions/devices -> [{'Id':.., 'Name':..}] (Name = registracija)."""
    resp = _auth_request("GET", "/positions/devices")
    out = []
    for d in _as_list(resp.json(), "Devices", "devices"):
        if not isinstance(d, dict):
            continue
        did = d.get("Id", d.get("id"))
        if did is not None:
            out.append({"Id": did, "Name": _txt(d.get("Name", d.get("name"))), "raw": d})
    return out


# ==================== GB IZ NAZIVA VOZILA ====================
# Toni (17.11.2026.): lokacija se veže SAMO po GB-u. U Mobilisisu svako vozilo ima
# naziv tipa „DAF 406 Vinothkannan", „MAN 42 Najam Agroburza" — GB je samostalan
# broj (1–4 znamenke) u nazivu. Registracija je samo rezerva dok vozilo nema GB u nazivu.
_GB_U_NAZIVU = re.compile(r"(?:^|\s)(\d{1,4})(?=\s|$)")
_PRESKOCI_KLJUCEVE = ("date", "time", "lat", "lon", "speed", "heading",
                      "odometer", "ignition", "coordinate", "imei", "phone", "serial")
_kljucevi_zapisani = False


def gb_iz_teksta(tekst):
    """'DAF 406 Vinothkannan' -> '406'; 'ZG1257HU' / 'Š 303040' / 'TGX 18.520' -> None."""
    m = _GB_U_NAZIVU.search(_txt(tekst))
    return norm_gb(m.group(1)) if m else None


def gb_iz_naziva(*izvori):
    """Prvi GB nađen u tekstualnim poljima uređaja/pozicije (naziv, opis, oznaka…).
    Polja s 'desc/label/alias/title/vehicle/name' u imenu idu prva."""
    polja = []
    for raw in izvori:
        if not isinstance(raw, dict):
            continue
        for k, v in raw.items():
            kl = str(k).lower()
            if not isinstance(v, str) or kl.endswith("id") or any(p in kl for p in _PRESKOCI_KLJUCEVE):
                continue
            prio = 0 if any(p in kl for p in ("desc", "label", "alias", "title", "vehicle", "note")) else 1
            polja.append((prio, v))
    for _, v in sorted(polja, key=lambda x: x[0]):
        gb = gb_iz_teksta(v)
        if gb:
            return gb
    return None


# ==================== PRIJAVLJENI VOZAČ (Toni 14.12.2026., #765/#791) ====================
# Mobilisis na poziciji javlja i vozača koji je prijavljen (kartica/tahograf), ali naziv
# polja nije u swaggeru. Zato ga tražimo po NAZIVU ključa (driver/vozac/cardholder…) u
# poziciji i uređaju; vrijednost može biti tekst ili objekt s imenom i prezimenom.
_VOZAC_KLJUC = re.compile(r"driver|vozac|vozač|cardholder|card_holder|holder", re.I)
_PRAZNO_VOZAC = {"", "-", "—", "none", "null", "unknown", "nepoznat", "nepoznato",
                 "no driver", "bez vozaca", "bez vozača", "n/a"}


def _ime_iz_vrijednosti(v, dubina=0):
    """Ime vozača iz vrijednosti polja: tekst ili {FirstName, LastName} / {Name} / lista."""
    if dubina > 2 or v is None or isinstance(v, (bool, int, float)):
        return None
    if isinstance(v, str):
        t = " ".join(v.split())
        # Samo broj/šifra kartice (npr. „HR0000123456") nije ime.
        if t.lower() in _PRAZNO_VOZAC or not re.search(r"[A-Za-zÀ-ž]{2}", t) or re.fullmatch(r"[A-Z]{0,3}\d{4,}", t):
            return None
        return t
    if isinstance(v, list):
        for x in v:
            ime = _ime_iz_vrijednosti(x, dubina + 1)
            if ime:
                return ime
        return None
    if isinstance(v, dict):
        mali = {str(k).lower(): x for k, x in v.items()}
        ime = _txt(mali.get("firstname") or mali.get("first_name") or mali.get("ime"))
        prezime = _txt(mali.get("lastname") or mali.get("last_name") or mali.get("surname") or mali.get("prezime"))
        if ime or prezime:
            return _ime_iz_vrijednosti(f"{ime} {prezime}".strip(), dubina + 1)
        for k in ("fullname", "full_name", "name", "naziv", "displayname", "description"):
            if k in mali:
                rez = _ime_iz_vrijednosti(mali[k], dubina + 1)
                if rez:
                    return rez
    return None


def vozac_iz_pozicije(*izvori):
    """Prijavljeni vozač iz sirove pozicije (pa uređaja) ili None.
    Ključevi koji završavaju na 'id' (DriverId) se preskaču — to je šifra, ne ime."""
    for raw in izvori:
        if not isinstance(raw, dict):
            continue
        for k, v in raw.items():
            kl = str(k).lower()
            if not _VOZAC_KLJUC.search(kl) or kl.endswith("id") or kl.endswith("ids"):
                continue
            ime = _ime_iz_vrijednosti(v)
            if ime:
                return ime
    return None


def _parse_position(p):
    coord = p.get("coordinate") or p.get("Coordinate") or {}
    if not isinstance(coord, dict):
        coord = {}
    return {
        "deviceId": p.get("deviceId", p.get("DeviceId", p.get("Id"))),
        "lat": _num_dot(coord.get("Latitude", coord.get("latitude"))),
        "lon": _num_dot(coord.get("Longitude", coord.get("longitude"))),
        "heading": _num_dot(p.get("heading", p.get("Heading"))),
        "speed": _num_dot(p.get("speed", p.get("Speed"))),
        "ignition": p.get("ignitionState", p.get("IgnitionState")),
        "dateTime": p.get("dateTime", p.get("DateTime")),
        "odometer": _num_dot(p.get("odometer", p.get("Odometer"))),
        "raw": p,
    }


def get_positions(device_ids=None):
    """GET /positions/position -> lista trenutnih pozicija (parsirano). Ako je
    device_ids zadan, filtrira klijentski po deviceId."""
    resp = _auth_request("GET", POSITIONS_PATH)
    parsed = [_parse_position(p) for p in _as_list(resp.json(), "Positions", "positions")
              if isinstance(p, dict)]
    if device_ids is not None:
        want = {str(x) for x in device_ids}
        parsed = [p for p in parsed if str(p.get("deviceId")) in want]
    return parsed


# ==================== POVIJEST (ruta vozila) ====================

def _iso_utc(dt):
    """datetime -> 'YYYY-MM-DDTHH:MM:SSZ' (UTC) za Mobilisis from/to."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_history_point(p):
    """Jedna točka povijesti -> {lat, lon, vrijeme, brzina, smjer} ili None.
    Mobilisis History može vratiti isti oblik kao trenutne pozicije
    (coordinate.Latitude…) ili plosnati (Lat/Lon/Time) — pokrivamo oba."""
    if not isinstance(p, dict):
        return None
    coord = p.get("coordinate") or p.get("Coordinate") or {}
    if not isinstance(coord, dict):
        coord = {}
    lat = _num_dot(coord.get("Latitude", coord.get("latitude")))
    lon = _num_dot(coord.get("Longitude", coord.get("longitude")))
    if lat is None:
        lat = _num_dot(p.get("Lat", p.get("lat", p.get("Latitude", p.get("latitude")))))
    if lon is None:
        lon = _num_dot(p.get("Lon", p.get("lon", p.get("Longitude", p.get("longitude")))))
    if lat is None or lon is None:
        return None
    dt = parse_utc(p.get("dateTime", p.get("DateTime", p.get("Time", p.get("time")))))
    return {
        "lat": lat,
        "lon": lon,
        "vrijeme": dt.astimezone(timezone.utc).isoformat() if dt else None,
        "brzina": _num_dot(p.get("speed", p.get("Speed"))),
        "smjer": _num_dot(p.get("heading", p.get("Heading", p.get("course", p.get("Course"))))),
    }


def _history_chunk(device_id, frm, to):
    """Jedan POST /positions/history za period ≤ 24 h (Mobilisis ograničenje)."""
    body = {"id": int(device_id), "from": _iso_utc(frm), "to": _iso_utc(to)}
    resp = _auth_request("POST", "/positions/history", json_body=body)
    data = resp.json()
    raw = _as_list(data, "Positions", "positions", "History", "history",
                   "Items", "items", "Route", "route", "Points", "points")
    if not raw and isinstance(data, list):
        raw = data
    return [t for t in (_parse_history_point(p) for p in raw) if t]


# Koliko 24-satnih prozora dohvaćamo ISTOVREMENO. Mobilisis dopušta max 24 h po pozivu, pa dugi raspon
# (tjedan ≈ 7-11 poziva) je sekvencijalno trajao 10-23 s (svaki poziv ~1-2 s). Paralelno (do ovoliko
# odjednom) traje ~broj_prozora/_HIST_PAR puta kraće. Umjereno (6) da ne izazovemo Mobilisis rate-limit.
_HIST_PAR = 6


def get_history(device_id, frm, to):
    """Povijest za [frm, to] (aware datetime). Mobilisis dopušta max 24 h po
    pozivu, pa dulje razdoblje razbijamo na 24-satne prozore i spajamo. Prozore
    dohvaćamo PARALELNO (ThreadPool, do _HIST_PAR odjednom) — dug raspon je time
    višestruko brži. Vraća sortirane, dedupleirane i (za duge raspone) prorijeđene točke."""
    prozori = []
    a = frm
    korak = timedelta(hours=24)
    while a < to:
        b = min(a + korak, to)
        prozori.append((a, b))
        a = b
    tocke = []
    if len(prozori) <= 1:
        for pa, pb in prozori:
            tocke.extend(_history_chunk(device_id, pa, pb))
    else:
        # ex.map čuva redoslijed i podiže PRVU iznimku (isto ponašanje kao sekvencijalno na grešci).
        with ThreadPoolExecutor(max_workers=min(_HIST_PAR, len(prozori))) as ex:
            for dio in ex.map(lambda w: _history_chunk(device_id, w[0], w[1]), prozori):
                tocke.extend(dio)
    tocke.sort(key=lambda t: t.get("vrijeme") or "")
    # dedup (granice prozora se mogu preklopiti u istoj sekundi/točki)
    out, vid = [], set()
    for t in tocke:
        k = (t.get("vrijeme"), t.get("lat"), t.get("lon"))
        if k in vid:
            continue
        vid.add(k)
        out.append(t)
    return _prorijedi(out)


def _prorijedi(tocke, limit=4000):
    """Za duge raspone (npr. tjedan) ograniči broj točaka radi mreže/crtanja,
    ali UVIJEK zadrži prvu točku svakog dana (≈ dnevni start) + zadnju."""
    if len(tocke) <= limit:
        return tocke
    keep = set()
    zadnji_dan = None
    for i, t in enumerate(tocke):
        dan = (t.get("vrijeme") or "")[:10]  # YYYY-MM-DD (UTC) — dovoljno za dnevni start
        if dan != zadnji_dan:
            keep.add(i)
            zadnji_dan = dan
    korak = max(1, len(tocke) // limit)
    for i in range(0, len(tocke), korak):
        keep.add(i)
    keep.add(len(tocke) - 1)
    return [tocke[i] for i in sorted(keep)]


# Popis uređaja (reg → Id) za rutu držimo 10 min: prije je SVAKI klik na kamion prvo zvao
# /positions/devices pa tek onda povijest — dupli Mobilisis poziv. Nepoznata registracija
# odmah osvježi popis (novo vozilo se vidi bez čekanja).
_DEV_TTL_S = 600
_dev_kes = {"ts": 0.0, "mapa": {}}
_dev_lock = threading.Lock()


def id_za_reg(reg):
    """Registracija -> Mobilisis device Id (ili None). Usporedba normalizirana."""
    target = norm_reg(reg)
    if not target:
        return None
    with _dev_lock:
        svjez = (time.time() - _dev_kes["ts"]) < _DEV_TTL_S
        did = _dev_kes["mapa"].get(target) if svjez else None
    if did is not None:
        return did
    mapa = {}
    for d in get_devices():
        k = norm_reg(d.get("Name", ""))
        if k and k not in mapa:
            mapa[k] = d.get("Id")
    with _dev_lock:
        _dev_kes["mapa"], _dev_kes["ts"] = mapa, time.time()
    return mapa.get(target)


def putanja_za_reg(reg, sati=6, frm=None, to=None):
    """Ruta vozila (po registraciji) za zadnjih 'sati' sati — ili, ako je zadan `frm`
    (aware datetime), točno za [frm, to] (to = sada ako nije zadan). Apsolutni raspon
    treba za stare tjedne (npr. 16.–22.11.), koje „zadnjih N sati" uz granicu od 14 dana
    ne može dohvatiti (Flota OS, kvar 09.12.2026.).
    Vraća {reg, id, od, do, tocke:[…]} ili baca MobilisisError. 'tocke' su
    prazne ako Mobilisis nema zapisa za taj period."""
    did = id_za_reg(reg)
    if did is None:
        raise MobilisisError(f"Nepoznata registracija: {reg}")
    sad = datetime.now(timezone.utc)
    if frm is not None:
        to = min(to or sad, sad)
    else:
        to = sad
        frm = to - timedelta(hours=float(sati))
    tocke = get_history(did, frm, to)
    return {"reg": reg, "id": did, "od": _iso_utc(frm), "do": _iso_utc(to),
            "tocke": tocke}


# ==================== MAPIRANJE GB <-> REG (Excel) ====================

def _download_map_file():
    """Skini 'GARAŽNI BROJEVI.xlsx' (prvo iz BRAVEL foldera, pa search po
    biblioteci ako nije tamo)."""
    try:
        return graph_client.download_named(MAP_FILE, folder=graph_client.FOLDER)
    except graph_client.GraphError as e:
        if e.status_code == 404:
            _log(f"'{MAP_FILE}' nije u {graph_client.FOLDER} -> tražim po biblioteci")
            item = graph_client.find_item_by_name(MAP_FILE)
            if item:
                return graph_client.download_item(item["id"])
        raise


def _find_header(ws, max_scan=15):
    """Nadji red zaglavlja s kolonama 'GB' i 'REG OZNAKA'. Vrati
    (header_row, gb_col_idx, reg_col_idx) ili (None, None, None)."""
    r = 0
    for row in ws.iter_rows(min_row=1, max_row=max_scan, values_only=True):
        r += 1
        gb_i = reg_i = None
        for i, c in enumerate(row):
            cu = _txt(c).upper()
            if cu == "GB" and gb_i is None:
                gb_i = i
            elif cu == "REG OZNAKA" and reg_i is None:
                reg_i = i
        if gb_i is not None and reg_i is not None:
            return r, gb_i, reg_i
    return None, None, None


def _build_map():
    """Ucitaj mapiranje iz Excela: nadji worksheet s kolonama GB i REG OZNAKA."""
    from openpyxl import load_workbook
    content = _download_map_file()
    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    gb2reg, reg2gb, regs = {}, {}, []
    try:
        for ws in wb.worksheets:
            hr, gb_i, reg_i = _find_header(ws)
            if hr is None:
                continue
            for row in ws.iter_rows(min_row=hr + 1, values_only=True):
                gb = norm_gb(row[gb_i]) if gb_i < len(row) else ""
                reg_disp = _txt(row[reg_i]) if reg_i < len(row) else ""
                reg = norm_reg(reg_disp)
                if reg_disp:
                    regs.append(reg_disp)
                if gb and reg:
                    gb2reg[gb] = reg
                    reg2gb[reg] = gb
            break  # nasli smo pravi worksheet -> dosta
    finally:
        wb.close()
    if not gb2reg:
        raise MobilisisError(
            f"U '{MAP_FILE}' nisam našao tablicu s kolonama 'GB' i 'REG OZNAKA'.")
    _log(f"mapiranje ucitano: {len(gb2reg)} vozila")
    return gb2reg, reg2gb, regs


def _get_map(force=False):
    now = time.time()
    with _map_lock:
        fresh = _map["gb2reg"] and (now - _map["ts"]) < MAP_TTL
        if fresh and not force:
            return _map["gb2reg"], _map["reg2gb"], _map["regs"]
    gb2reg, reg2gb, regs = _build_map()
    with _map_lock:
        _map.update(ts=now, gb2reg=gb2reg, reg2gb=reg2gb, regs=regs)
    return gb2reg, reg2gb, regs


# ==================== VISOKA RAZINA: lookup za /gdje ====================

def _disp_reg(reg_norm, regs):
    """Vrati originalni (citljivi) oblik registracije za normalizirani kljuc."""
    for r in regs:
        if norm_reg(r) == reg_norm:
            return r
    return reg_norm


def _suggest(query, pool, n=3):
    """2-3 najslicnije registracije (po slicnosti normaliziranih oblika)."""
    import difflib
    qn = norm_reg(query)
    uniq, seen = [], set()
    for r in pool:
        rn = norm_reg(r)
        if rn and rn not in seen:
            seen.add(rn)
            uniq.append(r)
    uniq.sort(key=lambda r: difflib.SequenceMatcher(None, qn, norm_reg(r)).ratio(),
              reverse=True)
    return uniq[:n]


def lookup(query):
    """Glavna funkcija za /gdje. Vrati dict sa 'status':
      ok         -> reg, gb, pos
      no_device  -> reg, gb (vozilo u Excelu, ali nema GPS uredaj)
      no_position-> reg, gb (uredaj postoji, ali nema trenutne pozicije)
      not_found  -> query, suggestions
      empty / error -> (poruka)
    Ne baca iznimke — greske vraca kao status='error'."""
    q = _txt(query)
    if not q:
        return {"status": "empty"}
    if not is_configured():
        return {"status": "error",
                "message": "Mobilisis nije konfiguriran (MOBILISIS_USER/PASS)."}

    try:
        gb2reg, reg2gb, regs = _get_map()
    except Exception as e:
        _log(f"mapiranje GB/REG nije uspjelo: {e}")
        monitoring.error("Mobilisis: mapiranje GB/REG nije uspjelo",
                         source="mobilisis", exc=e)
        return {"status": "error",
                "message": "Ne mogu učitati GARAŽNI BROJEVI.xlsx (GB↔REG)."}

    # "GB363" / "GB 363" / "gb-363" → goli GB broj (prefiks GB nije dio broja).
    m = re.fullmatch(r"(?i)gb[\s\-]*(\d+)", q)
    if m:
        q = m.group(1)

    # Upit = samo znamenke -> GB; inace registracija
    if re.fullmatch(r"\d+", q):
        gb = norm_gb(q)
        reg_norm = gb2reg.get(gb)
        if not reg_norm:
            return {"status": "not_found", "query": q,
                    "suggestions": _suggest(q, regs)}
    else:
        reg_norm = norm_reg(q)
        gb = reg2gb.get(reg_norm)

    try:
        devices = get_devices()
    except Exception as e:
        _log(f"get_devices greška: {e}")
        monitoring.error("Mobilisis: get_devices greška", source="mobilisis", exc=e)
        return {"status": "error", "message": "Mobilisis API ne odgovara (uređaji)."}

    by_norm = {}
    for d in devices:
        by_norm.setdefault(norm_reg(d["Name"]), d)
    dev = by_norm.get(reg_norm) if reg_norm else None

    if dev is None:
        # Vozilo poznato iz Excela (reg ili gb), ali nema GPS uredaja?
        if reg_norm and (reg_norm in reg2gb or gb):
            return {"status": "no_device",
                    "reg": _disp_reg(reg_norm, regs), "gb": gb}
        return {"status": "not_found", "query": q,
                "suggestions": _suggest(q, [d["Name"] for d in devices] + regs)}

    reg_display = dev["Name"] or _disp_reg(reg_norm, regs)
    try:
        positions = get_positions([dev["Id"]])
    except Exception as e:
        _log(f"get_positions greška: {e}")
        monitoring.error("Mobilisis: get_positions greška", source="mobilisis", exc=e)
        return {"status": "error", "message": "Mobilisis API ne odgovara (pozicije)."}

    pos = positions[0] if positions else None
    if not pos or pos.get("lat") is None or pos.get("lon") is None:
        return {"status": "no_position", "reg": reg_display, "gb": gb}
    return {"status": "ok", "reg": reg_display, "gb": gb, "pos": pos}


# ==================== SVE POZICIJE (za HTTP endpoint) ====================

def all_positions():
    """Sve trenutne pozicije svih vozila, obogacene s registracijom i GB.

    Vraca listu dictova (JSON-spremnih):
      {gb, registracija, lat, lon, brzina, smjer, motor(bool),
       vrijeme(ISO8601 UTC ili None), odometar, vozac(prijavljeni u Mobilisisu ili None)}
    lat/lon/brzina/smjer/odometar su brojevi (ili None). Vozila bez GB
    mapiranja dobiju gb=None. Baca MobilisisError na gresku (login/API/mapiranje)."""
    global _kljucevi_zapisani
    gb2reg, reg2gb, regs = _get_map()
    devices = get_devices()
    id2name = {str(d["Id"]): d.get("Name", "") for d in devices}
    id2raw = {str(d["Id"]): d.get("raw") or {} for d in devices}
    positions = get_positions()

    import gps_uredaji

    out = []
    po_vezi = naucenih = bez = s_vozacem = 0
    for p in positions:
        did = str(p.get("deviceId"))
        reg_display = _txt(id2name.get(did, ""))
        reg_norm = norm_reg(reg_display)
        # GB = zapamćena veza uređaj → GB (stalna, preregistracija je ne mijenja).
        gb = gps_uredaji.gb_za(did)
        if gb:
            po_vezi += 1
        else:
            # Novi uređaj: jednom ga poveži (GB u nazivu ili poklapanje imena s
            # GARAŽNI BROJEVI) i zapamti zauvijek; inače čeka ručnu vezu.
            gb = gb_iz_naziva(id2raw.get(did), p.get("raw")) or (reg2gb.get(reg_norm) if reg_norm else None)
            if gb:
                gps_uredaji.zapamti_ako_nema(did, gb, "automatski", reg_display)
                naucenih += 1
            else:
                bez += 1
        dt = parse_utc(p.get("dateTime"))
        vozac = vozac_iz_pozicije(p.get("raw"), id2raw.get(did))
        if vozac:
            s_vozacem += 1
        out.append({
            "gb": gb or None,
            "uredaj_id": did,
            "registracija": reg_display or None,
            "lat": p.get("lat"),
            "lon": p.get("lon"),
            "brzina": p.get("speed"),
            "smjer": p.get("heading"),
            "motor": ignition_on(p.get("ignition")),
            "vrijeme": dt.astimezone(timezone.utc).isoformat() if dt else None,
            "odometar": p.get("odometer"),
            # Vozač prijavljen u Mobilisisu (None = nitko / Mobilisis ga ne javlja).
            "vozac": vozac,
        })
    if naucenih or not _kljucevi_zapisani:
        _kljucevi_zapisani = True
        _log(f"GPS→GB: {po_vezi} po zapamćenoj vezi, {naucenih} novo povezano, {bez} bez GB-a")
        # Samo NAZIVI polja (bez vrijednosti — imena vozača ne idu u log), da se vidi
        # kako Mobilisis zove polje vozača ako ga gornje traženje ne prepozna.
        kljucevi = sorted({str(k) for p in positions if isinstance(p.get("raw"), dict) for k in p["raw"]})
        _log(f"vozač prijavljen na {s_vozacem}/{len(out)} vozila; polja pozicije: {', '.join(kljucevi)}")
    return out


def uredaji_s_gb():
    """Svi GPS uređaji iz Mobilisisa s vezom na GB (za ekran „📡 GPS uređaji").
    [{id, naziv, gb, izvor, ts}] — nepovezani (gb=None) idu prvi."""
    import gps_uredaji
    veze = gps_uredaji.sve()
    out = []
    for d in get_devices():
        did = str(d["Id"])
        v = veze.get(did) or {}
        out.append({"id": did, "naziv": d.get("Name") or "", "gb": v.get("gb"),
                    "izvor": v.get("izvor"), "ts": v.get("ts")})
    out.sort(key=lambda x: (x["gb"] is not None, x["naziv"]))
    return out
