"""Test dispečera: login-less tok zadatka (token + vezanje uređaja + 3 akcije).

Pokriva: stanje zapamti prvi uređaj, drugi uređaj se NE blokira, Počinjem pokrene
mjerač, Gotovo završi zadatak (+ upis u povijest_rada) i vrati 'nema više zadataka'.
"""
import os
import sys
import types
from pathlib import Path

_REQ = types.SimpleNamespace(base_url="https://x/")   # lažni Request za z_gotovo/z_dijelovi

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from contextlib import contextmanager

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@contextmanager
def ocekuj_http(status):
    """Mali zamjenik za pytest.raises — radi i kao obična skripta i pod pytestom."""
    try:
        yield
    except HTTPException as e:
        assert e.status_code == status, f"očekivan {status}, dobiven {e.status_code}"
        return
    raise AssertionError(f"očekivana HTTPException {status}, nije podignuta")

from app.database import Base
from app.models import (
    Korisnik, MehanicarLink, Nalog, Operacija, PovijestRada, StatusNaloga, Uloga, Vozilo, Zadatak,
)
from app.routers.dispecer import (
    StavkaIn, UredjajIn, posalji_poveznicu, z_gotovo, z_gotovo_stavka, z_pocinjem, z_stanje,
)


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _priprema(db):
    meh = Korisnik(ime="Test Meh", korisnicko_ime="test.meh", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="T777", registracija="ZG0000TT", marka="MAN", model="TGS")
    db.add_all([meh, voz]); db.flush()
    nalog = Nalog(broj="RN-D-1", vozilo_id=voz.id, naslov="Test", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(nalog); db.flush()
    op = Operacija(nalog_id=nalog.id, kategorija="KOČNICE")
    db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="Zamjena pločica", ceka_potvrdu=True)
    z.radnici = [meh]
    db.add(z)
    link = MehanicarLink(radnik_id=meh.id, token="tok123", aktivan=True)
    db.add(link); db.commit()
    return meh, z


def test_tok_pocinjem_gotovo():
    db = _session()
    meh, z = _priprema(db)

    # stanje — veže prvi uređaj "A" i vraća zadatak
    s = z_stanje("tok123", UredjajIn(uredjaj="A"), db=db)
    assert s["zadatak_id"] == z.id
    assert s["gb"] == "T777"
    assert s["stanje"] == "ceka"

    # Drugi uređaj "B" se više NE blokira (WhatsApp preglednik varira otisak) —
    # token je tajna poveznica, pa B svejedno vidi iste njegove zadatke.
    sB = z_stanje("tok123", UredjajIn(uredjaj="B"), db=db)
    assert sB["zadatak_id"] == z.id

    # Počinjem (uređaj A) → mjerač radi
    s2 = z_pocinjem("tok123", UredjajIn(uredjaj="A"), db=db)
    assert s2["stanje"] == "radu"

    # Gotovo → nema više zadataka + upis u povijest_rada
    s3 = z_gotovo("tok123", UredjajIn(uredjaj="A"), request=_REQ, db=db)
    assert s3.get("nema") is True
    db.refresh(z)
    assert z.gotovo is True
    assert db.query(PovijestRada).count() == 1


