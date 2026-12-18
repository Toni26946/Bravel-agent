"""Dijelovi ušli, a nisu izašli (Toni 09.12.2026.).

Popis stavki primki (roba zaprimljena na skladište) koje još NISU izdane na radni nalog —
s danima koliko stoje, dobavljačem, primkom i iznosom. Vidi ga skladištar i voditelji
(Skladište → „Ušlo, nije izašlo"), a skladištar ponedjeljkom ujutro dobije WhatsApp
podsjetnik („X parts received but not issued for > 7 days, please check: <link>").

Koliko stavke još „visi":
- Primka je poslana u Apross i stavka ima šifru → STANJE U APROSSU je istina (izdatnicu je
  mogao napraviti i izravno u Aprossu). Stanje šifre se dijeli na primke od NAJNOVIJE prema
  starijoj (prvo izlazi najstarija roba), umanjeno za izdatnice iz RN-a koje još čekaju
  slanje u Apross; nikad više od onoga što na primki nije razduženo.
- Inače (Apross nedostupan, primka nije poslana, nema šifre) → primljeno − razduženo na
  primki − ručne izdatnice iste šifre (bez primke), najstarije primke prve.
Storno primke / povrati se ne broje.
Stavke označene kao OSNOVNO SREDSTVO (`os`, Toni 17.12.2026.) izdaju se u Aprossu, ne na nalog:
u računu ostaju (da stanje u Aprossu ne „prijeđe" na druge primke iste šifre), ali se na popisu,
u prijedlozima i u podsjetniku ne prikazuju — osim kad se izričito traže (`s_os`).

Podsjetnik (WhatsApp, kroz bravel-agent predložak `poruka_dispecera` — radi i izvan 24 h
prozora) je UGAŠEN dok se izričito ne upali postavkom `neizdano_wa`:
  "" = ugašeno · "test" = ide samo na probnog primatelja · "on" = ide skladištarima s popisa.
"""
import asyncio
import logging
from collections import defaultdict
from datetime import date
from difflib import SequenceMatcher

from .config import settings
from .database import SessionLocal
from .models import Izdatnica, Korisnik, Postavka, Primka

log = logging.getLogger("neizdano")

DANI_PODSJETNIK = 7          # u podsjetniku: stoji dulje od 7 dana
OD_SATA = 7                  # ponedjeljkom od 7 h (HR)
URL = "/skladiste/neizdano"
_INTERVAL = 600

K_NACIN = "neizdano_wa"                  # "" | "test" | "on"
K_PRIMATELJI = "neizdano_wa_primatelji"  # korisnička imena (zarez) — kad je "on"
K_TEST = "neizdano_wa_test"              # korisničko ime probnog primatelja — kad je "test"
K_TJEDAN = "neizdano_wa_tjedan"          # zadnji ISO tjedan u kojem je poslano
ZADANI_PRIMATELJI = "akshay"
ZADANI_TEST = "toni"


