"""Nabava → Cijene dijelova (08.12.2026.): povijest cijena iz primki, spajanje po kataloškom
broju / šifri / zamjenskom broju, usporedba Ciak naspram ostalih i uvoz cjenika."""
import io
import os
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import cijene as C
from app.database import Base
from app.models import Korisnik, Nalog, NarudzbaDio, Primka, Uloga, Vozilo


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _primka(db, k, dob, datum, stavke, sifra=None):
    p = Primka(dobavljac=dob, dobavljac_sifra=sifra, datum=datum, broj_otpremnice=f"OTP-{dob}-{datum}",
               stavke=stavke, kreirao_id=k.id)
    db.add(p)
    db.commit()
    return p


def _osnova():
    db = _db()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(k)
    db.commit()
    return db, k


def test_norm_kat_i_naziv():
    assert C.norm_kat(" 13.0460-2796.2 ") == "13046027962"
    assert C.kat_iz_naziva("Disk pločice (13.0460-2796.2)") == ("Disk pločice", "13.0460-2796.2")
    assert C.kat_iz_naziva("Ulje 10W40 (4L)") == ("Ulje 10W40 (4L)", None)   # „4L" nije kataloški
    assert C.pogodi_brand("Filter ulja MANN HU 12 140 x") == "MANN"
    # KPD oznaka (ista za razne artikle) nije kataloški broj → dio se veže po nazivu
    assert C.kat_iz_naziva("KONEKTOR EASYCONN 7-PIN ZENSKI (46.72.02)") == ("KONEKTOR EASYCONN 7-PIN ZENSKI", None)
    assert C.kat_iz_naziva("Semering 50X65X8 (01031878B)")[1] == "01031878B"


def test_isti_dio_kod_dva_dobavljaca_ciak_skuplji():
    db, k = _osnova()
    _primka(db, k, "CIAK TRUCK d.o.o.", date(2026, 11, 2),
            [{"artikl": "Filter ulja (HU 12 140 x)", "kolicina": 2, "cijena": 30.0, "za": [{"gb": "174", "kolicina": 2}]}])
    _primka(db, k, "FRENUM d.o.o.", date(2026, 11, 20),
            [{"artikl": "FILTER ULJA MANN (HU12140X)", "kolicina": 4, "cijena": 24.0}])
    _primka(db, k, "FRENUM d.o.o.", date(2026, 10, 1),
            [{"artikl": "FILTER ULJA MANN (HU-12140-X)", "kolicina": 1, "cijena": 20.0}])
    dd = C.dijelovi(db)
    assert len(dd) == 1
    d = dd[0]
    assert d["kupnji"] == 3 and d["dobavljaca"] == 2
    assert d["najniza"] == 24.0 and d["najniza_dobavljac"].startswith("FRENUM")   # tekuća = zadnja kupnja
    assert d["najniza_kupljena"] == 20.0
    assert d["ciak"]["posto"] == 25.0 and d["ciak"]["drugi"] == 24.0
    assert d["trend"] == 20.0   # 20 → 24 (zadnja po datumu je FRENUM 20.11.)
    assert d["prosjek"] == round((60 + 96 + 20) / 7, 2)
    assert d["gb"] == ["174"]
    # pretraga po nazivu, kataloškom (s crticama) i GB-u
    assert len(C.dijelovi(db, q="filter ulja")) == 1
    assert len(C.dijelovi(db, q="hu 12 140")) == 1
    assert len(C.dijelovi(db, q="174")) == 1
    assert C.dijelovi(db, q="pločice") == []
    # po dobavljaču: Frenum najjeftiniji na 1 od 1 usporedivih, Ciak prosječno 25 % skuplji
    dob = {a["dobavljac"]: a for a in C.dobavljaci(db)}
    assert dob["FRENUM d.o.o."]["najjeftiniji"] == 1 and dob["FRENUM d.o.o."]["ukupno"] == 116.0
    assert dob["CIAK TRUCK d.o.o."]["prosjecno_skuplji"] == 25.0 and dob["CIAK TRUCK d.o.o."]["ciak"]