def test_pocinjem_ne_gubi_red_i_gotovo_vraca_sljedeci():
    """Kad mehaničar ima više dodijeljenih zadataka: Počinjem na prvom NE smije
    odjaviti radnika s ostalih (red čekanja), a Gotovo mora odmah vratiti sljedeći."""
    db = _session()
    meh = Korisnik(ime="Meh Q", korisnicko_ime="meh.q", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="T2", marka="MAN"); db.add_all([meh, voz]); db.flush()
    n = Nalog(broj="RN-Q", vozilo_id=voz.id, naslov="T", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op1 = Operacija(nalog_id=n.id, kategorija="A", redoslijed=1)
    op2 = Operacija(nalog_id=n.id, kategorija="B", redoslijed=2); db.add_all([op1, op2]); db.flush()
    z1 = Zadatak(operacija_id=op1.id, opis="PRVI", ceka_potvrdu=True); z1.radnici = [meh]
    z2 = Zadatak(operacija_id=op2.id, opis="DRUGI"); z2.radnici = [meh]   # u redu
    db.add_all([z1, z2])
    db.add(MehanicarLink(radnik_id=meh.id, token="tq", aktivan=True)); db.commit()

    z_pocinjem("tq", UredjajIn(uredjaj="A"), db=db)
    db.refresh(z2)
    assert [r.id for r in z2.radnici] == [meh.id], "Počinjem ne smije odjaviti radnika iz reda"

    r = z_gotovo("tq", UredjajIn(uredjaj="A"), request=_REQ, db=db)
    assert r.get("nema") is not True
    assert r.get("opis") == "DRUGI", "Gotovo mora odmah vratiti sljedeći zadatak iz reda"


def test_test_posalji_odbija_bez_test_broja():
    """Sigurnost: probna poruka se NE šalje ako dispecer_test_broj nije postavljen
    (da nikad ne ode pravom mehaničaru)."""
    from app.config import settings as st
    from app.routers.dispecer import test_posalji
    db = _session()
    _priprema(db)
    staro = st.dispecer_test_broj
    st.dispecer_test_broj = ""
    try:
        with ocekuj_http(400):
            test_posalji(db=db)
    finally:
        st.dispecer_test_broj = staro


def test_test_posalji_salje_na_test_broj():
    """S postavljenim test brojem probna poruka ide kroz posalji_poveznicu
    (ne dira nijedan zadatak)."""
    from app.config import settings as st
    from app.routers.dispecer import test_posalji
    db = _session()
    _priprema(db)
    staro = (st.dispecer_test_broj, st.dispecer_wa_on, st.bravel_agent_url, st.bravel_agent_kljuc)
    st.dispecer_test_broj = "385911111111"
    st.dispecer_wa_on = True
    st.bravel_agent_url = "https://agent.example"
    st.bravel_agent_kljuc = "k"
    pozvano = {}
    import httpx as _httpx
    orig_post = _httpx.post

    def _fake_post(url, json=None, headers=None, timeout=None):
        pozvano["to"] = (json or {}).get("broj")

        class R:
            status_code = 200
            text = "ok"

            def json(self):
                return {"ok": True}
        return R()

    _httpx.post = _fake_post
    try:
        rez = test_posalji(db=db)
        assert rez["ok"] is True
        assert pozvano["to"] == "385911111111", "probna poruka mora ići na test broj"
        assert db.query(MehanicarLink).count() == 1, "test ne smije stvarati nove poveznice"
    finally:
        _httpx.post = orig_post
        st.dispecer_test_broj, st.dispecer_wa_on, st.bravel_agent_url, st.bravel_agent_kljuc = staro


def test_posalji_poveznicu_broj_iz_imenika():
    """Bez test broja: broj mehaničara se povlači iz IMENIKA (Flota OS) po imenu
    i šalje bravel-agentu kao `broj` (ne oslanja se više na WHATSAPP_DRIVERS)."""
    from app import imenik
    from app.config import settings as st
    db = _session()
    meh = Korisnik(ime="Kovač Marko", korisnicko_ime="kovac.marko", lozinka_hash="x", uloga=Uloga.radnik)
    db.add(meh); db.commit()
    staro = (st.dispecer_test_broj, st.dispecer_wa_on, st.dispecer_wa_imena,
             st.bravel_agent_url, st.bravel_agent_kljuc)
    st.dispecer_test_broj = ""
    st.dispecer_wa_on = True
    st.dispecer_wa_imena = ""
    st.bravel_agent_url = "https://agent.example"
    st.bravel_agent_kljuc = "k"
    orig_dohvati = imenik.dohvati
    imenik.dohvati = lambda osvjezi=False: {"zapisi": [{"ime": "Marko Kovač", "broj": "385912223344", "aktivan": True}]}
    pozvano = {}
    import httpx as _httpx
    orig_post = _httpx.post

    def _fake_post(url, json=None, headers=None, timeout=None):
        pozvano.update(json or {})

        class R:
            status_code = 200
            text = "ok"

            def json(self):
                return {"ok": True}
        return R()

    _httpx.post = _fake_post
    try:
        rez = posalji_poveznicu(db, meh, "GB100", "Zamjena pločica", "https://x/")
        assert rez["poslano"] is True
        assert pozvano.get("broj") == "385912223344", "broj mora doći iz imenika"
        assert pozvano.get("vozac") == "Kovač Marko"
    finally:
        _httpx.post = orig_post
        imenik.dohvati = orig_dohvati
        (st.dispecer_test_broj, st.dispecer_wa_on, st.dispecer_wa_imena,
         st.bravel_agent_url, st.bravel_agent_kljuc) = staro


def test_posalji_poveznicu_bez_broja_u_imeniku_ne_salje():
    """Mehaničar kojeg nema u imeniku (ili bez broja) → ne šalje se."""
    from app import imenik
    from app.config import settings as st
    db = _session()
    meh = Korisnik(ime="Nitko Nepoznati", korisnicko_ime="nitko", lozinka_hash="x", uloga=Uloga.radnik)
    db.add(meh); db.commit()
    staro = (st.dispecer_test_broj, st.dispecer_wa_on, st.dispecer_wa_imena,
             st.bravel_agent_url, st.bravel_agent_kljuc)
    st.dispecer_test_broj = ""; st.dispecer_wa_on = True; st.dispecer_wa_imena = ""
    st.bravel_agent_url = "https://agent.example"; st.bravel_agent_kljuc = "k"
    orig_dohvati = imenik.dohvati
    imenik.dohvati = lambda osvjezi=False: {"zapisi": []}
    try:
        rez = posalji_poveznicu(db, meh, "GB100", "Opis", "https://x/")
        assert rez["poslano"] is False
    finally:
        imenik.dohvati = orig_dohvati
        (st.dispecer_test_broj, st.dispecer_wa_on, st.dispecer_wa_imena,
         st.bravel_agent_url, st.bravel_agent_kljuc) = staro


def test_nije_gotovo_pauzira_i_cuva_vrijeme():
    """„Nije gotovo" (kraj smjene / promjena plana): zaustavi mjerač, zadatak OSTAJE
    nedovršen (pauza) s očuvanim vremenom — ne označava se gotovim."""
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    from app.routers.dispecer import z_nije_gotovo
    db = _session()
    meh = Korisnik(ime="Meh P", korisnicko_ime="meh.p", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="TP", marka="MAN"); db.add_all([meh, voz]); db.flush()
    n = Nalog(broj="RN-P", vozilo_id=voz.id, naslov="T", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="A"); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="RADIM", zapoceto=_dt.now(_tz.utc) - _td(minutes=5))
    z.radnici = [meh]; db.add(z)
    db.add(MehanicarLink(radnik_id=meh.id, token="tp", aktivan=True)); db.commit()

    r = z_nije_gotovo("tp", UredjajIn(uredjaj="A"), db=db)
    assert r.get("parkirano") is True
    db.refresh(z)
    assert z.gotovo is False, "nije-gotovo NE smije označiti zadatak gotovim"
    assert z.zapoceto is None, "mjerač mora biti zaustavljen"
    assert (z.utroseno_sek or 0) > 0, "utrošeno vrijeme mora biti spremljeno"


