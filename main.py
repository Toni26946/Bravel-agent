# ============================================================
#  BRAVEL AGENT - Telegram bot
#  - SQLite persistencija na Fly Volume (/data/bot.db)
#  - Podsjetnici: jednokratni, dnevni, tjedni, svaka N dana,
#    svaki N. tjedan, mjesecni
#  - Odgoda podsjetnika gumbima (+15 min, +1 h, +3 h, sutra)
#  - AI razgovor (Claude) s pamcenjem konteksta po korisniku
# ============================================================

import os
import re
import time
import json
import sqlite3
import calendar
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import telebot
import anthropic
import requests

import monitoring  # slanje gresaka/logova zasebnom monitoring botu (no-op ako nije konfiguriran)
import racuni      # obrada fotki racuna + upis u Excel na SharePointu
import backup      # dnevni backup bot.db na SharePoint
import mobilisis   # GPS pozicije vozila (Mobilisis Fleet) za /gdje
import whatsapp    # WhatsApp Cloud API (registracija broja, slanje) — admin komande
import whatsapp_racuni  # Faza 1: obrada računa/primki preko WhatsAppa (zaposlenici)
import whatsapp_meni  # WhatsApp izbornik/upravljačka ploča za vozače/radnike
import whatsapp_podsjetnici  # automatski tjedni podsjetnici vozačima (predlošci)
import whatsapp_paljenje  # potvrda vozača na paljenje kamiona (živa evidencija; iza flaga)
import whatsapp_odlazak  # odlazak s baze → vozač upiše koju prikolicu vuče (iza flaga)
import whatsapp_stajanje  # stajanje > 10 min → vozaču uputa da provjeri prikolicu (iza flaga)
import whatsapp_cjenik  # cjenik kupca s WhatsAppa → Flota OS (opis „cjenik <kupac>")
import whatsapp_mozak  # prijave kvarova aplikacija → moj-mozak → agent u oblaku (iza MOZAK_WA_KLJUC)
import whatsapp_dostava  # noqa: F401  statusi isporuke WhatsApp poruka (131047 → sam ponovi predloškom)
import dolasci    # obavijest vlasnicima kad kamion stigne na istovar (iza flaga DOLASCI_ON)
import benzinske   # registar benzinskih lanaca + praćenje cijena goriva
import podrska     # živi chat (podrška) za internu Flotu OS
import web_api     # lagani HTTP server (GET /api/pozicije, /zdrav)

# ==================== KONFIGURACIJA ====================

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
bot = telebot.TeleBot(TELEGRAM_TOKEN)

client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))


def _safe_create(_c, **kw):
    """messages.create otporno na promjene Anthropic SDK-a: ako novija verzija
    odbije neki keyword (npr. TypeError 'unexpected keyword argument temperature'),
    makni taj argument i pokušaj ponovno. Tako tiha nadogradnja SDK-a (anthropic je
    nepinnan) ne sruši podršku/sažetke/čitanje računa."""
    while True:
        try:
            return _c.messages.create(**kw)
        except TypeError as e:
            m = re.search(r"unexpected keyword argument '([^']+)'", str(e))
            if m and m.group(1) in kw:
                kw.pop(m.group(1), None)
                continue
            raise


# Whitelist: prvo pokusaj iz env varijable ALLOWED_USERS="123,456",
# ako je nema koristi hardkodiranu listu. Novog radnika dodajes sa:
#   fly secrets set ALLOWED_USERS=5191857104,7599693099,NOVI_ID
_env_users = os.getenv("ALLOWED_USERS", "")
if _env_users.strip():
    ALLOWED_USERS = [int(x) for x in _env_users.split(",") if x.strip()]
else:
    ALLOWED_USERS = [5191857104, 7599693099]

DB_FILE = "/data/bot.db" if os.path.isdir("/data") else "bot.db"

TZ = ZoneInfo("Europe/Zagreb")

HISTORY_LIMIT = 20  # zadnjih 20 poruka (10 izmjena) AI povijesti po korisniku
history = {}
history_lock = threading.Lock()

DAY_NAMES_SHORT = ["Pon", "Uto", "Sri", "Čet", "Pet", "Sub", "Ned"]
DAY_NAMES_INSTR = ["ponedjeljkom", "utorkom", "srijedom", "četvrtkom",
                   "petkom", "subotom", "nedjeljom"]


def get_now():
    return datetime.now(TZ)


# ==================== BAZA (SQLite) ====================
# Konekcija po operaciji + WAL mode = thread-safe bez rucnih lockova.

