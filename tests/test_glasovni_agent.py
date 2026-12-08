# ============================================================
#  Testovi — AI glasovni agent (razgovor o prikolici), glasovni_agent.py
#  Pokreni iz korijena repoa:  python -m unittest tests.test_glasovni_agent -v
# ============================================================
import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

import glasovni_agent as ga
import whatsapp_odlazak as wo

BROJ = "385911111111"
KOORD = "385922222222"


def _sesija(**kw):
    p = dict(broj=BROJ, gb="363", zona="Radiona", ocekivana="81", vozac="Ivan Horvat", ime="Ivan",
             jezik="hr", suho=True, upit=None)
    p.update(kw)
    return ga._nova_sesija(**p)


class TestOdluke(unittest.TestCase):
    def setUp(self):
        self.model = mock.patch.object(ga, "_model_odluka", return_value=("nejasno", None))
        self.model.start()

    def tearDown(self):
        self.model.stop()

    def test_brza_odluka(self):
        s = _sesija()
        self.assertEqual(ga.brza_odluka("Da.", s), ("da", None))
        self.assertEqual(ga.brza_odluka("Ne, vučem 97", s), ("druga", "97"))
        self.assertEqual(ga.brza_odluka("da, 81", s), ("da", "81"))
        self.assertEqual(ga.brza_odluka("Bez prikolice!", s), ("bez", None))
        self.assertEqual(ga.brza_odluka("no trailer", s), ("bez", None))
        self.assertEqual(ga.brza_odluka("Ne.", s), ("druga", None))     # → „koji je broj?”
        self.assertIsNone(ga.brza_odluka("363", s))          # broj kamiona nije prikolica
        self.assertIsNone(ga.brza_odluka("pa ne znam baš", s))  # → model

    def test_da_potvrdi_i_suho(self):
        s = _sesija()
        tekst, kraj = ga.sljedeci_korak(s, "da")
        self.assertTrue(kraj)
        self.assertIn("prikolicu 81", tekst)
        self.assertNotIn("GB", tekst)
        self.assertEqual(s["radnje"], [{"vrsta": "prikaceno", "prikolica": "81", "kamion": "363"}])

    def test_druga_prikolica(self):
        s = _sesija()
        tekst, kraj = ga.sljedeci_korak(s, "ne, vučem 97")
        self.assertFalse(kraj)
        self.assertEqual(tekst, "Prikolica 97. Je li to točno?")     # prvo potvrda
        self.assertEqual(s["radnje"], [])
        tekst, kraj = ga.sljedeci_korak(s, "da")
        self.assertTrue(kraj)
        self.assertIn("97", tekst)
        self.assertEqual([r["vrsta"] for r in s["radnje"]], ["otkaceno", "prikaceno"])
        self.assertEqual(s["radnje"][0]["lokacija"], "Radiona")

    def test_netocno_pa_novi_broj(self):
        s = _sesija()
        ga.sljedeci_korak(s, "vučem 97")
        tekst, kraj = ga.sljedeci_korak(s, "ne")
        self.assertFalse(kraj)
        self.assertEqual(s["radnje"], [])
        tekst, kraj = ga.sljedeci_korak(s, "95")
        self.assertEqual(tekst, "Prikolica 95. Je li to točno?")
        tekst, kraj = ga.sljedeci_korak(s, "točno")
        self.assertTrue(kraj)
        self.assertEqual(s["radnje"][-1]["prikolica"], "95")

    def test_izgovorena_registracija(self):
        s = _sesija()
        with mock.patch.object(ga, "_gb_za_tablicu", side_effect=lambda r: "97" if r.upper() == "ZG5678CD" else None):
            self.assertEqual(ga.brza_odluka("vučem ZG 5678 CD", s), ("druga", "97"))
            self.assertIsNone(ga.brza_odluka("ne 12 ne znam", s) and None)
            tekst, kraj = ga.sljedeci_korak(s, "zg-5678-cd")
            self.assertFalse(kraj)
            self.assertIn("Prikolica 97", tekst)
            ga.sljedeci_korak(s, "je")
        self.assertEqual(s["radnje"][-1], {"vrsta": "prikaceno", "prikolica": "97", "kamion": "363"})

    def test_cetiri_znamenke_nisu_gb(self):
        s = _sesija()
        with mock.patch.object(ga, "_gb_za_tablicu", return_value=None):
            self.assertIsNone(ga.brza_odluka("registracija zagreb 4570 FP", s))   # → model

    def test_model_registracija_nepoznata(self):
        s = _sesija()
        with mock.patch.object(ga, "_model_odluka", return_value=("nepoznata_reg", None)):
            tekst, kraj = ga.sljedeci_korak(s, "ze ge nešto")
        self.assertFalse(kraj)
        self.assertEqual(tekst, ga._t("hr", "nepoznata_reg"))

    def test_bez_prikolice(self):
        s = _sesija()
        tekst, kraj = ga.sljedeci_korak(s, "bez prikolice")
        self.assertTrue(kraj)
        self.assertIn("ostaje na lokaciji Radiona", tekst)
        self.assertEqual(s["radnje"][0]["vrsta"], "otkaceno")

    def test_ne_pa_broj(self):
        s = _sesija()
        with mock.patch.object(ga, "_model_odluka", return_value=("druga", None)):
            tekst, kraj = ga.sljedeci_korak(s, "ne")
        self.assertFalse(kraj)
        self.assertEqual(tekst, ga._t("hr", "koji_broj"))
        tekst, kraj = ga.sljedeci_korak(s, "97")
        self.assertFalse(kraj)
        tekst, kraj = ga.sljedeci_korak(s, "da")
        self.assertTrue(kraj)
        self.assertIn("97", tekst)

    def test_nejasno_ponovi_pa_karthick(self):
        s = _sesija()
        tekst, kraj = ga.sljedeci_korak(s, "kaj?")
        self.assertFalse(kraj)
        self.assertIn("prikolicu 81", tekst)
        tekst, kraj = ga.sljedeci_korak(s, "hm")
        self.assertTrue(kraj)
        self.assertIn("Karthick", tekst)
        self.assertEqual(s["radnje"][-1]["vrsta"], "javi_karthicku")   # u probi samo zapis

    def test_engleski(self):
        s = _sesija(jezik="en")
        tekst, kraj = ga.sljedeci_korak(s, "yes")
        self.assertTrue(kraj)
        self.assertIn("trailer 81", tekst)


