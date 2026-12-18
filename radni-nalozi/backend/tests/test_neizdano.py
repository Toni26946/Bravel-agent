"""„Ušlo, nije izašlo" (09.12.2026.): stavke primki koje nisu izdane na nalog, dani, iznos;
stanje iz Aprossa (najnovije primke zadržavaju stanje); tjedni WhatsApp samo kad je upaljen."""
import os
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import neizdano as NZ
from app.database import Base
from app.models import Izdatnica, Korisnik, Nalog, Postavka, Primka, Uloga, Vozilo
from app.routers import primke as P

DANAS = date(2026, 12, 9)


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    k = Korisnik(ime="Konathukatiil Akshay", korisnicko_ime="akshay", lozinka_hash="x",
                 uloga=Uloga.skladistar, jezik="en")
    db.add(k)
    db.commit()
    return db, k


def _primka(db, k, d, stavke, apross=None, broj="OT-1"):
    p = Primka(dobavljac="CIAK", broj_otpremnice=broj, datum=d, stavke=stavke, apross_broj=apross, kreirao_id=k.id)
    db.add(p)
    db.commit()
    return p


def _st(artikl, kol, cij, sifra=None, razd=None, za=None):
    return {"artikl": artikl, "kolicina": kol, "jedinica": "kom", "cijena": cij, "sifra": sifra,
            "razduzenja": razd or [], "za": za or []}


def test_bez_aprossa_razduzeno_i_rucne_izdatnice():
    db, k = _db()
    v = Vozilo(gb="438")
    db.add(v)
    db.commit()
    n = Nalog(broj="RN-1", vozilo_id=v.id, naslov="x", kreirao_id=k.id)
    db.add(n)
    db.commit()
    _primka(db, k, date(2026, 11, 20), [
        _st("Filter", 2, 10.0, sifra=100, razd=[{"gb": "438", "kolicina": 1}]),   # 1 ostaje
        _st("Pločice", 4, 25.0, sifra=200),                                        # 3 ručno izdano → 1
        _st("Vijak", 1, 1.0, razd=[{"gb": "438", "kolicina": 1}]),                 # sve izdano
    ])
    _primka(db, k, date(2026, 12, 8), [_st("Pločice", 2, 25.0, sifra=200, za=[{"gb": "62", "kolicina": 2}])], broj="OT-2")
    _primka(db, k, date(2026, 11, 1), [_st("Povrat", -1, 5.0)], broj="STORNO 1")   # storno se ne broji
    db.add(Izdatnica(nalog_id=n.id, vozilo_gb="438", artikl_sifra=200, artikl_naziv="Pločice", kolicina=3, kreirao_id=k.id))
    db.commit()

    rez = NZ.neizdani_dijelovi(db, DANAS, stanje=None)
    assert rez["apross"] is False
    r = {(x["artikl"], x["broj_otpremnice"]): x for x in rez["redovi"]}
    assert set(r) == {("Filter", "OT-1"), ("Pločice", "OT-1"), ("Pločice", "OT-2")}
    assert r[("Filter", "OT-1")]["neizdano"] == 1 and r[("Filter", "OT-1")]["iznos"] == 10.0
    assert r[("Pločice", "OT-1")]["neizdano"] == 1 and r[("Pločice", "OT-1")]["dani"] == 19
    assert r[("Pločice", "OT-2")]["neizdano"] == 2 and r[("Pločice", "OT-2")]["za_gb"] == ["62"]
    assert rez["redovi"][0]["dani"] >= rez["redovi"][-1]["dani"]            # najstarije prvo
    assert NZ.sazetak(rez["redovi"], 7) == (2, 35.0)