def db():
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reminders (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                text    TEXT    NOT NULL,
                time_ts REAL    NOT NULL,   -- unix timestamp, pouzdan za usporedbu
                fired   INTEGER DEFAULT 0   -- 1 = poslan (ceka eventualnu odgodu)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS recurring (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id    INTEGER NOT NULL,
                text       TEXT    NOT NULL,
                rtype      TEXT    NOT NULL,     -- 'daily' / 'weekly' / 'monthly'
                weekday    INTEGER,               -- 0=pon..6=ned (weekly)
                hour       INTEGER NOT NULL,
                minute     INTEGER NOT NULL,
                interval_n INTEGER DEFAULT 1,     -- svaka N dana / svaki N. tjedan
                anchor_ts  REAL,                  -- datum prvog okidanja (za interval)
                monthday   INTEGER,               -- dan u mjesecu (monthly)
                last_fired TEXT                   -- 'YYYY-MM-DD HH:MM' zadnjeg okidanja
            )
        """)
        # Dnevni log za izvjestaj: zabiljeske rada (kind='note') i poruke AI
        # razgovora (kind='user'/'assistant'). 'day' je datum u Europe/Zagreb
        # radi jednostavnog upita "sve od danas".
        conn.execute("""
            CREATE TABLE IF NOT EXISTS daily_log (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                day     TEXT    NOT NULL,   -- 'YYYY-MM-DD' (Europe/Zagreb)
                ts      REAL    NOT NULL,   -- unix timestamp (za poredak)
                kind    TEXT    NOT NULL,   -- 'note' | 'user' | 'assistant'
                text    TEXT    NOT NULL
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_daily_log_lookup "
            "ON daily_log (chat_id, day)"
        )
        # Registar rokova (registracija, tehnički, tahograf, vozačke, ADR…).
        # Samo evidencija/pregled — BEZ automatskih podsjetnika.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS rokovi (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                kategorija TEXT NOT NULL,   -- Registracija/Tehnički/Tahograf/Vozačka/ADR…
                subjekt    TEXT NOT NULL,   -- GB kamiona ili ime vozača
                datum      TEXT NOT NULL,   -- ISO 'YYYY-MM-DD' (datum isteka)
                napomena   TEXT,
                created_ts REAL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_rokovi_datum ON rokovi (datum)")
    # Migracija starije baze (dodavanje stupaca ako ne postoje)
    with db() as conn:
        for stmt in [
            "ALTER TABLE reminders ADD COLUMN fired INTEGER DEFAULT 0",
            "ALTER TABLE recurring ADD COLUMN interval_n INTEGER DEFAULT 1",
            "ALTER TABLE recurring ADD COLUMN anchor_ts REAL",
            "ALTER TABLE recurring ADD COLUMN monthday INTEGER",
        ]:
            try:
                conn.execute(stmt)
            except sqlite3.OperationalError:
                pass  # stupac vec postoji
    print(f"Baza spremna: {DB_FILE}")


def add_reminder(chat_id, text, dt):
    with db() as conn:
        conn.execute(
            "INSERT INTO reminders (chat_id, text, time_ts) VALUES (?, ?, ?)",
            (chat_id, text, dt.timestamp())
        )


def first_occurrence(rtype, hour, minute, weekday=None):
    """Prvi datum/vrijeme kada ponavljajuci podsjetnik treba okinuti."""
    now = get_now()
    t = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if rtype == "daily":
        if t <= now:
            t += timedelta(days=1)
    elif rtype == "weekly":
        t += timedelta(days=(weekday - now.weekday()) % 7)
        if t <= now:
            t += timedelta(days=7)
    return t


def add_recurring(chat_id, text, rtype, hour, minute,
                  weekday=None, interval=1, monthday=None):
    anchor_ts = None
    if rtype in ("daily", "weekly"):
        first = first_occurrence(rtype, hour, minute, weekday)
        # anchor = ponoc dana prvog okidanja (za racunanje intervala)
        anchor_ts = first.replace(hour=0, minute=0).timestamp()
    with db() as conn:
        conn.execute(
            "INSERT INTO recurring (chat_id, text, rtype, weekday, hour, minute, "
            "interval_n, anchor_ts, monthday) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (chat_id, text, rtype, weekday, hour, minute, interval, anchor_ts, monthday)
        )


def get_user_items(chat_id):
    """Vraca (jednokratni, ponavljajuci) za korisnika, deterministicki poredano."""
    with db() as conn:
        once = conn.execute(
            "SELECT * FROM reminders WHERE chat_id = ? AND fired = 0 "
            "ORDER BY time_ts, id",
            (chat_id,)
        ).fetchall()
        rec = conn.execute(
            "SELECT * FROM recurring WHERE chat_id = ? ORDER BY id",
            (chat_id,)
        ).fetchall()
    return once, rec


# ==================== DNEVNI LOG ====================
# Broj dana koliko cuvamo zapise; stariji se brisu kod izrade izvjestaja.
RETENTION_DAYS = 30


def _log(chat_id, kind, text):
    now = get_now()
    with db() as conn:
        conn.execute(
            "INSERT INTO daily_log (chat_id, day, ts, kind, text) VALUES (?, ?, ?, ?, ?)",
            (chat_id, now.strftime('%Y-%m-%d'), now.timestamp(), kind, text)
        )


def log_note(chat_id, text):
    _log(chat_id, "note", text)


def log_chat(chat_id, role, text):
    # role je 'user' ili 'assistant'
    _log(chat_id, role, text)


def get_today_log(chat_id):
    today = get_now().strftime('%Y-%m-%d')
    with db() as conn:
        return conn.execute(
            "SELECT kind, text, ts FROM daily_log WHERE chat_id = ? AND day = ? "
            "ORDER BY ts, id",
            (chat_id, today)
        ).fetchall()


def cleanup_old_logs():
    cutoff = get_now().timestamp() - RETENTION_DAYS * 86400
    with db() as conn:
        conn.execute("DELETE FROM daily_log WHERE ts < ?", (cutoff,))


# ==================== PARSIRANJE VREMENA ====================

def _make_description(original, spans):
    """Izbaci vremenske dijelove (spans) iz teksta i vrati cisti opis."""
    spans = sorted(spans)
    parts, prev = [], 0
    for s, e in spans:
        if s < prev:
            prev = max(prev, e)  # preklapajuci span - prosiri brisanje
            continue
        parts.append(original[prev:s])
        prev = e
    parts.append(original[prev:])
    desc = re.sub(r'\s+', ' ', ''.join(parts)).strip(' ,.;:-–—')
    # makni uvodne fraze tipa "podsjeti me (da)" iz opisa
    desc = re.sub(r'^(podsjeti\s+me\s+(da\s+)?|podsjetnik[:,]?\s*)', '', desc,
                  flags=re.IGNORECASE).strip(' ,.;:-–—')
    if not desc:
        return "Podsjetnik"
    return desc[0].upper() + desc[1:]


TIME_RE = r'(?:u|at|oko)\s*(\d{1,2})[:.]?(\d{2})?'

ORDINALS = {"drug": 2, "treć": 3, "četvrt": 4, "pet": 5, "šest": 6}

WEEKDAYS = [("ponedjeljak", 0), ("utorak", 1), ("srijeda", 2), ("četvrtak", 3),
            ("petak", 4), ("subota", 5), ("nedjelja", 6),
            ("pon", 0), ("uto", 1), ("sri", 2), ("čet", 3),
            ("pet", 4), ("sub", 5), ("ned", 6)]


def _find_weekday(low):
    """Nadji dan u tjednu u tekstu. Vraca (weekday, span) ili (None, None).
    \\b granice: 'pon' ne matcha 'ponuda', 'pet' ne matcha 'petsto'.
    Duzi nazivi prvi da 'ponedjeljak' ne bude prepoznat kao 'pon'."""
    for name, wd in WEEKDAYS:
        m = re.search(r'\b' + name + r'\b', low)
        if m:
            return wd, m.span()
    return None, None


def _interval_from(numstr, wordstr):
    if numstr:
        return int(numstr)
    if wordstr:
        for prefix, val in ORDINALS.items():
            if wordstr.startswith(prefix):
                return val
    return 1


def parse_time(text):
    """Vraca (rezultat, tip, opis).
    tip: 'once' (rezultat=datetime) / 'daily'/'weekly'/'monthly' (rezultat=dict) / None"""
    original = text.strip()
    low = original.lower()
    now = get_now()

    # 1. Konkretan datum: "7.7. u 10:30", ali i razdvojeno: "8.7. za tenis u 16"
    #    (?!\w) sprjecava da "12.5mm" bude prepoznat kao datum
    dm = re.search(r'\b(\d{1,2})[\./](\d{1,2})(?:[\./](\d{2,4}))?\.?(?!\w)', low)
    if dm:
        day, month = int(dm.group(1)), int(dm.group(2))
        year = int(dm.group(3)) if dm.group(3) else now.year
        if year < 100:
            year += 2000
        if 1 <= day <= 31 and 1 <= month <= 12:
            # vrijeme moze biti bilo gdje u poruci, samo ne unutar samog datuma
            tm = None
            for cand in re.finditer(TIME_RE, low):
                if cand.start() >= dm.end() or cand.end() <= dm.start():
                    tm = cand
                    break
            if tm:
                hour, minute = int(tm.group(1)), int(tm.group(2) or 0)
                try:
                    target = datetime(year, month, day, hour, minute, tzinfo=TZ)
                    if target < now:
                        target = target.replace(year=target.year + 1)
                    return target, "once", _make_description(original, [dm.span(), tm.span()])
                except Exception:
                    pass

    # 2. Mjesecno: "svaki mjesec 15. u 9" / "svakog 15. u mjesecu u 9"
    #    / "zadnji dan u mjesecu u 20"
    zm = re.search(r'zadnj\w+\s+dan\w*', low)
    mk = (re.search(r'svak\w*\s+mjesec\w*', low)
          or re.search(r'\bu\s+mjesecu\b', low)
          or (zm and re.search(r'\bmjesec\w*', low)))
    if mk:
        tm = re.search(TIME_RE, low)
        if tm:
            spans = [mk.span(), tm.span()]
            sk = re.search(r'\bsvak\w*\b', low)
            if sk and sk.span() != mk.span():
                spans.append(sk.span())
            if zm:
                monthday = 32  # 32 = zadnji dan u mjesecu (sentinel)
                spans.append(zm.span())
            else:
                dmm = re.search(r'\b(\d{1,2})\.(?!\d)', low)
                if dmm:
                    monthday = int(dmm.group(1))
                    spans.append(dmm.span())
                else:
                    monthday = now.day
            if 1 <= monthday <= 32:
                payload = {"monthday": monthday,
                           "hour": int(tm.group(1)), "minute": int(tm.group(2) or 0)}
                return payload, "monthly", _make_description(original, spans)

    # 3. Svaki N. tjedan / svaki drugi tjedan / svaki tjedan (+ opcionalni dan)
    wk = re.search(r'svak\w*\s+(?:(\d+)\.?\s*|([a-zčćšđž]+)\s+)?tjed\w*', low)
    if wk:
        tm = re.search(TIME_RE, low)
        if tm:
            interval = _interval_from(wk.group(1), wk.group(2))
            wd, wd_span = _find_weekday(low)
            spans = [wk.span(), tm.span()]
            if wd_span:
                spans.append(wd_span)
            if wd is None:
                wd = now.weekday()  # nije naveden dan -> danasnji dan u tjednu
            payload = {"weekday": wd, "interval": interval,
                       "hour": int(tm.group(1)), "minute": int(tm.group(2) or 0)}
            return payload, "weekly", _make_description(original, spans)

    # 4. Svaka N dana / svaki drugi dan
    dk = re.search(r'svak\w*\s+(?:(\d+)\.?\s*|([a-zčćšđž]+)\s+)dan\w*', low)
    if dk:
        tm = re.search(TIME_RE, low)
        if tm:
            interval = _interval_from(dk.group(1), dk.group(2))
            payload = {"interval": interval,
                       "hour": int(tm.group(1)), "minute": int(tm.group(2) or 0)}
            return payload, "daily", _make_description(original, [dk.span(), tm.span()])

    # 5. Svaki dan
    for kw in ["svaki dan", "svakodnevno", "daily"]:
        kw_pos = low.find(kw)
        if kw_pos != -1:
            tm = re.search(TIME_RE, low)
            if tm:
                payload = {"interval": 1,
                           "hour": int(tm.group(1)), "minute": int(tm.group(2) or 0)}
                desc = _make_description(original, [(kw_pos, kw_pos + len(kw)), tm.span()])
                return payload, "daily", desc

    # 6. Odredjeni dan u tjednu (svaki tjedan): "petak u 14 sastanak"
    wd, wd_span = _find_weekday(low)
    if wd is not None:
        tm = re.search(TIME_RE, low)
        if tm:
            payload = {"weekday": wd, "interval": 1,
                       "hour": int(tm.group(1)), "minute": int(tm.group(2) or 0)}
            return payload, "weekly", _make_description(original, [wd_span, tm.span()])

    # 7. Relativni - prekosutra PRIJE jer sadrzi "sutra"
    for kw, offset in [("prekosutra", 2), ("sutra", 1)]:
        kw_pos = low.find(kw)
        if kw_pos != -1:
            tm = re.search(TIME_RE, low)
            if tm:
                h, mi = int(tm.group(1)), int(tm.group(2) or 0)
                target = (now + timedelta(days=offset)).replace(
                    hour=h, minute=mi, second=0, microsecond=0)
                desc = _make_description(original, [(kw_pos, kw_pos + len(kw)), tm.span()])
                return target, "once", desc

    # 8. Za X minuta/sati - [a-zć]* hvata cijelu rijec (sata, sati, minuta...)
    m = re.search(r'za (\d+)\s*(minut[a-zć]*|min|sat[a-zć]*|h)\b', low)
    if m:
        num, unit = int(m.group(1)), m.group(2)
        delta = timedelta(hours=num) if ("sat" in unit or "h" in unit) else timedelta(minutes=num)
        return now + delta, "once", _make_description(original, [m.span()])

    # 9. Samo vrijeme: "U 11:35 idem na trening" -> danas (ili sutra ako je proslo)
    m = re.search(r'\bu\s*(\d{1,2})(?:[:.](\d{2}))?\b', low)
    if m:
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        if 0 <= h <= 23 and 0 <= mi <= 59:
            target = now.replace(hour=h, minute=mi, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            return target, "once", _make_description(original, [m.span()])

    return None, None, None


# ==================== OPISI PONAVLJANJA ====================

def recurring_label(r):
    """Ljudski citljiv opis rasporeda ponavljajuceg podsjetnika iz retka baze."""
    hhmm = f"{r['hour']:02d}:{r['minute']:02d}"
    n = r["interval_n"] or 1
    if r["rtype"] == "daily":
        return f"Svaki dan u {hhmm}" if n == 1 else f"Svaka {n} dana u {hhmm}"
    if r["rtype"] == "weekly":
        day = DAY_NAMES_SHORT[r["weekday"] or 0]
        return f"{day} u {hhmm}" if n == 1 else f"Svaki {n}. tjedan, {day} u {hhmm}"
    if r["rtype"] == "monthly":
        if (r["monthday"] or 1) >= 32:
            return f"Zadnji dan u mjesecu u {hhmm}"
        return f"Svaki mjesec {r['monthday']}. u {hhmm}"
    return hhmm


# ==================== SLANJE PORUKA ====================
# Bez parse_mode: korisnikov tekst s * ili _ ne smije srusiti slanje.

def safe_send(chat_id, text, markup=None):
    try:
        bot.send_message(chat_id, text, reply_markup=markup)
        return True
    except Exception as e:
        print(f"Greska pri slanju poruke ({chat_id}): {e}")
        monitoring.warning(f"Slanje poruke nije uspjelo ({chat_id}): {e}", source="safe_send")
        return False


def send_msg(chat_id, text, markup=None):
    """Kao safe_send, ali vrati message objekt (ili None) — treba za mapiranje
    reply-a (živi chat podrške) na message_id."""
    try:
        return bot.send_message(chat_id, text, reply_markup=markup)
    except Exception as e:
        monitoring.warning(f"Slanje poruke nije uspjelo ({chat_id}): {e}", source="send_msg")
        return None


# ==================== ŽIVI CHAT (PODRŠKA) — AI ASISTENT ====================
# Dispečeri na Floti OS razgovaraju s AI-jem (Claude). Dolazna poruka -> AI
# generira odgovor -> natrag korisniku preko WebSocketa (podrska.posalji_klijentu).
# Povijest po sesiji (za kontekst razgovora) drži se u RAM-u; briše se kad se
# sesija zatvori. Vlasnici NE moraju odgovarati; /podrska ostaje kao admin uvid
# (popis) i ručno ubacivanje poruke (override) ako baš treba ljudski upad.
PODRSKA_SYSTEM_PROMPT = (
    "Ti si stručna podrška za web-aplikaciju Flota OS (Jarvis) tvrtke Bravel d.o.o. — "
    "sustav za upravljanje flotom kamiona. Razgovaraš s internim korisnicima (dispečeri, ured).\n\n"
    "ŠTO FLOTA OS IMA (ekrani/funkcije):\n"
    "• Živa karta — trenutne GPS pozicije vozila (Mobilisis); klik na vozilo daje brzinu, "
    "status motora i vrijeme; ruta/putanja vozila za zadnjih N sati.\n"
    "• Planirane rute i Ture — dnevni nalozi i slaganje u ture; Optimalne ture / Optimizator "
    "grupira naloge da se smanji prazan hod (VRP).\n"
    "• Profitabilnost / Isplativost — marža po ruti/turi (km × stope: gorivo, cestarina, puni "
    "trošak €/km, korekcija praznog hoda).\n"
    "• Gorivo i Potrošnja — točenja i l/100km po vozilu/vozaču; Prihod — dnevni prihod iz naloga.\n"
    "• Usporedba vozača, Troškovi, Status vozila (aktivno/pasivno/prodano), Benzinske i cijene goriva.\n\n"
    "ALATI za ŽIVE podatke (KORISTI ih, ne nagađaj brojke): cijene_goriva (cijene po lancu), "
    "pozicija_vozila (GPS po registraciji/GB), prihod (pregled po mjesecu ILI po vozaču za dan "
    "YYYY-MM-DD), profitabilnost (marža/prihod/trošak/dobit po kamionu, zadnji dan), ture "
    "(trenutna tura po kamionu), potrosnja (litre i € goriva po mjesecu/režimu), gorivo_anomalije "
    "(nagli skokovi u potrošnji po kamionu + najveći potrošači), osiguranje_rokovi "
    "(police AO/AK koje uskoro ističu ili su istekle, po vozilu), status_vozila "
    "(koliko vozila je aktivno/pasivno/prodano + popis). Ako alat vrati grešku/nekonfigurirano, "
    "reci to iskreno i po potrebi uputi korisnika na odgovarajući ekran u aplikaciji.\n\n"
    "PREGLED POSLOVANJA / TJEDNI SAŽETAK: kad korisnik traži „sažetak”, „pregled”, „kako posluje "
    "flota” ili „tjedni izvještaj”, SAM pozovi više alata i sklopi kratak pregled u par jasnih "
    "redaka s brojkama: prihod (pregled), profitabilnost (marža po kamionu — istakni NAJBOLJE i "
    "NAJGORE), potrosnja + gorivo_anomalije (nagli skokovi u gorivu), po potrebi status_vozila. "
    "Budi iskren o razdoblju — podaci su po mjesecu / zadnjem radnom danu, pa nije nužno točno "
    "„ovaj tjedan”; ako korisnik traži baš tjedni presjek koji alat ne daje, reci to.\n\n"
    "STIL: odgovaraj KRATKO, jasno i na hrvatskom, konkretnim koracima. Ne izmišljaj funkcije ni "
    "podatke. Ako alat vrati grešku/nedostupno, reci to iskreno. Za ljudsku intervenciju ili ovlasti "
    "uputi da proslijede vlasnicima (Toni/ured).\n\n"
    "NIKAD NE IZMIŠLJAJ pojedinačne podatke (registracije, modele, GB brojeve, iznose) kojih NEMA u "
    "rezultatu alata. Koristi TOČNO ono što alat vrati. Ako je popis dug ili je u rezultatu naznaka da "
    "je skraćen/nepotpun (npr. 'napomena_popis'), reci to i ponudi filtriranje (po statusu, GB-u ili "
    "registraciji) umjesto da nabrajaš izmišljene stavke.\n\n"
    "FORMAT: odgovaraj u ČISTOM TEKSTU — chat prikazuje običan tekst pa se Markdown NE renderira. "
    "NE koristi zvjezdice za podebljano (**), NE koristi Markdown tablice (retke s |), ni # naslove. "
    "Za popise koristi jednostavne retke s crticom (-) ili emoji. Brojke piši u tekstu "
    "(npr. 'EU: 611 naloga, 512.316,74 €'), ne u tablici."
)

# Anthropic tool-use: alati kojima podrška ČITA žive podatke (bravel-agent ih servira).
PODRSKA_TOOLS = [
    {
        "name": "cijene_goriva",
        "description": ("Trenutne cijene goriva po lancu (Adria Oil, Tifon, Shell, Petrol, "
                        "Brebrić) sa smjerom promjene. Koristi za pitanja o cijenama goriva, "
                        "najjeftinijem gorivu ili usporedbi lanaca."),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "pozicija_vozila",
        "description": ("Trenutna GPS lokacija jednog vozila po registraciji (npr. ZG1234AB) ILI "
                        "garažnom broju (GB). Vraća koordinate, brzinu, status motora i vrijeme. "
                        "Koristi kad korisnik pita gdje je neki kamion."),
        "input_schema": {
            "type": "object",
            "properties": {"vozilo": {"type": "string",
                           "description": "registracija ili garažni broj (GB) vozila"}},
            "required": ["vozilo"],
        },
    },
    {
        "name": "prihod",
        "description": ("Prihod flote iz Flota OS-a. Bez datuma: pregled (broj naloga i prihod "
                        "po mjesecu/režimu). S datumom (YYYY-MM-DD): prihod po vozaču za taj dan. "
                        "Koristi za pitanja o prihodu/zaradi po danu ili mjesecu."),
        "input_schema": {
            "type": "object",
            "properties": {"datum": {"type": "string",
                           "description": "opcionalno, YYYY-MM-DD za dnevni prihod po vozaču"}},
            "required": [],
        },
    },
    {
        "name": "profitabilnost",
        "description": ("Isplativost po kamionu (GB) iz zadnjeg radnog dana: marža, prihod, "
                        "trošak, dobit. Koristi za pitanja o profitabilnosti/marži vozila."),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "ture",
        "description": ("Trenutna tura po kamionu (GB) iz Flota OS-a — tekuća tura vozača s "
                        "odredištem. Koristi za pitanja o trenutnim turama/gdje ide koji kamion."),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "potrosnja",
        "description": ("Potrošnja goriva iz Flota OS-a — litre i € po mjesecu i režimu "
                        "(Bravel / Bravel Logs). Koristi za pitanja o potrošnji goriva, "
                        "litrama ili trošku goriva po razdoblju."),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "status_vozila",
        "description": ("Status flote iz Flota OS-a — ukupan broj vozila i razdioba po statusu "
                        "(aktivno/pasivno/prodano) + popis {gb, status, model, reg}. Koristi za "
                        "pitanja koliko vozila je aktivno, koji su pasivni/prodani i sl."),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "gorivo_anomalije",
        "description": ("Nagli skokovi u potrošnji goriva po kamionu (mogući curenje/krađa/kvar) "
                        "iz Flota OS-a: kamion čija je potrošnja naglo skočila vs vlastiti "
                        "prosjek, uz sredinu flote i popis najvećih potrošača. Koristi za pitanja "
                        "o anomalijama goriva ili u sklopu tjednog pregleda poslovanja."),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "osiguranje_rokovi",
        "description": ("Police osiguranja (AO/AK) koje uskoro ističu ili su istekle, iz Flota "
                        "OS-a: po vozilu (GB) osiguravatelj, premija i datum isteka + dana do "
                        "isteka. Koristi za pitanja o osiguranju, isteku polica i rokovima."),
        "input_schema": {
            "type": "object",
            "properties": {"dana": {"type": "integer",
                           "description": "prag u danima (default 90) — koliko unaprijed gledati"}},
            "required": [],
        },
    },
]
_podrska_hist = {}          # session_id -> [{"role","content"}]
_podrska_hist_lock = threading.Lock()
_PODRSKA_HIST_LIMIT = 20    # zadnjih 20 poruka (10 izmjena) po sesiji


def _podrska_cijene_kompaktno():
    """Kompaktan sažetak cijena (bez lokacija postaja) za AI alat."""
    out = []
    for l in benzinske.trenutno():
        if l.get("goriva"):
            g = {x["gorivo"]: {"cijena": x["cijena"], "smjer": x.get("smjer")}
                 for x in l["goriva"]}
            out.append({"lanac": l["naziv"], "goriva": g})
        elif l.get("tip") == "kartica":
            out.append({"lanac": l["naziv"], "napomena": "kartična mreža — nema javne cijene"})
    return out


# Flota OS API (prihod/profitabilnost/ture) — servisni pristup preko X-Service-Key
# (ista tajna kao SERVICE_KEY na flota-os backendu; ključ NIKAD ne ide korisniku).
_FLOTA_OS_API = os.getenv("FLOTA_OS_API_URL", "https://bravel-flota-os-api.fly.dev").rstrip("/")
_FLOTA_OS_SERVICE_KEY = os.getenv("FLOTA_OS_SERVICE_KEY", "").strip()


def _flota_os_get(path, params=None):
    """GET na flota-os backend sa servisnim ključem. Vrati JSON ili {greska}."""
    if not _FLOTA_OS_SERVICE_KEY:
        return {"greska": "Flota OS servisni pristup nije konfiguriran (FLOTA_OS_SERVICE_KEY)."}
    try:
        r = requests.get(f"{_FLOTA_OS_API}{path}", params=params,
                         headers={"X-Service-Key": _FLOTA_OS_SERVICE_KEY}, timeout=25)
        if r.status_code == 401:
            return {"greska": "servisni ključ odbijen (provjeri da je isti na obje strane)"}
        if r.status_code != 200:
            return {"greska": f"Flota OS HTTP {r.status_code}"}
        return r.json()
    except Exception as e:
        return {"greska": f"Flota OS nedostupan: {e}"}


def _flota_os_post(path, telo=None):
    """POST na flota-os backend sa servisnim ključem. Vrati JSON ili {greska}."""
    if not _FLOTA_OS_SERVICE_KEY:
        return {"greska": "Flota OS servisni pristup nije konfiguriran (FLOTA_OS_SERVICE_KEY)."}
    try:
        r = requests.post(f"{_FLOTA_OS_API}{path}", json=telo or {},
                          headers={"X-Service-Key": _FLOTA_OS_SERVICE_KEY}, timeout=25)
        if r.status_code == 401:
            return {"greska": "servisni ključ odbijen (provjeri da je isti na obje strane)"}
        if r.status_code != 200:
            return {"greska": f"Flota OS HTTP {r.status_code}"}
        return r.json()
    except Exception as e:
        return {"greska": f"Flota OS nedostupan: {e}"}


def flota_zapisi_potvrdu(gb, vozac, vozi=True, odjavi=False):
    """Zapiši natrag u Flotu OS potvrdu/ispravak vozača za kamion (GB).
    Zove se iz WhatsApp ignition-toka: „Da vozim” → vozi=True; „Ne vozim” →
    vozi=False; ako vozač upiše da vozi drugi kamion, pošalje se dvaput
    (stari GB vozi=False + novi GB vozi=True). Vrati odgovor Flote OS."""
    gb = str(gb).strip()
    vozac = str(vozac).strip()
    if not gb or not vozac:
        return {"greska": "gb i vozac su obavezni"}
    telo = {"gb": gb, "vozac": vozac, "vozi": bool(vozi)}
    if odjavi:   # #469: vozač ne smije biti na dva vozila → Flota ga odjavi s drugih
        telo["odjavi_s_drugih"] = True
    return _flota_os_post("/api/flota/potvrda-vozila", telo)


def _javi_dispeceru(tekst):
    """Obavijest dispečerima (#469: prikolica na dva kamiona, vozač odjavljen sa starog):
    chat Podrška na Floti OS + Telegram vlasnicima (Podrška zna biti prazna)."""
    try:
        podrska.posalji_svima(tekst, od="🚛 Vozači i prikolice")
    except Exception as e:
        monitoring.warning(f"Dispečer obavijest (Podrška): {e}", source="wa_paljenje")
    for uid in ALLOWED_USERS:
        safe_send(uid, tekst)


def _podrska_alat(naziv, ulaz):
    """Izvrši alat koji je AI zatražio. Vrati JSON-spreman rezultat."""
    ulaz = ulaz or {}
    try:
        if naziv == "cijene_goriva":
            return {"cijene": _podrska_cijene_kompaktno()}
        if naziv == "pozicija_vozila":
            return mobilisis.lookup(ulaz.get("vozilo", ""))
        if naziv == "prihod":
            datum = (ulaz.get("datum") or "").strip()
            if datum:
                return _flota_os_get("/api/prihod/dan", params={"datum": datum})
            return _flota_os_get("/api/prihod/pregled")
        if naziv == "profitabilnost":
            return _flota_os_get("/api/flota/profitabilnost")
        if naziv == "ture":
            return _flota_os_get("/api/flota/ture")
        if naziv == "potrosnja":
            return _flota_os_get("/api/gorivo/pregled")
        if naziv == "gorivo_anomalije":
            return _flota_os_get("/api/flota/gorivo-anomalije")
        if naziv == "osiguranje_rokovi":
            dana = ulaz.get("dana")
            return _flota_os_get("/api/osiguranje/rokovi",
                                 params={"dana": int(dana) if dana else 90})
        if naziv == "status_vozila":
            d = _flota_os_get("/api/flota/status")
            # Flota zna imati stotine vozila; cijeli popis ne stane u rezultat
            # alata (rezanje -> model bi izmišljao registracije). Aktivnih je
            # najviše i nitko ih ne nabraja pojedinačno, pa u POPISU šaljemo samo
            # NE-aktivna vozila; ukupni broj po statusu ostaje u 'po_statusu'.
            if isinstance(d, dict) and isinstance(d.get("vozila"), list):
                akt = {"aktivno", "aktivan"}
                neaktivna = [v for v in d["vozila"]
                             if (v.get("status") or "").strip().lower() not in akt]
                broj_akt = d.get("po_statusu", {}).get("Aktivno", 0)
                d = {**d, "vozila": neaktivna,
                     "napomena_popis": (f"'vozila' sadrži SAMO ne-aktivna vozila "
                                        f"({len(neaktivna)}); aktivnih je {broj_akt} i "
                                        f"NISU u popisu. Ne izmišljaj pojedinačna aktivna vozila.")}
            return d
        return {"greska": f"nepoznat alat: {naziv}"}
    except Exception as e:
        return {"greska": str(e)}


_TOOL_REZ_LIMIT = 12000   # max znakova rezultata alata poslanog modelu


def _skrati_rezultat(rez):
    """Serijaliziraj rezultat alata za model. Ako je predug, NE reži tiho nasred
    JSON-a (to je model tumačio kao 'nastavi sam' i izmišljao) — nego stavi JASNU
    oznaku da je skraćeno, pa model (po promptu) kaže korisniku da suzi upit."""
    sadrzaj = json.dumps(rez, ensure_ascii=False)
    if len(sadrzaj) <= _TOOL_REZ_LIMIT:
        return sadrzaj
    return (sadrzaj[:_TOOL_REZ_LIMIT] +
            " …⚠️[REZULTAT SKRAĆEN jer je predug — NE izmišljaj ostatak popisa; "
            "reci korisniku da suzi upit (npr. po GB-u, datumu ili statusu)]")


def _ocisti_markdown(text):
    """Chat prikazuje ČIST tekst — Markdown se ne renderira, pa se ** i # vide
    doslovno. Model (haiku) povremeno svejedno ubaci Markdown; ovo ga uklanja
    kao zadnju liniju obrane (neovisno o promptu). Zadržava čitljive retke."""
    if not text:
        return text
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", text)       # **podebljano** -> podebljano
    t = re.sub(r"__(.+?)__", r"\1", t)               # __podebljano__ -> podebljano
    t = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", t)      # # naslovi -> obican redak
    t = re.sub(r"(?m)^\s*\|.*\|\s*$", "", t)         # retci Markdown tablice -> makni
    t = re.sub(r"(?m)^\s*[-*]{3,}\s*$", "", t)       # --- / *** razdjelnici -> makni
    t = re.sub(r"\n{3,}", "\n\n", t)                 # ne ostavljaj 3+ praznih redaka
    return t.strip()


def _podrska_ai_odgovori(session_id, ime, tekst):
    """Callback iz podrska (aiohttp executor thread): AI (s alatima za žive
    podatke) generira odgovor i šalje ga natrag u chat. Povijest po sesiji."""
    try:
        with _podrska_hist_lock:
            hist = list(_podrska_hist.get(session_id, []))
        messages = hist + [{"role": "user", "content": tekst}]

        odg = ""
        zadnja_poz = None   # zadnja uspješna GPS pozicija (za „prikaži na karti”)
        for _ in range(5):  # agentic petlja: dopusti nekoliko poziva alata
            resp = _safe_create(client,
                model="claude-haiku-4-5",
                max_tokens=1024,
                system=PODRSKA_SYSTEM_PROMPT,
                tools=PODRSKA_TOOLS,
                messages=messages,
                temperature=0.3,
            )
            if resp.stop_reason == "tool_use":
                messages.append({"role": "assistant", "content": resp.content})
                rezultati = []
                for blok in resp.content:
                    if getattr(blok, "type", None) == "tool_use":
                        rez = _podrska_alat(blok.name, blok.input or {})
                        if (blok.name == "pozicija_vozila" and isinstance(rez, dict)
                                and rez.get("status") == "ok"):
                            zadnja_poz = rez
                        rezultati.append({
                            "type": "tool_result",
                            "tool_use_id": blok.id,
                            "content": _skrati_rezultat(rez),
                        })
                messages.append({"role": "user", "content": rezultati})
                continue
            odg = "".join(b.text for b in resp.content
                          if getattr(b, "type", None) == "text").strip()
            break
        else:
            # Petlja iscrpljena a model još traži alate -> još jedan poziv BEZ alata,
            # da bude prisiljen dati tekstualni odgovor iz već prikupljenih podataka
            # (umjesto da korisnik dobije prazan/generički fallback).
            resp = _safe_create(client,
                model="claude-haiku-4-5", max_tokens=1024,
                system=PODRSKA_SYSTEM_PROMPT, messages=messages, temperature=0.3,
            )
            odg = "".join(b.text for b in resp.content
                          if getattr(b, "type", None) == "text").strip()

        if not odg:
            odg = "Možete li malo pojasniti pitanje? Rado ću pomoći oko Flote OS."
        odg = _ocisti_markdown(odg)   # chat ne renderira Markdown -> makni ** __ # | itd.
        # Ako je u ovom odgovoru dohvaćena GPS pozicija, uvijek ponudi kartu
        # (link je klikabilan i u web chatu). Ne dupliciraj ako model već ima link.
        linija_karta = _karta_linija(zadnja_poz)
        if linija_karta and "maps." not in odg and "google.com/maps" not in odg:
            odg = f"{odg}\n\n{linija_karta}"
        with _podrska_hist_lock:
            h = _podrska_hist.setdefault(session_id, [])
            h.append({"role": "user", "content": tekst})
            h.append({"role": "assistant", "content": odg})
            _podrska_hist[session_id] = h[-_PODRSKA_HIST_LIMIT:]
        podrska.posalji_klijentu(session_id, odg, od="Podrška")
    except Exception as e:
        monitoring.error("Podrška AI odgovor nije uspio", source="podrska", exc=e)
        podrska.posalji_klijentu(
            session_id,
            "Ispričavam se, trenutno ne mogu odgovoriti. Pokušajte ponovno za koji trenutak.",
            od="Podrška")


def _podrska_zatvori(session_id):
    """Sesija zatvorena -> oslobodi povijest razgovora."""
    with _podrska_hist_lock:
        _podrska_hist.pop(session_id, None)


def _podrska_worker(chat_id, arg):
    """Komanda /podrska (admin uvid; na podršku odgovara AI):
      /podrska                 -> popis aktivnih chat sesija
      /podrska <id> <tekst>    -> ručno ubaci poruku korisniku (ljudski override)."""
    try:
        arg = (arg or "").strip()
        if not arg:
            sesije = podrska.aktivne()
            if not sesije:
                safe_send(chat_id, "💬 Nema aktivnih chat sesija podrške.")
                return
            linije = ["💬 Aktivne sesije podrške (odgovara AI):"]
            for s in sesije:
                zadnja = f" — „{s['zadnja']}”" if s.get("zadnja") else ""
                linije.append(f"• #{s['id']} · {s['ime']}{zadnja}")
            linije.append("\nRučni upad (override): /podrska <id> <poruka>")
            safe_send(chat_id, "\n".join(linije))
            return
        parts = arg.split(maxsplit=1)
        sid = parts[0]
        tekst = parts[1].strip() if len(parts) > 1 else ""
        if not tekst:
            safe_send(chat_id, f"Napiši poruku: /podrska {sid} <poruka>")
            return
        if podrska.posalji_klijentu(sid, tekst):
            safe_send(chat_id, f"✅ Poslano korisniku (#{sid}).")
        else:
            safe_send(chat_id, f"⚠️ Sesija #{sid} više nije aktivna (korisnik je zatvorio chat).")
    except Exception as e:
        monitoring.error("Greška u /podrska", source="podrska", exc=e)
        safe_send(chat_id, f"❌ Greška: {e}")


def handle_podrska(message):
    parts = message.text.split(maxsplit=1)
    arg = parts[1] if len(parts) > 1 else ""
    threading.Thread(target=_podrska_worker, args=(message.chat.id, arg),
                     daemon=True).start()


def snooze_markup(reminder_id):
    """Gumbi za odgodu ispod okinutog podsjetnika."""
    mk = telebot.types.InlineKeyboardMarkup()
    mk.row(
        telebot.types.InlineKeyboardButton("+15 min", callback_data=f"snz_{reminder_id}_15"),
        telebot.types.InlineKeyboardButton("+1 h", callback_data=f"snz_{reminder_id}_60"),
        telebot.types.InlineKeyboardButton("+3 h", callback_data=f"snz_{reminder_id}_180"),
    )
    mk.row(
        telebot.types.InlineKeyboardButton("📅 Sutra", callback_data=f"snz_{reminder_id}_1440"),
        telebot.types.InlineKeyboardButton("✅ Gotovo", callback_data=f"snz_{reminder_id}_done"),
    )
    return mk


# ==================== PROVJERA PODSJETNIKA (thread) ====================

def _interval_due(r, today):
    """Provjera intervala za daily/weekly s N>1 (anchor = datum prvog okidanja)."""
    n = r["interval_n"] or 1
    if n <= 1 or not r["anchor_ts"]:
        return True
    anchor = datetime.fromtimestamp(r["anchor_ts"], TZ).date()
    days = (today - anchor).days
    if days < 0:
        return False
    if r["rtype"] == "daily":
        return days % n == 0
    return (days // 7) % n == 0  # weekly


def _job_fire_once(name, fired_key):
    """True samo prvi put za dani (name, fired_key) — perzistentni guard u bazi
    da se scheduled job ne okine dvaput (npr. kod restarta u istoj minuti)."""
    with db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS jobs "
                     "(name TEXT PRIMARY KEY, last_fired TEXT)")
        row = conn.execute("SELECT last_fired FROM jobs WHERE name = ?", (name,)).fetchone()
        if row and row[0] == fired_key:
            return False
        conn.execute("INSERT INTO jobs (name, last_fired) VALUES (?, ?) "
                     "ON CONFLICT(name) DO UPDATE SET last_fired = excluded.last_fired",
                     (name, fired_key))
    return True


def _wa_auto_podsjetnici():
    """Pozvano iz rasporeda: pošalji tjedne podsjetnike i javi sažetak vlasnicima."""
    try:
        sazetak = whatsapp_podsjetnici.posalji_tjedne()
        for uid in ALLOWED_USERS:
            safe_send(uid, sazetak)
    except Exception as e:
        monitoring.error("WhatsApp auto podsjetnici pali", source="wa_podsjetnici", exc=e)


def _benzinske_warm():
    """Zagrij keš lokacija postaja (OSM) na startu — best-effort."""
    try:
        benzinske.dohvati_postaje()
    except Exception as e:
        monitoring.warning(f"Benzinske postaje (OSM) warm: {e}", source="benzinske")


def _benzinske_cijene_osvjezi():
    """SLUŽBENE cijene po postaji (HR Ministarstvo, AT E-Control, DE Tankerkönig) — svakih ~20 min, bez prekidača.
    Best-effort: greška izvora ostavlja zadnji keš, a postaja bez cijene se prikazuje kao „cijena nije objavljena"."""
    try:
        import cijene_postaja
        cijene_postaja.hr_postaje(force=True)
        tocke = [t for lista in benzinske.postaje_cache().values() for t in lista
                 if str(t.get("zemlja") or "HR").upper() != "HR"]
        cijene_postaja.osvjezi_strane(tocke)
    except Exception as e:
        monitoring.warning(f"Benzinske službene cijene: {e}", source="benzinske")


def _benzinske_auto():
    """Pozvano iz rasporeda: osvježi cijene goriva (evidencija) i, ako je bilo
    promjena, javi kratki sažetak vlasnicima. Best-effort — nikad ne ruši petlju."""
    try:
        # Osvjezi i lokacije postaja (OSM) — dohvati_postaje ima tjedni TTL,
        # pa se stvarni Overpass poziv dogodi najvise jednom tjedno.
        try:
            benzinske.dohvati_postaje()
        except Exception as e:
            monitoring.warning(f"Benzinske postaje (OSM) osvježavanje: {e}",
                               source="benzinske")
        sazetak, promjena = benzinske.osvjezi_sve()
        if promjena > 0:
            for uid in ALLOWED_USERS:
                safe_send(uid, sazetak)
    except Exception as e:
        monitoring.error("Benzinske auto osvježavanje palo", source="benzinske", exc=e)


# ==================== ZDRAVLJE VANJSKIH OVISNOSTI ====================
# Heartbeat javlja samo da je PROCES bota živ. Ovo aktivno provjerava jesu li
# vanjske ovisnosti (Mobilisis GPS, Flota OS API) stvarno dostupne — bot zna
# biti živ a karta prazna jer Mobilisis ne odgovara.
#
# LAŽNE UZBUNE: Flota OS API se na Fly-u gasi kad je neaktivan (auto_stop,
# min_machines_running=0) radi štednje. Prvi poziv nakon mirovanja budi stroj i
# zna trajati dulje -> jednokratni timeout NIJE stvarni pad. Zato: (1) veći
# timeout, i (2) alarmiramo TEK nakon HEALTH_PRAG_PADOVA uzastopnih padova.
_health_stanje = {}          # naziv ovisnosti -> "ok" | "down" (down = već alarmirano)
_health_padovi = {}          # naziv -> broj UZASTOPNIH padova (reset na uspjeh)
_health_zadnji_ts = 0.0      # unix vrijeme zadnje provjere
HEALTH_INTERVAL = int(os.getenv("HEALTH_INTERVAL", "300"))       # koliko često (s), default 5 min
HEALTH_PRAG_PADOVA = int(os.getenv("HEALTH_PRAG_PADOVA", "2"))   # uzastopnih padova prije alarma


def _health_mobilisis():
    """(ok, poruka). Ako Mobilisis nije konfiguriran -> ne alarmiraj (namjerno isključen)."""
    if not mobilisis.is_configured():
        return True, "nije konfiguriran (preskačem)"
    poz = mobilisis.get_positions()
    if isinstance(poz, list):
        return True, f"{len(poz)} pozicija"
    return False, "neočekivan odgovor (nije lista)"


def _health_flota_os():
    """(ok, poruka). Ako servisni pristup nije postavljen -> ne alarmiraj. Na
    timeout jednom ponovi (stroj se možda budi iz auto-stopa)."""
    if not _FLOTA_OS_SERVICE_KEY:
        return True, "servisni pristup nije konfiguriran (preskačem)"
    for pokusaj in (1, 2):
        try:
            r = requests.get(f"{_FLOTA_OS_API}/health", timeout=25)
            if r.status_code == 200:
                return True, ("200 OK" if pokusaj == 1 else "200 OK (nakon buđenja)")
            return False, f"HTTP {r.status_code}"
        except requests.exceptions.Timeout:
            if pokusaj == 1:
                continue   # prvi poziv je vjerojatno probudio stroj; pokušaj još jednom
            return False, "timeout (2×) — ni nakon buđenja"


_HEALTH_PROVJERE = [
    ("Mobilisis (GPS pozicije)", _health_mobilisis),
    ("Flota OS API", _health_flota_os),
]


def provjeri_zdravlje():
    """Provjeri sve ovisnosti. Vrati listu (naziv, ok, poruka). Alarmira admina
    TEK nakon HEALTH_PRAG_PADOVA uzastopnih padova (da cold-start blip ne lažira
    uzbunu) i javi oporavak (preko monitoringa)."""
    rezultati = []
    for naziv, fn in _HEALTH_PROVJERE:
        try:
            ok, poruka = fn()
            ok = bool(ok)
        except Exception as e:
            ok, poruka = False, str(e)
        rezultati.append((naziv, ok, poruka))
        prije = _health_stanje.get(naziv)
        if not ok:
            _health_padovi[naziv] = _health_padovi.get(naziv, 0) + 1
            if _health_padovi[naziv] >= HEALTH_PRAG_PADOVA and prije != "down":
                monitoring.error(
                    f"Ovisnost PALA: {naziv} — {poruka} "
                    f"({_health_padovi[naziv]} uzastopnih)", source="health")
                _health_stanje[naziv] = "down"
        else:
            if prije == "down":
                monitoring.info(f"Ovisnost se oporavila: {naziv} — {poruka}", source="health")
            _health_padovi[naziv] = 0
            _health_stanje[naziv] = "ok"
    return rezultati


def check_reminders():
    while True:
        # Cijeli ciklus u try/except - thread ne smije umrijeti.
        try:
            now = get_now()
            now_ts = now.timestamp()
            fired_key = now.strftime('%Y-%m-%d %H:%M')
            today = now.date()

            # --- jednokratni ---
            with db() as conn:
                due = conn.execute(
                    "SELECT * FROM reminders WHERE fired = 0 AND time_ts <= ?",
                    (now_ts,)
                ).fetchall()

            for r in due:
                # Oznaci kao poslan PRIJE slanja (da ne spama kod greske),
                # red ostaje u bazi zbog gumba za odgodu.
                with db() as conn:
                    conn.execute("UPDATE reminders SET fired = 1 WHERE id = ?", (r["id"],))
                safe_send(r["chat_id"], f"🔔 PODSJETNIK\n\n{r['text']}",
                          markup=snooze_markup(r["id"]))

            # --- ponavljajuci ---
            with db() as conn:
                rec = conn.execute("SELECT * FROM recurring").fetchall()

            for r in rec:
                if r["last_fired"] == fired_key:
                    continue  # vec okinuo ovu minutu

                if r["hour"] != now.hour or r["minute"] != now.minute:
                    continue

                should_fire = False
                if r["rtype"] == "daily":
                    should_fire = _interval_due(r, today)
                elif r["rtype"] == "weekly" and r["weekday"] == now.weekday():
                    should_fire = _interval_due(r, today)
                elif r["rtype"] == "monthly":
                    last_day = calendar.monthrange(now.year, now.month)[1]
                    md = r["monthday"] or 1
                    # 32 = zadnji dan; 31. u kracem mjesecu okida na zadnji dan
                    effective = last_day if md >= 32 else min(md, last_day)
                    should_fire = (now.day == effective)

                if should_fire:
                    with db() as conn:
                        conn.execute("UPDATE recurring SET last_fired = ? WHERE id = ?",
                                     (fired_key, r["id"]))
                    safe_send(r["chat_id"],
                              f"🔄 PODSJETNIK ({recurring_label(r)})\n\n{r['text']}")

            # --- tjedni WhatsApp podsjetnik vozacima (best-effort, gura predloske) ---
            # Okida se samo ako je ukljucen prekidac; raspored: DAN/SAT/MIN (env).
            if os.getenv("WHATSAPP_PODSJETNICI_ON", "").strip() == "1":
                try:
                    wd = int(os.getenv("WHATSAPP_PODSJETNIK_DAN", "4"))   # 4 = petak
                    hh = int(os.getenv("WHATSAPP_PODSJETNIK_SAT", "15"))
                    mm = int(os.getenv("WHATSAPP_PODSJETNIK_MIN", "0"))
                    if (now.weekday() == wd and now.hour == hh and now.minute == mm
                            and _job_fire_once("wa_podsjetnici", fired_key)):
                        threading.Thread(target=_wa_auto_podsjetnici, daemon=True).start()
                except Exception as e:
                    monitoring.warning(f"WhatsApp podsjetnik raspored: {e}",
                                       source="wa_podsjetnici")

            # --- benzinske: SLUŽBENE cijene po postaji svakih 20 min (minute 3/23/43) ---
            if now.minute in (3, 23, 43) and _job_fire_once(f"benzinske_cijene_{now.hour}_{now.minute}", fired_key):
                threading.Thread(target=_benzinske_cijene_osvjezi, daemon=True).start()

            # --- benzinske: periodicko osvjezavanje cijena (best-effort) ---
            # Okida se samo ako je ukljucen prekidac BENZINSKE_ON=1, u satima iz
            # BENZINSKE_SATI (default "7,13,19"), u minuti 5. _job_fire_once cuva
            # od dvostrukog okidanja kod restarta u istoj minuti.
            if os.getenv("BENZINSKE_ON", "").strip() == "1" and now.minute == 5:
                try:
                    sati = [int(x) for x in os.getenv("BENZINSKE_SATI", "7,13,19")
                            .split(",") if x.strip().isdigit()]
                    if now.hour in sati and _job_fire_once(
                            f"benzinske_{now.hour}", fired_key):
                        threading.Thread(target=_benzinske_auto, daemon=True).start()
                except Exception as e:
                    monitoring.warning(f"Benzinske raspored: {e}", source="benzinske")

            # --- tjedni izvještaj goriva (anomalije potrošnje) na Telegram ---
            # Samo ako je GORIVO_ANOM_ON=1; raspored DAN/SAT/MIN (default pon 07:00).
            # Prema zadanom šalje samo kad ima skokova (bez tjednog šuma).
            if os.getenv("GORIVO_ANOM_ON", "").strip() == "1":
                try:
                    gd = int(os.getenv("GORIVO_ANOM_DAN", "0"))   # 0 = ponedjeljak
                    gh = int(os.getenv("GORIVO_ANOM_SAT", "7"))
                    gm = int(os.getenv("GORIVO_ANOM_MIN", "0"))
                    if (now.weekday() == gd and now.hour == gh and now.minute == gm
                            and _job_fire_once("gorivo_tjedni", fired_key)):
                        threading.Thread(target=_gorivo_auto, daemon=True).start()
                except Exception as e:
                    monitoring.warning(f"Gorivo raspored: {e}", source="gorivo")

            # --- zdravlje vanjskih ovisnosti (Mobilisis, Flota OS) svakih HEALTH_INTERVAL s ---
            global _health_zadnji_ts
            if now_ts - _health_zadnji_ts >= HEALTH_INTERVAL:
                _health_zadnji_ts = now_ts
                try:
                    provjeri_zdravlje()
                except Exception as e:
                    monitoring.warning(f"Health provjera: {e}", source="health")

            # --- radnički WhatsApp podsjetnici (dospjeli) ---
            try:
                whatsapp_meni.posalji_dospjele()
            except Exception as e:
                monitoring.warning(f"WA podsjetnici isporuka: {e}", source="wa_meni")

            # --- praćenje paljenja kamiona (potvrda vozača) ---
            # Sam odlučuje je li vrijeme za novu provjeru pozicija; radi samo ako
            # je WHATSAPP_IGNITION_ON=1. Teški dio (mreža) ide u zasebnu nit.
            try:
                whatsapp_paljenje.tick()
            except Exception as e:
                monitoring.warning(f"Paljenje tick: {e}", source="wa_paljenje")

            # --- odlazak kamiona s baze → upit vozaču koju prikolicu vuče ---
            # Radi samo ako je WHATSAPP_ODLAZAK_ON=1; mreža ide u zasebnu nit.
            try:
                whatsapp_odlazak.tick()
            except Exception as e:
                monitoring.warning(f"Odlazak tick: {e}", source="wa_odlazak")

            # --- stajanje > 10 min izvan baze → upozorenje: provjeri prikolicu ---
            try:
                whatsapp_stajanje.tick()
            except Exception as e:
                monitoring.warning(f"Stajanje tick: {e}", source="wa_stajanje")

            # --- dolazak kamiona na istovar → obavijest vlasnicima (iza DOLASCI_ON) ---
            try:
                dolasci.tick()
            except Exception as e:
                monitoring.warning(f"Dolasci tick: {e}", source="dolasci")

            # --- ciscenje: poslani jednokratni stariji od 2 dana ---
            with db() as conn:
                conn.execute("DELETE FROM reminders WHERE fired = 1 AND time_ts < ?",
                             (now_ts - 172800,))

        except Exception as e:
            print(f"Greska u check_reminders petlji: {e}")
            monitoring.error("Greska u check_reminders petlji", source="check_reminders", exc=e)

        time.sleep(10)


# ==================== ODGODA (snooze gumbi) ====================

@bot.callback_query_handler(func=lambda c: c.data.startswith("snz_"))
def snooze_callback(c):
    if c.from_user.id not in ALLOWED_USERS:
        bot.answer_callback_query(c.id)
        return

    try:
        _, rid, val = c.data.split("_")
        rid = int(rid)

        with db() as conn:
            row = conn.execute(
                "SELECT * FROM reminders WHERE id = ? AND chat_id = ?",
                (rid, c.message.chat.id)
            ).fetchone()

        if not row:
            bot.answer_callback_query(c.id, "Taj podsjetnik više ne postoji.")
            return

        if val == "done":
            with db() as conn:
                conn.execute("DELETE FROM reminders WHERE id = ?", (rid,))
            bot.answer_callback_query(c.id, "✅ Označeno kao gotovo")
            try:
                bot.edit_message_text(f"✅ GOTOVO\n\n{row['text']}",
                                      c.message.chat.id, c.message.message_id)
            except Exception:
                pass
            return

        minutes = int(val)
        now_ts = get_now().timestamp()
        if minutes == 1440:
            # "Sutra" = izvorno vrijeme + 24h (isti sat kao original)
            new_ts = row["time_ts"] + 86400
            while new_ts <= now_ts:
                new_ts += 86400
        else:
            new_ts = now_ts + minutes * 60

        with db() as conn:
            conn.execute("UPDATE reminders SET time_ts = ?, fired = 0 WHERE id = ?",
                         (new_ts, rid))

        new_dt = datetime.fromtimestamp(new_ts, TZ)
        bot.answer_callback_query(c.id, f"⏰ Pomaknuto na {new_dt.strftime('%d.%m. %H:%M')}")
        try:
            bot.edit_message_text(
                f"🔔 PODSJETNIK\n\n{row['text']}\n\n"
                f"⏰ Pomaknuto na {new_dt.strftime('%d.%m.%Y. u %H:%M')}",
                c.message.chat.id, c.message.message_id)
        except Exception:
            pass

    except Exception as e:
        print(f"Greska u snooze_callback: {e}")
        monitoring.error("Greska u snooze_callback", source="snooze_callback", exc=e)
        bot.answer_callback_query(c.id, "Greška pri odgodi.")


# ==================== PRIKAZ I BRISANJE ====================

def _short(text, n=25):
    return text if len(text) <= n else text[:n - 1] + "…"


def build_reminders_view(chat_id):
    """Sastavlja tekst liste i gumbe za brisanje.
    Vraca (tekst, markup) - markup je None ako nema podsjetnika."""
    once, rec = get_user_items(chat_id)

    if not once and not rec:
        return "Trenutno nemaš aktivnih podsjetnika.", None

    lines = ["📋 Tvoji podsjetnici:", ""]
    markup = telebot.types.InlineKeyboardMarkup()

    if once:
        lines.append("Jednokratni:")
        for r in once:
            dt = datetime.fromtimestamp(r["time_ts"], TZ)
            lines.append(f"• {dt.strftime('%d.%m.%Y. u %H:%M')} → {r['text']}")
            markup.add(telebot.types.InlineKeyboardButton(
                f"🗑⏰ {dt.strftime('%d.%m. %H:%M')} — {_short(r['text'])}",
                callback_data=f"del_o_{r['id']}"
            ))
        lines.append("")

    if rec:
        lines.append("Ponavljajući:")
        for r in rec:
            label = recurring_label(r)
            lines.append(f"• 🔄 {label} → {r['text']}")
            markup.add(telebot.types.InlineKeyboardButton(
                f"🗑🔄 {label} — {_short(r['text'])}",
                callback_data=f"del_r_{r['id']}"
            ))

    lines.append("")
    lines.append("Za brisanje klikni gumb ispod 👇")
    return "\n".join(lines), markup


def show_reminders(message):
    text, markup = build_reminders_view(message.chat.id)
    bot.reply_to(message, text, reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("del_"))
def delete_callback(c):
    # Odmah zaustavi "ucitavanje" na gumbu
    try:
        bot.answer_callback_query(c.id)
    except Exception:
        pass

    if c.from_user.id not in ALLOWED_USERS:
        return

    try:
        _, kind, rid = c.data.split("_")
        rid = int(rid)
        table = "reminders" if kind == "o" else "recurring"
        print(f"[DELETE] zahtjev: table={table}, id={rid}, chat={c.message.chat.id}")

        conn = db()
        try:
            row = conn.execute(
                f"SELECT text FROM {table} WHERE id = ? AND chat_id = ?",
                (rid, c.message.chat.id)
            ).fetchone()
            if row:
                cur = conn.execute(f"DELETE FROM {table} WHERE id = ?", (rid,))
                conn.commit()
                print(f"[DELETE] obrisano redaka: {cur.rowcount}, tekst: {row['text']}")
            else:
                print(f"[DELETE] nije pronadjen: table={table}, id={rid}, chat={c.message.chat.id}")
        finally:
            conn.close()

        if row:
            bot.answer_callback_query(c.id, f"🗑 Obrisano: {_short(row['text'])}")
        else:
            bot.answer_callback_query(c.id, "Taj podsjetnik više ne postoji.")

        # Osvjezi poruku s novom listom
        text, markup = build_reminders_view(c.message.chat.id)
        try:
            bot.edit_message_text(text, c.message.chat.id, c.message.message_id,
                                  reply_markup=markup)
        except Exception as e:
            print(f"[DELETE] edit poruke nije uspio (vjerojatno nebitno): {e}")

    except Exception as e:
        print(f"[DELETE] GRESKA: {e}")
        monitoring.error("Greska u delete_callback", source="delete_callback", exc=e)

# ==================== AI RAZGOVOR ====================

SYSTEM_PROMPT = (
    "Ti si koristan asistent tvrtke Bravel. Odgovaraj kratko, jasno i na hrvatskom, "
    "osim ako te korisnik izričito pita na drugom jeziku."
)


def get_ai_response(chat_id, text):
    try:
        with history_lock:
            user_history = list(history.get(chat_id, []))

        messages = (
            user_history
            + [{"role": "user", "content": text}]
        )

        response = _safe_create(client,
            model="claude-haiku-4-5",
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            messages=messages,
            temperature=0.7,
        )
        answer = response.content[0].text

        with history_lock:
            h = history.setdefault(chat_id, [])
            h.append({"role": "user", "content": text})
            h.append({"role": "assistant", "content": answer})
            history[chat_id] = h[-HISTORY_LIMIT:]

        # Trajno spremi izmjenu za dnevni izvjestaj (RAM povijest se gubi kod restarta)
        log_chat(chat_id, "user", text)
        log_chat(chat_id, "assistant", answer)

        return answer
    except Exception as e:
        print(f"Claude greska: {e}")
        monitoring.error("Claude API greska (get_ai_response)", source="claude", exc=e)
        return "Žao mi je, imao sam problem s odgovorom. Pokušaj ponovno."


# ==================== DNEVNI IZVJESTAJ ====================

# Okidaci koji traze izvjestaj. Drzimo ih kratkima da lako matchaju.
REPORT_TRIGGERS = [
    "gotovi za danas", "gotov za danas", "gotova za danas", "gotovo za danas",
    "gotovi smo za danas", "kraj dana", "gotov sam za danas",
    "dnevni izvještaj", "dnevni izvjestaj",
    "izvještaj za danas", "izvjestaj za danas",
]

# Prefiksi kojima korisnik rucno biljezi rad, npr. "zabilježi obavljena dostava".
_NOTE_RE = re.compile(r'^\s*(zabilje[žz]i|bilje[šs]ka|zapi[šs]i)\b\s*[:,\-]?\s*(.+)',
                      re.IGNORECASE | re.DOTALL)


def is_report_trigger(lower):
    return any(t in lower for t in REPORT_TRIGGERS)


def extract_note(text):
    """Vraca tekst zabiljeske ako poruka pocinje prepoznatim prefiksom, inace None."""
    m = _NOTE_RE.match(text)
    if m:
        return m.group(2).strip()
    return None


def summarize_day(messages):
    """messages: lista (role, text). Vraca uredan AI sazetak ili None ako AI padne."""
    convo = "\n".join(
        f"{'Radnik' if role == 'user' else 'Bot'}: {t}" for role, t in messages
    )
    try:
        resp = _safe_create(client,
            model="claude-haiku-4-5",
            max_tokens=1024,
            system=(
                "Na temelju razgovora radnika s botom napiši kratak, uredan sažetak "
                "što je radnik danas radio, dogovorio ili planirao. Piši na hrvatskom, "
                "u natuknicama koje počinju s '- '. Bez uvoda i zaključka. "
                "Ako iz razgovora nema konkretnog posla, napiši samo '- nema konkretnih zadataka'."
            ),
            messages=[
                {"role": "user", "content": convo},
            ],
            temperature=0.4,
        )
        return resp.content[0].text.strip()
    except Exception as e:
        print(f"Claude sazetak greska: {e}")
        monitoring.warning(f"Claude sazetak (summarize_day) nije uspio: {e}", source="claude")
        return None


def build_daily_report(chat_id):
    cleanup_old_logs()
    rows = get_today_log(chat_id)
    notes = [r["text"] for r in rows if r["kind"] == "note"]
    convo = [(r["kind"], r["text"]) for r in rows if r["kind"] in ("user", "assistant")]

    if not notes and not convo:
        return (
            "📊 Danas još nema zabilježenih aktivnosti.\n\n"
            "Rad možeš zabilježiti porukom, npr:\n"
            "„zabilježi obavljena dostava Zagreb“."
        )

    today_str = get_now().strftime('%d.%m.%Y.')
    lines = [f"📊 DNEVNI IZVJEŠTAJ — {today_str}", ""]

    if notes:
        lines.append(f"📝 Zabilješke ({len(notes)}):")
        for i, n in enumerate(notes, 1):
            lines.append(f"{i}. {n}")
        lines.append("")

    if convo:
        summary = summarize_day(convo)
        if summary:
            lines.append("💬 Sažetak dana:")
            lines.append(summary)
            lines.append("")

    lines.append("Ugodan odmor! 👋")
    return "\n".join(lines).strip()


def send_daily_report(message):
    report = build_daily_report(message.chat.id)
    safe_send(message.chat.id, report)


# ==================== /gdje — GPS lokacija vozila (Mobilisis) ====================

def _coord(x):
    """Koordinata kao string s TOCKOM (bez lokalizacije), 6 decimala."""
    return f"{float(x):.6f}"


def _ignition_on(v):
    """Je li motor upaljen (ignitionState raznih oblika)."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v).strip().lower() in ("1", "true", "on", "yes", "upaljen",
                                      "ignition_on", "ignitionon")


def _maps_url(lat, lon):
    """Google Maps URL za koordinate (klikabilan i u Telegramu i u web chatu)."""
    return f"https://maps.google.com/?q={_coord(lat)},{_coord(lon)}"


def _karta_linija(res):
    """'📍 Prikaži na karti: <url>' iz rezultata mobilisis.lookup (status ok) ili ''.
    Koristi se da odgovor o lokaciji vozila uvijek ponudi kartu."""
    try:
        if not isinstance(res, dict) or res.get("status") != "ok":
            return ""
        pos = res.get("pos") or {}
        lat, lon = pos.get("lat"), pos.get("lon")
        if lat is None or lon is None:
            return ""
        return f"📍 Prikaži na karti: {_maps_url(lat, lon)}"
    except Exception:
        return ""


def _format_gdje(res, query):
    st = res.get("status")
    if st == "empty":
        return "Napiši GB broj ili registraciju, npr:\n/gdje 12   ili   /gdje ZG5267KM"
    if st == "error":
        return f"❌ {res.get('message', 'Greška pri dohvatu lokacije.')}"
    if st == "not_found":
        sug = res.get("suggestions") or []
        txt = f"❓ Ništa nije nađeno za „{query}”."
        if sug:
            txt += "\nJesi li mislio:\n" + "\n".join(f"• {s}" for s in sug)
        return txt
    if st == "no_device":
        return (f"🚛 {res.get('reg')} (GB {res.get('gb') or '?'})\n"
                "⚠️ Ovo vozilo nema GPS uređaj (nije u Mobilisisu).")
    if st == "no_position":
        return (f"🚛 {res.get('reg')} (GB {res.get('gb') or '?'})\n"
                "⚠️ Nema trenutne GPS pozicije za ovo vozilo.")

    # status ok
    pos = res["pos"]
    lat_s, lon_s = _coord(pos["lat"]), _coord(pos["lon"])
    dt = mobilisis.parse_utc(pos.get("dateTime"))
    if dt:
        loc = dt.astimezone(TZ)
        when = f"{loc.day}.{loc.month}.{loc.year} {loc:%H:%M}"
    else:
        when = "?"
    speed = pos.get("speed")
    kretanje = f"vozi {round(speed)} km/h" if (speed and speed > 0.5) else "stoji"
    motor = "upaljen" if _ignition_on(pos.get("ignition")) else "ugašen"
    odo = pos.get("odometer")
    odo_s = str(round(odo)) if isinstance(odo, (int, float)) else "?"
    return (
        f"🚛 {res['reg']} (GB {res.get('gb') or '?'})\n"
        f"📍 Prikaži na karti: {_maps_url(lat_s, lon_s)}\n"
        f"🕐 {when}\n"
        f"⚡ {kretanje}, motor {motor}\n"
        f"🛣 Odometar: {odo_s} km"
    )


def _gdje_worker(chat_id, query):
    try:
        res = mobilisis.lookup(query)
        safe_send(chat_id, _format_gdje(res, query))
    except Exception as e:
        print(f"[gdje] GRESKA: {e}")
        monitoring.error("Greska u /gdje", source="gdje", exc=e)
        safe_send(chat_id, "❌ Greška pri dohvatu lokacije. Pokušaj ponovno.")


def handle_gdje(message):
    parts = message.text.split(maxsplit=1)
    query = parts[1].strip() if len(parts) > 1 else ""
    if not query:
        bot.reply_to(message,
                     "Napiši GB broj ili registraciju, npr:\n"
                     "/gdje 12   ili   /gdje ZG5267KM")
        return
    # Mrezni pozivi (Mobilisis + Excel) -> u thread da ne blokira polling.
    bot.reply_to(message, "🔎 Tražim lokaciju…")
    threading.Thread(target=_gdje_worker, args=(message.chat.id, query),
                     daemon=True).start()


def _tko_worker(chat_id, gb):
    try:
        res = _flota_os_get("/api/flota/zadnji-vozac", params={"gb": gb})
        if res.get("greska"):
            safe_send(chat_id, f"❌ Flota OS: {res['greska']}")
            return
        vozac = res.get("vozac")
        if not vozac:
            safe_send(chat_id, f"ℹ️ Za kamion {gb} nema zabilježenog vozača "
                               "(nema naloga/vožnji u zadnjem razdoblju).")
            return
        datum = res.get("datum") or "?"
        safe_send(chat_id, f"🚚 Kamion {gb}\nZadnji vozač: {vozac}\n(zadnja vožnja: {datum})")
    except Exception as e:
        monitoring.error("Greska u /tko", source="tko", exc=e)
        safe_send(chat_id, f"❌ Greška: {e}")


def handle_tko(message):
    # /tko <GB> — tko je zadnji vozio kamion (iz Flote OS)
    parts = message.text.split(maxsplit=1)
    gb = parts[1].strip() if len(parts) > 1 else ""
    if not gb:
        bot.reply_to(message, "Napiši GB kamiona, npr:\n/tko 363   ili   /tko GB363")
        return
    bot.reply_to(message, "🔎 Pitam Flotu OS…")
    threading.Thread(target=_tko_worker, args=(message.chat.id, gb),
                     daemon=True).start()


# ==================== REGISTAR ROKOVA (bez podsjetnika) ====================
# Evidencija datuma isteka (registracija, tehnički, tahograf, vozačke, ADR…).
# Samo pregled — ništa se ne šalje automatski.

_ROK_KAT = {  # normalizacija čestih kategorija za lijep prikaz
    "registracija": "Registracija", "reg": "Registracija",
    "tehnicki": "Tehnički", "tehnički": "Tehnički", "teh": "Tehnički",
    "tahograf": "Tahograf", "taho": "Tahograf",
    "vozacka": "Vozačka", "vozačka": "Vozačka", "vozac": "Vozačka",
    "adr": "ADR", "lijecnicki": "Liječnički", "liječnički": "Liječnički",
    "osiguranje": "Osiguranje", "sanduk": "Sanduk", "ppa": "PP aparat",
}


def _rok_label(kat):
    return _ROK_KAT.get((kat or "").strip().lower(), (kat or "").strip().capitalize())


def _parse_datum(s):
    """'15.8.2026' / '15.08.2026.' / '2026-08-15' → date, inače None."""
    s = (s or "").strip()
    for fmt in ("%d.%m.%Y", "%d.%m.%Y.", "%Y-%m-%d", "%d.%m.%y", "%d.%m.%y."):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _dat_hr(iso):
    d = _parse_datum(iso)
    return d.strftime("%d.%m.%Y") if d else (iso or "?")


def _rok_dana(dana):
    """(emoji, opis) prema broju dana do isteka."""
    if dana < 0:
        return ("🔴", f"istekao prije {-dana} d")
    if dana == 0:
        return ("🔴", "ističe DANAS")
    if dana <= 30:
        return ("🟠", f"za {dana} d")
    if dana <= 90:
        return ("🟡", f"za {dana} d")
    return ("🟢", f"za {dana} d")


def handle_rok_dodaj(message):
    # /rok_dodaj <kategorija> <subjekt…> <datum> [napomena…]
    args = message.text.split()[1:]
    if len(args) < 3:
        bot.reply_to(
            message,
            "Format:\n/rok_dodaj <kategorija> <subjekt> <datum> [napomena]\n\n"
            "npr:\n"
            "/rok_dodaj registracija GB363 15.08.2026\n"
            "/rok_dodaj vozacka Ivan Horvat 01.09.2026 kat C+E\n\n"
            "Kategorije: registracija, tehnicki, tahograf, vozacka, ADR, "
            "osiguranje, liječnički…")
        return
    kat = args[0]
    # datum = zadnji token koji se parsira kao datum
    datum_idx = None
    for i in range(1, len(args)):
        if _parse_datum(args[i]):
            datum_idx = i
    if not datum_idx or datum_idx < 1:
        bot.reply_to(message, "Ne prepoznajem datum. Upiši npr. 15.08.2026 ili 2026-08-15.")
        return
    d = _parse_datum(args[datum_idx])
    subjekt = " ".join(args[1:datum_idx]).strip()
    if not subjekt:
        bot.reply_to(message, "Fali subjekt (GB kamiona ili ime vozača).")
        return
    napomena = " ".join(args[datum_idx + 1:]).strip() or None
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO rokovi (kategorija, subjekt, datum, napomena, created_ts) "
            "VALUES (?,?,?,?,?)",
            (_rok_label(kat), subjekt, d.isoformat(), napomena, get_now().timestamp()))
        rid = cur.lastrowid
    dana = (d - get_now().date()).days
    _, opis = _rok_dana(dana)
    dod = f" — {napomena}" if napomena else ""
    bot.reply_to(message, f"✅ Rok #{rid} spremljen: {_rok_label(kat)} — {subjekt}{dod}\n"
                          f"📅 {d.strftime('%d.%m.%Y')} ({opis})")


def handle_rokovi(message):
    # /rokovi [filter] — popis rokova (po datumu). Filter po subjektu/kategoriji.
    parts = message.text.split(maxsplit=1)
    filtar = parts[1].strip().lower() if len(parts) > 1 else ""
    with db() as conn:
        redovi = conn.execute("SELECT * FROM rokovi ORDER BY datum").fetchall()
    if filtar:
        redovi = [r for r in redovi
                  if filtar in (r["subjekt"] or "").lower()
                  or filtar in (r["kategorija"] or "").lower()]
    if not redovi:
        bot.reply_to(message, "Nema upisanih rokova.\n"
                              "Dodaj: /rok_dodaj <kategorija> <subjekt> <datum>")
        return
    danas = get_now().date()
    linije = [f"📋 ROKOVI ({len(redovi)})"]
    for r in redovi:
        d = _parse_datum(r["datum"])
        if d:
            emo, opis = _rok_dana((d - danas).days)
            dstr = d.strftime("%d.%m.%Y")
        else:
            emo, opis, dstr = "•", "?", r["datum"]
        red = f"{emo} #{r['id']} {r['kategorija']} — {r['subjekt']} · {dstr} ({opis})"
        if r["napomena"]:
            red += f" — {r['napomena']}"
        linije.append(red)
    linije.append("\nBriši: /rok_obrisi <broj>")
    bot.reply_to(message, "\n".join(linije)[:3900])


def handle_rok_obrisi(message):
    # /rok_obrisi <broj>
    parts = message.text.split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if not arg.isdigit():
        bot.reply_to(message, "Format: /rok_obrisi <broj> (broj vidiš u /rokovi)")
        return
    rid = int(arg)
    with db() as conn:
        r = conn.execute("SELECT * FROM rokovi WHERE id=?", (rid,)).fetchone()
        if not r:
            bot.reply_to(message, f"Nema roka #{rid}.")
            return
        conn.execute("DELETE FROM rokovi WHERE id=?", (rid,))
    bot.reply_to(message, f"🗑️ Obrisan rok #{rid}: {r['kategorija']} — {r['subjekt']}")


# ==================== OSIGURANJA (police iz Flote OS) ====================

def _osiguranje_worker(chat_id, dana):
    try:
        res = _flota_os_get("/api/osiguranje/rokovi", params={"dana": dana})
        if res.get("greska"):
            safe_send(chat_id, f"❌ Flota OS: {res['greska']}")
            return
        # Samo AO (autoodgovornost) — AK (kasko) se ne prikazuje ovdje.
        police = [p for p in (res.get("police") or [])
                  if str(p.get("vrsta") or "").upper() == "AO"]
        if not police:
            safe_send(chat_id, f"✅ Osiguranja (AO): ništa ne ističe u sljedećih {dana} dana.")
            return
        linije = [f"🛡️ OSIGURANJA AO — istječu (≤{dana} d) ili istekla ({len(police)})"]
        for p in police:
            dd = p.get("dana_do")
            emo, opis = _rok_dana(dd if isinstance(dd, int) else 9999)
            gb = p.get("gb")
            osig = p.get("osiguravatelj") or "—"
            red = f"{emo} GB {gb} · {osig} · {_dat_hr(p.get('istek'))} ({opis})"
            linije.append(red)
        linije.append("\n(prag mijenjaš: /osiguranje <dana>)")
        safe_send(chat_id, "\n".join(linije)[:3900])
    except Exception as e:
        monitoring.error("Greska u /osiguranje", source="osiguranje", exc=e)
        safe_send(chat_id, f"❌ Greška: {e}")


def handle_osiguranje(message):
    # /osiguranje [dana] — police koje uskoro ističu ili su istekle (default 90 d)
    parts = message.text.split(maxsplit=1)
    dana = 90
    if len(parts) > 1 and parts[1].strip().isdigit():
        dana = int(parts[1].strip())
    bot.reply_to(message, "🛡️ Provjeravam police osiguranja…")
    threading.Thread(target=_osiguranje_worker, args=(message.chat.id, dana),
                     daemon=True).start()


def _gorivo_tekst():
    """Dohvati anomalije goriva s Flote OS i složi poruku.
    Vrati (tekst, ima_anomalije). ima_anomalije=True samo ako postoje skokovi."""
    res = _flota_os_get("/api/flota/gorivo-anomalije")
    if res.get("greska"):
        return (f"❌ Flota OS: {res['greska']}", False)

    anom = res.get("anomalije") or []
    najveci = res.get("najveci") or []
    fleet_obj = res.get("fleet") or {}
    median = fleet_obj.get("median")
    ukupno = res.get("ukupno_vozila") or 0
    prag = res.get("pragovi") or {}
    svoj = int(prag.get("svoj_pct", 40))
    mj_pov = prag.get("mjeseci_povijest")

    sredina = f"Sredina kamiona: {median} l/100km (medijan) · {ukupno} kamiona"

    def _eur(ekm):
        try:
            return f"{float(ekm):.2f}"
        except (TypeError, ValueError):
            return None

    # Informativno podnožje: najveći potrošači (nisu nužno problem — obično su to
    # teški kamioni koji prirodno troše više).
    def _podnozje():
        if not najveci:
            return ""
        dijelovi = [f"GB {n.get('gb')} ({n.get('l100')})" for n in najveci]
        return ("\nℹ️ Najveći potrošači (nije nužno problem): "
                + ", ".join(dijelovi) + " l/100km")

    poruka = res.get("poruka")
    if poruka:
        return (f"ℹ️ Gorivo: {poruka}.", False)

    if not anom:
        return (f"✅ Gorivo: nema naglih skokova u potrošnji.\n"
                f"{sredina}{_podnozje()}", False)

    baza_opis = (f"vlastiti prosjek (zadnjih {mj_pov} mj)" if mj_pov
                 else "vlastiti prosjek")
    linije = [f"⛽ NAGLI SKOKOVI POTROŠNJE ({len(anom)} od {ukupno} kamiona)",
              sredina,
              f"Kriterij: potrošnja kamiona skočila ≥{svoj}% vs {baza_opis}",
              ""]
    for n in anom[:20]:
        gb = n.get("gb")
        l100 = n.get("l100")
        ekm = _eur(n.get("eur_km"))
        glava = f"🔴 GB {gb} — {l100} l/100km"
        if ekm:
            glava += f" (~{ekm} €/km)"
        linije.append(glava)
        for r in n.get("razlozi") or []:
            linije.append(f"   • {r}")
    if len(anom) > 20:
        linije.append(f"\n…i još {len(anom) - 20}.")
    linije.append(_podnozje())
    return ("\n".join(linije)[:3900], True)


def _gorivo_worker(chat_id):
    try:
        tekst, _ = _gorivo_tekst()
        safe_send(chat_id, tekst)
    except Exception as e:
        monitoring.error("Greska u /gorivo", source="gorivo", exc=e)
        safe_send(chat_id, f"❌ Greška: {e}")


def _gorivo_auto():
    """Tjedni auto-izvještaj vlasnicima (Telegram). Prema zadanom šalje SAMO kad
    ima skokova; GORIVO_ANOM_UVIJEK=1 šalje i „nema skokova" (potvrda da radi)."""
    try:
        tekst, ima = _gorivo_tekst()
        uvijek = os.getenv("GORIVO_ANOM_UVIJEK", "").strip() == "1"
        if not ima and not uvijek:
            return  # nema skokova → tišina (bez tjednog šuma)
        poruka = "📅 TJEDNI IZVJEŠTAJ — GORIVO\n\n" + tekst
        for uid in ALLOWED_USERS:
            safe_send(uid, poruka)
    except Exception as e:
        monitoring.error("Gorivo tjedni izvještaj", source="gorivo", exc=e)


def handle_gorivo(message):
    # /gorivo — kamioni s odstupanjem u potrošnji (curenje/krađa/kvar)
    bot.reply_to(message, "⛽ Provjeravam potrošnju…")
    threading.Thread(target=_gorivo_worker, args=(message.chat.id,),
                     daemon=True).start()


def _dolasci_worker(chat_id):
    try:
        safe_send(chat_id, dolasci.pregled())
    except Exception as e:
        monitoring.error("/dolasci", source="dolasci", exc=e)
        safe_send(chat_id, f"❌ Greška: {e}")


def handle_dolasci(message):
    # /dolasci — status dolazaka: udaljenost svakog kamiona do odredišta (istovar)
    bot.reply_to(message, "📍 Provjeravam dolaske…")
    threading.Thread(target=_dolasci_worker, args=(message.chat.id,),
                     daemon=True).start()


# ==================== WhatsApp admin komande (samo vlasnik) ====================

def _wa_register_worker(chat_id, pin):
    try:
        res = whatsapp.register(pin)
        if res["ok"]:
            safe_send(chat_id, "✅ Broj je REGISTRIRAN na Cloud API.\n"
                               "Možemo dalje na slanje (test predloška).")
        else:
            safe_send(chat_id,
                      "❌ Registracija nije uspjela.\n\n"
                      f"{whatsapp.opisi_gresku(res)}\n\n"
                      f"Sirovi odgovor:\n{res['data']}"[:3800])
    except whatsapp.WhatsAppError as e:
        safe_send(chat_id, f"⚠️ {e}")
    except Exception as e:
        monitoring.error("Greska u /wa_register", source="wa_register", exc=e)
        safe_send(chat_id, f"❌ Greška pri registraciji: {e}")


def handle_wa_register(message):
    parts = message.text.split(maxsplit=1)
    pin = parts[1].strip() if len(parts) > 1 else ""
    if not (pin.isdigit() and len(pin) == 6):
        bot.reply_to(message, "Upiši 6-znamenkasti PIN, npr:\n/wa_register 123456")
        return
    bot.reply_to(message, "⏳ Šaljem registraciju na Metu…")
    threading.Thread(target=_wa_register_worker, args=(message.chat.id, pin),
                     daemon=True).start()


def _wa_test_worker(chat_id, broj):
    try:
        res = whatsapp.send_template(broj, "hello_world", "en_US")
        if res["ok"]:
            safe_send(chat_id, f"✅ Poslano na {broj} (hello_world). Provjeri WhatsApp.")
        else:
            safe_send(chat_id,
                      "❌ Slanje nije uspjelo.\n\n"
                      f"{whatsapp.opisi_gresku(res)}\n\n"
                      f"Sirovi odgovor:\n{res['data']}"[:3800])
    except whatsapp.WhatsAppError as e:
        safe_send(chat_id, f"⚠️ {e}")
    except Exception as e:
        monitoring.error("Greska u /wa_test", source="wa_test", exc=e)
        safe_send(chat_id, f"❌ Greška pri slanju: {e}")


def _wa_broj(s):
    """Normaliziraj broj u međunarodni oblik bez +: 0994396448 -> 385994396448."""
    b = s.strip().replace("+", "").replace(" ", "").replace("-", "").replace("/", "")
    if b.startswith("00"):
        b = b[2:]
    elif b.startswith("0"):
        b = "385" + b[1:]
    return b


def handle_wa_test(message):
    parts = message.text.split(maxsplit=1)
    broj = _wa_broj(parts[1]) if len(parts) > 1 else ""
    if not broj.isdigit():
        bot.reply_to(message, "Upiši broj primatelja, npr:\n"
                              "/wa_test 0994396448   ili   /wa_test 385994396448")
        return
    bot.reply_to(message, "⏳ Šaljem test predložak (hello_world)…")
    threading.Thread(target=_wa_test_worker, args=(message.chat.id, broj),
                     daemon=True).start()


def _wa_token_worker(chat_id):
    try:
        res = whatsapp.debug_token()
        if not res["ok"]:
            safe_send(chat_id,
                      "❌ Ne mogu provjeriti token.\n\n"
                      f"{whatsapp.opisi_gresku(res)}\n\n"
                      f"Sirovi odgovor:\n{res['data']}"[:3800])
            return
        d = (res.get("data") or {}).get("data") or {}
        exp = d.get("expires_at")
        dexp = d.get("data_access_expires_at")

        def _fmt(ts):
            if ts in (0, None):
                return "NIKAD (permanentni ✅)"
            try:
                dt = datetime.fromtimestamp(ts, TZ)
                dana = (dt - datetime.now(TZ)).days
                znak = "⚠️" if dana < 30 else "✅"
                return f"{dt:%d.%m.%Y %H:%M} (za {dana} dana) {znak}"
            except Exception:
                return str(ts)

        scopes = ", ".join(d.get("scopes") or []) or "—"
        poruka = (
            "🔑 WhatsApp token\n"
            f"• Tip: {d.get('type', '?')}\n"
            f"• Valjan sad: {'da ✅' if d.get('is_valid') else 'NE ❌'}\n"
            f"• Istječe: {_fmt(exp)}\n"
            f"• Data-access istječe: {_fmt(dexp)}\n"
            f"• App: {d.get('application') or d.get('app_id') or '?'}\n"
            f"• Dozvole: {scopes}"
        )
        if exp not in (0, None):
            poruka += (
                "\n\n⚠️ Token NIJE permanentan → slanje će pući kad istekne.\n"
                "Riješi: Business Settings → Users → System users → (admin) "
                "Generate token, istek Never, dozvole whatsapp_business_messaging "
                "+ whatsapp_business_management. Pa:\n"
                "fly secrets set WHATSAPP_TOKEN=<token> -a bravel-agent")
        safe_send(chat_id, poruka)
    except whatsapp.WhatsAppError as e:
        safe_send(chat_id, f"⚠️ {e}")
    except Exception as e:
        monitoring.error("Greska u /wa_token", source="wa_token", exc=e)
        safe_send(chat_id, f"❌ Greška pri provjeri tokena: {e}")


def handle_wa_token(message):
    bot.reply_to(message, "⏳ Pitam Metu za status tokena…")
    threading.Thread(target=_wa_token_worker, args=(message.chat.id,),
                     daemon=True).start()


def handle_wa_ovlasteni(message):
    # /wa_ovlasteni [broj] — dijagnostika: koliko je brojeva u WHATSAPP_ALLOWED
    # i (opcionalno) je li konkretan broj ovlašten + ime iz WHATSAPP_DRIVERS.
    parts = message.text.split(maxsplit=1)
    broj = parts[1].strip() if len(parts) > 1 else None
    try:
        allowed = whatsapp_racuni.allowed_set()
        drivers = whatsapp_racuni._drivers_map()
        linije = [f"👥 WHATSAPP_ALLOWED: {len(allowed)} brojeva",
                  f"🚚 WHATSAPP_DRIVERS: {len(drivers)} mapiranih imena"]
        if broj:
            n = whatsapp_racuni._norm_broj(broj)
            ime = drivers.get(n, (None, None))[0]
            linije.append(f"\nProvjera: {broj} → {n}")
            linije.append(f"• ovlašten (ALLOWED): {'DA ✅' if n in allowed else 'NE ❌'}")
            linije.append(f"• ime (DRIVERS): {ime or '—'}")
        else:
            linije.append("\nProvjeri konkretan broj: /wa_ovlasteni 0994396448")
        if not allowed:
            linije.append("\n⚠️ ALLOWED je PRAZAN — secret WHATSAPP_ALLOWED nije "
                          "postavljen (ili je krivo ime tajne / app nije restartan).")
        bot.reply_to(message, "\n".join(linije))
    except Exception as e:
        monitoring.error("Greska /wa_ovlasteni", source="wa_ovlasteni", exc=e)
        bot.reply_to(message, f"❌ Greška: {e}")


def _wa_predlozak_worker(chat_id, broj, naziv, varovi):
    try:
        comps = None
        if varovi:
            comps = [{"type": "body",
                      "parameters": [{"type": "text", "text": v} for v in varovi]}]
        res = whatsapp.send_template(broj, naziv, "hr", components=comps)
        if res["ok"]:
            safe_send(chat_id, f"✅ Predložak „{naziv}” poslan na {broj}. Provjeri WhatsApp.")
        else:
            safe_send(chat_id,
                      "❌ Slanje predloška nije uspjelo.\n\n"
                      f"{whatsapp.opisi_gresku(res)}\n\n"
                      f"Sirovi odgovor:\n{res['data']}"[:3800])
    except whatsapp.WhatsAppError as e:
        safe_send(chat_id, f"⚠️ {e}")
    except Exception as e:
        monitoring.error("Greska u /wa_predlozak", source="wa_predlozak", exc=e)
        safe_send(chat_id, f"❌ Greška pri slanju predloška: {e}")


def handle_wa_predlozak(message):
    # /wa_predlozak <broj> <naziv> [var1 | var2 | ...]  (varijable odvojene s |)
    parts = message.text.split(maxsplit=3)
    if len(parts) < 3:
        bot.reply_to(message,
                     "Format:\n/wa_predlozak <broj> <naziv> [var1 | var2 | ...]\n"
                     "npr: /wa_predlozak 0994396448 podsjetnik_racun Ivan | ovaj tjedan\n\n"
                     "(šalje ODOBRENI predložak, jezik hr; varijable {{1}},{{2}}… "
                     "odvoji znakom „|”)")
        return
    broj = _wa_broj(parts[1])
    naziv = parts[2].strip()
    varovi = []
    if len(parts) > 3 and parts[3].strip():
        varovi = [v.strip() for v in parts[3].split("|")]
    if not broj.isdigit():
        bot.reply_to(message, "Neispravan broj. Npr: /wa_predlozak 0994396448 "
                              "podsjetnik_racun Ivan | ovaj tjedan")
        return
    bot.reply_to(message, "⏳ Šaljem predložak…")
    threading.Thread(target=_wa_predlozak_worker,
                     args=(message.chat.id, broj, naziv, varovi), daemon=True).start()


_WA_STATUS_EMOJI = {
    "APPROVED": "✅", "PENDING": "🟡", "IN_APPEAL": "🟡",
    "PENDING_DELETION": "🟡", "REJECTED": "🔴", "DISABLED": "🔴",
    "PAUSED": "⏸️", "LIMIT_EXCEEDED": "⚠️",
}


_WA_NASI = {"potvrda_racuna", "podsjetnik_racun", "podsjetnik_voznje",
            "poruka_dispecera", "podsjetnik_opci", "potvrda_vozila",
            "prikolica_odlazak", "provjera_prikolice", "prikolica_izlaz",
            "prikolica_izlaz_nova", "prikolica_koordinator"}


def _wa_predlosci_jedna_waba(waba_id, naziv_wabe):
    """Vrati (linije, odobreni_nasi) za jednu WABA-u."""
    res = whatsapp.list_templates(waba_id)
    glava = f"🏢 {naziv_wabe} ({waba_id})"
    if not res["ok"]:
        return [f"{glava}\n  ❌ {whatsapp.opisi_gresku(res)}"], 0
    stavke = res["data"].get("data") or []
    if not stavke:
        return [f"{glava}\n  — nema predložaka"], 0
    stavke.sort(key=lambda t: (t.get("name") not in _WA_NASI, t.get("name") or ""))
    linije = [f"{glava} — {len(stavke)} predložaka:"]
    for t in stavke:
        naziv = t.get("name", "?")
        st = (t.get("status") or "?").upper()
        emo = _WA_STATUS_EMOJI.get(st, "⚪")
        zvj = "⭐ " if naziv in _WA_NASI else ""
        linije.append(f"  {emo} {zvj}{naziv} — {st} ({t.get('language','')})")
    odobreni = sum(1 for t in stavke if (t.get("status") or "").upper() == "APPROVED"
                   and t.get("name") in _WA_NASI)
    return linije, odobreni


def _wa_predlosci_worker(chat_id, waba_arg=None):
    try:
        if waba_arg:
            wabas = [{"id": waba_arg, "name": "(zadano)"}]
        else:
            wres = whatsapp.list_wabas()
            wabas = wres.get("wabas") or []
            if not wabas:
                # fallback: bar konfigurirani WABA
                wabas = [{"id": whatsapp._waba_id(), "name": "(konfigurirani)"}]
        linije, ukupno_odobreni = ["📋 WhatsApp predlošci po WABA-i:"], 0
        for w in wabas:
            dio, odo = _wa_predlosci_jedna_waba(w.get("id"), w.get("name") or "?")
            linije += [""] + dio
            ukupno_odobreni += odo
        linije.append(f"\n⭐ = naši · Odobrenih naših ukupno: "
                      f"{ukupno_odobreni}/{len(_WA_NASI)}")
        linije.append("Za slanje predložak mora biti na ISTOJ WABA-i kao broj "
                      f"(WHATSAPP_WABA_ID = {whatsapp._waba_id()}).")
        safe_send(chat_id, "\n".join(linije)[:3900])
    except whatsapp.WhatsAppError as e:
        safe_send(chat_id, f"⚠️ {e}")
    except Exception as e:
        monitoring.error("Greska u /wa_predlosci", source="wa_predlosci", exc=e)
        safe_send(chat_id, f"❌ Greška pri dohvaćanju predložaka: {e}")


# Definicije 4 predloška (UTILITY, hr) — za kreiranje preko Graph API-ja.
# example.body_text = jedan primjer po varijabli (redom {{1}}, {{2}}…).
_WA_PREDLOSCI_DEF = [
    {"name": "potvrda_racuna", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "Bok {{1}}, zaprimili smo tvoj dokument ({{2}}) broj {{3}} "
                 "na iznos {{4}} €. Hvala!",
         "example": {"body_text": [["Ivan", "račun", "123/1/1", "85,40"]]}},
        {"type": "FOOTER", "text": "Bravel d.o.o."}]},
    {"name": "podsjetnik_racun", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "Bok {{1}}, podsjetnik: još nismo primili račune/primke za {{2}}. "
                 "Molimo te da ih fotografiraš i pošalješ na ovaj broj čim budeš u "
                 "mogućnosti. Hvala!",
         "example": {"body_text": [["Ivan", "ovaj tjedan"]]}},
        {"type": "FOOTER", "text": "Bravel d.o.o."}]},
    {"name": "podsjetnik_voznje", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "Bok {{1}}, podsjetnik za vožnju: {{2}}, polazak {{3}}. "
                 "Ako nešto ne odgovara, javi nam na ovaj broj.",
         "example": {"body_text": [["Ivan", "Zagreb - Split", "sutra u 06:00"]]}},
        {"type": "FOOTER", "text": "Bravel d.o.o."}]},
    {"name": "poruka_dispecera", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "Bok {{1}}, nova poruka od dispečera:\n{{2}}\n"
                 "Za pitanja odgovori na ovaj broj.",
         "example": {"body_text": [["Ivan", "Molim te nazovi ured kad staneš."]]}},
        {"type": "FOOTER", "text": "Bravel d.o.o."}]},
    # engleska verzija (09.12.2026.) — whatsapp_dostava njome ponavlja poruke kad je
    # 24 h prozor zatvoren, a primatelj piše engleski; dok nije odobrena ide hr
    {"name": "poruka_dispecera", "category": "UTILITY", "language": "en", "components": [
        {"type": "BODY",
         "text": "Hi {{1}}, new message from dispatch:\n{{2}}\n"
                 "For questions reply to this number.",
         "example": {"body_text": [["John", "Please call the office when you stop."]]}},
        {"type": "FOOTER", "text": "Bravel d.o.o."}]},
    {"name": "podsjetnik_opci", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "🔔 Podsjetnik koji si postavio:\n{{1}}\nHvala i ugodan dan!",
         "example": {"body_text": [["natoči gorivo prije polaska"]]}},
        {"type": "FOOTER", "text": "Bravel d.o.o."}]},
    {"name": "potvrda_vozila", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "Bok {{1}}, upalio se kamion {{2}}. Voziš li ga danas? "
                 "Ako ne, napiši „ne” ili upiši broj kamiona koji voziš.",
         "example": {"body_text": [["Ivan", "GB363"]]}},
        {"type": "BUTTONS", "buttons": [
            {"type": "QUICK_REPLY", "text": "Da, vozim"},
            {"type": "QUICK_REPLY", "text": "Ne vozim"}]}]},
    # Odlazak s baze → koju prikolicu vuče (whatsapp_odlazak.py, Veljko 28.11.2026. #458).
    {"name": "prikolica_odlazak", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "Bok {{1}}, kamion {{2}} je krenuo s lokacije {{3}}. Koje priključno "
                 "vozilo vučeš? Upiši garažni broj prikolice (npr. 81).",
         "example": {"body_text": [["Ivan", "GB363", "Radiona Bravel"]]}},
        {"type": "BUTTONS", "buttons": [
            {"type": "QUICK_REPLY", "text": "Bez prikolice"}]}]},
    # Izlazak s parkinga/radione → provjera prikolice gumbima (whatsapp_odlazak.py, Toni 08.12.2026.).
    {"name": "prikolica_izlaz", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "Bok {{1}}, kamion {{2}} je krenuo s lokacije {{3}}. Je li prikolica {{4}} prikopčana "
                 "na tvoj kamion?",
         "example": {"body_text": [["Ivan", "GB363", "Radiona", "GB81"]]}},
        {"type": "BUTTONS", "buttons": [
            {"type": "QUICK_REPLY", "text": "Da"},
            {"type": "QUICK_REPLY", "text": "Druga prikolica"},
            {"type": "QUICK_REPLY", "text": "Bez prikolice"}]}]},
    {"name": "prikolica_izlaz", "category": "UTILITY", "language": "en", "components": [
        {"type": "BODY",
         "text": "Hi {{1}}, truck {{2}} has left {{3}}. Is trailer {{4}} coupled to your truck?",
         "example": {"body_text": [["Ivan", "GB363", "Radiona", "GB81"]]}},
        {"type": "BUTTONS", "buttons": [
            {"type": "QUICK_REPLY", "text": "Yes"},
            {"type": "QUICK_REPLY", "text": "Other trailer"},
            {"type": "QUICK_REPLY", "text": "No trailer"}]}]},
    {"name": "prikolica_izlaz_nova", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "Bok {{1}}, kamion {{2}} je krenuo s lokacije {{3}}. Jesi prikopčao prikolicu?",
         "example": {"body_text": [["Ivan", "GB363", "Radiona"]]}},
        {"type": "BUTTONS", "buttons": [
            {"type": "QUICK_REPLY", "text": "Da"},
            {"type": "QUICK_REPLY", "text": "Bez prikolice"}]}]},
    {"name": "prikolica_izlaz_nova", "category": "UTILITY", "language": "en", "components": [
        {"type": "BODY",
         "text": "Hi {{1}}, truck {{2}} has left {{3}}. Did you couple a trailer?",
         "example": {"body_text": [["Ivan", "GB363", "Radiona"]]}},
        {"type": "BUTTONS", "buttons": [
            {"type": "QUICK_REPLY", "text": "Yes"},
            {"type": "QUICK_REPLY", "text": "No trailer"}]}]},
    {"name": "prikolica_koordinator", "category": "UTILITY", "language": "en", "components": [
        {"type": "BODY",
         "text": "Trailer check: truck {{1}} left {{2}}, driver {{3}}. Trailer in the system: {{4}}. "
                 "Driver's answer: {{5}}. Please check and fix it in Radni nalozi, Prikapčanje: {{6}} "
                 "Thank you.",
         "example": {"body_text": [["GB363", "Radiona", "Ivan Horvat", "GB81",
                                    "different trailer", "https://bravel-radni-nalozi.fly.dev/prikapcanje"]]}},
        {"type": "FOOTER", "text": "Bravel d.o.o."}]},
    # Stajanje > 10 min izvan baze → provjeri spoj prikolice (whatsapp_stajanje.py, Veljko #459).
    {"name": "provjera_prikolice", "category": "UTILITY", "language": "hr", "components": [
        {"type": "BODY",
         "text": "Bok {{1}}, kamion {{2}} stoji više od {{3}} minuta. Prije nastavka vožnje "
                 "OBAVEZNO provjeri je li prikolica / poluprikolica ispravno zakopčana. Sretan put!",
         "example": {"body_text": [["Ivan", "GB363", "10"]]}},
        {"type": "FOOTER", "text": "Bravel d.o.o."}]},
]


