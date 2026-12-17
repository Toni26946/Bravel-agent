"""Tok dijelova (Toni 15.12.2026.): u nalog se dio samo UPIŠE (dio skuplji od 50 € mora imati
sliku, potrošni materijal ne). Stanje skladišta i odluku „izdaj sa skladišta / naruči razliku"
vidi i radi SAMO skladištar na Nabavi: što postoji čeka izdavanje, na popisu za narudžbu ostaje
samo ono čega nema. Skladištar izdaje jednim klikom. Mehaničar ne vidi ništa o skladištu.
Uz narudžbu ide broj šasije vozila. Cijena je svugdje zadnja nabavna."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (ArtiklCijena, Izdatnica, Korisnik, Nalog, NarudzbaDio, RegistarVozila,
                        StatusNaloga, Uloga, Vozilo)
from app.routers import narudzbe as N
from app.routers.narudzbe import NarudzbaIn, StatusIn


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _scena(db):
    meh = Korisnik(ime="Meh", korisnicko_ime="meh", lozinka_hash="x", uloga=Uloga.radnik)
    vod = Korisnik(ime="Poslovođa", korisnicko_ime="pos", lozinka_hash="x", uloga=Uloga.poslovodja)
    skl = Korisnik(ime="Skladištar", korisnicko_ime="skl", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add_all([meh, vod, skl])
    v = Vozilo(gb="438", marka="VOLVO")
    v2 = Vozilo(gb="501", marka="MAN")
    db.add_all([v, v2])
    db.flush()
    n1 = Nalog(broj="RN-1", vozilo_id=v.id, naslov="Kočnice", kreirao_id=vod.id, status=StatusNaloga.u_radu)
    n2 = Nalog(broj="RN-2", vozilo_id=v2.id, naslov="Kočnice", kreirao_id=vod.id, status=StatusNaloga.u_radu)
    db.add_all([n1, n2])
    db.add(RegistarVozila(gb="438", broj_sasije="YV2RT40A8KB123456", vozilo="VOLVO FH 460"))
    # cijene iz „Kocke stanja": skupi dio, jeftini dio, ulje (potrošno)
    db.add_all([ArtiklCijena(sifra=29087, naziv="Disk pločice", cijena=120.0),
                ArtiklCijena(sifra=111, naziv="Osigurač igle", cijena=3.5),
                ArtiklCijena(sifra=222, naziv="Ulje motorno 5W30 20L", cijena=180.0)])
    db.commit()
    return meh, vod, skl, n1, n2


def _upisi_pa_odluci(db, nalog, unosi, skl, **polja):
    """Unos iz naloga (uvijek „traženo") + odluka skladištara „izdaj sa skladišta" → redovi."""
    r = N.dodaj(nalog.id, NarudzbaIn(**polja), korisnik=unosi, db=db)
    assert [x["status"] for x in r["redovi"]] == ["trazeno"]
    return N.odluka_sa_skladista(r["id"], None, korisnik=skl, db=db)["redovi"]


def _stanje(monkeypatch, mapa):
    """Apross zaliha u testu: {šifra: [(skladište, stanje)]}."""
    monkeypatch.setattr(N, "_apross_stanje", lambda db: mapa)


# --- obavezna slika -----------------------------------------------------------
def test_skupi_dio_trazi_sliku_a_jeftini_i_potrosni_ne(monkeypatch):
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {})
    with pytest.raises(HTTPException) as e:
        N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087), korisnik=vod, db=db)
    assert e.value.status_code == 400 and "50 €" in e.value.detail
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, fotografije=["/uploads/a.jpg"]),
                korisnik=vod, db=db)
    assert r["status"] == "trazeno" and r["sifra"] == 29087
    # jeftini dio (3,50 €) i potrošni materijal (ulje 180 €) → bez slike
    assert N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111), korisnik=vod, db=db)["status"] == "trazeno"
    assert N.dodaj(n1.id, NarudzbaIn(naziv="Ulje motorno 5W30 20L", sifra=222), korisnik=vod, db=db)["status"] == "trazeno"


def test_nepoznata_cijena_trazi_sliku(monkeypatch):
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {})
    with pytest.raises(HTTPException) as e:
        N.dodaj(n1.id, NarudzbaIn(naziv="Kompresor klime", kataloski="ZZ-9911"), korisnik=vod, db=db)
    assert e.value.status_code == 400 and "nije poznata" in e.value.detail
    info = N.provjera_dijela(db, None, "ZZ-9911", "Kompresor klime")
    assert info["slika_obavezna"] is True and info["slika_razlog"] == "nepoznata_cijena" and info["cijena"] is None


def test_mehanicar_samo_upisuje_dio_i_ne_vidi_nista_o_skladistu(monkeypatch):
    """Toni 15.12.2026.: mehaničar samo upiše dio (+ slika > 50 €); o skladištu ne vidi ništa."""
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {29087: [("Glavno", 5.0)]})
    # skupi dio bez slike → ne prolazi ni mehaničaru
    with pytest.raises(HTTPException) as e:
        N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, kolicina=2), korisnik=meh, db=db)
    assert e.value.status_code == 400 and "sliku" in e.value.detail
    # sa slikom: SVE ide na popis „za naručiti" — iz naloga se ništa ne dijeli (ni kad klijent to traži)
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, kolicina=6, sa_skladista=5,
                                  fotografije=["/uploads/a.jpg"]), korisnik=meh, db=db)
    assert [(x["status"], x["kolicina"]) for x in r["redovi"]] == [("trazeno", 6.0)]
    # mehaničar dobiva SAMO pravilo slike: ni stanje, ni policu, ni cijenu, ni šifru
    info = N.stanje_dijela(sifra=29087, kataloski=None, naziv="Disk pločice", nalog_id=n1.id, kolicina=1,
                           gb=None, korisnik=meh, db=db)
    assert set(info) == {"potrosno", "slika_obavezna", "slika_razlog", "slika_prag"}
    assert info["slika_obavezna"] is True
    ured = N.stanje_dijela(sifra=29087, kataloski=None, naziv="Disk pločice", nalog_id=n1.id, kolicina=6,
                           gb=None, korisnik=skl, db=db)
    assert ured["cijena"] == 120.0 and ured["stanje"] == 5 and ured["sa_skladista"] == 5 and ured["naruciti"] == 1
    # odluka je skladištareva: 5 kom ide u „za izdati", na popisu za narudžbu ostaje razlika
    with pytest.raises(HTTPException):      # mehaničar nema pristup odluci
        N.skladiste(meh)
    red = N.odluka_sa_skladista(r["id"], None, korisnik=skl, db=db)["redovi"]
    assert sorted((x["status"], x["kolicina"]) for x in red) == [("trazeno", 1.0), ("za_izdati", 5.0)]
    izd = next(x for x in red if x["status"] == "za_izdati")
    assert izd["fotografije"] == ["/uploads/a.jpg"] and izd["trazio"] == "Meh" and izd["sifra"] == 29087
    # mehaničar na nalogu: što se izdaje sa skladišta piše „Sa skladišta", ostatak „Traženo"
    assert sorted((x["status"], x["kolicina"]) for x in N.popis_naloga(n1.id, korisnik=meh, db=db)) == [
        ("sa_skladista", 5.0), ("trazeno", 1.0)]
    assert {x["status"] for x in N.popis_naloga(n1.id, korisnik=vod, db=db)} == {"trazeno", "za_izdati"}
    # ostatak (1 kom) se ne može „izdati": slobodnog više nema
    ost = next(x for x in red if x["status"] == "trazeno")
    with pytest.raises(HTTPException) as e:
        N.odluka_sa_skladista(ost["id"], None, korisnik=skl, db=db)
    assert e.value.status_code == 409
    # dio koji već čeka izdavanje nije više „za naručiti"
    with pytest.raises(HTTPException) as e:
        N.odluka_sa_skladista(izd["id"], None, korisnik=skl, db=db)
    assert e.value.status_code == 409


def test_skladistar_s_nabave_ima_isti_unos(monkeypatch):
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {29087: [("Glavno", 3.0)]})
    gb = n1.vozilo.gb
    with pytest.raises(HTTPException) as e:
        N.dodaj_s_nabave(N.NovaNarudzbaIn(gb=gb, naziv="Disk pločice", sifra=29087, kolicina=5), korisnik=skl, db=db)
    assert e.value.status_code == 400 and "sliku" in e.value.detail
    r = N.dodaj_s_nabave(N.NovaNarudzbaIn(gb=gb, naziv="Disk pločice", sifra=29087, kolicina=5, sa_skladista=3,
                                          fotografije=["/uploads/a.jpg"]), korisnik=skl, db=db)
    assert sorted((x["status"], x["kolicina"]) for x in r["redovi"]) == [("trazeno", 2.0), ("za_izdati", 3.0)]
    # provjera po GB-u (s Nabave nema id naloga): već upisano za izdati se ne nudi drugi put
    info = N.stanje_dijela(sifra=29087, kataloski=None, naziv="Disk pločice", nalog_id=None, kolicina=1,
                           gb=gb, korisnik=skl, db=db)
    assert info["slobodno"] == 0 and info["sa_skladista"] == 0


# --- skladište prvo -----------------------------------------------------------
def test_provjera_dijeli_na_izdati_i_naruciti(monkeypatch):
    db = _db()
    meh, vod, skl, n1, n2 = _scena(db)
    _stanje(monkeypatch, {29087: [("Glavno", 3.0)]})
    info = N.provjera_dijela(db, 29087, None, "Disk pločice", 5, n1.id)
    assert info["stanje"] == 3 and info["slobodno"] == 3
    assert info["sa_skladista"] == 3 and info["naruciti"] == 2 and info["cijena"] == 120.0
    red = _upisi_pa_odluci(db, n1, vod, skl, naziv="Disk pločice", sifra=29087, kolicina=5,
                           fotografije=["/uploads/a.jpg"])
    st = sorted((x["status"], x["kolicina"]) for x in red)
    assert st == [("trazeno", 2.0), ("za_izdati", 3.0)]     # na popisu za narudžbu ostaje samo razlika
    # ono što čeka izdavanje je REZERVIRANO: drugi nalog više nema slobodnog
    drugo = N.provjera_dijela(db, 29087, None, "Disk pločice", 1, n2.id)
    assert drugo["slobodno"] == 0 and drugo["sa_skladista"] == 0 and drugo["naruciti"] == 1
    assert [x["nalog_broj"] for x in drugo["rezervirano"]] == ["RN-1"]
    r2 = N.dodaj(n2.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, fotografije=["/uploads/a.jpg"]),
                 korisnik=vod, db=db)
    with pytest.raises(HTTPException) as e:
        N.odluka_sa_skladista(r2["id"], N.SaSkladistaIn(kolicina=1), korisnik=skl, db=db)
    assert e.value.status_code == 409
    # isti nalog: već upisano za izdati se ne nudi drugi put
    isto = N.provjera_dijela(db, 29087, None, "Disk pločice", 1, n1.id)
    assert isto["slobodno"] == 0 and any(x["status"] == "za_izdati" and x["ovaj_nalog"] for x in isto["naruceno"])


def test_sifra_se_nalazi_po_kataloskom_broju(monkeypatch):
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    from app import aross
    from app.routers import integracije
    monkeypatch.setattr(aross, "konfigurirano", lambda db: True)
    monkeypatch.setattr(integracije, "_artikli_mapa", lambda db, osvjezi=False: {
        29087: {"sifra": 29087, "naziv": "DISK PLOČICE WVA 29087", "kataloskiBroj": "29.087-X"}})
    _stanje(monkeypatch, {29087: [("Glavno", 2.0)]})
    info = N.provjera_dijela(db, None, "29087 x", None, 1, n1.id)
    assert info["sifra"] == 29087 and info["artikl_naziv"] == "DISK PLOČICE WVA 29087"
    assert info["sa_skladista"] == 1 and info["naruciti"] == 0 and info["slika_razlog"] == "skupo"
    red = _upisi_pa_odluci(db, n1, vod, skl, kataloski="29087 x", kolicina=1, fotografije=["/uploads/a.jpg"])
    r = red[0]
    assert r["status"] == "za_izdati" and r["sifra"] == 29087 and len(red) == 1
    assert r["naziv"] == "DISK PLOČICE WVA 29087"     # upisan samo kataloški → naziv iz šifrarnika
    # nepoznat kataloški → nema ga na stanju, sve ide na popis za narudžbu
    nema = N.provjera_dijela(db, None, "NEMA-1", "Nešto", 2, n1.id)
    assert nema["sifra"] is None and nema["sa_skladista"] == 0 and nema["naruciti"] == 2


# --- izdavanje jednim klikom ---------------------------------------------------
def test_skladistar_izdaje_jednim_klikom_i_ponistavanje(monkeypatch):
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {29087: [("Glavno", 4.0)]})
    r = _upisi_pa_odluci(db, n1, vod, skl, naziv="Disk pločice", kataloski="29087", sifra=29087, kolicina=2,
                         fotografije=["/uploads/a.jpg"])[0]
    nid = r["id"]
    assert r["status"] == "za_izdati" and r["faza"] == "za_izdati"
    with pytest.raises(HTTPException):      # mehaničar ne izdaje
        N.skladiste(meh)
    out = N.izdaj_sa_skladista(nid, korisnik=skl, db=db)
    assert out["status"] == "izdano" and out["ugradjeno"] == 2 and out["obradio"] == "Skladištar"
    i = db.query(Izdatnica).one()
    assert (i.nalog_id, i.vozilo_gb, i.artikl_sifra, i.kolicina, i.kataloski) == (n1.id, "438", 29087, 2, "29087")
    assert i.cijena == 120.0 and i.cijena_izvor == "kocka" and out["izdatnica_id"] == i.id
    with pytest.raises(HTTPException) as e:     # drugi klik ne radi drugu izdatnicu
        N.izdaj_sa_skladista(nid, korisnik=skl, db=db)
    assert e.value.status_code == 409 and db.query(Izdatnica).count() == 1
    with pytest.raises(HTTPException):          # izdano se ne vraća na popis ni ne briše
        N.postavi_status(nid, StatusIn(status="trazeno"), korisnik=skl, db=db)
    with pytest.raises(HTTPException):
        N.obrisi(nid, korisnik=skl, db=db)
    # brisanje izdatnice na nalogu → dio opet čeka izdavanje
    from app.routers.nalozi import izdatnica_obrisi
    izdatnica_obrisi(n1.id, i.id, korisnik=vod, db=db)
    n = db.get(NarudzbaDio, nid)
    assert n.status == "za_izdati" and n.izdatnica_id is None and db.query(Izdatnica).count() == 0


def test_nema_ga_na_polici_vrati_na_popis_za_narudzbu(monkeypatch):
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {111: [("Glavno", 10.0)]})
    r = _upisi_pa_odluci(db, n1, vod, skl, naziv="Osigurač igle", sifra=111, kolicina=4)[0]
    assert r["status"] == "za_izdati"
    r2 = N.postavi_status(r["id"], StatusIn(status="trazeno"), korisnik=skl, db=db)
    assert r2["status"] == "trazeno" and r2["faza"] == "trazeno"
    # više nije rezervirano
    assert N.provjera_dijela(db, 111, None, "Osigurač igle", 1, n1.id)["slobodno"] == 10


# --- šasija uz narudžbu ---------------------------------------------------------
def test_popis_za_narudzbu_ima_gb_sasiju_i_kataloski(monkeypatch):
    db = _db()
    meh, vod, skl, n1, n2 = _scena(db)
    _stanje(monkeypatch, {})
    N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", kataloski="A-55", sifra=111), korisnik=vod, db=db)
    N.dodaj(n2.id, NarudzbaIn(naziv="Osigurač igle", kataloski="A-55", sifra=111), korisnik=vod, db=db)
    svi = {x["vozilo_gb"]: x for x in N.popis(status=None, _=skl, db=db)}
    assert svi["438"]["sasija"] == "YV2RT40A8KB123456" and svi["438"]["vozilo_naziv"] == "VOLVO FH 460"
    assert svi["438"]["kataloski"] == "A-55"
    assert svi["501"]["sasija"] is None          # vozilo bez šasije u registru → prazno, ne puca
    assert N.popis_naloga(n1.id, korisnik=vod, db=db)[0]["sasija"] == "YV2RT40A8KB123456"


# --- pregled: koji dio na koje vozilo (po kataloškom broju) -----------------------
def test_dijelovi_po_vozilu_po_kataloskom(monkeypatch):
    from datetime import date
    from app.models import Primka
    from app.routers.primke import dijelovi_po_vozilu
    db = _db()
    meh, vod, skl, n1, n2 = _scena(db)
    pr = Primka(dobavljac="Dobavljač", datum=date(2026, 11, 3), kreirao_id=skl.id, stavke=[
        # staro razduženje bez izdatnice + razduženje koje IMA izdatnicu (ne smije se brojati dvaput)
        {"artikl": "Zračni jastuk (W01-358 9781)", "kolicina": 2, "jedinica": "kom", "cijena": 90,
         "razduzenja": [{"gb": "501", "kolicina": 1}, {"gb": "438", "kolicina": 1, "izdatnica_id": 999}]},
    ])
    db.add(pr)
    db.flush()
    db.add_all([
        Izdatnica(nalog_id=n1.id, vozilo_gb="438", artikl_sifra=29087, artikl_naziv="Disk pločice",
                  kataloski="29.087", kolicina=2, cijena=120.0, kreirao_id=skl.id),
        Izdatnica(nalog_id=n2.id, vozilo_gb="501", artikl_naziv="Disk pločice (29087)", kolicina=1,
                  cijena=118.0, kreirao_id=skl.id),
        Izdatnica(nalog_id=n1.id, vozilo_gb="438", artikl_naziv="Zračni jastuk", kolicina=1, cijena=90.0,
                  primka_id=pr.id, primka_idx=0, kreirao_id=skl.id),
    ])
    db.commit()
    out = dijelovi_po_vozilu(_=skl, db=db)
    red = out["redovi"]
    assert len(red) == 4
    # isti kataloški broj (različito zapisan) → oba vozila
    assert sorted(x["gb"] for x in red if x["kat"] == "29087") == ["438", "501"]
    # kataloški s primke (izdatnica ga nema) i staro razduženje bez izdatnice
    jastuk = [x for x in red if x["kat"] == "W013589781"]
    assert sorted((x["gb"], x["izvor"]) for x in jastuk) == [("438", "izdatnica"), ("501", "primka")]
    assert out["vozila"]["438"] == {"sasija": "YV2RT40A8KB123456", "vozilo": "VOLVO FH 460"}
    assert out["vozila"]["501"]["sasija"] is None


def test_poruke_imaju_engleski_prijevod():
    from app.poruke_en import prevedi
    for hr in ("Dio je skuplji od 50 € — dodaj sliku dijela.",
               "Cijena dijela nije poznata — dodaj sliku dijela.",
               "Na skladištu više nema toliko tog dijela — provjeri stanje ponovno.",
               "Dio nema šifru artikla — ne može se izdati sa skladišta.",
               "Dio je već izdan sa skladišta — prvo obriši izdatnicu na nalogu.",
               "Ovaj dio ne čeka izdavanje sa skladišta.",
               "Ovaj dio nije na popisu za naručiti za vozilo.",
               "Dio nije vezan na radni nalog."):
        assert prevedi(hr, "en") != hr


# --- jedna cijena svugdje = zadnja nabavna ----------------------------------------
def test_cijena_je_zadnja_nabavna_noviji_datum_pobjedjuje():
    """Toni 15.12.2026.: cijena svugdje ista = zadnja nabavna (popis nabave ILI primka — što je novije)."""
    from datetime import date
    from app.izdatnica_cijena import procijeni, zadnja_nabavna
    from app.models import NabavaStavka, Primka
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    db.add(NabavaStavka(uvoz_id="u", datum=date(2026, 12, 1), dobavljac="CIAK", artikl_sifra=500,
                        naziv="Jastuk ovjesa", vrijednost=85.0, kolicina=1, cijena=85.0, procjena=False))
    db.add(Primka(dobavljac="CIAK", datum=date(2026, 12, 10), kreirao_id=skl.id,
                  stavke=[{"artikl": "Jastuk ovjesa (1DK20C5-PHO)", "sifra": 500, "kolicina": 4, "cijena": 82}]))
    db.commit()
    assert procijeni(db, 500, None, "Jastuk ovjesa") == (82.0, "primke")       # primka je novija
    assert procijeni(db, None, "1DK20C5-PHO", None) == (82.0, "primke")        # i po kataloškom broju
    zn = zadnja_nabavna(db, 500, None, None)
    assert (zn["cijena"], zn["dobavljac"], zn["datum"]) == (82.0, "CIAK", date(2026, 12, 10))
    # novija kupnja u popisu nabave → ona je zadnja; isti dan → popis
    db.add(NabavaStavka(uvoz_id="u", datum=date(2026, 12, 10), dobavljac="CIAK", artikl_sifra=500,
                        naziv="Jastuk ovjesa", vrijednost=88.0, kolicina=1, cijena=88.0, procjena=False))
    db.commit()
    assert procijeni(db, 500, None, None) == (88.0, "popis")
    # ista cijena i u provjeri pri unosu (pravilo slike) i u pretrazi artikala
    assert N.provjera_dijela(db, 500, None, "Jastuk ovjesa", 1, n1.id)["cijena"] == 88.0
    nadjeno = [x for x in N.artikli_trazi(q="jastuk", _=skl, db=db) if x["sifra"] == 500]
    assert nadjeno and nadjeno[0]["cijena"] == 88.0
    # bez ijedne kupnje → Kocka stanja (kao i dosad)
    assert procijeni(db, 29087, None, "Disk pločice") == (120.0, "kocka")


def test_mehanicar_ne_vidi_cijene_u_utrosenim_dijelovima_niti_ih_moze_upisati():
    """Toni 15.12.2026.: mehaničar ne vidi cijenu — ni u „Utrošenim dijelovima". Ured vidi kao dosad."""
    from app.routers import nalozi as NL
    db = _db()
    meh, vod, skl, n1, _n2 = _scena(db)
    NL.izdatnica_dodaj(n1.id, NL.IzdatnicaIn(artikl_sifra=29087, artikl_naziv="Disk pločice", kolicina=2, cijena=60.57),
                       korisnik=vod, db=db)
    skl.moduli = ["/nalozi"]          # skladištar s pristupom nalozima
    db.commit()
    # mehaničar: popis bez cijene, iznosa i izvora cijene
    red = NL.izdatnice_popis(n1.id, korisnik=meh, db=db)
    assert [(x["artikl_naziv"], x["kolicina"]) for x in red] == [("Disk pločice", 2.0)]
    assert all(x["cijena"] is None and x["iznos"] is None and x["cijena_izvor"] is None for x in red)
    # poslovođa i skladištar vide kao dosad
    for ured in (vod, skl):
        x = NL.izdatnice_popis(n1.id, korisnik=ured, db=db)[0]
        assert x["cijena"] == 60.57 and x["iznos"] == 121.14
    # mehaničar može upisati utrošeni dio, ali poslana cijena se ne sprema i ne vraća mu se
    out = NL.izdatnica_dodaj(n1.id, NL.IzdatnicaIn(artikl_sifra=111, artikl_naziv="Osigurač igle", kolicina=4, cijena=999.0),
                             korisnik=meh, db=db)
    assert out["cijena"] is None and out["iznos"] is None
    # u bazi NIJE mehaničareva cijena nego ona koju sustav sam nađe (ovdje „Kocka stanja": 3,50 €)
    spremljeno = db.query(Izdatnica).filter(Izdatnica.artikl_sifra == 111).one()
    assert spremljeno.cijena == 3.5 and spremljeno.cijena_izvor == "kocka"


def test_mehanicar_ne_moze_brisati_utroseni_dio_ni_mijenjati_mu_tip():
    """Toni 15.12.2026.: brisanje (×) i promjena tipa u „Utrošenim dijelovima" samo za ured."""
    from app.routers import nalozi as NL
    db = _db()
    meh, vod, skl, n1, _n2 = _scena(db)
    izd = NL.izdatnica_dodaj(n1.id, NL.IzdatnicaIn(artikl_sifra=29087, artikl_naziv="Disk pločice", kolicina=2),
                             korisnik=vod, db=db)
    with pytest.raises(HTTPException) as e:
        NL.izdatnica_tip(n1.id, izd["id"], NL.IzdatnicaTipIn(tip="osnovno"), korisnik=meh, db=db)
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        NL.izdatnica_obrisi(n1.id, izd["id"], korisnik=meh, db=db)
    assert e.value.status_code == 403
    assert db.get(Izdatnica, izd["id"]).tip == "dijelovi"
    # poslovođa i skladištar (s pristupom nalozima) rade kao dosad
    skl.moduli = ["/nalozi"]
    db.commit()
    assert NL.izdatnica_tip(n1.id, izd["id"], NL.IzdatnicaTipIn(tip="osnovno"), korisnik=skl, db=db)["tip"] == "osnovno"
    NL.izdatnica_obrisi(n1.id, izd["id"], korisnik=vod, db=db)
    assert db.get(Izdatnica, izd["id"]) is None


# --- „Uzmi sa skladišta" / „Naruči" na samom nalogu (Toni 17.12.2026.) ---------
def _skl_s_nalozima(db, skl):
    """Skladištar otvara naloge samo ako mu je dodijeljen modul „/nalozi" (pravilo pristupa ostaje)."""
    skl.moduli = ["/nalozi"]
    db.commit()


def test_ured_uzima_sa_skladista_s_naloga_odmah_izdatnica(monkeypatch):
    """Skladištar / poslovođa / voditelj na nalogu: „Uzmi sa skladišta" = izdatnica na taj nalog."""
    db = _db()
    meh, vod, skl, n1, n2 = _scena(db)
    _stanje(monkeypatch, {29087: [("Glavno", 5.0)]})
    _skl_s_nalozima(db, skl)
    # sve se uzima sa skladišta → slika skupog dijela se ne traži (ništa se ne naručuje)
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, kolicina=2, sa_skladista=2, uzmi=True),
                korisnik=vod, db=db)
    assert [(x["status"], x["kolicina"]) for x in r["redovi"]] == [("izdano", 2.0)]
    i = db.query(Izdatnica).one()
    assert (i.nalog_id, i.vozilo_gb, i.artikl_sifra, i.kolicina) == (n1.id, "438", 29087, 2)
    assert r["izdatnica_id"] == i.id and r["obradio"] == "Poslovođa"
    # Apross to još nije skinuo sa stanja → drugom nalogu se nudi samo ostatak (5 − 2)
    drugo = N.provjera_dijela(db, 29087, None, "Disk pločice", 4, n2.id)
    assert drugo["stanje"] == 5 and drugo["izdano_ceka"] == 2 and drugo["slobodno"] == 3
    assert drugo["sa_skladista"] == 3 and drugo["naruciti"] == 1 and drugo["uzeto"] == 0
    assert N.provjera_dijela(db, 29087, None, "Disk pločice", 1, n1.id)["uzeto"] == 2
    # kad izdatnica ode u Apross, Apross sam smanji stanje → više se ne oduzima dvaput
    i.apross_broj = 777
    db.commit()
    assert N.provjera_dijela(db, 29087, None, "Disk pločice", 1, n2.id)["izdano_ceka"] == 0
    # skladištar isto, jednim klikom
    r2 = N.dodaj(n2.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, kolicina=1, sa_skladista=1, uzmi=True),
                 korisnik=skl, db=db)
    assert r2["status"] == "izdano" and db.query(Izdatnica).count() == 2


