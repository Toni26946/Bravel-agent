"""Skladište → Evidencija artikala (17.12.2026.): stavke na nalozima u obliku Aprossa
(GB · radnik · artikl · vrijeme · vanjski · količina · vrijednost), status rezervirano / izdano /
zapelo, filtri, red Ukupno, pregled po artiklu, „Razduži sada" (jedna stavka u Apross) i Excel."""
import os
import sys
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import aross
from app.database import Base
from app.models import Izdatnica, Korisnik, Nalog, Primka, StatusNaloga, Uloga, Vozilo
from app.routers import evidencija_artikala as E
from app.routers import integracije as INT

SADA = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    ak = Korisnik(ime="Akshay", korisnicko_ime="akshay", lozinka_hash="x", uloga=Uloga.skladistar)
    ma = Korisnik(ime="Marina", korisnicko_ime="marina", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add_all([ak, ma])
    db.commit()
    return db, ak, ma


def _nalog(db, k, gb, broj, status=StatusNaloga.u_radu, zatvoren=None):
    v = Vozilo(gb=gb)
    db.add(v)
    db.commit()
    n = Nalog(broj=broj, vozilo_id=v.id, naslov="x", kreirao_id=k.id, status=status, zatvoren=zatvoren)
    db.add(n)
    db.commit()
    return n


def _izd(db, n, k, naziv, kol, cijena=None, sifra=None, kad=None, **ostalo):
    i = Izdatnica(nalog_id=n.id, vozilo_gb=n.vozilo.gb, artikl_naziv=naziv, artikl_sifra=sifra, kolicina=kol,
                  cijena=cijena, kreirao_id=k.id, kreiran=kad or SADA - timedelta(days=2), **ostalo)
    db.add(i)
    db.commit()
    return i


def _primjer():
    """GB 79 otvoren (2 rezervirane), GB 400 zatvoren davno (1 izdana, 1 zapela), GB 5 zatvoren maloprije."""
    db, ak, ma = _db()
    n79 = _nalog(db, ak, "79", "RN-79")
    n400 = _nalog(db, ak, "400", "RN-400", StatusNaloga.zatvoren, SADA - timedelta(days=3))
    n5 = _nalog(db, ak, "5", "RN-5", StatusNaloga.gotov, SADA - timedelta(minutes=10))
    a = _izd(db, n79, ak, "Ulje 10W40", 12, 5.0, sifra=100, kad=datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc))
    b = _izd(db, n79, ma, "Filter zraka", 1, 40.0, sifra=200, kad=datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc))
    c = _izd(db, n400, ak, "Ulje 10W40", 4, 5.0, sifra=100, apross_broj=2184,
             kad=datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc))
    d = _izd(db, n400, ak, "Žarulja H7", 2, 3.0, sifra=300, apross_greska="mjesto troška (GB) nije pronađeno u Aprossu")
    e = _izd(db, n5, ma, "Vanjska usluga tokarenja", 1, 80.0)          # bez šifre i primke = vanjski
    f = _izd(db, n5, ma, "Čistač kočnica", 3, 2.0, sifra=400)          # tek zatvoren → još čeka
    return db, ak, ma, (a, b, c, d, e, f)


