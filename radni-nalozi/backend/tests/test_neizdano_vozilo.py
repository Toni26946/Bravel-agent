"""Na koje je vozilo / nalog dio vjerojatno otišao (15.12.2026.): kandidati uz stavke bez GB-a.

Kandidat je SAMO naznaka i nikad ne postaje ✅ „nalog" prijedlog; skladištar vozilo potvrđuje sam, a
razduženje ide na TOČNO taj nalog. Stroga pravila (15.12.2026.): marka dijela = marka vozila, najviše JEDNO
vozilo i samo kad je jednoznačno najbolje — bolje bez prijedloga nego krivo vozilo."""
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_neizdano import _db, _primka, _st  # noqa: E402

from app import neizdano as NZ  # noqa: E402
from app import neizdano_vozilo as NV  # noqa: E402
from app.models import Izdatnica, Nalog, NeizdanoPrijedlog, Operacija, StatusNaloga, Vozilo, Zadatak  # noqa: E402
from app.neizdano_prijedlozi import predlozi  # noqa: E402
from app.routers import za_potvrdu as ZP  # noqa: E402

DANAS = date(2026, 12, 15)


@pytest.fixture(autouse=True)
def _bez_aprossa(monkeypatch):
    monkeypatch.setattr(NZ, "_apross_stanje", lambda db: None)


def _nalog(id_, gb, kreiran, kraj=None, tekst=("kocnice", "zamjena celjusti"), dijelovi=(), izdano=None, narudzbe=(), marka=None):
    return {"id": id_, "broj": f"RN-{id_}", "gb": gb, "status": "u_radu", "kreiran": kreiran, "kraj": kraj, "marka": marka,
            "kategorije": NV.kategorije(" ".join(tekst)), "tokeni": NV.tokeni(" ".join(tekst)),
            "dijelovi_tokeni": NV.tokeni(" ".join(dijelovi)), "narudzbe": list(narudzbe), "izdano": izdano or {}}


def _red(**kw):
    r = {"primka_id": 1, "idx": 0, "datum": "2026-12-10", "dani": 5, "dobavljac": "CIAK", "broj_otpremnice": "1",
         "apross_primka": 5, "artikl": "KOČNA ČELJUST KNORR (AHKBSN7203RC)", "sifra": 100, "jedinica": "kom",
         "primljeno": 1.0, "neizdano": 1.0, "cijena": 300.0, "iznos": 300.0, "za_gb": [], "skladiste": False,
         "izvor": "apross"}
    r.update(kw)
    return r


def test_vrsta_dijela_i_tokeni_bez_dijakritika():
    assert "kocnice" in NV.kategorije("Disk pločice")
    assert "kocnice" in NV.kategorije("KOČNA ČELJUST")
    assert "ulje" in NV.kategorije("ULJE PANTHEROL")
    assert "filteri" in NV.kategorije("Filter goriva")
    assert NV.tokeni("KOČNA ČELJUST KNORR (AHKBSN7203RC)") >= {"kocna", "celjust", "knorr"}


def test_vozilo_u_radioni_i_posao_se_uklapa_daje_kandidata():
    n = _nalog(1, "249", date(2026, 12, 8), None, tekst=("kocnice", "zamjena celjusti"))
    k = NV.kandidati(_red(), [n], DANAS)
    assert len(k) == 1 and k[0]["gb"] == "249" and k[0]["nalog_id"] == 1
    assert "radioni" in k[0]["razlog_hr"] and "workshop" in k[0]["razlog_en"]


def test_samo_vrijeme_bez_sadrzaja_nije_dovoljno():
    n = _nalog(2, "300", date(2026, 12, 8), None, tekst=("limarija", "lakiranje"))
    assert NV.kandidati(_red(), [n], DANAS) == []


def test_nalog_zavrsen_prije_primke_ili_otvoren_puno_kasnije_ne_dolazi_u_obzir():
    zavrsen = _nalog(3, "1", date(2026, 11, 1), date(2026, 11, 20))
    kasni = _nalog(4, "2", date(2027, 1, 20), None)
    assert NV.kandidati(_red(), [zavrsen, kasni], DANAS) == []


