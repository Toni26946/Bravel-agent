"""Dispečer zadataka mehaničaru — login-less poveznica (za WhatsApp).

Vlasnik (AI Poslovođa) generira/gasi poveznicu po mehaničaru; mehaničar je
otvori na mobitelu BEZ prijave i radi sa 3 gumba (Počinjem / Gotovo /
Nemam dijelova). Stranica pokazuje SAMO vozilo, opis i cijenu po normi.

Sigurnost:
- tajni `token` u poveznici (vrijedi samo za njegove zadatke),
- veže se na PRVI uređaj koji je otvori; drugi uređaj → „nije za tebe" + revizija,
- `aktivan` → voditelj jednim klikom ugasi sve poveznice mehaničara,
- bilježi se zadnje korištenje (kad / s kojeg uređaja).

Slanje WhatsApp poruke je POSEBNO i gateano (vidi dispecer_slanje / whatsapp.py) —
ovdje se NIŠTA ne šalje; ovo je samo stranica + akcije.
"""
import logging
import re
import secrets
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import flota, norme
from ..auth import zahtijevaj_plan_pristup, zahtijevaj_uloge
from ..database import get_db
from ..models import (Fotografija, Korisnik, MehanicarLink, Nalog, NormaPosla, Operacija,
                      StatusNaloga, Uloga, Vozilo, Zadatak)
from ..poruke import jezik_od, normaliziraj, tekst
from ..push import obavijesti_korisnika, obavijesti_ulogu
from .nalozi import (_auto_status_naloga, _pokreni_mjerac, _svi_radnici_gotovi, _zatvori_kao_nije_gotovo,
                     _zaustavi_mjerac, _zavrsi_radnika, dio_zavrsen, nalog_eager, servis_odradjen,
                     zaustavi_samo_radnike)
from .plan import _AKTIVNI, _SKRIVENI_GB, _gb, _plan_status

log = logging.getLogger("dispecer")
router = APIRouter(prefix="/dispecer", tags=["dispecer"])
page_router = APIRouter()
_samo_vlasnik = zahtijevaj_plan_pristup()   # vlasnik ILI tko ima modul '/plan'
_skladiste = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)


def _izvuci_dio(opis: str | None) -> str | None:
    """Izvuci naziv naručenog dijela iz opisa (upisao mehaničar: '[naručen dio: …]')."""
    m = re.search(r"\[naručen dio:\s*(.*?)\]", opis or "")
    return m.group(1).strip() if m else None


def opis_s_operacijom(kategorija: str | None, opis: str | None) -> str:
    """Opis zadatka s nazivom operacije ispred (npr. „Kočnice 3. osovina – lijevi kotač
    blokira"). Mehaničar je prije dobivao samo opis, pa nije znao na kojoj je osovini
    (WhatsApp prijava #298). „RAZNO" i naziv koji je već u opisu se ne ponavljaju."""
    op = (kategorija or "").strip()
    opis = (opis or "").strip()
    if not op or op.upper() == "RAZNO" or op.lower() in opis.lower():
        return opis
    return f"{op} – {opis}" if opis else op


def osiguraj_link(db: Session, radnik_id: int) -> MehanicarLink:
    """Dohvati aktivnu poveznicu mehaničara ili je stvori (bez diranja vezanog uređaja
    ako već postoji aktivna). Koristi se pri slanju iz Plana."""
    link = db.query(MehanicarLink).filter(MehanicarLink.radnik_id == radnik_id).first()
    if link and link.aktivan:
        return link
    token = secrets.token_urlsafe(24)
    if link:
        link.token = token
        link.aktivan = True
        link.uredjaj = None
        link.zadnje_koristeno = None
        link.zadnji_uredjaj = None
    else:
        link = MehanicarLink(radnik_id=radnik_id, token=token, aktivan=True)
        db.add(link)
    db.flush()
    return link


def posalji_poveznicu(db: Session, radnik: Korisnik, gb: str, opis: str, base_url: str,
                      poruka_override: str | None = None, link_suffix: str = "",
                      broj_override: str | None = None) -> dict:
    """Pošalji login-less poveznicu mehaničaru preko bravel-agenta (predložak
    `poruka_dispecera`). GATED — ništa se ne šalje osim ako je izričito upaljeno:
    - `dispecer_wa_on` mora biti True i bravel-agent URL/ključ postavljeni,
    - ako je `dispecer_test_broj` postavljen → SVE ide samo na taj broj (test),
    - inače se broj mehaničara povlači iz IMENIKA (Flota OS = izvor istine) po
      imenu; bez broja u imeniku → ne šalje se. `dispecer_wa_imena` (ako je
      postavljena) dodatno ograničava slanje na navedena imena (kill-switch za test).
    `poruka_override` (s {url}) i `link_suffix` (npr. "?kraj=1") za posebne poruke
    (kraj smjene). Nikad ne prekida tok dodjele — na grešci vrati {poslano:False}.
    """
    from ..config import settings
    if not (settings.dispecer_wa_on and settings.bravel_agent_url and settings.bravel_agent_kljuc):
        return {"poslano": False, "razlog": "slanje isključeno"}
    link = osiguraj_link(db, radnik.id)
    url = f"{base_url.rstrip('/')}/z/{link.token}{link_suffix}"
    # Meta pravilo: parametar predloška bez novih redova/tabova
    sadrzaj = (poruka_override.format(url=url) if poruka_override
               else f"{tekst(jezik_od(radnik), 'wa_novi_zadatak', gb=gb, opis=opis)} {url}")
    poruka = " ".join(sadrzaj.split())[:900]
    test = (broj_override or settings.dispecer_test_broj or "").strip()   # broj_override = proba vlasniku
    body = {"poruka": poruka}
    if test:
        body["vozac"] = "test"
        body["broj"] = test
    else:
        # (opcionalno) kill-switch imena za vrijeme testa; prazno = svi mehaničari iz imenika
        imena = {x.strip().lower() for x in (settings.dispecer_wa_imena or "").split(",") if x.strip()}
        if imena and (radnik.ime or "").strip().lower() not in imena:
            log.info("Dispečer: %s nije na allowlisti (DISPECER_WA_IMENA) — ne šaljem", radnik.ime)
            return {"poslano": False, "razlog": "mehaničar nije na allowlisti"}
        # Broj iz IMENIKA (Flota OS) po imenu — samo imena s jednim jednoznačnim brojem.
        from .. import imenik
        zapis = imenik.brojevi_po_imenu((imenik.dohvati().get("zapisi")) or []).get(imenik.kljuc_imena(radnik.ime))
        if not zapis or not zapis.get("broj"):
            log.info("Dispečer: %s nema broj u imeniku — ne šaljem", radnik.ime)
            return {"poslano": False, "razlog": "mehaničar nema broj u imeniku"}
        body["vozac"] = radnik.ime
        body["broj"] = zapis["broj"]
    try:
        import httpx
        r = httpx.post(
            f"{settings.bravel_agent_url.rstrip('/')}/api/vozac/nalog",
            json=body, headers={"X-Api-Key": settings.bravel_agent_kljuc}, timeout=10,
        )
        ok = False
        try:
            ok = r.status_code < 300 and bool(r.json().get("ok"))
        except Exception:
            ok = False
        if not ok:
            log.warning("Dispečer slanje nije uspjelo (%s): %s", r.status_code, r.text[:200])
        return {"poslano": ok}
    except Exception as e:  # mreža/konfiguracija — ne ruši dodjelu
        log.warning("Dispečer slanje iznimka: %s", e)
        return {"poslano": False, "razlog": str(e)}


# --- pomoćno ---------------------------------------------------------------
def _link(db: Session, token: str) -> MehanicarLink | None:
    return (
        db.query(MehanicarLink)
        .filter(MehanicarLink.token == token, MehanicarLink.aktivan.is_(True))
        .first()
    )


def _provjeri_uredjaj(db: Session, link: MehanicarLink, uredjaj: str, jezik: str | None = None) -> None:
    """Prihvati uređaj — uređaj se NE blokira (odluka Tonija 05.11.2026.).

    Prije se poveznica tvrdo vezala na prvi uređaj (drugi → „nije za tebe"). Ali
    WhatsApp-ov interni preglednik ne pamti localStorage pa otisak uređaja varira
    između otvaranja i legitiman mehaničar bi naizmjence dobivao 403 (vidljivo u
    logu: ista poveznica 200→403→200). Token je ionako tajna poveznica samo za
    njegove zadatke, a voditelj je gasi jednim klikom (kill-switch). Zato prvi
    uređaj samo zapamtimo radi revizije; drugi uređaj javimo voditelju TEK ako je
    poveznica dulje mirovala (da variranje otiska ne zasipa obavijestima), ali rad
    NE prekidamo."""
    uredjaj = (uredjaj or "").strip()[:80]
    if not uredjaj:
        raise HTTPException(status_code=400, detail=tekst(jezik, "nema_uredjaja"))
    sad = datetime.now(timezone.utc)
    if link.uredjaj is None:
        link.uredjaj = uredjaj   # prvi uređaj — zapamti za reviziju
    elif link.uredjaj != uredjaj:
        zk = link.zadnje_koristeno
        if zk is not None and zk.tzinfo is None:
            zk = zk.replace(tzinfo=timezone.utc)
        if zk is None or (sad - zk) > timedelta(hours=12):
            obavijesti_ulogu(
                db, Uloga.voditelj, "Poveznica s drugog uređaja",
                f"{link.radnik.ime}: poveznica otvorena s drugog uređaja", url="/plan",
            )
    link.zadnje_koristeno = sad
    link.zadnji_uredjaj = uredjaj


def _red(db: Session, radnik: Korisnik) -> list[tuple[Nalog, object, Zadatak]]:
    """Mehaničarev red nezavršenih zadataka, po redoslijedu iz plana.
    Preskače zadatke koji čekaju dijelove (nisu spremni za rad)."""
    out = []
    # Eager-load (vozilo, operacije→zadaci→radnici/vremena) — bez ovoga je na Postgresu
    # svaki pristup lazy vezi novi upit (N+1), pa akcija mehaničara zna zapeti par sekundi.
    for n in db.query(Nalog).options(*nalog_eager()).filter(Nalog.status.in_(_AKTIVNI)).all():
        if _gb(n) in _SKRIVENI_GB:
            continue
        for op in n.operacije:
            for z in op.zadaci:
                if z.gotovo:
                    continue
                if not any(r.id == radnik.id for r in z.radnici):
                    continue
                # Operacija s 2+ radnika: ako je OVAJ radnik svoj dio već završio (čeka
                # drugoga), ne prikazuj mu je više — vidi je samo onaj tko još nije gotov.
                # (Zastarjela oznaka bez kolege u poslu se ne broji — vidi dio_zavrsen.)
                if dio_zavrsen(z, radnik.id):
                    continue
                out.append((n, op, z))

    return slozi_red(out, radnik.id)


# --- Redoslijed zadataka mehaničara ----------------------------------------
# Svaki zadatak ima KLJUČ REDA: ručni (red_ruc, postavlja se strelicom/povlačenjem SAMO
# za pomaknutu karticu) ili osnovni po prioritetu naloga. Manji ključ = ranije.
# Prioritet 1 = 0, prioritet 2 = 1000, …; nalozi izvan liste prioriteta iza svih
# (10 000 000 + redoslijed plana × 1000). Razmak 1000 ostavlja mjesta ručnim pomacima.
KORAK_REDA = 1000
_BEZ_PRIORITETA = 10 ** 7


def osnovni_kljuc(n: Nalog) -> int:
    if n.prioritet_rang is not None:
        return n.prioritet_rang * KORAK_REDA
    rang = n.plan_rang if n.plan_rang is not None else 9999
    return _BEZ_PRIORITETA + rang * KORAK_REDA


def kljuc_reda(n: Nalog, z: Zadatak) -> int:
    return z.red_ruc if z.red_ruc is not None else osnovni_kljuc(n)


def radi_na(z: Zadatak, radnik_id: int) -> bool:
    """Teče li OVOM mehaničaru mjerač na zadatku. Kod operacije s 2+ radnika gleda se
    njegov vlastiti mjerač — ako radi drugi, njemu to nije „u tijeku"."""
    zr = next((v for v in z.vremena if v.radnik_id == radnik_id), None)
    if zr is not None:
        return zr.zapoceto is not None
    return z.zapoceto is not None and len(z.radnici) <= 1


BLIZU_M = 200   # isto kao kartica Radnici: vozilo dalje od 200 m (GPS) = nije u radioni


