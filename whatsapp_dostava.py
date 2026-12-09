# ============================================================
#  WHATSAPP DOSTAVA — praćenje statusa poslanih poruka (Meta webhook „statuses")
#
#  Meta na slanje odgovori 200 + id poruke čim PRIMI zahtjev, a stvarnu
#  isporuku javi KASNIJE webhookom (sent → delivered → read, ili failed s
#  kodom greške). Dosad se taj dio webhooka ignorirao, pa je Flota OS
#  pokazivala „POSLAN" i kad vozač poruku nikad nije dobio (WhatsApp prijava
#  #304, Marko 17.11.2026.: „nitko od ovih vozača nije dobio nalog").
#
#  Od 09.12.2026. (Toni: „ti bi to sve trebal riješiti"):
#  * SVAKA poslana poruka se bilježi u SQLite (/data/wa_dostava.db) — i iz
#    drugih procesa (npr. ručno slanje preko ssh), jer bilježi whatsapp._post.
#  * Kad Meta vrati 131047 (prošlo > 24 h od zadnje poruke primatelja) za
#    slobodan tekst / gumbe / sliku, sustav SAM odmah ponovno pošalje isti
#    sadržaj kroz odobreni predložak `poruka_dispecera` (jezik primatelja,
#    rezerva hr). Jednom po poruci (bez duplikata), predložak se nikad ne ponavlja.
#  * Telegram obavijest za neisporuke je UGAŠENA. Neriješene neisporuke
#    (i nakon predloška, ili druge greške) čita moj-mozak jutarnji pregled
#    preko GET /api/whatsapp/neisporuceno (web_api).
#  Brojevi se u logove nikad ne zapisuju cijeli (samo maska).
# ============================================================

import os
import re
import sqlite3
import threading
import time

_DB = "/data/wa_dostava.db" if os.path.isdir("/data") else "wa_dostava.db"
_TRAJANJE_S = 7 * 86400   # zapisi starije od 7 dana se brišu
_MAX_PARAM = 900          # parametar predloška (Meta: tijelo ≤ 1024 znaka ukupno)
_MAX_DIJELOVA = 4         # dugi tekst → najviše 4 predloška

PREDLOZAK = "poruka_dispecera"   # {{1}} ime, {{2}} poruka — odobren hr (en dodan 09.12.2026.)
KOD_24H = 131047

_lock = threading.Lock()
_inicijalizirano = None

# Najčešći kodovi neuspjele isporuke → objašnjenje na hrvatskom
_KODOVI = {
    131026: "poruka se ne može isporučiti — broj nema WhatsApp, krivo je upisan ili vozač ima staru verziju WhatsAppa",
    131049: "Meta ju je zadržala (ograničenje poruka po primatelju — predložak se tretira kao marketinški)",
    131050: "primatelj je isključio poslovne/marketinške poruke",
    131042: "problem s plaćanjem na WhatsApp Business računu (Meta Business → Plaćanja)",
    131047: "prošlo je više od 24 h od zadnje poruke primatelja (treba predložak)",
    131051: "nepodržana vrsta poruke",
    131053: "privitak se ne može poslati",
    131000: "nepoznata greška na Meti",
    130472: "Meta eksperiment — broj je u testnoj skupini, poruka nije isporučena",
    132000: "broj parametara predloška ne odgovara",
    132001: "predložak ne postoji ili nije odobren",
    132015: "predložak je pauziran (loša kvaliteta)",
    132016: "predložak je isključen",
    368: "broj je privremeno blokiran zbog kršenja pravila",
}

_RED_STATUSA = ["poslan", "sent", "delivered", "read"]


# ==================== BAZA ====================