def test_nije_gotovo_promjena_plana_vraca_sljedeci():
    """Promjena plana tijekom dana: 'Nije gotovo' pauzira trenutni i prebaci na
    sljedeći zadatak (ne staje), a pauzirani ostaje nedovršen s očuvanim vremenom."""
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    from app.routers.dispecer import z_nije_gotovo
    db = _session()
    meh = Korisnik(ime="Meh PP", korisnicko_ime="meh.pp", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="TPP", marka="MAN"); db.add_all([meh, voz]); db.flush()
    n = Nalog(broj="RN-PP", vozilo_id=voz.id, naslov="T", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op1 = Operacija(nalog_id=n.id, kategorija="A", redoslijed=1)
    op2 = Operacija(nalog_id=n.id, kategorija="B", redoslijed=2); db.add_all([op1, op2]); db.flush()
    z1 = Zadatak(operacija_id=op1.id, opis="TRENUTNI", zapoceto=_dt.now(_tz.utc) - _td(minutes=5))
    z1.radnici = [meh]
    z2 = Zadatak(operacija_id=op2.id, opis="SLJEDECI"); z2.radnici = [meh]
    db.add_all([z1, z2])
    db.add(MehanicarLink(radnik_id=meh.id, token="tpp", aktivan=True)); db.commit()

    r = z_nije_gotovo("tpp", UredjajIn(uredjaj="A"), db=db)
    assert r.get("opis") == "SLJEDECI", "nije-gotovo (promjena plana) mora prebaciti na sljedeći"
    db.refresh(z1)
    assert z1.gotovo is False and z1.zapoceto is None, "trenutni ostaje nedovršen i pauziran"
    assert (z1.utroseno_sek or 0) > 0, "vrijeme trenutnog mora biti spremljeno"


def _meh_za_nedovrseni(db, s_hitnim: bool):
    """Mehaničar radi TRENUTNI, u redu A, B, C (ručni red) + opcionalno HITNI."""
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    meh = Korisnik(ime="Meh ND", korisnicko_ime="meh.nd", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="TND", marka="MAN"); db.add_all([meh, voz]); db.flush()
    n = Nalog(broj="RN-ND", vozilo_id=voz.id, naslov="T", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    nh = Nalog(broj="RN-NDH", vozilo_id=voz.id, naslov="H", kreirao_id=meh.id, status=StatusNaloga.u_radu, plan_hitno=True)
    db.add_all([n, nh]); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="A"); oph = Operacija(nalog_id=nh.id, kategorija="H")
    db.add_all([op, oph]); db.flush()
    zadaci = [Zadatak(operacija_id=op.id, opis="TRENUTNI", zapoceto=_dt.now(_tz.utc) - _td(minutes=5))]
    for i, o in enumerate(["A", "B", "C"]):
        zadaci.append(Zadatak(operacija_id=op.id, opis=o, red_ruc=i))
    if s_hitnim:
        zadaci.append(Zadatak(operacija_id=oph.id, opis="HITNI"))
    for z in zadaci:
        z.radnici = [meh]
    db.add_all(zadaci)
    db.add(MehanicarLink(radnik_id=meh.id, token="tnd", aktivan=True)); db.commit()
    return meh


def test_nije_gotovo_ide_odmah_iza_sljedeceg():
    """Bez hitnih: pokaže se sljedeći (A), a nedovršeni je PRVI iza njega (ispred B, C)."""
    from app.routers.dispecer import _red, z_nije_gotovo
    db = _session()
    meh = _meh_za_nedovrseni(db, s_hitnim=False)
    r = z_nije_gotovo("tnd", UredjajIn(uredjaj="A"), db=db)
    assert r.get("opis") == "A"
    assert [t[2].opis for t in _red(db, meh)] == ["A", "TRENUTNI", "B", "C"]


def test_nije_gotovo_ide_iza_hitnih():
    """S hitnim: pokaže se HITNI, a nedovršeni odmah iza njega, ispred običnih."""
    from app.routers.dispecer import _red, z_nije_gotovo
    db = _session()
    meh = _meh_za_nedovrseni(db, s_hitnim=True)
    r = z_nije_gotovo("tnd", UredjajIn(uredjaj="A"), db=db)
    assert r.get("opis") == "HITNI"
    assert [t[2].opis for t in _red(db, meh)] == ["HITNI", "TRENUTNI", "A", "B", "C"]


def _meh_s_pokrenutim(db, token="ts"):
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    meh = Korisnik(ime="Meh S", korisnicko_ime="meh.s", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="TS", marka="MAN"); db.add_all([meh, voz]); db.flush()
    n = Nalog(broj="RN-S", vozilo_id=voz.id, naslov="T", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="A"); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="RADIM", zapoceto=_dt.now(_tz.utc) - _td(minutes=5))
    z.radnici = [meh]; db.add(z)
    db.add(MehanicarLink(radnik_id=meh.id, token=token, aktivan=True)); db.commit()
    return meh, z


def test_smjena_ostajem_ne_dira_zadatak():
    from app.routers.dispecer import SmjenaIn, z_smjena
    db = _session()
    meh, z = _meh_s_pokrenutim(db)
    r = z_smjena("ts", SmjenaIn(uredjaj="A", odgovor="ostajem"), db=db)
    assert r.get("zadatak_id") == z.id, "ostajem → vraća trenutni zadatak"
    db.refresh(z)
    assert z.zapoceto is not None and z.gotovo is False, "ostajem NE smije dirati zadatak"
    assert db.query(MehanicarLink).first().smjena_odgovor == "ostajem"


def test_smjena_gotov_zatvara_kao_nije_gotovo():
    from app.routers.dispecer import SmjenaIn, z_smjena
    db = _session()
    meh, z = _meh_s_pokrenutim(db)
    r = z_smjena("ts", SmjenaIn(uredjaj="A", odgovor="gotov"), db=db)
    assert r.get("gotov_za_danas") is True
    db.refresh(z)
    assert z.gotovo is False, "gotov za danas NE označava zadatak gotovim"
    assert z.zapoceto is None, "mjerač mora biti zaustavljen"
    assert (z.utroseno_sek or 0) > 0, "vrijeme mora biti spremljeno"
    assert db.query(MehanicarLink).first().smjena_odgovor == "gotov"


def test_smjena_gotovo_zavrsava_zadatak():
    """15:00 → „✅ Gotovo": zadatak na kojem radi je GOTOV (ne samo pauziran)."""
    from app.routers.dispecer import SmjenaIn, z_smjena
    db = _session()
    meh, z = _meh_s_pokrenutim(db)
    r = z_smjena("ts", SmjenaIn(uredjaj="A", odgovor="gotovo"), db=db)
    assert r.get("gotov_za_danas") is True and r.get("zavrseno") == 1
    db.refresh(z)
    assert z.gotovo is True and z.zapoceto is None
    assert db.query(MehanicarLink).first().smjena_odgovor == "gotov"


def test_kraj_poruka_ima_gb_i_link():
    from app.kraj_smjene import _poruka
    db = _session()
    meh, z = _meh_s_pokrenutim(db)
    t = _poruka(db, meh)
    assert "GB TS" in t and "RADIM" in t
    assert t.format(url="https://x/z/abc?kraj=1").endswith("https://x/z/abc?kraj=1")


