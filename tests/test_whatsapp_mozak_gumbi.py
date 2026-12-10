# ============================================================
#  Testovi — WhatsApp asistent: ponuđeni odgovori kao gumbi (10.12.2026.).
#
#    - /api/whatsapp/posalji s „gumbi" šalje interaktivnu poruku (reply-gumbi, id mozak_N),
#      sa slikom kao zaglavljem; bez „gumbi" ostaje obična tekstualna poruka
#    - neispravni gumbi (>3, >20 znakova, prazni, duplikati) → 400, ništa se ne šalje
#    - klik na gumb mozga ide mozgu kao obična tekstualna poruka (tekst gumba)
#    - gumbi ostalih tokova (prikolica, paljenje) mozgu se NE nude
#
#  Bez mreže: whatsapp._post / send_text i requests.post se mockiraju.
#  Pokreni iz korijena repoa:  python -m unittest discover -s tests -v
# ============================================================
import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock

import whatsapp
import whatsapp_mozak
import whatsapp_odlazak

try:
    import web_api            # treba aiohttp — bez njega preskoči samo testove rute
except ImportError:           # pragma: no cover
    web_api = None

BROJ = "385911112222"
SLIKA = "https://moj-mozak.fly.dev/wa/s/abc.png"


class _Odg:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._d = data or {}

    def json(self):
        return self._d


class _Zahtjev:
    def __init__(self, tijelo, kljuc="tajna-test"):
        self._tijelo = tijelo
        self.headers = {"X-Api-Key": kljuc}

    async def json(self):
        return self._tijelo


def _klik(id_, title):
    return {"type": "interactive", "id": "wamid.k",
            "interactive": {"type": "button_reply", "button_reply": {"id": id_, "title": title}}}