def _db():
    global _inicijalizirano
    c = sqlite3.connect(_DB, timeout=15)
    c.row_factory = sqlite3.Row
    if _inicijalizirano != _DB:
        c.execute("""
            CREATE TABLE IF NOT EXISTS wa_poruka (
                id          TEXT PRIMARY KEY,   -- wamid Mete
                broj        TEXT,               -- primatelj (385…), samo u bazi, nikad u logu
                maska       TEXT,
                opis        TEXT,               -- „nalog vozaču X", „tekst", „predložak Y"…
                vrsta       TEXT,               -- text | interactive | image | template
                tekst       TEXT,               -- sadržaj za ponovno slanje predloškom (NULL za predložak)
                jezik       TEXT,               -- hr | en (ako je poznat)
                ts          REAL,
                status      TEXT,               -- poslan | sent | delivered | read | failed
                greska      TEXT,
                kod         INTEGER,
                ponovljeno  INTEGER DEFAULT 0,  -- 1 = već ponovljeno predloškom (bez duplikata)
                zamjena_id  TEXT,               -- id prve poruke-predloška koja ju je zamijenila
                izvorni_id  TEXT                -- za predložak: koju je poruku zamijenio
            )""")
        c.execute("CREATE INDEX IF NOT EXISTS wa_poruka_ts ON wa_poruka(ts)")
        c.execute("""
            CREATE TABLE IF NOT EXISTS wa_kontakt (
                broj TEXT PRIMARY KEY, ime TEXT, ts REAL)""")
        c.commit()
        _inicijalizirano = _DB
    return c


def _izvrsi(sql, args=()):
    with _lock:
        c = _db()
        try:
            cur = c.execute(sql, args)
            c.commit()
            return cur.rowcount
        finally:
            c.close()


def _jedan(sql, args=()):
    with _lock:
        c = _db()
        try:
            r = c.execute(sql, args).fetchone()
            return dict(r) if r else None
        finally:
            c.close()


def _svi(sql, args=()):
    with _lock:
        c = _db()
        try:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()


# ==================== POMOĆNO ====================

def maska(broj):
    b = str(broj or "")
    return b[:5] + "…" + b[-3:] if len(b) > 8 else b


def id_iz_odgovora(res):
    """Id poruke iz odgovora whatsapp.send_* ({ok,status,data}) ili None."""
    try:
        return (res.get("data") or {}).get("messages", [{}])[0].get("id")
    except Exception:
        return None


def opis_greske(err):
    """Jedna greška iz statuses[].errors → čitljiv tekst."""
    if not isinstance(err, dict):
        return "nepoznata greška"
    kod = err.get("code")
    try:
        kod_i = int(kod)
    except (TypeError, ValueError):
        kod_i = None
    tekst = _KODOVI.get(kod_i) or err.get("title") or err.get("message") or "nepoznata greška"
    detalji = (err.get("error_data") or {}).get("details") if isinstance(err.get("error_data"), dict) else None
    out = f"{tekst} (kod {kod})" if kod is not None else tekst
    if detalji and detalji not in out:
        out += f" — {detalji}"
    return out


def _sadrzaj(payload):
    """Iz Graph payloada poruke → (vrsta, tekst za ponovno slanje ili None, opis)."""
    vrsta = str(payload.get("type") or "")
    if vrsta == "text":
        return vrsta, str((payload.get("text") or {}).get("body") or ""), "poruka"
    if vrsta == "interactive":
        inter = payload.get("interactive") or {}
        tijelo = str((inter.get("body") or {}).get("text") or "")
        akcija = inter.get("action") or {}
        opcije = [((b.get("reply") or {}).get("title") or "") for b in akcija.get("buttons") or []]
        for s in akcija.get("sections") or []:
            opcije += [r.get("title") or "" for r in s.get("rows") or []]
        opcije = [o for o in opcije if o]
        if opcije:
            tijelo += " Odgovori: " + " / ".join(opcije)
        return vrsta, tijelo, "poruka s izborom"
    if vrsta == "image":
        sl = payload.get("image") or {}
        tekst = " ".join(x for x in [str(sl.get("caption") or ""), str(sl.get("link") or "")] if x)
        return vrsta, tekst, "slika"
    if vrsta == "template":
        ime = str((payload.get("template") or {}).get("name") or "")
        return vrsta, None, f"predložak {ime}".strip()
    return vrsta or "?", None, "poruka"


# ==================== BILJEŽENJE SLANJA ====================

def zabiljezi_slanje(payload, data):
    """Poziva whatsapp._post nakon USPJEŠNOG predavanja poruke Meti. Zapamti id → primatelj,
    vrsta i sadržaj (da se kasniji „failed" može povezati i, ako treba, ponoviti predloškom)."""
    try:
        mid = (data or {}).get("messages", [{}])[0].get("id")
    except Exception:
        mid = None
    if not mid or not isinstance(payload, dict):
        return None
    broj = str(payload.get("to") or "")
    vrsta, tekst, opis = _sadrzaj(payload)
    sad = time.time()
    _izvrsi("INSERT OR IGNORE INTO wa_poruka (id, broj, maska, opis, vrsta, tekst, ts, status) "
            "VALUES (?,?,?,?,?,?,?,?)", (str(mid), broj, maska(broj), opis, vrsta, tekst, sad, "poslan"))
    _izvrsi("DELETE FROM wa_poruka WHERE ts < ?", (sad - _TRAJANJE_S,))
    return str(mid)


