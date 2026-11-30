# ============================================================
#  Testovi — upozorenje „provjeri prikolicu" nakon stajanja (whatsapp_stajanje).
#  Pokreni iz korijena repoa:  python -m unittest discover -s tests -v
# ============================================================
import os
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

import whatsapp_stajanje as ws

PUMPA = (45.70, 16.10)          # daleko od svih baza
RADIONA = (45.8758, 16.4142)    # baza — tu se ne upozorava


class TestStajanje(unittest.TestCase):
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

        self.poslano = []
        ws.konfiguriraj(db, lambda p, par=None: {"vozac": "Ivan Horvat"}, lambda ime: "385911111111")
        self.p = mock.patch.object(ws.whatsapp, "send_template",
                                   side_effect=lambda *a, **k: self.poslano.append((a, k)) or {"ok": True})
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.dir.cleanup()

    @staticmethod
    def _poz(brzina, tocka=PUMPA, gb="363"):
        return [{"gb": gb, "lat": tocka[0], "lon": tocka[1], "brzina": brzina}]

    def test_stoji_10_min_jednom_upozori(self):
        ws.obradi_ciklus(self._poz(0), sada=1000)
        ws.obradi_ciklus(self._poz(0), sada=1000 + 9 * 60)
        self.assertEqual(self.poslano, [])
        ws.obradi_ciklus(self._poz(0), sada=1000 + 11 * 60)
        ws.obradi_ciklus(self._poz(0), sada=1000 + 30 * 60)
        self.assertEqual(len(self.poslano), 1)
        args, kw = self.poslano[0]
        self.assertEqual(args[1], ws.PREDLOZAK)
        self.assertEqual([p["text"] for p in kw["components"][0]["parameters"]], ["Ivan", "GB363", "10"])

    def test_kratko_stajanje_ne_okida(self):
        ws.obradi_ciklus(self._poz(0), sada=0)
        ws.obradi_ciklus(self._poz(50), sada=5 * 60)     # krenuo prije 10 min
        ws.obradi_ciklus(self._poz(0), sada=8 * 60)
        ws.obradi_ciklus(self._poz(0), sada=16 * 60)     # novo stajanje tek 8 min
        self.assertEqual(self.poslano, [])

    def test_u_bazi_ne_upozorava(self):
        ws.obradi_ciklus(self._poz(0, RADIONA), sada=0)
        ws.obradi_ciklus(self._poz(0, RADIONA), sada=20 * 60)
        self.assertEqual(self.poslano, [])

    def test_tihi_period_i_novo_stajanje(self):
        ws.obradi_ciklus(self._poz(0), sada=0)
        ws.obradi_ciklus(self._poz(0), sada=11 * 60)     # 1. upozorenje
        ws.obradi_ciklus(self._poz(60), sada=15 * 60)
        ws.obradi_ciklus(self._poz(0), sada=20 * 60)
        ws.obradi_ciklus(self._poz(0), sada=31 * 60)     # < 60 min od prvog → tiho
        self.assertEqual(len(self.poslano), 1)
        ws.obradi_ciklus(self._poz(60), sada=90 * 60)
        ws.obradi_ciklus(self._poz(0), sada=95 * 60)
        ws.obradi_ciklus(self._poz(0), sada=106 * 60)    # novo stajanje, prošao sat
        self.assertEqual(len(self.poslano), 2)


if __name__ == "__main__":
    unittest.main()