def test_kraj_tik_radi_u_15h():
    """Petlja kraja smjene u 15:05 (radni dan) ne smije pući (stari bug: naive/aware)."""
    from datetime import datetime as _dt, timezone as _tz
    import app.kraj_smjene as ks
    db = _session()
    meh, z = _meh_s_pokrenutim(db)
    staro = ks._hr_now
    try:
        ks._hr_now = lambda: _dt(2026, 11, 19, 15, 5, tzinfo=_tz.utc)   # četvrtak
        ks._tik(db)
    finally:
        ks._hr_now = staro


def test_kraj_sat_po_danu():
    from datetime import datetime
    from app.kraj_smjene import _kraj_sat
    assert _kraj_sat(datetime(2026, 10, 26, 10, 0)) == 15   # ponedjeljak
    assert _kraj_sat(datetime(2026, 10, 30, 10, 0)) == 15   # petak
    assert _kraj_sat(datetime(2026, 10, 31, 10, 0)) == 14   # subota
    assert _kraj_sat(datetime(2026, 11, 1, 10, 0)) is None  # nedjelja


def test_test_tok_slaze_tri_zadatka():
    """Probni tok: test mehaničar + 3 zadatka, prvi 'čeka potvrdu', bez diranja
    pravih naloga; poveznica ode na test broj."""
    from app.config import settings as st
    from app.routers.dispecer import _TEST_MEH_KIME, _red, test_tok
    db = _session()
    staro = (st.dispecer_test_broj, st.dispecer_wa_on, st.bravel_agent_url, st.bravel_agent_kljuc)
    st.dispecer_test_broj = "385911111111"; st.dispecer_wa_on = True
    st.bravel_agent_url = "https://a"; st.bravel_agent_kljuc = "k"
    import httpx as _h
    orig = _h.post
    _h.post = lambda *a, **k: type("R", (), {"status_code": 200, "text": "ok",
                                             "json": lambda s: {"ok": True}})()
    try:
        r = test_tok(request=_REQ, db=db)
        assert r["zadataka"] == 3
        meh = db.query(Korisnik).filter(Korisnik.korisnicko_ime == _TEST_MEH_KIME).first()
        red = _red(db, meh)
        assert len(red) == 3, "mehaničar mora imati 3 probna zadatka u redu"
        assert red[0][2].ceka_potvrdu is True, "prvi mora biti na 'čeka potvrdu'"
    finally:
        _h.post = orig
        st.dispecer_test_broj, st.dispecer_wa_on, st.bravel_agent_url, st.bravel_agent_kljuc = staro