def test_ista_sifra_vec_izdana_na_nalogu_smanjuje_bodove():
    bez = _nalog(5, "10", date(2026, 12, 8), None)
    s_izd = _nalog(6, "11", date(2026, 12, 8), None, izdano={100: 1.0})
    k = NV.kandidati(_red(), [bez, s_izd], DANAS)
    assert [x["gb"] for x in k] == ["10"]       # drugi pada ispod praga


def test_samo_spominjanje_naziva_bez_vrste_posla_nije_dovoljno():
    # „vozilo u radioni + naziv se spominje" (4 boda) je na povijesti pogodilo 1 od 9 → ne nudi se
    n = _nalog(7, "20", date(2026, 12, 8), None, tekst=("celjust knorr",))
    assert NV.kategorije("celjust knorr") == {"kocnice"}      # „čeljust" je i vrsta posla → ovdje ima kandidata
    n2 = _nalog(8, "21", date(2026, 12, 8), None, tekst=("knorr",))
    assert NV.kandidati(_red(), [n2], DANAS) == []
    assert len(NV.kandidati(_red(), [n], DANAS)) == 1


def test_najvise_jedan_kandidat_i_isto_vozilo_samo_jednom():
    nal = [_nalog(10, "7", date(2026, 12, 8), None, tekst=("kocnice", "celjust knorr"), narudzbe=[{"sifra": 100, "tokeni": set()}]),
           _nalog(11, "7", date(2026, 12, 9), None, tekst=("kocnice", "celjust"))]
    nal += [_nalog(20 + i, str(50 + i), date(2026, 12, 8), None, tekst=("kocnice", "celjust")) for i in range(5)]
    k = NV.kandidati(_red(), nal, DANAS)
    assert len(k) == 1 and k[0]["gb"] == "7" and k[0]["nalog_id"] == 10 and k[0]["razmak"] >= 1


def test_izjednacena_vozila_ne_daju_nijedan_prijedlog():
    nal = [_nalog(40, "60", date(2026, 12, 8), None), _nalog(41, "61", date(2026, 12, 8), None)]
    assert NV.kandidati(_red(), nal, DANAS) == []       # bolje ništa nego krivo vozilo
    assert len(NV.kandidati(_red(), nal[:1], DANAS)) == 1


def test_marka_dijela_iz_naziva_i_kataloskog_broja():
    assert NV.marke_dijela("TURBINA MOTORA MAN (D2066/D2866)") == {"MAN"}
    assert NV.marke_dijela("KAMERA (8163730693-OEMAN)") == {"MAN"}
    assert NV.marke_dijela("REMEN KANALNI (A4719935896-OEMER)") == {"MERCEDES"}
    assert NV.marke_dijela("ULJE VOLVO (VOL0004-OEVOL)") == {"VOLVO"}
    assert NV.marke_dijela("VENTIL PODEŠAVANJA VOLANA MB") == {"MERCEDES"}
    assert NV.marke_dijela("FILTER ULJA MANN (W 962)") == set()         # MANN nije MAN
    assert NV.marke_dijela("KOČNA ČELJUST KNORR (AHKBSN7203RC)") == set()
    assert NV.marka_vozila("MAN TGS 26.440 6X4 BL") == "MAN"
    assert NV.marka_vozila("ACTROS MERCEDES ACTROS 963") == "MERCEDES"
    assert NV.marka_vozila("IVECO-ŠUMAR STRALIS AS 26") == "IVECO"
    assert NV.marka_vozila("SEMITRAILER KRONE") is None and NV.marka_vozila("") is None


def test_dio_s_markom_ne_ide_na_vozilo_druge_ili_nepoznate_marke():
    red = _red(artikl="KOČNA ČELJUST MAN (81508046635-OEMAN)")
    daf = _nalog(50, "403", date(2026, 12, 8), None, marka="DAF")
    prikolica = _nalog(51, "225", date(2026, 12, 8), None, marka=None)
    man = _nalog(52, "364", date(2026, 12, 8), None, marka="MAN")
    assert NV.kandidati(red, [daf, prikolica], DANAS) == []
    k = NV.kandidati(red, [daf, prikolica, man], DANAS)
    assert [x["gb"] for x in k] == ["364"] and "MAN" in k[0]["razlog_hr"] and "MAN" in k[0]["razlog_en"]
    # dio bez marke nije ograničen markom vozila
    assert [x["gb"] for x in NV.kandidati(_red(), [daf], DANAS)] == ["403"]


