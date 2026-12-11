# ============================================================
#  Testovi — odgovori mozga kao WhatsApp „Odgovori" s citatom (Toni 11.12.2026.).
#
#    - „Zaprimljeno" / „Hvala, predano agentu" citira baš poruku na koju odgovara
#    - bot pamti zadatak → izvorna prijava; /posalji, /slika, /obavijest s „zadatak"
#      ili „odgovor_na" citiraju je (context.message_id)
#    - Meta odbije citat (4xx) → ista poruka bez citata, točno jednom
#    - bez zadatka/odgovor_na, ili zadatak s drugog broja → bez citata (kao dosad)
#    - slanje vozačima (bez reply_to) nepromijenjeno: nema „context"
#
#  Bez mreže: whatsapp._post i requests.post se mockiraju.
#  Pokreni iz korijena repoa:  python -m unittest discover -s tests -v
# ============================================================
import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock

import whatsapp
import whatsapp_mozak

try:
    import web_api            # treba aiohttp — bez njega preskoči samo testove rute
except ImportError:           # pragma: no cover
    web_api = None

BROJ = "385911112222"
DRUGI = "385933334444"
PRIJAVA = "wamid.PRIJAVA1"


class _Odg:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._d = data or {}

    def json(self):
        return self._d


class _Zahtjev:
    def __init__(self, tijelo):
        self._tijelo = tijelo
        self.headers = {"X-Api-Key": "tajna-test"}

    async def json(self):
        return self._tijelo


class _Baza(unittest.TestCase):
    odgovori_mete = None     # lista (status, data) za redom; None = uvijek 200

    def setUp(self):
        tmp = tempfile.mkdtemp()
        for ime, dat in (("_DATOTEKA", "wa.json"), ("_CITATI", "citati.json")):
            z = mock.patch.object(whatsapp_mozak, ime, os.path.join(tmp, dat))
            z.start()
            self.addCleanup(z.stop)
        os.environ["MOZAK_WA_KLJUC"] = "tajna-test"
        self.addCleanup(os.environ.pop, "MOZAK_WA_KLJUC", None)
        self.meta = []
        red = list(self.odgovori_mete or [])

        def lazni_post(put, tijelo):
            self.meta.append(tijelo)
            return red.pop(0) if red else (200, {"messages": [{"id": "wamid.x"}]})
        for z in (mock.patch.object(whatsapp, "_post", side_effect=lazni_post),
                  mock.patch.object(whatsapp, "_phone_id", return_value="PID")):
            z.start()
            self.addCleanup(z.stop)

    def _prijava(self, tekst="nalozi ne spremaju sliku", wamid=PRIJAVA, zadatak=55, broj=BROJ):
        msg = {"type": "text", "id": wamid, "text": {"body": tekst}}
        with mock.patch("requests.post", return_value=_Odg(200, {"preuzeto": True, "odgovor": "Zaprimljeno",
                                                                  "zadatak": zadatak})):
            self.assertTrue(whatsapp_mozak.ponudi(broj, "Marko", msg))


class TestZaprimljenoCitira(_Baza):
    def test_zaprimljeno_citira_prijavu(self):
        self._prijava()
        self.assertEqual(self.meta[-1]["text"]["body"], "Zaprimljeno")
        self.assertEqual(self.meta[-1]["context"], {"message_id": PRIJAVA})

    def test_hvala_citira_odgovor_a_zadatak_pamti_prvu_prijavu(self):
        self._prijava()
        # prijavitelj odgovara na pitanje agenta → isti zadatak; „Hvala" citira ODGOVOR
        self._prijava(tekst="da, na mobitelu", wamid="wamid.ODG2", zadatak=55)
        self.assertEqual(self.meta[-1]["context"], {"message_id": "wamid.ODG2"})
        self.assertEqual(whatsapp_mozak.citat_za(BROJ, 55), PRIJAVA)


@unittest.skipIf(web_api is None, "web_api treba aiohttp")
class TestRuteCitiraju(_Baza):
    def _ruta(self, h, tijelo):
        r = asyncio.run(h(_Zahtjev(tijelo)))
        return r.status

    def test_rijeseno_po_zadatku_citira_izvornu_prijavu(self):
        self._prijava()
        st = self._ruta(web_api.handle_wa_posalji_mozak, {"broj": BROJ, "tekst": "✅ Riješeno", "zadatak": 55})
        self.assertEqual(st, 200)
        self.assertEqual(self.meta[-1]["text"]["body"], "✅ Riješeno")
        self.assertEqual(self.meta[-1]["context"], {"message_id": PRIJAVA})

    def test_izricit_odgovor_na(self):
        self._prijava()
        self._ruta(web_api.handle_wa_posalji_mozak, {"broj": BROJ, "tekst": "❓ Pitanje", "odgovor_na": "wamid.Z9"})
        self.assertEqual(self.meta[-1]["context"], {"message_id": "wamid.Z9"})

    def test_pitanje_s_gumbima_citira(self):
        self._prijava()
        self._ruta(web_api.handle_wa_posalji_mozak,
                   {"broj": BROJ, "tekst": "❓ Na mobitelu?", "gumbi": ["Da", "Ne"], "zadatak": 55})
        self.assertEqual(self.meta[-1]["type"], "interactive")
        self.assertEqual(self.meta[-1]["context"], {"message_id": PRIJAVA})

    def test_slika_i_obavijest_citiraju(self):
        self._prijava()
        self._ruta(web_api.handle_wa_slika_mozak,
                   {"broj": BROJ, "url": "https://moj-mozak.fly.dev/wa/s/a.png", "opis": "x", "zadatak": 55})
        self.assertEqual(self.meta[-1]["type"], "image")
        self.assertEqual(self.meta[-1]["context"], {"message_id": PRIJAVA})
        self._ruta(web_api.handle_wa_obavijest_mozak,
                   {"broj": BROJ, "ime": "Marko", "tekst": "Riješeno", "zadatak": 55})
        self.assertEqual(self.meta[-1]["type"], "template")
        self.assertEqual(self.meta[-1]["context"], {"message_id": PRIJAVA})

    def test_bez_zadatka_ili_tudi_zadatak_bez_citata(self):
        self._prijava()
        self._prijava(broj=DRUGI, wamid="wamid.DRUGI", zadatak=77)
        self._ruta(web_api.handle_wa_posalji_mozak, {"broj": BROJ, "tekst": "bok"})
        self.assertNotIn("context", self.meta[-1])
        self._ruta(web_api.handle_wa_posalji_mozak, {"broj": BROJ, "tekst": "bok", "zadatak": 77})
        self.assertNotIn("context", self.meta[-1])


class TestMetaOdbijeCitat(_Baza):
    odgovori_mete = [(400, {"error": {"code": 131009, "message": "context not supported"}})]

    def test_ponovi_bez_citata_jednom(self):
        res = whatsapp.send_template(BROJ, "poruka_dispecera", "hr", reply_to=PRIJAVA)
        self.assertTrue(res["ok"])
        self.assertEqual(len(self.meta), 2)
        self.assertIn("context", self.meta[0])
        self.assertNotIn("context", self.meta[1])


class TestBezCitataIsto(_Baza):
    odgovori_mete = [(400, {"error": {"code": 131026}})]

    def test_bez_reply_to_nema_contexta_ni_ponavljanja(self):
        res = whatsapp.send_text(BROJ, "nalog")
        self.assertFalse(res["ok"])
        self.assertEqual(len(self.meta), 1)
        self.assertNotIn("context", self.meta[0])


if __name__ == "__main__":
    unittest.main()
