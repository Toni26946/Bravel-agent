"""Upravljanje korisnicima — samo voditelj."""
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import evidencija_radnici
from ..auth import hash_lozinka, je_samo_evidencija, trenutni_korisnik, zahtijevaj_ai_poslovodja, zahtijevaj_uloge
from ..database import get_db
from ..lozinke_vidljive import desifriraj, zapamti
from ..models import Korisnik, Uloga
from ..schemas import (
    KorisnikCreate,
    KorisnikKreiran,
    KorisnikOut,
    KorisnikUpdate,
    KorisnikUvoz,
    KorisnikUvozRezultat,
    KorisnikUvozStavka,
    OdsutnostUpdate,
)

router = APIRouter(prefix="/korisnici", tags=["korisnici"])

samo_voditelj = zahtijevaj_uloge(Uloga.voditelj)
voditelj_ili_poslovodja = zahtijevaj_uloge(Uloga.voditelj, Uloga.poslovodja)
samo_vlasnik = zahtijevaj_ai_poslovodja()
_VRSTE_ODSUTNOSTI = {"godisnji", "bolovanje", "odsutan", "teren", "bad_soden"}   # bad_soden: #573

# Preslikavanje hrvatskih/stranih slova u ASCII za korisničko ime.
_ASCII = str.maketrans({
    "č": "c", "ć": "c", "š": "s", "ž": "z", "đ": "d",
    "Č": "c", "Ć": "c", "Š": "s", "Ž": "z", "Đ": "d",
})


def _slug(ime: str) -> str:
    baza = ime.translate(_ASCII).lower()
    rijeci = ["".join(c for c in r if c.isalnum()) for r in baza.split()]
    rijeci = [r for r in rijeci if r]
    return ".".join(rijeci) or "radnik"


def _jedinstveno(db: Session, kandidat: str, zauzeti: set[str]) -> str:
    ime = kandidat
    i = 1
    while ime in zauzeti or db.query(Korisnik).filter(Korisnik.korisnicko_ime == ime).first():
        i += 1
        ime = f"{kandidat}{i}"
    zauzeti.add(ime)
    return ime


@router.get("", response_model=list[KorisnikOut])
def popis(
    uloga: Uloga | None = Query(default=None),
    korisnik: Korisnik = Depends(trenutni_korisnik),
    db: Session = Depends(get_db),
):
    # Voditelj/poslovođa vide sve; ostali smiju dohvatiti samo popis radnika.
    if korisnik.uloga not in (Uloga.voditelj, Uloga.poslovodja) and uloga != Uloga.radnik:
        raise HTTPException(status_code=403, detail="Nemate ovlasti")
    q = db.query(Korisnik)
    if uloga:
        # Na operacije/naloge idu SAMO mehaničari (uloga radnik) — poslovođe/voditelji
        # dispečiraju, ne rade. (Prije je "radnik" vraćao i poslovođe.)
        if uloga == Uloga.radnik:
            # + ne-mehaničari označeni „radi na nalozima" (npr. skladištar Akshay)
            q = q.filter(or_(Korisnik.uloga == Uloga.radnik, Korisnik.radi_na_nalozima.is_(True)))
        else:
            q = q.filter(Korisnik.uloga == uloga)
        # Tko samo gleda evidenciju radnog vremena (npr. plaće) nije vozač/radnik za odabir.
        return [k for k in q.order_by(Korisnik.ime).all() if not je_samo_evidencija(k)]
    return q.order_by(Korisnik.ime).all()


# Stara zajednička lozinka novih računa (do 17.12.2026.). Više se NIKOME ne dodjeljuje —
# ostaje samo da se prepoznaju postojeći računi koji je još imaju (ruta /zadana-lozinka).
STARA_ZADANA_LOZINKA = "radnik123"
# Bez znakova koji se lako zamijene pri prepisivanju s ekrana (0/O, 1/l/I).
_ZNAKOVI = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def nasumicna_lozinka(duljina: int = 10) -> str:
    """Privremena lozinka novog računa: nasumična, svakome druga."""
    return "".join(secrets.choice(_ZNAKOVI) for _ in range(duljina))