def test_spajanje_zamjenskih_i_sifra():
    db, k = _osnova()
    _primka(db, k, "CIAK", date(2026, 11, 2), [{"artikl": "Pločice (29087)", "kolicina": 1, "cijena": 100.0, "sifra": 555}])
    _primka(db, k, "FRENUM", date(2026, 11, 3), [{"artikl": "Pločice prednje", "kolicina": 1, "cijena": 90.0, "sifra": 555}])
    _primka(db, k, "SKUBA", date(2026, 11, 4), [{"artikl": "Disk pločice (GDB5092)", "kolicina": 1, "cijena": 80.0}])
    dd = C.dijelovi(db)
    assert len(dd) == 2   # 29087 i šifra 555 su isti dio, GDB5092 zaseban
    C.spoji(db, "K:29087", "K:GDB5092")
    dd = C.dijelovi(db)
    assert len(dd) == 1 and dd[0]["dobavljaca"] == 3 and dd[0]["ciak"]["posto"] == 25.0
    detalj = C.dio(db, "K:GDB5092")
    assert len(detalj["povijest"]) == 3 and "S:555" in detalj["clanovi"]
    assert C.razdvoji(db, "K:GDB5092") == 1
    assert len(C.dijelovi(db)) == 2


def test_nalog_iz_narudzbe():
    db, k = _osnova()
    v = Vozilo(gb="438")
    db.add(v)
    db.commit()
    n = Nalog(broj="RN-77", vozilo_id=v.id, naslov="Kočnice", kreirao_id=k.id)
    db.add(n)
    db.commit()
    p = _primka(db, k, "CIAK", date(2026, 11, 2), [{"artikl": "Pločice (29087)", "kolicina": 1, "cijena": 100.0}])
    db.add(NarudzbaDio(nalog_id=n.id, vozilo_gb="438", naziv="Pločice", status="stiglo", trazio_id=k.id,
                       primka_id=p.id, primka_idx=0))
    db.commit()
    z = C.dio(db, "K:29087")["povijest"][0]
    assert z["nalozi"] == [{"id": n.id, "broj": "RN-77"}]


def _xlsx(redovi) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in redovi:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_uvoz_cjenika_excel_i_usporedba():
    db, k = _osnova()
    data = _xlsx([
        ["CIAK TRUCK — cjenik 2026"],
        [],
        ["Kataloški broj", "Naziv artikla", "Proizvođač", "VPC", "Rabat %", "Cijena s PDV"],
        ["HU 12 140 x", "Filter ulja", "MANN", "40,00", 25, 50.0],
        ["GDB5092", "Disk pločice", "TRW", 120.0, 0.1, 150.0],
        [None, "Redak bez broja", None, 10, None, None],
        ["Ukupno", None, None, None, None, None],
    ])
    stavke, presk = C.parse_tablicu(C.redovi_iz_datoteke("ciak.xlsx", data))
    assert [s["kat"] for s in stavke] == ["HU12140X", "GDB5092"]
    assert stavke[0]["neto"] == 30.0 and stavke[0]["brand"] == "MANN"
    assert stavke[1]["rabat"] == 10.0 and stavke[1]["neto"] == 108.0
    assert presk == 2
    C.spremi_cjenik(db, stavke, "CIAK TRUCK d.o.o.", None, "ciak.xlsx", date(2026, 12, 1), k.id)
    _primka(db, k, "FRENUM d.o.o.", date(2026, 11, 20), [{"artikl": "FILTER ULJA (HU12140X)", "kolicina": 1, "cijena": 24.0}])
    dd = C.dijelovi(db)   # bez pretrage: samo kupljeni (GDB5092 je samo u cjeniku)
    assert len(dd) == 1 and dd[0]["ciak"]["posto"] == 25.0 and dd[0]["iz_cjenika"]
    assert len(C.dijelovi(db, q="GDB5092")) == 1
    cj = C.cjenici(db)
    assert cj[0]["stavki"] == 2 and cj[0]["dobavljac"] == "CIAK TRUCK d.o.o."