def zapamti(msg_id, opis, broj=None, jezik=None):
    """Pozivatelj (npr. nalog vozaču) da poruci čitljiv opis i (opcionalno) jezik primatelja."""
    if not msg_id:
        return
    mid = str(msg_id)
    if _jedan("SELECT id FROM wa_poruka WHERE id=?", (mid,)) is None:
        _izvrsi("INSERT OR IGNORE INTO wa_poruka (id, broj, maska, opis, vrsta, ts, status) "
                "VALUES (?,?,?,?,?,?,?)", (mid, str(broj or ""), maska(broj), "", "?", time.time(), "poslan"))
    _izvrsi("UPDATE wa_poruka SET opis=?, jezik=COALESCE(?, jezik) WHERE id=?",
            (str(opis or "")[:200], jezik, mid))


def zapamti_kontakt(broj, ime):
    """Ime s WhatsApp profila kad nam netko piše — za „Bok <ime>" u predlošku."""
    if broj and ime and str(ime) != str(broj):
        _izvrsi("INSERT INTO wa_kontakt (broj, ime, ts) VALUES (?,?,?) "
                "ON CONFLICT(broj) DO UPDATE SET ime=excluded.ime, ts=excluded.ts",
                (str(broj), str(ime)[:80], time.time()))


def stanje(msg_id):
    return _jedan("SELECT * FROM wa_poruka WHERE id=?", (str(msg_id),))


# ==================== STATUSI (webhook) ====================

