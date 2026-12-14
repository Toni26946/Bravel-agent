# ============================================================
#  Testovi — provjera potpisa WhatsApp webhooka (X-Hub-Signature-256, Toni 14.12.2026.).
#
#    - ispravan potpis → prolazi; neispravan / nema / krivi oblik → odbijeno
#    - bez WHATSAPP_APP_SECRET → propušta (upozorenje u logu), ne blokira prave prijave
#    - ruta (ako ima aiohttp): kriv potpis → 403 i poruka se NE obrađuje; ispravan → 200
#
#  Pokreni iz korijena repoa:  python -m unittest discover -s tests -v
# ============================================================
import asyncio
import json
import os
import unittest
from unittest import mock

import whatsapp_potpis as wp

try:
    import web_api            # treba aiohttp — u CI-ju ga nema → preskoči samo testove rute
except ImportError:           # pragma: no cover
    web_api = None

TAJNA = "test-app-secret"
TIJELO = json.dumps({"entry": [{"changes": [{"value": {"messages": []}}]}]}).encode("utf-8")


class TestPotpis(unittest.TestCase):
    def test_ispravan_potpis(self):
        ok, razlog = wp.provjeri(TIJELO, wp.izracunaj(TIJELO, TAJNA), kljuc=TAJNA)
        self.assertTrue(ok)
        self.assertEqual(razlog, "ok")

    def test_ispravan_velika_slova(self):
        z = wp.izracunaj(TIJELO, TAJNA).upper().replace("SHA256=", "sha256=")
        self.assertTrue(wp.provjeri(TIJELO, z, kljuc=TAJNA)[0])

    def test_neispravan_potpis(self):
        ok, razlog = wp.provjeri(TIJELO, wp.izracunaj(TIJELO, "kriva-tajna"), kljuc=TAJNA)
        self.assertFalse(ok)
        self.assertEqual(razlog, "potpis se ne slaže")

    def test_promijenjeno_tijelo(self):
        z = wp.izracunaj(TIJELO, TAJNA)
        self.assertFalse(wp.provjeri(TIJELO + b" ", z, kljuc=TAJNA)[0])

    def test_nema_potpisa(self):
        self.assertEqual(wp.provjeri(TIJELO, None, kljuc=TAJNA), (False, "nema potpisa"))
        self.assertEqual(wp.provjeri(TIJELO, "", kljuc=TAJNA), (False, "nema potpisa"))

    def test_krivi_oblik(self):
        hexa = wp.izracunaj(TIJELO, TAJNA)[len("sha256="):]
        self.assertEqual(wp.provjeri(TIJELO, hexa, kljuc=TAJNA), (False, "krivi oblik potpisa"))

    def test_bez_tajne_propusta(self):
        with mock.patch.dict(os.environ, {"WHATSAPP_APP_SECRET": ""}):
            self.assertFalse(wp.ukljuceno())
            self.assertEqual(wp.provjeri(TIJELO, None), (True, "bez_tajne"))

    def test_tajna_iz_okoline(self):
        with mock.patch.dict(os.environ, {"WHATSAPP_APP_SECRET": TAJNA}):
            self.assertTrue(wp.ukljuceno())
            self.assertTrue(wp.provjeri(TIJELO, wp.izracunaj(TIJELO, TAJNA))[0])
            self.assertFalse(wp.provjeri(TIJELO, None)[0])


class _Zahtjev:
    def __init__(self, tijelo, potpis=None):
        self._tijelo = tijelo
        self.headers = {} if potpis is None else {wp.ZAGLAVLJE: potpis}

    async def read(self):
        return self._tijelo


@unittest.skipIf(web_api is None, "aiohttp nije instaliran")
class TestRuta(unittest.TestCase):
    def _posalji(self, potpis):
        with mock.patch.object(web_api, "_obradi_wa_event") as obrada:
            odg = asyncio.run(web_api.handle_wa_webhook_event(_Zahtjev(TIJELO, potpis)))
        return odg, obrada

    def test_kriv_potpis_403(self):
        with mock.patch.dict(os.environ, {"WHATSAPP_APP_SECRET": TAJNA}):
            odg, obrada = self._posalji(wp.izracunaj(TIJELO, "kriva"))
        self.assertEqual(odg.status, 403)
        obrada.assert_not_called()

    def test_bez_potpisa_403(self):
        with mock.patch.dict(os.environ, {"WHATSAPP_APP_SECRET": TAJNA}):
            odg, obrada = self._posalji(None)
        self.assertEqual(odg.status, 403)
        obrada.assert_not_called()

    def test_ispravan_200(self):
        with mock.patch.dict(os.environ, {"WHATSAPP_APP_SECRET": TAJNA}):
            odg, obrada = self._posalji(wp.izracunaj(TIJELO, TAJNA))
        self.assertEqual(odg.status, 200)
        obrada.assert_called_once()

    def test_bez_tajne_200(self):
        with mock.patch.dict(os.environ, {"WHATSAPP_APP_SECRET": ""}):
            odg, obrada = self._posalji(None)
        self.assertEqual(odg.status, 200)
        obrada.assert_called_once()


if __name__ == "__main__":
    unittest.main()
