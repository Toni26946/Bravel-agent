"""Greške u unosu primki (Toni 14.12.2026.) — za Flota OS „Automatika" (brojač grešaka po osobi koja je primku upisala).

SAMO ČITANJE: ništa ne mijenja u podacima. Tri vrste slučajeva na primkama iz zadnjih N dana:
  jedinica – količina × cijena nemoguća (npr. ulje „410 kom" po 2,44 € = bačve od 205 l upisane kao komadi)
  dvaput   – isti artikl je nedavno već kupljen za vozila u cijeloj količini (moguć dvostruki unos / narudžba)
  cijena   – jedinična cijena odskače ≥ 10× od uobičajene za istu šifru (najmanje 3 druge primke)

Prve dvije su ista pravila kao oznaka „❗ Moguća greška u unosu primke" na Skladište → Za potvrdu
(`neizdano_prijedlozi.predlozi`), ali ovdje se gledaju SVE stavke primki, ne samo one koje još vise.
Čista funkcija `nadji()` radi nad rječnicima (testira se bez baze); `slucajevi()` ih puni iz baze.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import median

from .neizdano_prijedlozi import _eur, _kol, predlozi

_ODSKOCI = 10.0        # jedinična cijena ≥ 10× (ili ≤ 1/10) medijana iste šifre
_MIN_UZORAKA = 3       # koliko drugih primki iste šifre treba za usporedbu
_MIN_IZNOS = 100.0     # sitnice ne računamo kao grešku


def _eur2(x: float) -> str:
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def nadji(primke: list[dict], od: date) -> list[dict]:
    """`primke`: [{id, datum (date|None), stavke, upisao, dobavljac, broj_otpremnice}] — sve primke
    (povijest treba za usporedbu). Vrati slučajeve za primke s datumom ≥ `od`, najnovije prve."""
    po_id = {p["id"]: {"datum": p.get("datum"), "stavke": p.get("stavke") or []} for p in primke}

    redovi = []
    for p in primke:
        if not p.get("datum"):
            continue
        for idx, s in enumerate(p.get("stavke") or []):
            if not isinstance(s, dict):
                continue
            kol = _kol(s.get("kolicina"))
            if kol <= 0:
                continue
            try:
                sif = int(s.get("sifra")) if s.get("sifra") not in (None, "") else None
            except (TypeError, ValueError):
                sif = None
            cij = _kol(s.get("cijena")) if s.get("cijena") not in (None, "") else None
            za = [z for z in (s.get("za") or []) if isinstance(z, dict)]
            redovi.append({
                "primka_id": p["id"], "idx": idx, "datum": p["datum"].isoformat(), "dobavljac": p.get("dobavljac"),
                "broj_otpremnice": p.get("broj_otpremnice"), "upisao": p.get("upisao"),
                "artikl": s.get("artikl"), "sifra": sif, "jedinica": s.get("jedinica") or "kom",
                "primljeno": kol, "neizdano": kol, "cijena": cij,
                "iznos": round(kol * cij, 2) if cij is not None else None,
                "za_gb": [str(z.get("gb")) for z in za if not z.get("skladiste") and z.get("gb")],
                "skladiste": any(z.get("skladiste") for z in za), "izvor": "rn",
            })

    # Medijan jedinične cijene po šifri (za otkrivanje odskakanja)
    cijene: dict[int, list[tuple[int, int, float]]] = {}
    for r in redovi:
        if r["sifra"] and r["cijena"] and r["cijena"] > 0:
            cijene.setdefault(r["sifra"], []).append((r["primka_id"], r["idx"], r["cijena"]))

    izlaz = []
    oznaceno = set()
    for x in predlozi(redovi, po_id, {}, None):
        if x["vrsta"] == "sumnjivo" and x["razlog"] in ("jedinica", "dvaput"):
            r = next(r for r in redovi if r["primka_id"] == x["primka_id"] and r["idx"] == x["idx"])
            if r["datum"] < od.isoformat():
                continue
            oznaceno.add((r["primka_id"], r["idx"]))
            izlaz.append(_slucaj(r, x["razlog"], x["tekst"], x["tekst_en"]))

    for r in redovi:
        k = (r["primka_id"], r["idx"])
        if k in oznaceno or r["datum"] < od.isoformat() or not r["sifra"] or not r["cijena"] or r["cijena"] <= 0:
            continue
        if (r["iznos"] or 0) < _MIN_IZNOS:
            continue
        drugi = [c for pid, i, c in cijene.get(r["sifra"], []) if (pid, i) != k and pid != r["primka_id"]]
        if len(drugi) < _MIN_UZORAKA:
            continue
        med = median(drugi)
        if med <= 0:
            continue
        omjer = r["cijena"] / med
        if omjer >= _ODSKOCI or omjer <= 1 / _ODSKOCI:
            hr = (f"Cijena {_eur2(r['cijena'])} € po {r['jedinica']} odskače {omjer:.1f}× od uobičajene "
                  f"({_eur2(med)} € po {r['jedinica']}, medijan {len(drugi)} drugih primki iste šifre); "
                  f"ukupno {_eur(r['iznos'])} €. Provjeri cijenu/količinu na otpremnici.")
            en = (f"Price €{r['cijena']:.2f} per {r['jedinica']} is {omjer:.1f}× the usual "
                  f"(€{med:.2f}, median of {len(drugi)} other receipts of the same item); total €{_eur(r['iznos'])}. "
                  f"Check price/quantity on the delivery note.")
            izlaz.append(_slucaj(r, "cijena", hr, en))

    izlaz.sort(key=lambda s: (s["datum"], s["id"]), reverse=True)
    return izlaz


def _slucaj(r: dict, vrsta: str, dokaz: str, dokaz_en: str) -> dict:
    kol, cij = r["primljeno"], r["cijena"]
    opis = f"{r['artikl'] or 'artikl'}: {kol:g} {r['jedinica']}"
    if cij is not None:
        opis += f" × {_eur2(cij)} € = {_eur2(r['iznos'])} €"
    opis += {"jedinica": " — vjerojatno krivo upisana jedinica",
             "dvaput": " — moguće upisano dvaput",
             "cijena": " — cijena odskače od uobičajene"}[vrsta]
    return {"id": f"{r['primka_id']}-{r['idx']}", "primka_id": r["primka_id"], "datum": r["datum"],
            "vrsta": vrsta, "opis": opis, "upisao": r.get("upisao"), "dokaz": dokaz, "dokaz_en": dokaz_en,
            "eur": r["iznos"] or 0.0, "dobavljac": r.get("dobavljac"), "broj_otpremnice": r.get("broj_otpremnice")}


def slucajevi(db, dana: int = 60, danas: date | None = None) -> list[dict]:
    from .models import Primka
    danas = danas or date.today()
    primke = []
    for p in db.query(Primka).all():
        if p.je_storno or p.duplikat_od_id:
            continue
        primke.append({"id": p.id, "datum": p.datum or (p.kreiran.date() if p.kreiran else None),
                       "stavke": p.stavke or [], "upisao": p.kreirao.ime if p.kreirao else None,
                       "dobavljac": p.dobavljac, "broj_otpremnice": p.broj_otpremnice})
    return nadji(primke, danas - timedelta(days=dana))