def _wa_kreiraj_worker(chat_id, waba_arg=None):
    waba = waba_arg or whatsapp._waba_id()
    linije = [f"🛠️ Kreiram predloške na WABA {waba}:"]
    for d in _WA_PREDLOSCI_DEF:
        try:
            res = whatsapp.create_template(d["name"], d["category"], d["language"],
                                           d["components"], waba_id=waba)
        except whatsapp.WhatsAppError as e:
            linije.append(f"⚠️ {d['name']}: {e}")
            continue
        except Exception as e:
            linije.append(f"❌ {d['name']}: {e}")
            continue
        if res["ok"]:
            st = (res["data"].get("status") or "PENDING")
            linije.append(f"✅ {d['name']} — {st}")
        else:
            err = (res.get("data") or {}).get("error", {}) if isinstance(res.get("data"), dict) else {}
            sub = err.get("error_subcode") if isinstance(err, dict) else None
            if sub == 2388024:   # ime već postoji na WABA-i → nije greška
                linije.append(f"ℹ️ {d['name']} — već postoji")
            else:
                linije.append(f"❌ {d['name']}: {whatsapp.opisi_gresku(res)}")
    linije.append("\nProvjeri s /wa_predlosci — bit će PENDING dok Meta ne odobri.")
    safe_send(chat_id, "\n".join(linije)[:3900])