def test_narudzba_i_ugradjeni_dio_podizu_bodove():
    n = _nalog(30, "12", date(2026, 12, 8), None, tekst=("elektrika",), dijelovi=("celjust knorr",),
               narudzbe=[{"sifra": 100, "tokeni": NV.tokeni("celjust")}])
    o = NV.ocijeni(_red(), n, DANAS)
    assert o and o[0] >= NV.MIN_VISOKA


def test_kandidati_nikad_ne_postaju_nalog_prijedlog_nego_naznaka_u_tekstu():
    n = _nalog(1, "249", date(2026, 12, 8), None, tekst=("kocnice", "celjust knorr"))
    primke = {1: {"datum": date(2026, 12, 10), "stavke": [{"za": []}]}}
    p = predlozi([_red()], primke, {}, vozilo={"nalozi": [n], "danas": DANAS})[0]
    assert p["vrsta"] != "nalog" and p["razlog"] == "skupo_bez_namjene"
    assert p["kandidati"][0]["gb"] == "249"
    assert "Mogući nalog: GB 249 (RN-1)" in p["tekst"] and "Possible order: GB 249 (RN-1)" in p["tekst_en"]
    # bez konteksta (probni račun samoučenja) prijedlog je kao prije
    bez = predlozi([_red()], primke, {})[0]
    assert "kandidati" not in bez and "Mogući nalog" not in bez["tekst"]


def test_stavka_s_gb_na_primki_ne_dobiva_kandidate():
    n = _nalog(1, "249", date(2026, 12, 8), None)
    st = {"za": [{"gb": "9", "skladiste": False, "kolicina": 1}]}
    primke = {1: {"datum": date(2026, 12, 10), "stavke": [st]}}
    p = predlozi([_red(za_gb=["9"])], primke, {}, vozilo={"nalozi": [n], "danas": DANAS})[0]
    assert "kandidati" not in p


def _scena():
    """Vozilo 438: STARIJI nalog (gotov, vozilo bilo u radioni kad je dio stigao, kočnice) i NOVIJI otvoren nalog."""
    db, k = _db()
    v = Vozilo(gb="438")
    db.add(v)
    db.commit()
    sad = datetime.now(timezone.utc)
    stari = Nalog(broj="RN-A", vozilo_id=v.id, naslov="438", kreirao_id=k.id, status=StatusNaloga.zatvoren,
                  kreiran=sad - timedelta(days=20), zatvoren=sad - timedelta(days=2))   # otvoren puno prije dolaska dijela
    novi = Nalog(broj="RN-B", vozilo_id=v.id, naslov="438", kreirao_id=k.id, status=StatusNaloga.otvoren,
                 kreiran=sad - timedelta(hours=2))
    db.add_all([stari, novi])
    db.commit()
    op = Operacija(nalog_id=stari.id, kategorija="KOČNICE")
    db.add(op)
    db.commit()
    db.add(Zadatak(operacija_id=op.id, opis="zamjena kočnih čeljusti"))
    db.commit()
    p = _primka(db, k, date.today() - timedelta(days=3),
                [_st("KOČNA ČELJUST KNORR (AHKBSN7203RC)", 1, 300.0, sifra=100)], apross=5)
    return db, k, stari, novi, p


def test_pogadjanje_vozila_se_ne_pokazuje_skladistarima():
    """Toni 15.12.2026.: prijedlog „moguće je ugrađeno na GB…" je ugašen — ni kandidata ni teksta."""
    db, k, stari, novi, p = _scena()
    ZP.sinkroniziraj(db)
    pr = db.query(NeizdanoPrijedlog).one()
    assert pr.vrsta != "nalog" and not pr.kandidati
    assert "Mogući nalog" not in pr.tekst and "Possible order" not in (pr.tekst_en or "")
    izlaz = ZP.popis(stanje="ceka", vrsta="", pouzdanost="", limit=50, _=k, db=db)["stavke"][0]
    assert izlaz["kandidati"] == []


