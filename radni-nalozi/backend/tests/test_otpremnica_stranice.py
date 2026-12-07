"""Duga otpremnica (07.12.2026., Laura: 9 stranica, zadnje 2-3 nisu učitane): svaka stranica
se čita zasebno, odrezan odgovor se ponovi s većim limitom, a nepročitane stranice daju
jasno upozorenje umjesto tiho izgubljenih stavki."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from app import ai  # noqa: E402
from app.routers import primke  # noqa: E402


def _odgovor(podaci, stop="end_turn", s_razmisljanjem=False):
    blokovi = [SimpleNamespace(type="thinking", thinking="...")] if s_razmisljanjem else []
    blokovi.append(SimpleNamespace(type="text", text=json.dumps(podaci)))
    return SimpleNamespace(content=blokovi, stop_reason=stop)


class _Klijent:
    """Lažni Anthropic klijent: stranica se prepozna po bajtovima slike (b"str3" → 3)."""

    def __init__(self, ponasanje):
        self.ponasanje = ponasanje
        self.pozivi = []
        self.messages = self

    def create(self, **kw):
        slika = next(c for c in kw["messages"][0]["content"] if c["type"] == "image")
        import base64
        br = int(base64.b64decode(slika["source"]["data"]).decode()[3:])
        self.pozivi.append((br, kw.get("max_tokens"), "temperature" in kw))
        return self.ponasanje(br, kw)


def _postavi(monkeypatch, ponasanje):
    k = _Klijent(ponasanje)
    monkeypatch.setattr(ai, "anthropic", SimpleNamespace(Anthropic=lambda api_key: k))
    monkeypatch.setattr(ai.settings, "anthropic_vision_model", "vizualni", raising=False)
    monkeypatch.setattr(ai.settings, "anthropic_model", "osnovni", raising=False)
    return k


def _slike(n):
    return [(f"str{i}".encode(), "image/jpeg") for i in range(1, n + 1)]


def _stranica(br):
    zaglavlje = {"dobavljac": "PREMIUM d.o.o.", "broj_otpremnice": "OT-9", "datum": "04.12.2026"} if br == 1 else {}
    return {**{"dobavljac": None, "broj_otpremnice": None, "datum": None}, **zaglavlje,
            "stavke": [{"artikl": f"Artikl {br}-{j}", "kolicina": 1, "jedinica": "kom", "cijena": 1}
                       for j in range(1, 4)]}


def test_devet_stranica_sve_stavke_redom(monkeypatch):
    k = _postavi(monkeypatch, lambda br, kw: _odgovor(_stranica(br), s_razmisljanjem=True))
    d = ai.parsiraj_otpremnicu(_slike(9))
    assert len(k.pozivi) == 9                              # svaka stranica svojim pozivom
    assert [s["artikl"] for s in d["stavke"]] == [f"Artikl {b}-{j}" for b in range(1, 10) for j in range(1, 4)]
    assert d["dobavljac"] == "PREMIUM d.o.o." and d["broj_otpremnice"] == "OT-9"
    assert (d["stranica_ukupno"], d["stranica_procitano"]) == (9, 9)
    assert primke._upozorenje_stranica(d) is None


def test_prvi_pokusaj_odmah_16000_tokena(monkeypatch):
    """07.12.2026.: 8000 je bilo premalo pa je svaka stranica išla dvaput → predugo."""
    k = _postavi(monkeypatch, lambda br, kw: _odgovor(_stranica(br)))
    d = ai.parsiraj_otpremnicu(_slike(8))
    assert sorted(k.pozivi) == [(b, 16000, True) for b in range(1, 9)]
    assert len(d["stavke"]) == 24 and d["stranice_nepotpune"] == []


def _postavi_sonnet55(monkeypatch, ponasanje):
    k = _Klijent(ponasanje)
    monkeypatch.setattr(ai, "anthropic", SimpleNamespace(Anthropic=lambda api_key: k))
    monkeypatch.setattr(ai.settings, "anthropic_vision_model", "claude-sonnet-5-5", raising=False)
    monkeypatch.setattr(ai.settings, "anthropic_model", "claude-haiku-4-5-20251001", raising=False)
    return k


def test_sonnet55_napor_low_bez_temperature(monkeypatch):
    """Sonnet 5.5: napor „low", BEZ temperature, bez gašenja razmišljanja i bez tool_choice."""
    vidjeno = []

    def ponasanje(br, kw):
        vidjeno.append(kw)
        return _odgovor(_stranica(br), s_razmisljanjem=True)
    _postavi_sonnet55(monkeypatch, ponasanje)
    d = ai.parsiraj_otpremnicu(_slike(3))
    assert len(d["stavke"]) == 9 and len(vidjeno) == 3
    for kw in vidjeno:
        assert kw["model"] == "claude-sonnet-5-5"
        assert kw["extra_body"] == {"output_config": {"effort": "low"}}
        assert kw["max_tokens"] == 16000
        assert "temperature" not in kw and "thinking" not in kw and "tool_choice" not in kw


