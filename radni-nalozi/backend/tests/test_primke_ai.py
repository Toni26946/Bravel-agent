"""Automatika primki, etapa A (14.12.2026.): pravila po dobavljaču + spremanje AI prijedloga i mjerenje točnosti."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.dobavljac_pravila import primijeni, upute_za_prompt  # noqa: E402


def test_pravila_ispravan_broj_ostaje():
    assert primijeni("34877-06-900", "CIAK TRUCK D.O.O.") == ("34877-06-900", [])
    assert primijeni("R26-063715/1/1", "FORCH d.o.o.") == ("R26-063715/1/1", [])
    assert primijeni("6582-03-261", "FRENUM d.o.o.-poslovnica Vrbovec") == ("6582-03-261", [])
    assert primijeni("3655-19-900", "C.I.A.K. AUTO d.o.o.") == ("3655-19-900", [])


def test_forch_i_frenum_dopuna_nastavka():
    b, u = primijeni("R26-063715", "FORCH d.o.o.")
    assert b == "R26-063715/1/1" and u[0]["kod"] == "broj_dopunjen" and u[0]["staro"] == "R26-063715"
    b, u = primijeni("2867", "FRENUM d.o.o.", None)
    assert b == "2867-01-261" and u[0]["kod"] == "broj_dopunjen"


def test_ciak_broj_racuna_samo_upozorenje():
    # broj računa umjesto otpremnice: ne pogađamo, samo upozorimo (kod + primjer, ekran prevodi)
    b, u = primijeni("83320-07045762-26", "CIAK TRUCK D.O.O.")
    assert b == "83320-07045762-26" and u == [{"kod": "broj_oblik", "broj": "83320-07045762-26", "primjer": "34877-06-900"}]


def test_nepoznat_dobavljac_bez_pravila():
    assert primijeni("ABC 123", "NEPOZNATI d.o.o.") == ("ABC 123", [])
    assert primijeni(None, "CIAK TRUCK") == (None, [])
    # pravilo se nalazi i po pročitanom nazivu (kad Apross partner nije pronađen)
    assert primijeni("R26-1", None, "Förch d.o.o.")[1][0]["kod"] == "broj_oblik"


def test_prompt_sadrzi_primjere():
    t = upute_za_prompt()
    assert "34877-06-900" in t and "R26-063715/1/1" in t and "2867-01-261" in t


def test_razlike_i_tocnost():
    from datetime import date
    from app.models import Primka
    from app.primke_ai import razlike, tocnost, sigurni_prijedlog
    prijedlog = {"dobavljac_sifra": 1050, "broj_otpremnice": "34877-06-900", "datum": "2026-12-01",
                 "stavke": [{"artikl": "KABEL (4494290800-WAB)", "kolicina": 2, "jedinica": "kom", "cijena": 10.0},
                            {"artikl": "SENZOR", "kolicina": 1, "jedinica": "kom", "cijena": 5}]}
    tocna = Primka(dobavljac_sifra=1050, broj_otpremnice="34877 06 900", datum=date(2026, 12, 1), kreirao_id=1,
                   ai_prijedlog=prijedlog,
                   stavke=[{"artikl": "Kabel (4494290800-WAB)", "kolicina": 2.0, "jedinica": "KOM", "cijena": 10},
                           {"artikl": "SENZOR", "kolicina": 1, "jedinica": "kom", "cijena": 5.0}])
    r = razlike(prijedlog, tocna)
    assert r["cijela_bez_ispravka"] and r["zaglavlje"] == [] and r["stavke"] == []
    ispravljena = Primka(dobavljac_sifra=1050, broj_otpremnice="34877-06-900", datum=date(2026, 12, 2), kreirao_id=1,
                         ai_prijedlog=prijedlog,
                         stavke=[{"artikl": "KABEL (4484290800)", "kolicina": 2, "jedinica": "kom", "cijena": 7.5}])
    r2 = razlike(prijedlog, ispravljena)
    assert not r2["cijela_bez_ispravka"] and r2["zaglavlje"] == ["datum"]
    assert r2["stavke"] == [{"idx": 0, "polja": ["artikl", "cijena"]}] and r2["maknuto"] == 1
    t = tocnost([tocna, ispravljena, Primka(kreirao_id=1, stavke=[])])
    assert t["primki_s_prijedlogom"] == 2 and t["cijela_bez_ispravka"] == 1
    assert t["ispravljeno_zaglavlje"] == {"datum": 1} and t["ispravljeno_stavke"] == {"artikl": 1, "cijena": 1}
    assert razlike(None, tocna) is None
    assert sigurni_prijedlog("nije dict") is None and sigurni_prijedlog({"a": 1}) == {"a": 1}


def test_kreiraj_sprema_prijedlog_a_azuriraj_vodi_dnevnik():
    import os
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base
    from app.models import Korisnik, Uloga
    from app.routers.primke import ai_tocnost, azuriraj, kreiraj
    from app.schemas import PrimkaCreate, PrimkaUpdate
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    k = Korisnik(ime="Akshay", korisnicko_ime="ak", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k); db.commit()
    prijedlog = {"dobavljac_sifra": None, "broj_otpremnice": "R26-063715", "datum": "2026-12-01",
                 "stavke": [{"artikl": "NASADNI KLJUČ", "kolicina": 1, "jedinica": "kom", "cijena": 23.63}]}
    p = kreiraj(PrimkaCreate(dobavljac="FORCH", broj_otpremnice="R26-063715/1/1", datum="2026-12-01",
                             stavke=[{"artikl": "NASADNI KLJUČ", "kolicina": 1, "cijena": 12.76}],
                             ai_prijedlog=prijedlog), korisnik=k, db=db)
    assert p.ai_prijedlog == prijedlog and not p.izmjene
    bez = kreiraj(PrimkaCreate(dobavljac="X", broj_otpremnice="1-1", stavke=[{"artikl": "Y", "kolicina": 1}]), korisnik=k, db=db)
    assert bez.ai_prijedlog is None
    azuriraj(p.id, PrimkaUpdate(napomena="provjereno"), korisnik=k, db=db)
    azuriraj(p.id, PrimkaUpdate(napomena="provjereno"), korisnik=k, db=db)   # ista vrijednost — nije izmjena
    db.refresh(p)
    assert len(p.izmjene) == 1 and p.izmjene[0]["tko"] == "Akshay" and p.izmjene[0]["polja"] == ["napomena"]
    t = ai_tocnost(_=k, db=db)
    assert t["primki_s_prijedlogom"] == 1 and t["cijela_bez_ispravka"] == 0
    assert t["ispravljeno_zaglavlje"] == {"broj_otpremnice": 1} and t["ispravljeno_stavke"] == {"cijena": 1}


def test_zbroj_stavki_vs_ukupno():
    from app.primke_ai import provjeri_zbroj
    st = [{"kolicina": 2, "cijena": 10.0}, {"kolicina": 1, "cijena": 5.5}]
    assert provjeri_zbroj(st, 25.5, None) is None                 # bez PDV
    assert provjeri_zbroj(st, None, 31.88) is None                # s PDV 25 %
    assert provjeri_zbroj(st, 25.51, None) is None                # zaokruživanje
    z = provjeri_zbroj(st, 40.0, 50.0)                            # cijene prije popusta
    assert z == {"kod": "zbroj", "zbroj": 25.5, "ukupno": 40.0}
    assert provjeri_zbroj(st, None, None) is None                 # nema ukupnog iznosa
    assert provjeri_zbroj([{"kolicina": 1, "cijena": None}], 10, None) is None   # fali cijena
    assert provjeri_zbroj([], 10, None) is None


def test_procitano_dodaje_upozorenje_zbroja(monkeypatch):
    from app.routers import primke as r
    monkeypatch.setattr(r, "_uskladi_dobavljaca", lambda *a, **k: ("FORCH d.o.o.", 7))
    podaci = {"dobavljac": "Forch", "broj_otpremnice": "R26-063715/1/1", "datum": "01.12.2026.",
              "ukupno_bez_pdv": 100.0, "ukupno_s_pdv": 125.0, "stranica_ukupno": 1, "stranica_procitano": 1,
              "stavke": [{"artikl": "A", "kolicina": 2, "jedinica": "kom", "cijena": 40.0}]}
    o = r._procitano(podaci)
    assert o.ukupno_bez_pdv == 100.0 and o.upozorenja[0]["kod"] == "zbroj"
    podaci["stavke"][0]["cijena"] = 50.0
    assert r._procitano(podaci).upozorenja == []


def test_slicni_artikl_zamijenjene_znamenke():
    from app.routers.integracije import slicni_artikl, _kat_indeks, _kat_slicni
    assert _kat_slicni("4494290800", "4494290900") is True    # 8 ↔ 9
    mapa = {1: {"sifra": 1, "naziv": "KABEL", "kataloskiBroj": "44942908WAB"},
            2: {"sifra": 2, "naziv": "FILTER", "kataloskiBroj": "1234567"}}
    idx = _kat_indeks(mapa)
    s = slicni_artikl("Kabel (44942909WAB)", idx)          # 8 → 9
    assert s and s["artikl"]["sifra"] == 1
    assert slicni_artikl("Kabel (44942908WAB)", idx) is None  # točan nije „sličan"
    assert slicni_artikl("Nešto (44942901WAB)", idx) is None   # 8 → 1 nije zamjenjivo
    assert _kat_slicni("12345D7", "1234507") and _kat_slicni("1357", "1735") is False


# --- Etapa C: prijedlog GB ----------------------------------------------------
def _db_gb():
    import os
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base
    from app.models import Korisnik, Nalog, Operacija, RegistarVozila, StatusNaloga, Uloga, Vozilo, Zadatak
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    for gb, reg in (("174", "ZG1234AB"), ("201", "VT 555 CD"), ("438", None)):
        db.add(RegistarVozila(gb=gb, registracija=reg))
    k = Korisnik(ime="V", korisnicko_ime="v", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(k); db.flush()
    voz = Vozilo(gb="438", marka="MAN"); db.add(voz); db.flush()
    n = Nalog(broj="RN-1", vozilo_id=voz.id, naslov="Zamjena", kreirao_id=k.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="mehanika"); db.add(op); db.flush()
    db.add(Zadatak(operacija_id=op.id, opis="Zamjena diska kocnice 13.0460-2796.2", razlog_prekida="dijelovi"))
    db.commit()
    return db


def test_gb_iz_teksta_i_registracije():
    from app.gb_prijedlog import gb_iz_teksta, indeks_vozila
    db = _db_gb()
    po_gb, po_reg = indeks_vozila(db)
    assert gb_iz_teksta("Komisija: GB 174", po_gb, po_reg) == ("174", {"kod": "otpremnica_gb"})
    assert gb_iz_teksta("za kamion ZG-1234-AB", po_gb, po_reg) == ("174", {"kod": "otpremnica_reg"})
    assert gb_iz_teksta("vozilo vt 555 cd", po_gb, po_reg)[0] == "201"
    assert gb_iz_teksta("GB 999", po_gb, po_reg) is None            # ne postoji u popisu
    assert gb_iz_teksta("ZG 9999 XX", po_gb, po_reg) is None         # nepoznata registracija
    assert gb_iz_teksta("GB 174 i GB 201", po_gb, po_reg) is None    # dvosmisleno — ne pogađaj
    assert gb_iz_teksta(None, po_gb, po_reg) is None


def test_gb_iz_naloga_koji_ceka_dijelove():
    from app.gb_prijedlog import nalozi_koji_cekaju, gb_iz_naloga, prijedlozi_gb
    db = _db_gb()
    cekaju = nalozi_koji_cekaju(db)
    assert [c["gb"] for c in cekaju] == ["438"]
    g, r = gb_iz_naloga("Disk pločice (13.0460-2796.2)", cekaju)
    assert g == "438" and r["kod"] == "nalog_kat" and r["nalog"] == "RN-1"
    assert gb_iz_naloga("Žarulja H7 (64210)", cekaju) is None
    out = prijedlozi_gb(db, [{"artikl": "Disk pločice (13.0460-2796.2)"}, {"artikl": "Žarulja", "vozilo": "GB 201"}, {"artikl": "Ulje"}])
    assert [(o["idx"], o["gb"], o["izvor"]) for o in out] == [(0, "438", "nalog"), (1, "201", "otpremnica")]
