"""Ruta vozila za APSOLUTNI raspon (od/do) — stari tjedni > 14 dana unatrag (kvar 09.12.2026.).
Mobilisis se ne zove: id_za_reg i get_history su zamijenjeni lažnima."""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import mobilisis  # noqa: E402


class TestPutanjaRaspon(unittest.TestCase):
    def setUp(self):
        self._id, self._hist = mobilisis.id_za_reg, mobilisis.get_history
        self.pozivi = []
        mobilisis.id_za_reg = lambda reg: 42
        mobilisis.get_history = lambda did, frm, to: self.pozivi.append((frm, to)) or []

    def tearDown(self):
        mobilisis.id_za_reg, mobilisis.get_history = self._id, self._hist

    def test_zadnjih_n_sati_kao_prije(self):
        rez = mobilisis.putanja_za_reg("ZG1", 6)
        frm, to = self.pozivi[0]
        self.assertAlmostEqual((to - frm).total_seconds(), 6 * 3600, delta=2)
        self.assertEqual(rez["id"], 42)

    def test_stari_tjedan_tocno_od_do(self):
        od = datetime(2026, 11, 15, 23, 0, tzinfo=timezone.utc)
        do = datetime(2026, 11, 22, 22, 59, 59, tzinfo=timezone.utc)
        rez = mobilisis.putanja_za_reg("ZG1", 336, od, do)
        self.assertEqual(self.pozivi[0], (od, do))
        self.assertEqual(rez["od"], "2026-11-15T23:00:00Z")

    def test_do_u_buducnosti_reze_na_sada(self):
        od = datetime.now(timezone.utc) - timedelta(hours=5)
        mobilisis.putanja_za_reg("ZG1", 6, od, od + timedelta(days=2))
        self.assertLessEqual(self.pozivi[0][1], datetime.now(timezone.utc))


if __name__ == "__main__":
    unittest.main()
