"""Brza narudžba skladištara (Toni 07.12.2026.): narudžba s dobavljačem/načinom/rokom,
za GB ili skladište; djelomičan dolazak; prijedlog spajanja s otpremnicom; podsjetnik
„kasni" samo skladištarima."""
import os
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Nalog, NarudzbaDio, Uloga, Vozilo
from app.routers import narudzbe as nr
from app.schemas import PrimkaCreate


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _osnova(db):
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    v = Vozilo(gb="174")
    db.add_all([k, v]); db.commit()
    n = Nalog(broj="RN-1", vozilo_id=v.id, naslov="Kočnice", kreirao_id=k.id)
    db.add(n); db.commit()
    return k, n


def _brza(db, k, stavke, **kw):
    p = nr.BrzaNarudzbaIn(dobavljac=kw.get("dobavljac", "CIAK TRUCK D.O.O."), dobavljac_sifra=kw.get("sifra", 1050),
                          nacin=kw.get("nacin", "tel"), rok=kw.get("rok"), stavke=[nr.BrzaStavka(**s) for s in stavke])
    return nr.brza_narudzba(p, korisnik=k, db=db)


def test_brza_narudzba_gb_i_skladiste():
    db = _db()
    k, n = _osnova(db)
    out = _brza(db, k, [
        {"naziv": "Pločice prednje", "kataloski": "29087", "kolicina": 2, "gb": "174"},
        {"naziv": "Filter zraka", "kolicina": 4, "skladiste": True},
        {"naziv": "Žarulja H7", "kolicina": 1, "gb": "999"},          # GB bez otvorenog naloga
    ], rok=date(2026, 12, 9))
    assert [o["status"] for o in out] == ["naruceno"] * 3
    assert out[0]["nalog_id"] == n.id and out[0]["vozilo_gb"] == "174" and out[0]["nacin"] == "tel"
    assert out[0]["dobavljac"] == "CIAK TRUCK D.O.O." and out[0]["rok"] == "2026-12-09"
    assert out[1]["za_skladiste"] and out[1]["nalog_id"] is None and out[1]["vozilo_gb"] == ""
    assert out[2]["nalog_id"] is None and out[2]["vozilo_gb"] == "999"


def test_brza_narudzba_trazi_gb_ili_skladiste():
    db = _db()
    k, _n = _osnova(db)
    with pytest.raises(HTTPException) as e:
        _brza(db, k, [{"naziv": "Pločice", "kolicina": 1}])
    assert e.value.status_code == 400
    with pytest.raises(HTTPException):
        _brza(db, k, [{"naziv": "Pločice", "kolicina": 1, "gb": "174"}], nacin="golub")


def test_djelomicno_pa_stiglo_kroz_dvije_primke():
    from app.routers.primke import kreiraj, obrisi
    db = _db()
    k, _n = _osnova(db)
    nar = _brza(db, k, [{"naziv": "Akumulator 240Ah", "kolicina": 4, "gb": "174"}])[0]
    p1 = kreiraj(PrimkaCreate(dobavljac="CIAK", stavke=[{"artikl": "AKUM 240AH", "kolicina": 1,
                 "za": [{"gb": "174", "kolicina": 1, "narudzba_id": nar["id"]}]}]), korisnik=k, db=db)
    n = db.get(NarudzbaDio, nar["id"])
    assert n.status == "djelomicno" and n.kolicina_stiglo == 1 and n.stiglo is None
    kreiraj(PrimkaCreate(dobavljac="CIAK", stavke=[{"artikl": "AKUM 240AH", "kolicina": 3,
            "za": [{"gb": "174", "kolicina": 3, "narudzba_id": nar["id"]}]}]), korisnik=k, db=db)
    db.refresh(n)
    assert n.status == "stiglo" and n.kolicina_stiglo == 4 and n.stiglo
    obrisi(p1.id, _=None, db=db)            # prva primka obrisana → opet djelomično (3 od 4)
    db.refresh(n)
    assert n.status == "djelomicno" and n.kolicina_stiglo == 3


def test_narudzba_za_skladiste_na_primci_ostaje_skladiste():
    from app.routers.primke import kreiraj
    db = _db()
    k, _n = _osnova(db)
    nar = _brza(db, k, [{"naziv": "Filter zraka", "kolicina": 2, "skladiste": True}])[0]
    p = kreiraj(PrimkaCreate(dobavljac="FRENUM", stavke=[{"artikl": "Filter zraka (A140460)", "kolicina": 2,
                "za": [{"gb": "174", "kolicina": 2, "narudzba_id": nar["id"]}]}]), korisnik=k, db=db)
    z = p.stavke[0]["za"][0]
    assert z["skladiste"] is True and z["gb"] is None
    assert db.get(NarudzbaDio, nar["id"]).status == "stiglo"


