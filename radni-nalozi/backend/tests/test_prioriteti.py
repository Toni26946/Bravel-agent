"""Popis prioriteta naloga (Plan radione): PUT /plan/prioriteti postavlja
prioritet_rang po redoslijedu (prvi = 0 = najhitniji), a nalozi izvan liste ga gube."""
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Korisnik, Nalog, StatusNaloga, Uloga, Vozilo
from app.routers.plan import PrioritetiIn, prioriteti


def _session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def _nalog(db, vlasnik, gb, broj):
    voz = Vozilo(gb=gb, marka="MAN"); db.add(voz); db.flush()
    n = Nalog(broj=broj, vozilo_id=voz.id, naslov="T", kreirao_id=vlasnik.id, status=StatusNaloga.u_radu)
    db.add(n); db.flush()
    return n


def test_prioriteti_postavlja_i_cisti():
    db = _session()
    vlasnik = Korisnik(ime="Voditelj", korisnicko_ime="vod", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(vlasnik); db.flush()
    n1 = _nalog(db, vlasnik, "100", "RN-1")
    n2 = _nalog(db, vlasnik, "200", "RN-2")
    n3 = _nalog(db, vlasnik, "300", "RN-3")
    db.commit()

    # Lista: n2 prvi (najhitniji), pa n1, pa n3
    prioriteti(PrioritetiIn(redoslijed=[n2.id, n1.id, n3.id]), _=vlasnik, db=db)
    db.refresh(n1); db.refresh(n2); db.refresh(n3)
    assert n2.prioritet_rang == 0 and n1.prioritet_rang == 1 and n3.prioritet_rang == 2

    # Nova lista bez n1 → n1 gubi prioritet, ostali se preslože
    prioriteti(PrioritetiIn(redoslijed=[n3.id, n2.id]), _=vlasnik, db=db)
    db.refresh(n1); db.refresh(n2); db.refresh(n3)
    assert n1.prioritet_rang is None
    assert n3.prioritet_rang == 0 and n2.prioritet_rang == 1

    # Prazna lista → svi bez prioriteta
    prioriteti(PrioritetiIn(redoslijed=[]), _=vlasnik, db=db)
    db.refresh(n2); db.refresh(n3)
    assert n2.prioritet_rang is None and n3.prioritet_rang is None


# --- Kompozicija kamion + prikolica i 🔴 Hitno (Toni 08.12.2026.) -----------------
import pytest
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException

from app.models import DnevnikPrikapcanja, VrstaDogadaja
from app.routers.plan import (
    HitnoIn, PrioNalogIn, hitno, prioritet_dodaj, prioritet_hitno, prioritet_makni,
)


def _vlasnik(db):
    v = Korisnik(ime="Nikola", korisnicko_ime="nik", lozinka_hash="x", uloga=Uloga.voditelj)
    db.add(v); db.flush()
    return v


def _prikaci(db, prik, kamion, prije_min=10, vrsta=VrstaDogadaja.prikaceno):
    db.add(DnevnikPrikapcanja(prikolica_gb=prik, kamion_gb=kamion, vrsta=vrsta,
                              vrijeme=datetime.now(timezone.utc) - timedelta(minutes=prije_min)))
    db.flush()


def _rang(db, *nalozi):
    for n in nalozi:
        db.refresh(n)
    return [n.prioritet_rang for n in nalozi]


def test_dodaj_kamion_doda_i_prikolicu_odmah_ispod():
    db = _session(); v = _vlasnik(db)
    a = _nalog(db, v, "50", "RN-A")
    k = _nalog(db, v, "100", "RN-K")
    p = _nalog(db, v, "900", "RN-P")
    _prikaci(db, "900", "100")
    db.commit()
    prioriteti(PrioritetiIn(redoslijed=[a.id]), _=v, db=db)
    r = prioritet_dodaj(PrioNalogIn(nalog_id=k.id), _=v, db=db)
    assert r["parDodan"] and r["parGb"] == "900"
    assert _rang(db, a, k, p) == [0, 1, 2]


def test_prikolica_vec_na_listi_premjesti_se_uz_kamion():
    db = _session(); v = _vlasnik(db)
    p = _nalog(db, v, "900", "RN-P")
    a = _nalog(db, v, "50", "RN-A")
    k = _nalog(db, v, "100", "RN-K")
    _prikaci(db, "900", "100")
    db.commit()
    prioriteti(PrioritetiIn(redoslijed=[p.id, a.id]), _=v, db=db)
    prioritet_dodaj(PrioNalogIn(nalog_id=k.id), _=v, db=db)
    assert _rang(db, a, k, p) == [0, 1, 2]   # bez dupliranja, prikolica odmah ispod kamiona


def test_otkacena_prikolica_ne_ide_s_kamionom_i_bez_naloga():
    db = _session(); v = _vlasnik(db)
    k = _nalog(db, v, "100", "RN-K")
    p = _nalog(db, v, "900", "RN-P")
    _prikaci(db, "900", "100", prije_min=20)
    _prikaci(db, "900", None, prije_min=5, vrsta=VrstaDogadaja.otkaceno)
    _prikaci(db, "777", "200")             # kamion 200 ima prikolicu 777 bez naloga
    k2 = _nalog(db, v, "200", "RN-K2")
    db.commit()
    r = prioritet_dodaj(PrioNalogIn(nalog_id=k.id), _=v, db=db)
    assert not r["parDodan"] and r["parGb"] is None
    assert _rang(db, k, p) == [0, None]
    r = prioritet_dodaj(PrioNalogIn(nalog_id=k2.id), _=v, db=db)
    assert r["parBezNaloga"] and r["parGb"] == "777"


def test_makni_s_parom_ili_bez():
    db = _session(); v = _vlasnik(db)
    k = _nalog(db, v, "100", "RN-K")
    p = _nalog(db, v, "900", "RN-P")
    _prikaci(db, "900", "100")
    db.commit()
    prioritet_dodaj(PrioNalogIn(nalog_id=k.id), _=v, db=db)
    prioritet_makni(PrioNalogIn(nalog_id=k.id, s_parom=False), _=v, db=db)
    assert _rang(db, k, p) == [None, 0]
    prioritet_dodaj(PrioNalogIn(nalog_id=k.id), _=v, db=db)
    prioritet_makni(PrioNalogIn(nalog_id=k.id, s_parom=True), _=v, db=db)
    assert _rang(db, k, p) == [None, None]


def test_hitno_oznaci_kompoziciju_i_ide_na_vrh():
    db = _session(); v = _vlasnik(db)
    a = _nalog(db, v, "50", "RN-A")
    k = _nalog(db, v, "100", "RN-K")
    p = _nalog(db, v, "900", "RN-P")
    _prikaci(db, "900", "100")
    db.commit()
    prioriteti(PrioritetiIn(redoslijed=[a.id]), _=v, db=db)
    prioritet_dodaj(PrioNalogIn(nalog_id=k.id), _=v, db=db)
    prioritet_hitno(k.id, HitnoIn(hitno=True), _=v, db=db)
    db.refresh(k); db.refresh(p)
    assert k.plan_hitno and p.plan_hitno
    assert _rang(db, k, p, a) == [0, 1, 2]
    # Povlačenje ne može spustiti hitne ispod ostalih
    prioriteti(PrioritetiIn(redoslijed=[a.id, k.id, p.id]), _=v, db=db)
    assert _rang(db, k, p, a) == [0, 1, 2]
    # Odznačavanje prikolice odznači cijelu kompoziciju
    prioritet_hitno(p.id, HitnoIn(hitno=False), _=v, db=db)
    db.refresh(k); db.refresh(p)
    assert not k.plan_hitno and not p.plan_hitno


def test_najvise_3_hitne_kompozicije():
    db = _session(); v = _vlasnik(db)
    k = _nalog(db, v, "100", "RN-K")
    p = _nalog(db, v, "900", "RN-P")
    _prikaci(db, "900", "100")
    s = [_nalog(db, v, gb, "RN-" + gb) for gb in ("1", "2", "3")]
    db.commit()
    prioritet_hitno(k.id, HitnoIn(hitno=True), _=v, db=db)   # kompozicija 100+900 = 1
    prioritet_hitno(s[0].id, HitnoIn(hitno=True), _=v, db=db)
    prioritet_hitno(s[1].id, HitnoIn(hitno=True), _=v, db=db)  # 3 kompozicije (4 vozila)
    with pytest.raises(HTTPException) as e:
        prioritet_hitno(s[2].id, HitnoIn(hitno=True), _=v, db=db)
    assert e.value.status_code == 409 and "kompozicije" in e.value.detail
    # Ponovno označavanje vozila iz već hitne kompozicije nije nova kompozicija
    prioritet_hitno(p.id, HitnoIn(hitno=True), _=v, db=db)
    # Ista granica vrijedi i za gumb HITNO u planu
    with pytest.raises(HTTPException):
        hitno(s[2].id, HitnoIn(hitno=True), _=v, db=db)
    # Micanje s liste skida i hitno → mjesto se oslobodi
    prioritet_makni(PrioNalogIn(nalog_id=s[0].id), _=v, db=db)
    prioritet_hitno(s[2].id, HitnoIn(hitno=True), _=v, db=db)
    db.refresh(s[2])
    assert s[2].plan_hitno


# --- Gumb HITNO u planu radi kao Prioriteti (Toni 08.12.2026.) -----------------------
from app.routers.plan import _hitne_u_prioritete, izbaci_iz_plana


def test_hitno_u_planu_oznaci_kompoziciju_i_doda_na_listu():
    db = _session(); v = _vlasnik(db)
    a = _nalog(db, v, "50", "RN-A")
    k = _nalog(db, v, "100", "RN-K")
    p = _nalog(db, v, "900", "RN-P")
    _prikaci(db, "900", "100")
    db.commit()
    prioriteti(PrioritetiIn(redoslijed=[a.id]), _=v, db=db)
    hitno(k.id, HitnoIn(hitno=True), _=v, db=db)
    db.refresh(k); db.refresh(p)
    assert k.plan_hitno and p.plan_hitno
    assert _rang(db, k, p, a) == [0, 1, 2]
    hitno(p.id, HitnoIn(hitno=False), _=v, db=db)   # odznači oboje, ostaju na listi
    db.refresh(k); db.refresh(p)
    assert not k.plan_hitno and not p.plan_hitno
    assert _rang(db, k, p, a) == [0, 1, 2]


def test_stara_hitna_vozila_prebace_se_na_listu():
    db = _session(); v = _vlasnik(db)
    a = _nalog(db, v, "50", "RN-A")
    k = _nalog(db, v, "100", "RN-K")
    p = _nalog(db, v, "900", "RN-P")
    s = _nalog(db, v, "257", "RN-S")
    _prikaci(db, "900", "100")
    db.commit()
    prioriteti(PrioritetiIn(redoslijed=[a.id]), _=v, db=db)
    k.plan_hitno = True; s.plan_hitno = True   # označeno ranije, izvan liste
    db.commit()
    assert _hitne_u_prioritete(db) is True
    db.commit()
    db.refresh(p)
    assert p.plan_hitno
    r = _rang(db, k, p, s, a)
    assert r[3] == 3 and sorted(r[:3]) == [0, 1, 2] and r[1] == r[0] + 1
    assert _hitne_u_prioritete(db) is False   # drugi put nema promjene


def test_micanje_jednog_vozila_skine_hitno_kompozicije():
    db = _session(); v = _vlasnik(db)
    k = _nalog(db, v, "100", "RN-K")
    p = _nalog(db, v, "900", "RN-P")
    _prikaci(db, "900", "100")
    db.commit()
    prioritet_hitno(k.id, HitnoIn(hitno=True), _=v, db=db)
    prioritet_makni(PrioNalogIn(nalog_id=k.id, s_parom=False), _=v, db=db)
    db.refresh(k); db.refresh(p)
    assert not k.plan_hitno and not p.plan_hitno
    assert _hitne_u_prioritete(db) is False
    assert _rang(db, k, p) == [None, 0]
    # izbaci iz plana također skida hitno s cijele kompozicije
    prioritet_hitno(p.id, HitnoIn(hitno=True), _=v, db=db)
    izbaci_iz_plana(k.id, _=v, db=db)
    db.refresh(k); db.refresh(p)
    assert not k.plan_hitno and not p.plan_hitno
