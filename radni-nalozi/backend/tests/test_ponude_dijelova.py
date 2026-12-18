"""Ponude za dijelove (Toni 15.12.2026.): uz dio „za naručiti" upisuju se/uvoze ponude
dobavljača i cijene s weba; sustav uzima NAJJEFTINIJU (cijena × količina + dostava), skladištar
je potvrđuje jednim klikom → „naručeno". Stigli dio se izdaje jednim klikom s popisa.
Upit dobavljačima se samo priprema (bez naših cijena i GB-a) — ništa se ne šalje."""
import os
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (Izdatnica, Korisnik, Nalog, NarudzbaDio, PonudaDio, Primka, RegistarVozila,
                        StatusNaloga, Uloga, Vozilo)
from app.routers import narudzbe as N
from app.routers import ponude as P
from app.routers.ponude import PonudaIn, UvozIn, UvozPregledIn, UvozStavka


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _scena(db):
    skl = Korisnik(ime="Skladištar", korisnicko_ime="skl", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(skl)
    v = Vozilo(gb="438", marka="VOLVO")
    db.add(v)
    db.flush()
    nalog = Nalog(broj="RN-1", vozilo_id=v.id, naslov="Kočnice", kreirao_id=skl.id, status=StatusNaloga.u_radu)
    db.add(nalog)
    db.add(RegistarVozila(gb="438", broj_sasije="YV2RT40A8KB123456", vozilo="VOLVO FH 460"))
    db.flush()
    a = NarudzbaDio(nalog_id=nalog.id, vozilo_gb="438", naziv="Kočni cilindar", kataloski="KC-333.1",
                    kolicina=2, jmj="kom", trazio_id=skl.id)
    b = NarudzbaDio(nalog_id=nalog.id, vozilo_gb="438", naziv="Zračni jastuk", kataloski="W01-358 9781",
                    kolicina=1, jmj="kom", trazio_id=skl.id)
    db.add_all([a, b])
    db.commit()
    return skl, nalog, a, b


def test_najjeftinija_racuna_kolicinu_i_dostavu():
    db = _db()
    skl, _, a, _b = _scena(db)
    P.dodaj(a.id, PonudaIn(dobavljac="Dobavljač A", cijena=100, dostava=30), korisnik=skl, db=db)   # 230
    P.dodaj(a.id, PonudaIn(dobavljac="Dobavljač B", cijena=110), korisnik=skl, db=db)               # 220
    r = P.dodaj(a.id, PonudaIn(dobavljac="Allegro", cijena=95, dostava=25, link="https://allegro.pl/oferta/x"),
                korisnik=skl, db=db)                                                               # 215
    assert [x["ukupno"] for x in r["ponude"]] == [215.0, 220.0, 230.0]
    naj = r["ponude"][0]
    assert r["najjeftinija_id"] == naj["id"] and naj["dobavljac"] == "Allegro" and naj["izvor"] == "web"
    sve = P.popis(_=skl, db=db)
    assert sve[str(a.id)]["najjeftinija_id"] == naj["id"] and len(sve[str(a.id)]["ponude"]) == 3
    # brisanje ponude → najjeftinija je sljedeća
    r2 = P.obrisi(naj["id"], _=skl, db=db)
    assert r2["ponude"][0]["dobavljac"] == "Dobavljač B"


def test_provjere_unosa():
    db = _db()
    skl, _, a, _b = _scena(db)
    for lose in (PonudaIn(dobavljac=" ", cijena=10), PonudaIn(dobavljac="X", cijena=0),
                 PonudaIn(dobavljac="X", cijena=10, dostava=-1), PonudaIn(dobavljac="X", cijena=10, link="allegro.pl/x")):
        with pytest.raises(HTTPException) as e:
            P.dodaj(a.id, lose, korisnik=skl, db=db)
        assert e.value.status_code == 400
    assert db.query(PonudaDio).count() == 0


def test_potvrda_jednim_klikom_narucuje_kod_dobavljaca(monkeypatch):
    db = _db()
    skl, _, a, _b = _scena(db)
    monkeypatch.setattr(P, "_danas_hr", lambda: date(2026, 12, 15))
    P.dodaj(a.id, PonudaIn(dobavljac="Dobavljač A", cijena=100), korisnik=skl, db=db)
    r = P.dodaj(a.id, PonudaIn(dobavljac="Dobavljač B", cijena=90, rok_dana=3), korisnik=skl, db=db)
    out = P.potvrdi(r["najjeftinija_id"], korisnik=skl, db=db)
    assert out["status"] == "naruceno" and out["dobavljac"] == "Dobavljač B" and out["rok"] == "2026-12-18"
    assert [x["odabrana"] for x in out["ponude"]] == [True, False]
    assert out["obradio"] == "Skladištar"
    # drugi klik (ili druga ponuda) više ne prolazi; ni nova ponuda
    with pytest.raises(HTTPException) as e:
        P.potvrdi(out["ponude"][1]["id"], korisnik=skl, db=db)
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:
        P.dodaj(a.id, PonudaIn(dobavljac="C", cijena=1), korisnik=skl, db=db)
    assert e.value.status_code == 409


def test_web_ponuda_postavlja_nacin_web():
    db = _db()
    skl, _, a, _b = _scena(db)
    r = P.dodaj(a.id, PonudaIn(dobavljac="Allegro", cijena=80, link="https://allegro.pl/oferta/x", izvor="web"),
                korisnik=skl, db=db)
    out = P.potvrdi(r["najjeftinija_id"], korisnik=skl, db=db)
    assert out["nacin"] == "web" and out["status"] == "naruceno"


def test_tekst_upita_ima_kataloski_kolicinu_sasiju_bez_cijena_i_gb():
    db = _db()
    skl, _, a, b = _scena(db)
    P.dodaj(a.id, PonudaIn(dobavljac="Dobavljač A", cijena=777.77), korisnik=skl, db=db)
    r = P.upit(ids="", jezik="hr", _=skl, db=db)
    t = r["tekst"]
    assert "KC-333.1" in t and "2 kom" in t and "W01-358 9781" in t
    assert "YV2RT40A8KB123456" in t and "VOLVO FH 460" in t
    assert "777" not in t and "438" not in t and "GB" not in t          # bez naših cijena i GB-a
    assert len(r["stavke"]) == 2
    en = P.upit(ids=str(b.id), jezik="en", _=skl, db=db)
    assert "part no. W01-358 9781" in en["tekst"] and "KC-333.1" not in en["tekst"]
    assert "chassis no. YV2RT40A8KB123456" in en["tekst"]


def test_upit_pokazuje_tko_je_dio_vec_isporucio():
    db = _db()
    skl, _, a, _b = _scena(db)
    db.add(Primka(dobavljac="STARI DOBAVLJAČ", broj_otpremnice="1", datum=date(2026, 11, 1), kreirao_id=skl.id,
                  stavke=[{"artikl": "Kočni cilindar (KC-333.1)", "kolicina": 1, "jedinica": "kom", "cijena": 99.0}]))
    db.commit()
    r = P.upit(ids="", jezik="hr", _=skl, db=db)
    st = next(s for s in r["stavke"] if s["id"] == a.id)
    assert st["prije"][0]["dobavljac"] == "STARI DOBAVLJAČ" and st["prije"][0]["cijena"] == 99.0
    assert r["dobavljaci"][0]["dobavljac"] == "STARI DOBAVLJAČ" and r["dobavljaci"][0]["dijelova"] == 1
    assert "99" not in r["tekst"]


def test_uvoz_zalijepljene_ponude():
    db = _db()
    skl, _, a, b = _scena(db)
    tekst = ("Ponuda br. 55\n"
             "KC-333.1\tKočni cilindar\t2\t118,50\n"
             "W01-358 9781 zračni jastuk 1 kom 92.00 EUR\n"
             "Nepoznati dio XYZ-999 12,00\n")
    pr = P.uvoz_pregled(UvozPregledIn(tekst=tekst), _=skl, db=db)["stavke"]
    assert {(x["narudzba_id"], x["cijena"]) for x in pr} == {(a.id, 118.5), (b.id, 92.0)}
    r = P.uvoz(UvozIn(dobavljac="Dobavljač C", rok_dana=2, dostava=15,
                      stavke=[UvozStavka(narudzba_id=x["narudzba_id"], cijena=x["cijena"]) for x in pr]),
               korisnik=skl, db=db)
    assert r["spremljeno"] == 2
    sve = P.popis(_=skl, db=db)
    pa = sve[str(a.id)]["ponude"][0]
    assert pa["dobavljac"] == "Dobavljač C" and pa["rok_dana"] == 2
    # dostava se računa jednom (uz prvu stavku), ne uz svaku
    assert sorted(x["ponude"][0]["dostava"] or 0 for x in sve.values()) == [0, 15.0]


def test_stigli_dio_se_izdaje_jednim_klikom_s_popisa():
    db = _db()
    skl, nalog, a, _b = _scena(db)
    p = Primka(dobavljac="Dobavljač B", broj_otpremnice="77", datum=date(2026, 12, 15), kreirao_id=skl.id,
               stavke=[{"artikl": "Kočni cilindar (KC-333.1)", "kolicina": 2, "jedinica": "kom", "cijena": 90.0,
                        "sifra": 333, "za": [{"gb": "438", "kolicina": 2, "narudzba_id": a.id}], "razduzenja": []}])
    db.add(p)
    db.flush()
    a.status, a.primka_id, a.primka_idx = "stiglo", p.id, 0
    db.commit()
    out = N.izdaj_sa_skladista(a.id, korisnik=skl, db=db)
    assert out["faza"] == "ugradjeno" and out["ugradjeno"] == 2
    i = db.query(Izdatnica).one()
    assert i.nalog_id == nalog.id and i.vozilo_gb == "438" and i.kolicina == 2 and i.cijena == 90.0
    with pytest.raises(HTTPException) as e:          # drugi klik ne radi drugu izdatnicu
        N.izdaj_sa_skladista(a.id, korisnik=skl, db=db)
    assert e.value.status_code == 409 and db.query(Izdatnica).count() == 1


def test_brisanje_dijela_brise_i_ponude():
    db = _db()
    skl, _, a, _b = _scena(db)
    P.dodaj(a.id, PonudaIn(dobavljac="A", cijena=10), korisnik=skl, db=db)
    pos = Korisnik(ime="Poslovođa", korisnicko_ime="pos", lozinka_hash="x", uloga=Uloga.poslovodja)
    db.add(pos)
    db.commit()
    N.obrisi(a.id, korisnik=pos, db=db)
    assert db.query(PonudaDio).count() == 0


def test_poruke_imaju_engleski_prijevod():
    from app.poruke_en import prevedi
    for hr in ("Ponuda ne postoji", "Upiši dobavljača ili web trgovinu.", "Cijena mora biti veća od 0.",
               "Dostava ne može biti manja od 0.", "Link mora početi s http:// ili https://.",
               "Dio je već naručen.", "Ovaj dio je već izdan ili ga na primki više nema."):
        assert prevedi(hr, "en") != hr


# --- Za naručiti PO DOBAVLJAČU, adresa dobavljača, „upit poslan" (Toni 17.12.2026.) ---
def test_po_dobavljacu_zadnji_iz_povijesti_odabrani_i_adresa():
    db = _db()
    skl, _, a, b = _scena(db)
    db.add(Primka(dobavljac="STARI DOBAVLJAČ d.o.o.", broj_otpremnice="1", datum=date(2026, 10, 1), kreirao_id=skl.id,
                  stavke=[{"artikl": "Kočni cilindar (KC-333.1)", "kolicina": 1, "jedinica": "kom", "cijena": 99.0}]))
    db.add(Primka(dobavljac="NOVIJI DOBAVLJAČ", broj_otpremnice="2", datum=date(2026, 12, 1), kreirao_id=skl.id,
                  stavke=[{"artikl": "Kočni cilindar (KC-333.1)", "kolicina": 1, "jedinica": "kom", "cijena": 120.0}]))
    db.commit()
    r = P.po_dobavljacu(_=skl, db=db)
    # dio A: kod koga je ZADNJI put kupljen (ne najjeftiniji); dio B: nema povijesti → nepoznat
    assert r["dijelovi"][a.id]["dobavljac"] == "NOVIJI DOBAVLJAČ" and r["dijelovi"][a.id]["izvor"] == "povijest"
    assert r["dijelovi"][a.id]["cijena"] == 120.0
    assert r["dijelovi"][b.id]["dobavljac"] is None and r["emailovi"] == {}
    # skladištar odabere dobavljača za B → pamti se na dijelu; za A promijeni na starog (cijena iz povijesti)
    P.dobavljac_dijela(b.id, P.DobavljacDijelaIn(dobavljac="Zračni Jastuci d.o.o.", dobavljac_sifra=77), korisnik=skl, db=db)
    P.dobavljac_dijela(a.id, P.DobavljacDijelaIn(dobavljac="Stari dobavljač d.o.o."), korisnik=skl, db=db)
    # adresa se upiše jednom (ključ ne ovisi o velikim slovima i točkama)
    P.spremi_email(P.DobavljacEmailIn(dobavljac="STARI DOBAVLJAČ D.O.O.", email=" prodaja@stari.example "), korisnik=skl, db=db)
    r = P.po_dobavljacu(_=skl, db=db)
    assert r["dijelovi"][b.id] == {"dobavljac": "Zračni Jastuci d.o.o.", "dobavljac_sifra": 77, "izvor": "odabran",
                                   "cijena": None, "datum": None, "upit_poslan": None}
    assert r["dijelovi"][a.id]["izvor"] == "odabran" and r["dijelovi"][a.id]["cijena"] == 99.0
    assert r["emailovi"] == {"Stari dobavljač d.o.o.": "prodaja@stari.example"}
    # prazno = natrag na prijedlog iz povijesti; adresa prazno = obrisana
    P.dobavljac_dijela(a.id, P.DobavljacDijelaIn(dobavljac=""), korisnik=skl, db=db)
    P.spremi_email(P.DobavljacEmailIn(dobavljac="Stari dobavljač d.o.o.", email=""), korisnik=skl, db=db)
    r = P.po_dobavljacu(_=skl, db=db)
    assert r["dijelovi"][a.id]["dobavljac"] == "NOVIJI DOBAVLJAČ" and r["emailovi"] == {}


def test_adresa_dobavljaca_dva_spremanja_u_isti_tren():
    """Izlazak iz polja + klik na gumb pošalju dva spremanja iste NOVE adrese: drugo ne vidi redak
    koji je prvo upravo upisalo. Prije je to bila greška 500 (jedinstveni ključ), sad se redak ažurira."""
    db = _db()
    skl, *_ = _scena(db)
    P.spremi_email(P.DobavljacEmailIn(dobavljac="Novi d.o.o.", email="a@novi.example"), korisnik=skl, db=db)
    pravi, prvi = db.query, [True]

    class Prazno:
        def filter(self, *a):
            return self

        def first(self):
            return None

    def upit(*a, **k):
        if prvi and a and a[0] is P.DobavljacKontakt:
            prvi.clear()
            return Prazno()
        return pravi(*a, **k)

    db.query = upit
    r = P.spremi_email(P.DobavljacEmailIn(dobavljac="NOVI D.O.O.", email="b@novi.example"), korisnik=skl, db=db)
    db.query = pravi
    assert r["email"] == "b@novi.example"
    svi = db.query(P.DobavljacKontakt).all()
    assert len(svi) == 1 and svi[0].email == "b@novi.example" and svi[0].azurirao_id == skl.id


def test_adresa_dobavljaca_i_odabir_granice():
    db = _db()
    skl, _, a, _b = _scena(db)
    for los in ("nije-adresa", "a@b", "dva@x.hr, tri@x.hr", "s razmakom@x.hr"):
        with pytest.raises(HTTPException) as e:
            P.spremi_email(P.DobavljacEmailIn(dobavljac="Dobavljač", email=los), korisnik=skl, db=db)
        assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        P.spremi_email(P.DobavljacEmailIn(dobavljac=" . ", email="a@b.hr"), korisnik=skl, db=db)
    assert e.value.status_code == 400
    # dobavljač se ovdje bira samo dok dio nije naručen
    a.status = "naruceno"
    db.commit()
    with pytest.raises(HTTPException) as e:
        P.dobavljac_dijela(a.id, P.DobavljacDijelaIn(dobavljac="Netko"), korisnik=skl, db=db)
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:
        P.dobavljac_dijela(99999, P.DobavljacDijelaIn(dobavljac="Netko"), korisnik=skl, db=db)
    assert e.value.status_code == 404


def test_upit_poslan_je_samo_oznaka_na_dijelovima_za_naruciti():
    db = _db()
    skl, _, a, b = _scena(db)
    b.status = "naruceno"          # već naručen dio ne dobiva oznaku
    db.commit()
    assert P.upit_poslan(P.UpitPoslanIn(ids=[a.id, b.id]), _=skl, db=db) == {"oznaceno": 1}
    db.refresh(a); db.refresh(b)
    assert a.upit_poslan is not None and b.upit_poslan is None and a.status == "trazeno"
    assert P.po_dobavljacu(_=skl, db=db)["dijelovi"][a.id]["upit_poslan"]
    P.upit_poslan(P.UpitPoslanIn(ids=[a.id], poslan=False), _=skl, db=db)
    db.refresh(a)
    assert a.upit_poslan is None
    assert P.upit_poslan(P.UpitPoslanIn(ids=[]), _=skl, db=db) == {"oznaceno": 0}


# --- 📦 Naruči za skladište (Toni 17.12.2026.): bez GB-a i bez naloga ---
def test_naruci_za_skladiste_bez_gb_i_naloga():
    db = _db()
    skl, _, _a, _b = _scena(db)
    r = N.naruci_za_skladiste(N.ZaSkladisteIn(stavke=[
        N.ZaSkladisteStavka(naziv="Filter ulja", kataloski="FU-1", sifra=5235, kolicina=7, dobavljac="Filteri d.o.o.", dobavljac_sifra=12),
        N.ZaSkladisteStavka(naziv="Antifriz 10/1", kolicina=4, jmj="l"),
        N.ZaSkladisteStavka(naziv="  ", kolicina=1),                       # prazna stavka se preskače
    ]), korisnik=skl, db=db)
    assert len(r) == 2
    assert all(x["za_skladiste"] and x["status"] == "trazeno" and not x["vozilo_gb"] and x["nalog_id"] is None for x in r)
    assert r[0]["dobavljac"] == "Filteri d.o.o." and r[0]["dobavljac_sifra"] == 12 and r[1]["dobavljac"] is None and r[1]["jmj"] == "l"
    # dio sjeda u grupu svog dobavljača na „Za naručiti"
    pd = P.po_dobavljacu(_=skl, db=db)["dijelovi"]
    assert pd[r[0]["id"]]["dobavljac"] == "Filteri d.o.o." and pd[r[0]["id"]]["izvor"] == "odabran"
    assert pd[r[1]["id"]]["dobavljac"] is None
    # u tekstu upita nema vozila ni šasije (dio nije za vozilo)
    t = P.upit(ids=str(r[0]["id"]), jezik="hr", _=skl, db=db)["tekst"]
    assert "FU-1" in t and "7 kom" in t and "šasij" not in t.lower()
    for los in ([], [N.ZaSkladisteStavka(naziv="Dio", kolicina=0)]):
        with pytest.raises(HTTPException) as e:
            N.naruci_za_skladiste(N.ZaSkladisteIn(stavke=los), korisnik=skl, db=db)
        assert e.value.status_code == 400


def test_naruci_za_skladiste_samo_skladistar_i_voditelj():
    from fastapi.routing import APIRoute
    ruta = next(r for r in N.router.routes if isinstance(r, APIRoute) and r.path == "/narudzbe/za-skladiste")
    assert any(d.call is N.za_skladiste for d in ruta.dependant.dependencies)
    for uloga, smije in ((Uloga.skladistar, True), (Uloga.voditelj, True), (Uloga.poslovodja, False), (Uloga.radnik, False)):
        k = Korisnik(ime="X", korisnicko_ime="x", lozinka_hash="x", uloga=uloga)
        if smije:
            assert N.za_skladiste(korisnik=k) is k
        else:
            with pytest.raises(HTTPException) as e:
                N.za_skladiste(korisnik=k)
            assert e.value.status_code == 403