def test_prijedlog_spajanja():
    db = _db()
    k, _n = _osnova(db)
    a = _brza(db, k, [{"naziv": "Disk pločice prednje", "kataloski": "13.0460-2796.2", "kolicina": 2, "gb": "174"}])[0]
    b = _brza(db, k, [{"naziv": "Disk pločice prednje", "kataloski": "13.0460-2796.2", "kolicina": 2, "gb": "201"}])[0]
    c = _brza(db, k, [{"naziv": "Filter zraka", "kolicina": 1, "skladiste": True, "sifra": 27569}],
              dobavljac="FRENUM d.o.o.", sifra=75)[0]
    _brza(db, k, [{"naziv": "Brisač 650 mm", "kolicina": 2, "gb": "174"}])
    p = nr.SpajanjeIn(dobavljac="CIAK TRUCK D.O.O.", dobavljac_sifra=1050, stavke=[
        nr.SpajanjeStavka(artikl="Disk pločice (13.0460-2796.2)", kolicina=4),
        nr.SpajanjeStavka(artikl="Ulje Pantherol 20L", kolicina=1),
    ])
    out = nr.prijedlog_spajanja(p, _=None, db=db)
    assert sorted((x["idx"], x["narudzba_id"], x["kolicina"], x["gb"]) for x in out) == [
        (0, a["id"], 2, "174"), (0, b["id"], 2, "201")]
    assert all(x["sigurno"] and "kataloški" in x["razlog"] for x in out)
    # Druga otpremnica (FRENUM, ista šifra) → narudžba za skladište
    out2 = nr.prijedlog_spajanja(nr.SpajanjeIn(dobavljac="FRENUM d.o.o.-poslovnica Vrbovec", dobavljac_sifra=75, stavke=[
        nr.SpajanjeStavka(artikl="Filter zraka", kolicina=1, sifra=27569)]), _=None, db=db)
    assert [(x["narudzba_id"], x["skladiste"]) for x in out2] == [(c["id"], True)]


def test_podsjetnik_kasni_samo_skladistaru(monkeypatch):
    from app import narudzbe_kasni as nk
    db = _db()
    k, _n = _osnova(db)
    _brza(db, k, [{"naziv": "Pločice", "kolicina": 2, "gb": "174"}], rok=date(2026, 12, 4))
    _brza(db, k, [{"naziv": "Filter", "kolicina": 1, "skladiste": True}], rok=date(2026, 12, 20))   # nije kasno
    # drugi skladištar ima engleski; mehaničar ne smije dobiti ništa
    db.add_all([Korisnik(ime="Sk2", korisnicko_ime="sk2", lozinka_hash="x", uloga=Uloga.skladistar, jezik="en"),
                Korisnik(ime="Meh", korisnicko_ime="meh", lozinka_hash="x", uloga=Uloga.radnik)])
    db.commit()
    poslano = []
    monkeypatch.setattr(nk, "obavijesti_korisnika",
                        lambda db, kid, naslov, tijelo, url="/": poslano.append((kid, naslov, tijelo)))
    pon = datetime(2026, 12, 7, 9, 0)
    assert nk._tik(db, hr=pon) == 1
    po_imenu = {db.get(Korisnik, kid).korisnicko_ime: (n, t) for kid, n, t in poslano}
    assert set(po_imenu) == {"sk", "sk2"}
    assert po_imenu["sk"] == ("Narudžba kasni", "Kasni: 2× Pločice (GB 174) od CIAK TRUCK D.O.O. — 3 dana. Zovi dobavljača.")
    assert po_imenu["sk2"] == ("Order is late", "Late: 2× Pločice (GB 174) from CIAK TRUCK D.O.O. — 3 days. Call the supplier.")
    assert nk._tik(db, hr=pon) == 0                       # isti dan samo jednom
    assert nk._tik(db, hr=datetime(2026, 12, 8, 7, 0)) == 0   # prije 8 h ništa
    assert nk._tik(db, hr=datetime(2026, 12, 8, 8, 5)) == 1   # sutra opet
    assert nk._tik(db, hr=datetime(2026, 12, 13, 9, 0)) == 0  # nedjelja ništa