def test_statusi_redoslijed_i_ukupno():
    db, ak, ma, (a, b, c, d, e, f) = _primjer()
    rez = E.pregled(db, sada=SADA)
    r = {x["id"]: x for x in rez["redovi"]}
    assert r[a.id]["status"] == "rezervirano" and r[b.id]["status"] == "rezervirano"
    assert r[c.id]["status"] == "izdano" and r[c.id]["apross_broj"] == 2184 and not r[c.id]["moze_razduziti"]
    assert r[d.id]["status"] == "zapelo" and "mjesto troška" in r[d.id]["razlog"]
    assert r[f.id]["status"] == "rezervirano"            # nalog zatvoren prije 10 min — ide sam za pola sata
    assert r[e.id]["vanjski"] is True and r[e.id]["moze_razduziti"] is False
    assert r[a.id]["vanjski"] is False and r[a.id]["moze_razduziti"] is True
    assert r[a.id]["radnik"] == "Akshay" and r[b.id]["radnik"] == "Marina"
    assert r[a.id]["vrijednost"] == 60.0 and r[a.id]["nalog_broj"] == "RN-79"
    # poredano po GB (brojčano: 5, 79, 400) pa po artiklu
    assert [x["gb"] for x in rez["redovi"]] == ["5", "5", "79", "79", "400", "400"]
    assert [x["artikl"] for x in rez["redovi"] if x["gb"] == "79"] == ["Filter zraka", "Ulje 10W40"]
    assert rez["ukupno"] == {"stavki": 6, "kolicina": 23, "vrijednost": 60 + 40 + 20 + 6 + 80 + 6}
    assert rez["brojevi"] == {"sve": 6, "rezervirano": 4, "izdano": 1, "zapelo": 1}
    assert rez["radnici"] == ["Akshay", "Marina"]


def test_bez_primki_izuzete_osobe_je_zadano():
    """Toni 17.12.2026.: Laurine primke se ne uzimaju u obzir — kvačica je po zadanom uključena,
    isto u pregledu po artiklu i u Excelu; isključena kvačica ih vraća."""
    db, ak, ma, (a, b, c, d, e, f) = _primjer()
    laura = Korisnik(ime="Laura Kraljiček", korisnicko_ime="kraljicek.laura", lozinka_hash="x", uloga=Uloga.skladistar)
    db.add(laura)
    db.commit()
    pl = Primka(dobavljac="X", kreirao_id=laura.id, stavke=[])
    pa = Primka(dobavljac="Y", kreirao_id=ak.id, stavke=[])
    db.add_all([pl, pa])
    db.commit()
    assert pl.izuzeta is True and pa.izuzeta is False
    n = _nalog(db, ak, "88", "RN-88")
    s_laure = _izd(db, n, ak, "Lanac", 2, 10.0, sifra=900, primka_id=pl.id, primka_idx=0)
    s_ak = _izd(db, n, ak, "Lanac", 1, 10.0, sifra=900, primka_id=pa.id, primka_idx=0)

    zadano = E.pregled(db, sada=SADA)
    ids = {x["id"] for x in zadano["redovi"]}
    assert s_laure.id not in ids and s_ak.id in ids
    assert zadano["izuzeti"] == ["Laura Kraljiček"] and zadano["izuzeto"] == 1
    assert zadano["brojevi"]["sve"] == 7 and zadano["ukupno"]["stavki"] == 7

    sve = E.pregled(db, sada=SADA, bez_primki=False)
    assert s_laure.id in {x["id"] for x in sve["redovi"]} and sve["izuzeto"] == 0 and sve["brojevi"]["sve"] == 8

    lanac = lambda red: next(x for x in E.po_artiklu(red, None) if x["sifra"] == 900)   # noqa: E731
    assert lanac(E.bez_izuzetih(E.svi_redovi(db, SADA)))["rezervirano"] == 1
    assert lanac(E.bez_izuzetih(E.svi_redovi(db, SADA), False))["rezervirano"] == 3


def test_zatvoren_nalog_bez_slanja_je_zapelo():
    db, ak, _ = _db()
    n = _nalog(db, ak, "12", "RN-12", StatusNaloga.zatvoren, SADA - timedelta(hours=5))
    i = _izd(db, n, ak, "Remen", 1, 10.0, sifra=7)
    r = E.pregled(db, sada=SADA)["redovi"][0]
    assert r["id"] == i.id and r["status"] == "zapelo" and r["razlog"] == "zatvoren" and r["moze_razduziti"]


