import os
import unittest
from unittest import mock

import whatsapp_pozivi as wp

SDP = ("v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111 0 8\r\n"
       "a=rtpmap:111 opus/48000/2\r\na=rtpmap:0 PCMU/8000\r\na=rtpmap:8 PCMA/8000\r\n")

VALUE = {"contacts": [{"wa_id": "385991234567", "profile": {"name": "Ravi"}}],
         "calls": [{"id": "wacid.ABCDEFGHIJKLMNOP", "event": "connect", "direction": "USER_INITIATED",
                    "from": "385991234567", "session": {"sdp_type": "offer", "sdp": SDP}}]}


class _Odg:
    def __init__(self, status, data):
        self.status_code, self._d, self.text = status, data, ""

    def json(self):
        return self._d


class TestPoziviObrada(unittest.TestCase):
    def test_iskljuceno_po_defaultu(self):
        with mock.patch.dict(os.environ, {"WA_POZIVI_PROBA": ""}), \
                mock.patch.object(wp, "proslijedi_floti") as pr:
            self.assertEqual(wp.obradi(VALUE), [])
            pr.assert_not_called()

    def test_sazetak_bez_punog_broja_i_sdp(self):
        with mock.patch.dict(os.environ, {"WA_POZIVI_PROBA": "1"}):
            rez = wp.obradi(VALUE, proslijedi=False)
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

    def test_prosljeduje_floti_s_imenom(self):
        with mock.patch.dict(os.environ, {"WA_POZIVI_PROBA": "1", "FLOTA_OS_KEY": "k"}), \
                mock.patch.object(wp.requests, "post", return_value=_Odg(200, {})) as post:
            self.assertTrue(wp.proslijedi_floti(VALUE["calls"][0], "Ravi"))
        url = post.call_args[0][0]
        self.assertTrue(url.endswith("/api/wa-pozivi/dogadaj"))
        self.assertEqual(post.call_args[1]["headers"]["X-Api-Key"], "k")
        self.assertEqual(post.call_args[1]["json"]["ime"], "Ravi")
        self.assertEqual(wp._ime_iz_kontakata(VALUE, VALUE["calls"][0]), "Ravi")

    def test_bez_kljuca_ne_prosljeduje(self):
        with mock.patch.dict(os.environ, {"FLOTA_OS_KEY": ""}), \
                mock.patch.object(wp.requests, "post") as post:
            self.assertFalse(wp.proslijedi_floti({}, None))
            post.assert_not_called()


class TestPoziviAkcija(unittest.TestCase):
    def _env(self, uklj="1"):
        return mock.patch.dict(os.environ, {"WA_POZIVI_PROBA": uklj, "WHATSAPP_TOKEN": "t",
                                            "WHATSAPP_PHONE_ID": "123"})

    def test_bez_zastavice_nista_ne_salje(self):
        with self._env(""), mock.patch.object(wp.requests, "post") as post:
            r = wp.akcija("wacid.X", "accept", "v=0\r\n")
            self.assertFalse(r["ok"])
            post.assert_not_called()

    def test_odlazni_poziv_nije_dopusten(self):
        with self._env(), mock.patch.object(wp.requests, "post") as post:
            self.assertFalse(wp.akcija("wacid.X", "connect", "v=0\r\n")["ok"])
            self.assertFalse(wp.akcija("krivo", "terminate")["ok"])
            self.assertFalse(wp.akcija("wacid.X", "accept", None)["ok"])
            post.assert_not_called()

    def test_accept_salje_sdp_answer(self):
        with self._env(), mock.patch.object(wp.requests, "post",
                                            return_value=_Odg(200, {"success": True})) as post:
            r = wp.akcija("wacid.X", "accept", "v=0\r\nodgovor")
        self.assertTrue(r["ok"])
        self.assertTrue(post.call_args[0][0].endswith("/123/calls"))
        tijelo = post.call_args[1]["json"]
        self.assertEqual(tijelo["action"], "accept")
        self.assertEqual(tijelo["session"], {"sdp_type": "answer", "sdp": "v=0\r\nodgovor"})

    def test_terminate_bez_sdp(self):
        with self._env(), mock.patch.object(wp.requests, "post",
                                            return_value=_Odg(200, {"success": True})) as post:
            self.assertTrue(wp.akcija("wacid.X", "terminate")["ok"])
        self.assertNotIn("session", post.call_args[1]["json"])

    def test_greska_mete(self):
        with self._env(), mock.patch.object(wp.requests, "post",
                                            return_value=_Odg(400, {"error": {"code": 138006}})):
            r = wp.akcija("wacid.X", "reject")
        self.assertFalse(r["ok"])
        self.assertEqual(r["status"], 400)


if __name__ == "__main__":
    unittest.main()