def test_prijedlozi_po_gb_i_povijesti():
    from app.routers.primke import kreiraj
    db = _db()
    k, _n = _osnova(db)
    kreiraj(PrimkaCreate(dobavljac="CIAK", stavke=[{"artikl": "SET ČELJUSTI (9524BFT)", "kolicina": 1, "sifra": 4458,
            "za": [{"gb": "174", "kolicina": 1}]}]), korisnik=k, db=db)
    for _ in range(2):
        kreiraj(PrimkaCreate(dobavljac="FRENUM", stavke=[{"artikl": "Filter zraka (A140460)", "kolicina": 1, "sifra": 27569,
                "za": [{"skladiste": True, "kolicina": 1}]}]), korisnik=k, db=db)
    out = nr.prijedlozi(gb="174", _=None, db=db)
    assert out[0]["naziv"] == "SET ČELJUSTI" and out[0]["za_gb"] and out[0]["kataloski"] == "9524BFT"
    assert any(x["sifra"] == 27569 and not x["za_gb"] for x in out)


def test_prijedlozi_dobavljac_cijena_kolicina_i_isti_model():
    from app.models import RegistarVozila
    from app.routers.primke import kreiraj
    db = _db()
    k, _n = _osnova(db)
    db.add_all([RegistarVozila(gb="174", vozilo="VOLVO FH 460"), RegistarVozila(gb="438", vozilo="VOLVO FH 460"),
                RegistarVozila(gb="500", vozilo="MAN TGX")])
    db.commit()
    # Za 174: dvaput pločice (stari dobavljač pa novi, nova cijena), uobičajeno 2 kom
    kreiraj(PrimkaCreate(dobavljac="CIAK", dobavljac_sifra=1050, datum=date(2026, 10, 1), stavke=[
        {"artikl": "Pločice prednje (29087)", "kolicina": 2, "cijena": 80, "sifra": 111, "za": [{"gb": "174", "kolicina": 2}]}]),
        korisnik=k, db=db)
    kreiraj(PrimkaCreate(dobavljac="FRENUM", dobavljac_sifra=2000, datum=date(2026, 11, 20), stavke=[
        {"artikl": "Pločice prednje (29087)", "kolicina": 2, "cijena": 85.5, "sifra": 111, "za": [{"gb": "174", "kolicina": 2}]}]),
        korisnik=k, db=db)
    # Za 438 (isti model): remen; za 500 (drugi model): žarulja
    kreiraj(PrimkaCreate(dobavljac="CIAK", stavke=[
        {"artikl": "Remen (8PK1200)", "kolicina": 1, "cijena": 30, "za": [{"gb": "438", "kolicina": 1}]},
        {"artikl": "Žarulja H7", "kolicina": 1, "za": [{"gb": "500", "kolicina": 1}]}]), korisnik=k, db=db)
    out = nr.prijedlozi(gb="0174", _=None, db=db)
    p = out[0]
    assert p["izvor"] == "gb" and p["sifra"] == 111 and p["puta"] == 2
    assert p["dobavljac"] == "FRENUM" and p["dobavljac_sifra"] == 2000 and p["cijena"] == 85.5 and p["kolicina"] == 2
    model = [x for x in out if x["izvor"] == "model"]
    assert [x["naziv"] for x in model] == ["Remen"] and model[0]["model"] == "VOLVO FH 460"
    assert not any(x["naziv"] == "Žarulja H7" and x["izvor"] == "model" for x in out)


def test_prijedlozi_skladiste_top30_i_trazilica():
    from app.routers.primke import kreiraj
    db = _db()
    k, _n = _osnova(db)
    for i in range(35):
        kreiraj(PrimkaCreate(dobavljac="ADRIA", stavke=[
            {"artikl": f"Potrošni {i:02d}", "kolicina": 5, "za": [{"skladiste": True, "kolicina": 5}]}]), korisnik=k, db=db)
    for _ in range(3):
        kreiraj(PrimkaCreate(dobavljac="ADRIA", stavke=[
            {"artikl": "WD-40 sprej", "kolicina": 12, "cijena": 4.2, "za": [{"skladiste": True, "kolicina": 12}]}]), korisnik=k, db=db)
    out = nr.prijedlozi(gb="", _=None, db=db)
    assert len(out) == 30 and out[0]["naziv"] == "WD-40 sprej" and out[0]["kolicina"] == 12
    assert all(x["izvor"] == "skladiste" for x in out)
    # Tražilica: povijest (bez Aprossa u testu) s dobavljačem i cijenom; ista stavka samo jednom
    tr = nr.artikli_trazi(q="wd 40", _=None, db=db)
    assert len(tr) == 1 and tr[0]["dobavljac"] == "ADRIA" and tr[0]["cijena"] == 4.2 and tr[0]["puta"] == 3
    assert nr.artikli_trazi(q="w", _=None, db=db) == []