def handle_wa_kreiraj_predloske(message):
    # /wa_kreiraj_predloske [WABA_ID]  — default WHATSAPP_WABA_ID (Bravel doo)
    parts = message.text.split(maxsplit=1)
    waba_arg = parts[1].strip() if len(parts) > 1 else None
    bot.reply_to(message, "⏳ Kreiram predloške na Meti…")
    threading.Thread(target=_wa_kreiraj_worker, args=(message.chat.id, waba_arg),
                     daemon=True).start()


def handle_wa_predlosci(message):
    # /wa_predlosci [WABA_ID]  — bez argumenta lista sve WABA-e tokena
    parts = message.text.split(maxsplit=1)
    waba_arg = parts[1].strip() if len(parts) > 1 else None
    bot.reply_to(message, "⏳ Pitam Metu za predloške po WABA-ama…")
    threading.Thread(target=_wa_predlosci_worker, args=(message.chat.id, waba_arg),
                     daemon=True).start()


def _wa_podsjetnici_worker(chat_id):
    try:
        # Rucno okidanje radi i kad je automatika iskljucena (force=True).
        sazetak = whatsapp_podsjetnici.posalji_tjedne(force=True)
        safe_send(chat_id, sazetak)
    except Exception as e:
        monitoring.error("Greska u /wa_podsjetnici", source="wa_podsjetnici", exc=e)
        safe_send(chat_id, f"❌ Greška pri slanju podsjetnika: {e}")