def faza_zadatka(n: Nalog, z: Zadatak, radnik_id: int) -> int:
    """0 = on radi (uvijek prvi), 1 = HITNO, 2 = ostalo, 3 = vozilo daleko od radione
    (GPS > 200 m; radniku u Bad Sodenu > 50 km od Bad Sodena), 4 = odgođeno (nema dijelova / nedostupan) → na kraj, ali OSTAJE u
    planu. Isto kao kartica Radnici. Mehaničar ne vidi da je hitno."""
    if radi_na(z, radnik_id):
        return 0
    if z.razlog_prekida in ("dijelovi", "nedostupan"):
        return 4
    if n.plan_hitno:
        return 1
    # GPS zna pokazati krivu poziciju (WhatsApp #587): ručna oznaka „u radioni" ima prednost.
    if getattr(n, "u_radioni_rucno", False):
        return 2
    # Radnik sa statusom 🏭 Bad Soden (#573) radi u radioni Bad Soden: za njega je vozilo
    # „u radioni" kad je do 50 km od Bad Sodena, ne od Vrbovca (WhatsApp #585, GB 445).
    from ..auto_popuni import BAD_SODEN, BAD_SODEN_M, VRSTA_BAD_SODEN
    r = next((x for x in z.radnici if x.id == radnik_id), None)
    if r is not None and r.odsutnost_vrsta == VRSTA_BAD_SODEN:
        try:
            d = flota.udaljenost_od_tocke(_gb(n), *BAD_SODEN)
        except Exception:  # noqa: BLE001
            d = None
        return 3 if (d is not None and d > BAD_SODEN_M) else 2
    try:
        d = flota.udaljenost_od_radione(_gb(n))
    except Exception:  # noqa: BLE001
        d = None
    return 3 if (d is not None and d > BLIZU_M) else 2


def slozi_red(stavke: list, radnik_id: int, bez_pina: bool = False) -> list:
    """Složi (nalog, op, zadatak) za mehaničara: u tijeku → hitno → ostalo → odgođeno;
    unutar hitnog/ostalog po ključu reda (ručni pomak ili prioritet). Ako ne radi ništa,
    POSLANI zadatak („čeka potvrdu" — onaj koji vidi na mobitelu) ostaje prvi, da mu se
    ne promijeni pod prstom (ručni pomak ga mijenja i šalje novu poruku)."""
    def _ts(dt):
        if dt is None:
            return 0.0
        return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).timestamp()

    def kljuc(t):
        n, _op, z = t
        f = faza_zadatka(n, z, radnik_id)
        if f == 4:   # najstarije odgođeno se prvo vrati
            return (f, _ts(z.prekid_vrijeme), z.id)
        return (f, kljuc_reda(n, z), z.id)

    red = sorted(stavke, key=kljuc)
    if bez_pina or not red:
        return red
    f0 = faza_zadatka(red[0][0], red[0][2], radnik_id)
    if f0 not in (1, 2):
        return red   # radi nešto (ili samo odgođeni) → nema zaključanog
    pin = next((t for t in red if faza_zadatka(t[0], t[2], radnik_id) == f0
                and t[2].ceka_potvrdu and not t[2].zapoceto), None)
    if pin is None:
        return red
    return [pin] + [t for t in red if t is not pin]


def kljuc_izmedu(prije: int | None, poslije: int | None) -> int:
    """Ključ za karticu ubačenu između dvije (ručni pomak)."""
    if prije is None and poslije is None:
        return 0
    if prije is None:
        return poslije - KORAK_REDA
    if poslije is None:
        return prije + KORAK_REDA
    if poslije - prije >= 2:
        return (prije + poslije) // 2
    return prije   # nema mjesta (rijetko) — izjednači s prethodnim


def _cijena(db: Session, kategorija: str | None) -> dict | None:
    kat = norme.norm_kat(kategorija)
    if not kat:
        return None
    nm = db.query(NormaPosla).filter(NormaPosla.kategorija == kat).first()
    if not nm or not nm.norma_min:
        return None
    try:
        eur = float(norme.get_postavka(db, norme.KLJUC_EUR) or 0)
    except (TypeError, ValueError):
        eur = 0.0
    iznos = round(nm.norma_min * eur / 60.0, 2) if eur > 0 else None
    return {"norma_min": nm.norma_min, "eur": iznos}


def _je_popisni(radnik: Korisnik) -> bool:
    """Radnik koji radi s POPISOM umjesto reda jedan-po-jedan (pregledar — ne prijavljuje
    se u portal). Njegovi poslovi (periodički, taho, PP, registracija, baždar) čekaju
    termine/vozila pa ih ne može slijedno 'završavati' — treba vidjeti SVE i kvačicom
    označiti što je gotovo. Inače bi ga red vrtio u krug (nije gotovo → drugi → opet isti)."""
    return not radnik.prijavljuje_se


_ROK_RE = re.compile(r"rok\s+(\d{1,2})\.(\d{1,2})\.(\d{4})")


def _rok_stavke(db: Session, gb: str, opis: str | None, kategorija: str | None) -> date | None:
    """Rok provjere: prvo iz opisa ('… — rok DD.MM.YYYY'), zatim iz registra vozila
    (za ručne stavke bez upisanog roka). None ako se ne zna."""
    m = _ROK_RE.search(opis or "")
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    from .. import pregledi_auto as pa
    from ..models import RegistarVozila
    r = db.query(RegistarVozila).filter(RegistarVozila.gb == gb).first()
    if r is None and gb:
        g = gb.lstrip("0") or gb
        r = db.query(RegistarVozila).filter(RegistarVozila.gb == g).first()
    if r is not None:
        kat = (kategorija or "").upper()
        for vk, _o, fn in pa.VRSTE:
            if vk == kat:
                try:
                    return fn(r)
                except Exception:  # noqa: BLE001
                    return None
    return None


def _popis(db: Session, radnik: Korisnik) -> list[dict]:
    """Svi njegovi nezavršeni zadaci kao popis (za pregledara), sortirano po roku —
    najbliži gore; stavke bez poznatog roka idu na dno."""
    stavke = []
    for n, op, z in _red(db, radnik):
        voz = n.vozilo
        vozilo = " ".join(x for x in [(voz.marka if voz else None), (voz.model if voz else None)] if x)
        gb = _gb(n)
        rok = _rok_stavke(db, gb, z.opis, op.kategorija)
        stavke.append({
            "zadatak_id": z.id, "gb": gb,
            "vozilo": vozilo or (n.naslov or ""),
            "reg": (voz.registracija if voz else "") or "",
            "opis": z.opis, "kategorija": op.kategorija,
            "rok": rok.strftime("%d.%m.%Y") if rok else None,
            "_rok": rok,
        })
    stavke.sort(key=lambda s: (s["_rok"] or date.max, s["gb"]))
    for s in stavke:
        s.pop("_rok", None)
    return stavke


def _stanje_za_radnika(z: Zadatak, radnik_id: int) -> str:
    """Stanje zadatka kako ga vidi OVAJ mehaničar. Na operaciji s 2+ radnika mjerač
    kolege nije njegov: prije je vidio „▶ mjerač radi" i nije imao tipku „Počinjem",
    pa se nije mogao prijaviti (Ronquillo + Ankudy, GB 307, 23.11.2026.)."""
    s = _plan_status(z)
    if s == "radu" and not radi_na(z, radnik_id):
        return "ceka" if z.ceka_potvrdu else ("pauza" if (z.utroseno_sek or 0) > 0 else "plan")
    return s


def _stanje(db: Session, radnik: Korisnik) -> dict:
    # Pregledar: popis svih pregleda s kvačicom (ne red jedan-po-jedan).
    if _je_popisni(radnik):
        return {"pregledar": True, "ime": radnik.ime, "popis": _popis(db, radnik)}
    red = _red(db, radnik)
    if not red:
        return {"nema": True, "ime": radnik.ime, "opci_radovi": OPCI_RADOVI}
    n, op, z = red[0]
    voz = n.vozilo
    vozilo = " ".join(x for x in [(voz.marka if voz else None), (voz.model if voz else None)] if x)
    if _je_gb_radiona(_gb(n)):
        vozilo = NAZIV_RADIONA   # GB 400 nije vozilo nego opći radovi radione (#480)
    return {
        "ime": radnik.ime,
        "zadatak_id": z.id,
        "gb": _gb(n),
        "vozilo": vozilo or (n.naslov or ""),
        "reg": (voz.registracija if voz else "") or "",
        "opis": z.opis,
        "kategorija": op.kategorija,
        "cijena": _cijena(db, op.kategorija),
        "stanje": _stanje_za_radnika(z, radnik.id),   # ceka | radu | pauza | plan
        "preostalo": max(0, len(red) - 1),
        # Udaljenost vozila od radione (m) — za gumb „Nedostupan". None za prikolice (nemaju GPS).
        "udaljenost_m": flota.udaljenost_od_radione(_gb(n)),
        "odgodjeno": z.razlog_prekida in ("dijelovi", "nedostupan"),
        # 📺 Upute iz videa — samo gotove (obrada/greška mehaničaru ništa ne znače)
        "video": _video(z),
        # 🏭 Opći radovi radione (GB 400) — radnik sam odabere posao i pokrene vrijeme (#480)
        "opci_radovi": OPCI_RADOVI,
    }


def _video(z: Zadatak) -> dict | None:
    from .. import video_upute
    u = z.video_uputa
    if u is None or u.status != "gotovo":
        return None
    d = video_upute.za_prikaz(u)
    # Samo upute provjerene za OVAJ kamion (stare bez provjere vozila se ne prikazuju).
    if not (d.get("upute") or {}).get("odgovara"):
        return None
    return {"video_id": d["video_id"], "url": d["url"], "upute": d.get("upute")}


def provjeri_zalihu(db: Session, radnik: Korisnik) -> None:
    """Zaliha zadataka 'u pripremi' po mehaničaru: čim krene raditi zadatak iz
    pripreme i ostane manje od `dispecer_zaliha` nezapočetih u redu → obavijest
    poslovođi (voditelju) da dopuni. Zove se pri startu zadatka."""
    from ..config import settings
    prag = max(0, settings.dispecer_zaliha)
    if prag <= 0:
        return
    cekaju = sum(1 for (_n, _op, z) in _red(db, radnik) if z.zapoceto is None)
    if cekaju < prag:
        obavijesti_ulogu(
            db, Uloga.voditelj, "Dopuni zadatke",
            f"{radnik.ime}: još {cekaju} u redu — dodijeli mu zadatke", url="/plan",
        )


# --- mehaničar: token akcije (BEZ prijave) ---------------------------------
class UredjajIn(BaseModel):
    uredjaj: str
    jezik: str | None = None   # jezik odabran na stranici (HR/EN/UK)


class DijeloviIn(BaseModel):
    uredjaj: str
    jezik: str | None = None
    naziv: str | None = None
    fotografije: list[str] = []   # web putanje slika dijela (poslikane na stranici)


def _ucitaj(db: Session, token: str, uredjaj: str, jezik: str | None = None) -> MehanicarLink:
    link = _link(db, token)
    if not link:
        raise HTTPException(status_code=404, detail=tekst(jezik, "poveznica_ne_vrijedi"))
    _provjeri_uredjaj(db, link, uredjaj, jezik)
    # Jezik odabran na stranici pamti se uz mehaničara — WhatsApp/push mu idu na tom jeziku.
    if jezik and link.radnik is not None and normaliziraj(jezik) != (link.radnik.jezik or "hr"):
        link.radnik.jezik = normaliziraj(jezik)
    return link


@router.post("/z/{token}/stanje")
def z_stanje(token: str, p: UredjajIn, db: Session = Depends(get_db)):
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    db.commit()
    from ..auto_popuni import popuni_tiho
    popuni_tiho(db)   # otvorio poveznicu bez posla → možda ga čeka nešto iz plana
    rez = _stanje(db, link.radnik)
    # 🚚 WhatsApp #1017: vozilo na kojem je zadnji radio napustilo je radionu → skočni prozor.
    try:
        from .. import izlazak_obavijest
        rez["izlazak"] = izlazak_obavijest.za_korisnika(db, link.radnik_id)
    except Exception:  # noqa: BLE001 — prozor ne smije srušiti stranicu mehaničara
        rez["izlazak"] = []
    db.commit()
    return rez


class IzlazakIn(BaseModel):
    uredjaj: str
    jezik: str | None = None
    id: int


