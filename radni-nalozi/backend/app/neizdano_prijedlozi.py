"""Prijedlozi „kamo je otišlo" za stavke s popisa „Ušlo, nije izašlo" (Toni 14.12.2026.).

Sustav za svaku stavku primke koja još visi predloži jedno od:
  nalog     – dio je (vjerojatno) ugrađen na vozilo GB / nalog → ✅ razdužuje na taj nalog
  polica    – dio je na polici / zalihi skladišta → ✅ ostaje na zalihi (potvrđena polica)
  sumnjivo  – unos izgleda krivo (količina/jedinica, skupo bez namjene, dvaput naručeno)

Prijedlog ne mijenja ništa sam od sebe: skladištar ga potvrdi (✅) ili ispravi (✏️).
Svaki ispravak postaje PRAVILO po šifri artikla (`PraviloNeizdano`) koje se primijeni na sve
iduće stavke iste šifre. Ništa se ne briše, a u Apross ide samo ono što osoba potvrdi
(razduženje na nalog → izdatnica → postojeće automatsko slanje).

Čista funkcija `predlozi()` radi nad rječnicima (testira se bez baze); `izgradi()` ih puni iz baze.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from .izdatnice_auto import gb_kljuc

# Potrošni materijal / standardne zalihe: ide na policu, ne na jedan nalog.
_KONZUMNO = re.compile(
    r"filt|ulje|oil|antifriz|tekućin|tekucin|adblue|mast\b|grease|žarulj|zarulj|osigur|vijak|vij\.|matic|mat\.|"
    r"podlošk|podlosk|pl\.pod|brtv|o-prsten|simering|spojnic|stopica|vezic|traka|boja|razrjeđ|razrjed|"
    r"ljepilo|silikon|četka|cetka|rukavic|spužv|spuzv|brus|sapun|sprej|čep|cep|zatik|splint|kabelsk",
    re.I)
_ULJE = re.compile(r"ulje|oil|pantherol|antifriz|mast\b", re.I)
_SKUPO = 300.0     # € po stavci: skuplje bez GB-a/skladišta = „za koje vozilo?"
_PONOVLJENO_DANA = 14


@dataclass(frozen=True)
class Parametri:
    """Pragovi pravila prijedloga. Zadane vrijednosti = ručno dogovorena pravila (14.12.2026.);
    samoučenje (`samoucenje.py`) ih smije mijenjati samo kad probni račun nad povijesnim primkama
    digne poklapanje za ≥ 2 boda — svaka promjena je verzija koja se može vratiti."""
    jedinica_kol_min: float = 100.0     # ulje: „kom" od ≥ toliko ...
    jedinica_cijena_max: float = 5.0    # ... po cijeni ispod toliko € = vjerojatno litre
    dvaput_dana: int = _PONOVLJENO_DANA  # ista šifra već kupljena za vozila unutar tolikih dana
    dvaput_iznos_min: float = 100.0     # i stavka vrijedi barem toliko €
    skupo_min: float = _SKUPO           # skupo bez GB-a/skladišta
    potrosno_cijena_max: float = 100.0  # potrošni materijal je jeftiniji od toga


ZADANI = Parametri()

# Dopuštene vrijednosti za samoučenje (granice: parametar nikad ne izlazi iz ovih popisa).
MREZA: dict[str, tuple] = {
    "jedinica_kol_min": (30.0, 50.0, 100.0, 200.0),
    "jedinica_cijena_max": (2.0, 5.0, 10.0, 20.0),
    "dvaput_dana": (7, 10, 14, 21, 30, 45),
    "dvaput_iznos_min": (50.0, 100.0, 200.0, 300.0, 500.0),
    "skupo_min": (150.0, 300.0, 500.0, 1000.0),
    "potrosno_cijena_max": (30.0, 50.0, 100.0, 200.0),
}


def _kol(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def _eur(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


# Pogađanje „na koje je vozilo dio otišao" se NE pokazuje skladištarima (Toni 15.12.2026.): na
# povijesnim primkama s poznatim vozilom točnost se nije dala potvrditi (1 pogodak od 9). Račun
# (neizdano_vozilo) ostaje za mjerenje na suho; dok je ovo False, kartice nemaju ni tekst
# „Mogući nalog" ni gumb vozila.
PRIJEDLOG_VOZILA = False


def predlozi(redovi: list[dict], primke: dict[int, dict], nalozi_po_gb: dict[str, list[dict]],
             pravila: dict[int, dict] | None = None, parametri: Parametri | None = None,
             vozilo: dict | None = None) -> list[dict]:
    """Za svaki red iz `neizdani_dijelovi` vrati prijedlog (dict s ključevima primka_id, idx,
    vrsta, pouzdanost, gb, nalog_id, tekst, tekst_en, razlog).

    `vozilo` = {"nalozi": [...], "danas": date} (neizdano_vozilo.ucitaj): kad je zadano, stavke bez GB-a i
    bez oznake skladišta dobiju kandidate „na koje je vozilo / nalog otišao" (15.12.2026.). Probni račun
    samoučenja ga ne zadaje, pa njegova poklapanja ostaju usporediva."""
    from . import neizdano_vozilo as nv
    pravila = pravila or {}
    pr_ = parametri or ZADANI
    # Prethodne kupnje iste šifre: [(datum, primka_id, ukupno_za_vozila, kolicina)]
    kupnje: dict[int, list[tuple]] = defaultdict(list)
    for pid, p in primke.items():
        d = p.get("datum")
        for s in p.get("stavke") or []:
            if not isinstance(s, dict) or not s.get("sifra"):
                continue
            za_v = sum(_kol(z.get("kolicina")) for z in (s.get("za") or [])
                       if isinstance(z, dict) and not z.get("skladiste") and z.get("gb"))
            try:
                kupnje[int(s["sifra"])].append((d, pid, za_v, _kol(s.get("kolicina")),
                                                [str(z.get("gb")) for z in (s.get("za") or [])
                                                 if isinstance(z, dict) and not z.get("skladiste") and z.get("gb")]))
            except (TypeError, ValueError):
                pass

    out = []
    for r in redovi:
        naziv = r.get("artikl") or ""
        n_l = naziv.lower()
        sif = r.get("sifra")
        iznos = r.get("iznos") or 0.0
        kol = _kol(r.get("primljeno"))
        cij = r.get("cijena")
        za_gb = list(r.get("za_gb") or [])
        base = {"primka_id": r["primka_id"], "idx": r["idx"], "gb": None, "nalog_id": None}

        def dodaj(vrsta, pouz, razlog, hr, en, gb=None, nalog=None):
            kand = base.get("kandidati")
            if kand and vrsta != "nalog":      # naznaka (najviše JEDNO vozilo), prijedlog ostaje isti
                hr += f" Mogući nalog: GB {kand[0]['gb']} ({kand[0]['nalog_broj']})."
                en += f" Possible order: GB {kand[0]['gb']} ({kand[0]['nalog_broj']})."
            out.append({**base, "vrsta": vrsta, "pouzdanost": pouz, "razlog": razlog,
                        "tekst": hr, "tekst_en": en, "gb": gb,
                        "nalog_id": nalog["id"] if nalog else None})

        # 0) Naučeno pravilo po šifri (ispravak skladištara)
        pr = pravila.get(sif) if sif else None
        if pr:
            # Pravilo vrijedi „sigurno" samo ako ga podaci potvrđuju i za OVU stavku: zalihu „na polici"
            # potvrđuje Apross (izvor = apross). Inače je samo „vjerojatno" i kaže zašto.
            if pr["vrsta"] == "polica" and r.get("izvor") != "apross":
                dodaj("polica", "srednja", "pravilo_na_provjeri",
                      f"Po tvom ranijem ispravku ({pr['opis_hr'] or 'ista šifra ide ovako'}), ali Apross za ovu stavku "
                      f"ne potvrđuje zalihu ({kol:g} {r.get('jedinica') or 'kom'}) — pravilo je na provjeri.",
                      f"Based on your earlier correction ({pr['opis_en'] or 'same item goes the same way'}), but Apross "
                      f"does not confirm stock for this line ({kol:g} {r.get('jedinica') or 'pcs'}) — the rule is under review.")
                continue
            dodaj(pr["vrsta"], "visoka", "pravilo",
                  f"Po tvom ranijem ispravku: {pr['opis_hr'] or 'ista šifra ide ovako'} (Apross to potvrđuje).",
                  f"Based on your earlier correction: {pr['opis_en'] or 'same item goes the same way'} (Apross confirms).",
                  gb=pr.get("gb"))
            continue

        # 1) Sumnjiv unos — jedinica/količina (npr. „410 kom" ulja po 2,44 €)
        if (kol >= pr_.jedinica_kol_min and cij is not None and cij < pr_.jedinica_cijena_max and _ULJE.search(n_l)
                and (r.get("jedinica") or "").lower() in ("kom", "vnt", "")):
            dodaj("sumnjivo", "visoka", "jedinica",
                  f"Upisano {kol:g} kom po {cij:g} € — vjerojatno su to LITRE (npr. bačve od 205 l), "
                  f"ukupno {_eur(iznos)} €. Provjeri jedinicu na otpremnici.",
                  f"Entered as {kol:g} pcs at €{cij:g} — probably LITRES (e.g. 205 l barrels), "
                  f"total €{_eur(iznos)}. Please check the unit on the delivery note.")
            continue

        # 2) Dvaput naručeno: ista šifra nedavno kupljena za vozila u potpunosti
        dvaput = []
        if sif:
            for d, pid, za_v, k, gbs in kupnje.get(sif, []):
                if pid == r["primka_id"] or d is None or not r.get("datum"):
                    continue
                try:
                    razlika = (date.fromisoformat(r["datum"]) - d).days
                except (TypeError, ValueError):
                    continue
                if 0 < razlika <= pr_.dvaput_dana and za_v >= k > 0 and iznos >= pr_.dvaput_iznos_min:
                    dvaput.append((pid, gbs, razlika))
        if dvaput:
            dvaput = dvaput[:2]
            kome = "; ".join(f"#{pid} (GB {', '.join(sorted(set(gbs)))}, prije {razl} d.)" for pid, gbs, razl in dvaput)
            kome_en = "; ".join(f"#{pid} (GB {', '.join(sorted(set(gbs)))}, {razl} d. ago)" for pid, gbs, razl in dvaput)
            dodaj("sumnjivo", "srednja", "dvaput",
                  f"Isti artikl je nedavno već kupljen za vozila u cijeloj količini: primke {kome}. "
                  f"Moguće je naručeno dvaput ili je ovo druga isporuka? ({_eur(iznos)} €)",
                  f"The same item was recently bought in full for vehicles: receipts {kome_en}. "
                  f"Possibly ordered twice, or is this a second delivery? (€{_eur(iznos)})")
            continue

        # 3) Označen GB na primki → nalog tog vozila (po GB-u iz rasporeda, s količinom)
        if za_gb:
            raspored, najslabije, dijelovi_hr, dijelovi_en = [], "visoka", [], []
            try:
                stavka = primke[r["primka_id"]]["stavke"][r["idx"]]
            except (KeyError, IndexError, TypeError):
                stavka = {}
            za_red = [z for z in (stavka.get("za") or [])
                      if isinstance(z, dict) and not z.get("skladiste") and z.get("gb")]
            for z in (za_red or [{"gb": g, "kolicina": r.get("neizdano")} for g in za_gb]):
                gb, k = str(z["gb"]), _kol(z.get("kolicina"))
                naloz = nalozi_po_gb.get(gb_kljuc(gb)) or []
                novi = [n for n in naloz if (n.get("kreiran") or "") >= (r.get("datum") or "")[:10]]
                otv = [n for n in (novi or naloz) if n.get("status") != "zatvoren"]
                nalog = (otv or novi or naloz or [None])[0]
                svjez = bool(novi)
                if nalog is None:
                    najslabije = "srednja"
                    raspored.append({"gb": gb, "kolicina": k, "nalog_id": None, "nalog_broj": None})
                    dijelovi_hr.append(f"GB {gb} ×{k:g}: nema radnog naloga")
                    dijelovi_en.append(f"GB {gb} ×{k:g}: no work order")
                    continue
                if not svjez:
                    najslabije = "srednja"
                raspored.append({"gb": gb, "kolicina": k, "nalog_id": nalog["id"], "nalog_broj": nalog["broj"]})
                stariji = "" if svjez else " (nalog je stariji od primke)"
                stariji_en = "" if svjez else " (order is older than the receipt)"
                dijelovi_hr.append(f"GB {gb} ×{k:g} → {nalog['broj']}{stariji}")
                dijelovi_en.append(f"GB {gb} ×{k:g} → {nalog['broj']}{stariji_en}")
            ima_nalog = any(x["nalog_id"] for x in raspored)
            out.append({**base, "vrsta": "nalog" if ima_nalog else "polica", "pouzdanost": najslabije,
                        "razlog": "gb_na_primki" if ima_nalog else "gb_bez_naloga", "gb": raspored[0]["gb"],
                        "nalog_id": raspored[0]["nalog_id"], "raspored": raspored,
                        "tekst": ("Na primci je označeno: " + "; ".join(dijelovi_hr) + ". Razdužiti na te naloge "
                                  "— izdatnica ide u Apross." if ima_nalog else
                                  "Na primci je označeno: " + "; ".join(dijelovi_hr) + ". Ostaje na polici dok se nalog ne otvori?"),
                        "tekst_en": ("The receipt says: " + "; ".join(dijelovi_en) + ". Issue on those orders "
                                     "— the issue note goes to Apross." if ima_nalog else
                                     "The receipt says: " + "; ".join(dijelovi_en) + ". Keep on the shelf until an order is opened?")})
            continue

        # 4) Označeno skladište
        if r.get("skladiste"):
            dodaj("polica", "visoka", "skladiste_na_primki",
                  "Na primci je označeno „skladište” — ostaje na polici kao zaliha.",
                  "The receipt is marked “warehouse” — stays on the shelf as stock.")
            continue

        # 4b) Na koje je vozilo / nalog je dio MOGAO otići (isto razdoblje, vozilo u radioni, vrsta dijela).
        # Najviše JEDNO vozilo, iste marke kao dio, i samo kad je jednoznačno najbolje (neizdano_vozilo.kandidati).
        # I dalje samo naznaka: na povijesnim primkama s poznatim vozilom točnost se ne da potvrditi, pa ovo
        # NIKAD ne postaje „nalog" prijedlog koji ✅ potvrdi naslijepo — skladištar vozilo potvrđuje sam.
        if vozilo and vozilo.get("nalozi"):
            kand = nv.kandidati(r, vozilo["nalozi"], vozilo["danas"])
            if kand:
                base["kandidati"] = kand

        # 5) Skupo, a bez ikakve namjene
        if iznos >= pr_.skupo_min:
            dodaj("sumnjivo", "srednja", "skupo_bez_namjene",
                  f"Skupa stavka ({_eur(iznos)} €) bez GB-a i bez oznake skladišta. Za koje je vozilo? "
                  f"Ako je na polici, potvrdi.",
                  f"Expensive item (€{_eur(iznos)}) with no GB and no warehouse mark. Which vehicle is it for? "
                  f"If it is on the shelf, confirm.")
            continue

        # 6) Potrošni materijal / standardna zaliha
        if _KONZUMNO.search(n_l) and (cij is None or cij < pr_.potrosno_cijena_max):
            dodaj("polica", "srednja", "potrosno",
                  "Potrošni materijal (filtar, ulje, vijci, boja…) — vjerojatno je na polici kao zaliha.",
                  "Consumable (filter, oil, bolts, paint…) — probably on the shelf as stock.")
            continue

        # 7) Ostalo: bez signala → polica, niska sigurnost
        dodaj("polica", "niska", "bez_signala",
              "Nema GB-a ni naloga koji se jasno uklapa — vjerojatno je na polici. Ako je ugrađen, ispravi s GB-om.",
              "No GB or work order clearly fits — probably on the shelf. If it was fitted, correct it with the GB.")
    return out


def redovi_iz_primki(primke: list[dict]) -> list[dict]:
    """Svaka stavka svake primke kao „red" (kao da je cijela još neizdana) — za provjere nad povijesti.
    `primke`: [{id, datum (date|None), stavke, upisao, dobavljac, broj_otpremnice}]."""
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
    return redovi


def izgradi(db, danas: date | None = None, stanje=True) -> list[dict]:
    """Prijedlozi za sve stavke koje trenutno vise (živa baza)."""
    return izgradi_s_redovima(db, danas, stanje)[0]


def provjeri_polica(redovi: list[dict], sifra: int) -> tuple[str, str, str]:
    """Provjera pravila „ova šifra ide na policu" na stvarnim podacima: Apross zaliha (izvor „apross")
    mora pokrivati stavke te šifre. Vrati (stanje, tekst HR, tekst EN) s konkretnim brojkama."""
    moje = [r for r in redovi if r.get("sifra") == sifra]
    apr = [r for r in moje if r.get("izvor") == "apross"]
    bez = [r for r in moje if r.get("izvor") != "apross"]
    k_apr, k_bez = sum(_kol(r.get("neizdano")) for r in apr), sum(_kol(r.get("neizdano")) for r in bez)
    e_bez = sum((r.get("iznos") or 0.0) for r in bez)
    if moje and not bez:
        return ("provjereno",
                f"Apross potvrđuje zalihu: {k_apr:g} kom na {len(apr)} stavki.",
                f"Apross confirms the stock: {k_apr:g} pcs on {len(apr)} lines.")
    if not moje:
        return ("na_provjeri",
                "Nema otvorenih stavki te šifre u popisu — nema podataka za provjeru.",
                "No open lines for this item code — nothing to check against.")
    return ("na_provjeri",
            f"Apross potvrđuje zalihu samo za {k_apr:g} kom ({len(apr)} stavki); za {k_bez:g} kom "
            f"({len(bez)} stavki, {_eur(e_bez)} €) nema potvrde — ostaje na provjeri.",
            f"Apross confirms stock only for {k_apr:g} pcs ({len(apr)} lines); for {k_bez:g} pcs "
            f"({len(bez)} lines, €{_eur(e_bez)}) there is no confirmation — stays under review.")


def izgradi_s_redovima(db, danas: date | None = None, stanje=True) -> tuple[list[dict], list[dict]]:
    """(prijedlozi, redovi „Ušlo, nije izašlo") — isti izračun, da se Apross ne pita dvaput."""
    from .models import Nalog, PraviloNeizdano, Primka
    from .neizdano import neizdani_dijelovi

    rez = neizdani_dijelovi(db, danas, stanje)
    primke = {p.id: {"datum": p.datum, "stavke": p.stavke or []} for p in db.query(Primka).all()}
    po_gb: dict[str, list[dict]] = defaultdict(list)
    for n in db.query(Nalog).order_by(Nalog.kreiran.desc(), Nalog.id.desc()).all():
        if n.vozilo and n.vozilo.gb:
            po_gb[gb_kljuc(n.vozilo.gb)].append(
                {"id": n.id, "broj": n.broj, "status": getattr(n.status, "value", str(n.status)),
                 "kreiran": n.kreiran.date().isoformat() if n.kreiran else ""})
    pravila = {p.sifra: {"vrsta": p.vrsta, "gb": p.gb, "opis_hr": p.opis_hr, "opis_en": p.opis_en}
               for p in db.query(PraviloNeizdano).all()}
    from . import neizdano_vozilo
    from .samoucenje import aktivni_parametri
    danas_ = danas or date.today()
    datumi = [r["datum"] for r in rez["redovi"] if r.get("datum")]
    vozilo = None
    if PRIJEDLOG_VOZILA and datumi:
        # nalog je mogao biti otvoren i dugo prije dolaska dijela (vozilo već stoji u radioni)
        od = date.fromisoformat(min(datumi)) - timedelta(days=45)
        vozilo = {"nalozi": neizdano_vozilo.ucitaj(db, danas_, od), "danas": danas_}
    return predlozi(rez["redovi"], primke, po_gb, pravila, aktivni_parametri(db), vozilo), rez["redovi"]