def handle_wa_podsjetnici(message):
    bot.reply_to(message, "⏳ Šaljem tjedne podsjetnike vozačima…")
    threading.Thread(target=_wa_podsjetnici_worker, args=(message.chat.id,),
                     daemon=True).start()


def _benzinske_worker(chat_id, arg):
    """Ručna komanda /benzinske:
      /benzinske            -> osvježi sve i prikaži sažetak
      /benzinske stanje     -> zadnje zabilježene cijene iz baze (bez dohvata)
      /benzinske probe URL  -> dijagnostika jednog izvora (dostupnost + uzorak)."""
    try:
        arg = (arg or "").strip()
        if arg.startswith("postaje_debug"):
            term = arg[len("postaje_debug"):].strip()
            safe_send(chat_id, benzinske.debug_postaje(term))
            return
        if arg.startswith("postaje"):
            safe_send(chat_id, benzinske.osvjezi_postaje())
            return
        if arg.startswith("probe_postaje"):
            url = arg[len("probe_postaje"):].strip()
            if not url:
                safe_send(chat_id, "Format: /benzinske probe_postaje <URL pretraživača postaja>")
                return
            r = benzinske.probe_postaje(url)
            if r.get("greska"):
                safe_send(chat_id, f"🔎 probe_postaje {url}\n❌ {r['greska']}")
                return
            parovi_txt = "; ".join(f"{la},{lo}" for la, lo in r.get("prvih_parova", []))
            safe_send(chat_id,
                      f"🔎 probe_postaje {url}\n"
                      f"HTTP {r['status']}, {r['duljina']} znakova\n"
                      f"HR lat brojeva: {r['broj_lat']} · PAROVA (lat,lon): {r.get('broj_parova', 0)}\n"
                      f"prvih parova: {parovi_txt}\n"
                      f"data-izvori: {', '.join(r['izvori']) or '—'}\n\n"
                      f"uzorak:\n{r['uzorak_oko_koord']}"[:3800])
            return
        if arg.startswith("probe"):
            url = arg[len("probe"):].strip()
            if not url:
                safe_send(chat_id, "Format: /benzinske probe <URL>")
                return
            r = benzinske.probe(url)
            if r.get("greska"):
                safe_send(chat_id, f"🔎 probe {url}\n❌ {r['greska']}")
                return
            cijene = ", ".join(f"{g}={c}" for g, c in r["nadjene_cijene"].items()) or "—"
            safe_send(chat_id,
                      f"🔎 probe {url}\n"
                      f"HTTP {r['status']}, {r['duljina']} znakova\n"
                      f"nađene cijene: {cijene}\n\n"
                      f"uzorak:\n{r['uzorak']}"[:3800])
            return
        if arg.startswith("stanje"):
            podaci = benzinske.trenutno()
            linije = []
            for l in podaci:
                if l["goriva"]:
                    dijelovi = ", ".join(
                        f"{g['gorivo']}={g['cijena']:.3f}"
                        + (f" ({'▲' if g['smjer']=='gore' else '▼'}{abs(g['promjena']):.3f})"
                           if g.get("promjena") else "")
                        for g in l["goriva"])
                    linije.append(f"• {l['naziv']}: {dijelovi}")
                else:
                    tip = " (kartica)" if l["tip"] == "kartica" else ""
                    linije.append(f"• {l['naziv']}{tip}: nema zabilježenih cijena")
            safe_send(chat_id, "⛽ Zadnje zabilježene cijene:\n" + "\n".join(linije))
            return
        # default: osvježi sve
        sazetak, _ = benzinske.osvjezi_sve()
        safe_send(chat_id, sazetak[:3900])
    except Exception as e:
        monitoring.error("Greška u /benzinske", source="benzinske", exc=e)
        safe_send(chat_id, f"❌ Greška: {e}")


