# ============================================================
#  Testovi — upit vozaču o prikolici pri odlasku s baze (whatsapp_odlazak).
#  Pokreni iz korijena repoa:  python -m unittest discover -s tests -v
# ============================================================
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import contextmanager
from unittest import mock

import whatsapp_odlazak as wo

RADIONA = (45.8758, 16.4142)       # Radiona Bravel
VANI = (45.8900, 16.4500)          # ~3 km dalje
RUB = (45.8758 + 0.0030, 16.4142)  # ~330 m — unutar histereze (250 + 150 m)


class TestOdlazak(unittest.TestCase):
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

        self.poslano, self.tekstovi, self.postovi = [], [], []
        self.flota_ok = True

        def flota_post(put_, telo):
            self.postovi.append((put_, telo))
            return {"ok": True} if self.flota_ok else {"greska": "Flota OS HTTP 502"}

        wo.konfiguriraj(db, lambda p, par=None: {"vozac": "Ivan Horvat"}, flota_post,
                        lambda ime: "385911111111")
        self.p1 = mock.patch.object(wo.whatsapp, "send_template",
                                    side_effect=lambda *a, **k: self.poslano.append((a, k)) or {"ok": True})
        self.p2 = mock.patch.object(wo.whatsapp, "send_text",
                                    side_effect=lambda to, t: self.tekstovi.append(t) or {"ok": True})
        self.p1.start()
        self.p2.start()
        os.environ.pop("WHATSAPP_ODLAZAK_ZONE", None)

    def tearDown(self):
        self.p1.stop()
        self.p2.stop()
        self.dir.cleanup()
        os.environ.pop("WHATSAPP_ODLAZAK_ZONE", None)

    @staticmethod
    def _poz(gb, tocka):
        return [{"gb": gb, "lat": tocka[0], "lon": tocka[1]}]

    def test_izlazak_iz_baze_salje_upit(self):
        wo.obradi_ciklus(self._poz("363", RADIONA))
        self.assertEqual(self.poslano, [])           # samo zapamti da je unutra
        wo.obradi_ciklus(self._poz("363", VANI))
        self.assertEqual(len(self.poslano), 1)
        args, kw = self.poslano[0]
        self.assertEqual(args[1], wo.PREDLOZAK)
        vrijednosti = [p["text"] for p in kw["components"][0]["parameters"]]
        self.assertEqual(vrijednosti, ["Ivan", "GB363", "Radiona Bravel"])

    def test_prvi_put_vani_ne_pita_i_rub_ne_okida(self):
        wo.obradi_ciklus(self._poz("363", VANI))
        self.assertEqual(self.poslano, [])
        wo.obradi_ciklus(self._poz("363", RADIONA))
        wo.obradi_ciklus(self._poz("363", RUB))      # GPS skače po rubu
        self.assertEqual(self.poslano, [])

    def test_tihi_period(self):
        for _ in range(2):
            wo.obradi_ciklus(self._poz("363", RADIONA))
            wo.obradi_ciklus(self._poz("363", VANI))
        self.assertEqual(len(self.poslano), 1)       # drugi odlazak unutar 3 h → tiho

    def test_odgovor_broj_prikolice_upisuje_prikapcanje(self):
        wo.obradi_ciklus(self._poz("363", RADIONA))
        wo.obradi_ciklus(self._poz("363", VANI))
        potrosena = wo.obradi_odgovor("385911111111", "Ivan", {"type": "text", "text": {"body": "GB 81"}})
        self.assertTrue(potrosena)
        put, telo = self.postovi[-1]
        self.assertEqual(put, "/api/flota/prikapcanje")
        self.assertEqual((telo["prikolica_gb"], telo["kamion_gb"], telo["vrsta"], telo["vozac"]),
                         ("81", "363", "prikaceno", "Ivan Horvat"))
        self.assertIn("GB81", self.tekstovi[-1])
        # upit je zatvoren → sljedeća poruka ide dalje (npr. na račune)
        self.assertFalse(wo.obradi_odgovor("385911111111", "Ivan", {"type": "text", "text": {"body": "82"}}))

    def test_bez_prikolice_gumb(self):
        wo.obradi_ciklus(self._poz("363", RADIONA))
        wo.obradi_ciklus(self._poz("363", VANI))
        self.assertTrue(wo.obradi_odgovor("385911111111", "Ivan",
                                          {"type": "button", "button": {"text": "Bez prikolice"}}))
        self.assertEqual(self.postovi, [])
        self.assertFalse(wo.obradi_odgovor("385911111111", "Ivan", {"type": "text", "text": {"body": "x"}}))

    def test_neuspjeh_upisa_ostavlja_upit(self):
        wo.obradi_ciklus(self._poz("363", RADIONA))
        wo.obradi_ciklus(self._poz("363", VANI))
        self.flota_ok = False
        wo.obradi_odgovor("385911111111", "Ivan", {"type": "text", "text": {"body": "81"}})
        self.assertIn("nisam uspio", self.tekstovi[-1])
        self.flota_ok = True
        self.assertTrue(wo.obradi_odgovor("385911111111", "Ivan", {"type": "text", "text": {"body": "81"}}))

    def test_slika_nije_odgovor_i_bez_upita(self):
        self.assertFalse(wo.obradi_odgovor("385911111111", "Ivan", {"type": "text", "text": {"body": "81"}}))
        wo.obradi_ciklus(self._poz("363", RADIONA))
        wo.obradi_ciklus(self._poz("363", VANI))
        self.assertFalse(wo.obradi_odgovor("385911111111", "Ivan", {"type": "image"}))

    def test_upit_ne_guta_ostale_poruke(self):
        """Otvoreni upit hvata SAMO odgovor nalik prikolici; ostale poruke idu dalje,
        a upit ostaje otvoren (tjedni pregled 07.12.2026.)."""
        wo.obradi_ciklus(self._poz("363", RADIONA))
        wo.obradi_ciklus(self._poz("363", VANI))
        for tekst in ("Da", "šaljem račun", "ok hvala", "gdje da parkiram?"):
            self.assertFalse(wo.obradi_odgovor("385911111111", "Ivan",
                                               {"type": "text", "text": {"body": tekst}}), tekst)
        self.assertEqual(self.tekstovi, [])                  # vozaču ništa nije odgovoreno
        # tablica = pokušaj odgovora → potrošena, traži garažni broj
        self.assertTrue(wo.obradi_odgovor("385911111111", "Ivan",
                                          {"type": "text", "text": {"body": "ZG 1234-AB"}}))
        self.assertIn("garažni broj", self.tekstovi[-1])
        # pravi odgovor i dalje radi
        self.assertTrue(wo.obradi_odgovor("385911111111", "Ivan",
                                          {"type": "text", "text": {"body": "81"}}))
        self.assertEqual(self.postovi[-1][1]["prikolica_gb"], "81")

    def test_ne_pripada_paljenju_kad_ono_ceka(self):
        wo.obradi_ciklus(self._poz("363", RADIONA))
        wo.obradi_ciklus(self._poz("363", VANI))
        with mock.patch.object(wo, "_paljenje_ceka", return_value=True):
            self.assertFalse(wo.obradi_odgovor("385911111111", "Ivan",
                                               {"type": "button", "button": {"text": "Ne"}}))
        with mock.patch.object(wo, "_paljenje_ceka", return_value=False):
            self.assertTrue(wo.obradi_odgovor("385911111111", "Ivan",
                                              {"type": "button", "button": {"text": "Ne"}}))

    def test_je_tablica(self):
        for t in ("ZG 1234-AB", "ZG1234AB", "VŽ 123 AB", "DBL-AB 123"):
            self.assertTrue(wo._je_tablica(t), t)
        for t in ("81", "ok", "šaljem račun", "gdje da parkiram?", "Da"):
            self.assertFalse(wo._je_tablica(t), t)

    def test_dodatna_zona_iz_env(self):
        os.environ["WHATSAPP_ODLAZAK_ZONE"] = "Parking Apital=45.90,16.40,300; los"
        nazivi = [z["naziv"] for z in wo.zone()]
        self.assertIn("Parking Apital", nazivi)
        self.assertEqual(wo.zona_za(45.9001, 16.4001), "Parking Apital")

    def test_parse_prikolica(self):
        self.assertEqual(wo.parse_prikolica("prikolica 81"), "81")
        self.assertEqual(wo.parse_prikolica("gb081"), "081")
        self.assertIsNone(wo.parse_prikolica("ok"))
        self.assertIsNone(wo.parse_prikolica("81 i 82"))


if __name__ == "__main__":
    unittest.main()
