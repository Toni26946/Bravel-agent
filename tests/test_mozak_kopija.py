# ============================================================
#  Testovi — kopija WhatsApp razgovora u mozak (mozak_kopija.py, 10.12.2026.)
#
#    - bez MOZAK_WA_KLJUC se ništa ne šalje
#    - dolazna: tekst / slika / glasovna → ispravan tekst, smjer „ulaz", id poruke
#    - odlazna: nakon uspješnog _post ide kopija sa smjerom „izlaz"
#    - greška mreže ne ruši ništa
#
#  Bez mreže: requests.post se mockira, thread se izvrši odmah.
# ============================================================
import os
import tempfile
import unittest
from unittest import mock

import mozak_kopija
import whatsapp
import whatsapp_dostava


class _OdmahThread:
    def __init__(self, target, args=(), daemon=None):
        self.t, self.a = target, args

    def start(self):
        self.t(*self.a)


class TestMozakKopija(unittest.TestCase):
    def setUp(self):
        self.poslano = []
        self.p_post = mock.patch.object(mozak_kopija.requests, "post",
                                        side_effect=lambda url, json=None, headers=None, timeout=None:
                                        self.poslano.append((json, headers, timeout)))
        self.p_post.start()
        self.p_thr = mock.patch.object(mozak_kopija.threading, "Thread", _OdmahThread)
        self.p_thr.start()
        self.env = mock.patch.dict(os.environ, {"MOZAK_WA_KLJUC": "k"})
        self.env.start()
        self.tmp = tempfile.mkdtemp()
        self.p_db = mock.patch.object(whatsapp_dostava, "_DB", os.path.join(self.tmp, "d.db"))
        self.p_db.start()

    def tearDown(self):
        for p in (self.p_db, self.env, self.p_thr, self.p_post):
            p.stop()

    def test_bez_kljuca_nista(self):
        os.environ.pop("MOZAK_WA_KLJUC")
        mozak_kopija.dolazna("385911112222", "Marko", {"type": "text", "text": {"body": "bok"}})
        self.assertEqual(self.poslano, [])

    def test_dolazne_vrste(self):
        mozak_kopija.dolazna("385911112222", "Marko",
                             {"type": "text", "id": "wamid.A", "timestamp": "1765353600", "text": {"body": "bok"}})
        mozak_kopija.dolazna("385911112222", "385911112222", {"type": "image", "id": "B", "image": {"caption": "kvar"}})
        mozak_kopija.dolazna("385911112222", None, {"type": "audio", "id": "C"})
        t = [p[0] for p in self.poslano]
        self.assertEqual([x["tekst"] for x in t], ["bok", "[slika] kvar", "[glasovna]"])
        self.assertEqual(t[0]["smjer"], "ulaz")
        self.assertEqual(t[0]["id"], "wamid.A")
        self.assertEqual(t[0]["vrijeme"], "2025-12-10T08:00:00Z")
        self.assertEqual(t[1]["ime"], "")                       # ime = broj → prazno
        self.assertEqual(self.poslano[0][1], {"X-Mozak-WA": "k"})
        self.assertEqual(self.poslano[0][2], 3)

    def test_odlazna_nakon_posta(self):
        class _R:
            status_code = 200

            def json(self):
                return {"messages": [{"id": "wamid.X"}]}
        with mock.patch.dict(os.environ, {"WHATSAPP_SLANJE_ON": "1", "WHATSAPP_TOKEN": "t", "WHATSAPP_PHONE_ID": "1"}), \
                mock.patch.object(whatsapp.requests, "post",       # isti modul requests: graph → _R, mozak → zapis
                                  side_effect=lambda url, json=None, headers=None, timeout=None:
                                  self.poslano.append((json, headers, timeout)) if "moj-mozak" in url else _R()):
            whatsapp.send_text("385911112222", "Zaprimljeno")
        izl = [p[0] for p in self.poslano]
        self.assertEqual(len(izl), 1)
        self.assertEqual((izl[0]["smjer"], izl[0]["tekst"], izl[0]["id"]), ("izlaz", "Zaprimljeno", "izlaz:wamid.X"))

    def test_greska_mreze_ne_rusi(self):
        self.p_post.stop()
        with mock.patch.object(mozak_kopija.requests, "post", side_effect=OSError("nema mreže")):
            mozak_kopija.dolazna("385911112222", "Marko", {"type": "text", "text": {"body": "x"}})
        self.p_post.start()


if __name__ == "__main__":
    unittest.main()