def test_csv_i_brojevi():
    assert C.parse_broj("1.234,50 €") == 1234.5
    assert C.parse_broj("1,234.50") == 1234.5
    assert C.parse_broj("12,5") == 12.5
    data = "Šifra;Opis;Neto cijena\n0 986 4B2 014;Filter BOSCH;12,40\n".encode("cp1250")
    stavke, _ = C.parse_tablicu(C.redovi_iz_datoteke("x.csv", data))
    assert stavke[0]["kat"] == "09864B2014" and stavke[0]["neto"] == 12.4 and stavke[0]["brand"] == "BOSCH"


def test_izvoz_xlsx():
    from openpyxl import load_workbook

    from app.routers.cijene import izvoz
    db, k = _osnova()
    _primka(db, k, "CIAK", date(2026, 11, 2), [{"artikl": "Pločice (29087)", "kolicina": 1, "cijena": 100.0}])
    _primka(db, k, "FRENUM", date(2026, 11, 3), [{"artikl": "Pločice (29087)", "kolicina": 1, "cijena": 90.0}])
    r = izvoz(q="", _=None, db=db)
    wb = load_workbook(io.BytesIO(r.body))
    assert wb.sheetnames == ["Dijelovi", "Povijest", "Dobavljači", "Napomena"]
    assert "POVJERLJIVO" in wb["Napomena"]["A1"].value
    assert wb["Dijelovi"]["N2"].value == 11.1   # Ciak skuplji %
    assert wb["Povijest"].max_row == 3


def _apross(redovi):
    # izgled Apross izvoza „artikli po dobavljačima": naslov, zaglavlje, serijski datumi, NV = ukupna vrijednost
    return [["Ulazi po artiklima"], [],
            ["Datum", "Dokument", "Kupac / Dobavljač", "Artikl", "NV Ulaza"]] + redovi


def test_procjena_jedinicne_cijene():
    assert round(C._procijeni_jedinicnu([32.1, 96.3, 160.5]), 2) == 32.1
    assert round(C._procijeni_jedinicnu([96.3, 160.5]), 2) == 32.1
    assert C._procijeni_jedinicnu([17.0, 23.0]) == 17.0   # nisu višekratnici → najmanja


def test_parse_povijest_apross():
    red = _apross([
        [46024, "PR-1", "CIAK TRUCK D.O.O. (101)", "FILTER ULJA MANN (HU12140X) (5001)", 96.3],
        [46030, "PR-2", "CIAK TRUCK D.O.O. (101)", "FILTER ULJA MANN (HU12140X) (5001)", 32.1],
        [46040, "PR-3", "FRENUM D.O.O. (202)", "FILTER ULJA MANN (HU12140X) (5001)", "48,00"],
        [46041, "PR-4", "FRENUM D.O.O. (202)", "POVRAT (5002)", -10],
        [None, None, "Ukupno", None, 176.4],
        [46050, "PR-5", "PASSAT VILJEVAC (303)", "GUMA (5003)", 100],
    ])
    assert C.zaglavlje_povijesti(red)[0] == 2
    st, presk = C.parse_povijest(red, preskoci=("PASSAT",))
    assert presk == 3 and len(st) == 3
    c1 = st[0]
    assert c1["datum"] == date(2026, 1, 2) and c1["dobavljac"] == "CIAK TRUCK D.O.O." and c1["dobavljac_sifra"] == 101
    assert c1["artikl_sifra"] == 5001 and c1["kat"] == "HU12140X" and c1["procjena"]
    assert c1["kolicina"] == 3.0 and c1["cijena"] == 32.1
    assert st[2]["cijena"] == 48.0 and st[2]["kolicina"] == 1.0
    # s količinom nema procjene
    st2, _ = C.parse_povijest([["Datum", "Dobavljač", "Artikl", "Količina", "NV"],
                               ["05.03.2026", "SKUBA (7)", "LEŽAJ (9)", 4, "100,00"]])
    assert st2[0]["cijena"] == 25.0 and not st2[0]["procjena"]