def obradi_statuse(value):
    """Iz jednog `value` bloka Meta webhooka obradi `statuses`.
    Ažurira zapise i vrati popis NEUSPJELIH isporuka:
    [{"id", "opis", "maska", "greska", "kod"}]. Ostali statusi samo se zapišu."""
    neuspjele = []
    if not isinstance(value, dict):
        return neuspjele
    for s in value.get("statuses", []) or []:
        if not isinstance(s, dict):
            continue
        mid = str(s.get("id") or "")
        st = str(s.get("status") or "")
        z = stanje(mid) if mid else None
        if z is not None and st in ("sent", "delivered", "read", "failed"):
            staro = z["status"] or "poslan"
            # ne vraćaj status unatrag (read pa zakašnjeli delivered); failed uvijek pobjeđuje
            if st == "failed" or staro not in _RED_STATUSA or (
                    st in _RED_STATUSA and _RED_STATUSA.index(st) >= _RED_STATUSA.index(staro)):
                _izvrsi("UPDATE wa_poruka SET status=? WHERE id=?", (st, mid))
        if st != "failed":
            if z is not None and st in ("delivered", "read"):
                print(f"[dostava] {z['opis']} ({z['maska']}): {st}", flush=True)
            continue
        errs = s.get("errors") or [{}]
        greska = "; ".join(opis_greske(e) for e in errs)
        try:
            kod = int((errs[0] or {}).get("code"))
        except (TypeError, ValueError, AttributeError):
            kod = None
        opis = (z or {}).get("opis") or "poruka"
        msk = (z or {}).get("maska") or maska(s.get("recipient_id"))
        print(f"[dostava] NEUSPJELO {opis} ({msk}): {greska}", flush=True)
        if z is not None:
            _izvrsi("UPDATE wa_poruka SET greska=?, kod=? WHERE id=?", (greska, kod, mid))
        else:
            # poruka koju nismo zabilježili (stari proces) — zapiši da se vidi u pregledu
            _izvrsi("INSERT OR IGNORE INTO wa_poruka (id, broj, maska, opis, vrsta, ts, status, greska, kod) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (mid, str(s.get("recipient_id") or ""), msk, opis, "?", time.time(), "failed", greska, kod))
        neuspjele.append({"id": mid, "opis": opis, "maska": msk, "greska": greska, "kod": kod})
    return neuspjele


# ==================== PONOVNO SLANJE PREDLOŠKOM ====================

_HR_ZNAKOVI = re.compile(r"[čćžšđČĆŽŠĐ]")
_HR_RIJECI = {"je", "i", "da", "se", "na", "za", "ti", "si", "nije", "molim", "hvala", "bok", "riješeno",
              "poruka", "nalog", "vozač", "kamion", "javi", "sutra", "danas"}
_EN_RIJECI = {"the", "you", "your", "please", "is", "and", "to", "of", "thanks", "thank", "hi", "hello",
              "fixed", "order", "driver", "truck", "today", "tomorrow", "with", "for"}


def jezik_teksta(tekst):
    """Gruba procjena jezika teksta (hr/en) — tekst je već pisan na jeziku primatelja."""
    t = str(tekst or "")
    if _HR_ZNAKOVI.search(t):
        return "hr"
    rijeci = re.findall(r"[a-zA-Z]+", t.lower())
    en = sum(1 for r in rijeci if r in _EN_RIJECI)
    hr = sum(1 for r in rijeci if r in _HR_RIJECI)
    return "en" if en > hr else "hr"


def _jezik_za(z):
    if z.get("jezik") in ("hr", "en"):
        return z["jezik"]
    # vozač iz praćenja odlaska ima zapisan jezik (Flota OS)
    try:
        import whatsapp_odlazak
        with whatsapp_odlazak._db() as c:
            r = c.execute("SELECT jezik FROM odlazak_upit WHERE broj=?", (z["broj"],)).fetchone()
        if r and r[0] in ("hr", "en"):
            return r[0]
    except Exception:
        pass
    return jezik_teksta(z.get("tekst"))


def _ime_za(broj, jezik):
    try:
        import whatsapp_racuni
        dime = (whatsapp_racuni._drivers_map().get(whatsapp_racuni._norm_broj(broj)) or (None,))[0]
        if dime:
            return dime.split()[0]
    except Exception:
        pass
    k = _jedan("SELECT ime FROM wa_kontakt WHERE broj=?", (str(broj),))
    if k and k.get("ime"):
        return k["ime"].split()[0][:40]
    return "colleague" if jezik == "en" else "kolega"


def _dijelovi(tekst):
    """Parametar predloška: bez novih redova/tabova/>4 razmaka, ≤ _MAX_PARAM znakova po dijelu."""
    t = " ".join(str(tekst or "").split())
    if not t:
        return []
    dijelovi = []
    while t and len(dijelovi) < _MAX_DIJELOVA:
        if len(t) <= _MAX_PARAM:
            dijelovi.append(t)
            break
        rez = t.rfind(" ", 0, _MAX_PARAM - 4)
        rez = rez if rez > _MAX_PARAM // 2 else _MAX_PARAM - 4
        dijelovi.append(t[:rez].rstrip() + " (…)")
        t = t[rez:].strip()
    return dijelovi


def ponovi_predloskom(mid, posalji=None):
    """Poruka `mid` je pala na 131047 → pošalji isti sadržaj predloškom `poruka_dispecera`.
    Vrati {"ok", "id"?, "greska"?, "preskoceno"?}. Jednom po poruci (atomski zahtjev)."""
    z = stanje(mid)
    if not z or z.get("vrsta") == "template" or not (z.get("tekst") or "").strip() or not z.get("broj"):
        return {"ok": False, "preskoceno": "nema sadržaja za ponoviti"}
    # atomski „zauzmi" — drugi webhook za isti id (Meta zna ponoviti) ne šalje opet
    if _izvrsi("UPDATE wa_poruka SET ponovljeno=1 WHERE id=? AND COALESCE(ponovljeno,0)=0", (mid,)) != 1:
        return {"ok": False, "preskoceno": "već ponovljeno"}
    if posalji is None:
        import whatsapp
        posalji = whatsapp.send_template
    jezik = _jezik_za(z)
    ime = _ime_za(z["broj"], jezik)
    dijelovi = _dijelovi(z["tekst"])
    prvi_id, greska = None, None
    for dio in dijelovi:
        komp = [{"type": "body", "parameters": [{"type": "text", "text": ime}, {"type": "text", "text": dio}]}]
        res = posalji(z["broj"], PREDLOZAK, jezik, components=komp)
        if not res.get("ok") and jezik != "hr":
            # en predložak još nije odobren → hrvatski (odobren)
            jezik = "hr"
            komp[0]["parameters"][0]["text"] = _ime_za(z["broj"], "hr")
            res = posalji(z["broj"], PREDLOZAK, "hr", components=komp)
        if not res.get("ok"):
            try:
                import whatsapp
                greska = whatsapp.opisi_gresku(res)
            except Exception:
                greska = str(res.get("data"))[:200]
            break
        nid = id_iz_odgovora(res)
        if nid:
            _izvrsi("UPDATE wa_poruka SET izvorni_id=?, opis=? WHERE id=?",
                    (mid, f"{z['opis']} (ponovljeno predloškom)", nid))
            prvi_id = prvi_id or nid
    if prvi_id and not greska:
        _izvrsi("UPDATE wa_poruka SET zamjena_id=? WHERE id=?", (prvi_id, mid))
        print(f"[dostava] {z['opis']} ({z['maska']}): 24 h prozor zatvoren → ponovljeno predloškom "
              f"{PREDLOZAK} ({jezik}, {len(dijelovi)} dio/a)", flush=True)
        return {"ok": True, "id": prvi_id}
    if prvi_id:
        _izvrsi("UPDATE wa_poruka SET zamjena_id=? WHERE id=?", (prvi_id, mid))
    _izvrsi("UPDATE wa_poruka SET greska=? WHERE id=?",
            (f"{z.get('greska') or ''}; predložak nije uspio: {greska or 'prazno'}".strip("; "), mid))
    print(f"[dostava] {z['opis']} ({z['maska']}): ponavljanje predloškom NIJE uspjelo: {greska}", flush=True)
    return {"ok": False, "greska": greska}


def rijesi_neuspjele(neuspjele, posalji=None):
    """Za svaku neuspjelu isporuku s kodom 131047 pokušaj predložak. Ostale samo ostaju zapisane
    (vidi neisporuceno()). Telegram se NE šalje (Toni 09.12.2026.)."""
    rez = []
    for n in neuspjele or []:
        if n.get("kod") == KOD_24H:
            try:
                rez.append(ponovi_predloskom(n["id"], posalji))
            except Exception as e:
                print(f"[dostava] ponavljanje predloškom pukla iznimka: {type(e).__name__}: {e}", flush=True)
                rez.append({"ok": False, "greska": str(e)})
    return rez


# ==================== STVARNO STANJE / PREGLED ====================

def stvarno_stanje(msg_id):
    """Stanje poruke uzimajući u obzir zamjenu predloškom:
    {"stanje": "isporuceno"|"poslano"|"nije_isporuceno"|"nepoznato", "detalj"}.
    „poslano" = Meta primila, isporuka još nije potvrđena."""
    z = stanje(msg_id)
    if not z:
        return {"stanje": "nepoznato", "detalj": ""}
    if z.get("zamjena_id"):
        zam = stanje(z["zamjena_id"]) or {}
        if zam.get("status") != "failed":
            s = stvarno_stanje(z["zamjena_id"])
            s["detalj"] = ("ponovljeno predloškom (24 h prozor) — " + s["detalj"]).rstrip(" —")
            return s
        return {"stanje": "nije_isporuceno", "detalj": zam.get("greska") or z.get("greska") or ""}
    st = z.get("status")
    if st == "failed":
        if z.get("kod") == KOD_24H and z.get("ponovljeno") and "predložak nije" not in (z.get("greska") or ""):
            return {"stanje": "poslano", "detalj": "ponavlja se predloškom"}
        return {"stanje": "nije_isporuceno", "detalj": z.get("greska") or ""}
    if st in ("delivered", "read"):
        return {"stanje": "isporuceno", "detalj": "pročitano" if st == "read" else "isporučeno"}
    return {"stanje": "poslano", "detalj": ""}


def neisporuceno(sati=24):
    """Neriješene neisporuke u zadnjih `sati` sati (za jutarnji pregled u mozgu).
    Poruka koju je predložak uspješno zamijenio NIJE na popisu; ako je i predložak pao,
    javlja se jednom (red predloška)."""
    od = time.time() - float(sati) * 3600
    out = []
    for z in _svi("SELECT * FROM wa_poruka WHERE status='failed' AND ts >= ? ORDER BY ts", (od,)):
        if z.get("zamjena_id"):
            continue            # zamijenjeno predloškom: ili je stiglo, ili se javlja red predloška
        if z.get("kod") == KOD_24H and z.get("ponovljeno") and "predložak nije" not in (z.get("greska") or ""):
            continue            # ponavljanje u tijeku
        out.append({"ts": z["ts"], "opis": z.get("opis") or "poruka", "maska": z.get("maska") or "",
                    "greska": z.get("greska") or "", "kod": z.get("kod"),
                    "ponovljeno": bool(z.get("izvorni_id"))})
    return out
