"""Izdatnice dijelova — što jednostavnije (Toni 02.12.2026.).

1. Na primki se upiše za koji GB je dio naručen (raspored „za vozilo").
2. Na nalogu tog GB-a skladištar vidi „Naručeno za ovo vozilo" i jednim klikom
   „✓ Ugrađeno" prebaci dio u izdatnicu naloga (šifra, količina i cijena s primke).
   Mehaničar ništa ne potvrđuje.
3. Kad se nalog zatvori (gotov/zatvoren), neposlane stavke idu SAME u Apross kao
   jedna izdatnica na mjesto troška = GB. Skladištar dobije obavijest samo za grešku.
4. IZDATNICA BEZ NALOGA (Toni 17.12.2026.): „Razduži" nikad ne ide na ZATVORENI nalog. Kad GB
   nema otvoren nalog — i UVIJEK za stavke s primki osoba iz `cijene.BEZ_PRIMKI_KORISNIKA`
   (primke koje se vode zasebno) — nastaje izdatnica vezana samo uz GB (`nalog_id` prazan).
   Ona u Apross NE ide sama: skladištar je označi na Skladište → Izdatnice → „Bez naloga" i
   pošalje (`posalji_bez_naloga`); datum dokumenta = dan razduživanja.
"""
import asyncio
import copy
import logging
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import aross
from .database import SessionLocal
from .models import Izdatnica, Korisnik, Nalog, Primka, StatusNaloga, Uloga
from .push import obavijesti_ulogu

log = logging.getLogger("izdatnice_auto")

_INTERVAL = 300                    # provjera svakih 5 min
_ODGODA = timedelta(minutes=30)    # pričekaj da skladištar stigne dodati zadnje dijelove
_ZAVRSENI = (StatusNaloga.gotov, StatusNaloga.zatvoren)
_ZAGREB = ZoneInfo("Europe/Zagreb")


# Tip izdatnice → naziv koji ide u Apross (Toni 03.12.2026.)
TIPOVI = {"dijelovi": "Utrošeni rezervni dijelovi", "osnovno": "Osnovno sredstvo"}
# Osnovno sredstvo koje nije za vozilo (npr. dizalica) ide po zadanom na mjesto troška radione
# (Toni 17.12.2026.: GB 400 „Radiona"); može se promijeniti prije slanja.
OS_GB = os.getenv("IZDATNICA_OS_GB", "400").strip()


def tip_izd(i) -> str:
    return i.tip if getattr(i, "tip", None) in TIPOVI else "dijelovi"


def po_tipu(stavke: list) -> list[tuple[str, list]]:
    """Stavke razvrstane po tipu izdatnice (redoslijed: dijelovi, pa osnovno sredstvo)."""
    out = []
    for tip in TIPOVI:
        grupa = [i for i in stavke if tip_izd(i) == tip]
        if grupa:
            out.append((tip, grupa))
    return out


def gb_kljuc(gb) -> str:
    """GB za usporedbu: bez razmaka, velika slova, bez vodećih nula („079" = „79")."""
    s = str(gb or "").strip().upper()
    return str(int(s)) if s.isdigit() else s