def test_povijest_u_usporedbi_i_ciljna():
    db, k = _osnova()
    red = _apross([
        [46024, "PR-1", "CIAK TRUCK D.O.O. (101)", "FILTER ULJA MANN (HU12140X) (5001)", 30.0],
        [46040, "PR-3", "FRENUM D.O.O. (202)", "FILTER ULJA MANN (HU12140X) (5001)", 24.0],
    ])
    st, _ = C.parse_povijest(red)
    C.spremi_povijest(db, st, "artikli.xls", k.id)
    dd = C.dijelovi(db)
    assert len(dd) == 1 and dd[0]["dobavljaca"] == 2
    d = dd[0]
    assert d["ciak"]["posto"] == 25.0 and d["ciak"]["procjena"]
    assert d["ciljna"] == 24.0 and d["ciljna_dobavljac"].startswith("FRENUM")
    cj = C.cjenici(db)
    assert cj[0]["vrsta"] == "povijest" and cj[0]["stavki"] == 2 and cj[0]["dobavljaca"] == 2
    # ista kupnja već postoji kao primka (ista šifra, dobavljač, ±10 dana) → ne broji se dvaput
    _primka(db, k, "FRENUM D.O.O.", date(2026, 1, 20),
            [{"artikl": "Filter ulja MANN (HU12140X)", "kolicina": 1, "cijena": 24.0, "sifra": 5001}], sifra=202)
    assert C.dijelovi(db)[0]["kupnji"] == 2


def test_ciak_procjena_nespojive_kolicine():
    # procjena Ciak 300 (paket od 10?) naspram 24 kod drugoga — omjer > 3 → ne uspoređuje se
    db, k = _osnova()
    st, _ = C.parse_povijest(_apross([
        [46024, "PR-1", "CIAK TRUCK (101)", "VIJAK (5009)", 300.0],
        [46040, "PR-3", "FRENUM (202)", "VIJAK (5009)", 24.0],
    ]))
    C.spremi_povijest(db, st, "a.xls", k.id)
    assert C.dijelovi(db)[0]["ciak"] is None