def test_uzmi_dio_a_ostatak_naruci_trazi_sliku(monkeypatch):
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {29087: [("Glavno", 5.0)]})
    _skl_s_nalozima(db, skl)
    with pytest.raises(HTTPException) as e:      # 1 kom se naručuje → skupi dio traži sliku
        N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, kolicina=6, sa_skladista=5, uzmi=True),
                korisnik=skl, db=db)
    assert e.value.status_code == 400 and "sliku" in e.value.detail and db.query(Izdatnica).count() == 0
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, kolicina=6, sa_skladista=5, uzmi=True,
                                  fotografije=["/uploads/a.jpg"]), korisnik=skl, db=db)
    assert sorted((x["status"], x["kolicina"]) for x in r["redovi"]) == [("izdano", 5.0), ("trazeno", 1.0)]
    assert db.query(Izdatnica).one().kolicina == 5


def test_uzmi_sa_skladista_granice(monkeypatch):
    db = _db()
    meh, vod, skl, n1, n2 = _scena(db)
    _stanje(monkeypatch, {111: [("Glavno", 1.0)]})
    # mehaničar: „uzmi" se ne uvažava — dio ide samo na popis za naručiti, izdatnice nema
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111, kolicina=1, sa_skladista=1, uzmi=True),
                korisnik=meh, db=db)
    assert [x["status"] for x in r["redovi"]] == ["trazeno"] and db.query(Izdatnica).count() == 0
    N.obrisi(r["id"], korisnik=vod, db=db)
    # skladištar bez modula „/nalozi" i dalje ne može pisati u nalog
    with pytest.raises(HTTPException) as e:
        N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111, kolicina=1, sa_skladista=1, uzmi=True),
                korisnik=skl, db=db)
    assert e.value.status_code == 403
    # više nego što je slobodno → 409, ništa se ne upisuje
    with pytest.raises(HTTPException) as e:
        N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111, kolicina=2, sa_skladista=2, uzmi=True),
                korisnik=vod, db=db)
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:      # „uzmi" bez količine sa skladišta
        N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111, kolicina=1, uzmi=True), korisnik=vod, db=db)
    assert e.value.status_code == 409
    # zatvoreni nalog: ne razdužuje se
    n2.status = StatusNaloga.zatvoren
    db.commit()
    with pytest.raises(HTTPException) as e:
        N.dodaj(n2.id, NarudzbaIn(naziv="Osigurač igle", sifra=111, kolicina=1, sa_skladista=1, uzmi=True),
                korisnik=vod, db=db)
    assert e.value.status_code == 409 and "zatvoren" in e.value.detail
    assert db.query(Izdatnica).count() == 0 and db.query(NarudzbaDio).count() == 0


