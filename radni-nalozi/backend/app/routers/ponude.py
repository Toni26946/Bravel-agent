"""Nabava → ponude za dijelove s popisa za narudžbu (Toni 15.12.2026.).

Uz svaki dio „za naručiti" skladištar upiše (ili uveze zalijepljen tekst) ponude dobavljača
i cijene nađene u web trgovinama (Allegro… — link uz ponudu). Sustav pokazuje NAJJEFTINIJU
(cijena × količina + dostava) i skladištar je potvrđuje JEDNIM KLIKOM → dio je „naručeno"
kod tog dobavljača; kad stigne (primka), ide na „Za izdati" i izdaje se opet jednim klikom.

Tekst upita dobavljačima (kataloški broj, količina, vozilo i broj šasije) se samo PRIPREMA
za kopiranje — iz programa se NIŠTA ne šalje i NIŠTA se ne kupuje automatski. U tekst upita
ne idu naše cijene ni GB (interni podaci).
"""
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import cijene as C
from ..auth import zahtijevaj_uloge
from ..database import get_db
from ..models import DobavljacKontakt, Korisnik, NarudzbaDio, PonudaDio, Uloga
from .narudzbe import _danas_hr, _gb_kljuc, _out as _nar_out, _reg_mapa

router = APIRouter(prefix="/ponude", tags=["ponude"])

nabava = zahtijevaj_uloge(Uloga.skladistar, Uloga.voditelj, Uloga.poslovodja)

_IZVORI = ("dobavljac", "web")
WEB_PRAG_EUR = 100.0     # iznad ove cijene uz ponude dobavljača uspoređujemo i web trgovine


def _ukupno(p: PonudaDio, kolicina: float) -> float:
    return round((p.cijena or 0) * (kolicina or 1) + (p.dostava or 0), 2)


def _out(p: PonudaDio, kolicina: float) -> dict:
    return {
        "id": p.id, "narudzba_id": p.narudzba_id, "dobavljac": p.dobavljac, "cijena": p.cijena,
        "dostava": p.dostava, "rok_dana": p.rok_dana, "link": p.link, "napomena": p.napomena,
        "izvor": p.izvor or "dobavljac", "odabrana": bool(p.odabrana),
        "ukupno": _ukupno(p, kolicina),
        "upisao": (p.upisao.ime if p.upisao else None),
        "kreiran": p.kreiran.isoformat() if p.kreiran else None,
    }


def ponude_narudzbe(db: Session, n: NarudzbaDio) -> dict:
    """{ponude (najjeftinija prva), najjeftinija_id} za jedan dio."""
    red = db.query(PonudaDio).filter(PonudaDio.narudzba_id == n.id).all()
    out = sorted((_out(p, n.kolicina) for p in red), key=lambda x: (x["ukupno"], x["rok_dana"] or 999, x["id"]))
    return {"ponude": out, "najjeftinija_id": out[0]["id"] if out else None}