@router.post("/z/{token}/izlazak-zatvori")
def z_izlazak_zatvori(token: str, p: IzlazakIn, db: Session = Depends(get_db)):
    """Mehaničar je zatvorio skočni prozor „vozilo je napustilo radionu" (#1017)."""
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    from .. import izlazak_obavijest
    izlazak_obavijest.zatvori(db, link.radnik_id, p.id)
    db.commit()
    return {"ok": True}


@router.post("/z/{token}/pocinjem")
def z_pocinjem(token: str, p: UredjajIn, db: Session = Depends(get_db)):
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    red = _red(db, link.radnik)
    if not red:
        db.commit()
        return {"nema": True, "ime": link.radnik.ime, "opci_radovi": OPCI_RADOVI}
    z = red[0][2]
    z.ceka_potvrdu = False
    z.razlog_prekida = None
    z.prekid_vrijeme = None
    # Stare oznake „čeka potvrdu" na njegovim drugim zadacima više ne vrijede (krenuo je).
    for (_n, _op, x) in red[1:]:
        if x.ceka_potvrdu and not x.zapoceto and len(x.radnici) <= 1:
            x.ceka_potvrdu = False
    # Pokreni mjerač SAMO ovom mehaničaru — ako su na operaciji dvojica, drugi kreće tek
    # kad SAM stisne Počinjem (prije se pokretao mjerač i onome tko nije kliknuo).
    _pokreni_mjerac(db, z, odjavi_druge=False, radnik_id=link.radnik.id)
    db.flush()
    _auto_status_naloga(db, z.operacija.nalog, link.radnik)
    provjeri_zalihu(db, link.radnik)   # krenuo iz pripreme → javi poslovođi ako je zaliha niska
    db.commit()
    return _stanje(db, link.radnik)


# --- 🏭 RADIONA – opći radovi (GB 400) — Veljko #439, Toni 30.11.2026. odabrao a) ---------
# GB 400 je sabirni nalog radione za poslove bez vozila (čišćenje, alat, roba…). Radnik
# na svojoj stranici odabere posao s gotovog popisa i vrijeme se pokrene kao kod naloga.
# Obračun se NE mijenja: posao je običan zadatak na otvorenom nalogu GB 400.
GB_RADIONA = "400"
NAZIV_RADIONA = "🏭 RADIONA – opći radovi"
OPCI_RADOVI = [
    "Čišćenje radione",
    "Čišćenje parkinga i okoliša",
    "Održavanje alata i opreme",
    "Preuzimanje i slaganje robe",
    "Odlazak po dijelove / materijal",
    "Prikopčavanje, otkopčavanje, dovažanje i odvažanje",
    "Pranje vozila",
    "Ostali radovi u radioni",
]


def _je_gb_radiona(gb) -> bool:
    g = str(gb or "").strip()
    return (g.lstrip("0") or g) == GB_RADIONA


class OpciRadIn(BaseModel):
    uredjaj: str
    jezik: str | None = None
    posao: str


def _nalog_radione(db: Session) -> Nalog | None:
    """Otvoreni sabirni nalog GB 400 (u radu prije otvorenog, pa najnoviji)."""
    kandidati = []
    for n in db.query(Nalog).filter(Nalog.status.in_((StatusNaloga.u_radu, StatusNaloga.otvoren))).all():
        if _je_gb_radiona(_gb(n)):
            kandidati.append(n)
    if not kandidati:
        return None
    kandidati.sort(key=lambda n: (n.status != StatusNaloga.u_radu, -(n.id or 0)))
    return kandidati[0]


@router.post("/z/{token}/opci-rad")
def z_opci_rad(token: str, p: OpciRadIn, db: Session = Depends(get_db)):
    """Radnik sam pokrene opći posao radione (GB 400): zadatak s odabranim poslom na
    otvorenom nalogu GB 400, dodijeljen njemu, mjerač odmah teče. Ako mu već teče drugi
    opći posao, taj se zatvara kao gotov; posao na VOZILU mora prvo sam zatvoriti
    (Gotovo / Nije gotovo), da mu se tuđi raspored ne mijenja ispod ruke."""
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    radnik = link.radnik
    posao = (p.posao or "").strip()
    if posao not in OPCI_RADOVI:
        raise HTTPException(status_code=400, detail=tekst(p.jezik, "nepoznat_posao"))
    nalog = _nalog_radione(db)
    if nalog is None:
        db.commit()
        raise HTTPException(status_code=409, detail=tekst(p.jezik, "nema_naloga_400"))
    red = _red(db, radnik)
    for (n, _op, z) in red:
        if not radi_na(z, radnik.id):
            continue
        if not _je_gb_radiona(_gb(n)):
            db.commit()
            raise HTTPException(status_code=409, detail=tekst(p.jezik, "jos_tece", gb=_gb(n)))
        if z.operacija.kategorija == posao:
            db.commit()
            return _stanje(db, radnik)   # isti posao već teče — ništa
        # Drugi opći posao → zatvori njegov dio kao gotov (prešao je na novi posao).
        _zavrsi_radnika(z, radnik.id)
        if _svi_radnici_gotovi(z):
            _zaustavi_mjerac(z)
            z.gotovo = True
            z.zavrseno = datetime.now(timezone.utc)
            z.zavrsio_id = radnik.id
    # Operacija = odabrani posao (postojeća ili nova).
    op = next((o for o in nalog.operacije if o.kategorija == posao), None)
    if op is None:
        op = Operacija(kategorija=posao, redoslijed=len(nalog.operacije))
        nalog.operacije.append(op)
        db.flush()
    # Njegov nezavršeni zadatak na tom poslu se nastavlja, inače novi.
    z = next((x for x in op.zadaci if not x.gotovo and any(r.id == radnik.id for r in x.radnici)
              and not any(v.radnik_id == radnik.id and v.gotovo for v in x.vremena)), None)
    if z is None:
        z = Zadatak(opis=posao, redoslijed=len(op.zadaci))
        z.radnici = [radnik]
        op.zadaci.append(z)
        db.flush()
    z.ceka_potvrdu = False
    z.razlog_prekida = None
    z.prekid_vrijeme = None
    _pokreni_mjerac(db, z, odjavi_druge=False, radnik_id=radnik.id)
    db.flush()
    _auto_status_naloga(db, nalog, radnik)
    db.commit()
    log.info("Dispečer: %s pokrenuo opći rad radione „%s” (nalog %s)", radnik.ime, posao, nalog.broj)
    return _stanje(db, radnik)


def _pripremi_sljedeci(db: Session, radnik: Korisnik) -> None:
    """Nakon što mehaničar zatvori zadatak (Gotovo / Nemam dijelova), sljedeći iz
    reda označi 'čeka potvrdu' da se odmah pokaže na ISTOJ stranici (animacija
    'Stigao novi zadatak'). NE šalje se nova WhatsApp poruka — dovoljan je prvi
    link; mehaničar preko njega vidi kamo dalje."""
    from ..auto_popuni import popuni_tiho
    popuni_tiho(db)   # ostalo mu je malo posla → odmah dodijeli sljedeće iz plana
    red = _red(db, radnik)
    if not red:
        return
    nz = red[0][2]
    if not radi_na(nz, radnik.id):   # već radi → ne diraj (nije u 'čeka potvrdu')
        nz.ceka_potvrdu = True
    db.commit()


def _pauziraj_za_radnika(z: Zadatak, rid: int) -> None:
    """„Nije gotovo" / kraj smjene za JEDNOG mehaničara: ako kolega na istoj operaciji
    i dalje radi, stane samo njegov mjerač (kolegi ne); inače se zadatak pauzira cijeli."""
    if any(radi_na(z, r.id) for r in z.radnici if r.id != rid):
        zaustavi_samo_radnike(z, [rid])
    else:
        _zatvori_kao_nije_gotovo(z)


def _nedovrseni_iza_hitnih(z: Zadatak, nz: Zadatak, preostali: list) -> None:
    """„Nije gotovo": nedovršeni zadatak ostaje mehaničaru u redu — iza HITNIH, a ispred
    svih ostalih (prvi sljedeći čim završi zadatak koji mu se upravo pokazao).
    Upravo prikazani (nz) je poslan pa ostaje prvi (vidi slozi_red); nedovršeni dobiva
    ključ reda odmah ispred svih ostalih iz svoje skupine (hitno/ostalo). Ostali zadaci
    se ne diraju — i dalje prate listu prioriteta."""
    hitno = bool(z.operacija.nalog.plan_hitno)
    kljucevi = [kljuc_reda(n, x) for (n, _op, x) in preostali
                if x is not nz and x is not z and bool(n.plan_hitno) == hitno]
    if kljucevi:
        z.red_ruc = min(kljucevi) - 1


@router.post("/z/{token}/gotovo")
def z_gotovo(token: str, p: UredjajIn, request: Request, db: Session = Depends(get_db)):
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    red = _red(db, link.radnik)
    if not red:
        db.commit()
        return {"nema": True, "ime": link.radnik.ime, "opci_radovi": OPCI_RADOVI}
    z = red[0][2]
    # Operacija s 2+ mehaničara: „Gotovo" završava SAMO njegov dio; cijela operacija je
    # gotova tek kad SVI dodijeljeni kliknu Gotovo (dotad drugi i dalje radi — ne odjavljuje se).
    _zavrsi_radnika(z, link.radnik.id)
    z.ceka_potvrdu = False
    z.razlog_prekida = None
    z.prekid_vrijeme = None
    if _svi_radnici_gotovi(z):
        _zaustavi_mjerac(z)
        z.gotovo = True
        z.zavrseno = datetime.now(timezone.utc)
        z.zavrsio_id = link.radnik.id   # tko je kliknuo zadnji (zatvorio operaciju)
        servis_odradjen(db, z)   # servis gotov → upiši zadnji servis vozila
    db.flush()
    _auto_status_naloga(db, z.operacija.nalog, link.radnik)
    db.commit()
    _pripremi_sljedeci(db, link.radnik)   # sljedeći se pokaže na istoj stranici (bez nove WA poruke)
    return _stanje(db, link.radnik)   # sljedeći zadatak ili {nema:True}


class StavkaIn(BaseModel):
    uredjaj: str
    jezik: str | None = None
    zadatak_id: int


@router.post("/z/{token}/gotovo-stavka")
def z_gotovo_stavka(token: str, p: StavkaIn, db: Session = Depends(get_db)):
    """Pregledar označi JEDNU stavku s popisa gotovom (po zadatak_id). Ostale ostaju —
    bez vrtnje reda. Dopušteno samo za njegove zadatke."""
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    z = db.get(Zadatak, p.zadatak_id)
    if not z or not any(r.id == link.radnik.id for r in z.radnici):
        raise HTTPException(status_code=404, detail=tekst(p.jezik, "zadatak_nije_tvoj"))
    _zaustavi_mjerac(z)
    z.gotovo = True
    z.zavrseno = datetime.now(timezone.utc)
    z.zavrsio_id = link.radnik.id   # pregledar kliknuo gotovo preko svoje poveznice
    z.ceka_potvrdu = False
    z.razlog_prekida = None
    z.prekid_vrijeme = None
    db.flush()
    _auto_status_naloga(db, z.operacija.nalog, link.radnik)
    db.commit()
    return _stanje(db, link.radnik)


@router.post("/z/{token}/dijelovi")
def z_dijelovi(token: str, p: DijeloviIn, request: Request, db: Session = Depends(get_db)):
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    red = _red(db, link.radnik)
    if not red:
        db.commit()
        return {"nema": True, "ime": link.radnik.ime, "opci_radovi": OPCI_RADOVI}
    z = red[0][2]
    _zaustavi_mjerac(z)
    z.ceka_potvrdu = False
    z.razlog_prekida = "dijelovi"
    z.prekid_vrijeme = datetime.now(timezone.utc)   # ide na kraj reda, ali OSTAJE u planu
    naziv = (p.naziv or "").strip()[:200]
    # Zahtjev skladištu (dio 3b — skladištarev prozorčić „Pridruži operaciji") dolazi
    # u sljedećem koraku; zasad bilježimo naziv dijela kao napomenu zadatka.
    if naziv:
        dodatak = f"[naručen dio: {naziv}]"
        z.opis = f"{z.opis} {dodatak}" if z.opis and dodatak not in (z.opis or "") else (z.opis or dodatak)
    # Fotografije dijela (ako ih je mehaničar poslikao) — ostaju uz zadatak.
    foto = [s for s in (p.fotografije or []) if isinstance(s, str) and s.startswith("/uploads/")][:6]
    z.dijelovi_foto = foto or None
    db.flush()
    _auto_status_naloga(db, z.operacija.nalog, link.radnik)
    nlg = z.operacija.nalog
    # Slike dijela idu i u fotogaleriju naloga (evidencija vozila), ne samo skladištaru.
    for url in foto:
        db.add(Fotografija(nalog_id=nlg.id, putanja=url, postavio_id=link.radnik.id))
    # Obavijesti skladište: za ovu operaciju nedostaju dijelovi (Skladište → Naručeni dijelovi).
    foto_oznaka = " 📷" if foto else ""
    obavijesti_ulogu(
        db, Uloga.skladistar, "Nedostaju dijelovi",
        f"GB {_gb(nlg)} · {naziv or z.opis or ''}{foto_oznaka}".strip(" ·"), url="/skladiste/narudzbe",
    )
    db.commit()
    _pripremi_sljedeci(db, link.radnik)   # sljedeći se pokaže na istoj stranici (bez nove WA poruke)
    return _stanje(db, link.radnik)