def test_filtri():
    db, ak, ma, (a, b, c, d, e, f) = _primjer()
    ids = lambda **k: {x["id"] for x in E.pregled(db, sada=SADA, **k)["redovi"]}   # noqa: E731
    assert ids(status="rezervirano") == {a.id, b.id, e.id, f.id}
    assert ids(status="izdano") == {c.id} and ids(status="zapelo") == {d.id}
    assert ids(gb="079") == {a.id, b.id}                      # GB bez vodećih nula
    assert ids(radnik="Marina") == {b.id, e.id, f.id}
    assert ids(q="ulje") == {a.id, c.id} and ids(q="200") == {b.id}
    assert ids(q="zarulja") == {d.id} and ids(q="cistac") == {f.id}     # bez kvačica
    assert ids(od=date(2026, 12, 12), do=date(2026, 12, 14)) == {a.id, b.id}
    assert ids(do=date(2026, 12, 3)) == {c.id}
    # brojevi na gumbima statusa ne ovise o odabranom statusu, ali ovise o ostalim filtrima
    rez = E.pregled(db, status="izdano", gb="400", sada=SADA)
    assert rez["brojevi"] == {"sve": 2, "rezervirano": 0, "izdano": 1, "zapelo": 1}
    assert rez["ukupno"] == {"stavki": 1, "kolicina": 4, "vrijednost": 20.0}


def test_po_artiklu_stanje_rezervirano_raspolozivo():
    db, ak, ma, _ = _primjer()
    red = E.svi_redovi(db, SADA)
    art = {x["artikl"]: x for x in E.po_artiklu(red, {100: 6.0, 200: 5.0, 400: 170.0})}
    assert "Vanjska usluga tokarenja" not in art            # vanjsko ne dira stanje skladišta
    u = art["Ulje 10W40"]
    assert (u["stanje"], u["rezervirano"], u["raspolozivo"], u["izdano"]) == (6.0, 12, -6.0, 4)
    assert u["upozorenje"] is True
    assert art["Filter zraka"]["raspolozivo"] == 4.0 and art["Filter zraka"]["upozorenje"] is False
    z = art["Žarulja H7"]                                  # zapelo = još nije skinuto sa stanja u Aprossu
    assert (z["stanje"], z["rezervirano"], z["zapelo"], z["raspolozivo"]) == (0.0, 2, 2, -2.0)
    assert E.po_artiklu(red, {100: 6.0})[0]["artikl"] in ("Ulje 10W40", "Žarulja H7")   # upozorenja prva
    bez = {x["artikl"]: x for x in E.po_artiklu(red, None)}  # Apross nedostupan
    assert bez["Ulje 10W40"]["stanje"] is None and bez["Ulje 10W40"]["raspolozivo"] is None
    assert bez["Ulje 10W40"]["upozorenje"] is False and bez["Ulje 10W40"]["rezervirano"] == 12


def _apross(monkeypatch, poslano, odgovor=None, greska=None):
    monkeypatch.setattr(aross, "konfigurirano", lambda db=None: True)
    monkeypatch.setattr(aross, "skladista", lambda db=None: [{"sifra": 2, "naziv": "Roba"}])
    monkeypatch.setattr(INT, "_mjesta_troska", lambda db, osvjezi=False: [{"sifra": 79, "naziv": "ZG1234AB"}])

    def kreiraj(broj, datum, skl, mt, stavke, napomena, db=None):
        if greska:
            raise aross.ArossGreska(greska)
        poslano.append({"broj": broj, "datum": datum, "skl": skl, "mt": mt, "stavke": stavke, "napomena": napomena})
        return odgovor if odgovor is not None else [{"erpBrojIzdatnice": 3001, "erpMjestoTroska": 79}]
    monkeypatch.setattr(aross, "kreiraj_izdatnicu", kreiraj)