def test_red_hitno_ide_odmah_iza_u_tijeku():
    """HITNO nalog gurne svoje zadatke ODMAH iza onoga u tijeku, ispred ostalih
    (u tijeku se ne dira)."""
    from datetime import datetime as _dt, timezone as _tz
    from app.routers.dispecer import _red
    db = _session()
    meh = Korisnik(ime="Meh H", korisnicko_ime="meh.h", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="TH", marka="MAN"); db.add_all([meh, voz]); db.flush()
    nA = Nalog(broj="RN-A", vozilo_id=voz.id, naslov="A", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    nB = Nalog(broj="RN-B", vozilo_id=voz.id, naslov="B", kreirao_id=meh.id, status=StatusNaloga.u_radu, plan_hitno=True)
    db.add_all([nA, nB]); db.flush()
    opA1 = Operacija(nalog_id=nA.id, kategorija="A", redoslijed=1)
    opA2 = Operacija(nalog_id=nA.id, kategorija="A", redoslijed=2)
    opB = Operacija(nalog_id=nB.id, kategorija="B", redoslijed=1)
    db.add_all([opA1, opA2, opB]); db.flush()
    z_run = Zadatak(operacija_id=opA1.id, opis="U_TIJEKU", zapoceto=_dt.now(_tz.utc)); z_run.radnici = [meh]
    z_norm = Zadatak(operacija_id=opA2.id, opis="OBICNI"); z_norm.radnici = [meh]
    z_hit = Zadatak(operacija_id=opB.id, opis="HITNI"); z_hit.radnici = [meh]
    db.add_all([z_run, z_norm, z_hit]); db.commit()

    red = _red(db, meh)
    assert [t[2].opis for t in red] == ["U_TIJEKU", "HITNI", "OBICNI"]


def test_ugaseni_link_ne_radi():
    db = _session()
    meh, z = _priprema(db)
    link = db.query(MehanicarLink).first()
    link.aktivan = False
    db.commit()
    with ocekuj_http(404):
        z_stanje("tok123", UredjajIn(uredjaj="A"), db=db)


def _meh_sa_zadacima(db, broj_pripreme):
    """Mehaničar s 1 započetim zadatkom + `broj_pripreme` nezapočetih (u pripremi)."""
    from datetime import datetime, timezone
    meh = Korisnik(ime="Meh Z", korisnicko_ime="meh.z", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="T900", marka="MAN")
    db.add_all([meh, voz]); db.flush()
    nalog = Nalog(broj="RN-Z-1", vozilo_id=voz.id, naslov="T", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(nalog); db.flush()
    op = Operacija(nalog_id=nalog.id, kategorija="MOTOR"); db.add(op); db.flush()
    from datetime import datetime as _dt, timezone as _tz
    z0 = Zadatak(operacija_id=op.id, opis="radni", zapoceto=_dt.now(_tz.utc)); z0.radnici = [meh]
    db.add(z0)
    for i in range(broj_pripreme):
        zi = Zadatak(operacija_id=op.id, opis=f"priprema {i}"); zi.radnici = [meh]
        db.add(zi)
    db.commit()
    return meh


def test_zaliha_javi_kad_niska_i_ne_javi_kad_dovoljna():
    import app.routers.dispecer as d
    orig = d.obavijesti_ulogu
    # niska zaliha (1 u pripremi, prag 2) → javi jednom
    db = _session()
    meh = _meh_sa_zadacima(db, 1)
    pozivi = []
    d.obavijesti_ulogu = lambda *a, **k: pozivi.append(1)
    try:
        d.provjeri_zalihu(db, meh)
    finally:
        d.obavijesti_ulogu = orig
    assert len(pozivi) == 1, "niska zaliha mora javiti poslovođi"

    # dovoljna zaliha (2 u pripremi, prag 2) → ne javi
    db2 = _session()
    meh2 = _meh_sa_zadacima(db2, 2)
    pozivi2 = []
    d.obavijesti_ulogu = lambda *a, **k: pozivi2.append(1)
    try:
        d.provjeri_zalihu(db2, meh2)
    finally:
        d.obavijesti_ulogu = orig
    assert len(pozivi2) == 0, "dovoljna zaliha ne smije javljati"


def test_slanje_ugaseno_ne_salje_ni_ne_stvara_token():
    """Sigurnosna garancija: dok je dispecer_wa_on False, posalji_poveznicu NE šalje
    i NE stvara poveznicu (nijedan MehanicarLink)."""
    db = _session()
    meh = Korisnik(ime="Test Meh", korisnicko_ime="test.meh", lozinka_hash="x", uloga=Uloga.radnik)
    db.add(meh); db.commit()
    rez = posalji_poveznicu(db, meh, "T777", "Zamjena pločica", "https://x/")
    assert rez["poslano"] is False
    assert db.query(MehanicarLink).count() == 0


def test_dio_stigao_vraca_zadatak():
    """Zadatak koji čeka dijelove → dio_stigao → izlazi iz 'čeka dijelove' i ide
    mehaničaru na potvrdu (ceka_potvrdu)."""
    import types
    from app.routers.dispecer import ceka_dijelove, dio_stigao
    db = _session()
    meh = Korisnik(ime="Meh D", korisnicko_ime="meh.d", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="T555", marka="MAN")
    db.add_all([meh, voz]); db.flush()
    nalog = Nalog(broj="RN-D-9", vozilo_id=voz.id, naslov="T", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(nalog); db.flush()
    op = Operacija(nalog_id=nalog.id, kategorija="MOTOR"); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="Zamjena [naručen dio: filter]", razlog_prekida="dijelovi")
    z.radnici = [meh]
    db.add(z); db.commit()

    lista = ceka_dijelove(gb="T555", db=db)
    assert len(lista) == 1 and lista[0]["zadatak_id"] == z.id
    assert lista[0]["dio"] == "filter"

    dio_stigao(z.id, types.SimpleNamespace(base_url="https://x/"), db=db)
    db.refresh(z)
    assert z.razlog_prekida is None
    assert z.ceka_potvrdu is True


def test_dijelovi_javi_skladistaru():
    """Mehaničar 'Nemam dijelova' → operacija ide u 'čeka dijelove' i skladište dobije obavijest (/skladiste)."""
    import app.routers.dispecer as d
    from app.routers.dispecer import DijeloviIn, z_dijelovi
    db = _session()
    meh = Korisnik(ime="Meh DJ", korisnicko_ime="meh.dj", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="TDJ", marka="MAN"); db.add_all([meh, voz]); db.flush()
    n = Nalog(broj="RN-DJ", vozilo_id=voz.id, naslov="T", kreirao_id=meh.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="A"); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="RADIM", ceka_potvrdu=True); z.radnici = [meh]; db.add(z)
    db.add(MehanicarLink(radnik_id=meh.id, token="tdj", aktivan=True)); db.commit()

    pozivi = []
    orig = d.obavijesti_ulogu
    d.obavijesti_ulogu = lambda _db, uloga, naslov, tekst, url=None: pozivi.append((uloga, url))
    try:
        z_dijelovi("tdj", DijeloviIn(uredjaj="A", naziv="filter goriva"), _REQ, db=db)
    finally:
        d.obavijesti_ulogu = orig
    db.refresh(z)
    assert z.razlog_prekida == "dijelovi"
    assert any(u == Uloga.skladistar and url == "/skladiste/narudzbe" for (u, url) in pozivi), "skladište mora dobiti obavijest"


if __name__ == "__main__":
    test_tok_pocinjem_gotovo()
    test_ugaseni_link_ne_radi()
    test_zaliha_javi_kad_niska_i_ne_javi_kad_dovoljna()
    test_slanje_ugaseno_ne_salje_ni_ne_stvara_token()
    test_dio_stigao_vraca_zadatak()
    print("OK — dispečer testovi prošli")


def test_pregledar_popis_i_gotovo_stavka():
    """Pregledar (prijavljuje_se=False) dobije POPIS svih pregleda, a 'Gotovo' po stavci
    makne samo tu — ostale ostaju (nema vrtnje reda kao kod mehaničara)."""
    db = _session()
    kar = Korisnik(ime="Karthik Raju", korisnicko_ime="karthik.raju", lozinka_hash="x",
                   uloga=Uloga.radnik, prijavljuje_se=False)
    voz1 = Vozilo(gb="156", marka="MAN"); voz2 = Vozilo(gb="37", marka="MAN")
    db.add_all([kar, voz1, voz2]); db.flush()
    n1 = Nalog(broj="RN-156", vozilo_id=voz1.id, naslov="156", kreirao_id=kar.id,
               status=StatusNaloga.u_radu, plan_rang=0)
    n2 = Nalog(broj="RN-37", vozilo_id=voz2.id, naslov="37", kreirao_id=kar.id,
               status=StatusNaloga.u_radu, plan_rang=1)
    db.add_all([n1, n2]); db.flush()
    op1 = Operacija(nalog_id=n1.id, kategorija="PERIODIČKI PREGLED")
    op2 = Operacija(nalog_id=n2.id, kategorija="REGISTRACIJA")
    db.add_all([op1, op2]); db.flush()
    z1 = Zadatak(operacija_id=op1.id, opis="Periodični pregled — rok 17.11.2026"); z1.radnici = [kar]
    z2 = Zadatak(operacija_id=op2.id, opis="Produženje registracije — rok 19.11.2026"); z2.radnici = [kar]
    # Stavka bez poznatog roka (nema 'rok' u opisu, nema registra) → ide na DNO.
    voz3 = Vozilo(gb="50", marka="MAN"); db.add(voz3); db.flush()
    n3 = Nalog(broj="RN-50", vozilo_id=voz3.id, naslov="50", kreirao_id=kar.id,
               status=StatusNaloga.u_radu, plan_rang=2)
    db.add(n3); db.flush()
    op3 = Operacija(nalog_id=n3.id, kategorija="PP APARATI"); db.add(op3); db.flush()
    z3 = Zadatak(operacija_id=op3.id, opis="Servis PP aparata"); z3.radnici = [kar]
    db.add_all([z1, z2, z3])
    db.add(MehanicarLink(radnik_id=kar.id, token="tokkar", aktivan=True))
    db.commit()

    s = z_stanje("tokkar", UredjajIn(uredjaj="A"), db=db)
    assert s.get("pregledar") is True
    # Sortirano po roku, najbliži gore: 156 (17.11) < 37 (19.11) < 50 (bez roka).
    assert [x["gb"] for x in s["popis"]] == ["156", "37", "50"]
    assert s["popis"][0]["rok"] == "17.11.2026"

    # Gotovo za 156 → ostaju 37 pa 50 (po roku); 156 je gotov, 37 nije.
    r = z_gotovo_stavka("tokkar", StavkaIn(uredjaj="A", zadatak_id=z1.id), db=db)
    assert r.get("pregledar") is True
    assert [x["gb"] for x in r["popis"]] == ["37", "50"]
    db.refresh(z1); db.refresh(z2)
    assert z1.gotovo is True and z2.gotovo is False

    # Tuđi zadatak se NE može označiti gotovim preko njegove poveznice.
    drugi = Korisnik(ime="Drugi", korisnicko_ime="drugi", lozinka_hash="x", uloga=Uloga.radnik)
    voz9 = Vozilo(gb="99", marka="X"); db.add_all([drugi, voz9]); db.flush()
    n9 = Nalog(broj="RN-99", vozilo_id=voz9.id, naslov="99", kreirao_id=drugi.id, status=StatusNaloga.u_radu)
    db.add(n9); db.flush()
    op9 = Operacija(nalog_id=n9.id, kategorija="MOTOR"); db.add(op9); db.flush()
    z9 = Zadatak(operacija_id=op9.id, opis="servis"); z9.radnici = [drugi]; db.add(z9); db.commit()
    with ocekuj_http(404):
        z_gotovo_stavka("tokkar", StavkaIn(uredjaj="A", zadatak_id=z9.id), db=db)


def test_pocinjem_pokrece_samo_tog_radnika():
    """Zadatak s DVA radnika: kad jedan stisne Počinjem, mjerač kreće SAMO njemu;
    drugi kreće tek kad sam stisne (prije se pokretao mjerač i onome tko nije kliknuo)."""
    db = _session()
    a = Korisnik(ime="A", korisnicko_ime="a", lozinka_hash="x", uloga=Uloga.radnik)
    b = Korisnik(ime="B", korisnicko_ime="b", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="T1", marka="MAN"); db.add_all([a, b, voz]); db.flush()
    n = Nalog(broj="RN-T1", vozilo_id=voz.id, naslov="T1", kreirao_id=a.id,
              status=StatusNaloga.u_radu, plan_rang=0)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="BLATOBRANI"); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="posao", ceka_potvrdu=True); z.radnici = [a, b]
    db.add(z)
    db.add(MehanicarLink(radnik_id=a.id, token="tokA", aktivan=True))
    db.add(MehanicarLink(radnik_id=b.id, token="tokB", aktivan=True))
    db.commit()

    z_pocinjem("tokA", UredjajIn(uredjaj="dA"), db=db)   # A stisne Počinjem
    db.refresh(z)
    assert z.zapoceto is not None
    vr = {x.radnik_id: x for x in z.vremena}
    assert vr[a.id].zapoceto is not None                 # A radi
    assert (b.id not in vr) or (vr[b.id].zapoceto is None)  # B NE radi

    z_pocinjem("tokB", UredjajIn(uredjaj="dB"), db=db)   # sad B stisne
    db.refresh(z)
    vr = {x.radnik_id: x for x in z.vremena}
    assert vr[a.id].zapoceto is not None
    assert vr[b.id].zapoceto is not None                 # sad i B radi


