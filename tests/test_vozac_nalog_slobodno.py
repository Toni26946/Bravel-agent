# ============================================================
#  Testovi — POST /api/vozac/nalog s "slobodno": true (podsjetnik za inventuru, 09.12.2026.).
#  Slobodan tekst ide send_text (bez hrvatskog okvira predloška); bez zastavice ostaje predložak.
#  Pokreni iz korijena repoa:  python -m unittest discover -s tests -v
# ============================================================
import asyncio
import json
import unittest
from unittest import mock

try:
    import web_api            # treba aiohttp — u CI-ju (samo stdlib testovi) ga nema → preskoči
except ImportError:           # pragma: no cover
    raise unittest.SkipTest("web_api treba aiohttp")
import whatsapp
import whatsapp_dostava


class _Zahtjev:
    def __init__(self, tijelo):
        self._tijelo = tijelo
        self.headers = {}

    async def json(self):
        return self._tijelo


def _pozovi(tijelo):
    return asyncio.run(web_api.handle_vozac_nalog(_Zahtjev(tijelo)))


class VozacNalogSlobodno(unittest.TestCase):
    def setUp(self):
        self.zapamceno = []
        zakrpe = [
            mock.patch.object(web_api, "_check_key", lambda r: None),
            mock.patch.object(whatsapp, "is_configured", lambda: True),
            mock.patch.object(whatsapp_dostava, "zapamti",
                              lambda mid, opis, broj=None, jezik=None: self.zapamceno.append((mid, opis, jezik))),
        ]
        for z in zakrpe:
            z.start()
            self.addCleanup(z.stop)

    def test_slobodno_ide_kao_tekst_s_jezikom(self):
        tekst, predlozak = [], []
        with mock.patch.object(whatsapp, "send_text",
                               lambda to, t: tekst.append((to, t)) or {"ok": True, "data": {"messages": [{"id": "wamid.1"}]}}), \
             mock.patch.object(whatsapp, "send_template", lambda *a, **k: predlozak.append(a) or {"ok": True}):
            r = _pozovi({"vozac": "Akshay", "broj": "385911234567", "poruka": "Inventory: 2 of 17 racks done.",
                         "slobodno": True, "jezik": "en", "opis": "inventura podsjetnik"})
        self.assertEqual(r.status, 200)
        self.assertTrue(json.loads(r.text)["ok"])
        self.assertEqual(tekst, [("385911234567", "Inventory: 2 of 17 racks done.")])
        self.assertEqual(predlozak, [])
        self.assertEqual(self.zapamceno, [("wamid.1", "inventura podsjetnik", "en")])

    def test_bez_zastavice_ostaje_predlozak(self):
        tekst, predlozak = [], []
        with mock.patch.object(whatsapp, "send_text", lambda to, t: tekst.append(t) or {"ok": True}), \
             mock.patch.object(whatsapp, "send_template",
                               lambda to, name, lang, components=None: predlozak.append((name, lang))
                               or {"ok": True, "data": {"messages": [{"id": "wamid.2"}]}}):
            r = _pozovi({"vozac": "Ivić Ivo", "broj": "385911234567", "poruka": "Nalog"})
        self.assertEqual(r.status, 200)
        self.assertEqual(tekst, [])
        self.assertEqual(predlozak, [("poruka_dispecera", "hr")])
        self.assertEqual(self.zapamceno, [("wamid.2", "nalog vozaču Ivić Ivo", None)])


if __name__ == "__main__":
    unittest.main()
