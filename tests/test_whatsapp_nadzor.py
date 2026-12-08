# ============================================================
#  Testovi — AI nadzornik (08.12.2026.): odgovori osobe pod nadzorom idu mozgu, ne na Telegram.
#
#    - whatsapp_nadzor pamti broj → osoba (+ zadnji podsjetnik), istječe nakon 30 dana
#    - whatsapp_mozak.ponudi šalje mozgu polje „nadzor" samo za prijavljeni broj
#
#  Bez mreže: requests.post i whatsapp.send_text se mockiraju.
# ============================================================
import os
import tempfile
import time
import unittest
from unittest import mock

import whatsapp
import whatsapp_mozak
import whatsapp_nadzor


class _Odg:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._d = data or {}

    def json(self):
        return self._d


MSG = {"type": "text", "id": "wamid.9", "text": {"body": "trailer 102 is at the yard"}}


class TestWhatsappNadzor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.p1 = mock.patch.object(whatsapp_nadzor, "_DATOTEKA", os.path.join(self.tmp, "nadzor.json"))
        self.p2 = mock.patch.object(whatsapp_mozak, "_DATOTEKA", os.path.join(self.tmp, "wa.json"))
        self.p1.start()
        self.p2.start()
        os.environ["MOZAK_WA_KLJUC"] = "tajna-test"
        self.p_send = mock.patch.object(whatsapp, "send_text", return_value={"ok": True})
        self.p_send.start()

    def tearDown(self):
        self.p1.stop()
        self.p2.stop()
        self.p_send.stop()
        os.environ.pop("MOZAK_WA_KLJUC", None)

    def test_zapamti_i_osoba_za(self):
        self.assertIsNone(whatsapp_nadzor.osoba_za("385911112222"))
        self.assertTrue(whatsapp_nadzor.zapamti("091 111 2222", "Karthick"))
        self.assertEqual(whatsapp_nadzor.osoba_za("+385911112222")["osoba"], "Karthick")
        self.assertTrue(whatsapp_nadzor.zapamti("385911112222", "Karthick", "Please fix GB 433"))
        z = whatsapp_nadzor.osoba_za("385911112222")
        self.assertEqual(z["zadnja"], "Please fix GB 433")
        self.assertFalse(whatsapp_nadzor.zapamti("", "Karthick"))
        self.assertFalse(whatsapp_nadzor.zapamti("385911112222", ""))

    def test_istek_30_dana(self):
        whatsapp_nadzor.zapamti("385911112222", "Karthick")
        with mock.patch("time.time", return_value=time.time() + 31 * 86400):
            self.assertIsNone(whatsapp_nadzor.osoba_za("385911112222"))

    def test_ponudi_salje_nadzor_samo_za_prijavljene(self):
        with mock.patch("requests.post", return_value=_Odg(200, {"preuzeto": True, "odgovor": "Thanks"})) as p:
            whatsapp_mozak.ponudi("385933334444", "Netko", MSG)
            self.assertNotIn("nadzor", p.call_args.kwargs["json"])
        whatsapp_nadzor.zapamti("385911112222", "Karthick", "Please fix GB 433")
        with mock.patch("requests.post", return_value=_Odg(200, {"preuzeto": True, "odgovor": "Thanks"})) as p:
            self.assertTrue(whatsapp_mozak.ponudi("385911112222", "Raju", MSG))
            n = p.call_args.kwargs["json"]["nadzor"]
            self.assertEqual(n["osoba"], "Karthick")
            self.assertEqual(n["zadnja"], "Please fix GB 433")


if __name__ == "__main__":
    unittest.main()
