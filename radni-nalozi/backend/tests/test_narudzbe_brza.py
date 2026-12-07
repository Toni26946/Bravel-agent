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


def _posao(db, vozilo, kat, opis, k, status=None):
    from app.models import Operacija, StatusNaloga, Zadatak
    n = Nalog(broj=f"RN-{vozilo.gb}-{db.query(Nalog).count() + 1}", vozilo_id=vozilo.id, naslov=kat, kreirao_id=k.id,
              status=status or StatusNaloga.u_radu)
    db.add(n); db.commit()
    o = Operacija(nalog_id=n.id, kategorija=kat)
    db.add(o); db.commit()
    z = Zadatak(operacija_id=o.id, opis=opis)
    db.add(z); db.commit()
    return n, z


def _dio(db, k, n, z, naziv, kol=1, sifra=None):
    d = NarudzbaDio(nalog_id=n.id, zadatak_id=z.id if z else None, vozilo_gb=n.vozilo.gb, naziv=naziv, kolicina=kol,
                    sifra=sifra, status="stiglo", trazio_id=k.id)
    db.add(d); db.commit()


def _kocnice(db):
    from app.models import RegistarVozila, StatusNaloga
    from app.routers.primke import kreiraj
    k, _n = _osnova(db)
    v174 = db.query(Vozilo).filter_by(gb="174").one()
    v438, v500 = Vozilo(gb="438"), Vozilo(gb="500")
    db.add_all([v438, v500, RegistarVozila(gb="174", vozilo="VOLVO FH 460"), RegistarVozila(gb="438", vozilo="VOLVO FH 460"),
                RegistarVozila(gb="500", vozilo="MAN TGX")])
    db.commit()
    # prije na 174: kočnice 1. osovina → pločice + 2 diska; motor → filter ulja
    n1, z1 = _posao(db, v174, "KOČNICE", "1. osovina zamjena pločica i diskova", k, StatusNaloga.zatvoren)
    _dio(db, k, n1, z1, "Disk pločice", 1, 1105)
    _dio(db, k, n1, z1, "Kočioni disk", 2)
    n2, z2 = _posao(db, v174, "MOTOR", "zamjena filtera ulja i ulja", k, StatusNaloga.zatvoren)
    _dio(db, k, n2, z2, "Filter ulja", 1)
    # isti model (438): pločice + senzor istrošenosti
    n3, z3 = _posao(db, v438, "KOČNICE", "zamjena pločica 2. osovina", k, StatusNaloga.zatvoren)
    _dio(db, k, n3, z3, "Senzor istrošenosti pločica", 2)
    # primka: dobavljač i cijena pločica
    kreiraj(PrimkaCreate(dobavljac="CIAK TRUCK D.O.O.", dobavljac_sifra=1050, stavke=[
        {"artikl": "Disk pločice (GDB1583)", "kolicina": 1, "cijena": 60.57, "sifra": 1105, "za": [{"gb": "174", "kolicina": 1}]}]),
        korisnik=k, db=db)
    # sad otvoreno na 174
    n4, z4 = _posao(db, v174, "KOČNICE", "KOČNICE 1. OSOVINA zamjena pločica i diskova", k)
    return k, n4, z4


def test_prijedlozi_po_operaciji_ne_sve_za_gb():
    db = _db()
    k, n4, z4 = _kocnice(db)
    assert nr.prijedlozi(gb="174", _=None, db=db) == []           # bez posla → ništa (prvo posao)
    out = nr.prijedlozi(gb="174", zadatak_id=z4.id, ai=0, _=None, db=db)
    nazivi = [x["naziv"] for x in out]
    assert "Filter ulja" not in nazivi                              # drugi posao na istom GB-u
    assert nazivi[:2] == ["Disk pločice", "Kočioni disk"] or set(nazivi[:2]) == {"Disk pločice", "Kočioni disk"}
    pl = next(x for x in out if x["naziv"] == "Disk pločice")
    assert pl["izvor"] == "gb" and pl["dobavljac"] == "CIAK TRUCK D.O.O." and pl["cijena"] == 60.57
    assert next(x for x in out if x["naziv"] == "Kočioni disk")["kolicina"] == 2
    sen = next(x for x in out if x["naziv"] == "Senzor istrošenosti pločica")
    assert sen["izvor"] == "model" and sen["model"] == "VOLVO FH 460"
    assert len(out) <= 8
    # upisan opis posla (bez naloga) radi isto
    assert "Disk pločice" in [x["naziv"] for x in nr.prijedlozi(gb="174", opis="pločice prednje", ai=0, _=None, db=db)]


def test_prijedlozi_ai_kad_nema_povijesti(monkeypatch):
    from app import ai
    db = _db()
    k, _n4, _z4 = _kocnice(db)
    v = db.query(Vozilo).filter_by(gb="500").one()
    _n, z = _posao(db, v, "OVJES", "zamjena zračnog jastuka straga", k)
    nr._AI_KES.clear()
    pozvano = []
    monkeypatch.setattr(ai, "ai_dostupan", lambda: True)
    monkeypatch.setattr(ai, "predlozi_dijelove", lambda posao, vozilo=None: pozvano.append((posao, vozilo)) or [
        {"naziv": "Zračni jastuk", "trazi": ["jastuk"], "kolicina": 2}, {"naziv": "Disk pločice", "trazi": ["ploc"]}])
    out = nr.prijedlozi(zadatak_id=z.id, _=None, db=db)
    assert pozvano and "jastuk" in pozvano[0][0].lower() and pozvano[0][1] == "MAN TGX"
    assert out[0]["naziv"] == "Zračni jastuk" and out[0]["izvor"] == "ai" and out[0]["kolicina"] == 2
    assert out[1]["sifra"] == 1105 and out[1]["izvor"] == "ai"     # povezano s artiklom iz povijesti
    nr.prijedlozi(zadatak_id=z.id, _=None, db=db)
    assert len(pozvano) == 1                                        # isti posao → iz keša