@router.get("")
def popis(_: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Ponude svih dijelova koji još nisu stigli: {narudzba_id: {ponude, najjeftinija_id}}."""
    kol = dict(db.query(NarudzbaDio.id, NarudzbaDio.kolicina)
               .filter(NarudzbaDio.status.in_(("trazeno", "naruceno", "djelomicno"))).all())
    out: dict[str, dict] = {}
    if not kol:
        return out
    po: dict[int, list[dict]] = {}
    for p in db.query(PonudaDio).filter(PonudaDio.narudzba_id.in_(list(kol))).all():
        po.setdefault(p.narudzba_id, []).append(_out(p, kol[p.narudzba_id]))
    for nid, red in po.items():
        red.sort(key=lambda x: (x["ukupno"], x["rok_dana"] or 999, x["id"]))
        out[str(nid)] = {"ponude": red, "najjeftinija_id": red[0]["id"]}
    return out


class PonudaIn(BaseModel):
    dobavljac: str
    cijena: float
    dostava: float | None = None
    rok_dana: int | None = None
    link: str | None = None
    napomena: str | None = None
    izvor: str | None = None


def _narudzba(db: Session, nid: int) -> NarudzbaDio:
    n = db.get(NarudzbaDio, nid)
    if not n:
        raise HTTPException(status_code=404, detail="Narudžba ne postoji")
    return n


def _nova(db: Session, n: NarudzbaDio, p: PonudaIn, korisnik: Korisnik) -> PonudaDio:
    dob = (p.dobavljac or "").strip()
    if not dob:
        raise HTTPException(status_code=400, detail="Upiši dobavljača ili web trgovinu.")
    if not (p.cijena and p.cijena > 0):
        raise HTTPException(status_code=400, detail="Cijena mora biti veća od 0.")
    if p.dostava is not None and p.dostava < 0:
        raise HTTPException(status_code=400, detail="Dostava ne može biti manja od 0.")
    link = (p.link or "").strip() or None
    if link and not re.match(r"^https?://", link, re.I):
        raise HTTPException(status_code=400, detail="Link mora početi s http:// ili https://.")
    izvor = p.izvor if p.izvor in _IZVORI else ("web" if link else "dobavljac")
    red = PonudaDio(narudzba_id=n.id, dobavljac=dob[:200], cijena=round(float(p.cijena), 4),
                    dostava=(round(float(p.dostava), 2) if p.dostava else None),
                    rok_dana=(p.rok_dana if (p.rok_dana or 0) > 0 else None),
                    link=(link[:600] if link else None), napomena=((p.napomena or "").strip() or None),
                    izvor=izvor, upisao_id=korisnik.id)
    db.add(red)
    return red


@router.post("/narudzba/{nid}", status_code=201)
def dodaj(nid: int, p: PonudaIn, korisnik: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    n = _narudzba(db, nid)
    if n.status != "trazeno":
        raise HTTPException(status_code=409, detail="Dio je već naručen — ponude se upisuju dok je „za naručiti”.")
    _nova(db, n, p, korisnik)
    db.commit()
    return ponude_narudzbe(db, n)


@router.delete("/{pid}")
def obrisi(pid: int, _: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    p = db.get(PonudaDio, pid)
    if not p:
        raise HTTPException(status_code=404, detail="Ponuda ne postoji")
    n = _narudzba(db, p.narudzba_id)
    db.delete(p)
    db.commit()
    return ponude_narudzbe(db, n)


@router.post("/{pid}/potvrdi")
def potvrdi(pid: int, korisnik: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """JEDAN KLIK: dio je naručen po ovoj ponudi (dobavljač, rok). Narudžbu dobavljaču i
    dalje šalje osoba — program ništa ne šalje i ne kupuje."""
    p = db.get(PonudaDio, pid)
    if not p:
        raise HTTPException(status_code=404, detail="Ponuda ne postoji")
    n = _narudzba(db, p.narudzba_id)
    if n.status != "trazeno":
        raise HTTPException(status_code=409, detail="Dio je već naručen.")
    for x in db.query(PonudaDio).filter(PonudaDio.narudzba_id == n.id).all():
        x.odabrana = (x.id == p.id)
    n.dobavljac = p.dobavljac
    n.dobavljac_sifra = None
    if p.izvor == "web":
        n.nacin = "web"
    n.rok = (_danas_hr() + timedelta(days=p.rok_dana)) if p.rok_dana else None
    n.kasni_javljeno = None
    n.status = "naruceno"
    n.naruceno = datetime.now(timezone.utc)
    n.obradio_id = korisnik.id
    db.commit()
    db.refresh(n)
    return {**_nar_out(n), **ponude_narudzbe(db, n)}


# --- Upit dobavljačima (samo tekst za kopiranje) ------------------------------
_UPIT = {
    "hr": {"uvod": "Poštovani,\n\nmolimo ponudu (cijena bez PDV-a, rok isporuke i trošak dostave) za sljedeće dijelove:",
           "kat": "kataloški br.", "vozilo": "Vozilo", "sasija": "broj šasije", "kraj": "Hvala i lijep pozdrav",
           "bez": "(bez naziva)"},
    "en": {"uvod": "Hello,\n\nplease send us a quote (net price, delivery time and shipping cost) for the following parts:",
           "kat": "part no.", "vozilo": "Vehicle", "sasija": "chassis no.", "kraj": "Thank you and best regards",
           "bez": "(no name)"},
}


def tekst_upita(stavke: list[dict], jezik: str = "hr") -> str:
    """Tekst upita: naziv, kataloški broj, količina, vozilo i broj šasije. Bez cijena i bez GB-a."""
    t = _UPIT.get(jezik) or _UPIT["hr"]
    redovi = [t["uvod"], ""]
    for i, s in enumerate(stavke, 1):
        kol = f"{s['kolicina']:g}".replace(".", ",") if s.get("kolicina") is not None else "1"
        dio = [s.get("naziv") or t["bez"]]
        if s.get("kataloski"):
            dio.append(f"{t['kat']} {s['kataloski']}")
        dio.append(f"{kol} {s.get('jmj') or 'kom'}")
        redovi.append(f"{i}. " + " — ".join(dio))
        voz = [x for x in (s.get("vozilo_naziv"), (f"{t['sasija']} {s['sasija']}" if s.get("sasija") else None)) if x]
        if voz:
            redovi.append(f"   {t['vozilo']}: " + ", ".join(voz))
    redovi += ["", t["kraj"]]
    return "\n".join(redovi)


def _otvoreni(db: Session, ids: list[int] | None = None) -> list[NarudzbaDio]:
    q = db.query(NarudzbaDio).filter(NarudzbaDio.status == "trazeno")
    if ids:
        q = q.filter(NarudzbaDio.id.in_(ids))
    return q.order_by(NarudzbaDio.trazeno.asc()).all()


def _zn_van(zn: dict | None) -> dict | None:
    if zn is None:
        return None
    return {"cijena": round(zn["cijena"], 2), "dobavljac": zn.get("dobavljac") or None,
            "datum": zn["datum"].isoformat() if zn.get("datum") else None}


def _povijest_indeks(db: Session) -> tuple[list[dict], dict, dict]:
    """Zapisi cijena (primke, nabava, cjenici) + indeksi po kataloškom broju i po šifri."""
    zap = C.zapisi(db)
    po_kat: dict[str, list[dict]] = {}
    po_sifri: dict[str, list[dict]] = {}
    for z in zap:
        for k in z["kljucevi"]:
            if k.startswith("K:"):
                po_kat.setdefault(k[2:], []).append(z)
            elif k.startswith("S:"):
                po_sifri.setdefault(k[2:], []).append(z)
    return zap, po_kat, po_sifri


def _prije(n: NarudzbaDio, po_kat: dict, po_sifri: dict) -> list[dict]:
    """Tko je ovaj dio već isporučio (zadnji zapis po dobavljaču), najjeftiniji prvi."""
    k = C.norm_kat(n.kataloski)
    nadjeno = list(po_kat.get(k, [])) if k else []
    if n.sifra:
        nadjeno += [z for z in po_sifri.get(str(n.sifra), []) if z not in nadjeno]
    prije: dict[str, dict] = {}
    for z in nadjeno:
        tr = prije.get(z["dob"])
        if tr is None or (z["datum"] or "") > (tr["datum"] or ""):
            prije[z["dob"]] = {"dobavljac": z["dobavljac"], "cijena": z["cijena"], "datum": z["datum"],
                               "izvor": z["izvor"]}
    return sorted(prije.values(), key=lambda x: x["cijena"])


@router.get("/upit")
def upit(ids: str = "", jezik: str = "hr", _: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Pripremljen tekst upita za dijelove „za naručiti" + tko je koji dio već isporučio
    (iz povijesti primki i cjenika) + popis dobavljača. SAMO priprema — ništa se ne šalje."""
    odabrani = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    red = _otvoreni(db, odabrani or None)
    reg = _reg_mapa(db)
    zap, po_kat, po_sifri = _povijest_indeks(db) if red else ([], {}, {})
    stavke = []
    ukupno_dob: dict[str, dict] = {}
    # ista cijena kao svugdje u portalu = zadnja nabavna (Toni 15.12.2026.)
    from ..izdatnica_cijena import ZadnjeCijene
    zc = ZadnjeCijene(db)
    for n in red:
        sasija, vozilo = reg.get(_gb_kljuc(n.vozilo_gb), (None, None)) if n.vozilo_gb else (None, None)
        lista = _prije(n, po_kat, po_sifri)
        for x in lista:
            d = ukupno_dob.setdefault(x["dobavljac"], {"dobavljac": x["dobavljac"], "dijelova": 0})
            d["dijelova"] += 1
        stavke.append({"id": n.id, "naziv": n.naziv, "kataloski": n.kataloski, "kolicina": n.kolicina,
                       "jmj": n.jmj, "gb": n.vozilo_gb or None, "za_skladiste": bool(n.skladiste),
                       "sasija": sasija or None, "vozilo_naziv": vozilo or None, "prije": lista,
                       "zadnja_nabavna": _zn_van(zc.nadji(n.sifra, n.kataloski, n.naziv))})
    # ostali dobavljači iz povijesti (po zadnjoj kupnji), bez iznosa
    zadnja: dict[str, str] = {}
    for z in zap:
        if z["izvor"] in ("primka", "nabava") and z.get("dobavljac") and z["dobavljac"] != "?":
            if (z["datum"] or "") > zadnja.get(z["dobavljac"], ""):
                zadnja[z["dobavljac"]] = z["datum"] or ""
    dobavljaci = sorted(ukupno_dob.values(), key=lambda d: -d["dijelova"])
    vec = {d["dobavljac"] for d in dobavljaci}
    ostali = [{"dobavljac": d, "dijelova": 0, "zadnja_kupnja": dt or None}
              for d, dt in sorted(zadnja.items(), key=lambda x: x[1], reverse=True) if d not in vec][:40]
    for d in dobavljaci:
        d["zadnja_kupnja"] = zadnja.get(d["dobavljac"]) or None
    return {"tekst": tekst_upita(stavke, jezik if jezik in _UPIT else "hr"), "stavke": stavke,
            "dobavljaci": dobavljaci + ostali}


# --- Za naručiti PO DOBAVLJAČU + adresa dobavljača + „upit poslan" (Toni 17.12.2026.) ---
# Dobavljač dijela: onaj kojeg je skladištar odabrao (pamti se na dijelu), inače onaj kod kojeg je
# dio ZADNJI put kupljen (povijest primki / nabave / cjenika). Adresa dobavljača se upiše jednom.
# Nacrt upita se samo PRIPREMA (mailto: / kopiranje) — program ga NIKAD ne šalje.
_RE_EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]{2,}$")


