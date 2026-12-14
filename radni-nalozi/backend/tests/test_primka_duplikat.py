"""Primka #135 = duplikat primke #7 (Toni 14.12.2026.): sakrij, ne briši; ne broji se u „Ušlo, nije izašlo"."""
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from app import neizdano as NZ
from app import seed
from app.config import settings
from app.models import Primka
from test_neizdano import DANAS, _db, _st


def _par(db, k, apross_dup=None, broj_dup="2992-01-261"):
    st = [_st("FILTER", 2, 272.0, sifra=101)]
    db.add(Primka(id=7, dobavljac="FRENUM", broj_otpremnice="2992-01-261", datum=date(2026, 12, 2), stavke=st,
                  apross_broj=2627, kreirao_id=k.id))
    db.add(Primka(id=135, dobavljac="FRENUM", broj_otpremnice=broj_dup, datum=date(2026, 12, 9), stavke=st,
                  apross_broj=apross_dup, kreirao_id=k.id))
    db.commit()


def test_duplikat_se_ne_broji_a_ostaje_u_bazi(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    db, k = _db()
    _par(db, k)
    assert len(NZ.neizdani_dijelovi(db, DANAS, stanje=None)["redovi"]) == 2          # prije: obje primke
    seed.jednokratno_sakrij_duplikat_primke(db)
    assert db.get(Primka, 135).duplikat_od_id == 7 and db.get(Primka, 7).duplikat_od_id is None
    rez = NZ.neizdani_dijelovi(db, DANAS, stanje=None)["redovi"]
    assert [r["primka_id"] for r in rez] == [7]
    assert db.get(Primka, 135) is not None                                             # ništa nije obrisano


def test_ne_dira_primku_s_aprossom_ni_drugi_broj(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    db, k = _db()
    _par(db, k, apross_dup=2700)                                                       # #135 je u Aprossu → ne diraj
    seed.jednokratno_sakrij_duplikat_primke(db)
    assert db.get(Primka, 135).duplikat_od_id is None

    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "drugi" / "uploads"))
    db2, k2 = _db()
    _par(db2, k2, broj_dup="9999-01-261")                                              # drugi broj otpremnice → ne diraj
    seed.jednokratno_sakrij_duplikat_primke(db2)
    assert db2.get(Primka, 135).duplikat_od_id is None