def test_otvorene_operacije_i_brza_za_posao():
    db = _db()
    k, n4, z4 = _kocnice(db)
    ops = nr.otvorene_operacije(gb="0174", _=None, db=db)
    assert [o["zadatak_id"] for o in ops if o["kategorija"] == "KOČNICE"] == [z4.id]   # zatvoreni nalozi ne
    out = _brza(db, k, [{"naziv": "Disk pločice", "sifra": 1105, "kolicina": 1, "zadatak_id": z4.id}])
    d = db.get(NarudzbaDio, out[0]["id"])
    assert d.zadatak_id == z4.id and d.nalog_id == n4.id and d.vozilo_gb == "174"
    with pytest.raises(HTTPException):
        _brza(db, k, [{"naziv": "X", "gb": "438", "zadatak_id": z4.id}])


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


def test_dio_s_naloga_vise_operacija_ide_svojoj_operaciji():
    """Izdatnica bez zadatka na nalogu s više operacija: dio se pripisuje operaciji kojoj
    odgovara po nazivu (pločice → kočnice), ne svima (bio je šum: tekućina uz elektriku)."""
    from app.models import Izdatnica, Operacija, StatusNaloga, Zadatak
    db = _db()
    k, _n = _osnova(db)
    v = Vozilo(gb="500")
    db.add(v); db.commit()
    n = Nalog(broj="RN-500", vozilo_id=v.id, naslov="Servis", kreirao_id=k.id, status=StatusNaloga.zatvoren)
    db.add(n); db.commit()
    for kat, opis in (("ELEKTRIKA", "popravak svjetala, žarulje"), ("KOČNICE", "zamjena pločica")):
        o = Operacija(nalog_id=n.id, kategorija=kat)
        db.add(o); db.commit()
        db.add(Zadatak(operacija_id=o.id, opis=opis)); db.commit()
    for naziv in ("Žarulja H7", "Disk pločice"):
        db.add(Izdatnica(nalog_id=n.id, vozilo_gb="500", artikl_naziv=naziv, kolicina=1, kreirao_id=k.id))
    db.commit()
    nazivi = [x["naziv"] for x in nr.prijedlozi(gb="500", opis="ELEKTRIKA popravak svjetala", ai=0, _=None, db=db)]
    assert nazivi == ["Žarulja H7"]
    nazivi = [x["naziv"] for x in nr.prijedlozi(gb="500", opis="kočnice zamjena pločica", ai=0, _=None, db=db)]
    assert nazivi == ["Disk pločice"]
    # sama ista skupina poslova (bez poklapanja opisa) nije dovoljna
    assert nr.prijedlozi(gb="500", opis="ELEKTRIKA radio ne radi", ai=0, _=None, db=db) == []


def test_nevezan_dio_na_nalogu_s_jednom_operacijom_ne_ide_tudjem_poslu():
    """Lambda sonda izdana na nalogu čija je jedina operacija ELEKTRIKA ne nudi se uz elektriku;
    lampa (naziv odgovara poslu) se nudi. Dijelovi s istog naloga se ne nude ponovno."""
    from app.models import Izdatnica, StatusNaloga
    db = _db()
    k, _n = _osnova(db)
    v = Vozilo(gb="97")
    db.add(v); db.commit()
    n, _z = _posao(db, v, "ELEKTRIKA", "kontrola instalacije, zadnje lampe ne rade", k, StatusNaloga.zatvoren)
    for naziv in ("Lambda sonda", "Lampa gabaritna LED"):
        db.add(Izdatnica(nalog_id=n.id, vozilo_gb="97", artikl_naziv=naziv, kolicina=1, kreirao_id=k.id))
    db.commit()
    n2, z2 = _posao(db, v, "ELEKTRIKA", "zadnje lampe ne rade", k)
    assert [x["naziv"] for x in nr.prijedlozi(zadatak_id=z2.id, ai=0, _=None, db=db)] == ["Lampa gabaritna LED"]
    db.add(Izdatnica(nalog_id=n2.id, vozilo_gb="97", artikl_naziv="Lampa stop", kolicina=1, kreirao_id=k.id))
    db.commit()
    assert "Lampa stop" not in [x["naziv"] for x in nr.prijedlozi(zadatak_id=z2.id, ai=0, _=None, db=db)]


def test_korijen_rijeci_padezi():
    """„lampa”, „lampe” i „lampama” su ista riječ; „pločice”/„pločica” isto."""
    assert nr._rijeci_posla("zadnjim lampama") & nr._rijeci_posla("Lampa gabaritna LED")
    assert nr._rijeci_posla("zamjena pločica") & nr._rijeci_posla("Pločice kočnice")