def test_apross_stanje_ostaje_na_najnovijim_primkama():
    db, k = _db()
    _primka(db, k, date(2026, 11, 1), [_st("Ulje", 5, 4.0, sifra=300)], apross=1)
    _primka(db, k, date(2026, 12, 1), [_st("Ulje", 5, 4.0, sifra=300)], apross=2, broj="OT-2")
    _primka(db, k, date(2026, 12, 1), [_st("Brtva", 2, 3.0, sifra=400)], apross=3, broj="OT-3")
    rez = NZ.neizdani_dijelovi(db, DANAS, stanje={300: 7.0})               # brtve nema na stanju
    r = {x["broj_otpremnice"]: x for x in rez["redovi"]}
    assert set(r) == {"OT-1", "OT-2"}
    assert r["OT-2"]["neizdano"] == 5 and r["OT-1"]["neizdano"] == 2         # starija roba izlazi prva
    assert r["OT-1"]["izvor"] == "apross"


def test_ruta_filter_po_danima():
    db, k = _db()
    _primka(db, k, date.today(), [_st("A", 1, 2.0)])
    _primka(db, k, date(2020, 1, 1), [_st("B", 2, 3.0)], broj="OT-2")
    sve = P.neizdano(dani=0, _=k, db=db)
    stari = P.neizdano(dani=30, _=k, db=db)
    assert sve["stavki"] == 2
    assert stari["stavki"] == 1 and stari["iznos"] == 6.0 and stari["redovi"][0]["artikl"] == "B"