def test_dio_s_naloga_se_veze_na_posao_tog_naloga(monkeypatch):
    from app.models import Operacija, Zadatak
    db = _db()
    meh, vod, skl, n1, n2 = _scena(db)
    _stanje(monkeypatch, {})
    _skl_s_nalozima(db, skl)
    o1 = Operacija(nalog_id=n1.id, kategorija="KOČNICE")
    o2 = Operacija(nalog_id=n2.id, kategorija="KOČNICE")
    db.add_all([o1, o2])
    db.flush()
    z1 = Zadatak(operacija_id=o1.id, opis="zamjena pločica")
    z2 = Zadatak(operacija_id=o2.id, opis="zamjena pločica")
    db.add_all([z1, z2])
    db.commit()
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111, zadatak_id=z1.id), korisnik=skl, db=db)
    assert r["status"] == "trazeno" and r["zadatak_id"] == z1.id and "zamjena pločica" in r["zadatak_opis"]
    # posao s drugog naloga se ne veže; mehaničaru se veza ne uvažava (njegov unos ostaje kakav je bio)
    assert N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111, zadatak_id=z2.id),
                   korisnik=skl, db=db)["zadatak_id"] is None
    assert N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111, zadatak_id=z1.id),
                   korisnik=meh, db=db)["zadatak_id"] is None