def test_razduzi_sada_salje_samo_tu_stavku(monkeypatch):
    db, ak, ma, (a, b, c, d, e, f) = _primjer()
    poslano = []
    _apross(monkeypatch, poslano)
    rez = E.razduzi_sada(E.RazduziIn(izdatnica_id=a.id), ak, db)
    assert rez == {"ok": True, "id": a.id, "apross_broj": 3001}
    assert len(poslano) == 1
    p = poslano[0]
    assert p["stavke"] == [{"sifraArtikla": 100, "kolicina": 12}] and p["mt"] == 79 and p["skl"] == 2
    assert p["broj"] == f"N{a.nalog_id}-{a.id}" and "RN-79" in p["napomena"] and "GB 79" in p["napomena"]
    db.refresh(a)
    db.refresh(b)
    assert a.apross_broj == 3001 and b.apross_broj is None       # druga stavka istog naloga ostaje rezervirana
    r = {x["id"]: x for x in E.pregled(db, sada=SADA)["redovi"]}
    assert r[a.id]["status"] == "izdano" and r[b.id]["status"] == "rezervirano"
    with pytest.raises(HTTPException) as g:                      # drugi klik ne šalje ponovno
        E.razduzi_sada(E.RazduziIn(izdatnica_id=a.id), ak, db)
    assert g.value.status_code == 409 and len(poslano) == 1


def test_razduzi_sada_greske(monkeypatch):
    db, ak, ma, (a, b, c, d, e, f) = _primjer()
    poslano = []
    _apross(monkeypatch, poslano, greska="Artikl nije na stanju")
    with pytest.raises(HTTPException) as g:
        E.razduzi_sada(E.RazduziIn(izdatnica_id=b.id), ak, db)
    assert g.value.status_code == 502 and "nije na stanju" in g.value.detail
    db.refresh(b)
    assert b.apross_broj is None and b.apross_greska == "Artikl nije na stanju"     # razlog ostaje uz stavku
    assert {x["id"]: x for x in E.pregled(db, sada=SADA)["redovi"]}[b.id]["status"] == "zapelo"
    with pytest.raises(HTTPException) as g:                      # vanjska stavka (bez šifre) ne ide u Apross
        E.razduzi_sada(E.RazduziIn(izdatnica_id=e.id), ak, db)
    assert g.value.status_code == 400
    with pytest.raises(HTTPException) as g:
        E.razduzi_sada(E.RazduziIn(izdatnica_id=99999), ak, db)
    assert g.value.status_code == 404
    with pytest.raises(HTTPException) as g:                      # GB 400 nema mjesto troška u Aprossu
        E.razduzi_sada(E.RazduziIn(izdatnica_id=d.id), ak, db)
    assert g.value.status_code == 502 and not poslano
    monkeypatch.setattr(aross, "konfigurirano", lambda db=None: False)
    with pytest.raises(HTTPException) as g:
        E.razduzi_sada(E.RazduziIn(izdatnica_id=a.id), ak, db)
    assert g.value.status_code == 503


def test_razduzi_bez_broja_iz_aprossa_ne_oznacava_izdano(monkeypatch):
    db, ak, ma, (a, *_) = _primjer()
    _apross(monkeypatch, [], odgovor=[{}])
    with pytest.raises(HTTPException) as g:
        E.razduzi_sada(E.RazduziIn(izdatnica_id=a.id), ak, db)
    assert g.value.status_code == 502
    db.refresh(a)
    assert a.apross_broj is None


def test_izdatnica_bez_naloga_ne_rusi_pregled_i_ne_razduzuje_se_ovdje(monkeypatch):
    """Izdatnica vezana samo uz GB (bez naloga, 17.12.2026.): vidi se u pregledu, ali „Razduži sada"
    je za stavke naloga — ona se šalje s kartice Izdatnice → Bez naloga."""
    db, ak, ma, (a, *_) = _primjer()
    bez = Izdatnica(nalog_id=None, vozilo_gb="101", artikl_naziv="Filter kabine", artikl_sifra=500, kolicina=1,
                    cijena=20.0, kreirao_id=ak.id, kreiran=SADA - timedelta(days=1))
    db.add(bez)
    db.commit()
    r = {x["id"]: x for x in E.pregled(db, sada=SADA)["redovi"]}
    assert r[bez.id]["gb"] == "101" and r[bez.id]["nalog_broj"] is None and r[bez.id]["status"] == "rezervirano"
    assert r[bez.id]["moze_razduziti"] is False and r[a.id]["moze_razduziti"] is True
    poslano = []
    _apross(monkeypatch, poslano)
    with pytest.raises(HTTPException) as g:
        E.razduzi_sada(E.RazduziIn(izdatnica_id=bez.id), ak, db)
    assert g.value.status_code == 400 and "Bez naloga" in g.value.detail and not poslano


