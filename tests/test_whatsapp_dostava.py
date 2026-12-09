# ============================================================
#  Testovi — statusi isporuke WhatsApp poruka (whatsapp_dostava).
#  Meta 200 ≠ isporučeno; neuspjeh stiže webhookom (status „failed").
#  131047 (zatvoren 24 h prozor) → sustav sam ponovi predloškom; Telegram se ne šalje.
#  Pokreni iz korijena repoa:  python -m unittest discover -s tests -v
# ============================================================
import os
import tempfile
import unittest

import whatsapp_dostava as wd

BROJ = "385911234567"


def _value(mid, status, errors=None, rid=BROJ):
    s = {"id": mid, "status": status, "recipient_id": rid}
    if errors is not None:
        s["errors"] = errors
    return {"statuses": [s]}


def _tekst(mid, tekst, to=BROJ):
    wd.zabiljezi_slanje({"messaging_product": "whatsapp", "to": to, "type": "text",
                         "text": {"body": tekst}}, {"messages": [{"id": mid}]})


class LaznaMeta:
    """Zamjena za whatsapp.send_template: bilježi pozive kao što bi to napravio whatsapp._post."""

    def __init__(self, ok=True, odbij_jezik=None):
        self.pozivi, self.ok, self.odbij_jezik, self.n = [], ok, odbij_jezik, 0

    def __call__(self, to, name, lang_code="en_US", components=None):
        self.pozivi.append((to, name, lang_code, components))
        if not self.ok or lang_code == self.odbij_jezik:
            return {"ok": False, "status": 404, "data": {"error": {"code": 132001, "message": "x"}}}
        self.n += 1
        mid = f"wamid.T{self.n}"
        wd.zabiljezi_slanje({"to": to, "type": "template", "template": {"name": name}},
                            {"messages": [{"id": mid}]})
        return {"ok": True, "status": 200, "data": {"messages": [{"id": mid}]}}