def _zdravlje_worker(chat_id):
    try:
        rez = provjeri_zdravlje()
        linije = ["🩺 Zdravlje sustava (žive provjere):", ""]
        for naziv, ok, poruka in rez:
            linije.append(f"{'✅' if ok else '❌'} {naziv} — {poruka}")
        linije.append("")
        linije.append("✅ Bot (proces) — živ (vidiš ovu poruku).")
        linije.append("ℹ️ Ovisnosti se automatski provjeravaju u pozadini svakih "
                      f"{HEALTH_INTERVAL // 60} min; pad se javlja na monitor bot.")
        safe_send(chat_id, "\n".join(linije))
    except Exception as e:
        safe_send(chat_id, f"❌ Provjera zdravlja pala: {e}")


def handle_zdravlje(message):
    bot.reply_to(message, "🩺 Provjeravam ovisnosti (Mobilisis, Flota OS)…")
    threading.Thread(target=_zdravlje_worker, args=(message.chat.id,),
                     daemon=True).start()


def handle_benzinske(message):
    parts = message.text.split(maxsplit=1)
    arg = parts[1] if len(parts) > 1 else ""
    if arg.strip().startswith("probe"):
        bot.reply_to(message, "🔎 Provjeravam izvor…")
    elif arg.strip().startswith("stanje"):
        bot.reply_to(message, "⛽ Dohvaćam zadnje cijene…")
    else:
        bot.reply_to(message, "⏳ Osvježavam cijene goriva…")
    threading.Thread(target=_benzinske_worker, args=(message.chat.id, arg),
                     daemon=True).start()