def test_tjedni_podsjetnik_samo_kad_je_upaljen(monkeypatch):
    db, k = _db()
    _primka(db, k, date(2026, 11, 1), [_st("A", 3, 10.0)])
    toni = Korisnik(ime="Toni", korisnicko_ime="toni", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(toni)
    db.commit()
    poslano = []
    monkeypatch.setattr(NZ, "posalji_wa", lambda kor, poruka: poslano.append((kor.korisnicko_ime, poruka)) or {"poslano": True})
    pon = datetime(2026, 12, 14, 7, 30)

    assert NZ._tik(db, pon) == [] and poslano == []                       # ugašeno
    db.add(Postavka(kljuc=NZ.K_NACIN, vrijednost="test"))
    db.commit()
    assert NZ._tik(db, datetime(2026, 12, 15, 9, 0)) == []                # utorak — ne
    assert NZ._tik(db, datetime(2026, 12, 14, 6, 0)) == []                # prerano
    assert NZ._tik(db, pon) == ["Toni: poslano"]                          # test → samo probni primatelj
    assert NZ._tik(db, pon) == []                                         # jednom tjedno
    assert poslano[0][0] == "toni"

    db.get(Postavka, NZ.K_NACIN).vrijednost = "on"
    db.commit()
    assert NZ._tik(db, datetime(2026, 12, 21, 8, 0)) == ["Konathukatiil Akshay: poslano"]
    poruka = poslano[-1][1]
    assert poruka.startswith("1 parts received but not issued for more than 7 days (30,00 EUR), please check: ")
    assert poruka.endswith("/skladiste/neizdano")


def test_broj_iz_imenika_slicno_ime(monkeypatch):
    db, k = _db()
    from app import imenik
    monkeypatch.setattr(imenik, "dohvati", lambda osvjezi=False: {"zapisi": [
        {"ime": "KONATHUKATTIL SANTHOSH AKSHAY", "broj": "+385991234122"},
        {"ime": "NALINAKSHAN SHIBINRAJ", "broj": "+385991234925"},
    ]})
    assert NZ.broj_korisnika(k) == "+385991234122"
    k2 = Korisnik(ime="Netko Drugi", korisnicko_ime="nd", lozinka_hash="x", uloga=Uloga.skladistar)
    assert NZ.broj_korisnika(k2) is None


def test_red_nosi_oznaku_izuzete_primke():
    """Primke osobe čije se primke ne uzimaju u obzir (cijene.BEZ_PRIMKI_KORISNIKA) nose
    `izuzeta` — popis ih po zadanom skriva, uz kvačicu da se prikažu (Toni 17.12.2026.)."""
    db, k = _db()
    laura = Korisnik(ime="Kraljiček Laura", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(laura)
    db.commit()
    _primka(db, k, date(2026, 12, 1), [_st("Filter", 1, 10.0)], broj="OT-A")
    _primka(db, laura, date(2026, 12, 1), [_st("Remen", 1, 20.0)], broj="OT-L")
    r = {x["broj_otpremnice"]: x for x in NZ.neizdani_dijelovi(db, DANAS, stanje=None)["redovi"]}
    assert r["OT-A"]["izuzeta"] is False and r["OT-A"]["upisao"] == "Konathukatiil Akshay"
    assert r["OT-L"]["izuzeta"] is True and r["OT-L"]["upisao"] == "Kraljiček Laura"


def test_osnovno_sredstvo_se_ne_broji_ali_ostaje_u_racunu():
    """Stavka označena kao osnovno sredstvo (Toni 17.12.2026.): nema je na popisu ni u zbroju,
    vraća se uz `s_os`; stanje iz Aprossa i dalje „troši" pa druge primke ne dobiju njezin komad."""
    db, k = _db()
    stara = _primka(db, k, date(2026, 11, 1), [_st("Dizalica", 1, 76.0, sifra=500)], apross=11, broj="OT-STARA")
    _primka(db, k, date(2026, 12, 1), [_st("Dizalica", 1, 76.0, sifra=500), _st("Filter", 2, 10.0, sifra=600)],
            apross=12, broj="OT-NOVA")
    stanje = {500: 1.0, 600: 2.0}                       # u Aprossu je još 1 dizalica (ona novija)
    prije = {(x["broj_otpremnice"], x["artikl"]) for x in NZ.neizdani_dijelovi(db, DANAS, stanje=stanje)["redovi"]}
    assert prije == {("OT-NOVA", "Dizalica"), ("OT-NOVA", "Filter")}

    p = P.uredi_stavku(db.query(Primka).filter_by(broj_otpremnice="OT-NOVA").one().id, 0, {"os": True}, _=k, db=db)
    assert p.stavke[0]["os"] is True and not p.stavke[1].get("os")
    rez = NZ.neizdani_dijelovi(db, DANAS, stanje=stanje)["redovi"]
    assert [(x["broj_otpremnice"], x["artikl"]) for x in rez] == [("OT-NOVA", "Filter")]      # stara NE iskače
    assert NZ.sazetak(rez, 7) == (1, 20.0)
    sve = NZ.neizdani_dijelovi(db, DANAS, stanje=stanje, s_os=True)["redovi"]
    assert {(x["artikl"], x["os"]) for x in sve} == {("Dizalica", True), ("Filter", False)}

    ruta = P.neizdano(dani=0, _=k, db=db)               # bez Aprossa (nije podešen) → račun iz RN-a
    assert [x["artikl"] for x in ruta["os_redovi"]] == ["Dizalica"] and ruta["os_redovi"][0]["primka_id"] == p.id
    assert all(not x["os"] for x in ruta["redovi"]) and ruta["stavki"] == len(ruta["redovi"])

    P.uredi_stavku(p.id, 0, {"os": False}, _=k, db=db)  # oznaka se može vratiti
    assert ("OT-NOVA", "Dizalica") in {(x["broj_otpremnice"], x["artikl"])
                                        for x in NZ.neizdani_dijelovi(db, DANAS, stanje=stanje)["redovi"]}
    assert stara.stavke[0].get("os") in (None, False)


def test_osnovno_sredstvo_po_gb():
    """Toni 18.12.2026.: osnovno sredstvo dobiva GB i ostaje na popisu „Za osnovno sredstvo" (po GB-u);
    nepoznat GB se odbija, poništavanje briše i GB, GB bez oznake se ne sprema."""
    from fastapi import HTTPException
    db, k = _db()
    db.add(Vozilo(gb="174"))
    db.commit()
    p = _primka(db, k, date(2026, 12, 1), [_st("Set spojke", 1, 368.0, sifra=700), _st("Ulje", 1, 50.0, sifra=701)])
    P.uredi_stavku(p.id, 0, {"os": True, "os_gb": " 174 "}, _=k, db=db)
    P.uredi_stavku(p.id, 1, {"os": True}, _=k, db=db)                      # stara oznaka bez GB-a i dalje radi
    os_r = {x["artikl"]: x for x in P.neizdano(dani=0, _=k, db=db)["os_redovi"]}
    assert os_r["Set spojke"]["os_gb"] == "174" and os_r["Ulje"]["os_gb"] is None
    assert P.neizdano(dani=0, _=k, db=db)["redovi"] == []
    try:
        P.uredi_stavku(p.id, 1, {"os_gb": "99999"}, _=k, db=db)
        raise AssertionError("nepoznat GB mora biti odbijen")
    except HTTPException as e:
        assert e.status_code == 400
    P.uredi_stavku(p.id, 1, {"os_gb": "174"}, _=k, db=db)                  # naknadno „Dodaj GB"
    assert {x["os_gb"] for x in P.neizdano(dani=0, _=k, db=db)["os_redovi"]} == {"174"}
    p = P.uredi_stavku(p.id, 0, {"os": False}, _=k, db=db)                 # Poništi → natrag na popis, bez GB-a
    assert not p.stavke[0].get("os") and p.stavke[0].get("os_gb") is None
    r = {x["artikl"]: x for x in P.neizdano(dani=0, _=k, db=db)["redovi"]}
    assert list(r) == ["Set spojke"] and r["Set spojke"]["os_gb"] is None
    p = P.uredi_stavku(p.id, 0, {"os_gb": "174"}, _=k, db=db)             # GB bez oznake se ne sprema
    assert p.stavke[0].get("os_gb") is None


def test_osnovno_sredstvo_se_ne_nudi_na_nalogu():
    from app import izdatnice_auto as IA
    db, k = _db()
    v = Vozilo(gb="174")
    db.add(v)
    db.commit()
    n = Nalog(broj="RN-OS", vozilo_id=v.id, naslov="x", kreirao_id=k.id)
    db.add(n)
    db.commit()
    p = _primka(db, k, date(2026, 12, 1), [
        _st("Kompresor", 1, 1280.0, za=[{"gb": "174", "kolicina": 1}]),
        _st("Filter ulja", 6, 53.0, za=[{"skladiste": True, "kolicina": 6}]),
        _st("Dizalica 20 t", 1, 612.0, za=[{"skladiste": True, "kolicina": 1}]),
    ])
    assert [x["artikl"] for x in IA.predvideni_dijelovi(db, n)] == ["Kompresor"]
    assert {x["artikl"] for x in IA.skladisni_dijelovi(db)} == {"Filter ulja", "Dizalica 20 t"}
    P.uredi_stavku(p.id, 0, {"os": True}, _=k, db=db)
    P.uredi_stavku(p.id, 2, {"os": True}, _=k, db=db)
    assert IA.predvideni_dijelovi(db, n) == []
    assert {x["artikl"] for x in IA.skladisni_dijelovi(db)} == {"Filter ulja"}


def test_skupno_razduzivanje_zasebnih_primki():
    """Toni 18.12.2026.: isti GB uz više stavki odjednom, pa „Potvrdi sve" → izdatnice BEZ naloga
    (ništa u Apross samo); samo primke koje se vode zasebno; „Poništi sve" vraća neposlane."""
    from fastapi import HTTPException
    db, k = _db()
    laura = Korisnik(ime="Kraljiček Laura", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add_all([laura, Vozilo(gb="452"), Vozilo(gb="1108")])
    db.commit()
    p = _primka(db, laura, date(2026, 12, 1), [_st("Filter zraka", 1, 3.5, sifra=1), _st("Disk ploča", 2, 13.8, sifra=2),
                                               _st("Termostat", 1, 27.0, sifra=3)], broj="FR-1")
    a = _primka(db, k, date(2026, 12, 1), [_st("Remen", 1, 20.0, sifra=4)], broj="OT-A")
    st = lambda pr, i, **kw: {"primka_id": pr.id, "idx": i, **kw}  # noqa: E731

    assert P.gb_skupno({"gb": " 452 ", "stavke": [st(p, 0), st(p, 1)]}, _=k, db=db) == {"postavljeno": 2, "gb": "452"}
    red = {x["artikl"]: x for x in P.neizdano(dani=0, _=k, db=db)["redovi"]}
    assert red["Filter zraka"]["za_gb"] == ["452"] and red["Disk ploča"]["za_gb"] == ["452"] and red["Termostat"]["za_gb"] == []
    for lose in ({"gb": "99999", "stavke": [st(p, 2)]}, {"gb": "452", "stavke": []}):
        try:
            P.gb_skupno(lose, _=k, db=db)
            raise AssertionError("mora biti odbijeno")
        except HTTPException as e:
            assert e.status_code == 400
    P.gb_skupno({"gb": "1108", "stavke": [st(p, 1)]}, _=k, db=db)            # ispravak jedne stavke
    P.gb_skupno({"gb": "452", "stavke": [st(p, 2)]}, _=k, db=db)
    P.gb_skupno({"gb": "", "stavke": [st(p, 2)]}, _=k, db=db)                # prazan GB briše upis
    red = {x["artikl"]: x for x in P.neizdano(dani=0, _=k, db=db)["redovi"]}
    assert red["Disk ploča"]["za_gb"] == ["1108"] and red["Termostat"]["za_gb"] == []

    rez = P.razduzi_skupno({"stavke": [st(p, 0, gb="452", kolicina=1), st(p, 1, gb="1108", kolicina=2),
                                       st(a, 0, gb="452", kolicina=1),       # obična primka → ne ovdje
                                       st(p, 2, gb="", kolicina=1),          # bez GB-a
                                       st(p, 2, gb="452", kolicina=5)]},     # više nego što je zaprimljeno
                           korisnik=k, db=db)
    assert [(x["artikl"], x["gb"], x["iznos"]) for x in rez["razduzeno"]] == [("Filter zraka", "452", 3.5), ("Disk ploča", "1108", 27.6)]
    assert [g["kod"] for g in rez["greske"]] == ["nije_zasebna", "gb", "kolicina"]
    izd = db.query(Izdatnica).order_by(Izdatnica.id).all()
    assert len(izd) == 2 and all(i.nalog_id is None and i.apross_broj is None and i.primka_id == p.id for i in izd)
    assert {x["artikl"] for x in P.neizdano(dani=0, _=k, db=db)["redovi"]} == {"Termostat", "Remen"}

    izd[1].apross_broj = 77                                                  # jedna je u međuvremenu poslana
    db.commit()
    assert P.ponisti_skupno({"izdatnice": [i.id for i in izd]}, _=k, db=db) == {"ponisteno": 1, "poslano": 1}
    assert {x["artikl"] for x in P.neizdano(dani=0, _=k, db=db)["redovi"]} == {"Filter zraka", "Termostat", "Remen"}
    assert db.query(Izdatnica).count() == 1


def test_prijedlog_gb_uz_zasebne_stavke():
    """Toni 18.12.2026.: uz svaku stavku primke koja se vodi zasebno program ponudi GB i kaže koliko
    je pouzdan: narudžba (jak) → otvoren nalog s odgovarajućim poslom → isti dio zadnji put →
    vozilo u radioni tih dana (sve slabo). Maknut prijedlog (✕) se više ne nudi; ništa se ne sprema."""
    from app.models import NarudzbaDio, Operacija
    db, k = _db()
    laura = Korisnik(ime="Kraljiček Laura", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar)
    v452, v1108 = Vozilo(gb="452"), Vozilo(gb="1108")
    db.add_all([laura, v452, v1108, Vozilo(gb="97")])
    db.commit()
    n = Nalog(broj="RN-7", vozilo_id=v1108.id, naslov="x", kreirao_id=k.id, kreiran=datetime(2026, 11, 30, 8, 0))
    n.operacije.append(Operacija(kategorija="KOČNICE 2. OSOVINA", redoslijed=0))
    stari = Nalog(broj="RN-2", vozilo_id=v452.id, naslov="x", kreirao_id=k.id, kreiran=datetime(2026, 10, 1, 8, 0),
                  zatvoren=datetime(2026, 10, 5, 8, 0))      # zatvoren davno prije primke → ne računa se
    stari.operacije.append(Operacija(kategorija="KOČNICE 1. OSOVINA", redoslijed=0))
    db.add_all([n, stari,
                NarudzbaDio(vozilo_gb="452", naziv="Filter zraka", kataloski="20-02-262", trazio_id=k.id,
                            trazeno=datetime(2026, 11, 28, 9, 0)),
                NarudzbaDio(vozilo_gb="97", naziv="Termostat", kataloski="7243.83J", trazio_id=k.id,
                            trazeno=datetime(2026, 9, 1, 9, 0))])       # prestara narudžba → nije signal
    db.commit()
    _primka(db, k, date(2026, 11, 10), [_st("Termostat (7243.83J)", 1, 27.0, sifra=3, razd=[{"gb": "97", "kolicina": 1}])], broj="OT-0")
    p = _primka(db, laura, date(2026, 12, 1), [
        _st("Filter zraka (20-02-262)", 1, 3.5, sifra=1), _st("Disk ploča (BG3568)", 2, 13.8, sifra=2),
        _st("Termostat (7243.83J)", 1, 27.0, sifra=3), _st("Podloška", 1, 1.0, sifra=5),
        _st("Vijak M8", 1, 1.0, sifra=6, za=[{"gb": "452", "kolicina": 1}])], broj="FR-1")
    daleko = _primka(db, laura, date(2026, 6, 1), [_st("Opruga", 1, 9.0, sifra=8)], broj="FR-0")
    a = _primka(db, k, date(2026, 12, 1), [_st("Disk ploča (BG3568)", 1, 20.0, sifra=2)], broj="OT-A")

    assert "prijedlog" not in P.neizdano(dani=0, _=k, db=db)["redovi"][0]        # bez parametra ništa se ne računa
    rez = P.neizdano(dani=0, prijedlozi=True, _=k, db=db)
    assert rez["prijedlozi"] is True
    red = {(x["primka_id"], x["idx"]): x for x in rez["redovi"]}
    pr = lambda i: red[(p.id, i)]["prijedlog"]  # noqa: E731
    assert (pr(0)["gb"], pr(0)["jak"], pr(0)["vrsta"], pr(0)["datum"]) == ("452", True, "narudzba", "2026-11-28")
    assert (pr(1)["gb"], pr(1)["jak"], pr(1)["vrsta"], pr(1)["nalog"], pr(1)["posao"]) == (
        "1108", False, "nalog", "RN-7", "KOČNICE 2. OSOVINA")
    assert (pr(2)["gb"], pr(2)["jak"], pr(2)["vrsta"], pr(2)["datum"]) == ("97", False, "zadnji", "2026-11-10")
    assert (pr(3)["gb"], pr(3)["jak"], pr(3)["vrsta"], pr(3)["nalog"]) == ("1108", False, "radiona", "RN-7")
    assert pr(4) is None and red[(p.id, 4)]["za_gb"] == ["452"]                  # GB već upisan → bez prijedloga
    # tih dana nema naloga → vozilo s nalogom najbližim datumu primke (prijedlog uz SVAKU stavku)
    assert (red[(daleko.id, 0)]["prijedlog"]["gb"], red[(daleko.id, 0)]["prijedlog"]["vrsta"]) == ("452", "najblizi")
    assert "prijedlog" not in red[(a.id, 0)]                                     # obična primka: bez prijedloga
    assert db.get(Primka, p.id).stavke[0]["za"] == []                            # prijedlog ništa ne sprema

    # ✕ makni: prijedlog se uz tu stavku više ne nudi; upis GB-a i dalje radi
    P.gb_skupno({"gb": "", "bez_prijedloga": True, "stavke": [{"primka_id": p.id, "idx": 3}, {"primka_id": p.id, "idx": 4}]}, _=k, db=db)
    red = {(x["primka_id"], x["idx"]): x for x in P.neizdano(dani=0, prijedlozi=True, _=k, db=db)["redovi"]}
    assert red[(p.id, 3)]["prijedlog"] is None and red[(p.id, 4)]["prijedlog"] is None and red[(p.id, 4)]["za_gb"] == []
    assert red[(p.id, 1)]["prijedlog"]["gb"] == "1108"
    P.gb_skupno({"gb": "452", "stavke": [{"primka_id": p.id, "idx": 3}]}, _=k, db=db)
    red = {(x["primka_id"], x["idx"]): x for x in P.neizdano(dani=0, prijedlozi=True, _=k, db=db)["redovi"]}
    assert red[(p.id, 3)]["za_gb"] == ["452"] and red[(p.id, 3)]["prijedlog"] is None


def test_prijedlog_komadno_i_kolicina_po_gb():
    """Toni 18.12.2026.: stavka s više komada ne ide sva na jedan GB — prijedlog po komadu
    (4 kom, 3 kandidata → 2 + 1 + 1; narudžba dobije koliko je naručeno); litre se ne dijele same.
    Osoba upisuje količinu po GB-u, razduženje radi izdatnicu po GB-u s točnom količinom."""
    from fastapi import HTTPException
    from app.models import NarudzbaDio, Operacija
    db, k = _db()
    laura = Korisnik(ime="Kraljiček Laura", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar)
    v = {g: Vozilo(gb=g) for g in ("452", "1108", "97", "37")}
    db.add_all([laura, *v.values()])
    db.commit()
    for broj, gb, kad, posao in (("RN-7", "1108", datetime(2026, 11, 30, 8, 0), "KOČNICE 2. OSOVINA"),
                                 ("RN-8", "452", datetime(2026, 11, 30, 9, 0), "KOČNICE 1. OSOVINA"),
                                 ("RN-9", "97", datetime(2026, 12, 1, 7, 0), None)):
        n = Nalog(broj=broj, vozilo_id=v[gb].id, naslov="x", kreirao_id=k.id, kreiran=kad)
        if posao:
            n.operacije.append(Operacija(kategorija=posao, redoslijed=0))
        db.add(n)
    db.add(NarudzbaDio(vozilo_gb="452", naziv="Filter zraka", kataloski="20-02-262", kolicina=2, trazio_id=k.id,
                       trazeno=datetime(2026, 11, 28, 9, 0)))
    db.commit()
    ulje = {**_st("Ulje 5W30", 10, 4.0, sifra=7), "jedinica": "l"}
    p = _primka(db, laura, date(2026, 12, 1), [
        _st("Disk ploča (BG3568)", 4, 10.0, sifra=2), ulje, _st("Filter zraka (20-02-262)", 3, 3.5, sifra=1),
        _st("Podloška", 1, 1.0, sifra=5)], broj="FR-1")

    def red(i):
        return {(x["primka_id"], x["idx"]): x for x in P.neizdano(dani=0, prijedlozi=True, _=k, db=db)["redovi"]}[(p.id, i)]
    lin = lambda r: [(x["gb"], x["kolicina"], x["vrsta"], x["jak"]) for x in r["prijedlozi"]]  # noqa: E731

    assert lin(red(0)) == [("1108", 2, "nalog", False), ("452", 1, "nalog", False), ("97", 1, "radiona", False)]
    assert red(0)["prijedlog"]["gb"] == "1108" and red(0)["raspored"] == []
    assert lin(red(1)) == [("97", 10.0, "radiona", False)]                       # litre: jedan prijedlog za sve
    assert lin(red(2)) == [("452", 2, "narudzba", True), ("97", 1, "radiona", False)]
    assert lin(red(3)) == [("97", 1.0, "radiona", False)]
    assert db.get(Primka, p.id).stavke[0]["za"] == []                            # prijedlog ništa ne sprema

    # osoba jedan komad upiše na GB 37 i odbije GB 452 → ostatak se nudi na preostale kandidate
    sp = lambda i, r, **kw: P.raspored_stavke({"primka_id": p.id, "idx": i, "raspored": r, **kw}, _=k, db=db)  # noqa: E731
    assert sp(0, [{"gb": " 37 ", "kolicina": 1}], bez_gb=["452"]) == {"raspored": [{"gb": "37", "kolicina": 1}]}
    r = red(0)
    assert r["raspored"] == [{"gb": "37", "kolicina": 1}] and r["za_gb"] == ["37"] and r["prijedlog"] is None
    assert lin(r) == [("1108", 2, "nalog", False), ("97", 1, "radiona", False)]
    for lose in ([{"gb": "37", "kolicina": 5}], [{"gb": "99999", "kolicina": 1}], "x"):
        try:
            sp(0, lose)
            raise AssertionError("mora biti odbijeno")
        except HTTPException as e:
            assert e.status_code == 400
    sp(1, [{"gb": "452", "kolicina": 6}])                                        # litre: količinu po GB-u upisuje osoba
    assert red(1)["raspored"] == [{"gb": "452", "kolicina": 6}] and lin(red(1)) == [("97", 4.0, "radiona", False)]

    # „Makni slabe": prijedlozi nestaju, upisani GB ostaje
    P.gb_skupno({"gb": "", "bez_prijedloga": True, "zadrzi_upis": True, "stavke": [{"primka_id": p.id, "idx": 1}]}, _=k, db=db)
    assert red(1)["raspored"] == [{"gb": "452", "kolicina": 6}] and red(1)["prijedlozi"] == []

    # razduženje: izdatnica po GB-u s točnom količinom; djelomično → ostatak ostaje na popisu
    st = lambda i, gb, kol: {"primka_id": p.id, "idx": i, "gb": gb, "kolicina": kol}  # noqa: E731
    rez = P.razduzi_skupno({"stavke": [st(0, "37", 1), st(0, "1108", 2), st(1, "452", 6)]}, korisnik=k, db=db)
    assert [(x["gb"], x["kolicina"], x["iznos"]) for x in rez["razduzeno"]] == [("37", 1, 10.0), ("1108", 2, 20.0), ("452", 6, 24.0)]
    izd = db.query(Izdatnica).order_by(Izdatnica.id).all()
    assert [(i.vozilo_gb, i.kolicina, i.nalog_id, i.apross_broj) for i in izd] == [("37", 1, None, None), ("1108", 2, None, None), ("452", 6, None, None)]
    r = red(0)
    assert r["neizdano"] == 1 and r["raspored"] == [] and lin(r) == [("1108", 1.0, "nalog", False)]
    assert red(1)["neizdano"] == 4 and red(1)["raspored"] == []
    sp(0, [{"gb": "37", "kolicina": 1}])                                         # još jedan komad na isti GB
    assert red(0)["raspored"] == [{"gb": "37", "kolicina": 1}] and red(0)["prijedlozi"] == []
    assert P.ponisti_skupno({"izdatnice": [i.id for i in izd]}, _=k, db=db) == {"ponisteno": 3, "poslano": 0}
    assert red(0)["neizdano"] == 4 and red(0)["raspored"] == [{"gb": "37", "kolicina": 2}]
