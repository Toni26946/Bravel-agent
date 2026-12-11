import os
import unittest
from unittest import mock

import whatsapp_pozivi as wp

SDP = ("v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111 0 8\r\n"
       "a=rtpmap:111 opus/48000/2\r\na=rtpmap:0 PCMU/8000\r\na=rtpmap:8 PCMA/8000\r\n")

VALUE = {"calls": [{"id": "wacid.ABCDEFGHIJKLMNOP", "event": "connect", "direction": "USER_INITIATED",
                    "from": "385991234567", "session": {"sdp_type": "offer", "sdp": SDP}}]}


class TestPoziviProba(unittest.TestCase):
    def test_iskljuceno_po_defaultu(self):
        with mock.patch.dict(os.environ, {"WA_POZIVI_PROBA": ""}):
            self.assertEqual(wp.obradi(VALUE), [])

    def test_sazetak_bez_punog_broja_i_sdp(self):
        with mock.patch.dict(os.environ, {"WA_POZIVI_PROBA": "1"}):
            rez = wp.obradi(VALUE)
        self.assertEqual(len(rez), 1)
        s = rez[0]
        self.assertEqual(s["dogadaj"], "connect")
        self.assertEqual(s["kodeki"], ["OPUS", "PCMA", "PCMU"])
        self.assertNotIn("385991234567", str(s))
        self.assertNotIn("rtpmap", str(s))
        self.assertTrue(s["ima_sdp"])

    def test_poruke_bez_poziva(self):
        with mock.patch.dict(os.environ, {"WA_POZIVI_PROBA": "1"}):
            self.assertEqual(wp.obradi({"messages": [{"from": "1"}]}), [])
            self.assertEqual(wp.obradi({"calls": "krivo"}), [])


if __name__ == "__main__":
    unittest.main()