@router.post("", response_model=KorisnikKreiran, status_code=201)
def kreiraj(podaci: KorisnikCreate, _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)):
    korisnicko = (podaci.korisnicko_ime or "").strip()
    if korisnicko:
        if db.query(Korisnik).filter(Korisnik.korisnicko_ime == korisnicko).first():
            raise HTTPException(status_code=409, detail="Korisničko ime već postoji")
    else:
        # nije upisano → generiraj iz imena (jedinstveno)
        korisnicko = _jedinstveno(db, _slug(podaci.ime), set())
    privremena = None if podaci.lozinka else nasumicna_lozinka()
    lozinka = podaci.lozinka or privremena
    k = Korisnik(
        ime=podaci.ime,
        korisnicko_ime=korisnicko,
        lozinka_hash=hash_lozinka(lozinka),
        uloga=podaci.uloga,
        telefon=podaci.telefon,
        funkcija=(podaci.funkcija or None),
        prijavljuje_se=True if podaci.prijavljuje_se is None else podaci.prijavljuje_se,
        # pristup portalu ≠ radnik radione: u evidenciju sam ulazi samo mehaničar
        u_evidenciji=(evidencija_radnici.zadano(podaci.uloga) if podaci.u_evidenciji is None
                      else podaci.u_evidenciji),
        mora_promijeniti_lozinku=True,   # lozinku zna i onaj tko je otvorio račun → korisnik postavlja svoju
    )
    zapamti(k, lozinka)
    db.add(k)
    db.commit()
    db.refresh(k)
    out = KorisnikKreiran.model_validate(k)
    out.pocetna_lozinka = privremena   # jednom, da je voditelj preda radniku
    return out


@router.post("/uvoz", response_model=KorisnikUvozRezultat)
def uvoz(podaci: KorisnikUvoz, _: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)):
    """Skupni uvoz korisnika iz zalijepljenog popisa imena (jedno po retku).

    Korisničko ime se generira iz imena (bez kvačica). Svatko dobiva SVOJU nasumičnu
    privremenu lozinku (vraća se jednom, u rezultatu) i pri prvoj prijavi postavlja vlastitu.
    Postojeća imena (isto ime i uloga) se preskaču.
    """
    postojeca = {
        k.ime.strip().lower()
        for k in db.query(Korisnik).filter(Korisnik.uloga == podaci.uloga).all()
    }
    zauzeti: set[str] = set()
    dodani: list[KorisnikUvozStavka] = []
    ukupno = 0
    for redak in podaci.tekst.splitlines():
        ime = redak.strip()
        # makni eventualni broj s početka i status s kraja (npr. "1  KOBEŠČAK DAVOR  NOVI")
        ime = ime.replace("\t", " ").strip()
        if not ime:
            continue
        # ako redak počinje rednim brojem, makni ga
        dijelovi = ime.split()
        if dijelovi and dijelovi[0].rstrip(".").isdigit():
            dijelovi = dijelovi[1:]
        # makni oznaku statusa na kraju
        if dijelovi and dijelovi[-1].upper() in ("NOVI", "NOVA", "STATUS"):
            dijelovi = dijelovi[:-1]
        ime = " ".join(dijelovi).strip()
        if not ime or ime.upper() in ("RADNIK", "RB", "POPIS RADNIKA RADIONE"):
            continue
        ukupno += 1
        if ime.lower() in postojeca:
            continue
        korisnicko = _jedinstveno(db, _slug(ime), zauzeti)
        lozinka = nasumicna_lozinka()
        novi = Korisnik(
            ime=ime.title(),
            korisnicko_ime=korisnicko,
            lozinka_hash=hash_lozinka(lozinka),
            uloga=podaci.uloga,
            u_evidenciji=evidencija_radnici.zadano(podaci.uloga),
            mora_promijeniti_lozinku=True,
        )
        zapamti(novi, lozinka)
        db.add(novi)
        postojeca.add(ime.lower())
        dodani.append(KorisnikUvozStavka(ime=ime.title(), korisnicko_ime=korisnicko, lozinka=lozinka))
    db.commit()
    return KorisnikUvozRezultat(
        dodano=len(dodani), preskoceno=ukupno - len(dodani), ukupno=ukupno, korisnici=dodani,
    )


@router.patch("/{korisnik_id}", response_model=KorisnikOut)
def azuriraj(
    korisnik_id: int,
    podaci: KorisnikUpdate,
    _: Korisnik = Depends(samo_voditelj),
    db: Session = Depends(get_db),
):
    k = db.get(Korisnik, korisnik_id)
    if not k:
        raise HTTPException(status_code=404, detail="Korisnik ne postoji")
    if podaci.ime is not None:
        k.ime = podaci.ime
    if podaci.uloga is not None:
        k.uloga = podaci.uloga
    if podaci.telefon is not None:
        k.telefon = podaci.telefon
    if podaci.funkcija is not None:
        k.funkcija = (podaci.funkcija or None)
    if "moduli" in podaci.model_fields_set:
        k.moduli = (podaci.moduli or None)   # [] → None (ništa skriveno)
    if podaci.aktivan is not None:
        k.aktivan = podaci.aktivan
    if podaci.prijavljuje_se is not None:
        k.prijavljuje_se = podaci.prijavljuje_se
    if podaci.narucitelj is not None:
        k.narucitelj = podaci.narucitelj
    if podaci.u_evidenciji is not None:
        k.u_evidenciji = podaci.u_evidenciji
    if podaci.radi_na_nalozima is not None:
        k.radi_na_nalozima = podaci.radi_na_nalozima
        if podaci.radi_na_nalozima:
            k.prijavljuje_se = True   # inače ga popisi mehaničara (plan, poveznice) preskaču
    if podaci.skupine_poslova is not None:
        from ..skupine import u_tekst
        k.skupine_poslova = u_tekst(podaci.skupine_poslova)
    if podaci.lozinka:
        k.lozinka_hash = hash_lozinka(podaci.lozinka)
        zapamti(k, podaci.lozinka)
    if podaci.google_email is not None:
        # Gmail adresa za prijavu preko Googlea (18.12.2026.): "" = makni; jedna adresa = jedan račun.
        from sqlalchemy import func

        from ..google_prijava import uredi_adresu
        if not podaci.google_email.strip():
            k.google_email = None
        else:
            adresa = uredi_adresu(podaci.google_email)
            if not adresa:
                raise HTTPException(status_code=400, detail="Upiši Gmail adresu (npr. ime.prezime@gmail.com).")
            drugi = (db.query(Korisnik).filter(func.lower(Korisnik.google_email) == adresa, Korisnik.id != k.id)
                     .first())
            if drugi:
                raise HTTPException(status_code=409, detail="Ta Gmail adresa je već upisana kod drugog korisnika.")
            k.google_email = adresa
    db.commit()
    db.refresh(k)
    return k


