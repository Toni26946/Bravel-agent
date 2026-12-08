"""Nabava → Cijene dijelova (08.12.2026.): povijest cijena iz primki, spajanje po kataloškom
broju / šifri / zamjenskom broju, usporedba Ciak naspram ostalih i uvoz cjenika."""
import io
import os
import sys
from datetime import date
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
    assert wb.sheetnames == ["Dijelovi", "Povijest", "Dobavljači"]
    assert wb["Dijelovi"]["N2"].value == 11.1   # Ciak skuplji %
    assert wb["Povijest"].max_row == 3