def dob_kljuc(naziv: str | None) -> str:
    s = unicodedata.normalize("NFKD", (naziv or "").lower())
    return re.sub(r"[^a-z0-9]+", "", "".join(c for c in s if not unicodedata.combining(c)))[:200]


@router.get("/po-dobavljacu")
def po_dobavljacu(_: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Za svaki dio „za naručiti": dobavljač (odabran ili iz povijesti), zadnja cijena kod njega
    i je li upit već pripremljen; uz to zapamćene e-mail adrese tih dobavljača."""
    red = _otvoreni(db)
    _zap, po_kat, po_sifri = _povijest_indeks(db) if red else ([], {}, {})
    dijelovi: dict[int, dict] = {}
    for n in red:
        prije = [x for x in _prije(n, po_kat, po_sifri) if x.get("dobavljac") and x["dobavljac"] != "?"]
        d = {"dobavljac": None, "dobavljac_sifra": None, "izvor": None, "cijena": None, "datum": None,
             "upit_poslan": n.upit_poslan.isoformat() if n.upit_poslan else None}
        if (n.dobavljac or "").strip():
            isti = next((x for x in prije if dob_kljuc(x["dobavljac"]) == dob_kljuc(n.dobavljac)), None)
            d.update(dobavljac=n.dobavljac.strip(), dobavljac_sifra=n.dobavljac_sifra, izvor="odabran",
                     cijena=round(isti["cijena"], 2) if isti else None, datum=isti["datum"] if isti else None)
        elif prije:
            zadnji = max(prije, key=lambda x: x["datum"] or "")
            d.update(dobavljac=zadnji["dobavljac"], izvor="povijest", cijena=round(zadnji["cijena"], 2), datum=zadnji["datum"])
        dijelovi[n.id] = d
    kontakti = {k.kljuc: k.email for k in db.query(DobavljacKontakt).all() if k.email}
    emailovi = {}
    for d in dijelovi.values():
        if d["dobavljac"] and kontakti.get(dob_kljuc(d["dobavljac"])):
            emailovi[d["dobavljac"]] = kontakti[dob_kljuc(d["dobavljac"])]
    return {"dijelovi": dijelovi, "emailovi": emailovi}


class DobavljacEmailIn(BaseModel):
    dobavljac: str
    email: str | None = None


@router.put("/dobavljac-email")
def spremi_email(p: DobavljacEmailIn, korisnik: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Zapamti e-mail adresu dobavljača (prazno = obriši). Na adresu se ništa ne šalje iz programa."""
    kljuc = dob_kljuc(p.dobavljac)
    if not kljuc:
        raise HTTPException(status_code=400, detail="Upiši naziv dobavljača.")
    email = (p.email or "").strip()
    if email and (len(email) > 200 or not _RE_EMAIL.match(email)):
        raise HTTPException(status_code=400, detail="E-mail adresa nije ispravna.")
    from sqlalchemy.exc import IntegrityError
    for pokusaj in (1, 2):
        k = db.query(DobavljacKontakt).filter(DobavljacKontakt.kljuc == kljuc).first()
        if k is None:
            k = DobavljacKontakt(kljuc=kljuc, naziv=p.dobavljac.strip()[:200])
            db.add(k)
        k.email = email or None
        k.azurirao_id = korisnik.id
        try:
            db.commit()
            break
        except IntegrityError:
            # Dva spremanja iste nove adrese u isti tren (izlazak iz polja + klik na gumb): drugo
            # je naletjelo na već upisan redak → pročitaj ga i samo ažuriraj (prije: greška 500).
            db.rollback()
            if pokusaj == 2:
                raise
    return {"dobavljac": k.naziv, "email": k.email}


class DobavljacDijelaIn(BaseModel):
    dobavljac: str | None = None
    dobavljac_sifra: int | None = None


@router.post("/narudzba/{nid}/dobavljac")
def dobavljac_dijela(nid: int, p: DobavljacDijelaIn, korisnik: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Skladištar odabere (ili promijeni) dobavljača za dio „za naručiti" — dio sjeda u njegovu
    grupu. Prazno = natrag na prijedlog iz povijesti. Ništa se ne naručuje."""
    n = db.get(NarudzbaDio, nid)
    if not n:
        raise HTTPException(status_code=404, detail="Narudžba ne postoji")
    if n.status != "trazeno":
        raise HTTPException(status_code=409, detail="Dobavljač se ovdje bira samo dok dio još nije naručen.")
    naziv = (p.dobavljac or "").strip()[:200]
    n.dobavljac = naziv or None
    n.dobavljac_sifra = p.dobavljac_sifra if naziv else None
    n.obradio_id = korisnik.id
    db.commit()
    return {"id": n.id, "dobavljac": n.dobavljac, "dobavljac_sifra": n.dobavljac_sifra}


class UpitPoslanIn(BaseModel):
    ids: list[int]
    poslan: bool = True


@router.post("/upit-poslan")
def upit_poslan(p: UpitPoslanIn, _: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Oznaka „upit poslan" na dijelovima čiji je nacrt upita skladištar otvorio u mailu ili
    kopirao (poslan=False je makne). Samo oznaka — program upit ne šalje."""
    sad = datetime.now(timezone.utc)
    red = _otvoreni(db, p.ids) if p.ids else []
    for n in red:
        n.upit_poslan = sad if p.poslan else None
    db.commit()
    return {"oznaceno": len(red)}


# --- Uvoz pristigle ponude (zalijepljen tekst / stupci iz Excela) --------------
_RE_BROJ = re.compile(r"^\d[\d.\s]*(?:,\d+)?$|^\d+(?:\.\d+)?$")


def _celije(red: str) -> list[str]:
    if "\t" in red or ";" in red or "|" in red:
        return [c.strip() for c in re.split(r"[\t;|]", red) if c.strip()]
    return [c for c in red.split() if c]


def procitaj_ponudu(tekst: str, otvoreni: list[NarudzbaDio]) -> list[dict]:
    """Iz zalijepljenog teksta ponude: redak u kojem se nađe kataloški broj dijela s popisa
    → cijena iz tog retka (broj s decimalama ima prednost; količina se preskače)."""
    kat = [(C.norm_kat(n.kataloski), n) for n in otvoreni if len(C.norm_kat(n.kataloski)) >= 4]
    out, vec = [], set()
    for red in (tekst or "").splitlines():
        nr = C.norm_kat(red)
        if len(nr) < 4:
            continue
        for k, n in kat:
            if k not in nr or n.id in vec:
                continue
            kandidati = []
            for c in _celije(red):
                cc = re.sub(r"(?i)(€|eur|kn|kom|pcs|szt)\.?$", "", c).strip()
                if not cc or (len(C.norm_kat(cc)) >= 4 and C.norm_kat(cc) in k):
                    continue      # sam kataloški broj (ili njegov dio)
                if not _RE_BROJ.match(cc):
                    continue
                v = C.parse_broj(cc)
                if v is None or v <= 0:
                    continue
                kandidati.append((v, ("," in cc or "." in cc), c != cc))
            # prednost: iznos s valutom, pa broj s decimalama; cijela količina se preskače
            dobri = [x for x in kandidati if x[2]] or [x for x in kandidati if x[1]] or \
                    [x for x in kandidati if abs(x[0] - (n.kolicina or 1)) > 1e-9] or kandidati
            vec.add(n.id)
            out.append({"narudzba_id": n.id, "naziv": n.naziv, "kataloski": n.kataloski,
                        "kolicina": n.kolicina, "jmj": n.jmj, "gb": n.vozilo_gb or None,
                        "cijena": (round(dobri[-1][0], 4) if dobri else None), "red": red.strip()[:300]})
    return out


class UvozPregledIn(BaseModel):
    tekst: str


@router.post("/uvoz-pregled")
def uvoz_pregled(p: UvozPregledIn, _: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Samo pregled (ništa se ne sprema): što je iz zalijepljene ponude prepoznato."""
    return {"stavke": procitaj_ponudu(p.tekst, _otvoreni(db))}


class UvozStavka(BaseModel):
    narudzba_id: int
    cijena: float


class UvozIn(BaseModel):
    dobavljac: str
    rok_dana: int | None = None
    dostava: float | None = None
    stavke: list[UvozStavka]


@router.post("/uvoz", status_code=201)
def uvoz(p: UvozIn, korisnik: Korisnik = Depends(nabava), db: Session = Depends(get_db)):
    """Spremi pregledane cijene iz ponude jednog dobavljača (dostava se pripisuje prvoj stavci)."""
    if not (p.dobavljac or "").strip():
        raise HTTPException(status_code=400, detail="Upiši dobavljača ili web trgovinu.")
    spremljeno = 0
    for i, s in enumerate(x for x in p.stavke if x.cijena and x.cijena > 0):
        n = db.get(NarudzbaDio, s.narudzba_id)
        if not n or n.status != "trazeno":
            continue
        _nova(db, n, PonudaIn(dobavljac=p.dobavljac, cijena=s.cijena, rok_dana=p.rok_dana,
                              dostava=(p.dostava if i == 0 else None), izvor="dobavljac"), korisnik)
        spremljeno += 1
    db.commit()
    return {"spremljeno": spremljeno}
