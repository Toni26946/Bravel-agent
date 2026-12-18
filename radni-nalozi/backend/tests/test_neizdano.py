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
