import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import whatsapp_cjenik  # noqa: E402


class TestCjenik(unittest.TestCase):
    def test_prepoznaje_samo_opis_cjenik(self):
        self.assertTrue(whatsapp_cjenik.je_cjenik({"type": "document", "document": {"id": "1", "caption": "Cjenik DI Novoselec"}}))
        self.assertFalse(whatsapp_cjenik.je_cjenik({"type": "image", "image": {"id": "1", "caption": "racun"}}))
        self.assertFalse(whatsapp_cjenik.je_cjenik({"type": "image", "image": {"id": "1"}}))
        self.assertFalse(whatsapp_cjenik.je_cjenik({"type": "text", "text": {"body": "cjenik"}}))

    def test_bez_kljuca_pusta_dalje(self):
        with mock.patch.dict(os.environ, {"IMENIK_KLJUC": ""}):
            self.assertFalse(whatsapp_cjenik.obradi("385", "x", {"type": "image", "image": {"id": "1", "caption": "cjenik X"}}))


if __name__ == "__main__":
    unittest.main()