def test_haiku_rezerva_bez_napora(monkeypatch):
    """Kad Sonnet padne, Haiku 4.5 radi kao prije: temperature=0, bez output_config."""
    def ponasanje(br, kw):
        if kw["model"] == "claude-sonnet-5-5":
            raise RuntimeError("overloaded")
        assert "extra_body" not in kw and kw["temperature"] == 0
        return _odgovor(_stranica(br))
    _postavi_sonnet55(monkeypatch, ponasanje)
    d = ai.parsiraj_otpremnicu(_slike(2))
    assert len(d["stavke"]) == 6


def test_narudzba_sonnet55_napor_low(monkeypatch):
    vidjeno = []

    class K:
        def __init__(self):
            self.messages = self

        def create(self, **kw):
            vidjeno.append(kw)
            return _odgovor({"dobavljac": "X", "rok": None, "stavke": [{"naziv": "Filter", "kolicina": 1}]})
    k = K()
    monkeypatch.setattr(ai, "anthropic", SimpleNamespace(Anthropic=lambda api_key: k))
    monkeypatch.setattr(ai.settings, "anthropic_vision_model", "claude-sonnet-5-5", raising=False)
    d = ai.parsiraj_narudzbu("Naručen filter za 438")
    assert d["stavke"][0]["naziv"] == "Filter" and len(vidjeno) == 1
    kw = vidjeno[0]
    assert kw["extra_body"] == {"output_config": {"effort": "low"}} and kw["max_tokens"] == 16000
    assert "temperature" not in kw and "thinking" not in kw


def test_stranica_koja_padne_daje_upozorenje(monkeypatch):
    def ponasanje(br, kw):
        if br in (8, 9):
            raise RuntimeError("overloaded")
        return _odgovor(_stranica(br))
    _postavi(monkeypatch, ponasanje)
    d = ai.parsiraj_otpremnicu(_slike(9))
    assert len(d["stavke"]) == 21
    assert d["stranice_neprocitane"] == [8, 9] and d["stranica_procitano"] == 7
    u = primke._upozorenje_stranica(d)
    assert "Pročitano 7 od 9 stranica" in u and "8, 9" in u
    r = primke._procitano(d)
    assert r.upozorenje == u and r.stranica_ukupno == 9 and len(r.stavke) == 21


def test_i_s_vecim_limitom_odrezano_je_djelomicno(monkeypatch):
    def ponasanje(br, kw):
        if br == 2:
            return _odgovor(_stranica(2), stop="max_tokens")
        return _odgovor(_stranica(br))
    _postavi(monkeypatch, ponasanje)
    d = ai.parsiraj_otpremnicu(_slike(3))
    assert d["stranice_nepotpune"] == [2] and d["stranica_procitano"] == 2
    assert "samo djelomično str. 2" in primke._upozorenje_stranica(d)


def test_model_koji_odbija_temperature(monkeypatch):
    """Sonnet 5.5 vrati 400 „temperature is deprecated" — ponovi bez nje, ISTIM modelom."""
    def ponasanje(br, kw):
        if "temperature" in kw:
            raise RuntimeError("Error code: 400 - `temperature` is deprecated for this model.")
        assert kw["model"] == "vizualni"
        return _odgovor(_stranica(br))
    k = _postavi(monkeypatch, ponasanje)
    d = ai.parsiraj_otpremnicu(_slike(1))
    assert len(d["stavke"]) == 3 and k.pozivi == [(1, 16000, True), (1, 16000, False)]


def test_sve_stranice_padnu_baci_gresku(monkeypatch):
    def ponasanje(br, kw):
        raise RuntimeError("overloaded")
    _postavi(monkeypatch, ponasanje)
    import pytest
    with pytest.raises(RuntimeError):
        ai.parsiraj_otpremnicu(_slike(2))
