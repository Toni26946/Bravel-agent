"""Izdatnica bez cijene dobije cijenu: popis nabave → Kocka stanja → zadnja s primki (08.12.2026.)."""
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import ArtiklCijena, Izdatnica, Korisnik, NabavaStavka, Nalog, Primka, Uloga, Vozilo  # noqa: E402


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    k = Korisnik(ime="Sk", korisnicko_ime="sk", lozinka_hash="x", uloga=Uloga.skladistar)
    v = Vozilo(gb="174")
    db.add_all([k, v]); db.commit()
    n = Nalog(broj="RN-1", naslov="Servis", vozilo_id=v.id, kreirao_id=k.id, opis="x")
    db.add(n); db.commit()
    return db, k, n


def _izd(db, k, n, **kw):
    i = Izdatnica(nalog_id=n.id, vozilo_gb="174", kreirao_id=k.id, artikl_naziv=kw.pop("naziv", "Dio"), **kw)
    db.add(i); db.commit(); db.refresh(i)
    return i


def test_redoslijed_izvora_i_ne_dira_postojecu():
    db, k, n = _db()
    db.add_all([
        NabavaStavka(uvoz_id="u", datum=date(2026, 3, 1), dobavljac="CIAK", artikl_sifra=5001, naziv="Filter",
                     vrijednost=60, kolicina=2, cijena=30.0),
        NabavaStavka(uvoz_id="u", datum=date(2026, 9, 1), dobavljac="FRENUM", artikl_sifra=5001, naziv="Filter",
                     vrijednost=28, kolicina=1, cijena=28.0, procjena=True),
        NabavaStavka(uvoz_id="u", datum=date(2026, 9, 1), dobavljac="FRENUM", artikl_sifra=7, naziv="Pločice",
                     kat="GDB5092", vrijednost=80, kolicina=1, cijena=80.0),
        ArtiklCijena(sifra=6001, naziv="Ulje", cijena=4.5),
        Primka(dobavljac="SKUBA", broj_otpremnice="P1", kreirao_id=k.id,
               stavke=[{"artikl": "Ležaj (6205)", "kolicina": 2, "cijena": 11.0, "sifra": 7001},
                       {"artikl": "Brava (6055Z05)", "kolicina": -1, "cijena": 50.4, "sifra": 7002}]),
    ])
    db.commit()
    # zadnja iz popisa je procjena (bez količine) → uzima se zadnja TOČNA iz popisa
    i = _izd(db, k, n, artikl_sifra=5001)
    assert (i.cijena, i.cijena_izvor) == (30.0, "popis")
    assert _izd(db, k, n, naziv="Disk pločice", kataloski="GDB-5092").cijena == 80.0   # po kat. broju
    i = _izd(db, k, n, artikl_sifra=6001)
    assert (i.cijena, i.cijena_izvor) == (4.5, "kocka")
    i = _izd(db, k, n, artikl_sifra=7001)
    assert (i.cijena, i.cijena_izvor) == (11.0, "primke")
    assert _izd(db, k, n, artikl_sifra=7002).cijena is None                     # storno se ne uzima
    i = _izd(db, k, n, artikl_sifra=5001, cijena=33.0)                          # ručno / s primke: ne dira
    assert (i.cijena, i.cijena_izvor) == (33.0, None)
    # šifra upisana kasnije (primka poslana u Apross) → tad dobije cijenu
    i = _izd(db, k, n, naziv="Bez šifre")
    assert i.cijena is None
    i.artikl_sifra = 6001
    db.commit()
    assert (i.cijena, i.cijena_izvor) == (4.5, "kocka")


def test_procjena_iz_popisa_tek_iza_kocke_i_primki():
    db, k, n = _db()
    db.add_all([
        NabavaStavka(uvoz_id="u", datum=date(2026, 5, 1), dobavljac="X", artikl_sifra=19791, naziv="Tekućina",
                     vrijednost=144, kolicina=1, cijena=144.0, procjena=True),
        NabavaStavka(uvoz_id="u", datum=date(2026, 5, 1), dobavljac="X", artikl_sifra=19792, naziv="Tekućina 2",
                     vrijednost=144, kolicina=1, cijena=144.0, procjena=True),
        ArtiklCijena(sifra=19791, naziv="Tekućina", cijena=1.2),
    ])
    db.commit()
    i = _izd(db, k, n, artikl_sifra=19791)
    assert (i.cijena, i.cijena_izvor) == (1.2, "kocka")
    i = _izd(db, k, n, artikl_sifra=19792)
    assert (i.cijena, i.cijena_izvor) == (144.0, "popis_procjena")
