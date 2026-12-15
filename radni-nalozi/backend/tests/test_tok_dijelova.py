"""Tok dijelova (Toni 15.12.2026.): pri unosu dijela u nalog PRVO se gleda skladište (po
kataloškom broju); što postoji čeka izdavanje, na popis za narudžbu ide samo ono čega nema.
Dio skuplji od 50 € mora imati sliku (potrošni materijal ne). Skladištar izdaje jednim klikom.
Mehaničarski unos se ne mijenja. Uz narudžbu ide broj šasije vozila."""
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


def test_mehanicar_ima_isti_unos_i_isto_pravilo_slike(monkeypatch):
    """Toni 15.12.2026.: dio u nalog unosi mehaničar ILI skladištar — isti unos, isto pravilo slike."""
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {29087: [("Glavno", 5.0)]})
    # skupi dio bez slike → ne prolazi ni mehaničaru
    with pytest.raises(HTTPException) as e:
        N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, kolicina=2), korisnik=meh, db=db)
    assert e.value.status_code == 400 and "sliku" in e.value.detail
    # sa slikom: što ima na stanju ide na izdavanje, ostalo na popis za narudžbu
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, kolicina=6, sa_skladista=5,
                                  fotografije=["/uploads/a.jpg"]), korisnik=meh, db=db)
    assert sorted((x["status"], x["kolicina"]) for x in r["redovi"]) == [("trazeno", 1.0), ("za_izdati", 5.0)]
    # mehaničar vidi stanje i pravilo slike, ali NE nabavnu cijenu
    info = N.stanje_dijela(sifra=29087, kataloski=None, naziv="Disk pločice", nalog_id=n1.id, kolicina=1,
                           gb=None, korisnik=meh, db=db)
    assert info["slika_obavezna"] is True and info["cijena"] is None and info["stanje"] == 5
    ured = N.stanje_dijela(sifra=29087, kataloski=None, naziv="Disk pločice", nalog_id=n1.id, kolicina=1,
                           gb=None, korisnik=skl, db=db)
    assert ured["cijena"] == 120.0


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
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, kolicina=5, sa_skladista=3,
                                  fotografije=["/uploads/a.jpg"]), korisnik=vod, db=db)
    st = sorted((x["status"], x["kolicina"]) for x in r["redovi"])
    assert st == [("trazeno", 2.0), ("za_izdati", 3.0)]     # na popis za narudžbu ide samo razlika
    # ono što čeka izdavanje je REZERVIRANO: drugi nalog više nema slobodnog
    drugo = N.provjera_dijela(db, 29087, None, "Disk pločice", 1, n2.id)
    assert drugo["slobodno"] == 0 and drugo["sa_skladista"] == 0 and drugo["naruciti"] == 1
    assert [x["nalog_broj"] for x in drugo["rezervirano"]] == ["RN-1"]
    with pytest.raises(HTTPException) as e:
        N.dodaj(n2.id, NarudzbaIn(naziv="Disk pločice", sifra=29087, sa_skladista=1,
                                  fotografije=["/uploads/a.jpg"]), korisnik=vod, db=db)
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
    r = N.dodaj(n1.id, NarudzbaIn(kataloski="29087 x", kolicina=1, sa_skladista=1, fotografije=["/uploads/a.jpg"]),
                korisnik=vod, db=db)
    assert r["status"] == "za_izdati" and r["sifra"] == 29087 and len(r["redovi"]) == 1
    assert r["naziv"] == "DISK PLOČICE WVA 29087"     # upisan samo kataloški → naziv iz šifrarnika
    # nepoznat kataloški → nema ga na stanju, sve ide na popis za narudžbu
    nema = N.provjera_dijela(db, None, "NEMA-1", "Nešto", 2, n1.id)
    assert nema["sifra"] is None and nema["sa_skladista"] == 0 and nema["naruciti"] == 2


# --- izdavanje jednim klikom ---------------------------------------------------
def test_skladistar_izdaje_jednim_klikom_i_ponistavanje(monkeypatch):
    db = _db()
    meh, vod, skl, n1, _ = _scena(db)
    _stanje(monkeypatch, {29087: [("Glavno", 4.0)]})
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Disk pločice", kataloski="29087", sifra=29087, kolicina=2, sa_skladista=2,
                                  fotografije=["/uploads/a.jpg"]), korisnik=vod, db=db)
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
    r = N.dodaj(n1.id, NarudzbaIn(naziv="Osigurač igle", sifra=111, kolicina=4, sa_skladista=4), korisnik=vod, db=db)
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
               "Dio nije vezan na radni nalog."):
        assert prevedi(hr, "en") != hr