def _wa_send_worker(chat_id, broj, tekst):
    try:
        res = whatsapp.send_text(broj, tekst)
        if res["ok"]:
            safe_send(chat_id, f"✅ Poslano na {broj}. Provjeri WhatsApp.")
        else:
            safe_send(chat_id,
                      "❌ Slanje nije uspjelo.\n\n"
                      f"{whatsapp.opisi_gresku(res)}\n\n"
                      f"Sirovi odgovor:\n{res['data']}"[:3800])
    except whatsapp.WhatsAppError as e:
        safe_send(chat_id, f"⚠️ {e}")
    except Exception as e:
        monitoring.error("Greska u /wa_send", source="wa_send", exc=e)
        safe_send(chat_id, f"❌ Greška pri slanju: {e}")


def handle_wa_send(message):
    # /wa_send <broj> <tekst poruke>
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        bot.reply_to(message, "Format:\n/wa_send <broj> <poruka>\n"
                              "npr: /wa_send 0994396448 Pozdrav iz bota 🚛\n\n"
                              "(obična poruka; radi samo unutar 24 h otkako je "
                              "korisnik zadnji pisao poslovnom broju)")
        return
    broj = _wa_broj(parts[1])
    tekst = parts[2].strip()
    if not broj.isdigit():
        bot.reply_to(message, "Neispravan broj. Npr: /wa_send 0994396448 Pozdrav")
        return
    bot.reply_to(message, "⏳ Šaljem poruku…")
    threading.Thread(target=_wa_send_worker, args=(message.chat.id, broj, tekst),
                     daemon=True).start()


# Dolazna WhatsApp poruka (iz web_api webhooka).
#  - ovlašteni zaposlenik (WHATSAPP_ALLOWED) -> obrada računa/primki na WhatsApp
#  - ostali -> od 14.12.2026. NIŠTA na Telegram (osim ako WA_TELEGRAM_PROSLIJEDI=1)
#  Prije svega: tekst o kvaru/izmjeni aplikacije od Tonijevih ljudi preuzme mozak
#  (whatsapp_mozak.py; bez MOZAK_WA_KLJUC isključeno). Ne dira vozača usred slanja računa.
def wa_dolazna_poruka(frm, ime, msg):
    # Cjenik kupca (privitak s opisom „cjenik <kupac>") → Flota OS; vidi whatsapp_cjenik.py
    try:
        if whatsapp_cjenik.obradi(frm, ime, msg):
            return
    except Exception as e:
        monitoring.error("WhatsApp → cjenik nije uspio", source="main", exc=e)
    # Odgovor na provjeru prikolice pri izlasku (whatsapp_odlazak) — za SVAKI broj kojem smo
    # poslali upit: vozači se od 08.12.2026. traže u Flotinom imeniku, pa ne moraju biti u
    # WHATSAPP_ALLOWED. Upit hvata samo poruke nalik odgovoru (gumb, GB, „bez prikolice”).
    try:
        if not whatsapp_racuni.zauzet(frm) and whatsapp_odlazak.obradi_odgovor(frm, ime, msg):
            return
    except Exception as e:
        monitoring.error("WhatsApp → provjera prikolice nije uspjela", source="main", exc=e)
    try:
        if not whatsapp_racuni.zauzet(frm) and whatsapp_mozak.ponudi(frm, ime, msg):
            return
    except Exception as e:
        monitoring.error("WhatsApp → mozak nije uspio", source="main", exc=e)
    try:
        if whatsapp_racuni.is_allowed(frm):
            # Ako čeka otvoreni upit o paljenju (a vozač nije usred slanja računa),
            # najprije obradi taj odgovor (Da/Ne/drugi kamion).
            # (Upit „koju prikolicu vučeš” obrađen je gore, za sve brojeve.)
            if not whatsapp_racuni.zauzet(frm) and \
                    whatsapp_paljenje.obradi_odgovor(frm, ime, msg):
                return
            whatsapp_racuni.handle(frm, ime, msg)   # samo slanje računa/primki (bez izbornika)
            return
    except Exception as e:
        monitoring.error("WhatsApp dispatch nije uspio", source="main", exc=e)
    # Prosljeđivanje ostalih dolaznih poruka Toniju na Telegram je UGAŠENO (Toni 14.12.2026.:
    # „kaj me ovo maltretira"). Poruke se i dalje obrađuju gore (mozak, prikolice, računi);
    # ponovno uključenje: env WA_TELEGRAM_PROSLIJEDI=1. Ne-tekst ([unsupported], reakcije,
    # stickeri…) se nikad ne šalje.
    if os.environ.get("WA_TELEGRAM_PROSLIJEDI", "0").strip().lower() not in ("1", "true", "da", "on"):
        return
    tip = msg.get("type")
    if tip != "text":
        return
    tekst = ((msg.get("text") or {}).get("body") or "").strip()
    if not tekst:
        return
    poruka = (f"📱 WhatsApp poruka\n"
              f"od: {ime}" + (f" ({frm})" if ime != frm else "") + "\n\n"
              f"{tekst}")
    for uid in ALLOWED_USERS:
        safe_send(uid, poruka)