def test_gotovo_dvojica_zavrsava_tek_kad_obojica():
    """Zadatak s DVA radnika: jedan 'Gotovo' završi SAMO njegov dio (drugi i dalje
    radi, NE odjavljuje se); operacija je gotova tek kad OBOJICA kliknu Gotovo."""
    db = _session()
    a = Korisnik(ime="A", korisnicko_ime="a", lozinka_hash="x", uloga=Uloga.radnik)
    b = Korisnik(ime="B", korisnicko_ime="b", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="T2", marka="MAN"); db.add_all([a, b, voz]); db.flush()
    n = Nalog(broj="RN-T2", vozilo_id=voz.id, naslov="T2", kreirao_id=a.id,
              status=StatusNaloga.u_radu, plan_rang=0)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="BLATOBRANI"); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="posao", ceka_potvrdu=True); z.radnici = [a, b]
    db.add(z)
    db.add(MehanicarLink(radnik_id=a.id, token="tokA", aktivan=True))
    db.add(MehanicarLink(radnik_id=b.id, token="tokB", aktivan=True))
    db.commit()

    z_pocinjem("tokA", UredjajIn(uredjaj="dA"), db=db)
    z_pocinjem("tokB", UredjajIn(uredjaj="dB"), db=db)

    # A stisne Gotovo → operacija NIJE gotova; A je svoj dio završio, B i dalje radi.
    rA = z_gotovo("tokA", UredjajIn(uredjaj="dA"), request=_REQ, db=db)
    db.refresh(z)
    assert z.gotovo is False, "jedan Gotovo ne smije završiti cijelu operaciju"
    vr = {x.radnik_id: x for x in z.vremena}
    assert vr[a.id].gotovo is True and vr[a.id].zapoceto is None, "A završio svoj dio"
    assert vr[b.id].gotovo is False and vr[b.id].zapoceto is not None, "B i dalje radi (nije odjavljen)"
    assert rA.get("nema") is True, "A nema više zadataka"

    # B stisne Gotovo → sad je cijela operacija gotova.
    z_gotovo("tokB", UredjajIn(uredjaj="dB"), request=_REQ, db=db)
    db.refresh(z)
    assert z.gotovo is True, "kad obojica kliknu Gotovo, operacija je gotova"