def test_sinkronizacija_sprema_kandidate_kad_je_pogadjanje_ukljuceno(monkeypatch):
    from app import neizdano_prijedlozi
    monkeypatch.setattr(neizdano_prijedlozi, "PRIJEDLOG_VOZILA", True)
    db, k, stari, novi, p = _scena()
    ZP.sinkroniziraj(db)
    pr = db.query(NeizdanoPrijedlog).one()
    assert pr.vrsta != "nalog" and pr.kandidati
    izlaz = ZP.popis(stanje="ceka", vrsta="", pouzdanost="", limit=50, _=k, db=db)["stavke"][0]
    assert [x["nalog_broj"] for x in izlaz["kandidati"]] == ["RN-A"] and izlaz["kandidati"][0]["gb"] == "438"


def test_odabir_kandidata_razduzuje_na_tocno_taj_nalog_a_ne_na_najnoviji_otvoreni():
    db, k, stari, novi, p = _scena()
    stari.status = StatusNaloga.gotov          # odabrani nalog još nije zatvoren
    db.commit()
    ZP.sinkroniziraj(db)
    pr = db.query(NeizdanoPrijedlog).one()
    ZP.ispravi(pr.id, ZP.IspravakIn(vrsta="nalog", gb="438", nalog_id=stari.id), k, db)
    izd = db.query(Izdatnica).one()
    assert izd.nalog_id == stari.id and izd.kolicina == 1 and izd.primka_id == p.id
    db.refresh(pr)
    assert pr.stanje == "ispravljeno" and pr.odluka_vrsta == "nalog" and pr.provjera == "provjereno"


def test_odabrani_nalog_je_zatvoren_pa_dio_ide_bez_naloga_a_ne_na_drugi_nalog():
    """Toni 17.12.2026.: nema razduživanja na zatvoreni nalog — izdatnica samo uz GB (čeka slanje)."""
    db, k, stari, novi, p = _scena()
    ZP.sinkroniziraj(db)
    pr = db.query(NeizdanoPrijedlog).one()
    ZP.ispravi(pr.id, ZP.IspravakIn(vrsta="nalog", gb="438", nalog_id=stari.id), k, db)
    izd = db.query(Izdatnica).one()
    assert izd.nalog_id is None and izd.vozilo_gb == "438" and izd.kolicina == 1 and izd.primka_id == p.id
    db.refresh(pr)
    assert pr.provjera == "provjereno" and "bez naloga" in pr.provjera_hr


def test_nalog_id_drugog_vozila_se_ignorira_i_ostaje_nalog_tog_gb():
    db, k, stari, novi, p = _scena()
    v2 = Vozilo(gb="999")
    db.add(v2)
    db.commit()
    tudji = Nalog(broj="RN-X", vozilo_id=v2.id, naslov="999", kreirao_id=k.id)
    db.add(tudji)
    db.commit()
    ZP.sinkroniziraj(db)
    pr = db.query(NeizdanoPrijedlog).one()
    ZP.ispravi(pr.id, ZP.IspravakIn(vrsta="nalog", gb="438", nalog_id=tudji.id), k, db)
    assert db.query(Izdatnica).one().nalog_id == novi.id        # zadani nalog nije od tog GB-a → najnoviji otvoreni


def test_na_polici_je_jednim_dodirom_nista_ne_razduzuje():
    db, k, stari, novi, p = _scena()
    ZP.sinkroniziraj(db)
    pr = db.query(NeizdanoPrijedlog).one()
    ZP.ispravi(pr.id, ZP.IspravakIn(vrsta="polica"), k, db)
    assert db.query(Izdatnica).count() == 0
    db.refresh(pr)
    assert pr.stanje == "ispravljeno" and pr.odluka_vrsta == "polica"