def test_prijedlozi_na_nalogu_nose_stanje(monkeypatch):
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {29087: [("Glavno", 3.0)], 111: [("Glavno", -1.0)]})
    lista = N._sa_stanjem(db, [
        {"naziv": "Disk pločice", "sifra": 29087, "kataloski": None, "kolicina": 2, "cijena": None},
        {"naziv": "Osigurač igle", "sifra": 111, "kataloski": None, "kolicina": 1, "cijena": None},
        {"naziv": "Nepoznati dio", "sifra": None, "kataloski": "ZZ-1", "kolicina": 1, "cijena": None}], n1.id)
    ima, nema, nepoznat = [x["st"] for x in lista]
    assert ima["slobodno"] == 3 and ima["sa_skladista"] == 2 and ima["naruciti"] == 0 and ima["vec"] is False
    assert lista[0]["cijena"] == 120.0 and ima["slika_obavezna"] is True
    assert nema["slobodno"] == 0 and nema["sa_skladista"] == 0 and nema["naruciti"] == 1   # minus u Aprossu = nema
    assert nepoznat["sa_skladista"] == 0 and nepoznat["naruciti"] == 1 and nepoznat["slika_obavezna"] is True
    # već upisan za naručiti na ovom nalogu → oznaka „već na nalogu"
    N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111), korisnik=vod, db=db)
    assert N._sa_stanjem(db, [{"naziv": "Osigurač igle", "sifra": 111, "kataloski": None, "kolicina": 1}],
                         n1.id)[0]["st"]["vec"] is True