def test_zastarjela_oznaka_gotov_ne_skriva_dodijeljeni_zadatak():
    """08.12.2026. (Baček Matija): u Radnicima su mu zadaci dodijeljeni, a nakon Gotovo
    stranica kaže „nema više zadataka" / „Doviđenja". Uzrok: na tim zadacima je ostala
    njegova stara oznaka „svoj dio gotov" (operacija s kolegom), a kolega je u
    međuvremenu maknut — zadatak je opet samo njegov i mora mu doći kao sljedeći."""
    from app.models import ZadatakRadnikVrijeme
    from app.routers.dispecer import _red, z_nije_gotovo
    from app.routers.plan import plan as get_plan

    def _scenarij():
        db = _session()
        meh, z1 = _priprema(db)          # trenutni zadatak (GB T777)
        kol = Korisnik(ime="Kolega", korisnicko_ime="kol", lozinka_hash="x", uloga=Uloga.radnik)
        voz = Vozilo(gb="50", marka="MAN"); db.add_all([kol, voz]); db.flush()
        n2 = Nalog(broj="RN-50", vozilo_id=voz.id, naslov="50", kreirao_id=meh.id,
                   status=StatusNaloga.u_radu, plan_rang=5)
        db.add(n2); db.flush()
        op2 = Operacija(nalog_id=n2.id, kategorija="MOTOR"); db.add(op2); db.flush()
        z2 = Zadatak(operacija_id=op2.id, opis="pušta ulje"); z2.radnici = [meh]
        db.add(z2); db.flush()
        # Stara oznaka: „svoj dio" označen gotovim dok je kolega bio na zadatku.
        db.add(ZadatakRadnikVrijeme(zadatak_id=z2.id, radnik_id=meh.id, utroseno_sek=0, gotovo=True))
        db.commit()
        return db, meh, kol, z2

    # Gotovo → dodijeljeni zadatak mora doći kao sljedeći (ne „nema više zadataka”).
    db, meh, kol, z2 = _scenarij()
    r = z_gotovo("tok123", UredjajIn(uredjaj="A"), request=_REQ, db=db)
    assert not r.get("nema"), "dodijeljeni zadatak mora doći kao sljedeći"
    assert r["zadatak_id"] == z2.id

    # Nije gotovo → prijeđe na sljedeći, ne „Doviđenja” (parkirano).
    db, meh, kol, z2 = _scenarij()
    r2 = z_nije_gotovo("tok123", UredjajIn(uredjaj="A"), db=db)
    assert not r2.get("parkirano"), "s dodijeljenim zadatkom u redu ne smije pisati Doviđenja"
    assert r2["zadatak_id"] == z2.id

    # Pravi slučaj „čeka kolegu” (kolega JOŠ na zadatku) i dalje se skriva — i dispečer
    # i kartica Radnici (gotoviIds) ga NE vode kao njegovog.
    z2.radnici = [meh, kol]
    db.commit()
    assert all(t[2].id != z2.id for t in _red(db, meh)), "svoj dio gotov, kolega radi → nije mu u redu"
    assert any(t[2].id == z2.id for t in _red(db, kol))
    plan = get_plan(meh, db=db)
    op = next(o for n in plan["nalozi"] for o in n["ops"] if o["id"] == z2.id)
    assert op["gotoviIds"] == [meh.id]


def test_kolega_krene_drugi_posao_meni_mjerac_tece_dalje():
    """08.12.2026. (Ankudy + Antony, GB 499): obojica rade akumulatore; Antony krene
    drugi zadatak (ili stisne Nije gotovo) → Ankudyju mjerač mora teći dalje. Prije je
    stao cijeli zadatak: plan „Čeka potvrdu" + ⚠, a Ankudyjeva stranica „timer running"."""
    from app.routers.dispecer import _red, z_nije_gotovo
    db = _session()
    ank = Korisnik(ime="Ankudy", korisnicko_ime="ank", lozinka_hash="x", uloga=Uloga.radnik)
    ant = Korisnik(ime="Antony", korisnicko_ime="ant", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="499", marka="MAN"); voz2 = Vozilo(gb="136", marka="KRONE")
    db.add_all([ank, ant, voz, voz2]); db.flush()
    n = Nalog(broj="RN-499", vozilo_id=voz.id, naslov="499", kreirao_id=ank.id,
              status=StatusNaloga.u_radu, plan_rang=0)
    n2 = Nalog(broj="RN-136", vozilo_id=voz2.id, naslov="136", kreirao_id=ant.id,
               status=StatusNaloga.u_radu, plan_rang=1)
    db.add_all([n, n2]); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="AKUMULATORI"); op2 = Operacija(nalog_id=n2.id, kategorija="KOČNICE")
    db.add_all([op, op2]); db.flush()
    z = Zadatak(operacija_id=op.id, opis="akumulatori", ceka_potvrdu=True); z.radnici = [ank, ant]
    z2 = Zadatak(operacija_id=op2.id, opis="obloge"); z2.radnici = [ant]
    db.add_all([z, z2])
    db.add_all([MehanicarLink(radnik_id=ank.id, token="tank", aktivan=True),
                MehanicarLink(radnik_id=ant.id, token="tant", aktivan=True)])
    db.commit()

    def _radi(zad, rid):
        db.refresh(zad)
        return any(v.radnik_id == rid and v.zapoceto for v in zad.vremena)

    z_pocinjem("tank", UredjajIn(uredjaj="A"), db=db)
    z_pocinjem("tant", UredjajIn(uredjaj="B"), db=db)
    assert _radi(z, ank.id) and _radi(z, ant.id)

    # 1) Antony „Nije gotovo" na akumulatorima → Ankudy i dalje radi.
    r = z_nije_gotovo("tant", UredjajIn(uredjaj="B"), db=db)
    assert _radi(z, ank.id), "kolegin Nije gotovo ne smije zaustaviti moj mjerač"
    assert not _radi(z, ant.id)
    assert z.zapoceto is not None, "zadatak i dalje teče (Ankudy radi)"
    assert r["zadatak_id"] == z2.id

    # 2) Antony krene drugi posao (GB 136) → Ankudyju mjerač na GB 499 i dalje teče.
    z_pocinjem("tant", UredjajIn(uredjaj="B"), db=db)
    assert _radi(z2, ant.id)
    assert _radi(z, ank.id), "kolegin Počinjem na drugom zadatku ne smije zaustaviti moj mjerač"
    assert z_stanje("tank", UredjajIn(uredjaj="A"), db=db)["stanje"] == "radu"

    # 3) Antony se vrati na akumulatore dok Ankudy radi → stane mu GB 136 (radi jedno).
    z2.ceka_potvrdu = False; db.commit()
    from app.routers.nalozi import _pokreni_mjerac
    _pokreni_mjerac(db, z, odjavi_druge=False, radnik_id=ant.id); db.commit()
    assert _radi(z, ant.id) and _radi(z, ank.id)
    assert not _radi(z2, ant.id), "pridružio se kolegi → drugi mjerač mu stane"
    assert z2.zapoceto is None