# Neisporučene WhatsApp poruke više NE idu na Telegram (Toni 09.12.2026.: „neću više te poruke
# na telegram … ti bi to sve trebal riješiti"). 131047 sustav sam ponovi predloškom
# (whatsapp_dostava), a neriješeno čita moj-mozak jutarnji pregled (/api/whatsapp/neisporuceno).


# ==================== HANDLERS ====================

@bot.message_handler(commands=['start', 'lista', 'list', 'podsjetnici', 'podsjetnik',
                               'reset', 'izvjestaj', 'backup_sada', 'gdje',
                               'wa_register', 'wa_test', 'wa_send', 'wa_token',
                               'wa_podsjetnici', 'wa_predlosci',
                               'wa_kreiraj_predloske', 'wa_predlozak', 'wa_ovlasteni',
                               'benzinske', 'podrska', 'zdravlje', 'tko', 'gorivo',
                               'rokovi', 'rok_dodaj', 'rok_obrisi', 'osiguranje',
                               'dolasci'])
def command_handler(message):
    if message.chat.id not in ALLOWED_USERS:
        return

    cmd = message.text.lower().strip()

    if cmd.startswith('/tko'):
        handle_tko(message)
        return

    if cmd.startswith('/gorivo'):
        handle_gorivo(message)
        return

    if cmd.startswith('/dolasci'):
        handle_dolasci(message)
        return

    if cmd.startswith('/rok_dodaj'):
        handle_rok_dodaj(message)
        return

    if cmd.startswith('/rok_obrisi'):
        handle_rok_obrisi(message)
        return

    if cmd.startswith('/rokovi'):
        handle_rokovi(message)
        return

    if cmd.startswith('/osiguranje'):
        handle_osiguranje(message)
        return

    if cmd.startswith('/gdje'):
        handle_gdje(message)
        return

    if cmd.startswith('/zdravlje'):
        handle_zdravlje(message)
        return

    if cmd.startswith('/benzinske'):
        handle_benzinske(message)
        return

    if cmd.startswith('/podrska'):
        handle_podrska(message)
        return

    if cmd.startswith('/wa_kreiraj_predloske'):
        handle_wa_kreiraj_predloske(message)
        return

    if cmd.startswith('/wa_predlozak'):
        handle_wa_predlozak(message)
        return

    if cmd.startswith('/wa_predlosci'):
        handle_wa_predlosci(message)
        return

    if cmd.startswith('/wa_podsjetnici'):
        handle_wa_podsjetnici(message)
        return

    if cmd.startswith('/wa_ovlasteni'):
        handle_wa_ovlasteni(message)
        return

    if cmd.startswith('/wa_token'):
        handle_wa_token(message)
        return

    if cmd.startswith('/wa_send'):
        handle_wa_send(message)
        return

    if cmd.startswith('/wa_register'):
        handle_wa_register(message)
        return

    if cmd.startswith('/wa_test'):
        handle_wa_test(message)
        return

    if cmd.startswith('/backup_sada'):
        # Admin test: okini backup odmah (u threadu — ne blokira polling).
        bot.reply_to(message, "⏳ Pokrećem backup baze na SharePoint…")

        def _run_backup_now(chat_id):
            ok, name = backup.run_backup()
            if ok:
                safe_send(chat_id, f"✅ Backup gotov: {name}")
            else:
                safe_send(chat_id, "❌ Backup NIJE uspio — provjeri log / monitor.")

        threading.Thread(target=_run_backup_now, args=(message.chat.id,),
                         daemon=True).start()
        return

    if cmd.startswith('/start'):
        bot.reply_to(
            message,
            "✅ Bot je aktivan!\n\n"
            "Podsjetnik postaviš običnom porukom, npr:\n"
            "• u 14:30 idem na trening\n"
            "• sutra u 10 nazovi klijenta\n"
            "• 15.8. u 9 registracija kamiona\n"
            "• svaki dan u 7:30 provjeri kamione\n"
            "• svaka 2 dana u 8 zalij cvijeće\n"
            "• svaki 2. tjedan pon u 8 sastanak\n"
            "• svaki mjesec 15. u 9 plati leasing\n"
            "• zadnji dan u mjesecu u 20 izvještaj\n\n"
            "Kad podsjetnik stigne, gumbima ga možeš odgoditi "
            "(+15 min, +1 h, +3 h, sutra) ili označiti gotovim.\n\n"
            "Bilježenje rada i izvještaj:\n"
            "• zabilježi obavljena dostava Zagreb – zabilježi što si napravio\n"
            "• „gotovi za danas“ ili /izvjestaj – dnevni izvještaj\n\n"
            "Računi i primke:\n"
            "• pošalji fotografiju računa ili primke – automatski prepoznam "
            "vrstu, izvučem podatke i, nakon tvoje potvrde, upišem ih u Excel "
            "na SharePointu (računi → Racuni_terena, primke → Primke_terena)\n"
            "• višestranična primka: pošalji sve fotke (album ili jednu po "
            "jednu) pa klikni „Obradi dokument” ili napiši /gotovo\n\n"
            "Naredbe:\n"
            "/lista – pregled podsjetnika (brisanje gumbom)\n"
            "/izvjestaj – dnevni izvještaj\n"
            "/reset – obriši povijest AI razgovora\n"
            "/vozac_dodaj <id> <GB> <ime> – dodaj/uredi vozača (admin)\n"
            "/vozac_lista – popis vozača (admin)\n"
            "/backup_sada – ručni backup baze na SharePoint (admin)\n"
            "/gdje <GB ili registracija> – GPS lokacija vozila (Mobilisis)\n"
            "/gorivo – nagli skokovi u potrošnji goriva\n"
            "/rokovi – registar rokova (registracija, tehnički, tahograf…)\n"
            "/rok_dodaj <kategorija> <subjekt> <datum> – dodaj rok\n"
            "/rok_obrisi <broj> – obriši rok\n"
            "/osiguranje [dana] – police koje uskoro ističu (Flota OS)\n"
            "/zdravlje – provjera Mobilisis/Flota OS veza (admin)\n\n"
            "Sve ostalo što napišeš ide AI asistentu."
        )
        return

    if cmd.startswith('/izvjestaj'):
        send_daily_report(message)
        return

    if cmd.startswith('/reset'):
        with history_lock:
            history.pop(message.chat.id, None)
        bot.reply_to(message, "🧹 Povijest razgovora obrisana.")
        return

    if cmd.startswith(('/lista', '/list', '/podsjetnici', '/podsjetnik')):
        show_reminders(message)
        return


# VAZNO: content_types=['text'] — inace bi ovaj "catch-all" handler mogao
# progutati i fotke/dokumente (ovisno o verziji telebota) pa bi photo handler
# u racuni.py nikad ne bio pozvan (telebot izvrsi PRVI handler koji matcha).
@bot.message_handler(func=lambda m: True, content_types=['text'])
def handle(message):
    if message.chat.id not in ALLOWED_USERS:
        return

    # Sigurnosni pojas: ako ipak stigne ne-tekst, ne diraj message.text (None).
    if message.content_type != 'text' or not (message.text or '').strip():
        return

    text = message.text.strip()
    lower = text.lower()

    # 0. Racuni: pending stanja (npr. cekamo GB ili ispravak) i /vozac_*
    #    komande. Ako racuni "pojede" poruku, ne idemo dalje.
    if racuni.handle_text(message):
        return

    # 1. Dnevni izvjestaj ("gotovi za danas" i sl.) - provjeri prvo da ne
    # bude protumaceno kao podsjetnik ili AI poruka.
    if is_report_trigger(lower):
        send_daily_report(message)
        return

    # 2. Rucna zabiljeska rada ("zabilježi ...")
    note = extract_note(text)
    if note is not None:
        if note:
            log_note(message.chat.id, note)
            bot.reply_to(message, f"📝 Zabilježeno: {note}")
        else:
            bot.reply_to(message, "Napiši što da zabilježim, npr:\nzabilježi obavljena dostava Zagreb")
        return

    # 3. Kljucne rijeci za pregled podsjetnika
    list_keywords = ["lista", "podsjetnici", "moji podsjetnici",
                     "pokaži podsjetnike", "pregled podsjetnika"]
    if any(k == lower or k in lower for k in list_keywords) and len(lower) < 30:
        show_reminders(message)
        return

    # 4. Pokusaj prepoznati kao podsjetnik
    result, rtype, desc = parse_time(text)
    if result is not None:
        if rtype == "once":
            add_reminder(message.chat.id, desc, result)
            bot.reply_to(
                message,
                f"✅ Podsjetnik postavljen za {result.strftime('%d.%m.%Y. %H:%M')}\n📝 {desc}"
            )
        elif rtype == "daily":
            add_recurring(message.chat.id, desc, "daily",
                          result["hour"], result["minute"],
                          interval=result["interval"])
            n = result["interval"]
            when = (f"Svaki dan u {result['hour']:02d}:{result['minute']:02d}" if n == 1
                    else f"Svaka {n} dana u {result['hour']:02d}:{result['minute']:02d}")
            bot.reply_to(message, f"✅ Ponavljajući podsjetnik postavljen ({when})\n📝 {desc}")
        elif rtype == "weekly":
            add_recurring(message.chat.id, desc, "weekly",
                          result["hour"], result["minute"],
                          weekday=result["weekday"], interval=result["interval"])
            n = result["interval"]
            day = DAY_NAMES_INSTR[result["weekday"]]
            when = (f"svakim {day} u {result['hour']:02d}:{result['minute']:02d}" if n == 1
                    else f"svaki {n}. tjedan {day} u {result['hour']:02d}:{result['minute']:02d}")
            bot.reply_to(message, f"✅ Ponavljajući podsjetnik postavljen ({when})\n📝 {desc}")
        else:  # monthly
            add_recurring(message.chat.id, desc, "monthly",
                          result["hour"], result["minute"],
                          monthday=result["monthday"])
            hhmm = f"{result['hour']:02d}:{result['minute']:02d}"
            when = ("zadnji dan u mjesecu" if result["monthday"] >= 32
                    else f"svaki mjesec {result['monthday']}.")
            bot.reply_to(message, f"✅ Ponavljajući podsjetnik postavljen ({when} u {hhmm})\n📝 {desc}")
        return

    # 5. Sve ostalo -> AI razgovor
    response = get_ai_response(message.chat.id, text)
    bot.reply_to(message, response)


# ==================== START ====================

if __name__ == "__main__":
    print("🚀 Bot se pokreće...")
    monitoring.install("bravel-agent")  # hvatanje neuhvacenih iznimki -> monitoring bot
    monitoring.start_heartbeat(interval=60)  # 'puls' svakih 60 s -> monitor prati je li bot ziv
    init_db()
    # Modul za racune: injektiraj ovisnosti, kreiraj tablicu vozaca,
    # registriraj photo/document/callback handlere.
    racuni.setup(bot=bot, client=client, db=db,
                 allowed_users=ALLOWED_USERS, tz=TZ, log_note=log_note)
    racuni.init_db()
    racuni.register(bot)

    # WhatsApp izbornik (upravljačka ploča za radnike): ubrizgaj Mobilisis lookup
    # (za „Gdje je vozilo”) i obavijest vlasnicima na Telegram (za „Prijava kvara”,
    # „Evidencija sati”). Kreira tablice wa_sati / wa_podsjetnici.
    def _wa_obavijesti_vlasnike(text):
        for uid in ALLOWED_USERS:
            safe_send(uid, text)

    def _wa_gdje_lookup(query):
        return _format_gdje(mobilisis.lookup(query), query)

    whatsapp_meni.setup(gdje_lookup=_wa_gdje_lookup,
                        obavijesti=_wa_obavijesti_vlasnike)

    # Potvrda vozača na paljenje kamiona: injektiraj bazu + Flota OS helpere.
    # Sve je iza prekidača WHATSAPP_IGNITION_ON (default OFF) — bez njega samo miruje.
    # Nadogradnja #469 (prikolica pri paljenju, jedan vozač/jedna prikolica) je iza
    # dodatnog prekidača WHATSAPP_PALJENJE_PRIKOLICA_ON (default OFF).
    whatsapp_paljenje.konfiguriraj(db, _flota_os_get, flota_zapisi_potvrdu,
                                   _flota_os_post, _javi_dispeceru)

    # Odlazak s baze (Pevex, Apital, Brezani, Radiona) → vozač upiše prikolicu, ide u
    # dnevnik prikapčanja Radnih naloga. Iza prekidača WHATSAPP_ODLAZAK_ON (default OFF).
    whatsapp_odlazak.konfiguriraj(db, _flota_os_get, _flota_os_post,
                                  whatsapp_paljenje._telefon_za_ime)
    # Stajanje > 10 min izvan baze → vozaču uputa da provjeri spoj prikolice.
    # Iza prekidača WHATSAPP_STAJANJE_ON (default OFF).
    whatsapp_stajanje.konfiguriraj(db, _flota_os_get, whatsapp_paljenje._telefon_za_ime)

    # Obavijest kad kamion stigne na istovar (Flota OS ture + GPS) → chat Podrška.
    # Iza prekidača DOLASCI_ON (default OFF) — bez njega samo miruje. Obavijesti se
    # trajno spremaju; propuštene (nitko nije spojen) šalju se na sljedeće otvaranje.
    dolasci.konfiguriraj(db, _flota_os_get)

    # Ispis registriranih handlera (redoslijed = prioritet matchanja u telebotu).
    def _dump_handlers():
        parts = []
        for h in getattr(bot, "message_handlers", []):
            fn = h.get("function")
            name = getattr(fn, "__name__", str(fn))
            filt = h.get("filters", {}) or {}
            parts.append(f"msg:{name}(content_types={filt.get('content_types')},"
                         f"commands={filt.get('commands')})")
        for h in getattr(bot, "callback_query_handlers", []):
            fn = h.get("function")
            parts.append(f"cb:{getattr(fn, '__name__', str(fn))}")
        return " | ".join(parts)

    print(f"[startup] registrirani handleri: {_dump_handlers()}", flush=True)
    monitoring.info(f"Registrirani handleri: {_dump_handlers()}", source="startup")

    # Dnevni backup baze na SharePoint (03:00 Europe/Zagreb, best-effort).
    backup.setup(DB_FILE, TZ)
    backup.start()

    # Registar benzinskih + tablica povijesti cijena (ista baza).
    benzinske.setup(DB_FILE)
    # Zagrij keš lokacija postaja (OSM/Overpass) u pozadini — /api/benzinske
    # ih onda vraća bez čekanja; best-effort, ne blokira start.
    threading.Thread(target=lambda: _benzinske_warm(), daemon=True).start()
    threading.Thread(target=_benzinske_cijene_osvjezi, daemon=True).start()

    # Lagani HTTP server (aiohttp) u zasebnom threadu — GET /api/pozicije
    # (pozicije vozila iz Mobilisisa) + /zdrav. Ne blokira polling.
    podrska.set_on_zatvoreno(_podrska_zatvori)
    # Kad se netko spoji na Podršku, pošalji mu propuštene dolaske kamiona (backlog).
    podrska.set_on_open(dolasci.posalji_backlog)
    web_api.start(on_incoming=wa_dolazna_poruka, on_support=_podrska_ai_odgovori)

    bot.delete_webhook(drop_pending_updates=True)
    threading.Thread(target=check_reminders, daemon=True).start()
    print("✅ Bot pokrenut, slušam poruke")
    monitoring.info("Bot pokrenut i sluša poruke.", source="startup")
    bot.infinity_polling(allowed_updates=["message", "callback_query"])
