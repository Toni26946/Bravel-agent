"""Objava s oznakom [tiho] u naslovu commita ne šalje korisnicima „Ažurirano — osvježite" (Toni 07.12.2026.)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest  # noqa: E402

from app import push, seed  # noqa: E402
from app.config import settings  # noqa: E402


class _Db:
    def commit(self):
        pass


@pytest.fixture()
def poslano(monkeypatch, tmp_path):
    poruke = []
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    monkeypatch.setattr(push, "push_omogucen", lambda: True)
    monkeypatch.setattr(push, "obavijesti_ulogu", lambda db, uloge, naslov, tijelo, url=None: poruke.append(tijelo))
    (tmp_path / ".verzija").write_text("stara", encoding="utf-8")   # nije prvo pokretanje
    return poruke, tmp_path


def test_obicna_objava_salje_obavijest(poslano, monkeypatch):
    poruke, mapa = poslano
    monkeypatch.setattr(settings, "app_verzija", "nova1")
    monkeypatch.setattr(settings, "app_novo", "Karta na vrhu izbornika (#682)")
    seed.obavijesti_osvjezi(_Db())
    assert len(poruke) == 1 and "Karta na vrhu izbornika" in poruke[0]
    assert (mapa / ".verzija").read_text(encoding="utf-8") == "nova1"


def test_tiha_objava_ne_salje_ali_biljezi_verziju(poslano, monkeypatch):
    poruke, mapa = poslano
    monkeypatch.setattr(settings, "app_verzija", "nova2")
    monkeypatch.setattr(settings, "app_novo", "[TIHO] 3D radiona: GB iznad vozila (#683)")
    seed.obavijesti_osvjezi(_Db())
    assert poruke == []
    assert (mapa / ".verzija").read_text(encoding="utf-8") == "nova2"   # sljedeći restart ne šalje naknadno
    seed.obavijesti_osvjezi(_Db())
    assert poruke == []