@router.post("/z/{token}/dijelovi-foto")
async def z_dijelovi_foto(token: str, uredjaj: str = Form(...), jezik: str | None = Form(None),
                          slika: UploadFile = File(...), db: Session = Depends(get_db)):
    """Mehaničar poslika dio koji nedostaje (sa stranice, bez prijave). Sprema sliku
    i vraća web putanju; veže se uz zadatak kad klikne „Nemam dijelova"."""
    _ucitaj(db, token, uredjaj, jezik)   # provjeri token/uređaj (baci 403 ako nije valjan)
    from ..storage import spremi_sliku
    return {"url": spremi_sliku(slika)}


@router.post("/z/{token}/nedostupan")
def z_nedostupan(token: str, p: UredjajIn, db: Session = Depends(get_db)):
    """Vozilo trenutno nije dostupno (nije u radioni / predaleko) → zadatak ide na KRAJ
    reda, ali OSTAJE u planu. Mehaničar se prebaci na sljedeći."""
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    red = _red(db, link.radnik)
    if not red:
        db.commit()
        return {"nema": True, "ime": link.radnik.ime, "opci_radovi": OPCI_RADOVI}
    z = red[0][2]
    _zaustavi_mjerac(z)
    z.ceka_potvrdu = False
    z.razlog_prekida = "nedostupan"
    z.prekid_vrijeme = datetime.now(timezone.utc)   # ide na kraj reda, ostaje u planu
    db.flush()
    _auto_status_naloga(db, z.operacija.nalog, link.radnik)
    db.commit()
    _pripremi_sljedeci(db, link.radnik)
    return _stanje(db, link.radnik)


@router.post("/z/{token}/nije-gotovo")
def z_nije_gotovo(token: str, p: UredjajIn, db: Session = Depends(get_db)):
    """PROMJENA PLANA tijekom dana: trenutni zadatak NIJE gotov → pauziraj ga
    (zaustavi mjerač, čuva vrijeme, ostaje u redu) i prebaci mehaničara na SLJEDEĆI
    zadatak (pokaže se na istoj stranici). Ako nema sljedećeg, samo parkira.
    (Prekid pred kraj smjene ide kroz zasebni prompt — tamo mehaničar staje.)"""
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    red = _red(db, link.radnik)
    if not red:
        db.commit()
        return {"nema": True, "ime": link.radnik.ime, "opci_radovi": OPCI_RADOVI}
    z = red[0][2]
    _pauziraj_za_radnika(z, link.radnik.id)   # zabilježi vrijeme i zaustavi (ostaje u pauzi)
    db.flush()
    _auto_status_naloga(db, z.operacija.nalog, link.radnik)
    db.commit()
    from ..auto_popuni import popuni_tiho
    popuni_tiho(db)   # dopuni red iz plana prije nego se izabere sljedeći
    # Sljedeći = prvi iz reda koji NIJE upravo pauzirani; označi 'čeka potvrdu' da
    # iskoči ispred pauziranog i pokaže se na stranici (animacija).
    preostali = [t for t in _red(db, link.radnik) if t[2].id != z.id]
    if preostali:
        nz = preostali[0][2]
        if not radi_na(nz, link.radnik.id):
            nz.ceka_potvrdu = True
        _nedovrseni_iza_hitnih(z, nz, preostali)
        db.commit()
        return _stanje(db, link.radnik)
    db.commit()
    return {"parkirano": True, "ime": link.radnik.ime}


class SmjenaIn(BaseModel):
    uredjaj: str
    jezik: str | None = None
    odgovor: str   # "ostajem" | "gotov"


@router.post("/z/{token}/smjena")
def z_smjena(token: str, p: SmjenaIn, db: Session = Depends(get_db)):
    """Odgovor mehaničara na pitanje kraja smjene (link ?kraj=1):
    - "ostajem": nastavlja raditi → zabilježi odgovor, ne dira zadatke;
    - "gotov": gotov za danas → svi njegovi pokrenuti zadaci idu u 'Nije gotovo'
      (pauza, čuvaju vrijeme). NE označava gotovim, NE šalje sljedeći."""
    link = _ucitaj(db, token, p.uredjaj, p.jezik)
    odgovor = (p.odgovor or "").strip().lower()
    if odgovor not in ("ostajem", "gotov", "gotovo"):
        raise HTTPException(status_code=400, detail=tekst(p.jezik, "nepoznat_odgovor"))
    link.smjena_pitano = link.smjena_pitano or datetime.now(timezone.utc)
    link.smjena_odgovor = "gotov" if odgovor == "gotovo" else odgovor
    if odgovor == "ostajem":
        db.commit()
        return _stanje(db, link.radnik)
    rid = link.radnik.id
    zavrseno = zatvoreno = 0
    for (_n, _op, z) in _red(db, link.radnik):
        if odgovor == "gotovo" and radi_na(z, rid):
            # „✅ Gotovo" (Toni 19.11.2026.): zadatak na kojem radi je GOTOV — kao gumb Gotovo,
            # ali bez prebacivanja na sljedeći (kraj smjene).
            _zavrsi_radnika(z, rid)
            z.ceka_potvrdu = False
            z.razlog_prekida = None
            z.prekid_vrijeme = None
            if _svi_radnici_gotovi(z):
                _zaustavi_mjerac(z)
                z.gotovo = True
                z.zavrseno = datetime.now(timezone.utc)
                z.zavrsio_id = rid
                servis_odradjen(db, z)
            db.flush()
            _auto_status_naloga(db, z.operacija.nalog, link.radnik)
            zavrseno += 1
        elif radi_na(z, rid) or (not z.zapoceto and (z.utroseno_sek or 0) > 0):   # tuđi mjerač ne diraj
            # „⏸ Nije gotovo" / gotov za danas → pokrenuti ostaju nedovršeni (pauza, čuvaju vrijeme)
            _pauziraj_za_radnika(z, rid)
            _auto_status_naloga(db, z.operacija.nalog, link.radnik)
            zatvoreno += 1
    db.commit()
    return {"parkirano": True, "gotov_za_danas": True, "ime": link.radnik.ime,
            "zatvoreno": zatvoreno, "zavrseno": zavrseno}


# --- vlasnik: upravljanje poveznicama --------------------------------------
def _url_za(request: Request, token: str) -> str:
    base = str(request.base_url).rstrip("/")
    return f"{base}/z/{token}"


@router.get("/linkovi")
def linkovi(_: Korisnik = Depends(_samo_vlasnik), db: Session = Depends(get_db)):
    """Popis mehaničara (serviseri) sa stanjem poveznice — za upravljanje."""
    radnici = (
        db.query(Korisnik)
        .filter(or_(Korisnik.uloga == Uloga.radnik, Korisnik.radi_na_nalozima.is_(True)),
                Korisnik.aktivan.is_(True), Korisnik.prijavljuje_se.is_(True))
        .order_by(Korisnik.ime).all()
    )
    po_radniku = {l.radnik_id: l for l in db.query(MehanicarLink).all()}
    out = []
    for r in radnici:
        l = po_radniku.get(r.id)
        out.append({
            "radnik_id": r.id, "ime": r.ime,
            "ima_link": bool(l and l.aktivan),
            "vezan_uredjaj": bool(l and l.uredjaj),
            "zadnje": l.zadnje_koristeno.isoformat() if (l and l.zadnje_koristeno) else None,
        })
    return out


@router.get("/provjera/{radnik_id}")
def provjera_slanja(radnik_id: int, _: Korisnik = Depends(_samo_vlasnik), db: Session = Depends(get_db)):
    """Bi li poveznica OVOM mehaničaru otišla na WhatsApp — BEZ slanja. Za dijagnozu
    „mehaničaru ne dolazi poruka": prekidač, test-broj, allowlista imena, broj u imeniku."""
    from ..config import settings
    from .. import imenik
    r = db.get(Korisnik, radnik_id)
    if not r:
        raise HTTPException(status_code=404, detail="Radnik ne postoji")
    imena = {x.strip().lower() for x in (settings.dispecer_wa_imena or "").split(",") if x.strip()}
    zapis = imenik.brojevi_po_imenu((imenik.dohvati().get("zapisi")) or []).get(imenik.kljuc_imena(r.ime))
    broj = (zapis or {}).get("broj") or ""
    out = {
        "ime": r.ime,
        "slanje_upaljeno": bool(settings.dispecer_wa_on and settings.bravel_agent_url and settings.bravel_agent_kljuc),
        "test_mod": bool((settings.dispecer_test_broj or "").strip()),
        "allowlista_postavljena": bool(imena),
        "na_allowlisti": (not imena) or ((r.ime or "").strip().lower() in imena),
        "broj_u_imeniku": (broj[:6] + "…" + broj[-3:]) if len(broj) > 9 else (broj or None),
    }
    out["salje_se"] = bool(out["slanje_upaljeno"] and (out["test_mod"] or (out["na_allowlisti"] and broj)))
    return out


@router.post("/link/{radnik_id}")
def napravi_link(radnik_id: int, request: Request,
                 _: Korisnik = Depends(_samo_vlasnik), db: Session = Depends(get_db)):
    """Napravi (ili izda novu) poveznicu za mehaničara. Nova poveznica poništava staru
    i odvezuje uređaj (iduća prijava na prvi uređaj koji otvori)."""
    r = db.get(Korisnik, radnik_id)
    if not r:
        raise HTTPException(status_code=404, detail="Radnik ne postoji")
    token = secrets.token_urlsafe(24)
    link = db.query(MehanicarLink).filter(MehanicarLink.radnik_id == radnik_id).first()
    if link:
        link.token = token
        link.uredjaj = None
        link.aktivan = True
        link.zadnje_koristeno = None
        link.zadnji_uredjaj = None
    else:
        db.add(MehanicarLink(radnik_id=radnik_id, token=token, aktivan=True))
    db.commit()
    return {"ok": True, "radnik_id": radnik_id, "token": token, "url": _url_za(request, token)}


@router.post("/test-posalji")
def test_posalji(_: Korisnik = Depends(_samo_vlasnik), db: Session = Depends(get_db)):
    """Pošalji PROBNU dispečersku poruku — SAMO na `dispecer_test_broj` (vlasnik).
    Čisti tekst, BEZ poveznice i BEZ ijednog mehaničarevog reda — tako pritisak
    na gumbe ne može dirnuti pravi zadatak. Odbija ako test broj nije postavljen."""
    from ..config import settings
    broj = (settings.dispecer_test_broj or "").strip()
    if not broj:
        raise HTTPException(status_code=400,
                            detail="dispecer_test_broj nije postavljen — probna poruka se ne šalje")
    if not (settings.dispecer_wa_on and settings.bravel_agent_url and settings.bravel_agent_kljuc):
        return {"ok": False, "razlog": "slanje isključeno (dispecer_wa_on / url / ključ)"}
    poruka = "✅ Probna poruka dispečera — veza radi. (test, bez zadatka)"
    try:
        import httpx
        r = httpx.post(
            f"{settings.bravel_agent_url.rstrip('/')}/api/vozac/nalog",
            json={"poruka": poruka, "vozac": "test", "broj": broj},
            headers={"X-Api-Key": settings.bravel_agent_kljuc}, timeout=10,
        )
        ok = r.status_code < 300 and bool(r.json().get("ok"))
        return {"ok": ok, "broj": broj, "status": r.status_code}
    except Exception as e:  # mreža/konfiguracija
        return {"ok": False, "razlog": str(e)}