class TestTwiml(unittest.TestCase):
    def test_twiml(self):
        s = _sesija()
        x = ga.twiml_razgovor(s)
        self.assertIn("<ConversationRelay", x)
        self.assertIn('language="hr-HR"', x)
        self.assertIn("wss://", x)
        self.assertIn(s["token"], x)
        self.assertIn("Vučeš li prikolicu 81?", x)
        self.assertIn('ttsProvider="ElevenLabs"', x)
        self.assertNotIn("GB", x)

    def test_registracija_u_pozdravu(self):
        wo.zapamti_reg("363", "ZG1234AB")
        wo.zapamti_reg("81", "ZG5678CD")
        try:
            x = ga.twiml_razgovor(_sesija())
            self.assertIn("Kamion 363, registracija ze, ge, jedan, dva, tri, četiri, a, be je izašao", x)
            self.assertIn("prikolicu 81, registracija ze, ge, pet", x)
        finally:
            wo._REG_KES.clear()

    def test_proba_samo_tonijev_broj(self):
        with mock.patch.object(ga.twilio_poziv, "nazovi",
                               return_value={"ok": True, "status": 201, "data": {"sid": "CA1"}}) as n:
            r = ga.pokreni_probu("hr")
        self.assertTrue(r["ok"] and r["suho"])
        self.assertEqual(n.call_args[0][0], ga.PROBA_BROJ)
        self.assertEqual(ga.PROBA_BROJ, "385912319141")


