"""DEMO instanca Radnih naloga za prodaju (Toni 07.12.2026.; prodaju Govinda i Viktor).

Uključuje se SAMO env varijablom DEMO=1 (fly app radni-nalozi-demo). Živi portal je ne koristi.

- `blokiraj_vanjske_veze()`: demo NIKOME ništa ne šalje — httpx, urllib, smtplib i web push
  bacaju grešku umjesto da odu van (WhatsApp, Flota OS, Apross, mail, push, geokodiranje).
- `napuni(db)`: izmišljena radiona „Demo Servis d.o.o." — korisnici, ~40 vozila, nalozi,
  servisi, dijelovi, narudžbe, primke, dnevnik prikapčanja, testovi kočnica… za zadnja ~3 mjeseca.
  NIŠTA Bravelovo (ni imena, ni tablice, ni dobavljači). Datumi su relativni prema danas.
- `resetiraj()`: obriše demo bazu i napuni je ispočetka (skripta: python -m app.demo reset).
- `brendiraj(tekst)`: zamjena naziva u HTML-u/odgovorima koje backend sam složi.
- Demo prijave (lozinke) su u app/demo_prijave.json — javne, samo za demo.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import secrets
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

log = logging.getLogger("demo")

PRIJAVE_DATOTEKA = Path(__file__).resolve().parent / "demo_prijave.json"
FIRMA = "Demo Servis d.o.o."
# Izmišljena lokacija radione (industrijska zona istočno od Zagreba) — za kartu i GPS krug.
RADIONA_LAT, RADIONA_LON = 45.8030, 16.0960
VULKANIZER = "demo.vulkanizer"   # demo korisnik za ekran Gume (radnik s modulom /gume)
GUME_GB = "101"                  # kamion koji u demu uvijek stoji pred radionom i ima gumu za zamjenu

# --- Zamjene naziva (isto kao u frontend/vite.config.js → demoBrend) ------------------
ZAMJENE: list[tuple[str, str]] = [
    ("Bravel d.o.o. · Zagrebačka 146, 10340 Vrbovec", "Demo Servis d.o.o. · Industrijska 12, 10000 Zagreb"),
    ("Zagrebačka 146, 10340 Vrbovec", "Industrijska 12, 10000 Zagreb"),
    ("bravel@bravel.hr", "info@demo-servis.hr"),
    ("Bravel d.o.o.", FIRMA),
    ("Radnim nalozima Bravela", "Radnim nalozima"),
    ("Bravel Radnih naloga", "Radnih naloga"),
    ("Bravel Radni Nalozi", "Radni nalozi"),
    ("Bravel Nalozi", "Radni nalozi"),
    ("BRAVEL LOGS", "DEMO LOGISTIKA"),
    ("Bravel Logs", "Demo Logistika"),
    ("BRAVEL · ", ""),
    ("<title>Bravel</title>", "<title>Radni nalozi</title>"),
    ("BRAVEL", "DEMO SERVIS"),
    ("Bad Soden", "Područna radiona"),
    ("Bravela", "radione"),
    ("Bravel ", ""),
    ("Bravel", "Demo Servis"),
    ("bravel-agent", "poruke"),
    ("bravel_", "rn_"),          # ključevi u localStorage mehaničarske stranice
    ("bravel", "radiona"),
]
# Demo ne smije otkrivati šumarski transport (Toni 08.12.2026.) — općeniti transport/logistika.
# Isti popis je u frontend/demo/zamjene.mjs (ZAMJENE_SUME). „šum"/„šumi" (buka) se NE dira.
ZAMJENE_SUME: list[tuple[str, str]] = [
    ("Brzi posmaci jastuka štica", "Brze spojke nadogradnje"),
    ("JASTUCI I ŠTICE", "STRANICE I CERADE"),
    ("jastuka štica", "stranica"),
    ("ŠTICE", "STRANICE"), ("Štice", "Stranice"), ("štice", "stranice"), ("štica", "stranica"), ("ŠTIC", "STRANIC"),
    ("tegljač/dizalica/šlepa/prikolica", "tegljač/kamion/poluprikolica/prikolica"),
    ("tractor unit/crane truck/semi-trailer/trailer", "tractor unit/truck/semi-trailer/trailer"),
    ("TEGLJAČ / DIZALICA", "TEGLJAČ / KAMION"),
    ("dizalice za trupce", "nadogradnje"),
    ("DIJELOVI DIZALICE", "DIJELOVI NADOGRADNJE"),
    ("Škare za dizalice", "Hidraulične škare"),
    ("Dizaličar", "Kamion"), ("dizaličar", "kamion"), ("dizalicar", "kamion"),
    ("DIZALICA", "KAMION"), ("DIZALICE", "NADOGRADNJE"), ("DIZALIC", "NADOGRADNJ"),
    ("Dizalica", "Nadogradnja"), ("Dizalice", "Nadogradnje"), ("dizalica", "nadogradnja"),
    ("dizalice", "nadogradnje"), ("dizalicu", "nadogradnju"), ("dizalici", "nadogradnji"), ("dizalic", "nadogradnj"),
    ("CRANE TRUCK", "TRUCK"), ("crane truck", "truck"), ("Crane", "Body"), ("crane", "body"),
    ("trupaca", "tereta"), ("trupce", "teret"), ("trupci", "teret"), ("trupac", "teret"), ("Trupci", "Teret"),
    ("drvne industrije", "industrije"), ("drvna industrija", "industrija"), ("drvnu industriju", "industriju"),
    ("pilane", "skladišta"), ("pilana", "skladište"), ("pilanu", "skladište"), ("pilani", "skladištu"),
    ("šumarski", "terenski"), ("šumski", "terenski"), ("šumske", "terenske"), ("šumskih", "terenskih"),
    ("šuma", "teren"), ("šume", "terena"), ("šumu", "teren"),
    ("LOGLIFT", "HIAB"), ("Loglift", "Hiab"), ("EPSILON", "HIAB"), ("Epsilon", "Hiab"), ("JONSERED", "HIAB"),
    ("timber", "cargo"), ("Timber", "Cargo"),
]
ZAMJENE = ZAMJENE + ZAMJENE_SUME

# Naši interni sustavi (Toni 09.12.2026.): Apross → ERP, Mobilisis → GPS. Samo oblici s velikim
# slovom — mala slova su ključevi JSON-a (apross_broj…) i ne smiju se mijenjati.
# Isto kao frontend/demo/zamjene.mjs → ZAMJENE_INTERNO(_RE).
ZAMJENE_INTERNO: list[tuple[str, str]] = [
    (" (Zagreb Data)", ""), ("Zagreb Data", "ERP"), ("fleet2", "GPS portal"),
]
_RUB, _KRAJ = r"(?<![\w$])", r"(?![\w$])"
ZAMJENE_INTERNO_RE: list[tuple[re.Pattern, object]] = [
    (re.compile(_RUB + r"(?:Apross|APROSS)(om|a|u)?" + _KRAJ), lambda m: "ERP" + ("-" + m[1] if m[1] else "")),
    (re.compile(_RUB + r"(?:Mobilisis|MOBILISIS)(om|a|u)?" + _KRAJ), lambda m: "GPS" + ("-" + m[1] if m[1] else "")),
    (re.compile("Apross"), "Erp"), (re.compile("APROSS"), "ERP"),
    (re.compile("Mobilisis"), "Gps"), (re.compile("MOBILISIS"), "GPS"),
    # 🛞 demo se pokazuje i proizvođačima guma (18.12.2026.) — isto kao u zamjene.mjs
    (re.compile(_RUB + r"Michelin(ov\w*)?" + _KRAJ), lambda m: "Trakon" + (m[1] or "")),
    (re.compile(_RUB + "MICHELIN" + _KRAJ), "TRAKON"),
]


def brendiraj(tekst: str) -> str:
    for a, b in ZAMJENE:
        tekst = tekst.replace(a, b)
    for a, b in ZAMJENE_INTERNO:
        tekst = tekst.replace(a, b)
    for r, b in ZAMJENE_INTERNO_RE:
        tekst = r.sub(b, tekst)
    return tekst


# --- 3D radiona u demu (Toni 16.12.2026.) ---------------------------------------------------
# Stranica (app/data/radiona3d.html) dolazi iz projekta vizualizacije i crta pravu radionu. Za demo se
# pri posluživanju prilagodi: bez loga i slika pravih vozila, bez komentara iz izvornog koda, vozila su
# općenita (kamion / poluprikolica / prikolica sa sandukom). Svaka izmjena traži točno JEDNO mjesto u
# stranici — ako se stranica promijeni pa mjesta više nema, baca grešku (hvata je test_demo), umjesto
# da demo tiho pokaže pravo stanje.
_R3D_SLIKE = re.compile(r'var (LOGO_SRC|DAF13_D|DAF13_L)="data:image/[a-z]+;base64,[^"]*"')
_R3D_KOMENTAR_RED = re.compile(r"^[ \t]*//[^\n]*\n", re.M)
_R3D_KOMENTAR_CSS = re.compile(r"/\*.*?\*/|<!--.*?-->", re.S)
_R3D_KOMENTAR_KRAJ = re.compile(r"[ \t]+//[ \t][^\n\"']*$", re.M)
_R3D_IZMJENE: list[tuple[str, str]] = [
    # bez stupova, dizalice i čelne rešetke
    ("function stupovi(z,g,vis,yb){", "function stupovi(z,g,vis,yb){ if(window.RN_DEMO) return;"),
    ("function dizalica(g,zc,boja){", "function dizalica(g,zc,boja){ if(window.RN_DEMO) return;"),
    ("function celna(g,z){", "function celna(g,z){ if(window.RN_DEMO) return;"),
    # natpis na kabini
    ('g.fillText("www.bravel.hr",', 'g.fillText(window.RN_DEMO?"":"www.bravel.hr",'),
    # kamion koji nije tegljač crta se kao kamion sa sandukom
    ('  return vrstaIzNaziva(v.vozilo||""); }', '  if(window.RN_DEMO&&/^kamion/.test(tp)) return "dizalicar";\n  return vrstaIzNaziva(v.vozilo||""); }'),
    ('var vr=/dizal/.test(tip)?"dizalicar":', 'var vr=(window.RN_DEMO&&/^kamion/.test(tip))?"dizalicar":/dizal/.test(tip)?"dizalicar":'),
    # vrsta vozila iz naziva: općenite nadogradnje umjesto proizvođača posebne opreme
    ("/DIZAL|KRAN|PALFINGER|EPSILON|LOGLIFT|JONSERED/i", "/SANDUK|CERADA|KIPER/i"),
    # sanduk na šasiji (kamion, poluprikolica, prikolica)
    ("function napravi(o){",
     "function napravi(o){ if(!window.RN_DEMO) return napraviIzvorno(o); o.model=null; var v=napraviIzvorno(o), S=RN_DEMO_SANDUK[o.t];\n"
     "  if(S){ var bj=o.plan?\"#aeb6bf\":(o.c&&o.t===\"dizalicar\"?o.c:\"#2c5d8f\");\n"
     "    rbox(2.5,S[2],S[1]-S[0],.06,mat(\"#eceff1\",.7,0),0,S[3]+S[2]/2,(S[0]+S[1])/2,v.g);\n"
     "    rbox(2.52,.22,S[1]-S[0]+.02,.03,mat(bj,.55,.1),0,S[3]+.11,(S[0]+S[1])/2,v.g);\n"
     "    rbox(2.3,S[2]-.5,.05,.02,mat(\"#c9ced3\",.5,.4),0,S[3]+S[2]/2,S[1]+.01,v.g); }\n"
     "  return v; }\n"
     "var RN_DEMO_SANDUK={dizalicar:[-2.45,5.2,2.55,1.27],slepa:[-6.8,6.8,2.6,1.3],prikolica:[-3.8,3.8,2.55,1.22]};   // [od, do, visina, dno]\n"
     "function napraviIzvorno(o){"),
    # izmišljena okolica (Toni 16.12.2026.): dvorište, ograda, ulaz, parkirana vozila, upravna zgrada, cesta.
    # Prava okolica je sken stvarnog dvorišta i u demu se ne koristi. Crtež je u data/radiona3d_demo_okolica.js;
    # greška u njemu ne smije srušiti 3D prikaz (try).
    ("slozi(); petlja();",
     "__RN_DEMO_OKOLICA__\nif(window.RN_DEMO){ try{ rnDemoOkolica(); }catch(e){ console.error(e); } }\n"
     "__RN_DEMO_RAZINE__\nif(window.RN_DEMO){ try{ window.RN_RAZ=rnDemoRazine(); }catch(e){ console.error(e); } }\nslozi(); petlja();"),
    # pogled na cijelo dvorište (kamera se smije odmaknuti dalje nego u pravoj radioni, da stane i na mobitel)
    ("var POGLEDI={pregled:", "var POGLEDI={dvoriste:{p:[50,46,104],t:[0,0,16]},pregled:"),
    ("controls.maxDistance=120;", "controls.maxDistance=window.RN_DEMO?170:120;"),
    ('        <button class="vbtn" id="tg-okolica"',
     '        <button class="vbtn" data-v="dvoriste">Dvorište</button>\n        <button class="vbtn" id="tg-okolica"'),
    # razine prikaza (Toni 16.12.2026.): Krov / Radiona / Dvorište, oznake vozila s nalogom i stanjem u boji.
    # Crtež i logika su u data/radiona3d_demo_razine.js (window.RN_RAZ); ovdje su samo mjesta gdje ga stranica zove.
    ("lblBox.appendChild(t); gbOzn.push({el:t,g:g,vis:vis+.5,w:0,h:0,izvan:!!izvan});",
     "if(window.RN_RAZ) window.RN_RAZ.oznaka(t,o,izvan); lblBox.appendChild(t); gbOzn.push({el:t,g:g,vis:vis+.5,w:0,h:0,izvan:!!izvan});"),
    ("crtajOkolicu(); renderer.render(scene,cam); oznake();",
     "if(window.RN_RAZ) window.RN_RAZ.prije(); crtajOkolicu(); renderer.render(scene,cam); oznake(); if(window.RN_RAZ) window.RN_RAZ.poslije();"),
    ("var hv=ray.intersectObjects(vozilaG.children,true);",
     "var hv=ray.intersectObjects(window.RN_RAZ?window.RN_RAZ.klik():vozilaG.children,true);"),
    ("  var hit=ray.intersectObjects(Object.keys(podloge)",
     "  if(window.RN_RAZ&&window.RN_RAZ.razina()!==\"radiona\") return;\n  var hit=ray.intersectObjects(Object.keys(podloge)"),
    ("nalogSad.innerHTML=h; nalogEl.hidden=false;",
     "nalogSad.innerHTML=h; if(window.RN_RAZ) window.RN_RAZ.kartica(g); nalogEl.hidden=false;"),
    ('otvoren:"plan #"+(n.rang!=null?n.rang:"–"),ops:red}; }',
     'otvoren:"plan #"+(n.rang!=null?n.rang:"–"),ops:red,id:n.id,broj:n.broj||""}; }'),
    ("    if(bkProvjeri(z)) return;",
     "    if(window.RN_RAZ) window.RN_RAZ.dvoriste(z&&z.dvoriste);\n    if(bkProvjeri(z)) return;"),
]
_R3D_OKOLICA = Path(__file__).resolve().parent / "data" / "radiona3d_demo_okolica.js"
_R3D_RAZINE = Path(__file__).resolve().parent / "data" / "radiona3d_demo_razine.js"


def radiona3d(html: str) -> str:
    """3D stranica za DEMO: vidi komentar iznad. Nazive dalje mijenja DemoBrend (brendiraj)."""
    html, n = _R3D_SLIKE.subn(lambda m: f'var {m[1]}=""', html)
    if n != 3:
        raise RuntimeError(f"3D demo: očekivane 3 ugrađene slike, nađeno {n}")
    for staro, novo in _R3D_IZMJENE:
        if html.count(staro) != 1:
            raise RuntimeError(f"3D demo: mjesto za izmjenu nije jedinstveno ({html.count(staro)}×): {staro[:50]}")
        html = html.replace(staro, novo)
    html = html.replace("__RN_DEMO_OKOLICA__", _R3D_OKOLICA.read_text(encoding="utf-8"))
    html = html.replace("__RN_DEMO_RAZINE__", _R3D_RAZINE.read_text(encoding="utf-8"))
    html = _R3D_KOMENTAR_RED.sub("", html)
    html = _R3D_KOMENTAR_KRAJ.sub("", html)
    glava, skripta, ostalo = html.partition("<script")      # komentari u CSS-u i HTML-u (prije prve skripte)
    return _R3D_KOMENTAR_CSS.sub("", glava) + skripta + ostalo


# Mjesta u hali (ista imena kao u stranici): trake primaju duga vozila, mjesta sa strane tegljače.
_R3D_TRAKE = ["T2", "T3", "T1", "T4"]
_R3D_SA_STRANE = ["L1", "D2", "D1", "L3"]
_R3D_SVA = ["L1", "L2", "L3", "T4", "T3", "T2", "T1", "D1", "D2"]
_R3D_KAMERA = {"L1": "CH09", "L2": "CH09", "T4": "CH16", "T3": "CH16", "T2": "CH16", "T1": "CH16", "D1": "CH10"}
_R3D_BOJE = ["plava", "bijela", "crvena", "siva", "zelena", "narancasta"]


def _r3d_vrsta(tip: str | None) -> str:
    tp = (tip or "").lower()
    return ("poluprikolica" if ("šlep" in tp or "polupri" in tp) else "prikolica" if "prikol" in tp
            else "tegljač" if "tegl" in tp else "kamion")


def radiona3d_stanje(vozila: list[dict], ostala: list[dict] | None = None) -> dict:
    """Stanje hale za 3D u DEMU. Demo nema kamere, pa se vozila s demo naloga (prvo ona na kojima se
    upravo radi) rasporede po mjestima u hali — isti oblik podataka kakav inače šalje računalo s kamerama.

    `ostala` (razine prikaza, 16.12.2026.) = vozila s nalogom koja nisu „u radioni": otvoreni nalozi koji
    čekaju red i nalozi zatvoreni zadnjih dana (ključ "zatvoren"). Jedno vozilo koje čeka red stoji u hali, a
    nitko na njemu ne radi (stanje „Stoji"); ostala su u dvorištu — popis "dvoriste" u zauzetosti."""
    from zoneinfo import ZoneInfo
    sad = datetime.now(ZoneInfo("Europe/Zagreb")).replace(tzinfo=None, microsecond=0)
    jutro = datetime.combine(sad.date(), time(7, 0))
    trake, strane, mjesta = list(_R3D_TRAKE), list(_R3D_SA_STRANE), {}

    def u_halu(v: dict) -> bool:
        vrsta = _r3d_vrsta(v.get("tip"))
        red = (strane, trake) if vrsta == "tegljač" else (trake, strane if vrsta == "kamion" else [])
        slobodno = next((r for r in red if r), None)
        if slobodno is None:
            return False
        mj, br = slobodno.pop(0), sum(ord(c) for c in v["gb"])
        usao = min(jutro + timedelta(minutes=br * 37 % 400), sad - timedelta(minutes=5))
        mjesta[mj] = {"zauzeto": True, "od": usao.isoformat(), "ulazak": usao.isoformat(), "gb": v["gb"],
                      "kamera": _R3D_KAMERA.get(mj, ""), "nalog": v.get("nalog"),
                      "sifrarnik": {"tip": vrsta, "boja": _R3D_BOJE[br % len(_R3D_BOJE)]}}
        return True

    # uvijek isti redoslijed (prvo vozila u radu, pa po GB-u) — inače bi se vozila selila s mjesta na mjesto
    vani = [v for v in sorted(vozila, key=lambda x: (not x.get("radu"), x["gb"])) if not u_halu(v)]
    vani += sorted(ostala or [], key=lambda x: (bool(x.get("zatvoren")), not (x.get("nalog") or {}).get("hitno"),
                                                (x.get("nalog") or {}).get("rang") or 0, x["gb"]))
    for v in vani:   # jedno vozilo čeka u hali (prvo hitno, pa po planu); vozila koja čekaju dio ostaju vani
        n = v.get("nalog") or {}
        if (ostala and n and not v.get("zatvoren") and not n.get("cekaDijelove")
                and not any(o.get("status") in ("radu", "dijelovi") for o in n.get("ops") or []) and u_halu(v)):
            vani.remove(v)
            break
    for mj in _R3D_SVA:
        mjesta.setdefault(mj, {"zauzeto": False, "od": jutro.isoformat(), "kamera": _R3D_KAMERA.get(mj, "")})
    dvoriste = [{"gb": v["gb"], "vozilo": v.get("vozilo") or "", "tip": _r3d_vrsta(v.get("tip")),
                 "nalog": v["nalog"], "zatvoren": v.get("zatvoren")} for v in vani if v.get("nalog")]
    sad_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    return {"primljeno": sad_ms, "starost_s": 0, "kamere": {k: {"radi": True} for k in ("CH07", "CH09", "CH10", "CH16")},
            "zauzetost": {"vrijeme": datetime.now(timezone.utc).isoformat(), "mjesta": mjesta, "vozila_pod": [], "dogadjaji": [],
                          "dvoriste": dvoriste},
            "pogledi": {}, "slike": {}, "datoteke": []}


_R3D_KES: dict = {"t": 0.0, "svi": None, "zatvoreni": None, "brojevi": {}}
_R3D_KES_S = 30          # stranica pita svakih ~10 s po gledatelju; popis se slaže najviše jednom u toliko
_R3D_ZATVORENIH = 3      # koliko zadnjih zatvorenih naloga stoji u dvorištu kao „gotovo, čeka preuzimanje"
_R3D_ZATVORENI_DANA = 14  # stariji zatvoreni nalozi se ne računaju (vozilo je odavno otišlo)


def radiona3d_uzivo(db: Session, u_radioni: list[dict]) -> dict:
    """Stanje za 3D u DEMU s razinama prikaza (Toni 16.12.2026.): hala kao dosad + vozila u dvorištu.
    Sve je iz demo naloga (izmišljeni podaci): otvoren nalog čije vozilo nije u radioni = čeka red u dvorištu,
    nalog zatvoren zadnjih dana = gotovo vozilo čeka preuzimanje. Bez kamere i GPS-a. Samo čitanje."""
    import time as sat
    from zoneinfo import ZoneInfo

    from .models import Nalog, RegistarVozila, StatusNaloga

    if _R3D_KES["svi"] is None or sat.monotonic() - _R3D_KES["t"] > _R3D_KES_S:
        from .routers.radiona3d import _vozila_po_planu
        svi = _vozila_po_planu(db, svi=True)
        otvoreni = {v["gb"] for v in svi}
        zatvoreni, vidjeni = [], set(otvoreni)
        od = datetime.now(timezone.utc) - timedelta(days=_R3D_ZATVORENI_DANA)
        upit = (db.query(Nalog).filter(Nalog.status == StatusNaloga.zatvoren, Nalog.zatvoren >= od)
                .order_by(Nalog.zatvoren.desc(), Nalog.id.desc()).limit(30))
        for n in upit.all():
            gb = (n.vozilo.gb if n.vozilo else "") or ""
            if not gb or gb in vidjeni:
                continue
            vidjeni.add(gb)
            rv = db.query(RegistarVozila).filter(RegistarVozila.gb == gb).first()
            kad = n.zatvoren if n.zatvoren.tzinfo else n.zatvoren.replace(tzinfo=timezone.utc)
            zatvoreni.append({
                "gb": gb, "vozilo": (rv.vozilo if rv and rv.vozilo else "") or "", "tip": f"{rv.vrsta or ''} {rv.tip or ''}" if rv else "",
                "zatvoren": kad.astimezone(ZoneInfo("Europe/Zagreb")).strftime("%d.%m.%Y. u %H:%M"),
                "nalog": {"id": n.id, "gb": gb, "rang": None, "hitno": False, "cekaDijelove": False,
                          "ops": [{"naziv": z.opis, "kat": op.kategorija, "status": "gotovo",
                                   "mehanicari": [r.ime for r in z.radnici]} for op in n.operacije for z in op.zadaci]}})
            if len(zatvoreni) >= _R3D_ZATVORENIH:
                break
        idevi = [v["nalog"]["id"] for v in svi + zatvoreni if v.get("nalog")]
        brojevi = {i: b for i, b in db.query(Nalog.id, Nalog.broj).filter(Nalog.id.in_(idevi)).all()} if idevi else {}
        _R3D_KES.update(t=sat.monotonic(), svi=svi, zatvoreni=zatvoreni, brojevi=brojevi)

    def s_brojem(v: dict) -> dict:   # kopija — popisi su u kešu (i u kešu plana), ne smiju se mijenjati
        n = v.get("nalog")
        return dict(v, nalog=dict(n, broj=_R3D_KES["brojevi"].get(n["id"]) or "")) if n else dict(v)

    tu = {v["gb"] for v in u_radioni}
    ostala = [v for v in _R3D_KES["svi"] if v["gb"] not in tu] + _R3D_KES["zatvoreni"]
    return radiona3d_stanje([s_brojem(v) for v in u_radioni], [s_brojem(v) for v in ostala])


# --- Blokada vanjskih veza ---------------------------------------------------------------
class DemoBezVeze(RuntimeError):
    pass


_blokirano = False


def blokiraj_vanjske_veze() -> None:
    """Svaki pokušaj izlaska van (HTTP, mail, push) baci grešku. Pozvati PRIJE prvog zahtjeva."""
    global _blokirano
    if _blokirano:
        return
    _blokirano = True

    def _ne(*_a, **_k):
        raise DemoBezVeze("DEMO: vanjske veze su isključene")

    async def _ne_async(*_a, **_k):
        raise DemoBezVeze("DEMO: vanjske veze su isključene")

    try:
        import httpx
        httpx.Client.send = _ne
        httpx.AsyncClient.send = _ne_async
    except Exception:  # noqa: BLE001
        pass
    import urllib.request
    urllib.request.urlopen = _ne
    try:
        import smtplib
        smtplib.SMTP.__init__ = _ne
        smtplib.SMTP_SSL.__init__ = _ne
    except Exception:  # noqa: BLE001
        pass
    try:
        import pywebpush
        pywebpush.webpush = _ne
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import push as _push
        _push._posalji = lambda *a, **k: False   # obavijesti_* ga zovu pri svakom slanju
        _push.push_omogucen = lambda: False
    except Exception:  # noqa: BLE001
        pass
    # Karta: tekuće ture dolaze iz Flote — u demu ih nema.
    from . import flota

    async def _bez_tura():
        return {}

    flota.tekuce_ture = _bez_tura
    log.warning("DEMO: sve vanjske veze su blokirane.")


# --- Pomoćno -----------------------------------------------------------------------------
def prijave() -> dict:
    return json.loads(PRIJAVE_DATOTEKA.read_text(encoding="utf-8"))


def _utc(d: date, h: int, m: int = 0) -> datetime:
    # lokalno vrijeme radione ≈ UTC+1 (zimi) — dovoljno točno za demo
    return datetime.combine(d, time(h, m), tzinfo=timezone.utc) - timedelta(hours=1)


def _radni_dani(od: date, do: date) -> list[date]:
    out, d = [], od
    while d <= do:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


MEHANICARI = [
    ("Ivan Horvat", "mehanicar", "motor,servis,dijagnostika"),   # prijava iz demo_prijave.json
    ("Marko Kovačević", "marko.kovacevic", "kocnice,ovjes,pneumatika"),
    ("Luka Babić", "luka.babic", "elektrika,dijagnostika,klima"),
    ("Josip Marić", "josip.maric", "hidraulika,zavarivanje"),
    ("Ante Jurić", "ante.juric", "limarija,zavarivanje,pranje"),
    ("Petar Novak", "petar.novak", "gume,servis,kocnice"),
]
VOZACI = [
    "Tomislav Knežević", "Dario Vuković", "Mario Pavlović", "Kristijan Blažević", "Zoran Matić",
    "Nikola Šarić", "Dejan Lovrić", "Hrvoje Bošnjak", "Goran Perić", "Stjepan Filipović",
    "Mladen Barišić", "Damir Kolar", "Igor Radić", "Dražen Šimić", "Robert Grgić",
    "Siniša Tomić", "Krešimir Pavić", "Boris Herceg", "Vedran Lukić", "Zlatko Mikulić",
    "Danijel Kralj", "Ivica Bilić", "Saša Vidović", "Marin Jukić",
]
KAMIONI = [  # (vrsta, vozilo, prva reg, norma)
    ("TEGLJAČ", "VOLVO FH 500", "2019", "EURO 6"), ("TEGLJAČ", "SCANIA R 450", "2020", "EURO 6"),
    ("TEGLJAČ", "MAN TGX 18.510", "2021", "EURO 6"), ("TEGLJAČ", "MERCEDES ACTROS 1845", "2018", "EURO 6"),
    ("TEGLJAČ", "DAF XF 480", "2022", "EURO 6"), ("TEGLJAČ", "IVECO S-WAY 490", "2021", "EURO 6"),
    # Općeniti kamioni (Toni 08.12.2026.: demo ne smije otkrivati šumarski transport).
    ("KAMION", "MAN TGS 26.400 SANDUK", "2017", "EURO 6"),
    ("KAMION", "VOLVO FH 460 CERADA", "2019", "EURO 6"),
    ("KAMION", "SCANIA R 450 KIPER", "2016", "EURO 5"),
    ("KAMION", "MERCEDES AROCS 2645 KIPER", "2020", "EURO 6"),
]
PRIKLJUCNA = [
    ("ŠLEPA", "KRONE SD PROFI LINER", "2018"), ("ŠLEPA", "SCHMITZ CARGOBULL S.CS", "2020"),
    ("ŠLEPA", "KÖGEL CARGO", "2019"), ("PRIKOLICA", "SCHWARZMÜLLER 3-OSOVINSKA", "2017"),
    ("PRIKOLICA", "DOLL T3H-S", "2016"), ("PRIKOLICA", "FLIEGL ZPW 300", "2021"),
]
GRADOVI_REG = ["ZG", "ZG", "ZG", "VŽ", "KA", "SK", "OS", "BJ"]
DOBAVLJACI = [
    "AutoDijelovi Horvat d.o.o.", "Kamion Parts Zagreb d.o.o.", "TruckTech d.o.o.",
    "Kočnice Centar d.o.o.", "Hidraulika Plus d.o.o.", "Elektro Vozila d.o.o.",
]
# (šifra, naziv, kataloški, jmj, cijena, skupina riječi kategorije)
ARTIKLI = [
    (10101, "Filter ulja", "HU 13125x", "kom", 18.40, "SERVIS"),
    (10102, "Filter goriva", "PU 1059x", "kom", 24.90, "SERVIS"),
    (10103, "Filter zraka", "C 37 1588", "kom", 62.00, "SERVIS"),
    (10104, "Filter kabine", "CU 3172", "kom", 21.50, "SERVIS"),
    (10105, "Motorno ulje 10W-40", "MO-1040-20", "l", 4.20, "SERVIS"),
    (10106, "Mast za podmazivanje", "MP-400", "kom", 6.80, "PODMAZIVANJE"),
    (10201, "Kočione pločice prednje", "GDB 5091", "set", 148.00, "KOČNICE 1. OSOVINA"),
    (10202, "Kočioni disk", "DF 5021S", "kom", 182.00, "KOČNICE 1. OSOVINA"),
    (10203, "Kočione obloge stražnje", "KO-4515", "set", 96.00, "KOČNICE 2. OSOVINA"),
    (10204, "Senzor istrošenosti pločica", "WS-240", "kom", 14.60, "KOČNICE 1. OSOVINA"),
    (10205, "Tristop cilindar 24/30", "BS 9437", "kom", 139.00, "KOČNICE 2. OSOVINA"),
    (10206, "Kočiona čeljust reparirana", "CE-22R", "kom", 245.00, "REPARATURA ČELJUSTI"),
    (10207, "Set za reparaturu čeljusti", "SR-1180", "set", 68.00, "REPARATURA ČELJUSTI"),
    (10301, "Zračni jastuk ovjesa", "4881NP02", "kom", 118.00, "DIJELOVI OVJESA, GIBNJEVI, ZRAČNI JASTUCI"),
    (10302, "Amortizer stražnji", "AM-311", "kom", 86.00, "DIJELOVI OVJESA, GIBNJEVI, ZRAČNI JASTUCI"),
    (10303, "Silentblok gibnja", "SB-560", "kom", 22.30, "DIJELOVI OVJESA, GIBNJEVI, ZRAČNI JASTUCI"),
    (10304, "Spona poprečna", "SP-780", "kom", 74.00, "SUSTAV UPRAVLJANJA"),
    (10401, "Ventil isušivača zraka", "VI-432", "kom", 132.00, "PNEUMATIKA"),
    (10402, "Uložak isušivača", "AD-9105", "kom", 38.50, "PNEUMATIKA"),
    (10403, "Crijevo zraka spiralno", "CZ-SP7", "kom", 27.00, "PNEUMATIKA"),
    (10404, "Brza spojka zraka", "BS-M22", "kom", 9.40, "PNEUMATIKA"),
    (10501, "Lampa stražnja LED", "LS-24LED", "kom", 64.00, "ELEKTRIKA"),
    (10502, "Lampa gabaritna LED", "LG-12", "kom", 11.80, "ELEKTRIKA"),
    (10503, "Akumulator 12V 225Ah", "AK-225", "kom", 238.00, "akumulatori"),
    (10504, "Žarulja H7 24V", "H7-24", "kom", 4.90, "ELEKTRIKA"),
    (10505, "Konektor 7-polni", "K7P", "kom", 12.20, "ELEKTRIKA"),
    (10506, "Kabel 2x1,5 mm²", "KAB-215", "m", 1.10, "ELEKTRIKA"),
    (10601, "Hidraulično crijevo 1/2\" 1 m", "HC-12-1", "kom", 19.80, "IZRADA HIDRAULIČNIH CRIJEVA"),
    (10602, "Hidraulično ulje HLP 46", "HLP46-20", "l", 3.60, "HIDRAULIKA"),
    (10603, "Brtva cilindra kipera set", "BC-KIP", "set", 92.00, "NADOGRADNJA"),
    (10604, "Razvodnik hidraulični sekcija", "RH-S4", "kom", 410.00, "HIDRAULIKA"),
    (10701, "Guma 315/70 R22.5", "G-3157022", "kom", 395.00, "Gume"),
    (10702, "Guma 385/65 R22.5", "G-3856522", "kom", 428.00, "Gume"),
    (10801, "Blatobran stražnji", "BL-SR", "kom", 58.00, "BLATOBRANI 2. OSOVINA"),
    (10802, "Nosač blatobrana", "NB-02", "kom", 31.00, "BLATOBRANI 2. OSOVINA"),
    (10803, "Bočna zaštita profil", "BZ-3000", "kom", 112.00, "BOČNA ZAŠTITA I BRANIK"),
    (10901, "AdBlue pumpa", "AB-P6", "kom", 520.00, "AD-BLUE"),
    (10902, "NOx senzor", "NOX-2", "kom", 365.00, "AD-BLUE"),
    (10903, "Remen klinasti", "RK-1650", "kom", 36.00, "MOTOR"),
    (10904, "Termostat", "TS-83", "kom", 48.00, "MOTOR"),
    (10905, "Vodena pumpa", "VP-450", "kom", 286.00, "MOTOR"),
    (11001, "Elektroda za zavarivanje", "EZ-25", "kom", 0.35, "BRAVARIJA"),
    (11002, "Boja temeljna siva", "BT-5", "l", 9.80, "BOJANJE"),
]
# Poslovi po kategoriji: (opis zadatka, minute, artikli [šifra, kol])
POSLOVI = {
    "SERVIS": [("Mali servis: ulje, filter ulja, goriva i zraka", 150, [(10101, 1), (10102, 1), (10103, 1), (10105, 38)]),
               ("Veliki servis prema km, zamjena filtera kabine", 240, [(10101, 1), (10102, 1), (10103, 1), (10104, 1), (10105, 40)])],
    "PODMAZIVANJE": [("Podmazivanje kamiona i sedla", 60, [(10106, 2)])],
    "KOČNICE 1. OSOVINA": [("Zamjena pločica i diskova 1. osovina", 210, [(10201, 1), (10202, 2), (10204, 2)]),
                           ("Kontrola kočnica, zamjena senzora istrošenosti", 60, [(10204, 1)])],
    "KOČNICE 2. OSOVINA": [("Zamjena kočionih obloga 2. osovina lijevo i desno", 180, [(10203, 1)]),
                           ("Zamjena tristop cilindra lijevo", 75, [(10205, 1)])],
    "REPARATURA ČELJUSTI": [("Reparatura čeljusti desna strana", 150, [(10207, 1)])],
    "DIJELOVI OVJESA, GIBNJEVI, ZRAČNI JASTUCI": [("Zamjena zračnog jastuka 2. osovina lijevo", 90, [(10301, 1)]),
                                                  ("Zamjena silentbloka gibnja, kontrola ovjesa", 120, [(10303, 2)]),
                                                  ("Zamjena amortizera stražnjih", 100, [(10302, 2)])],
    "PNEUMATIKA": [("Kamion pušta zrak — zamjena ventila isušivača", 110, [(10401, 1), (10402, 1)]),
                   ("Kontrola propuštanja zraka, zamjena spiralnog crijeva", 70, [(10403, 1), (10404, 2)])],
    "ELEKTRIKA": [("Ne radi lijevo stop svjetlo — zamjena stražnje lampe", 60, [(10501, 1)]),
                  ("Kontrola električne instalacije, zamjena gabaritnih lampi", 90, [(10502, 4), (10506, 6)]),
                  ("Popravak konektora prikolice 7-polni", 50, [(10505, 1)])],
    "akumulatori": [("Zamjena akumulatora 2 komada", 45, [(10503, 2)])],
    "DIJAGNOSTIKA-ELEKTRIKA": [("Dijagnostika — svijetli greška motora", 60, []),
                               ("Greška AdBlue sustava, smanjena snaga — dijagnostika i zamjena NOx senzora", 140, [(10902, 1)])],
    "AD-BLUE": [("Zamjena AdBlue pumpe", 160, [(10901, 1)])],
    "HIDRAULIKA": [("Curi ulje na cilindru kipera — zamjena crijeva", 120, [(10601, 2), (10602, 10)]),
                   ("Kontrola hidraulike, dolijevanje ulja", 45, [(10602, 15)])],
    "IZRADA HIDRAULIČNIH CRIJEVA": [("Izrada dva hidraulična crijeva po uzorku", 80, [(10601, 2)])],
    "NADOGRADNJA": [("Zamjena brtvi cilindra kipera", 300, [(10603, 1), (10602, 12)])],
    "Gume": [("Zamjena 2 gume prednja osovina", 70, [(10701, 2)]), ("Kontrola guma, krpanje", 40, [])],
    "BLATOBRANI 2. OSOVINA": [("Popravak nosača blatobrana lijevo", 80, [(10802, 1)]),
                              ("Zamjena stražnjeg blatobrana", 60, [(10801, 1)])],
    "BOČNA ZAŠTITA I BRANIK": [("Ravnanje bočne zaštite desno", 120, [(10803, 1)])],
    "BRAVARIJA": [("Varenje nosača rezervnog kotača", 110, [(11001, 20)]), ("Ojačanje nosača stranice, varenje", 180, [(11001, 30)])],
    "BOJANJE": [("Bojanje branika i bočnih zaštita", 200, [(11002, 3)])],
    "MOTOR": [("Curi rashladna tekućina — zamjena termostata", 130, [(10904, 1)]),
              ("Zamjena vodene pumpe i remena", 260, [(10905, 1), (10903, 1)])],
    "SUSTAV UPRAVLJANJA": [("Zamjena poprečne spone, špur", 150, [(10304, 1)])],
    "KONTROLA KOČNICA I KLOBNI": [("Kontrola kočnica i klobni na sve 3 osovine", 90, [])],
    "PRANJE VOZILA": [("Pranje vozila prije tehničkog", 60, [])],
    "LIMARIJA": [("Ravnanje suvozačevih vrata", 140, [])],
}
NASLOVI = {
    "SERVIS": "Redovni servis", "KOČNICE 1. OSOVINA": "Kočnice", "KOČNICE 2. OSOVINA": "Kočnice",
    "PNEUMATIKA": "Pušta zrak", "ELEKTRIKA": "Svjetla / elektrika", "HIDRAULIKA": "Curi hidraulika",
    "DIJAGNOSTIKA-ELEKTRIKA": "Greška na ploči", "MOTOR": "Motor", "Gume": "Gume",
}


# --- Punjenje ----------------------------------------------------------------------------
def napuni(db: Session) -> dict:
    """Napuni PRAZNU bazu izmišljenim podacima. Vraća broj zapisa po vrsti."""
    from .auth import hash_lozinka
    from .models import (
        AlatRadnika, ArtiklCijena, CartecUredjaj, DnevnikPrikapcanja, Dodjela, EvidencijaRV,
        Hitnost, Izdatnica, Korisnik, MehanicarLink, MjerenjeOsovine, Nalog, NarudzbaDio, Operacija,
        Parking, PovijestRada, PovijestStatusa, Postavka, Prijava, Primka, Prioritet, RegistarVozila,
        SkladisteRegal, InventuraStavka, SlobodanVozac, SpecijalniAlat, SpecijalniAlatPosudba,
        StatusNaloga, StatusPrijave, StatusVozila, Steta, TestKocnica, Uloga, VrstaDogadaja, Vozac,
        Vozilo, Zadatak, ZadatakRadnikVrijeme,
    )

    rnd = random.Random(2026)
    danas = date.today()
    sada = datetime.now(timezone.utc)
    pocetak = danas - timedelta(days=92)
    brojac: dict[str, int] = {}

    def dodaj(obj):
        db.add(obj)
        brojac[type(obj).__name__] = brojac.get(type(obj).__name__, 0) + 1
        return obj

    # --- Korisnici ---
    p = prijave()
    korisnici: dict[str, Korisnik] = {}
    for k in p["korisnici"]:
        korisnici[k["korisnicko_ime"]] = dodaj(Korisnik(
            ime=k["ime"], korisnicko_ime=k["korisnicko_ime"], lozinka_hash=hash_lozinka(k["lozinka"]),
            uloga=Uloga(k["uloga"]), telefon=None, funkcija=k.get("funkcija"),
            prijavljuje_se=k["uloga"] == "radnik", narucitelj=k["uloga"] in ("voditelj", "poslovodja"),
            skupine_poslova=k.get("skupine"),
        ))
    lozinka_meh = p["lozinka_ostalih_mehanicara"]
    hash_meh = hash_lozinka(lozinka_meh)
    for ime, kor, skup in MEHANICARI:
        if kor not in korisnici:
            korisnici[kor] = dodaj(Korisnik(ime=ime, korisnicko_ime=kor, lozinka_hash=hash_meh,
                                            uloga=Uloga.radnik, prijavljuje_se=True, skupine_poslova=skup))
    db.flush()
    voditelj = next(k for k in korisnici.values() if k.uloga == Uloga.voditelj)
    poslovodja = next((k for k in korisnici.values() if k.uloga == Uloga.poslovodja), voditelj)
    skladistar = next(k for k in korisnici.values() if k.uloga == Uloga.skladistar)
    vozac_korisnik = next((k for k in korisnici.values() if k.uloga == Uloga.vozac), None)
    meh = [korisnici[kor] for _i, kor, _s in MEHANICARI]
    # jedan mehaničar na godišnjem (da se vidi odsutnost)
    meh[5].odsutnost_vrsta, meh[5].odsutnost_od, meh[5].odsutnost_do = "godisnji", danas - timedelta(days=1), danas + timedelta(days=4)
    for m in meh:
        dodaj(MehanicarLink(radnik_id=m.id, token="demo-" + m.korisnicko_ime.replace(".", "-"), aktivan=True))

    # --- Šifrarnik vozača ---
    for i, ime in enumerate(VOZACI):
        dodaj(Vozac(ime=ime, sektor="KAMION" if i % 3 == 0 else "TEGLJAČ", telefon=None, aktivan=True, izvor="seed"))
    for naziv in ("Parking radiona — istok", "Parking radiona — zapad", "Terminal Sesvete"):
        dodaj(Parking(naziv=naziv, aktivan=True))

    # --- Vozila ---
    def reg():
        return f"{rnd.choice(GRADOVI_REG)}{rnd.randint(1000, 9999)}{rnd.choice('ABCDEFGHJKLMNPRST')}{rnd.choice('ABCDEFGHJKLMNPRST')}"

    vozila: list[tuple[Vozilo, RegistarVozila]] = []
    for i in range(24):
        vrsta, naziv, god, norma = KAMIONI[i % len(KAMIONI)]
        g = str(101 + i)
        r_ozn = reg()
        v = dodaj(Vozilo(gb=g, registracija=r_ozn, marka=naziv.split()[0], model=" ".join(naziv.split()[1:3]), aktivan=True))
        km = rnd.randint(180_000, 720_000)
        prag = 40_000 if vrsta == "KAMION" else 45_000
        servis_dana = rnd.randint(5, 170)
        rv = dodaj(RegistarVozila(
            gb=g, registracija=r_ozn, tip="KAMION", kategorija="kamion", vrsta=vrsta, vozilo=naziv,
            prva_registracija=god, firma="DEMO SERVIS" if i % 5 else "DEMO LOGISTIKA", norma=norma,
            broj_sasije=f"DEMO{rnd.randint(10**12, 10**13 - 1)}", status=StatusVozila.aktivno,
            vozac=VOZACI[i % len(VOZACI)],
            servis_zadnji=danas - timedelta(days=servis_dana), servis_prag_km=prag,
            servis_km=km - rnd.randint(2_000, prag + 6_000), km_trenutni=km, km_azuriran=danas,
            periodicki_datum=danas - timedelta(days=rnd.randint(10, 170)), periodicki_int=6,
            periodicki_do=danas + timedelta(days=rnd.randint(-3, 175)),
            taho_datum=danas - timedelta(days=rnd.randint(30, 700)), taho_int=24,
            taho_do=danas + timedelta(days=rnd.randint(4, 690)),
            pp_datum=danas - timedelta(days=rnd.randint(30, 360)), pp_int=12,
            pp_do=danas + timedelta(days=rnd.randint(-5, 330)),
            registracija_istek=danas + timedelta(days=rnd.randint(2, 360)),
        ))
        vozila.append((v, rv))
    for i in range(16):
        vrsta, naziv, god = PRIKLJUCNA[i % len(PRIKLJUCNA)]
        g = str(201 + i)
        r_ozn = reg()
        v = dodaj(Vozilo(gb=g, registracija=r_ozn, marka=naziv.split()[0], model=" ".join(naziv.split()[1:3]), aktivan=True))
        rv = dodaj(RegistarVozila(
            gb=g, registracija=r_ozn, tip="PRIKLJUČNO VOZILO", kategorija="prikolica", vrsta=vrsta, vozilo=naziv,
            prva_registracija=god, firma="DEMO SERVIS", broj_sasije=f"DEMOP{rnd.randint(10**11, 10**12 - 1)}",
            status=StatusVozila.aktivno,
            periodicki_datum=danas - timedelta(days=rnd.randint(10, 170)), periodicki_int=6,
            periodicki_do=danas + timedelta(days=rnd.randint(-2, 175)),
            registracija_istek=danas + timedelta(days=rnd.randint(3, 360)),
        ))
        vozila.append((v, rv))
    db.flush()
    kamioni = [x for x in vozila if x[1].kategorija == "kamion"]
    prikljucna = [x for x in vozila if x[1].kategorija != "kamion"]
    # par prikolica slobodnih/spremnih + jedna u najmu
    prikljucna[2][1].status = StatusVozila.spremno
    prikljucna[2][1].lokacija, prikljucna[2][1].spreman_od = "Parking radiona — istok", danas - timedelta(days=2)
    prikljucna[5][1].status = StatusVozila.nezaduzeno
    prikljucna[9][1].status = StatusVozila.u_najmu
    kamioni[7][1].status = StatusVozila.pokvareno

    # --- Artikli (cijene) ---
    art = {a[0]: a for a in ARTIKLI}
    for s, naziv, _kat, jmj, cij, _k in ARTIKLI:
        dodaj(ArtiklCijena(sifra=s, naziv=naziv, jmj=jmj, cijena=cij))

    # --- Nalozi ---
    kategorije = list(POSLOVI)
    tezine = [6 if k in ("SERVIS", "KOČNICE 1. OSOVINA", "PNEUMATIKA", "ELEKTRIKA") else 2 for k in kategorije]
    broj_n = 0
    dani = _radni_dani(pocetak, danas)
    nalozi_aktivni: list[Nalog] = []

    def novi_nalog(dan: date, vozilo: Vozilo, kats: list[str], status: StatusNaloga, rang: int | None = None):
        nonlocal broj_n
        broj_n += 1
        prio = rnd.choices([Prioritet.nizak, Prioritet.srednji, Prioritet.visok, Prioritet.hitan], [2, 6, 3, 1])[0]
        kreiran = _utc(dan, rnd.randint(7, 9), rnd.randint(0, 59))
        n = dodaj(Nalog(
            broj=f"RN-{dan.year}-{broj_n:04d}", vozilo_id=vozilo.id,
            naslov=f"{vozilo.gb} — {NASLOVI.get(kats[0], kats[0].capitalize())}",
            opis=None, prioritet=prio, status=status, kreirao_id=rnd.choice([voditelj, poslovodja]).id,
            voditelj_id=voditelj.id, kreiran=kreiran, azuriran=kreiran,
            plan_rang=rang, plan_hitno=prio == Prioritet.hitan and status != StatusNaloga.zatvoren,
        ))
        db.flush()
        dodaj(PovijestStatusa(nalog_id=n.id, stari_status=None, novi_status="otvoren", promijenio_id=n.kreirao_id, kreiran=kreiran))
        return n, kreiran

    def dodaj_operacije(n: Nalog, kats: list[str], kreiran: datetime, zavrseno: bool, dan_kraja: date | None):
        radnici_naloga = set()
        zadnji = kreiran
        for ri, kat in enumerate(kats):
            op = dodaj(Operacija(nalog_id=n.id, kategorija=kat, redoslijed=ri, kreiran=kreiran))
            db.flush()
            for zi, (opis, minute, dijelovi) in enumerate(rnd.sample(POSLOVI[kat], k=1)):
                kandidati = [m for m in meh if kat_skupina(kat) in (m.skupine_poslova or "")] or meh
                radnik = rnd.choice(kandidati)
                z = dodaj(Zadatak(operacija_id=op.id, opis=opis, redoslijed=zi, kreiran=kreiran))
                db.flush()
                z.radnici.append(radnik)
                radnici_naloga.add(radnik.id)
                if zavrseno:
                    trajanje = int(minute * rnd.uniform(0.7, 1.35))
                    kraj = _utc(dan_kraja, rnd.randint(9, 14), rnd.randint(0, 59))
                    z.gotovo, z.zavrseno, z.zavrsio_id, z.utroseno_sek = True, kraj, radnik.id, trajanje * 60
                    dodaj(ZadatakRadnikVrijeme(zadatak_id=z.id, radnik_id=radnik.id, utroseno_sek=trajanje * 60, gotovo=True))
                    dodaj(PovijestRada(vozilo_id=n.vozilo_id, nalog_id=n.id, datum=dan_kraja, radnik=radnik.ime,
                                       operacija=kat, opis=opis, minute=trajanje, izvor="demo"))
                    zadnji = max(zadnji, kraj)
                    for sifra, kol in dijelovi:
                        a = art[sifra]
                        dodaj(Izdatnica(nalog_id=n.id, vozilo_gb=n.vozilo.gb if n.vozilo else "", artikl_sifra=sifra,
                                        artikl_naziv=a[1], kataloski=a[2], jmj=a[3], kolicina=kol, cijena=a[4],
                                        apross_broj=rnd.randint(4000, 9000) if rnd.random() < 0.7 else None,
                                        tip="dijelovi", kreirao_id=skladistar.id, kreiran=kraj))
        for rid in radnici_naloga:
            dodaj(Dodjela(nalog_id=n.id, radnik_id=rid, dodijeljeno=kreiran))
        return zadnji

    def kat_skupina(kat: str) -> str:
        from .skupine import skupina_kategorije
        return skupina_kategorije(kat) or ""

    # zatvoreni nalozi kroz cijelo razdoblje
    for dan in dani[:-3]:
        for _ in range(rnd.choice([0, 1, 1, 1, 2])):
            v, _rv = rnd.choice(vozila[:24] if rnd.random() < 0.7 else vozila)
            kats = list(dict.fromkeys(rnd.choices(kategorije, tezine, k=rnd.choice([1, 1, 2, 2, 3]))))
            dan_kraja = min(danas - timedelta(days=1), dan + timedelta(days=rnd.choice([0, 0, 1, 1, 2, 3])))
            while dan_kraja.weekday() >= 5:
                dan_kraja -= timedelta(days=1)
            if dan_kraja < dan:
                dan_kraja = dan
            n, kreiran = novi_nalog(dan, v, kats, StatusNaloga.zatvoren)
            zadnji = dodaj_operacije(n, kats, kreiran, True, dan_kraja)
            n.zatvoren = zadnji + timedelta(minutes=rnd.randint(10, 90))
            n.azuriran = n.zatvoren
            dodaj(PovijestStatusa(nalog_id=n.id, stari_status="u_radu", novi_status="gotov", promijenio_id=voditelj.id, kreiran=zadnji))
            dodaj(PovijestStatusa(nalog_id=n.id, stari_status="gotov", novi_status="zatvoren", promijenio_id=voditelj.id, kreiran=n.zatvoren))

    # aktivni nalozi (otvoren / u radu / čeka dijelove) — zadnjih par dana
    zauzeti = set()
    aktivni_plan = [
        ("KOČNICE 1. OSOVINA", StatusNaloga.u_radu), ("PNEUMATIKA", StatusNaloga.u_radu),
        ("SERVIS", StatusNaloga.u_radu), ("ELEKTRIKA", StatusNaloga.u_radu), ("HIDRAULIKA", StatusNaloga.u_radu),
        ("KOČNICE 2. OSOVINA", StatusNaloga.ceka_dijelove), ("AD-BLUE", StatusNaloga.ceka_dijelove),
        ("DIJELOVI OVJESA, GIBNJEVI, ZRAČNI JASTUCI", StatusNaloga.otvoren), ("MOTOR", StatusNaloga.otvoren),
        ("BLATOBRANI 2. OSOVINA", StatusNaloga.otvoren), ("SERVIS", StatusNaloga.otvoren),
        ("Gume", StatusNaloga.otvoren), ("BRAVARIJA", StatusNaloga.otvoren), ("ELEKTRIKA", StatusNaloga.otvoren),
        ("DIJAGNOSTIKA-ELEKTRIKA", StatusNaloga.otvoren), ("LIMARIJA", StatusNaloga.otvoren),
    ]
    u_tijeku_meh = list(meh[:5])
    rnd.shuffle(u_tijeku_meh)
    zadaci_ceka = []
    for idx, (kat, st) in enumerate(aktivni_plan):
        izbor = [x for x in vozila if x[0].id not in zauzeti]
        v, rv = izbor[rnd.randrange(len(izbor))] if idx >= 5 else kamioni[idx * 3 % len(kamioni)]
        zauzeti.add(v.id)
        dan = danas - timedelta(days=rnd.choice([0, 1, 1, 2, 3, 4]))
        while dan.weekday() >= 5:
            dan -= timedelta(days=1)
        kats = [kat] + ([rnd.choice(["PODMAZIVANJE", "PRANJE VOZILA", "KONTROLA KOČNICA I KLOBNI"])] if rnd.random() < 0.4 else [])
        n, kreiran = novi_nalog(dan, v, kats, st, rang=idx)
        n.prioritet_rang = idx if idx < 6 else None
        dodaj_operacije(n, kats, kreiran, False, None)
        db.flush()
        nalozi_aktivni.append(n)
        if st != StatusNaloga.otvoren:
            dodaj(PovijestStatusa(nalog_id=n.id, stari_status="otvoren", novi_status=st.value, promijenio_id=poslovodja.id, kreiran=kreiran + timedelta(hours=1)))
        rv.status = StatusVozila.u_radionici if st != StatusNaloga.otvoren else rv.status
        prvi = n.operacije[0].zadaci[0]
        if st == StatusNaloga.u_radu and u_tijeku_meh:
            m = u_tijeku_meh.pop()
            prvi.radnici[:] = [m]
            poc = sada - timedelta(minutes=rnd.randint(15, 110))
            prvi.zapoceto = poc
            dodaj(ZadatakRadnikVrijeme(zadatak_id=prvi.id, radnik_id=m.id, zapoceto=poc, utroseno_sek=rnd.randint(0, 3) * 900))
        elif st == StatusNaloga.ceka_dijelove:
            prvi.razlog_prekida, prvi.prekid_vrijeme = "dijelovi", sada - timedelta(hours=rnd.randint(3, 30))
            prvi.utroseno_sek = rnd.randint(20, 70) * 60
            zadaci_ceka.append((n, prvi))
        else:
            # otvoreni: zadaci čekaju mehaničara ili su predloženi
            if rnd.random() < 0.5:
                prvi.radnici[:] = []
                prvi.prijedlog_radnik_id = rnd.choice(meh[:5]).id
    db.flush()

    # --- Prijave vozača ---
    if vozac_korisnik:
        for opis, hit, dana in [
            ("Pali se lampica ABS na prikolici, povremeno.", Hitnost.srednja, 0),
            ("Kod kočenja vuče u lijevo.", Hitnost.visoka, 1),
            ("Ne radi grijanje u kabini (webasto).", Hitnost.niska, 2),
        ]:
            v, _ = rnd.choice(kamioni)
            dodaj(Prijava(vozilo_id=v.id, prijavio_id=vozac_korisnik.id, opis=opis, hitnost=hit,
                          status=StatusPrijave.nova, kreirana=sada - timedelta(days=dana, hours=rnd.randint(1, 6))))

    # --- Narudžbe dijelova (trazeno → naruceno → stiglo) ---
    for n, z in zadaci_ceka:
        kat = z.operacija.kategorija
        for sifra, kol in POSLOVI[kat][0][2][:2] or [(10101, 1)]:
            a = art[sifra]
            dodaj(NarudzbaDio(nalog_id=n.id, vozilo_gb=n.vozilo.gb, naziv=a[1], kataloski=a[2], kolicina=kol, jmj=a[3],
                              status="naruceno", trazio_id=poslovodja.id, trazeno=sada - timedelta(hours=26),
                              naruceno=sada - timedelta(hours=22), obradio_id=skladistar.id, zadatak_id=z.id,
                              dobavljac=rnd.choice(DOBAVLJACI), nacin=rnd.choice(["tel", "mail", "web"]), sifra=sifra,
                              rok=danas + timedelta(days=rnd.choice([0, 1, 2]))))
    statusi = ["trazeno"] * 5 + ["naruceno"] * 6 + ["stiglo"] * 8
    for i, st in enumerate(statusi):
        a = rnd.choice(ARTIKLI)
        n = rnd.choice(nalozi_aktivni) if rnd.random() < 0.7 else None
        tr = sada - timedelta(days=rnd.randint(0, 12), hours=rnd.randint(0, 8))
        dodaj(NarudzbaDio(
            nalog_id=n.id if n else None, vozilo_gb=(n.vozilo.gb if n else ""), skladiste=n is None,
            naziv=a[1], kataloski=a[2], kolicina=rnd.choice([1, 1, 2, 4]), jmj=a[3], status=st,
            trazio_id=rnd.choice([poslovodja, voditelj, skladistar]).id, trazeno=tr,
            naruceno=tr + timedelta(hours=3) if st != "trazeno" else None,
            stiglo=tr + timedelta(days=2) if st == "stiglo" else None,
            obradio_id=skladistar.id if st != "trazeno" else None,
            dobavljac=rnd.choice(DOBAVLJACI) if st != "trazeno" else None,
            nacin=rnd.choice(["tel", "mail", "wa", "web"]) if st != "trazeno" else None, sifra=a[0],
            rok=(danas + timedelta(days=rnd.randint(-2, 4))) if st == "naruceno" else None,
        ))

    # --- Primke (otpremnice dobavljača) ---
    for i in range(18):
        dan = danas - timedelta(days=rnd.randint(0, 88))
        stavke = []
        for a in rnd.sample(ARTIKLI, k=rnd.randint(2, 6)):
            kol = rnd.choice([1, 2, 2, 4, 6, 10]) if a[3] in ("kom", "set") else rnd.choice([20, 40, 60])
            if rnd.random() < 0.5:
                v, _ = rnd.choice(vozila)
                za = [{"gb": v.gb, "kolicina": kol}]
            else:
                za = [{"skladiste": True, "kolicina": kol}]
            stavke.append({"sifra": a[0], "artikl": a[1], "kataloski": a[2], "kolicina": kol, "jedinica": a[3],
                           "cijena": a[4], "za": za})
        dodaj(Primka(dobavljac=rnd.choice(DOBAVLJACI), broj_otpremnice=f"OTP-{dan.strftime('%y%m')}-{rnd.randint(100, 999)}",
                     datum=dan, stavke=stavke, apross_broj=rnd.randint(1200, 3000) if rnd.random() < 0.6 else None,
                     kreirao_id=skladistar.id, kreiran=_utc(dan, rnd.randint(8, 13))))

    # --- Dnevnik prikapčanja ---
    for i, (pv, _prv) in enumerate(prikljucna):
        t = _utc(pocetak + timedelta(days=rnd.randint(0, 10)), 7)
        while t.date() < danas - timedelta(days=2):
            k, _ = rnd.choice(kamioni)
            dodaj(DnevnikPrikapcanja(prikolica_gb=pv.gb, kamion_gb=k.gb, vozac=rnd.choice(VOZACI),
                                     vrsta=VrstaDogadaja.prikaceno, lokacija="Radiona", vrijeme=t, kreirao_id=poslovodja.id))
            t += timedelta(days=rnd.randint(6, 25), hours=rnd.randint(0, 6))
            if t.date() >= danas:
                break
            if rnd.random() < 0.6:
                dodaj(DnevnikPrikapcanja(prikolica_gb=pv.gb, kamion_gb=None, vrsta=VrstaDogadaja.otkaceno,
                                         lokacija=rnd.choice(["Parking radiona — istok", "Terminal Sesvete", "Radiona"]),
                                         vrijeme=t, kreirao_id=poslovodja.id))
                t += timedelta(days=rnd.randint(1, 6))

    # --- Gume (18.12.2026.): izmišljene marke; kamioni u radioni imaju i gume za zamjenu ---
    from .models import Guma, GumaDogadaj
    from .routers.gume import ZADANE_SHEME, _osovine, pozicije as _pozicije_guma
    dodaj(Korisnik(ime="Vulkanizer", korisnicko_ime=VULKANIZER, lozinka_hash=hash_meh, uloga=Uloga.radnik,
                   prijavljuje_se=False, moduli=["/gume"]))
    db.flush()
    id_u_radioni = {n.vozilo_id for n in db.query(Nalog).filter(
        Nalog.status.in_([StatusNaloga.u_radu, StatusNaloga.ceka_dijelove])).all()}
    u_radioni = [x for x in kamioni if x[0].id in id_u_radioni]
    broj_gume = [0]

    def guma(marka, model, dim, status, mm, prot=False, rv=None, poz=None, dana=0, km=None):
        broj_gume[0] += 1
        n = broj_gume[0]
        g = dodaj(Guma(broj=f"{4400 + n // 50} {1000 + (n * 73) % 9000:04d}", dimenzija=dim, marka=marka, model=model,
                       protektirana=prot, protektirana_puta=1 if prot else 0, dobavljac="Gume Centar d.o.o.",
                       cijena=298.0 if prot else 412.0, datum_primke=danas - timedelta(days=dana + 5),
                       status=status, gb=rv.gb if rv else None, pozicija=poz, dubina_mm=mm, kreirao_id=skladistar.id))
        db.flush()
        kad = _utc(danas - timedelta(days=dana + 5), 9)
        dodaj(GumaDogadaj(guma_id=g.id, vrsta="unos", autor="Vulkanizer", dubina_mm=16.0 if not prot else 14.5, kreiran=kad))
        if rv is not None:
            dodaj(GumaDogadaj(guma_id=g.id, vrsta="montaza", gb=rv.gb, pozicija=poz, km=km, km_izvor="gps" if km else None,
                              autor="Vulkanizer", kreiran=_utc(danas - timedelta(days=dana), 10)))
            if dana > 30:
                dodaj(GumaDogadaj(guma_id=g.id, vrsta="mjerenje", gb=rv.gb, pozicija=poz, dubina_mm=mm,
                                  km=(rv.km_trenutni - 1400) if rv.km_trenutni else None,
                                  km_izvor="gps" if rv.km_trenutni else None, autor="Vulkanizer",
                                  kreiran=_utc(danas - timedelta(days=rnd.randint(6, 20)), 11)))
        return g

    for i, (_v, rv) in enumerate(kamioni + prikljucna[:10]):
        je_prik = rv.kategorija != "kamion"
        poz_sve = [x for x in _pozicije_guma(_osovine(ZADANE_SHEME.get(rv.vrsta, "S,T")), 0)]
        dubine = [round(rnd.uniform(6.6, 14.2), 1) for _x in poz_sve]
        if rv.gb == GUME_GB:
            dubine[2], dubine[3] = 2.9, 5.4          # kamion pred radionom: jedna za zamjenu, jedna uskoro
        elif (_v, rv) in u_radioni[:2] or i % 6 == 4:
            dubine[rnd.randrange(len(dubine))] = round(rnd.uniform(3.4, 5.8), 1)
        elif i % 11 == 7:
            dubine[rnd.randrange(len(dubine))] = round(rnd.uniform(1.8, 2.8), 1)
        dana = rnd.randint(40, 380)
        km0 = (rv.km_trenutni - rnd.randint(18_000, 110_000)) if rv.km_trenutni else None
        for j, (poz, mm) in enumerate(zip(poz_sve, dubine)):
            if je_prik:
                marka, model, dim = ("Rekord", "R3", "385/65 R22.5")
            else:
                marka, model, dim = ("Trakon", "FS1" if j < 2 else "RD2", "315/80 R22.5")
            guma(marka, model, dim, "vozilo", mm, rv=rv, poz=poz, dana=dana, km=km0)
    for _i in range(6):
        guma("Nordgrip", "X-Line", "315/80 R22.5", "skladiste", 16.0, dana=rnd.randint(2, 20))
    for _i in range(4):
        guma("Rekord", "R3", "385/65 R22.5", "skladiste", 15.0, dana=rnd.randint(2, 20))
    for _i in range(3):
        guma("Rekord", "ReTread", "315/80 R22.5", "skladiste", 14.5, prot=True, dana=rnd.randint(2, 30))
    for _i in range(2):
        guma("Trakon", "RD2", "315/80 R22.5", "protektiranje", 3.6, dana=rnd.randint(10, 40))
    # Kompozicija pred radionom: šlepa prikopčana na kamion GUME_GB; jedna otkopčana u dvorištu.
    dodaj(DnevnikPrikapcanja(prikolica_gb=prikljucna[0][1].gb, kamion_gb=GUME_GB, vozac=VOZACI[0],
                             vrsta=VrstaDogadaja.prikaceno, lokacija="Radiona", vrijeme=sada - timedelta(hours=3),
                             kreirao_id=poslovodja.id))
    dodaj(DnevnikPrikapcanja(prikolica_gb=prikljucna[1][1].gb, kamion_gb=None, vrsta=VrstaDogadaja.otkaceno,
                             lokacija="Radiona", vrijeme=sada - timedelta(hours=2), kreirao_id=poslovodja.id))

    # --- Evidencija radnog vremena ---
    for m in meh:
        for d in _radni_dani(danas - timedelta(days=60), danas - timedelta(days=1)):
            if rnd.random() < 0.05:
                dodaj(EvidencijaRV(korisnik_id=m.id, datum=d, kod=rnd.choice(["GO", "BO"]), kreirao_id=skladistar.id))
                continue
            dulje = rnd.random() < 0.2
            dodaj(EvidencijaRV(korisnik_id=m.id, datum=d, od="07:00", do="16:30" if dulje else "15:00",
                               redovni=8.0, prekovremeni=1.5 if dulje else 0.0, kreirao_id=skladistar.id))

    # --- Testovi kočnica (valjci) ---
    uredjaj = dodaj(CartecUredjaj(naziv="Valjci — računalo u radioni", token_hash=secrets.token_hex(32), odobren=True,
                                  zadnji_kontakt=sada - timedelta(minutes=5), verzija="3.0"))
    db.flush()
    for i in range(12):
        v, _ = rnd.choice(vozila)
        t0 = _utc(danas - timedelta(days=rnd.randint(0, 40)), rnd.randint(8, 14), rnd.randint(0, 59))
        tk = dodaj(TestKocnica(uredjaj_id=uredjaj.id, sesija=f"demo-{i}", pocetak=t0, kraj=t0 + timedelta(minutes=9),
                               status="vezan", gb=v.gb, poveznica=secrets.token_urlsafe(10)))
        db.flush()
        for os_ in (1, 2, 3):
            for vrsta in ("radna", "parkirna"):
                if vrsta == "parkirna" and os_ == 1:
                    continue
                l_ = rnd.randint(18_000, 42_000)
                d_ = int(l_ * rnd.uniform(0.62, 1.0)) if rnd.random() < 0.25 else int(l_ * rnd.uniform(0.86, 1.0))
                razl = round(abs(l_ - d_) / max(l_, d_) * 100, 1)
                dodaj(MjerenjeOsovine(test_id=tk.id, otisak=secrets.token_hex(16), osovina=os_, vrsta=vrsta,
                                      vrijeme=t0 + timedelta(minutes=os_ * 2), sila_lijevo=l_, sila_desno=d_,
                                      razlika_pct=razl, tezina=rnd.randint(4000, 9000)))

    # --- Skladište: regali + inventura ---
    regali = []
    for i in range(6):
        regali.append(dodaj(SkladisteRegal(oznaka=f"R{i + 1}", opis=["Filteri i ulja", "Kočnice", "Ovjes",
                                                                    "Elektrika", "Hidraulika", "Razno"][i],
                                           x=0.6 if i < 3 else 4.0, z=2.0 + (i % 3) * 3.5, sirina=2.0, police=5,
                                           okrenut="E" if i < 3 else "W", vrsta="metal", izmijenio=skladistar.ime)))
    db.flush()
    for a in ARTIKLI:
        rg = regali[min(5, (a[0] // 100) % 100 - 1)] if (a[0] // 100) % 100 - 1 < 6 else regali[5]
        dodaj(InventuraStavka(sifra=a[0], naziv=a[1], kataloski=a[2], jmj=a[3], regal_id=rg.id, polica=rnd.randint(1, 5),
                              kolicina=rnd.choice([0, 1, 2, 3, 4, 6, 8, 12, 20]) if a[3] != "l" else rnd.choice([20, 60, 120]),
                              upisao=skladistar.ime))

    # --- Alat ---
    for naziv in ("Izvlakač glavčine", "Moment ključ 100–800 Nm", "Dijagnostički uređaj", "Hidraulična preša 20 t", "Set za klimu"):
        dodaj(SpecijalniAlat(naziv=naziv, aktivan=True, kreirao=skladistar.ime))
    db.flush()
    sa = db.query(SpecijalniAlat).all()
    dodaj(SpecijalniAlatPosudba(alat_id=sa[0].id, radnik_id=meh[1].id, radnik_ime=meh[1].ime, uzeto=sada - timedelta(hours=3),
                                upisao_uzeto=skladistar.ime))
    dodaj(SpecijalniAlatPosudba(alat_id=sa[2].id, radnik_id=meh[2].id, radnik_ime=meh[2].ime, uzeto=sada - timedelta(days=1, hours=2),
                                vraceno=sada - timedelta(days=1), upisao_uzeto=skladistar.ime, upisao_vraceno=skladistar.ime))
    for m, alat in zip(meh, ["Udarni odvijač aku", "Garnitura nasadnih ključeva", "Multimetar", "Aparat za varenje",
                             "Kutna brusilica", "Hidraulični podizač 20 t"]):
        dodaj(AlatRadnika(radnik_id=m.id, radnik_ime=m.ime, naziv=alat, kolicina=1,
                          datum_zaduzenja=danas - timedelta(days=rnd.randint(10, 80)), zaduzio=skladistar.ime))

    # --- Štete, slobodni vozači ---
    for opis, iznos in [("Oštećen stražnji blatobran pri vožnji unatrag", 180.0), ("Napuknut retrovizor desno", 240.0)]:
        v, _ = rnd.choice(kamioni)
        dodaj(Steta(vozilo_id=v.id, opis=opis, procjena=iznos, obrazlozenje="Procjena prema cijeni dijela i 1 h rada.",
                    stavke=[{"naziv": opis.split(" pri")[0], "cijena": iznos}], kreirao_id=voditelj.id,
                    kreiran=sada - timedelta(days=rnd.randint(2, 30))))
    k7 = kamioni[7][0]
    dodaj(SlobodanVozac(vozac=kamioni[7][1].vozac or VOZACI[0], gb=k7.gb, razlog="POPRAVAK", datum_od=danas - timedelta(days=1),
                        datum_do=danas + timedelta(days=2), napomena="Kamion u radioni", aktivan=True, autor=poslovodja.ime))

    # --- gotova vozila koja čekaju preuzimanje (3D radiona, razina „Dvorište"; 16.12.2026.) ---
    # Tri naloga zatvorena zadnji radni dan, za vozila koja nemaju otvoren nalog. Vlastiti generator
    # slučajnih brojeva i tek na kraju punjenja — svi ostali demo podaci ostaju isti kao prije.
    rnd = random.Random(1612)
    zadnji_radni = danas - timedelta(days=1)
    while zadnji_radni.weekday() >= 5:
        zadnji_radni -= timedelta(days=1)
    slobodna = [x for x in vozila if x[0].id not in zauzeti]
    for (v, _rv), kat in zip(slobodna[1::5][:3], ["SERVIS", "ELEKTRIKA", "PNEUMATIKA"]):
        n, kreiran = novi_nalog(zadnji_radni, v, [kat], StatusNaloga.zatvoren)
        zadnji = dodaj_operacije(n, [kat], kreiran, True, zadnji_radni)
        n.zatvoren = zadnji + timedelta(minutes=25)
        n.azuriran = n.zatvoren
        dodaj(PovijestStatusa(nalog_id=n.id, stari_status="u_radu", novi_status="gotov", promijenio_id=voditelj.id, kreiran=zadnji))
        dodaj(PovijestStatusa(nalog_id=n.id, stari_status="gotov", novi_status="zatvoren", promijenio_id=voditelj.id, kreiran=n.zatvoren))

    # €/norma-sat izravno (kalibracija u norme.py se vrti samo jednom po disku, pa je
    # nakon dnevnog reseta ne bi bilo → „Moj učinak" bi pokazivao 0 €).
    dodaj(Postavka(kljuc="eur_po_normi", vrijednost="12.50"))
    dodaj(Postavka(kljuc="demo_napunjeno", vrijednost=danas.isoformat()))
    db.commit()
    log.warning("DEMO: baza napunjena (%s).", brojac)
    return brojac


def treba_osvjeziti(db: Session) -> bool:
    from .models import Korisnik, Postavka
    if db.query(Korisnik).count() == 0:
        return True
    p = db.get(Postavka, "demo_napunjeno")
    return not p or p.vrijednost != date.today().isoformat()


def resetiraj() -> dict:
    """Obriši SVE iz demo baze i napuni ispočetka (samo DEMO!)."""
    from .config import settings
    from .database import Base, SessionLocal, engine
    from .migrate import migrate
    if not settings.demo:
        raise RuntimeError("Reset je dopušten SAMO na demo instanci (DEMO=1).")
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    migrate(engine)
    with SessionLocal() as db:
        rez = napuni(db)
        from .norme import seed_norme, uskladi_norme
        seed_norme(db)
        uskladi_norme(db)
    return rez


# --- Lažni GPS za kartu radione ----------------------------------------------------------
_MJESTA = [("Sesvete", 45.83, 16.11), ("Dugo Selo", 45.81, 16.24), ("Velika Gorica", 45.71, 16.07),
           ("Karlovac", 45.49, 15.55), ("Varaždin", 46.31, 16.34), ("Bjelovar", 45.90, 16.84),
           ("Slavonski Brod", 45.16, 18.02), ("Rijeka", 45.33, 14.44), ("Graz", 47.07, 15.44),
           ("Ljubljana", 46.06, 14.51), ("Osijek", 45.55, 18.69), ("Sisak", 45.47, 16.38)]


def osvjezi_gps() -> None:
    """Postavi izmišljene pozicije kamiona u keš Flota modula (bez ikakve mreže)."""
    from . import flota
    from .database import SessionLocal
    from .models import Nalog, RegistarVozila, StatusNaloga
    rnd = random.Random(int(datetime.now(timezone.utc).timestamp() // 60))
    sada = datetime.now(timezone.utc).isoformat()
    poz = {}
    with SessionLocal() as db:
        u_radioni = {n.vozilo.gb for n in db.query(Nalog).filter(Nalog.status.in_(
            [StatusNaloga.u_radu, StatusNaloga.ceka_dijelove])).all() if n.vozilo}
        for i, r in enumerate(db.query(RegistarVozila).filter(RegistarVozila.kategorija == "kamion").all()):
            if r.gb == GUME_GB:      # ekran Gume: ovaj kamion je uvijek najbliži (točno pred radionom)
                lat, lon, mj, motor, brz = RADIONA_LAT, RADIONA_LON, "Radiona", False, 0
            elif r.gb in u_radioni:
                lat, lon, mj, motor, brz = RADIONA_LAT + rnd.uniform(-.0006, .0006), RADIONA_LON + rnd.uniform(-.0008, .0008), "Radiona", False, 0
            else:
                ime, la, lo = _MJESTA[(i * 7) % len(_MJESTA)]
                motor = rnd.random() < 0.6
                lat, lon, mj, brz = la + rnd.uniform(-.05, .05), lo + rnd.uniform(-.05, .05), ime, (rnd.randint(55, 85) if motor else 0)
            poz[r.gb] = {"lat": lat, "lon": lon, "brzina": brz, "vrijeme": sada, "zastarjelo": False,
                         "smjer": rnd.randint(0, 359), "motor": motor, "registracija": r.registracija, "mjesto": mj,
                         "odometar": r.km_trenutni}
            if r.vozac:
                flota._vozaci_kes[r.gb] = (10**12, r.vozac)   # „zadnji vozač" — nikad ne istječe
    flota._zabiljezi(poz, None)


async def petlja() -> None:
    """Demo pozadina: svake minute lažni GPS; jednom dnevno svježi podaci (reset)."""
    while True:
        try:
            from .database import SessionLocal
            with SessionLocal() as db:
                osvjezi = treba_osvjeziti(db)
            if osvjezi:
                await asyncio.to_thread(resetiraj)
            await asyncio.to_thread(osvjezi_gps)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("DEMO petlja: %s", e)
        await asyncio.sleep(60)


if __name__ == "__main__":  # python -m app.demo reset
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "reset":
        print(resetiraj())
    else:
        print("Upotreba: DEMO=1 python -m app.demo reset")