@router.get("/google")
def google_adrese(_: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)):
    """Gmail adrese za prijavu preko Googlea — SAMO voditelj. {id: adresa}; bez adrese = nema ga.
    `ukljuceno`: je li prijava preko Googlea postavljena (inače se polje u Šifrarniku ne prikazuje)."""
    from .. import google_prijava
    return {"ukljuceno": google_prijava.ukljuceno(),
            "adrese": {str(k.id): k.google_email
                       for k in db.query(Korisnik).filter(Korisnik.google_email.isnot(None)).all()}}


@router.get("/lozinke")
def lozinke(_: Korisnik = Depends(samo_vlasnik), db: Session = Depends(get_db)):
    """Lozinke portala po korisniku — SAMO vlasnik. {id: lozinka | null}; null = nepoznata
    (korisnik ju je sam promijenio ili je stari račun) → vlasnik postavi novu."""
    return {
        str(k.id): desifriraj(k.lozinka_vidljiva)
        for k in db.query(Korisnik).all()
    }


@router.get("/zadana-lozinka")
def na_zadanoj_lozinki(_: Korisnik = Depends(samo_voditelj), db: Session = Depends(get_db)):
    """Računi koji su još na STAROJ zajedničkoj lozinki (sigurnosni pregled 17.12.2026.).
    Samo popis tko — lozinke se ne vraćaju i ništa se ne mijenja. Oslanja se na šifriranu
    kopiju lozinke koju je postavio portal (briše se čim korisnik sam promijeni lozinku)."""
    out = [
        {"id": k.id, "ime": k.ime, "korisnicko_ime": k.korisnicko_ime, "uloga": k.uloga.value,
         "aktivan": bool(k.aktivan), "prijavljuje_se": k.prijavljuje_se is not False}
        for k in db.query(Korisnik).order_by(Korisnik.ime).all()
        if k.lozinka_vidljiva and desifriraj(k.lozinka_vidljiva) == STARA_ZADANA_LOZINKA
    ]
    return {"broj": len(out), "aktivnih": sum(1 for x in out if x["aktivan"]), "korisnici": out}


@router.patch("/{korisnik_id}/odsutnost", response_model=KorisnikOut)
def postavi_odsutnost(
    korisnik_id: int,
    podaci: OdsutnostUpdate,
    _: Korisnik = Depends(voditelj_ili_poslovodja),
    db: Session = Depends(get_db),
):
    """Postavi/obriši odsutnost radnika (godišnji/bolovanje za razdoblje)."""
    k = db.get(Korisnik, korisnik_id)
    if not k:
        raise HTTPException(status_code=404, detail="Korisnik ne postoji")
    vrsta = (podaci.vrsta or "").strip().lower() or None
    if vrsta in (None, "dostupan"):
        k.odsutnost_vrsta = k.odsutnost_od = k.odsutnost_do = None
    else:
        if vrsta not in _VRSTE_ODSUTNOSTI:
            raise HTTPException(status_code=400, detail="Nepoznata vrsta odsutnosti")
        if podaci.od and podaci.do and podaci.do < podaci.od:
            raise HTTPException(status_code=400, detail="Datum 'do' je prije 'od'")
        k.odsutnost_vrsta = vrsta
        k.odsutnost_od = podaci.od
        k.odsutnost_do = podaci.do
    db.commit()
    # Odmah preračunaj 💡 prijedloge (inače tek pozadinska petlja za ~1 min): odsutnom /
    # radniku na terenu ili u drugoj radioni (WhatsApp #413) stari prijedlozi padaju.
    # Automatika samo predlaže — dodijeljeni zadaci se ne diraju.
    from ..auto_popuni import popuni_tiho
    popuni_tiho(db)
    db.refresh(k)
    return k
