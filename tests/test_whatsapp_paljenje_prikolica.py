# ============================================================
#  Testovi — paljenje kamiona: potvrda vozača + prikolica (#469, Veljko / Toni 30.11.2026.)
#  Pokreni iz korijena repoa:  python -m unittest discover -s tests -v
# ============================================================
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import contextmanager
import sys
import types
from unittest import mock

# whatsapp_racuni vuče telebot/Claude (CI instalira samo requests) — ovdje ne treba.
if "whatsapp_racuni" not in sys.modules:
    try:
        import whatsapp_racuni  # noqa: F401
    except Exception:
        sys.modules["whatsapp_racuni"] = types.SimpleNamespace(_drivers_map=lambda: {})

import whatsapp_paljenje as wp  # noqa: E402

BROJ = "385911111111"


class TestPaljenjePrikolica(unittest.TestCase):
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

        self.zapisi, self.postovi, self.dispecer, self.tekstovi, self.predlosci = [], [], [], [], []
        self.odjavljen_s = []
        self.prik_odg = {"ok": True}

        def zapisi(gb, vozac, vozi, odjavi=False):
            self.zapisi.append((gb, vozac, vozi, odjavi))
            return {"ok": True, "odjavljen_s": self.odjavljen_s if odjavi else []}

        def post(put_, telo):
            self.postovi.append((put_, telo))
            return self.prik_odg

        wp.konfiguriraj(db, lambda p, par=None: {"vozac": "Ivan Horvat"}, zapisi, post,
                        self.dispecer.append)
        self.patchevi = [
            mock.patch.object(wp.whatsapp, "send_template",
                              side_effect=lambda *a, **k: self.predlosci.append(a) or {"ok": True}),
            mock.patch.object(wp.whatsapp, "send_text",
                              side_effect=lambda to, t: self.tekstovi.append(t) or {"ok": True}),
            mock.patch.object(wp, "_telefon_za_ime", return_value=BROJ),
        ]
        for p in self.patchevi:
            p.start()
        os.environ["WHATSAPP_IGNITION_ON"] = "1"
        os.environ["WHATSAPP_PALJENJE_PRIKOLICA_ON"] = "1"

    def tearDown(self):
        for p in self.patchevi:
            p.stop()
        self.dir.cleanup()
        os.environ.pop("WHATSAPP_IGNITION_ON", None)
        os.environ.pop("WHATSAPP_PALJENJE_PRIKOLICA_ON", None)

    def _odgovor(self, tekst):
        return wp.obradi_odgovor(BROJ, "Ivan", {"type": "text", "text": {"body": tekst}})

    def _upit(self):
        wp._posalji_potvrdu("433")

    def test_da_pa_prikolica(self):
        self._upit()
        self._odgovor("da")
        self.assertEqual(self.zapisi[-1], ("433", "Ivan Horvat", True, True))
        self.assertIn("Koje priključno vozilo", self.tekstovi[-1])
        self._odgovor("GB 81")
        telo = self.postovi[-1][1]
        self.assertEqual((telo["prikolica_gb"], telo["kamion_gb"], telo["samo_slobodna"]),
                         ("81", "433", True))
        self.assertTrue(wp.ima_prikolicu("433"))
        self.assertIsNone(wp._dohvati_upit(BROJ))
        self.assertEqual(self.dispecer, [])

    def test_prikolica_na_drugom_kamionu_odbijena(self):
        self._upit()
        self._odgovor("da")
        self.prik_odg = {"ok": False, "zauzeta": True, "kamion_gb": "500"}
        self._odgovor("81")
        self.assertIn("se još vodi na kamionu GB500", self.tekstovi[-1])
        self.assertEqual(len(self.dispecer), 1)
        self.assertFalse(wp.ima_prikolicu("433"))
        self.assertEqual(wp._dohvati_upit(BROJ)["stanje"], "ceka_prikolicu")   # može upisati drugu
        self._odgovor("bez prikolice")
        self.assertIsNone(wp._dohvati_upit(BROJ))

    def test_odjava_sa_starog_kamiona_javi_dispeceru(self):
        self.odjavljen_s = ["500"]
        self._upit()
        self._odgovor("401")   # vozi drugi kamion
        self.assertIn(("433", "Ivan Horvat", False, False), self.zapisi)
        self.assertEqual(self.zapisi[-1], ("401", "Ivan Horvat", True, True))
        self.assertEqual(len(self.dispecer), 1)
        self.assertIn("odjavljen s GB500", self.dispecer[0])
        self.assertEqual(wp._dohvati_upit(BROJ)["gb"], "401")

    def test_bez_prikolice_pita_pri_svakom_paljenju(self):
        poz = [{"gb": "433", "motor": False}]
        with mock.patch.object(wp.mobilisis, "all_positions", side_effect=lambda: poz):
            wp.obradi_ciklus()                         # prvi put viđen (ugašen)
            poz[0]["motor"] = True
            wp.obradi_ciklus()                         # upaljen nakon kratkog gašenja
        self.assertEqual(len(self.predlosci), 1, "bez prikolice → pita i bez 6 h praga")
        self._odgovor("da")
        self._odgovor("bez")
        # Ponovno paljenje unutar 30 min → ne pita; nakon razmaka → pita
        with mock.patch.object(wp.mobilisis, "all_positions", side_effect=lambda: poz):
            poz[0]["motor"] = False
            wp.obradi_ciklus()
            poz[0]["motor"] = True
            wp.obradi_ciklus()
            self.assertEqual(len(self.predlosci), 1)
            with mock.patch.object(wp.time, "time", return_value=time.time() + 31 * 60):
                poz[0]["motor"] = False
                wp.obradi_ciklus()
                poz[0]["motor"] = True
                wp.obradi_ciklus()
        self.assertEqual(len(self.predlosci), 2)

    def test_s_prikolicom_vrijedi_stari_prag(self):
        wp.zapamti_prikolicu("433", "81")
        poz = [{"gb": "433", "motor": False}]
        with mock.patch.object(wp.mobilisis, "all_positions", side_effect=lambda: poz):
            wp.obradi_ciklus()
            poz[0]["motor"] = True
            wp.obradi_ciklus()
        self.assertEqual(self.predlosci, [], "kratko gašenje uz upisanu prikolicu → bez poruke")

    def test_bez_prekidaca_staro_ponasanje(self):
        os.environ.pop("WHATSAPP_PALJENJE_PRIKOLICA_ON")
        self._upit()
        self._odgovor("da")
        self.assertEqual(self.zapisi[-1], ("433", "Ivan Horvat", True, False))
        self.assertIsNone(wp._dohvati_upit(BROJ))
        self.assertNotIn("priključno", self.tekstovi[-1])


if __name__ == "__main__":
    unittest.main()