def test_excel_isti_stupci_ukupno_i_list_po_artiklu():
    from openpyxl import load_workbook
    db, ak, ma, (a, b, c, d, e, f) = _primjer()
    redovi = E.pregled(db, gb="79", sada=SADA)["redovi"]
    wb = E.izgradi_excel(redovi, E.po_artiklu(redovi, {100: 6.0, 200: 5.0}), "hr")
    buf = BytesIO()
    wb.save(buf)
    wb = load_workbook(BytesIO(buf.getvalue()))
    ws = wb["Evidencija"]
    zag = [c.value for c in ws[1]]
    assert zag[:9] == ["Garažni broj", "Radnik", "Artikl", "Šifra", "Vrijeme evidentiranja", "Vanjski",
                       "Količina", "JM", "Vrijednost (EUR)"] and "Status" in zag
    assert ws["A2"].value == "Ukupno" and ws["G2"].value == 13 and ws["I2"].value == 100.0
    assert ws.max_row == 4                                    # zaglavlje + ukupno + 2 stavke (filter GB 79)
    assert ws["A3"].value == "79" and ws["C3"].value == "Filter zraka (200)" and ws["F3"].value == "NE"
    assert ws["J3"].value == "rezervirano" and ws["L3"].value == "RN-79"
    assert ws["E3"].value == datetime(2026, 12, 14, 10, 0)    # 09:00 UTC = 10:00 u Zagrebu
    wa = wb["Po artiklu"]
    assert [c.value for c in wa[1]][:2] == ["Šifra", "Artikl"]
    assert [wa["A2"].value, wa["E2"].value, wa["F2"].value, wa["G2"].value] == [100, 6, 12, -6]
    en = E.izgradi_excel(redovi, [], "en")
    assert en.sheetnames == ["Records", "By item"] and en["Records"]["A2"].value == "Total"
    assert en["Records"]["J3"].value == "reserved" and en["Records"]["F3"].value == "NO"


def test_rute_samo_za_skladiste_i_voditelje():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    for put in ("/api/evidencija-artikala", "/api/evidencija-artikala/po-artiklu", "/api/evidencija-artikala/izvoz.xlsx"):
        assert c.get(put).status_code == 401
    assert c.post("/api/evidencija-artikala/razduzi", json={"izdatnica_id": 1}).status_code == 401
    from app.auth import trenutni_korisnik
    from app.database import get_db
    db, ak, _, _ = _primjer()
    meh = Korisnik(ime="Meho", korisnicko_ime="meho", lozinka_hash="x", uloga=Uloga.radnik)
    db.add(meh)
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    try:
        app.dependency_overrides[trenutni_korisnik] = lambda: meh
        assert c.get("/api/evidencija-artikala").status_code == 403        # mehaničar ne vidi skladište
        assert c.post("/api/evidencija-artikala/razduzi", json={"izdatnica_id": 1}).status_code == 403
        app.dependency_overrides[trenutni_korisnik] = lambda: ak
        r = c.get("/api/evidencija-artikala", params={"status": "zapelo"})
        assert r.status_code == 200 and r.json()["brojevi"]["sve"] == 6 and len(r.json()["redovi"]) >= 1
        r = c.get("/api/evidencija-artikala/po-artiklu")
        assert r.status_code == 200 and r.json()["apross"] is False and len(r.json()["artikli"]) == 4
        r = c.get("/api/evidencija-artikala/izvoz.xlsx", params={"gb": "79"}, headers={"X-Jezik": "en"})
        assert r.status_code == 200 and r.content[:2] == b"PK"
        assert "evidencija-artikala.xlsx" in r.headers["content-disposition"]
    finally:
        app.dependency_overrides.clear()
