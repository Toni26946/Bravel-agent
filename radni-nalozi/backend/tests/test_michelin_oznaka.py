"""🛞 Michelin ugovor iz Flota OS-a (08.12.2026.): RN ga čita iz keša Flotinog popisa vozila."""
from app import flota
from app.schemas import RegistarVozilaOut


def test_michelin_mapa_iz_kesa():
    staro = dict(flota._vozila_kes)
    try:
        flota._vozila_kes["podaci"] = [
            {"gb": "448", "michelin": {"ugovor": True, "broj": None, "od": None, "do": None}},
            {"gb": "045", "michelin": {"ugovor": False, "broj": None, "od": None, "do": None}},
            {"gb": "500", "michelin": {"ugovor": None}},     # neoznačeno → nije u mapi
            {"gb": "501"},                                   # bez zapisa
        ]
        m = flota.michelin_mapa()
        assert m["448"]["ugovor"] is True
        assert m["045"]["ugovor"] is False and m["45"]["ugovor"] is False   # i bez vodeće nule
        assert "500" not in m and "501" not in m
    finally:
        flota._vozila_kes.clear()
        flota._vozila_kes.update(staro)


def test_michelin_mapa_prazan_kes():
    staro = dict(flota._vozila_kes)
    try:
        flota._vozila_kes["podaci"] = None
        assert flota.michelin_mapa() == {}
    finally:
        flota._vozila_kes.clear()
        flota._vozila_kes.update(staro)


def test_shema_ima_michelin():
    o = RegistarVozilaOut(gb="448", status="aktivno")
    assert o.michelin is None
    o.michelin = {"ugovor": True}
    assert o.model_dump()["michelin"] == {"ugovor": True}