class _Baza(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        z = mock.patch.object(whatsapp_mozak, "_DATOTEKA", os.path.join(self.tmp, "wa.json"))
        z.start()
        self.addCleanup(z.stop)
        os.environ["MOZAK_WA_KLJUC"] = "tajna-test"
        self.addCleanup(os.environ.pop, "MOZAK_WA_KLJUC", None)
        # sve što bi otišlo Meti
        self.meta = []
        z = mock.patch.object(whatsapp, "_post",
                              side_effect=lambda put, tijelo: self.meta.append(tijelo)
                              or (200, {"messages": [{"id": "wamid.x"}]}))
        z.start()
        self.addCleanup(z.stop)
        z = mock.patch.object(whatsapp, "_phone_id", return_value="PID")
        z.start()
        self.addCleanup(z.stop)


class TestProvjeraGumba(unittest.TestCase):
    def test_ispravni_i_prazni(self):
        self.assertEqual(whatsapp_mozak.provjeri_gumbe(None), ([], None))
        self.assertEqual(whatsapp_mozak.provjeri_gumbe([]), ([], None))
        self.assertEqual(whatsapp_mozak.provjeri_gumbe(["Da", " Ne  "]), (["Da", "Ne"], None))

    def test_neispravni(self):
        for g in (["a", "b", "c", "d"], ["x" * 21], ["Da", ""], ["Da", "da"], "Da"):
            naslovi, greska = whatsapp_mozak.provjeri_gumbe(g)
            self.assertIsNone(naslovi, g)
            self.assertTrue(greska, g)


@unittest.skipIf(web_api is None, "web_api treba aiohttp")
class TestRutaPosalji(_Baza):
    def _posalji(self, tijelo, ruta="posalji"):
        h = web_api.handle_wa_posalji_mozak if ruta == "posalji" else web_api.handle_wa_slika_mozak
        r = asyncio.run(h(_Zahtjev(tijelo)))
        return r.status, json.loads(r.text)

    def test_bez_gumba_ostaje_tekst(self):
        whatsapp_mozak._zapamti(BROJ)
        st, d = self._posalji({"broj": BROJ, "tekst": "Riješeno."})
        self.assertEqual((st, d["ok"]), (200, True))
        self.assertEqual(self.meta, [{"messaging_product": "whatsapp", "to": BROJ, "type": "text",
                                      "text": {"body": "Riješeno."}}])

    def test_gumbi_salju_interaktivnu_poruku(self):
        whatsapp_mozak._zapamti(BROJ)
        st, d = self._posalji({"broj": BROJ, "tekst": "Je li kamion spreman?", "gumbi": ["Da", "Ne", "Ne znam"]})
        self.assertEqual((st, d["ok"]), (200, True))
        self.assertEqual(len(self.meta), 1)
        inter = self.meta[0]["interactive"]
        self.assertEqual(self.meta[0]["type"], "interactive")
        self.assertEqual(inter["type"], "button")
        self.assertEqual(inter["body"]["text"], "Je li kamion spreman?")
        self.assertNotIn("header", inter)
        self.assertEqual([b["reply"] for b in inter["action"]["buttons"]],
                         [{"id": "mozak_1", "title": "Da"}, {"id": "mozak_2", "title": "Ne"},
                          {"id": "mozak_3", "title": "Ne znam"}])

    def test_gumbi_sa_slikom_kao_zaglavlje(self):
        whatsapp_mozak._zapamti(BROJ)
        st, _ = self._posalji({"broj": BROJ, "tekst": "Ovako?", "gumbi": ["Može"], "slika": SLIKA})
        self.assertEqual(st, 200)
        self.assertEqual(self.meta[0]["interactive"]["header"], {"type": "image", "image": {"link": SLIKA}})
        self.assertEqual(self.meta[0]["interactive"]["body"]["text"], "Ovako?")

    def test_ruta_slika_s_gumbima(self):
        whatsapp_mozak._zapamti(BROJ)
        st, _ = self._posalji({"broj": BROJ, "url": SLIKA, "opis": "Prijedlog", "gumbi": ["Može", "Ne"]},
                              ruta="slika")
        self.assertEqual(st, 200)
        inter = self.meta[0]["interactive"]
        self.assertEqual(inter["header"]["image"]["link"], SLIKA)
        self.assertEqual(inter["body"]["text"], "Prijedlog")
        self.assertEqual(len(inter["action"]["buttons"]), 2)

    def test_ruta_slika_bez_gumba_ostaje_slika(self):
        whatsapp_mozak._zapamti(BROJ)
        st, _ = self._posalji({"broj": BROJ, "url": SLIKA, "opis": "Prijedlog"}, ruta="slika")
        self.assertEqual(st, 200)
        self.assertEqual(self.meta[0]["type"], "image")

    def test_dug_tekst_ide_prvo_kao_poruka(self):
        whatsapp_mozak._zapamti(BROJ)
        dug = "x" * 1500
        st, _ = self._posalji({"broj": BROJ, "tekst": dug, "gumbi": ["Da"]})
        self.assertEqual(st, 200)
        self.assertEqual(self.meta[0]["type"], "text")
        self.assertEqual(self.meta[0]["text"]["body"], dug)
        self.assertEqual(self.meta[1]["type"], "interactive")

    def test_neispravni_gumbi_400_nista_ne_salje(self):
        whatsapp_mozak._zapamti(BROJ)
        for g in (["a", "b", "c", "d"], ["Ovo je predugačak tekst gumba"]):
            st, d = self._posalji({"broj": BROJ, "tekst": "?", "gumbi": g})
            self.assertEqual(st, 400)
            self.assertFalse(d["ok"])
        self.assertEqual(self.meta, [])

    def test_tuda_slika_400(self):
        whatsapp_mozak._zapamti(BROJ)
        st, _ = self._posalji({"broj": BROJ, "tekst": "?", "gumbi": ["Da"], "slika": "https://zlo.example/x.png"})
        self.assertEqual(st, 400)
        self.assertEqual(self.meta, [])

    def test_nepoznat_broj_403(self):
        st, _ = self._posalji({"broj": BROJ, "tekst": "?", "gumbi": ["Da"]})
        self.assertEqual(st, 403)
        self.assertEqual(self.meta, [])


class TestKlikIdeMozgu(_Baza):
    def test_klik_na_gumb_mozga_ide_kao_tekst(self):
        with mock.patch("requests.post", return_value=_Odg(200, {"preuzeto": True, "odgovor": ""})) as p:
            self.assertTrue(whatsapp_mozak.ponudi(BROJ, "Marko", _klik("mozak_2", "Ne")))
        tijelo = p.call_args.kwargs["json"]
        self.assertEqual(tijelo["tekst"], "Ne")
        self.assertFalse(tijelo["slika"])
        self.assertEqual(tijelo["id"], "wamid.k")

    def test_tudi_gumbi_ne_idu_mozgu(self):
        with mock.patch("requests.post") as p:
            self.assertFalse(whatsapp_mozak.ponudi(BROJ, "Marko", _klik("prikolica_tocno", "Točno")))
            self.assertFalse(whatsapp_mozak.ponudi(BROJ, "Marko", _klik("paljenje_da", "Da")))
            p.assert_not_called()

    def test_upit_o_prikolici_ne_jede_gumb_mozga(self):
        self.assertEqual(whatsapp_odlazak._tekst_poruke(_klik("mozak_1", "Da")), (None, False))
        self.assertEqual(whatsapp_odlazak._tekst_poruke(_klik("prikolica_tocno", "Točno")), ("__tocno__", True))


if __name__ == "__main__":
    unittest.main()