def _kol(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def _apross_stanje(db) -> dict | None:
    """{šifra: ukupno stanje} iz Aprossa (keš 2 min, narudzbe._apross_stanje) ili None."""
    try:
        from .routers.narudzbe import _apross_stanje as st
        mapa = st(db)
    except Exception as e:  # noqa: BLE001 — Apross nedostupan → računa se iz RN-a
        log.info("Apross stanje nedostupno: %s", e)
        return None
    if mapa is None:
        return None
    return {sif: sum(x[1] for x in lst) for sif, lst in mapa.items()}


def _raspored(s: dict, za: list[dict], ost: float) -> list[dict]:
    """Upisani GB-ovi stavke s količinom koja na svakom JOŠ nije razdužena: [{gb, kolicina}].
    Raspored „za vozilo" umanjen za razduženja na isti GB; zbroj nikad veći od neizdanog."""
    from .izdatnice_auto import gb_kljuc
    razd: dict[str, float] = defaultdict(float)
    for x in (s.get("razduzenja") or []):
        if isinstance(x, dict) and x.get("gb"):
            razd[gb_kljuc(x.get("gb"))] += _kol(x.get("kolicina"))
    out, slobodno = [], ost
    for z in za:
        if z.get("skladiste") or not z.get("gb"):
            continue
        k = gb_kljuc(z.get("gb"))
        kol = _kol(z.get("kolicina")) or _kol(s.get("kolicina"))   # stari upis bez količine = cijela stavka
        uzeto = min(kol, razd[k])
        razd[k] -= uzeto
        kol = round(min(kol - uzeto, slobodno), 4)
        if kol > 1e-9:
            out.append({"gb": str(z.get("gb")), "kolicina": kol})
            slobodno -= kol
    return out


def neizdani_dijelovi(db, danas: date | None = None, stanje: dict | None | bool = True,
                      s_os: bool = False) -> dict:
    """{redovi, apross} — svaka stavka primke koja još nije (sva) izdana.
    `stanje`: True = dohvati iz Aprossa, None = bez Aprossa, dict = zadano (testovi).
    `s_os`: uključi i stavke označene kao osnovno sredstvo (red tada nosi `os: True`)."""
    danas = danas or date.today()
    if stanje is True:
        stanje = _apross_stanje(db)
    red = []
    for p in db.query(Primka).all():
        if p.je_storno or p.duplikat_od_id:
            continue
        d = p.datum or (p.kreiran.date() if p.kreiran else danas)
        for idx, s in enumerate(p.stavke or []):
            if not isinstance(s, dict):
                continue
            kol = _kol(s.get("kolicina"))
            if kol <= 0:
                continue
            razd = sum(_kol(r.get("kolicina")) for r in (s.get("razduzenja") or []) if isinstance(r, dict))
            try:
                sif = int(s.get("sifra")) if s.get("sifra") not in (None, "") else None
            except (TypeError, ValueError):
                sif = None
            red.append({"p": p, "d": d, "idx": idx, "s": s, "sif": sif, "kol": kol,
                        "ost": max(0.0, round(kol - razd, 4)), "izvor": "rn", "os": bool(s.get("os"))})

    po_aprossu, ostali = [], []
    for r in red:
        (po_aprossu if stanje is not None and r["p"].apross_broj and r["sif"] else ostali).append(r)
    if po_aprossu:
        # Izdatnice iz RN-a koje još nisu u Aprossu — tamo je roba još „na stanju".
        ceka = defaultdict(float)
        for i in db.query(Izdatnica).filter(Izdatnica.apross_broj.is_(None)).all():
            if i.artikl_sifra:
                ceka[i.artikl_sifra] += _kol(i.kolicina)
        ostaje = {sif: _kol(st) - ceka.get(sif, 0.0) for sif, st in stanje.items()}
        for r in sorted(po_aprossu, key=lambda r: (r["d"], r["p"].id, r["idx"]), reverse=True):
            dio = max(0.0, min(r["ost"], ostaje.get(r["sif"], 0.0)))
            ostaje[r["sif"]] = ostaje.get(r["sif"], 0.0) - dio
            r["ost"], r["izvor"] = round(dio, 4), "apross"
    if ostali:
        # Ručne izdatnice (bez primke) iste šifre troše najstarije primke prve.
        rucne = defaultdict(float)
        for i in db.query(Izdatnica).filter(Izdatnica.primka_id.is_(None)).all():
            if i.artikl_sifra:
                rucne[i.artikl_sifra] += _kol(i.kolicina)
        for r in sorted(ostali, key=lambda r: (r["d"], r["p"].id, r["idx"])):
            if r["sif"] and rucne.get(r["sif"], 0) > 0:
                dio = min(r["ost"], rucne[r["sif"]])
                rucne[r["sif"]] -= dio
                r["ost"] = round(r["ost"] - dio, 4)

    out = []
    for r in red:
        if r["ost"] <= 1e-9 or (r["os"] and not s_os):
            continue
        p, s = r["p"], r["s"]
        cij = _kol(s.get("cijena")) if s.get("cijena") not in (None, "") else None
        za = [z for z in (s.get("za") or []) if isinstance(z, dict)]
        out.append({
            "raspored": _raspored(s, za, r["ost"]),
            "bez_prijedloga": bool(s.get("bez_prijedloga")),
            "bez_gb": [str(g) for g in (s.get("bez_gb") or []) if g],
            "primka_id": p.id, "idx": r["idx"], "datum": r["d"].isoformat(),
            "dani": (danas - r["d"]).days, "dobavljac": p.dobavljac,
            "broj_otpremnice": p.broj_otpremnice, "apross_primka": p.apross_broj,
            "upisao": p.kreirao.ime if p.kreirao else None,
            "izuzeta": p.izuzeta,   # primka osobe čije se primke ne uzimaju u obzir (Toni 17.12.2026.)
            "artikl": s.get("artikl"), "sifra": r["sif"], "jedinica": s.get("jedinica") or "kom",
            "primljeno": r["kol"], "neizdano": r["ost"], "cijena": cij,
            "iznos": round(r["ost"] * cij, 2) if cij is not None else None,
            "za_gb": [str(z.get("gb")) for z in za if not z.get("skladiste") and z.get("gb")],
            "skladiste": any(z.get("skladiste") for z in za), "izvor": r["izvor"], "os": r["os"],
            "os_gb": (str(s.get("os_gb")) if r["os"] and s.get("os_gb") else None),   # GB osnovnog sredstva
        })
    out.sort(key=lambda x: (-x["dani"], x["dobavljac"] or "", x["primka_id"], x["idx"]))
    return {"redovi": out, "apross": stanje is not None}


def sazetak(redovi: list[dict], dani: int = DANI_PODSJETNIK) -> tuple[int, float]:
    """(broj stavki, iznos EUR) koje stoje dulje od `dani` dana."""
    stari = [r for r in redovi if r["dani"] > dani]
    return len(stari), round(sum(r["iznos"] or 0 for r in stari), 2)


# --- WhatsApp podsjetnik --------------------------------------------------------------------
def _postavka(db, kljuc: str, zadano: str = "") -> str:
    p = db.get(Postavka, kljuc)
    return (p.vrijednost or "").strip() if p and p.vrijednost is not None else zadano


def _postavi(db, kljuc: str, vrijednost: str) -> None:
    p = db.get(Postavka, kljuc)
    if p:
        p.vrijednost = vrijednost
    else:
        db.add(Postavka(kljuc=kljuc, vrijednost=vrijednost))


def broj_korisnika(k: Korisnik) -> str | None:
    """Broj iz imenika. Kao kod testa kočnica, a ako ime nije napisano isto
    („Konathukatiil" / „KONATHUKATTIL SANTHOSH AKSHAY") — jedini zapis u kojem svaka
    riječ korisnikovog imena gotovo odgovara nekoj riječi (≥ 85 % sličnosti)."""
    from .routers.cartec import _broj_korisnika
    broj = _broj_korisnika(k)
    if broj:
        return broj
    from . import imenik
    rijeci = imenik.kljuc_imena(k.ime).split()
    if len(rijeci) < 2:
        return None
    nadjeni = set()
    for z in (imenik.dohvati().get("zapisi") or []):
        zr = imenik.kljuc_imena(z.get("ime")).split()
        if z.get("broj") and all(any(SequenceMatcher(None, r, w).ratio() >= 0.85 for w in zr) for r in rijeci):
            nadjeni.add(z["broj"])
    return nadjeni.pop() if len(nadjeni) == 1 else None


def tekst_podsjetnika(k: Korisnik, n: int, iznos: float, dani: int = DANI_PODSJETNIK) -> str:
    from .poruke import jezik_od, tekst
    iz = f"{iznos:,.2f}".replace(",", " ").replace(".", ",")
    return tekst(jezik_od(k), "wa_neizdano", n=n, dani=dani, iznos=iz,
                 url=f"{settings.javni_url.rstrip('/')}{URL}")


def posalji_wa(k: Korisnik, poruka: str) -> dict:
    """Jedna poruka preko bravel-agenta (predložak poruka_dispecera). Iste brane kao dispečer:
    globalni prekidač dispecer_wa_on i test-broj."""
    if not (settings.dispecer_wa_on and settings.bravel_agent_url and settings.bravel_agent_kljuc):
        return {"poslano": False, "razlog": "WhatsApp slanje je isključeno"}
    test = (settings.dispecer_test_broj or "").strip()
    broj = test or broj_korisnika(k)
    if not broj:
        return {"poslano": False, "razlog": f"{k.ime} nema (jednoznačan) broj u imeniku"}
    try:
        import httpx
        r = httpx.post(f"{settings.bravel_agent_url.rstrip('/')}/api/vozac/nalog",
                       json={"vozac": k.ime, "broj": broj, "poruka": poruka},
                       headers={"X-Api-Key": settings.bravel_agent_kljuc}, timeout=15)
        ok = r.status_code < 300 and bool(r.json().get("ok"))
        return {"poslano": True} if ok else {"poslano": False, "razlog": f"bravel-agent {r.status_code}: {r.text[:150]}"}
    except Exception as e:  # noqa: BLE001
        return {"poslano": False, "razlog": str(e)}


def primatelji(db, nacin: str) -> list[Korisnik]:
    imena = _postavka(db, K_TEST, ZADANI_TEST) if nacin == "test" else _postavka(db, K_PRIMATELJI, ZADANI_PRIMATELJI)
    imena = {x.strip().lower() for x in imena.split(",") if x.strip()}
    return [k for k in db.query(Korisnik).filter(Korisnik.aktivan.is_(True)).all()
            if (k.korisnicko_ime or "").strip().lower() in imena]


def posalji_podsjetnik(db, nacin: str, danas: date | None = None) -> list[str]:
    """Izračunaj popis i pošalji podsjetnik primateljima za `nacin` ("test"/"on")."""
    n, iznos = sazetak(neizdani_dijelovi(db, danas)["redovi"])
    if n == 0:
        return ["nema stavki starijih od %d dana — ništa poslano" % DANI_PODSJETNIK]
    ishodi = []
    for k in primatelji(db, nacin):
        r = posalji_wa(k, tekst_podsjetnika(k, n, iznos))
        ishodi.append(f"{k.ime}: {'poslano' if r.get('poslano') else 'NIJE — ' + str(r.get('razlog'))}")
    return ishodi or ["nema primatelja"]


def _hr_now():
    from .routers.plan import _hr_now as hr
    return hr()


def _tik(db, hr=None) -> list[str]:
    """Ponedjeljkom od 7 h, jednom tjedno. Vrati ishode (prazno = ništa nije poslano)."""
    if settings.demo:
        return []
    nacin = _postavka(db, K_NACIN)
    if nacin not in ("test", "on"):
        return []
    hr = hr or _hr_now()
    if hr.weekday() != 0 or hr.hour < OD_SATA:
        return []
    g, t, _ = hr.isocalendar()
    tjedan = f"{g}-W{t:02d}"
    if _postavka(db, K_TJEDAN) == tjedan:
        return []
    ishodi = posalji_podsjetnik(db, nacin, hr.date())
    _postavi(db, K_TJEDAN, tjedan)
    db.commit()
    log.info("Podsjetnik 'ušlo, nije izašlo' (%s): %s", nacin, "; ".join(ishodi))
    return ishodi


def _krug() -> list[str]:
    with SessionLocal() as db:
        return _tik(db)


async def petlja() -> None:
    log.info("Podsjetnik 'ušlo, nije izašlo' pokrenut (ponedjeljkom od %d h).", OD_SATA)
    while True:
        try:
            await asyncio.to_thread(_krug)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — ne ruši petlju
            log.warning("Podsjetnik 'ušlo, nije izašlo' — iznimka: %s", e)
        await asyncio.sleep(_INTERVAL)