def test_dvojica_na_zadatku_kolegin_mjerac_nije_moj():
    """23.11.2026. (Ronquillo + Ankudy, GB 307): kad mjerač teče samo kolegi, drugi
    mehaničar mora vidjeti „Počinjem" (ne „mjerač radi") i moći se prijaviti."""
    from app.models import ZadatakRadnikVrijeme
    db = _session()
    ron = Korisnik(ime="Ronquillo", korisnicko_ime="ron", lozinka_hash="x", uloga=Uloga.radnik)
    ank = Korisnik(ime="Ankudy", korisnicko_ime="ank", lozinka_hash="x", uloga=Uloga.radnik)
    voz = Vozilo(gb="307", marka="KRONE"); db.add_all([ron, ank, voz]); db.flush()
    n = Nalog(broj="RN-307", vozilo_id=voz.id, naslov="T", kreirao_id=ron.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    op = Operacija(nalog_id=n.id, kategorija="BOJANJE"); db.add(op); db.flush()
    z = Zadatak(operacija_id=op.id, opis="farbanje", ceka_potvrdu=True); z.radnici = [ron, ank]
    db.add(z); db.flush()
    db.add_all([MehanicarLink(radnik_id=ron.id, token="tron", aktivan=True),
                MehanicarLink(radnik_id=ank.id, token="tank", aktivan=True)])
    db.commit()
    assert z_pocinjem("tank", UredjajIn(uredjaj="A"), db=db)["stanje"] == "radu"   # Ankudy krene
    s = z_stanje("tron", UredjajIn(uredjaj="B"), db=db)
    assert s["stanje"] != "radu", "Ronquillu ne teče mjerač — mora dobiti tipku Počinjem"
    s2 = z_pocinjem("tron", UredjajIn(uredjaj="B"), db=db)
    assert s2["stanje"] == "radu"
    db.refresh(z)
    vr = {v.radnik_id: v for v in db.query(ZadatakRadnikVrijeme).filter_by(zadatak_id=z.id)}
    assert vr[ron.id].zapoceto is not None and vr[ank.id].zapoceto is not None


def test_opci_rad_radione_gb400():
    """#480 (Veljko #439, Toni 30.11.2026.): radnik sam odabere opći posao radione
    (GB 400) i vrijeme mu odmah teče; posao na vozilu mora prvo zatvoriti sam."""
    from app.routers.dispecer import NAZIV_RADIONA, OPCI_RADOVI, OpciRadIn, z_opci_rad
    db = _session()
    meh, z = _priprema(db)   # ima zadatak na GB T777
    v400 = Vozilo(gb="400", marka="RADIONA"); db.add(v400); db.flush()
    n400 = Nalog(broj="RN-400", vozilo_id=v400.id, naslov="RADIONA", kreirao_id=meh.id,
                 status=StatusNaloga.u_radu)
    db.add(n400); db.commit()

    s = z_stanje("tok123", UredjajIn(uredjaj="A"), db=db)
    assert s["opci_radovi"] == OPCI_RADOVI

    # Nepoznat posao → 400
    with ocekuj_http(400):
        z_opci_rad("tok123", OpciRadIn(uredjaj="A", posao="nešto treće"), db=db)

    # Teče mu vrijeme na vozilu → mora prvo zatvoriti (409), ništa se ne mijenja
    z_pocinjem("tok123", UredjajIn(uredjaj="A"), db=db)
    with ocekuj_http(409):
        z_opci_rad("tok123", OpciRadIn(uredjaj="A", posao=OPCI_RADOVI[0]), db=db)
    db.refresh(z)
    assert z.zapoceto is not None

    # Završi vozilo → nema posla → pokrene čišćenje radione
    z_gotovo("tok123", UredjajIn(uredjaj="A"), request=_REQ, db=db)
    s = z_opci_rad("tok123", OpciRadIn(uredjaj="A", posao=OPCI_RADOVI[0]), db=db)
    assert s["gb"] == "400" and s["stanje"] == "radu"
    assert s["vozilo"] == NAZIV_RADIONA and s["kategorija"] == OPCI_RADOVI[0]
    prvi = db.get(Zadatak, s["zadatak_id"])
    assert prvi.operacija.nalog_id == n400.id

    # Prijeđe na drugi opći posao → prvi je gotov, drugi teče
    s2 = z_opci_rad("tok123", OpciRadIn(uredjaj="A", posao=OPCI_RADOVI[2]), db=db)
    assert s2["kategorija"] == OPCI_RADOVI[2] and s2["stanje"] == "radu"
    db.refresh(prvi)
    assert prvi.gotovo is True and (prvi.utroseno_sek or 0) >= 0

    # Gotovo → nema posla, ali i dalje vidi popis općih radova
    s3 = z_gotovo("tok123", UredjajIn(uredjaj="A"), request=_REQ, db=db)
    assert s3.get("nema") and s3["opci_radovi"] == OPCI_RADOVI


def test_opci_rad_bez_naloga_400():
    from app.routers.dispecer import OPCI_RADOVI, OpciRadIn, z_opci_rad
    db = _session()
    _priprema(db)
    with ocekuj_http(409):
        z_opci_rad("tok123", OpciRadIn(uredjaj="A", posao=OPCI_RADOVI[0]), db=db)