# --- SIGURAN probni tok mehaničara (zaseban test mehaničar + test nalog) ----
_TEST_MEH_KIME = "test.meh.tok"
_TEST_GB = "TEST"
_TEST_RN = "RN-TEST-TOK"


def _test_mehanicar(db: Session) -> Korisnik:
    meh = db.query(Korisnik).filter(Korisnik.korisnicko_ime == _TEST_MEH_KIME).first()
    if not meh:
        meh = Korisnik(ime="🧪 TEST Mehaničar", korisnicko_ime=_TEST_MEH_KIME,
                       lozinka_hash="x", uloga=Uloga.radnik, aktivan=True, prijavljuje_se=True)
        db.add(meh); db.flush()
    else:
        meh.aktivan = True
    return meh


def _obrisi_test_nalog(db: Session) -> None:
    for n in db.query(Nalog).filter(Nalog.broj == _TEST_RN).all():
        db.delete(n)   # kaskadno briše operacije, zadatke, vremena
    db.flush()


@router.post("/test-tok")
def test_tok(request: Request, _: Korisnik = Depends(_samo_vlasnik), db: Session = Depends(get_db)):
    """SIGURAN probni tok: zaseban test mehaničar + test nalog (GB TEST) s 3 zadatka,
    prvi na 'čeka potvrdu'. Pošalje poveznicu na dispecer_test_broj. NE dira prave
    naloge. Ponovni poziv resetira probne zadatke. Vrati ishod slanja."""
    from ..config import settings
    if not (settings.dispecer_test_broj or "").strip():
        raise HTTPException(status_code=400, detail="dispecer_test_broj nije postavljen — probni tok se ne šalje")
    meh = _test_mehanicar(db)
    # Svaki put izdaj SVJEŽU, nevezanu poveznicu — WhatsApp preglednik zna izgubiti
    # uređaj među otvaranjima pa bi stara (vezana) poveznica bila odbijana.
    link = db.query(MehanicarLink).filter(MehanicarLink.radnik_id == meh.id).first()
    if link:
        link.token = secrets.token_urlsafe(24)
        link.uredjaj = None
        link.aktivan = True
        link.zadnje_koristeno = None
        link.zadnji_uredjaj = None
        db.flush()
    voz = db.query(Vozilo).filter(Vozilo.gb == _TEST_GB).first()
    if not voz:
        voz = Vozilo(gb=_TEST_GB, marka="TEST"); db.add(voz); db.flush()
    _obrisi_test_nalog(db)
    n = Nalog(broj=_TEST_RN, vozilo_id=voz.id, naslov="PROBNI TOK",
              kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    opisi = ["PROBNI 1 — zamjena pločica",
             "PROBNI 2 — provjera kočnica",
             "PROBNI 3 — ugradnja zračnog jastuka"]
    for i, o in enumerate(opisi):
        op = Operacija(nalog_id=n.id, kategorija="TEST", redoslijed=i + 1); db.add(op); db.flush()
        z = Zadatak(operacija_id=op.id, opis=o, ceka_potvrdu=(i == 0)); z.radnici = [meh]; db.add(z)
    db.commit()
    rez = posalji_poveznicu(db, meh, _TEST_GB, opisi[0], str(request.base_url))
    db.commit()
    return {"ok": bool(rez.get("poslano")), "detalji": rez, "zadataka": len(opisi)}


class TestKrajIn(BaseModel):
    broj: str   # npr. 385912319141 — kamo poslati probu


@router.post("/test-kraj-smjene")
def test_kraj_smjene(request: Request, p: TestKrajIn, _: Korisnik = Depends(_samo_vlasnik),
                     db: Session = Depends(get_db)):
    """Proba poruke KRAJA SMJENE (15:00) na zadani broj (vlasnik vidi kako izgleda):
    test mehaničar + probni nalog (GB TEST) sa zadatkom U TIJEKU, poruka s linkom ?kraj=1
    → stranica ✅ Gotovo / ⏸ Nije gotovo / Ostajem dulje. Ne dira prave naloge;
    čisti se preko /test-tok-stop."""
    broj = "".join(ch for ch in (p.broj or "") if ch.isdigit())
    if len(broj) < 9:
        raise HTTPException(status_code=400, detail="Neispravan broj")
    meh = _test_mehanicar(db)
    link = db.query(MehanicarLink).filter(MehanicarLink.radnik_id == meh.id).first()
    if link:
        link.token = secrets.token_urlsafe(24)
        link.uredjaj = None
        link.aktivan = True
        link.zadnje_koristeno = None
        link.zadnji_uredjaj = None
        link.smjena_pitano = None
        link.smjena_odgovor = None
    db.flush()
    voz = db.query(Vozilo).filter(Vozilo.gb == _TEST_GB).first()
    if not voz:
        voz = Vozilo(gb=_TEST_GB, marka="TEST"); db.add(voz); db.flush()
    _obrisi_test_nalog(db)
    n = Nalog(broj=_TEST_RN, vozilo_id=voz.id, naslov="PROBNI KRAJ SMJENE",
              kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="TEST", redoslijed=1); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="PROBNI — zamjena pločica"); z.radnici = [meh]; db.add(z)
    db.flush()
    _pokreni_mjerac(db, z, odjavi_druge=False, radnik_id=meh.id)   # „u tijeku" kao pravi mehaničar
    db.commit()
    from ..kraj_smjene import _poruka
    rez = posalji_poveznicu(db, meh, "", "", str(request.base_url), poruka_override=_poruka(db, meh),
                            link_suffix="?kraj=1", broj_override=broj)
    db.commit()
    return {"ok": bool(rez.get("poslano")), "detalji": rez}


class TestTokLinkIn(BaseModel):
    gb: str = _TEST_GB


