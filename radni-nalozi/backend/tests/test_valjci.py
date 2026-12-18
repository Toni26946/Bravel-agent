"""Valjci preko aplikacije: vozila → shema osovina → mjerenje ide na odabranu osovinu →
operacije u nalogu samo za osovine koje nisu dobre."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Nalog, RegistarVozila, StatusNaloga, Uloga, Vozilo
from app.routers import cartec, valjci
from app.routers.cartec import MjerenjeIn, OdobriIn, PrijavaIn

cartec._UPOZORENJE_U_POZADINI = False


def test_upozorenje_kad_valjci_rade_bez_vozila(monkeypatch):
    db = _db()
    vod, tok = _okolina(db)
    db.add_all([Korisnik(ime="Azinović Zvonimir", korisnicko_ime="zvonimir.azinovic", lozinka_hash="x", uloga=Uloga.poslovodja),
                Korisnik(ime="Dominik Bahal", korisnicko_ime="dominik.bahal", lozinka_hash="x", uloga=Uloga.poslovodja)])
    db.commit()
    poslano = []
    monkeypatch.setattr(cartec, "_wa_tekst", lambda k, poruka: poslano.append((k.korisnicko_ime, poruka)) or {"poslano": True})
    u = cartec.UzivoIn(l=100, d=100, max_l=0, max_d=0, faza="BrakeStartUp")
    cartec.primi_uzivo(u, x_cartec_token=tok, db=db)
    assert sorted(x[0] for x in poslano) == ["dominik.bahal", "toni", "zvonimir.azinovic"]
    assert "bravel-valjci.fly.dev" in poslano[0][1]
    cartec.primi_uzivo(u, x_cartec_token=tok, db=db)          # unutar 15 min — ne opet
    _koci(db, tok, 500, 500)
    assert len(poslano) == 3
    [z] = cartec.upozorenja(limit=10, db=db, k=vod)
    assert "Dominik Bahal: poslano" in z["rezultat"] and z["test_id"]   # zapisano, s testom
    # S upisanim vozilom u aplikaciji — nema upozorenja.
    from app.models import ValjciUpozorenje
    db.query(ValjciUpozorenje).delete()
    db.commit()
    valjci.nova_sesija(valjci.SesijaIn(kamion_gb="425"), db=db, k=vod)
    cartec.primi_uzivo(u, x_cartec_token=tok, db=db)
    assert len(poslano) == 3


def test_upozorenje_u_pozadini_nakon_zatvorene_sesije(monkeypatch):
    """Kvar 20.–22.11.2026.: nit je čitala istekli ORM objekt nakon zatvaranja sesije i tiho umrla."""
    import threading
    db = _db()
    vod, tok = _okolina(db)
    db.add(Korisnik(ime="Dominik Bahal", korisnicko_ime="dominik.bahal", lozinka_hash="x", uloga=Uloga.poslovodja))
    db.commit()
    poslano, niti = [], []
    monkeypatch.setattr(cartec, "_wa_tekst", lambda k, poruka: poslano.append(k.ime) or {"poslano": True})

    class Nit:   # pokreni tek nakon što se sesija zahtjeva zatvori (kao u produkciji)
        def __init__(self, target, daemon=None):
            niti.append(target)

        def start(self):
            pass

    monkeypatch.setattr(threading, "Thread", Nit)
    monkeypatch.setattr(cartec, "_UPOZORENJE_U_POZADINI", True)
    assert cartec.upozori_bez_vozila(db, db.get(cartec.CartecUredjaj, 1))
    db.close()
    import app.database as baza
    monkeypatch.setattr(baza, "SessionLocal", lambda: _db())
    niti[0]()
    assert sorted(poslano) == ["Dominik Bahal", "Toni"]


def test_ekran_upozorenje_i_gb_na_valjcima(monkeypatch):
    """Toni 25.11.2026.: na Cartecovom ekranu crveno upozorenje dok valjci rade bez
    odabranog vozila, a s odabranim — koji su GB-ovi na valjcima."""
    db = _db()
    vod, tok = _okolina(db)
    monkeypatch.setattr(cartec, "_wa_tekst", lambda k, poruka: {"poslano": True})
    e = cartec.ekran(x_cartec_token=tok, db=db)
    assert e == {"prikaz": True, "upozorenje": False, "vozila": []}        # valjci miruju
    cartec.primi_uzivo(cartec.UzivoIn(l=100, d=100, max_l=0, max_d=0, faza="BrakeStartUp"),
                       x_cartec_token=tok, db=db)
    assert cartec.ekran(x_cartec_token=tok, db=db)["upozorenje"] is True
    s = valjci.nova_sesija(valjci.SesijaIn(kamion_gb="425", prikolica_gb="200"), db=db, k=vod)
    valjci.odabir(s["id"], valjci.OdabirIn(vozilo=1, osovina=1), db=db, k=vod)
    e = cartec.ekran(x_cartec_token=tok, db=db)
    assert e["upozorenje"] is False
    assert [(v["gb"], v["odabrano"]) for v in e["vozila"]] == [("425", False), ("200", True)]
    # Sila uživo stara > 60 s → valjci ne rade, nema upozorenja ni bez vozila.
    valjci.odustani(s["id"], db=db, k=vod)
    u = db.get(cartec.CartecUredjaj, 1)
    u.uzivo_vrijeme = datetime.now(timezone.utc) - timedelta(seconds=90)
    db.commit()
    assert cartec.ekran(x_cartec_token=tok, db=db)["upozorenje"] is False
    monkeypatch.setenv("CARTEC_EKRAN_ISKLJUCEN", "1")
    assert cartec.ekran(x_cartec_token=tok, db=db)["prikaz"] is False


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _okolina(db):
    vod = Korisnik(ime="Toni", korisnicko_ime="toni", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(vod)
    db.add_all([RegistarVozila(gb="425", vrsta="TEGLJAČ", tip="TEGLJAČ"),
                RegistarVozila(gb="200", vrsta="ŠLEPA", tip="ŠLEPA"),
                RegistarVozila(gb="77", vrsta="OSTALO", tip="OSTALO")])
    db.commit()
    tok = cartec.prijava_uredjaja(PrijavaIn(naziv="Valjci"), db=db)["token"]
    cartec.odobri_uredjaj(1, OdobriIn(odobren=True), db=db, _=vod)
    return vod, tok


_n = [0]


def _koci(db, tok, l, d, vrsta="radna", osovina_cartec=1):
    _n[0] += 1
    t = datetime.now(timezone.utc) + timedelta(seconds=_n[0])
    return cartec.primi_mjerenje(MjerenjeIn(sesija="x", osovina=osovina_cartec, vrsta=vrsta, vrijeme=t,
                                            sila_lijevo=l, sila_desno=d, otisak=f"otisak{_n[0]:04d}xx"),
                                 x_cartec_token=tok, db=db)


def test_shema_odabir_i_operacije_samo_za_lose():
    db = _db()
    vod, tok = _okolina(db)
    # Tegljač 425 ima otvoren nalog, poluprikolica 200 nema → otvori se novi.
    v425 = Vozilo(gb="425")
    db.add(v425)
    db.flush()
    stari = Nalog(broj="RN-1", vozilo_id=v425.id, naslov="x", kreirao_id=vod.id, status=StatusNaloga.u_radu)
    db.add(stari)
    db.commit()

    s = valjci.nova_sesija(valjci.SesijaIn(kamion_gb="425", prikolica_gb="200"), db=db, k=vod)
    assert [(v["gb"], v["vrsta"], len(v["osovine"])) for v in s["vozila"]] == [
        ("425", "tegljač", 2), ("200", "poluprikolica", 3)]
    assert s["vozila"][0]["nalog"]["id"] == stari.id and s["vozila"][1]["nalog"]["novi"]
    sid = s["id"]

    # 1. osovina tegljača (odabrana sama): dobra; ponovljeno kočenje prepiše.
    _koci(db, tok, 10000, 9000)
    _koci(db, tok, 10600, 10000, osovina_cartec=3)          # Cartecov broj se ne gleda
    # 2. osovina tegljača: radna loša, pa ručna dobra
    valjci.odabir(sid, valjci.OdabirIn(vozilo=0, osovina=2), db=db, k=vod)
    _koci(db, tok, 6000, 4000)
    valjci.odabir(sid, valjci.OdabirIn(vozilo=0, osovina=2, rucna=True), db=db, k=vod)
    _koci(db, tok, 3000, 2900)
    # Poluprikolica: 1. dobra, 2. ručna loša, 3. ne mjeri se
    valjci.odabir(sid, valjci.OdabirIn(vozilo=1, osovina=1), db=db, k=vod)
    _koci(db, tok, 5000, 5000)
    valjci.odabir(sid, valjci.OdabirIn(vozilo=1, osovina=2, rucna=True), db=db, k=vod)
    _koci(db, tok, 3000, 1000)

    st = valjci.sesija(sid, db=db, k=vod)
    o1 = st["vozila"][0]["osovine"][0]["radna"]
    assert (o1["l"], o1["d"], o1["losa"]) == (10600, 10000, False)
    assert st["vozila"][0]["osovine"][1]["radna"]["losa"] and not st["vozila"][0]["osovine"][1]["rucna"]["losa"]

    # Vozilo sišlo, ali 3. osovina poluprikolice nije izmjerena → ne završava samo.
    r = cartec.kraj_testa(cartec.KrajIn(vrijeme=datetime.now(timezone.utc)), x_cartec_token=tok, db=db)
    assert r["zavrseno"] is False

    db.refresh(stari)
    assert stari.valjci is not None            # nalog označen „🛞 valjci"
    kraj = valjci.zavrsi_sesiju(sid, db=db, k=vod)
    assert kraj["zavrsena"] and len(kraj["operacije"]) == 2
    db.refresh(stari)
    assert [o.kategorija for o in stari.operacije] == ["KOČNICE 2. OSOVINA"]
    assert "Radna kočnica: razlika 33 %" in stari.operacije[0].zadaci[0].opis
    novi = db.get(Nalog, kraj["vozila"][1]["nalog"]["id"])
    assert [o.kategorija for o in novi.operacije] == ["KOČNICE 2. OSOVINA"]
    assert novi.operacije[0].zadaci[0].opis.startswith("Ručna kočnica")
    assert novi.plan_rang is not None

    # Nakon završetka mjerenje opet ide starim putem (nerazvrstan test), ne u ovu sesiju.
    r2 = _koci(db, tok, 100, 100)
    assert r2["status"] == "nerazvrstan"


def test_valjci_imaju_svoj_manifest_u_html(tmp_path):
    from app.main import _valjci_index
    idx = tmp_path / "index.html"
    idx.write_text('<head><meta name="theme-color" content="#0d47a1" /><link rel="icon" type="image/svg+xml" href="/icons/icon.svg" />'
                   '<title>Bravel Radni Nalozi</title><link rel="manifest" href="/manifest.webmanifest"></head>', encoding="utf-8")
    html = _valjci_index(idx).body.decode("utf-8")
    assert 'href="/valjci.webmanifest"' in html and "manifest.webmanifest" not in html
    assert "<title>Valjci</title>" in html and "valjci-192.png" in html and "#e65100" in html


def test_pristup_voditelj_ili_modul():
    assert valjci.ima_pristup(Korisnik(uloga=Uloga.voditelj, moduli=None))
    assert not valjci.ima_pristup(Korisnik(uloga=Uloga.radnik, moduli=["/nalozi"]))
    assert valjci.ima_pristup(Korisnik(uloga=Uloga.radnik, moduli=["/valjci"]))


def test_odustani_ne_sprema_nista():
    from app.models import TestKocnica
    db = _db()
    vod, tok = _okolina(db)
    s = valjci.nova_sesija(valjci.SesijaIn(kamion_gb="425", prikolica_gb="200"), db=db, k=vod)
    _koci(db, tok, 5000, 1000)
    novi_nalozi = [v["nalog"]["id"] for v in s["vozila"]]
    assert db.get(Nalog, novi_nalozi[0]).valjci is not None
    valjci.odustani(s["id"], db=db, k=vod)
    assert db.query(TestKocnica).count() == 0                       # rezultati obrisani
    assert all(db.get(Nalog, i) is None for i in novi_nalozi)        # prazni novi nalozi obrisani
    assert valjci.aktivna(db=db, k=vod) is None
    r = _koci(db, tok, 100, 100)                                     # dalje ide starim putem
    assert r["status"] == "nerazvrstan"


def test_nepoznata_vrsta_pita_broj_osovina():
    db = _db()
    vod, tok = _okolina(db)
    r = valjci.nova_sesija(valjci.SesijaIn(kamion_gb="77"), db=db, k=vod)
    assert r == {"treba_osovine": ["77"]}
    s = valjci.nova_sesija(valjci.SesijaIn(kamion_gb="77", osovine={"77": 4}), db=db, k=vod)
    assert len(s["vozila"][0]["osovine"]) == 4


def test_kraj_zavrsi_kad_je_sve_izmjereno_i_uzivo():
    db = _db()
    vod, tok = _okolina(db)
    s = valjci.nova_sesija(valjci.SesijaIn(kamion_gb="425"), db=db, k=vod)
    cartec.primi_uzivo(cartec.UzivoIn(l=1200, d=900, max_l=3000, max_d=2800, faza="StandardTest"),
                       x_cartec_token=tok, db=db)
    assert valjci.sesija(s["id"], db=db, k=vod)["uzivo"]["max_l"] == 3000
    _koci(db, tok, 5000, 5000)
    valjci.odabir(s["id"], valjci.OdabirIn(vozilo=0, osovina=2), db=db, k=vod)
    _koci(db, tok, 5000, 4900)
    r = cartec.kraj_testa(cartec.KrajIn(vrijeme=datetime.now(timezone.utc)), x_cartec_token=tok, db=db)
    assert r["zavrseno"] is True
    assert valjci.aktivna(db=db, k=vod) is None


def test_ponovljeno_mjerenje_ne_duplicira_zadatke():
    """18.12.2026.: 5 mjerenja istog kamiona dalo je 5 zadataka. Sad: isti kvar = isti zadatak
    (novi opis), a dobro mjerenje otvoreni zadatak označi gotovim."""
    db = _db()
    vod, tok = _okolina(db)
    v425 = Vozilo(gb="425")
    db.add(v425)
    db.flush()
    nalog = Nalog(broj="RN-1", vozilo_id=v425.id, naslov="x", kreirao_id=vod.id, status=StatusNaloga.u_radu)
    db.add(nalog)
    db.commit()

    def mjeri(*koraci):
        """koraci: (osovina, ručna?, lijevo, desno)"""
        sid = valjci.nova_sesija(valjci.SesijaIn(kamion_gb="425"), db=db, k=vod)["id"]
        for osovina, rucna, l, d in koraci:
            valjci.odabir(sid, valjci.OdabirIn(vozilo=0, osovina=osovina, rucna=rucna), db=db, k=vod)
            _koci(db, tok, l, d)
        kraj = valjci.zavrsi_sesiju(sid, db=db, k=vod)
        db.refresh(nalog)
        return kraj

    def zadaci():
        return [(o.kategorija, z.opis, z.gotovo) for o in nalog.operacije for z in o.zadaci]

    # 1. mjerenje: 2. osovina radna loša → jedan zadatak
    mjeri((2, False, 6000, 4000))
    assert [(k, g) for k, _, g in zadaci()] == [("KOČNICE 2. OSOVINA", False)]
    assert "razlika 33 %" in zadaci()[0][1]

    # 2. i 3. mjerenje: opet loša → i dalje JEDAN zadatak, s novim mjerenjem u opisu
    mjeri((2, False, 6000, 3000))
    kraj = mjeri((2, False, 6000, 2400))
    assert len(zadaci()) == 1 and "razlika 60 %" in zadaci()[0][1] and "33 %" not in zadaci()[0][1]
    assert len(kraj["operacije"]) == 1                      # ekran i dalje javlja što nije dobro
    assert kraj["vozila"][0]["nalog"]["id"] == nalog.id    # isti nalog, ne novi

    # Ručna na istoj osovini je druga vrsta → svoj zadatak (jedan); radna se ne mjeri → ostaje
    mjeri((2, True, 3000, 1000))
    mjeri((2, True, 3000, 1200))
    assert [(z[1].split(":")[0], z[2]) for z in zadaci()] == [("Radna kočnica", False), ("Ručna kočnica", False)]

    # Radna sad dobra → njen zadatak gotov s oznakom; ručna i dalje otvorena, nalog nije gotov
    mjeri((2, False, 6000, 5800))
    radna, rucna = zadaci()
    assert radna[2] is True and "zatvoreno testom valjaka" in radna[1] and rucna[2] is False
    z_radna = nalog.operacije[0].zadaci[0]
    assert z_radna.zavrseno is not None and z_radna.zavrsio_id is None
    assert nalog.status == StatusNaloga.u_radu

    # Radna opet loša nakon zatvaranja → NOVI zadatak (gotovi se ne diraju)
    mjeri((2, False, 6000, 4000))
    assert [(z[1].split(":")[0], z[2]) for z in zadaci()] == [
        ("Radna kočnica", True), ("Ručna kočnica", False), ("Radna kočnica", False)]

    # Sve dobro → sve zatvoreno, nalog „gotov"; novih zadataka nema
    kraj = mjeri((2, False, 6000, 5900), (2, True, 3000, 2900))
    assert all(g for _, _, g in zadaci()) and len(zadaci()) == 3
    assert kraj["operacije"] == [] and nalog.status == StatusNaloga.gotov

    # Dobro mjerenje bez otvorenog zadatka ne radi ništa (ni zadatak ni operaciju)
    v77 = Vozilo(gb="77")
    db.add(v77)
    db.commit()
    sid = valjci.nova_sesija(valjci.SesijaIn(kamion_gb="77", osovine={"77": 2}), db=db, k=vod)["id"]
    _koci(db, tok, 5000, 5000)
    kraj = valjci.zavrsi_sesiju(sid, db=db, k=vod)
    n77 = db.get(Nalog, kraj["vozila"][0]["nalog"]["id"])
    assert n77.operacije == [] and n77.status == StatusNaloga.otvoren