def _kol(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def predvideni_dijelovi(db, nalog: Nalog) -> list[dict]:
    """Stavke primki naručene za GB ovog naloga koje još nisu (sve) ugrađene."""
    gb = gb_kljuc(nalog.vozilo.gb if nalog.vozilo else "")
    if not gb:
        return []
    out = []
    for p in db.query(Primka).order_by(Primka.datum.desc(), Primka.id.desc()).all():
        if p.izuzeta:   # primke koje se vode zasebno (Laura) ne idu na nalog NIKAD (Toni 17.12.2026.)
            continue
        for idx, s in enumerate(p.stavke or []):
            if not isinstance(s, dict) or s.get("os"):   # osnovno sredstvo se ne traži na nalogu
                continue
            za = sum(_kol(z.get("kolicina")) for z in (s.get("za") or [])
                     if isinstance(z, dict) and not z.get("skladiste") and gb_kljuc(z.get("gb")) == gb)
            if za <= 0 and gb_kljuc(s.get("za_gb")) == gb:   # stari zapis (jedan GB)
                za = _kol(s.get("kolicina")) or 1
            if za <= 0:
                continue
            razd = sum(_kol(r.get("kolicina")) for r in (s.get("razduzenja") or [])
                       if isinstance(r, dict) and not r.get("sa_skladista") and gb_kljuc(r.get("gb")) == gb)
            preostalo = round(za - razd, 4)
            if preostalo <= 0:
                continue
            out.append({
                "primka_id": p.id, "idx": idx, "dobavljac": p.dobavljac,
                "datum": p.datum.isoformat() if p.datum else None,
                "artikl": s.get("artikl"), "sifra": s.get("sifra"),
                "jedinica": s.get("jedinica") or "kom", "cijena": s.get("cijena"),
                "naruceno": za, "ugradjeno": razd, "preostalo": preostalo,
            })
    return out


def skladisni_dijelovi(db) -> list[dict]:
    """Stavke primki koje su (dijelom) ušle NA SKLADIŠTE i još nisu razdužene na vozila.
    Na nalogu ih skladištar bira „✓ Ugrađeno" bez traženja po šifri (Toni 02.12.2026.)."""
    out = []
    for p in db.query(Primka).order_by(Primka.datum.desc(), Primka.id.desc()).all():
        if p.izuzeta:   # primke koje se vode zasebno (Laura) ne idu na nalog NIKAD (Toni 17.12.2026.)
            continue
        for idx, s in enumerate(p.stavke or []):
            if not isinstance(s, dict) or s.get("os"):   # osnovno sredstvo se ne nudi „sa skladišta"
                continue
            na_sklad = sum(_kol(z.get("kolicina")) for z in (s.get("za") or [])
                           if isinstance(z, dict) and z.get("skladiste"))
            if na_sklad <= 0:
                continue
            izdano = sum(_kol(r.get("kolicina")) for r in (s.get("razduzenja") or [])
                         if isinstance(r, dict) and r.get("sa_skladista"))
            preostalo = round(na_sklad - izdano, 4)
            if preostalo <= 0:
                continue
            out.append({
                "primka_id": p.id, "idx": idx, "dobavljac": p.dobavljac,
                "datum": p.datum.isoformat() if p.datum else None,
                "artikl": s.get("artikl"), "sifra": s.get("sifra"),
                "jedinica": s.get("jedinica") or "kom", "cijena": s.get("cijena"),
                "na_skladiste": na_sklad, "izdano": izdano, "preostalo": preostalo,
            })
    return out


def ugradi(db, nalog: Nalog, primka_id: int, idx: int, kolicina: float | None,
           korisnik: Korisnik, sa_skladista: bool = False) -> Izdatnica:
    """Dio s primke ugrađen na vozilo naloga → izdatnica naloga + razduženje na primki.
    `sa_skladista` = dio je primkom ušao na skladište (nije bio naručen za ovaj GB)."""
    gb_n = (nalog.vozilo.gb if nalog.vozilo else "") or ""
    if not gb_n:
        raise ValueError("Nalog nema vozilo (GB).")
    p = db.get(Primka, primka_id)
    if not p or idx < 0 or idx >= len(p.stavke or []):
        raise LookupError("Stavka primke ne postoji.")
    stavke = copy.deepcopy(list(p.stavke or []))
    s = stavke[idx]
    # Bez šifre smije: šifru stavka dobije kad se primka pošalje u Apross,
    # tada se upiše i u ovu izdatnicu (upisi_sifru_izdatnicama).
    izvor = skladisni_dijelovi(db) if sa_skladista else predvideni_dijelovi(db, nalog)
    pred = next((x for x in izvor if x["primka_id"] == primka_id and x["idx"] == idx), None)
    if pred is None:
        raise ValueError("Tog dijela više nema na skladištu." if sa_skladista
                         else "Ovaj dio nije naručen za ovo vozilo ili je već ugrađen.")
    kol = _kol(kolicina) if kolicina is not None else (1.0 if sa_skladista else pred["preostalo"])
    if kol <= 0:
        raise ValueError("Količina mora biti veća od 0.")
    if kol > pred["preostalo"] + 1e-9:
        raise ValueError(f"Na skladištu je ostalo samo {pred['preostalo']:g}." if sa_skladista
                         else f"Za ovo vozilo je preostalo samo {pred['preostalo']:g}.")
    i = Izdatnica(nalog_id=nalog.id, vozilo_gb=gb_n,
                  artikl_sifra=(int(s["sifra"]) if s.get("sifra") else None),
                  artikl_naziv=str(s.get("artikl") or "")[:200] or "dio",
                  jmj=(s.get("jedinica") or "kom")[:20], kolicina=kol, cijena=s.get("cijena"),
                  kreirao_id=korisnik.id, primka_id=p.id, primka_idx=idx)
    db.add(i)
    db.flush()
    razd = list(s.get("razduzenja") or [])
    zapis = {"gb": gb_n, "kolicina": kol, "nalog_id": nalog.id, "izdatnica_id": i.id}
    if sa_skladista:
        zapis["sa_skladista"] = True
    razd.append(zapis)
    stavke[idx] = {**s, "razduzenja": razd}
    p.stavke = stavke
    db.commit()
    db.refresh(i)
    return i


def poznati_gb(db, gb: str) -> str | None:
    """GB kako je zapisan kod nas (vozilo s nalogom ili matični registar); None = takvog vozila nema."""
    from .models import RegistarVozila, Vozilo
    kljuc = gb_kljuc(gb)
    if not kljuc:
        return None
    for (g,) in db.query(Vozilo.gb).all():
        if gb_kljuc(g) == kljuc:
            return g
    for (g,) in db.query(RegistarVozila.gb).all():
        if gb_kljuc(g) == kljuc:
            return g
    return None


def os_gb(db) -> str | None:
    """Zadani GB za osnovno sredstvo — samo ako takvo vozilo/mjesto kod nas postoji."""
    return poznati_gb(db, OS_GB) if OS_GB else None


def nalog_za_gb(db, gb: str, samo_otvoren: bool = False) -> Nalog | None:
    """Nalog na koji ide dio za taj GB: najnoviji koji nije „zatvoren", inače najnoviji.
    `samo_otvoren`: zatvoreni se ne uzima (razduživanje — Toni 17.12.2026.)."""
    from .models import Vozilo
    kljuc = gb_kljuc(gb)
    vozila = [v.id for v in db.query(Vozilo).all() if gb_kljuc(v.gb) == kljuc]
    if not vozila:
        return None
    red = (db.query(Nalog).filter(Nalog.vozilo_id.in_(vozila))
           .order_by(Nalog.kreiran.desc(), Nalog.id.desc()).all())
    otvoreni = [n for n in red if n.status != StatusNaloga.zatvoren]
    return (otvoreni or ([] if samo_otvoren else red) or [None])[0]


def razduzi_na_nalog(db, p: Primka, idx: int, gb: str, kol: float, korisnik: Korisnik,
                     nalog_id: int | None = None, tip: str | None = None) -> Izdatnica:
    """„Razduži" s pregleda skladišta: dio na vozilo GB → izdatnica + razduženje na primki
    (sa_skladista ako taj GB nije u rasporedu, a stavka ima skladište).
    KONAČNO PRAVILO (Toni 17.12.2026.):
      • primka osobe čije se primke vode zasebno (`p.izuzeta`, Laura) → UVIJEK izdatnica BEZ
        NALOGA, samo uz GB (čeka ručno slanje na Izdatnice → „Bez naloga"); na nalog NIKAD;
      • sve ostale primke → SAMO na otvoreni nalog tog GB-a. Nema li ga → greška („otvori nalog
        pa razduži"); nikad na zatvoreni nalog i nikad u izdatnicu bez naloga.
    `nalog_id`: točno taj nalog tog GB-a (prijedlog „na koje je vozilo otišlo", 15.12.2026.);
    ako je taj nalog već zatvoren → greška (dio ne ide potiho na neki drugi nalog).
    `tip`: dijelovi | osnovno."""
    tip = tip if tip in TIPOVI else "dijelovi"
    nalog = None
    if p.izuzeta:
        gb_n = poznati_gb(db, gb)
        if gb_n is None:
            raise ValueError(f"GB nije u registru vozila: {gb}")
    else:
        zadan = db.get(Nalog, nalog_id) if nalog_id else None
        if zadan is not None and zadan.vozilo and gb_kljuc(zadan.vozilo.gb) == gb_kljuc(gb):
            if zadan.status == StatusNaloga.zatvoren:
                raise ValueError("Odabrani nalog je zatvoren — na zatvoreni nalog se ne razdužuje.")
            nalog = zadan
        else:
            nalog = nalog_za_gb(db, gb, samo_otvoren=True)
        if nalog is None:
            raise ValueError(f"GB {str(gb).strip()} nema otvoren radni nalog — otvori nalog pa razduži.")
        gb_n = (nalog.vozilo.gb if nalog.vozilo else gb) or gb
    stavke = copy.deepcopy(list(p.stavke or []))
    s = stavke[idx]
    za = [z for z in (s.get("za") or []) if isinstance(z, dict)]
    u_rasporedu = any(not z.get("skladiste") and gb_kljuc(z.get("gb")) == gb_kljuc(gb) for z in za)
    sa_skladista = (not u_rasporedu) and any(z.get("skladiste") for z in za)
    i = Izdatnica(nalog_id=(nalog.id if nalog is not None else None), vozilo_gb=gb_n,
                  artikl_sifra=(int(s["sifra"]) if s.get("sifra") else None),
                  artikl_naziv=str(s.get("artikl") or "")[:200] or "dio",
                  jmj=(s.get("jedinica") or "kom")[:20], kolicina=kol, cijena=s.get("cijena"),
                  kreirao_id=korisnik.id, primka_id=p.id, primka_idx=idx, tip=tip)
    db.add(i)
    db.flush()
    zapis = {"gb": gb_n, "kolicina": kol, "izdatnica_id": i.id}
    if nalog is not None:
        zapis["nalog_id"] = nalog.id
    else:
        zapis["bez_naloga"] = True
    if sa_skladista:
        zapis["sa_skladista"] = True
    stavke[idx] = {**s, "razduzenja": list(s.get("razduzenja") or []) + [zapis]}
    p.stavke = stavke
    db.commit()
    db.refresh(i)
    return i


def upisi_sifru_izdatnicama(db, primka_id: int, idx: int, sifra) -> int:
    """Stavka primke dobila Apross šifru → upiši je u njene još neposlane izdatnice."""
    try:
        sif = int(sifra)
    except (TypeError, ValueError):
        return 0
    red = (db.query(Izdatnica)
           .filter(Izdatnica.primka_id == primka_id, Izdatnica.primka_idx == idx,
                   Izdatnica.apross_broj.is_(None)).all())
    for i in red:
        i.artikl_sifra = sif
        i.apross_greska = None
    return len(red)


def ukloni_razduzenje(db, izd: Izdatnica) -> None:
    """Obrisana izdatnica s primke → makni i njeno razduženje (dio opet „čeka ugradnju")."""
    if not izd.primka_id:
        return
    p = db.get(Primka, izd.primka_id)
    if not p:
        return
    stavke = copy.deepcopy(list(p.stavke or []))
    for s in stavke:
        if isinstance(s, dict) and s.get("razduzenja"):
            s["razduzenja"] = [r for r in s["razduzenja"]
                               if not (isinstance(r, dict) and r.get("izdatnica_id") == izd.id)]
    p.stavke = stavke


def _skladiste_roba(db) -> int:
    """Šifra skladišta „Roba" (sve izdatnice idu s Robe — Toni 17.11.2026.)."""
    try:
        for s in aross.skladista(db) or []:
            if str(s.get("naziv") or "").strip().lower() == "roba":
                return int(s.get("sifra"))
    except Exception:  # noqa: BLE001
        pass
    return 2


def _zabiljezi_gresku(db, nalog: Nalog, stavke: list[Izdatnica], greska: str) -> None:
    nova = any(i.apross_greska != greska for i in stavke)
    for i in stavke:
        i.apross_greska = greska
    if nova:
        gb = (nalog.vozilo.gb if nalog.vozilo else "") or "?"
        obavijesti_ulogu(db, Uloga.skladistar, "Izdatnica nije otišla u Apross",
                         f"GB {gb} · {nalog.broj}: {greska}"[:300], url=f"/nalozi/{nalog.id}")
    log.warning("Izdatnica naloga %s nije poslana: %s", nalog.id, greska)


def posalji_nalog(db, nalog: Nalog) -> int | None:
    """Pošalji sve neposlane stavke naloga — jedna izdatnica po tipu (dijelovi / osnovno
    sredstvo). Vraća ERP broj zadnje poslane ili None."""
    from .routers.integracije import _nadji_mjesto_troska
    red = (db.query(Izdatnica)
           .filter(Izdatnica.nalog_id == nalog.id, Izdatnica.apross_broj.is_(None))
           .order_by(Izdatnica.id).all())
    if not red:
        return None
    bez = [i for i in red if not i.artikl_sifra]
    sa = [i for i in red if i.artikl_sifra]
    s_primke = [i for i in bez if i.primka_id]
    rucne = [i for i in bez if not i.primka_id]
    if s_primke:   # čeka da se primka pošalje u Apross (tad dobije šifru i ide sama)
        _zabiljezi_gresku(db, nalog, s_primke, "čeka šifru — primka još nije poslana u Apross")
    if rucne:
        _zabiljezi_gresku(db, nalog, rucne, "stavka nema Apross šifru artikla")
    if not sa:
        db.commit()
        return None
    gb = (nalog.vozilo.gb if nalog.vozilo else "") or ""
    zatv = nalog.zatvoren or datetime.now(timezone.utc)
    if zatv.tzinfo is None:          # SQLite vraća bez zone — u bazi je UTC
        zatv = zatv.replace(tzinfo=timezone.utc)
    kad = zatv.astimezone(_ZAGREB).date().isoformat()
    try:
        mt = _nadji_mjesto_troska(db, nalog)
        if not mt:
            raise aross.ArossGreska("mjesto troška (GB) nije pronađeno u Aprossu")
    except Exception as e:  # noqa: BLE001
        _zabiljezi_gresku(db, nalog, sa, str(e)[:250])
        db.commit()
        return None
    zadnji = None
    for tip, grupa in po_tipu(sa):
        try:
            rez = aross.kreiraj_izdatnicu(
                f"N{nalog.id}-{grupa[0].id}", kad, _skladiste_roba(db), int(mt.get("sifra")),
                [{"sifraArtikla": i.artikl_sifra, "kolicina": i.kolicina} for i in grupa],
                napomena_izdatnice(tip, f"Radni nalog {nalog.broj}" + (f", GB {gb}" if gb else "")), db=db)
            erp = rez[0].get("erpBrojIzdatnice") if isinstance(rez, list) and rez and isinstance(rez[0], dict) else None
            if erp is None:
                raise aross.ArossGreska(f"Apross nije vratio broj izdatnice: {str(rez)[:150]}")
        except Exception as e:  # noqa: BLE001
            _zabiljezi_gresku(db, nalog, grupa, str(e)[:250])
            db.commit()
            continue
        for i in grupa:
            i.apross_broj = int(erp)
            i.apross_greska = None
        db.commit()
        zadnji = int(erp)
        log.info("Izdatnica naloga %s (%s) poslana u Apross: #%s (%d stavki)", nalog.id, tip, erp, len(grupa))
    return zadnji


def dan_izdatnice(i: Izdatnica):
    """Dan razduživanja po našem vremenu (datum dokumenta izdatnice bez naloga)."""
    k = i.kreiran or datetime.now(timezone.utc)
    if k.tzinfo is None:             # SQLite vraća bez zone — u bazi je UTC
        k = k.replace(tzinfo=timezone.utc)
    return k.astimezone(_ZAGREB).date()


def posalji_bez_naloga(db, ids: list[int]) -> dict:
    """Označene izdatnice bez naloga → Apross: jedna izdatnica po (GB, dan razduživanja, tip).
    Vraća {"poslano": [{gb, tip, datum, apross_broj, stavki}], "greske": [{gb, greska}]};
    greška ostaje zapisana na stavkama (`apross_greska`), stavke i dalje čekaju."""
    from .routers.integracije import _mjesta_troska, _mjesto_po_gb
    red = (db.query(Izdatnica)
           .filter(Izdatnica.id.in_(ids or [-1]), Izdatnica.nalog_id.is_(None), Izdatnica.apross_broj.is_(None))
           .order_by(Izdatnica.id).all())
    poslano, greske = [], []

    def greska(stavke, tekst):
        for i in stavke:
            i.apross_greska = tekst
        greske.append({"gb": stavke[0].vozilo_gb, "greska": tekst, "stavki": len(stavke)})

    grupe: dict[tuple, list[Izdatnica]] = {}
    for i in red:
        if not i.artikl_sifra:
            greska([i], "čeka šifru — primka još nije poslana u Apross" if i.primka_id
                   else "stavka nema Apross šifru artikla")
            continue
        grupe.setdefault((gb_kljuc(i.vozilo_gb), dan_izdatnice(i), tip_izd(i)), []).append(i)
    mjesta = None
    for (_, dan, tip), grupa in grupe.items():
        gb = grupa[0].vozilo_gb
        try:
            if mjesta is None:
                mjesta = _mjesta_troska(db)
            mt = _mjesto_po_gb(gb, mjesta)
            if not mt:
                raise aross.ArossGreska("mjesto troška (GB) nije pronađeno u Aprossu")
            rez = aross.kreiraj_izdatnicu(
                f"B{grupa[0].id}", dan.isoformat(), _skladiste_roba(db), int(mt.get("sifra")),
                [{"sifraArtikla": i.artikl_sifra, "kolicina": i.kolicina} for i in grupa],
                napomena_izdatnice(tip, f"Bez radnog naloga, GB {gb}"), db=db)
            erp = rez[0].get("erpBrojIzdatnice") if isinstance(rez, list) and rez and isinstance(rez[0], dict) else None
            if erp is None:
                raise aross.ArossGreska(f"Apross nije vratio broj izdatnice: {str(rez)[:150]}")
        except Exception as e:  # noqa: BLE001
            greska(grupa, str(e)[:250])
            db.commit()
            log.warning("Izdatnica bez naloga (GB %s) nije poslana: %s", gb, e)
            continue
        for i in grupa:
            i.apross_broj = int(erp)
            i.apross_greska = None
        db.commit()
        poslano.append({"gb": gb, "tip": tip, "datum": dan.isoformat(), "apross_broj": int(erp), "stavki": len(grupa)})
        log.info("Izdatnica bez naloga (GB %s, %s) poslana u Apross: #%s (%d stavki)", gb, tip, erp, len(grupa))
    db.commit()
    return {"poslano": poslano, "greske": greske}


def napomena_izdatnice(tip: str, tekst: str) -> str:
    """Tip izdatnice ide na početak napomene u Aprossu („Osnovno sredstvo · Radni nalog …")."""
    return f"{TIPOVI.get(tip, TIPOVI['dijelovi'])} · {tekst}"


def obradi() -> int:
    """Jedan prolaz: zatvoreni nalozi (starije od odgode) s neposlanim stavkama → Apross."""
    with SessionLocal() as db:
        if not aross.konfigurirano(db):
            return 0
        granica = datetime.now(timezone.utc) - _ODGODA
        # Izdatnice bez naloga ne idu same — šalje ih skladištar (posalji_bez_naloga).
        ids = {nid for (nid,) in db.query(Izdatnica.nalog_id)
               .filter(Izdatnica.apross_broj.is_(None), Izdatnica.nalog_id.isnot(None)).all()}
        poslano = 0
        for nid in ids:
            n = db.get(Nalog, nid)
            if not n or n.status not in _ZAVRSENI or not n.zatvoren:
                continue
            zatv = n.zatvoren if n.zatvoren.tzinfo else n.zatvoren.replace(tzinfo=timezone.utc)
            if zatv > granica:
                continue
            if posalji_nalog(db, n):
                poslano += 1
        return poslano


async def petlja() -> None:
    log.info("Automatsko slanje izdatnica u Apross pokrenuto (svakih %ss).", _INTERVAL)
    while True:
        try:
            await asyncio.to_thread(obradi)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("Izdatnice auto greška: %s", e)
        await asyncio.sleep(_INTERVAL)