class TestPraviUpis(unittest.TestCase):
    """Pravi razgovor (nije proba) upisuje isto kao WhatsApp gumbi i zatvara upit."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        put = os.path.join(self.dir.name, "t.db")

        @contextmanager
        def db():
            c = sqlite3.connect(put)
            c.row_factory = sqlite3.Row
            try:
                yield c
                c.commit()
            finally:
                c.close()

        self.postovi, self.predlosci = [], []
        wo.konfiguriraj(db, lambda p, q=None: {}, lambda p, t: self.postovi.append(t) or {"ok": True},
                        lambda ime: BROJ)
        wo._postavi_upit(BROJ, "363", "Ivan Horvat", "Radiona", "81", "hr", "Karthick", KOORD)
        self.p = mock.patch.object(wo.whatsapp, "send_template",
                                   side_effect=lambda *a, **k: self.predlosci.append(a) or {"ok": True})
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.dir.cleanup()

    def test_druga_upisuje_i_zatvara(self):
        s = _sesija(suho=False, upit=wo._dohvati_upit(BROJ))
        ga.sljedeci_korak(s, "vučem 97")
        self.assertEqual(self.postovi, [])
        ga.sljedeci_korak(s, "da")
        self.assertEqual([(t["vrsta"], t["prikolica_gb"]) for t in self.postovi],
                         [("otkaceno", "81"), ("prikaceno", "97")])
        self.assertIsNone(wo._dohvati_upit(BROJ))

    def test_nejasno_javlja_karthicku(self):
        s = _sesija(suho=False, upit=wo._dohvati_upit(BROJ))
        with mock.patch.object(ga, "_model_odluka", return_value=("nejasno", None)):
            ga.sljedeci_korak(s, "a")
            ga.sljedeci_korak(s, "b")
        self.assertEqual(self.predlosci[-1][0], KOORD)
        self.assertIsNone(wo._dohvati_upit(BROJ))

    def test_nazovi_agent_samo_uz_postavku(self):
        u = wo._dohvati_upit(BROJ)
        with mock.patch.object(ga, "nazovi_vozaca", return_value=True) as a, \
                mock.patch.object(wo.twilio_poziv, "nazovi", return_value={"ok": True}) as obican:
            wo._nazovi(u)
            self.assertFalse(a.called)
            self.assertTrue(obican.called)
            wo.postavi("poziv_nacin", "agent")
            wo._nazovi(u)
            self.assertTrue(a.called)


try:
    import aiohttp  # noqa: F401  (CI runner ga nema — tada se test preskače)
    _AIOHTTP = True
except ImportError:
    _AIOHTTP = False


@unittest.skipUnless(_AIOHTTP, "aiohttp nije instaliran")
class TestWebSocket(unittest.TestCase):
    """Cijeli tok preko aiohttp test klijenta: prompt → odgovor → end."""

    def test_razgovor(self):
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        s = _sesija()

        async def tok():
            app = web.Application()
            app.router.add_get("/twilio/razgovor", ga.ws_handler)
            with mock.patch.object(ga, "_trajanje_govora", return_value=0.01):
                async with TestClient(TestServer(app)) as cl:
                    r = await cl.get("/twilio/razgovor?t=krivo")
                    self.assertEqual(r.status, 403)
                    ws = await cl.ws_connect(f"/twilio/razgovor?t={s['token']}")
                    await ws.send_str(json.dumps({"type": "setup", "callSid": "CA1"}))
                    await ws.send_str(json.dumps({"type": "prompt", "voicePrompt": "Da, vučem.",
                                                  "lang": "hr-HR", "last": True}))
                    poruke = []
                    while True:
                        m = await asyncio.wait_for(ws.receive(), 5)
                        if m.type.name != "TEXT":
                            break
                        poruke.append(json.loads(m.data))
                        if poruke[-1]["type"] == "end":
                            break
                    await ws.close()
                    return poruke

        poruke = asyncio.run(tok())
        self.assertEqual([p["type"] for p in poruke], ["text", "end"])
        self.assertIn("prikolicu 81", poruke[0]["token"])
        self.assertEqual(s["ishod"], "prikačena 81")
        self.assertTrue(any(p["ishod"] == "prikačena 81" for p in ga.zadnje_probe()))


if __name__ == "__main__":
    unittest.main()