class TestDostava(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        wd._DB = os.path.join(self._dir.name, "wa.db")
        wd._inicijalizirano = None

    def tearDown(self):
        self._dir.cleanup()

    def test_id_iz_odgovora(self):
        self.assertEqual(wd.id_iz_odgovora({"ok": True, "data": {"messages": [{"id": "wamid.A"}]}}), "wamid.A")
        self.assertIsNone(wd.id_iz_odgovora({"ok": False, "data": {"error": {}}}))

    def test_neuspjela_isporuka_naloga(self):
        wd.zabiljezi_slanje({"to": BROJ, "type": "template", "template": {"name": "poruka_dispecera"}},
                            {"messages": [{"id": "wamid.A"}]})
        wd.zapamti("wamid.A", "nalog vozaču Rai Sagar", BROJ)
        n = wd.obradi_statuse(_value("wamid.A", "failed", [{"code": 131026, "title": "Message undeliverable"}]))
        self.assertEqual(len(n), 1)
        self.assertEqual(n[0]["opis"], "nalog vozaču Rai Sagar")
        self.assertIn("131026", n[0]["greska"])
        self.assertNotIn(BROJ, n[0]["maska"])       # broj nikad cijeli
        self.assertEqual(wd.stanje("wamid.A")["status"], "failed")
        self.assertEqual(wd.stvarno_stanje("wamid.A")["stanje"], "nije_isporuceno")
        # predložak se ne ponavlja
        meta = LaznaMeta()
        self.assertEqual(wd.rijesi_neuspjele(n, meta), [])
        self.assertEqual(meta.pozivi, [])
        # i vidi se u jutarnjem pregledu
        ne = wd.neisporuceno(24)
        self.assertEqual(len(ne), 1)
        self.assertEqual(ne[0]["opis"], "nalog vozaču Rai Sagar")

    def test_uspjesni_statusi_nisu_greska(self):
        _tekst("wamid.B", "bok")
        self.assertEqual(wd.obradi_statuse(_value("wamid.B", "sent")), [])
        self.assertEqual(wd.obradi_statuse(_value("wamid.B", "read")), [])
        self.assertEqual(wd.obradi_statuse(_value("wamid.B", "delivered")), [])
        self.assertEqual(wd.stanje("wamid.B")["status"], "read")   # ne ide unatrag
        self.assertEqual(wd.stvarno_stanje("wamid.B")["stanje"], "isporuceno")
        self.assertEqual(wd.neisporuceno(24), [])

    def test_nepoznata_poruka_i_los_ulaz(self):
        n = wd.obradi_statuse(_value("wamid.Z", "failed", [{"code": 131049}]))
        self.assertEqual(n[0]["opis"], "poruka")
        self.assertEqual(wd.obradi_statuse(None), [])
        self.assertEqual(wd.obradi_statuse({"messages": []}), [])

    def test_131047_ponovi_predloskom_jednom(self):
        _tekst("wamid.C", "Riješeno: popravljen je ispis naloga.\nHvala na prijavi!")
        n = wd.obradi_statuse(_value("wamid.C", "failed", [{"code": 131047}]))
        self.assertEqual(n[0]["kod"], 131047)
        meta = LaznaMeta()
        rez = wd.rijesi_neuspjele(n, meta)
        self.assertTrue(rez[0]["ok"])
        self.assertEqual(len(meta.pozivi), 1)
        to, ime, jezik, komp = meta.pozivi[0]
        self.assertEqual((to, ime, jezik), (BROJ, "poruka_dispecera", "hr"))
        param = komp[0]["parameters"][1]["text"]
        self.assertNotIn("\n", param)                       # Meta pravilo za parametar
        self.assertIn("popravljen je ispis naloga", param)
        # status: dok predložak nije potvrđen → poslano; ne na popisu neisporučenih
        self.assertEqual(wd.stvarno_stanje("wamid.C")["stanje"], "poslano")
        self.assertEqual(wd.neisporuceno(24), [])
        # Meta zna ponoviti isti webhook → NEMA duplikata
        n2 = wd.obradi_statuse(_value("wamid.C", "failed", [{"code": 131047}]))
        wd.rijesi_neuspjele(n2, meta)
        self.assertEqual(len(meta.pozivi), 1)
        # predložak isporučen → stvarno stanje originala = isporučeno
        wd.obradi_statuse(_value("wamid.T1", "delivered"))
        self.assertEqual(wd.stvarno_stanje("wamid.C")["stanje"], "isporuceno")

    def test_131047_i_predlozak_pao_ide_u_pregled_jednom(self):
        _tekst("wamid.D", "Molim te javi se uredu.")
        n = wd.obradi_statuse(_value("wamid.D", "failed", [{"code": 131047}]))
        wd.rijesi_neuspjele(n, LaznaMeta())
        wd.obradi_statuse(_value("wamid.T1", "failed", [{"code": 131026}]))
        ne = wd.neisporuceno(24)
        self.assertEqual(len(ne), 1)
        self.assertTrue(ne[0]["ponovljeno"])
        self.assertIn("131026", ne[0]["greska"])
        self.assertEqual(wd.stvarno_stanje("wamid.D")["stanje"], "nije_isporuceno")

    def test_131047_predlozak_odbijen_ide_u_pregled(self):
        _tekst("wamid.E", "Molim te javi se uredu.")
        n = wd.obradi_statuse(_value("wamid.E", "failed", [{"code": 131047}]))
        rez = wd.rijesi_neuspjele(n, LaznaMeta(ok=False))
        self.assertFalse(rez[0]["ok"])
        ne = wd.neisporuceno(24)
        self.assertEqual(len(ne), 1)
        self.assertIn("predložak nije uspio", ne[0]["greska"])
        self.assertEqual(wd.stvarno_stanje("wamid.E")["stanje"], "nije_isporuceno")

    def test_engleski_tekst_en_predlozak_s_rezervom_hr(self):
        _tekst("wamid.F", "Hi, your order is fixed. Please check the link and thank you!")
        n = wd.obradi_statuse(_value("wamid.F", "failed", [{"code": 131047}]))
        meta = LaznaMeta(odbij_jezik="en")         # en još nije odobren
        rez = wd.rijesi_neuspjele(n, meta)
        self.assertTrue(rez[0]["ok"])
        self.assertEqual([p[2] for p in meta.pozivi], ["en", "hr"])

    def test_dugi_tekst_u_dijelove(self):
        _tekst("wamid.G", "riječ " * 400)
        n = wd.obradi_statuse(_value("wamid.G", "failed", [{"code": 131047}]))
        meta = LaznaMeta()
        wd.rijesi_neuspjele(n, meta)
        self.assertGreater(len(meta.pozivi), 1)
        for p in meta.pozivi:
            self.assertLessEqual(len(p[3][0]["parameters"][1]["text"]), wd._MAX_PARAM)

    def test_gumbi_postaju_tekst(self):
        wd.zabiljezi_slanje({"to": BROJ, "type": "interactive", "interactive": {
            "type": "button", "body": {"text": "Voziš li danas?"},
            "action": {"buttons": [{"type": "reply", "reply": {"id": "da", "title": "Da"}},
                                   {"type": "reply", "reply": {"id": "ne", "title": "Ne"}}]}}},
            {"messages": [{"id": "wamid.H"}]})
        self.assertIn("Da / Ne", wd.stanje("wamid.H")["tekst"])

    def test_ime_iz_kontakta(self):
        wd.zapamti_kontakt(BROJ, "Laura Kraljiček")
        _tekst("wamid.I", "Riješeno.")
        n = wd.obradi_statuse(_value("wamid.I", "failed", [{"code": 131047}]))
        meta = LaznaMeta()
        wd.rijesi_neuspjele(n, meta)
        self.assertEqual(meta.pozivi[0][3][0]["parameters"][0]["text"], "Laura")

    def test_whatsapp_post_biljezi_svako_slanje(self):
        import whatsapp

        class Odg:
            status_code = 200

            def json(self):
                return {"messages": [{"id": "wamid.P"}]}

        stari_post = whatsapp.requests.post
        staro_env = {k: os.environ.get(k) for k in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID", "WHATSAPP_SLANJE_ON")}
        os.environ.update(WHATSAPP_TOKEN="t", WHATSAPP_PHONE_ID="1", WHATSAPP_SLANJE_ON="1")
        whatsapp.requests.post = lambda *a, **k: Odg()
        try:
            self.assertTrue(whatsapp.send_text(BROJ, "Riješeno, hvala!")["ok"])
        finally:
            whatsapp.requests.post = stari_post
            for k, v in staro_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        z = wd.stanje("wamid.P")
        self.assertEqual((z["vrsta"], z["tekst"], z["broj"]), ("text", "Riješeno, hvala!", BROJ))

    def test_jezik_teksta(self):
        self.assertEqual(wd.jezik_teksta("Molim te, javi se. Hvala"), "hr")
        self.assertEqual(wd.jezik_teksta("Thank you, the truck is ready"), "en")
        self.assertEqual(wd.jezik_teksta("Riješeno"), "hr")


if __name__ == "__main__":
    unittest.main()