def test_primke_izostavljenog_korisnika_ne_ulaze_u_usporedbu():
    """Toni 16.12.2026.: Laurine primke se ne uzimaju u obzir u usporedbi cijena kod dobavljača."""
    db, k = _osnova()
    laura = Korisnik(ime="Kraljiček Laura", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(laura)
    db.commit()
    _primka(db, k, "CIAK TRUCK d.o.o.", date(2026, 11, 2), [{"artikl": "Filter ulja (HU 12 140 x)", "kolicina": 2, "cijena": 30.0}])
    # Laura: isti dio jeftinije kod Frenuma + dio koji je kupljen samo na njenoj primki
    _primka(db, laura, "FRENUM d.o.o.", date(2026, 11, 20), [
        {"artikl": "FILTER ULJA MANN (HU12140X)", "kolicina": 4, "cijena": 24.0, "sifra": 5001},
        {"artikl": "Svjećica (WR7LT)", "kolicina": 4, "cijena": 3.0, "sifra": 5002}], sifra=75)
    dd = C.dijelovi(db)
    assert len(dd) == 1 and dd[0]["kupnji"] == 1 and dd[0]["dobavljaca"] == 1
    assert dd[0]["najniza"] == 30.0 and dd[0]["ciak"] is None      # nema više „Ciak skuplji od Frenuma"
    assert C.dijelovi(db, q="svjećica") == []
    assert [a["dobavljac"] for a in C.dobavljaci(db)] == ["CIAK TRUCK d.o.o."]
    assert all(z.get("primka_id") != 2 and "izostavi" not in z for z in C.zapisi(db))
    # ista kupnja iz uvezene povijesti nabave (isti artikl, dobavljač, ±10 dana, ista vrijednost) ostaje vani,
    # a starija kupnja istog dijela kod istog dobavljača i dalje ulazi
    C.spremi_povijest(db, [
        {"datum": date(2026, 11, 22), "dobavljac": "FRENUM d.o.o.", "dobavljac_sifra": 75, "artikl_sifra": 5001,
         "naziv": "FILTER ULJA MANN", "kat": "HU12140X", "vrijednost": 96.0, "kolicina": 4.0, "cijena": 24.0, "procjena": False},
        {"datum": date(2026, 3, 1), "dobavljac": "FRENUM d.o.o.", "dobavljac_sifra": 75, "artikl_sifra": 5001,
         "naziv": "FILTER ULJA MANN", "kat": "HU12140X", "vrijednost": 52.0, "kolicina": 2.0, "cijena": 26.0, "procjena": False},
    ], "artikli.xls", k.id)
    d = C.dijelovi(db)[0]
    assert d["kupnji"] == 2 and d["dobavljaca"] == 2
    assert d["najniza"] == 26.0 and d["najniza_dobavljac"].startswith("FRENUM")
    # primke drugih korisnika rade kao i prije
    _primka(db, k, "FRENUM d.o.o.", date(2026, 12, 1), [{"artikl": "FILTER ULJA MANN (HU12140X)", "kolicina": 1, "cijena": 22.0}], sifra=75)
    assert C.dijelovi(db)[0]["najniza"] == 22.0


def _pregled_prometa(retci):
    """Aprossov izvoz „Pregled prometa" (primke): šifra, kataloški, količina i tko je obradio u svojim stupcima."""
    return [["Datum", "Vrsta dokumenta", "Broj dokumenta", "Dobavljač", "Šifra artikla", "Artikl", "Kataloški broj", "JMJ",
             "Količina", "Nabavna vrijednost EUR", "Cijena EUR (NV/kol)", "Skladište (prodajno mjesto)",
             "Mjesto troška šifra", "Mjesto troška naziv", "Korisnik obradio"]] + retci


def test_pregled_prometa_spaja_s_postojecom_povijesti():
    """Toni 17.12.2026.: novi izvoz s količinama samo DODAJE novo i DOPUNJUJE prazno — ništa ne gazi."""
    from app.models import ArtiklCijena, NabavaStavka
    db, k = _osnova()
    db.add(Korisnik(ime="Kraljiček Laura", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar))
    db.add(ArtiklCijena(sifra=5001, naziv="FILTER ULJA", jmj="kom", cijena=11.11))
    db.commit()
    # stari izvoz bez količine: 96,30 → procjena (3 × 32,10), a stvarno su bila 2 komada
    st, _ = C.parse_povijest(_apross([
        [46024, "PR-1", "CIAK TRUCK D.O.O. (101)", "FILTER ULJA MANN (HU12140X) (5001)", 96.3],
        [46030, "PR-2", "CIAK TRUCK D.O.O. (101)", "FILTER ULJA MANN (HU12140X) (5001)", 32.1],
    ]))
    assert C.spoji_povijest(db, st, "stari.xls", k.id)["novo"] == 2
    # stari izvoz ima JEDAN redak (30,00) za dvije stavke istog dana; novi ih ima odvojeno (10 + 20)
    C.spoji_povijest(db, C.parse_povijest(_apross([[46050, "PR-9", "SKUBA (7)", "LEŽAJ (7001)", 30.0]]))[0], "stari.xls", k.id)
    dva = C.parse_povijest(_pregled_prometa([
        [datetime(2026, 1, 28), "Primka za redovnu robu (10)", "9", "SKUBA (7)", 7001, "LEŽAJ", None, "kom", 1, 10, 10, "2 - Roba", None, None, None],
        [datetime(2026, 1, 28), "Primka za redovnu robu (10)", "9", "SKUBA (7)", 7001, "LEŽAJ", None, "kom", 2, 20, 10, "2 - Roba", None, None, None],
    ]))[0]
    assert C.spoji_povijest(db, dva, "primke.xlsx", k.id)["novo"] == 2
    lezaj = next(d for d in C.dijelovi(db) if d["naziv"] == "LEŽAJ")
    assert lezaj["kupnji"] == 2 and lezaj["iznos"] == 30.0 and not lezaj["procjena"]      # procjena se ne broji dvaput
    assert db.query(NabavaStavka).filter(NabavaStavka.artikl_sifra == 7001).count() == 3    # ali ništa nije obrisano
    red = _pregled_prometa([
        [datetime(2026, 1, 2), "Primka za redovnu robu (10)", "1", "CIAK TRUCK D.O.O. (101)", 5001, "FILTER ULJA MANN (HU12140X)", None, "kom", 2, 96.3, 48.15, "2 - Roba", None, None, "Marina Pejković"],
        [date(2026, 1, 8), "Primka za redovnu robu (10)", "2", "CIAK TRUCK D.O.O. (101)", 5001, "FILTER ULJA MANN (HU12140X)", None, "kom", 1, 32.1, 32.1, "2 - Roba", None, None, "Marina Pejković"],
        [date(2026, 12, 10), "Primka za redovnu robu (10)", "3", "FRENUM d.o.o. (75)", 983, "SPONA STABILIZATORA man (13763)", "13763-SAI", "KOM", 2, 88, 44, "2 - Roba", None, None, "Laura Kraljiček"],
        [date(2026, 12, 11), "Primka za redovnu robu (10)", "4", "CIAK TRUCK D.O.O. (101)", 983, "SPONA STABILIZATORA man (13763)", "13763-SAI", "kom", 1, 50, 50, "2 - Roba", None, None, "Marina Pejković"],
        [date(2026, 12, 12), "Primka za redovnu robu (10)", "5", "CIAK TRUCK D.O.O. (101)", 983, "SPONA STABILIZATORA man (13763)", "13763-SAI", "kom", -1, -50, 50, "2 - Roba", None, None, "Marina Pejković"],
        [date(2026, 1, 26), "Primka otkup (14)", "6", "IVO IVIĆ (4158)", 8079, "Bagrem trupci", None, "m3", 24.5, 3229.3, 131.8, "4 - Prodaja", None, None, "Ivana"],
    ])
    assert C.zaglavlje_povijesti(red)
    st2, presk = C.parse_povijest(red)
    assert presk == 2 and len(st2) == 4                    # storno i otkup trupaca se preskaču
    sp = st2[2]
    assert sp["artikl_sifra"] == 983 and sp["naziv"].endswith("(13763)") and sp["kat"] == "13763SAI"
    assert sp["obradio"] == "Laura Kraljiček" and sp["jmj"] == "kom" and not sp["procjena"] and sp["cijena"] == 44
    r = C.spoji_povijest(db, st2, "primke.xlsx", k.id)
    assert (r["novo"], r["dopunjeno"], r["isto"], r["cijena_novih"]) == (2, 2, 0, 1)
    svi = db.query(NabavaStavka).filter(NabavaStavka.artikl_sifra != 7001).order_by(NabavaStavka.datum, NabavaStavka.id).all()
    assert len(svi) == 4                                   # ništa udvostručeno
    prva = svi[0]
    assert (prva.kolicina, prva.cijena, prva.procjena, prva.obradio) == (2, 48.15, False, "Marina Pejković")
    assert prva.izvor == "stari.xls" and prva.kat == "HU12140X"
    # postojeća cijena artikla ostaje, novi artikl dobije cijenu zadnje kupnje
    assert db.get(ArtiklCijena, 5001).cijena == 11.11 and db.get(ArtiklCijena, 983).cijena == 50
    # isti izvoz drugi put → ništa novo
    r2 = C.spoji_povijest(db, C.parse_povijest(red)[0], "primke.xlsx", k.id)
    assert (r2["novo"], r2["dopunjeno"], r2["isto"], r2["uvoz_id"]) == (0, 0, 4, None)
    # Laurina primka ne ulazi u usporedbu ni u „zadnji dobavljač", ali cijene ostalih ulaze
    spona = next(d for d in C.dijelovi(db) if d["kat"] == "13763SAI")
    assert spona["kupnji"] == 1 and spona["dobavljaca"] == 1 and spona["zadnja"] == 50
    zd = C.zadnji_dobavljaci(db)
    assert zd[983]["dobavljac"] == "CIAK TRUCK D.O.O." and zd[983]["datum"] == "2026-12-11" and zd[5001]["dobavljac_sifra"] == 101