@router.post("/test-tok-link")
def test_tok_link(request: Request, p: TestTokLinkIn, _: Korisnik = Depends(_samo_vlasnik),
                  db: Session = Depends(get_db)):
    """SIGURAN probni tok na ODABRANOM vozilu (GB) — vrati login-less URL (BEZ WhatsAppa).
    Zaseban test mehaničar + test nalog s 3 probna zadatka; vlasnik otvori URL i vidi
    kako mehaničaru izgleda stranica (naziv vozila, udaljenost, gumbi). Čisti se preko
    /test-tok-stop. Ne dira prave naloge."""
    gb = (p.gb or _TEST_GB).strip() or _TEST_GB
    meh = _test_mehanicar(db)
    link = db.query(MehanicarLink).filter(MehanicarLink.radnik_id == meh.id).first()
    token = secrets.token_urlsafe(24)
    if link:
        link.token = token
        link.uredjaj = None
        link.aktivan = True
        link.zadnje_koristeno = None
        link.zadnji_uredjaj = None
    else:
        link = MehanicarLink(radnik_id=meh.id, token=token, aktivan=True)
        db.add(link)
    db.flush()
    voz = db.query(Vozilo).filter(Vozilo.gb == gb).first()
    if not voz:
        voz = Vozilo(gb=gb, marka="TEST"); db.add(voz); db.flush()
    _obrisi_test_nalog(db)
    n = Nalog(broj=_TEST_RN, vozilo_id=voz.id, naslov=f"PROBNI TOK · GB {gb}",
              kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    opisi = ["PROBNI 1 — zamjena pločica",
             "PROBNI 2 — provjera kočnica",
             "PROBNI 3 — ugradnja zračnog jastuka"]
    for i, o in enumerate(opisi):
        op = Operacija(nalog_id=n.id, kategorija="TEST", redoslijed=i + 1); db.add(op); db.flush()
        z = Zadatak(operacija_id=op.id, opis=o, ceka_potvrdu=(i == 0)); z.radnici = [meh]; db.add(z)
    db.commit()
    return {"ok": True, "gb": gb, "url": _url_za(request, token)}


@router.post("/test-tok-stop")
def test_tok_stop(_: Korisnik = Depends(_samo_vlasnik), db: Session = Depends(get_db)):
    """Počisti probni tok: obriši test nalog i deaktiviraj test mehaničara + poveznicu."""
    _obrisi_test_nalog(db)
    meh = db.query(Korisnik).filter(Korisnik.korisnicko_ime == _TEST_MEH_KIME).first()
    if meh:
        meh.aktivan = False
        link = db.query(MehanicarLink).filter(MehanicarLink.radnik_id == meh.id).first()
        if link:
            link.aktivan = False
    db.commit()
    return {"ok": True}


@router.post("/ugasi/{radnik_id}")
def ugasi_link(radnik_id: int, _: Korisnik = Depends(_samo_vlasnik), db: Session = Depends(get_db)):
    """Ugasi sve poveznice mehaničara (kill-switch) — poveznica prestaje raditi odmah."""
    link = db.query(MehanicarLink).filter(MehanicarLink.radnik_id == radnik_id).first()
    if link:
        link.aktivan = False
        link.uredjaj = None
        db.commit()
    return {"ok": True}


# --- dijelovi: skladištar vraća zadatak mehaničaru kad dio stigne ----------
@router.get("/ceka-dijelove")
def ceka_dijelove(gb: str | None = None, _: Korisnik = Depends(_skladiste), db: Session = Depends(get_db)):
    """Operacije koje čekaju dijelove (za skladištarev prozorčić „Pridruži operaciji").
    Filtrira se po GB-u (vozilu) — što skladištar razdužuje na primci."""
    cilj = (gb or "").strip()
    out = []
    for n in db.query(Nalog).filter(Nalog.status.in_(_AKTIVNI)).all():
        g = _gb(n)
        if cilj and g != cilj:
            continue
        voz = n.vozilo
        vozilo = " ".join(x for x in [(voz.marka if voz else None), (voz.model if voz else None)] if x)
        for op in n.operacije:
            for z in op.zadaci:
                if z.razlog_prekida != "dijelovi":
                    continue
                out.append({
                    "zadatak_id": z.id, "gb": g, "vozilo": vozilo or (n.naslov or ""),
                    "opis": z.opis, "kategorija": op.kategorija,
                    "mehanicar": (z.radnici[0].ime if z.radnici else None),
                    "dio": _izvuci_dio(z.opis),
                    "fotografije": z.dijelovi_foto or [],
                })
    return out


@router.post("/dio-stigao/{zadatak_id}")
def dio_stigao(zadatak_id: int, request: Request,
               _: Korisnik = Depends(_skladiste), db: Session = Depends(get_db)):
    """Skladištar pridruži stigli dio ovoj operaciji → zadatak izlazi iz „čeka dijelove"
    i vraća se ISTOM mehaničaru (na potvrdu) + ponovno mu ode poveznica (gated)."""
    z = db.get(Zadatak, zadatak_id)
    if not z:
        raise HTTPException(status_code=404, detail="Zadatak ne postoji")
    if z.razlog_prekida != "dijelovi":
        raise HTTPException(status_code=409, detail="Zadatak nije u statusu 'čeka dijelove'")
    z.razlog_prekida = None
    z.ceka_potvrdu = True
    n = z.operacija.nalog
    m = z.radnici[0] if z.radnici else None
    wa = None
    if m:
        opis_t = opis_s_operacijom(z.operacija.kategorija, z.opis)
        obavijesti_korisnika(db, m.id, tekst(jezik_od(m), "push_dio_stigao"), f"{opis_t} · GB {_gb(n)}", "/moja-radiona")
        wa = posalji_poveznicu(db, m, _gb(n), opis_t, str(request.base_url))
    db.commit()
    return {"ok": True, "wa": wa}


# --- login-less HTML stranica za mehaničara --------------------------------
_HTML = """<!doctype html>
<html lang="hr"><head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, maximum-scale=1"/>
<meta name="theme-color" content="#0d47a1"/>
<title>Bravel</title>
<style>
*{box-sizing:border-box} body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f4f6f8;color:#1f2a37}
.top{background:#0d47a1;color:#fff;padding:12px 16px;font-weight:700;font-size:18px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.who{font-weight:600;font-size:15px;opacity:.92}
.langsel{margin-left:auto;display:flex;gap:4px}
.langsel button.lang-b{background:rgba(255,255,255,.18);color:#fff;border-radius:8px;padding:6px 11px;font-size:13px;font-weight:700}
.langsel button.lang-b.on{background:#fff;color:#0d47a1}
.wrap{padding:16px;max-width:560px;margin:0 auto}
.kart{background:#fff;border-radius:14px;padding:18px;margin-bottom:16px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.gb{font-size:34px;font-weight:800;line-height:1}
.meta{color:#5b6470;font-size:14px;margin-top:4px}
.opis{font-size:18px;margin-top:14px;line-height:1.4}
.operacija{font-size:16px;margin-top:14px;font-weight:800;color:#0d47a1;text-transform:uppercase;letter-spacing:.3px}
.operacija+.opis{margin-top:4px}
.cijena{margin-top:12px;font-size:15px;color:#0d47a1;font-weight:700}
.gumbi{display:flex;flex-direction:column;gap:12px;margin-top:8px}
button{border:0;border-radius:14px;padding:18px;font-size:19px;font-weight:700;color:#fff;cursor:pointer}
.b-poc{background:#1f7a39} .b-got{background:#0d47a1} .b-dij{background:#b26a00} .b-ned{background:#8a5a00} .b-nije{background:#5b6470}
.b-ostaje{background:#1f7a39} .b-kraj{background:#5b6470}
/* Ekran „Nemam dijelova" (#361): bez boje su gumbi bili bijeli tekst na svijetloj podlozi — nevidljivi */
.b-foto{background:#0d47a1} .b-posalji{background:#1f7a39} .b-odustani{background:#5b6470}
.b-foto:disabled,.b-posalji:disabled{opacity:.5}
.b-poc:disabled,.b-got:disabled,.b-dij:disabled,.b-ned:disabled,.b-nije:disabled{opacity:.5}
.b-stavka{background:#1f7a39} .b-stavka:disabled{opacity:.5}
.b-opci{background:#37474f} .b-opci-p{background:#1f7a39;font-size:17px;padding:15px;text-align:left} .b-opci-p:disabled{opacity:.5}
.vu summary{font-weight:800;font-size:17px;color:#0d47a1;cursor:pointer;list-style:none}
.vu summary::-webkit-details-marker{display:none}
.vu .vu-str::after{content:" ▾";} .vu[open] .vu-str::after{content:" ▴";}
.vu-sub{display:block;font-weight:600;font-size:14px;color:#5b6470;margin-top:3px}
.vu-saz{margin-top:10px;font-size:15px;color:#1f2a37}
.vu-nasl{margin-top:14px;font-weight:800;font-size:15px;color:#0d47a1;text-transform:uppercase;letter-spacing:.3px}
.vu-kor{padding-left:22px;margin:6px 0 0}.vu-kor li{margin:0 0 10px;font-size:16px;line-height:1.4}
.vu-ul{padding-left:20px;margin:6px 0 0}.vu-ul li{margin:0 0 5px;font-size:15px}
.vu-t{display:inline-block;background:#e8f0fb;color:#0d47a1;border-radius:6px;padding:1px 6px;font-size:13px;font-weight:700;text-decoration:none;margin-right:4px}
.vu-img{display:block;width:100%;max-width:320px;border-radius:8px;margin-top:6px;border:1px solid #d8dee6}
.vu-oe{font-size:13px;color:#5b6470;font-family:ui-monospace,Consolas,monospace}
.vu-upoz{margin-top:12px;background:#fff4d6;border:1px solid #f0c44c;color:#7a4e00;border-radius:10px;padding:10px 12px;font-size:15px}
.vu-upoz ul{margin:6px 0 0;padding-left:20px}
.vu-video{display:block;margin-top:14px;text-align:center;background:#b3261e;color:#fff;border-radius:10px;padding:12px;font-weight:700;text-decoration:none}
.pregbroj{font-weight:800;font-size:18px;margin:2px 0 14px;color:#0d47a1}
.rok{margin-top:8px;font-size:14px;font-weight:700;color:#b26a00}
.banner{background:#fff4d6;border:1px solid #f0c44c;color:#7a4e00;border-radius:12px;padding:16px;font-weight:700;text-align:center;font-size:17px;margin-bottom:4px}
.info{text-align:center;color:#5b6470;padding:32px 16px;font-size:18px}
.greska{background:#fdeaea;color:#b3261e;border:1px solid #e5534b;border-radius:12px;padding:16px;font-weight:700;text-align:center}
.stanje{display:inline-block;margin-top:10px;font-size:13px;color:#5b6470}
.radi{color:#1f7a39;font-weight:700}
/* „Stigao novi zadatak" — jaka vizualna najava kad se promijeni zadatak */
.novibanner{background:#1f7a39;color:#fff;border-radius:14px;padding:18px;margin-bottom:14px;
  font-size:21px;font-weight:800;text-align:center;box-shadow:0 6px 18px rgba(31,122,57,.35);
  animation:noviPulse 1s ease-in-out 3;transition:opacity .5s}
@keyframes noviPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.045)}}
.kart.novi{animation:noviUlaz .7s ease-out}
@keyframes noviUlaz{0%{transform:translateY(16px) scale(.97);opacity:.15;box-shadow:0 0 0 5px #ffe08a}
  55%{box-shadow:0 0 0 7px #ffcf4d}100%{transform:none;opacity:1;box-shadow:0 1px 3px rgba(0,0,0,.08)}}
</style></head>
<body>
<div class="top"><span>BRAVEL · <span id="zadnaslov"></span></span><span id="who" class="who"></span>
<span class="langsel"><button class="lang-b" data-l="hr">HR</button><button class="lang-b" data-l="en">EN</button><button class="lang-b" data-l="uk">UK</button></span></div>
<div class="wrap" id="app"><div class="info">…</div></div>
<script>
// Mehaničarska stranica NIJE PWA — ako je na mobitelu zaostao service worker s portala,
// on zna presresti ovu navigaciju i servirati SPA/offline ljusku → bijeli ekran. Zato
// odjavi svaki SW čim se stranica učita (ljekovito: idući put otvara se čisto s mreže).
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.getRegistrations().then(function(rs){ rs.forEach(function(r){ r.unregister(); }); }).catch(function(){});
}
const TOKEN="__TOKEN__";
function uredjaj(){let u=localStorage.getItem('bravel_uredjaj');if(!u){u=(crypto.randomUUID?crypto.randomUUID():String(Math.random())+Date.now());localStorage.setItem('bravel_uredjaj',u);}return u;}
async function api(akcija,extra){
  const r=await fetch('/api/dispecer/z/'+TOKEN+'/'+akcija,{method:'POST',headers:{'Content-Type':'application/json','X-Jezik':L},body:JSON.stringify(Object.assign({uredjaj:uredjaj(),jezik:L},extra||{}))});
  let j={};try{j=await r.json()}catch(e){}
  return {status:r.status,j};
}
function esc(s){return (s==null?'':String(s)).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
// Naziv operacije (npr. „Kočnice 3. osovina") iznad opisa — bez njega mehaničar ne zna
// na kojoj osovini je „lijevi kotač" (#298). RAZNO i naziv koji je već u opisu se preskaču.
function operacija(k,opis){k=(k||'').trim();if(!k||k.toUpperCase()==='RAZNO'||String(opis||'').toLowerCase().indexOf(k.toLowerCase())>=0)return'';return '<div class="operacija">'+esc(k)+'</div>';}
function udalj(m){if(m==null)return'';return m>=1000?(m/1000).toFixed(1).replace('.',',')+' km':Math.round(m)+' m';}
// --- Jezici: HR / EN / UK (mehaničari su često s ukrajinskog govornog područja) ---
var I18N={
 hr:{opci:"🏭 RADIONA – opći radovi",opciOdaberi:"Odaberi posao — vrijeme kreće odmah:",natrag:"Natrag",zadatak:"radni zadatak",nemaVise:"Nemaš više zadataka.",javiPoslovodji:"Javi poslovođi.",gotovDanas:"Gotov za danas.",spremljeno1:"Vrijeme je spremljeno. Vidimo se sutra!",zabiljezeno:"Zabilježeno — zadatak <b>nije dovršen</b> (pauza).",spremljeno2:"Vrijeme je spremljeno. Doviđenja!",noviZadatak:"🆕 Stigao novi zadatak!",mjeracRadi:"▶ mjerač radi",uRedu:"još {n} u redu",poc:"Počinjem",got:"Gotovo",dij:"Nemam dijelova",ned:"Nedostupan",nije:"Nije gotovo",nemaPregleda:"Nema otvorenih pregleda.",sveGotovo:"Sve je gotovo. 👍",tvojiPregledi:"Tvoji pregledi:",rok:"Rok:",gotovoKv:"✓ Gotovo",oznaciGotovo:"Označiti kao gotovo — GB {gb}?",nijeZaTebe:"Ova poveznica nije za tebe",greska:"Greška",kojiDio:"Koji dio nedostaje? (upiši naziv)",krajVremena:"Kraj radnog vremena.",jeLiGotov:"Je li zadatak gotov?",gotovIliOstajes:"Jesi gotov za danas ili ostaješ dulje?",ostajem:"Ostajem dulje",ostajemProba:"Ostajem dulje. (proba) Nastavljaš s radom kao inače.",slikaDio:"Slikaj dio",posalji:"Pošalji",odustani:"Odustani",vNaslov:"Upute iz videa",vKoraci:"Koraci",vDijelovi:"Dijelovi",vAlat:"Alat",vMomenti:"Momenti pritezanja",vUpoz:"Pazi:",vPogledaj:"Pogledaj cijeli video",izNaslov:"🚚 Vozilo je napustilo radionu",izTekst:"Vozilo {gb} (nalog {broj}) je ~{d} izvan radione, a nalog je još u radu.",izOps:"Zadnji si radio na: {ops}.",izPitanje:"Je li tvoj posao na tom vozilu završen? Ako jest, označi ga gotovim; ako nije, javi poslovođi.",izOk:"U redu"},
 en:{opci:"🏭 WORKSHOP – general work",opciOdaberi:"Choose a job — the timer starts right away:",natrag:"Back",zadatak:"work task",nemaVise:"No more tasks.",javiPoslovodji:"Tell the foreman.",gotovDanas:"Done for today.",spremljeno1:"Your time is saved. See you tomorrow!",zabiljezeno:"Noted — task <b>not finished</b> (paused).",spremljeno2:"Your time is saved. Goodbye!",noviZadatak:"🆕 New task!",mjeracRadi:"▶ timer running",uRedu:"{n} more in queue",poc:"Start",got:"Done",dij:"No parts",ned:"Unavailable",nije:"Not finished",nemaPregleda:"No open inspections.",sveGotovo:"All done. 👍",tvojiPregledi:"Your inspections:",rok:"Due:",gotovoKv:"✓ Done",oznaciGotovo:"Mark as done — GB {gb}?",nijeZaTebe:"This link is not for you",greska:"Error",kojiDio:"Which part is missing? (type the name)",krajVremena:"End of working hours.",jeLiGotov:"Is the task finished?",gotovIliOstajes:"Are you done for today or staying longer?",ostajem:"Staying longer",ostajemProba:"Staying longer. (test) You keep working as usual.",slikaDio:"Photograph part",posalji:"Send",odustani:"Cancel",vNaslov:"Video instructions",vKoraci:"Steps",vDijelovi:"Parts",vAlat:"Tools",vMomenti:"Tightening torques",vUpoz:"Caution:",vPogledaj:"Watch full video",izNaslov:"🚚 The vehicle has left the workshop",izTekst:"Vehicle {gb} (work order {broj}) is ~{d} outside the workshop, but the work order is still in progress.",izOps:"You last worked on: {ops}.",izPitanje:"Is your work on this vehicle finished? If it is, mark it done; if not, tell the foreman.",izOk:"OK"},
 uk:{opci:"🏭 МАЙСТЕРНЯ – загальні роботи",opciOdaberi:"Обери роботу — таймер стартує одразу:",natrag:"Назад",zadatak:"робоче завдання",nemaVise:"Більше немає завдань.",javiPoslovodji:"Повідом майстра.",gotovDanas:"Готово на сьогодні.",spremljeno1:"Час збережено. До завтра!",zabiljezeno:"Записано — завдання <b>не завершено</b> (пауза).",spremljeno2:"Час збережено. До побачення!",noviZadatak:"🆕 Нове завдання!",mjeracRadi:"▶ таймер працює",uRedu:"ще {n} у черзі",poc:"Починаю",got:"Готово",dij:"Немає запчастин",ned:"Недоступний",nije:"Не завершено",nemaPregleda:"Немає відкритих оглядів.",sveGotovo:"Усе готово. 👍",tvojiPregledi:"Твої огляди:",rok:"Термін:",gotovoKv:"✓ Готово",oznaciGotovo:"Позначити як готово — GB {gb}?",nijeZaTebe:"Це посилання не для тебе",greska:"Помилка",kojiDio:"Якої запчастини бракує? (введи назву)",krajVremena:"Кінець робочого часу.",jeLiGotov:"Завдання виконано?",gotovIliOstajes:"Ти завершив на сьогодні чи залишаєшся довше?",ostajem:"Залишаюся довше",ostajemProba:"Залишаюся довше. (тест) Працюєш як завжди.",slikaDio:"Сфотографувати деталь",posalji:"Надіслати",odustani:"Скасувати",vNaslov:"Інструкції з відео",vKoraci:"Кроки",vDijelovi:"Запчастини",vAlat:"Інструмент",vMomenti:"Моменти затягування",vUpoz:"Увага:",vPogledaj:"Дивитися все відео",izNaslov:"🚚 Транспорт виїхав з майстерні",izTekst:"Транспорт {gb} (наряд {broj}) знаходиться ~{d} від майстерні, а наряд ще в роботі.",izOps:"Ти останній працював над: {ops}.",izPitanje:"Твою роботу на цьому транспорті завершено? Якщо так, познач її готовою; якщо ні, повідом майстра.",izOk:"Гаразд"}
};
var L=localStorage.getItem('bravel_jezik')||'hr'; if(!I18N[L])L='hr';
var OPCI_T={
 en:{"Čišćenje radione":"Cleaning the workshop","Čišćenje parkinga i okoliša":"Cleaning the parking lot and grounds","Održavanje alata i opreme":"Tool and equipment maintenance","Preuzimanje i slaganje robe":"Receiving and stacking goods","Odlazak po dijelove / materijal":"Fetching parts / material","Prikopčavanje, otkopčavanje, dovažanje i odvažanje":"Coupling, uncoupling, bringing in and taking away","Pranje vozila":"Washing vehicles","Ostali radovi u radioni":"Other workshop work"},
 uk:{"Čišćenje radione":"Прибирання майстерні","Čišćenje parkinga i okoliša":"Прибирання парковки та території","Održavanje alata i opreme":"Обслуговування інструменту та обладнання","Preuzimanje i slaganje robe":"Приймання та складання товару","Odlazak po dijelove / materijal":"Поїздка по запчастини / матеріал","Prikopčavanje, otkopčavanje, dovažanje i odvažanje":"Зчеплення, розчеплення, доставка та вивезення","Pranje vozila":"Миття транспорту","Ostali radovi u radioni":"Інші роботи в майстерні"}
};
// Naziv općeg posla na jeziku stranice (serveru se i dalje šalje hrvatski naziv).
function opciNaziv(p){var m=OPCI_T[L];return (m&&m[p])||p;}
function T(k,p){var s=(I18N[L]&&I18N[L][k])||I18N.hr[k]||k; if(p){for(var x in p){s=s.split('{'+x+'}').join(p[x]);}} return s;}
var _lastD=null, _krajMode=false;
function reRender(){ if(_krajMode){ krajPrompt(); } else if(_lastD){ render(_lastD); } else { ucitaj(); } }
function updateChrome(){ var z=document.getElementById('zadnaslov'); if(z) z.textContent=T('zadatak'); document.documentElement.lang=L;
  document.querySelectorAll('.lang-b').forEach(function(b){ b.classList.toggle('on', b.getAttribute('data-l')===L); }); }
function setLang(l){ if(!I18N[l])return; L=l; try{localStorage.setItem('bravel_jezik',l);}catch(_){ } updateChrome(); reRender(); }
let busy=false, prevZid=null;
function beep(){try{var C=window.AudioContext||window.webkitAudioContext;if(!C)return;var a=new C();var o=a.createOscillator(),g=a.createGain();o.connect(g);g.connect(a.destination);o.type='sine';o.frequency.value=880;g.gain.setValueAtTime(.001,a.currentTime);g.gain.exponentialRampToValueAtTime(.4,a.currentTime+.03);g.gain.exponentialRampToValueAtTime(.001,a.currentTime+.5);o.start();o.stop(a.currentTime+.52);}catch(_){}}
function najaviNovi(){try{if(navigator.vibrate)navigator.vibrate([220,110,220]);}catch(_){}beep();var b=document.getElementById('novibanner');if(b)setTimeout(function(){b.style.opacity='0';},3500);}
function render(d){
  const app=document.getElementById('app');
  _lastD=d; _krajMode=false;
  // Ime mehaničara gore — da svatko odmah vidi je li ovo NJEGOV popis (kriva poveznica = tuđe ime).
  var w=document.getElementById('who'); if(w) w.textContent = d.ime ? ('  ·  👤 '+d.ime) : '';
  if(d.greska){app.innerHTML='<div class="greska">'+esc(d.greska)+'</div>';return;}
  if(d.nema){app.innerHTML='<div class="kart"><div class="info">'+T('nemaVise')+'<br/>'+T('javiPoslovodji')+'</div></div>'+opciGumb(d);vezOpci(d);return;}
  if(d.gotov_za_danas){app.innerHTML='<div class="kart"><div class="info"><b>'+T('gotovDanas')+'</b><br/>'+T('spremljeno1')+'</div></div>';return;}
  if(d.parkirano){app.innerHTML='<div class="kart"><div class="info">'+T('zabiljezeno')+'<br/>'+T('spremljeno2')+'</div></div>';return;}
  if(d.pregledar){ renderPopis(d); return; }
  let cij='';  // iznos norme skriven za sad (dok testiramo poruke)
  const radi=d.stanje==='radu';
  app.innerHTML=
   (d._novi?'<div class="novibanner" id="novibanner">'+T('noviZadatak')+'</div>':'')
   +'<div class="kart'+(d._novi?' novi':'')+'"><div class="gb">'+esc(d.gb)+'</div>'
   +'<div class="meta">'+esc([d.vozilo,d.reg].filter(Boolean).join(' · '))+'</div>'
   +operacija(d.kategorija,d.opis)+'<div class="opis">'+esc(d.opis)+'</div>'+cij
   +(radi?'<div class="stanje radi">'+T('mjeracRadi')+'</div>':'')
   +(d.preostalo>0?'<div class="stanje">'+T('uRedu',{n:d.preostalo})+'</div>':'')
   +'</div>'
   +videoHtml(d.video)
   +'<div class="gumbi">'
   +(radi?'':'<button class="b-poc">'+T('poc')+'</button>')
   +'<button class="b-got">'+T('got')+'</button>'
   +'<button class="b-dij">'+T('dij')+'</button>'
   +'<button class="b-ned">'+T('ned')+(d.udaljenost_m!=null?' ('+udalj(d.udaljenost_m)+')':'')+'</button>'
   +'<button class="b-nije">'+T('nije')+'</button>'
   +'</div>'+opciGumb(d);
  var bp=document.querySelector('.b-poc'); if(bp) bp.onclick=function(){akc('pocinjem')};
  var bg=document.querySelector('.b-got'); if(bg) bg.onclick=function(){akc('gotovo')};
  var bd=document.querySelector('.b-dij'); if(bd) bd.onclick=function(){dijelovi()};
  var bu=document.querySelector('.b-ned'); if(bu) bu.onclick=function(){akc('nedostupan')};
  var bn=document.querySelector('.b-nije'); if(bn) bn.onclick=function(){akc('nije-gotovo')};
  vezOpci(d);
  if(d._novi) najaviNovi();
}
// 🏭 RADIONA – opći radovi (GB 400, #480): radnik sam odabere posao bez vozila i vrijeme krene.
function opciGumb(d){ if(!d||!d.opci_radovi||!d.opci_radovi.length) return '';
  return '<div class="gumbi" style="margin-top:22px"><button class="b-opci">'+T('opci')+'</button></div>'; }
function vezOpci(d){ var b=document.querySelector('.b-opci'); if(b) b.onclick=function(){renderOpci(d)}; }
function renderOpci(d){
  const app=document.getElementById('app');
  let h='<div class="kart"><div class="gb" style="font-size:24px">'+T('opci')+'</div><div class="meta">GB 400 · '+T('opciOdaberi')+'</div></div><div class="gumbi">';
  (d.opci_radovi||[]).forEach(function(p,i){ h+='<button class="b-opci-p" data-i="'+i+'">'+esc(opciNaziv(p))+'</button>'; });
  h+='<button class="b-odustani b-opci-x">'+T('natrag')+'</button></div>';
  app.innerHTML=h;
  document.querySelectorAll('.b-opci-p').forEach(function(b){ b.onclick=function(){ pokreniOpci(d.opci_radovi[parseInt(b.getAttribute('data-i'),10)], b); }; });
  var x=document.querySelector('.b-opci-x'); if(x) x.onclick=function(){ render(d); };
}
async function pokreniOpci(posao, btn){
  if(busy)return; busy=true;
  document.querySelectorAll('.b-opci-p').forEach(function(b){b.disabled=true;}); if(btn) btn.textContent='…';
  const prije=_lastD;
  const {status,j}=await api('opci-rad',{posao:posao});
  busy=false;
  if(status>=400){ alert((j&&j.detail)||T('greska')); if(prije) render(prije); else ucitaj(); return; }
  render(j); prevZid=(j&&j.zadatak_id)||null;
}
// 📺 Upute iz videa (YouTube → koraci, dijelovi, alat, momenti, upozorenja) — sklopivo.
function vrijeme(s){s=Math.max(0,parseInt(s,10)||0);var h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=s%60;return (h?h+':'+String(m).padStart(2,'0'):m)+':'+String(x).padStart(2,'0');}
function ytLink(id,t){return 'https://youtu.be/'+encodeURIComponent(id)+(t?'?t='+(parseInt(t,10)||0):'');}
function videoHtml(v){
  if(!v||!v.upute)return '';
  var u=v.upute, h='';
  if(u.sazetak) h+='<div class="vu-saz">'+esc(u.sazetak)+'</div>';
  if(u.upozorenja&&u.upozorenja.length){h+='<div class="vu-upoz"><b>⚠️ '+T('vUpoz')+'</b><ul>'+u.upozorenja.map(function(x){return '<li>'+esc(x)+'</li>';}).join('')+'</ul></div>';}
  if(u.koraci&&u.koraci.length){
    h+='<div class="vu-nasl">'+T('vKoraci')+'</div><ol class="vu-kor">';
    u.koraci.forEach(function(k){
      h+='<li><a class="vu-t" href="'+ytLink(v.video_id,k.t)+'" target="_blank" rel="noopener">▶ '+vrijeme(k.t)+'</a> '+esc(k.opis)
        +(k.slika?'<a href="'+ytLink(v.video_id,k.t)+'" target="_blank" rel="noopener"><img class="vu-img" loading="lazy" src="'+esc(k.slika)+'" alt=""></a>':'')+'</li>';
    });
    h+='</ol>';
  }
  if(u.dijelovi&&u.dijelovi.length){h+='<div class="vu-nasl">'+T('vDijelovi')+'</div><ul class="vu-ul">'+u.dijelovi.map(function(x){return '<li>'+esc(x.naziv)+(x.kolicina?' · '+esc(x.kolicina):'')+(x.oe?' <span class="vu-oe">OE '+esc(x.oe)+'</span>':'')+'</li>';}).join('')+'</ul>';}
  if(u.alat&&u.alat.length){h+='<div class="vu-nasl">'+T('vAlat')+'</div><ul class="vu-ul">'+u.alat.map(function(x){return '<li>'+esc(x)+'</li>';}).join('')+'</ul>';}
  if(u.momenti&&u.momenti.length){h+='<div class="vu-nasl">'+T('vMomenti')+'</div><ul class="vu-ul">'+u.momenti.map(function(x){return '<li>'+esc(x.sto)+': <b>'+esc(x.vrijednost)+'</b></li>';}).join('')+'</ul>';}
  h+='<a class="vu-video" href="'+ytLink(v.video_id,0)+'" target="_blank" rel="noopener">▶ '+T('vPogledaj')+'</a>';
  return '<details class="kart vu"'+(VU_OTV?' open':'')+' ontoggle="VU_OTV=this.open"><summary>📺 '+T('vNaslov')+'<span class="vu-str"></span>'+(u.naslov?'<span class="vu-sub">'+esc(u.naslov)+'</span>':'')+'</summary>'+h+'</details>';
}
var VU_OTV=false;
function renderPopis(d){
  const app=document.getElementById('app');
  _lastD=d; _krajMode=false;
  const lista=d.popis||[];
  if(!lista.length){app.innerHTML='<div class="kart"><div class="info"><b>'+T('nemaPregleda')+'</b><br/>'+T('sveGotovo')+'</div></div>';return;}
  let h='<div class="pregbroj">'+T('tvojiPregledi')+' '+lista.length+'</div>';
  for(const s of lista){
    var rokLinija = (s.rok && !/rok/i.test(s.opis||'')) ? '<div class="rok">'+T('rok')+' '+esc(s.rok)+'</div>' : '';
    h+='<div class="kart"><div class="gb">'+esc(s.gb)+'</div>'
      +'<div class="meta">'+esc([s.vozilo,s.reg].filter(Boolean).join(' · '))+'</div>'
      +operacija(s.kategorija,s.opis)+'<div class="opis">'+esc(s.opis)+'</div>'+rokLinija
      +'<div class="gumbi"><button class="b-stavka" data-zid="'+s.zadatak_id+'" data-gb="'+esc(s.gb)+'">'+T('gotovoKv')+'</button></div>'
      +'</div>';
  }
  app.innerHTML=h;
  document.querySelectorAll('.b-stavka').forEach(function(b){
    b.onclick=function(){
      if(!confirm(T('oznaciGotovo',{gb:b.getAttribute('data-gb')})))return;
      gotovoStavka(parseInt(b.getAttribute('data-zid'),10), b);
    };
  });
}
async function gotovoStavka(zid, btn){
  if(busy)return; busy=true;
  if(btn){btn.disabled=true; btn.textContent='…';}
  const {status,j}=await api('gotovo-stavka',{zadatak_id:zid});
  busy=false;
  if(status>=400){render({greska:(j.detail||T('greska'))});return;}
  render(j);
}
// 🚚 #1017: „Vozilo je napustilo radionu" — prozor onome tko je zadnji radio na operaciji.
function izlazakPrikazi(lista){
  if(!lista||!lista.length||document.getElementById('izlazak'))return;
  var o=lista[0];
  var w=document.createElement('div');w.id='izlazak';
  w.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;padding:16px;z-index:9999';
  w.innerHTML='<div class="kart" style="max-width:440px;width:100%;margin:0"><div class="gb" style="font-size:20px;margin-bottom:8px">'+esc(T('izNaslov'))+'</div>'
    +'<div style="font-size:17px;line-height:1.4">'+esc(T('izTekst',{gb:o.gb,broj:o.broj,d:udalj(o.udaljenost_m)}))+'</div>'
    +((o.operacije&&o.operacije.length)?'<div style="font-size:17px;line-height:1.4;margin-top:10px"><b>'+esc(T('izOps',{ops:o.operacije.join(', ')}))+'</b></div>':'')
    +'<div style="font-size:17px;line-height:1.4;margin:10px 0 14px">'+esc(T('izPitanje'))+'</div>'
    +'<div class="gumbi"><button class="b-poc" id="izOk">'+esc(T('izOk'))+'</button></div></div>';
  document.body.appendChild(w);
  document.getElementById('izOk').onclick=async function(){
    this.disabled=true;
    try{await api('izlazak-zatvori',{id:o.id});}catch(_){}
    w.remove();izlazakPrikazi(lista.slice(1));
  };
}
async function ucitaj(){const {status,j}=await api('stanje');if(status===403){render({greska:j.detail||T('nijeZaTebe')});return;}if(status>=400){render({greska:(j.detail||T('greska'))});return;}render(j);izlazakPrikazi(j&&j.izlazak);prevZid=(j&&j.zadatak_id)||null;var od=dijUcitaj();if(od){if(j&&j.zadatak_id&&j.zadatak_id===od.zid&&!j.pregledar&&!j.nema&&!j.gotov_za_danas&&!j.parkirano)dijelovi(od);else dijObrisi();}}
async function akc(a){if(busy)return;busy=true;const prije=prevZid;const {status,j}=await api(a);busy=false;if(status===403){render({greska:j.detail});return;}if(status>=400){render({greska:(j.detail||T('greska'))});return;}if(j&&j.zadatak_id&&prije&&j.zadatak_id!==prije)j._novi=true;render(j);prevZid=(j&&j.zadatak_id)||null;}
var _dijFotke=[];
// Smanji sliku u pregledniku prije slanja (dulji rub do 1600 px, JPEG ~0.82) —
// da disk/podaci ostanu mali; ako ne uspije, šalje se original.
function smanjiSliku(file){
  return new Promise(function(res){
    if(!file||(file.type||'').slice(0,6)!=='image/'){res(file);return;}
    var url=URL.createObjectURL(file); var img=new Image();
    img.onload=function(){
      URL.revokeObjectURL(url);
      var MAX=1600,w=img.width,h=img.height;
      if(!w||!h||(w<=MAX&&h<=MAX)){res(file);return;}
      var s=Math.min(MAX/w,MAX/h),cw=Math.round(w*s),ch=Math.round(h*s);
      var c=document.createElement('canvas'); c.width=cw; c.height=ch;
      try{ c.getContext('2d').drawImage(img,0,0,cw,ch); }catch(e){ res(file); return; }
      c.toBlob(function(b){ res(b&&b.size?b:file); },'image/jpeg',0.82);
    };
    img.onerror=function(){ URL.revokeObjectURL(url); res(file); };
    img.src=url;
  });
}
async function fotoUpload(file){
  const slika=await smanjiSliku(file);
  var fd=new FormData(); fd.append('uredjaj',uredjaj()); fd.append('jezik',L); fd.append('slika',slika,'dio.jpg');
  const r=await fetch('/api/dispecer/z/'+TOKEN+'/dijelovi-foto',{method:'POST',body:fd});
  let j={}; try{j=await r.json()}catch(e){}
  if(r.status>=400||!j.url) throw new Error((j&&j.detail)||T('greska'));
  return j.url;
}
// Android zna ugasiti preglednik dok je otvorena kamera (#362) — stranica se nakon
// slikanja učita iznova na glavni ekran, bez „Pošalji". Zato se ekran „Nemam dijelova"
// (naziv + već poslane slike) pamti na mobitelu i sam se vrati nakon ponovnog učitavanja.
var DIJ_KLJUC='bravel_dij_'+TOKEN;
function dijSpremi(){ try{ localStorage.setItem(DIJ_KLJUC, JSON.stringify({naziv:((document.getElementById('dij-naziv')||{}).value||''), fotke:_dijFotke, zid:prevZid, t:Date.now()})); }catch(_){ } }
function dijObrisi(){ try{ localStorage.removeItem(DIJ_KLJUC); }catch(_){ } }
function dijUcitaj(){ try{ var o=JSON.parse(localStorage.getItem(DIJ_KLJUC)||'null'); if(o&&o.t&&Date.now()-o.t<3*3600*1000) return o; }catch(_){ } dijObrisi(); return null; }
function dijelovi(obnovi){
  if(busy)return;
  _dijFotke=(obnovi&&Array.isArray(obnovi.fotke))?obnovi.fotke.slice():[];
  const app=document.getElementById('app');
  app.innerHTML=''
    +'<div class="kart">'
    +'<div class="opis" style="margin-bottom:8px">'+T('kojiDio')+'</div>'
    +'<input id="dij-naziv" style="width:100%;box-sizing:border-box;padding:12px;font-size:17px;border:1px solid #ccc;border-radius:10px" placeholder="'+T('kojiDio')+'">'
    +'<div id="dij-thumbs" style="display:flex;gap:6px;flex-wrap:wrap;margin:10px 0 0"></div>'
    +'<input id="dij-file" type="file" accept="image/*" capture="environment" style="display:none">'
    +'<button class="b-foto" style="width:100%;margin-top:10px">📷 '+T('slikaDio')+'</button>'
    +'</div>'
    +'<div class="gumbi">'
    +'<button class="b-posalji">'+T('posalji')+'</button>'
    +'<button class="b-odustani">'+T('odustani')+'</button>'
    +'</div>';
  const fi=document.getElementById('dij-file');
  const ni=document.getElementById('dij-naziv');
  if(obnovi&&obnovi.naziv) ni.value=obnovi.naziv;
  _dijFotke.forEach(function(url){ document.getElementById('dij-thumbs').innerHTML+='<img src="'+esc(url)+'" style="width:72px;height:72px;object-fit:cover;border-radius:8px;border:1px solid #ccc">'; });
  ni.oninput=dijSpremi;
  dijSpremi();
  document.querySelector('.b-foto').onclick=function(){ dijSpremi(); fi.click(); };
  fi.onchange=async function(){
    const f=fi.files&&fi.files[0]; fi.value=''; if(!f)return;
    const btn=document.querySelector('.b-foto'); btn.disabled=true; btn.textContent='…';
    try{
      const url=await fotoUpload(f); _dijFotke.push(url); dijSpremi();
      document.getElementById('dij-thumbs').innerHTML+='<img src="'+esc(url)+'" style="width:72px;height:72px;object-fit:cover;border-radius:8px;border:1px solid #ccc">';
    }catch(e){ alert(e.message||T('greska')); }
    btn.disabled=false; btn.textContent='📷 '+T('slikaDio');
    // nakon slikanja pokaži „Pošalji" (na uskom ekranu zna ostati ispod ruba)
    try{ document.querySelector('.b-posalji').scrollIntoView({behavior:'smooth',block:'center'}); }catch(_){ }
  };
  document.querySelector('.b-odustani').onclick=function(){ dijObrisi(); if(_lastD)render(_lastD); else ucitaj(); };
  document.querySelector('.b-posalji').onclick=async function(){
    if(busy)return; busy=true;
    const naziv=((document.getElementById('dij-naziv')||{}).value||'').trim();
    const prije=prevZid;
    const {status,j}=await api('dijelovi',{naziv:naziv,fotografije:_dijFotke});
    busy=false;
    if(status>=400){render({greska:(j.detail||T('greska'))});return;}
    dijObrisi();
    if(j&&j.zadatak_id&&prije&&j.zadatak_id!==prije)j._novi=true;
    render(j); prevZid=(j&&j.zadatak_id)||null;
  };
}
var _krajZad=null;   // zadatak na kojem radi (za pitanje kraja smjene)
async function krajPrompt(){
  const app=document.getElementById('app');
  _krajMode=true; _lastD=null;
  if(_krajZad===null && !PROBA){
    try{ const {status,j}=await api('stanje'); _krajZad=(status<400&&j&&j.zadatak_id&&j.stanje==='radu')?j:false; }catch(e){ _krajZad=false; }
  }
  const z=_krajZad||null;
  // 15:00 (Toni 19.11.2026.): klikni je li zadatak gotov ili nije — ili ostaješ dulje.
  app.innerHTML=
   '<div class="banner">'+T('krajVremena')+'<br/>'+(z?T('jeLiGotov'):T('gotovIliOstajes'))+'</div>'
   +(z?'<div class="kart"><div class="gb">GB '+esc(z.gb)+'</div><div class="opis">'+esc(z.opis||'')+'</div></div>':'')
   +'<div class="gumbi">'
   +(z?'<button class="b-got">✅ '+T('got')+'</button>':'')
   +'<button class="b-kraj">'+(z?'⏸ '+T('nije'):T('gotovDanas'))+'</button>'
   +'<button class="b-ostaje">'+T('ostajem')+'</button>'
   +'</div>';
  if(z) document.querySelector('.b-got').onclick=function(){smjena('gotovo')};
  document.querySelector('.b-ostaje').onclick=function(){smjena('ostajem')};
  document.querySelector('.b-kraj').onclick=function(){smjena('gotov')};
}
async function smjena(odg){
  if(busy)return;
  if(PROBA){
    if(odg==='gotov'||odg==='gotovo'){render({gotov_za_danas:true});}
    else{document.getElementById('app').innerHTML='<div class="kart"><div class="info">'+T('ostajemProba')+'</div></div>';}
    return;
  }
  busy=true;const {status,j}=await api('smjena',{odgovor:odg});busy=false;
  if(status===403){render({greska:j.detail});return;}
  if(status>=400){render({greska:(j.detail||T('greska'))});return;}
  render(j);
}
const PARAMS=new URLSearchParams(location.search);
const PROBA=PARAMS.get('proba')==='1';
document.querySelectorAll('.lang-b').forEach(function(b){ b.onclick=function(){ setLang(b.getAttribute('data-l')); }; });
updateChrome();
if(PARAMS.get('kraj')==='1'){ krajPrompt(); } else { ucitaj(); }
</script>
</body></html>"""


@page_router.get("/z/{token}", response_class=HTMLResponse)
def z_stranica(token: str):
    """Login-less stranica mehaničara. Sama ljuska; podaci idu kroz /api/dispecer/z/."""
    return HTMLResponse(_HTML.replace("__TOKEN__", token))
