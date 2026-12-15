# ============================================================
#  Testovi — provjera prikolice pri izlasku s parkinga/radione (whatsapp_odlazak).
#  Pokreni iz korijena repoa:  python -m unittest discover -s tests -v
# ============================================================
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import contextmanager
from unittest import mock

import twilio_poziv
import whatsapp_odlazak as wo

RADIONA = (45.8758, 16.4142)       # Radiona
VANI = (45.8900, 16.4500)          # ~3 km dalje
RUB = (45.8758 + 0.0030, 16.4142)  # ~330 m — unutar histereze (250 + 150 m)
BROJ = "385911111111"
KOORD = "385922222222"


def _txt(t):
    return {"type": "text", "text": {"body": t}}


def _gumb(t):
    return {"type": "button", "button": {"text": t}}


def _odg(id_, title):
    return {"type": "interactive", "interactive": {"button_reply": {"id": id_, "title": title}}}


TOCNO = _odg("prikolica_tocno", "Da, točno")
NETOCNO = _odg("prikolica_netocno", "Ne")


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

        self.poslano, self.tekstovi, self.gumbi, self.postovi = [], [], [], []
        self.flota_ok = True
        self.izlaz = {"vozac": "Ivan Horvat", "telefon": BROJ, "jezik": "hr", "prikolica": "81",
                      "pitaj": True, "koordinator": {"ime": "Karthick", "telefon": KOORD}}

        self.regs = {}          # gb → registracija (šifrarnik Garažni brojevi u Floti)
        wo._REG_KES.clear()

        def flota_get(put_, par=None):
            if put_ == "/api/flota/izlaz-provjera":
                return dict(self.izlaz)
            if put_ == "/api/flota/registracija":
                par = par or {}
                if par.get("gb"):
                    return {"gb": par["gb"], "reg": self.regs.get(par["gb"])}
                r = "".join(ch for ch in str(par.get("reg") or "").upper() if ch.isalnum())
                pog = [g for g, v in self.regs.items() if v == r]
                return {"gb": pog[0] if len(pog) == 1 else None, "reg": r}
            return {"vozac": "Ivan Horvat"}

        def flota_post(put_, telo):
            self.postovi.append((put_, telo))
            return {"ok": True} if self.flota_ok else {"greska": "Flota OS HTTP 502"}

        wo.konfiguriraj(db, flota_get, flota_post, lambda ime: BROJ)
        self.patchevi = [
            mock.patch.object(wo.whatsapp, "send_template",
                              side_effect=lambda *a, **k: self.poslano.append((a, k)) or {"ok": True}),
            mock.patch.object(wo.whatsapp, "send_text",
                              side_effect=lambda to, t: self.tekstovi.append(t) or {"ok": True}),
            mock.patch.object(wo.whatsapp, "send_buttons",
                              side_effect=lambda to, t, b: self.gumbi.append((t, b)) or {"ok": True}),
        ]
        for p in self.patchevi:
            p.start()
        os.environ.pop("WHATSAPP_ODLAZAK_ZONE", None)
        for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_BROJ"):
            os.environ.pop(k, None)

    def tearDown(self):
        for p in self.patchevi:
            p.stop()
        self.dir.cleanup()
        os.environ.pop("WHATSAPP_ODLAZAK_ZONE", None)

    @staticmethod
    def _poz(gb, tocka):
        return [{"gb": gb, "lat": tocka[0], "lon": tocka[1]}]

    def _izadi(self, gb="363"):
        wo.obradi_ciklus(self._poz(gb, RADIONA))
        wo.obradi_ciklus(self._poz(gb, VANI))

    def _upisi(self):
        return [(t["vrsta"], t["prikolica_gb"], t.get("lokacija")) for _, t in self.postovi]

    # ---------- izlazak ----------

    def test_izlazak_salje_predlozak_s_prikolicom(self):
        wo.obradi_ciklus(self._poz("363", RADIONA))
        self.assertEqual(self.poslano, [])           # samo zapamti da je unutra
        wo.obradi_ciklus(self._poz("363", VANI))
        self.assertEqual(len(self.poslano), 1)
        args, kw = self.poslano[0]
        self.assertEqual((args[1], args[2]), (wo.PREDLOZAK, "hr"))
        vrijednosti = [p["text"] for p in kw["components"][0]["parameters"]]
        # vozaču bez „GB” (Toni 08.12.2026.: „kamion 363”, „prikolica 81”)
        self.assertEqual(vrijednosti, ["Ivan", "363", "Radiona", "81"])
        wo.obradi_odgovor(BROJ, "Ivan", _gumb("Da"))
        self.assertTrue(self.tekstovi and "GB" not in self.tekstovi[-1], self.tekstovi)

    def test_registracija_uz_broj(self):
        """Toni 08.12.2026.: vozači ne znaju garažne brojeve → uz broj u zagradi i registracija."""
        self.izlaz.update(kamion_reg="ZG1234AB", prikolica_reg="ZG5678CD")
        self.regs.update({"97": "ZG9999EE"})
        self._izadi()
        args, kw = self.poslano[0]
        vrijednosti = [p["text"] for p in kw["components"][0]["parameters"]]
        self.assertEqual(vrijednosti, ["Ivan", "363 (ZG 1234 AB)", "Radiona", "81 (ZG 5678 CD)"])
        wo.obradi_odgovor(BROJ, "Ivan", _gumb("Druga prikolica"))
        self.assertIn("registraciju", self.gumbi[-1][0])
        # vozač upiše REGISTRACIJU umjesto broja → GB iz šifrarnika → „točno?” → tek onda upis
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _txt("zg 9999-ee")))
        self.assertEqual(self.postovi, [])
        tekst, gumbi = self.gumbi[-1]
        self.assertEqual(tekst, "Prikolica 97 (ZG 9999 EE) — točno?")
        self.assertEqual([g[0] for g in gumbi], ["prikolica_tocno", "prikolica_netocno"])
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", TOCNO))
        self.assertEqual(self._upisi(), [("otkaceno", "81", "Radiona"), ("prikaceno", "97", None)])
        self.assertIn("97 (ZG 9999 EE)", self.tekstovi[-1])
        self.assertIn("363 (ZG 1234 AB)", self.tekstovi[-1])

    def test_nepoznata_registracija(self):
        self._izadi()
        wo.obradi_odgovor(BROJ, "Ivan", _gumb("Druga prikolica"))
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _txt("ZG 1111 XX")))
        self.assertEqual(self.postovi, [])
        self.assertIn("ZG 1111 XX", self.gumbi[-1][0])
        self.assertEqual(self.gumbi[-1][1][0][0], "prikolica_koord")   # ponudi „Javi Karthicku”
        self.assertIsNotNone(wo._dohvati_upit(BROJ))

    def test_netocno_pita_ponovno(self):
        self.regs.update({"97": "ZG9999EE"})
        self._izadi()
        wo.obradi_odgovor(BROJ, "Ivan", _gumb("Druga prikolica"))
        wo.obradi_odgovor(BROJ, "Ivan", _txt("97"))
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", NETOCNO))
        self.assertEqual(self.postovi, [])
        self.assertEqual(self.gumbi[-1][1][0][0], "prikolica_koord")
        wo.obradi_odgovor(BROJ, "Ivan", _txt("ZG-9999 EE"))
        self.assertIn("97 (ZG 9999 EE)", self.gumbi[-1][0])
        wo.obradi_odgovor(BROJ, "Ivan", _txt("da"))
        self.assertEqual(self._upisi(), [("otkaceno", "81", "Radiona"), ("prikaceno", "97", None)])

    def test_registracija_za_glas(self):
        self.assertEqual(wo.fmt_reg("zg-1234 ab"), "ZG 1234 AB")
        self.assertEqual(wo.fmt_reg("DBLAB123"), "DBLAB 123")
        self.assertEqual(wo.reg_govor("ZG12A"), "ze, ge, jedan, dva, a")
        self.assertEqual(wo.reg_govor("ZG12A", "en"), "Z, G, one, two, A")
        self.regs["363"] = "ZG12A"
        self.assertEqual(wo.vozilo_govor("363"), "363, registracija ze, ge, jedan, dva, a")
        self.assertEqual(wo.vozilo_govor("400"), "400")

    def test_bez_prikolice_u_sustavu_i_engleski(self):
        self.izlaz.update(prikolica=None, jezik="en")
        self._izadi()
        args, kw = self.poslano[0]
        self.assertEqual((args[1], args[2]), (wo.PREDLOZAK_NOVA, "en"))
        self.assertEqual(len(kw["components"][0]["parameters"]), 3)

    def test_flota_kaze_ne_pitaj(self):
        self.izlaz.update(pitaj=False, razlog="dizaličar bez prikolice")
        self._izadi()
        self.assertEqual(self.poslano, [])

    def test_prvi_put_vani_ne_pita_i_rub_ne_okida(self):
        wo.obradi_ciklus(self._poz("363", VANI))
        self.assertEqual(self.poslano, [])
        wo.obradi_ciklus(self._poz("363", RADIONA))
        wo.obradi_ciklus(self._poz("363", RUB))      # GPS skače po rubu
        self.assertEqual(self.poslano, [])

    def test_jednom_po_izlasku(self):
        for _ in range(2):
            self._izadi()
        self.assertEqual(len(self.poslano), 1)       # drugi izlazak unutar 2 h → tiho

    # ---------- odgovori ----------

    def test_da_potvrduje_ocekivanu(self):
        self._izadi()
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _gumb("Da")))
        self.assertEqual(self._upisi(), [("prikaceno", "81", None)])
        self.assertEqual(self.postovi[0][1]["vozac"], "Ivan Horvat")
        self.assertIn("prikolicu 81", self.tekstovi[-1])
        self.assertFalse(wo.obradi_odgovor(BROJ, "Ivan", _txt("82")))   # upit zatvoren

    def test_druga_pa_broj_otkaci_staru_na_parkingu(self):
        self._izadi()
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _gumb("Druga prikolica")))
        self.assertEqual(self.postovi, [])
        self.assertEqual(self.gumbi[-1][1][0][0], "prikolica_koord")
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _txt("GB 95")))
        self.assertEqual(self.postovi, [])                       # prvo „Prikolica 95 — točno?”
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", TOCNO))
        self.assertEqual(self._upisi(), [("otkaceno", "81", "Radiona"), ("prikaceno", "95", None)])

    def test_druga_pa_javi_karthicku(self):
        self._izadi()
        wo.obradi_odgovor(BROJ, "Ivan", _gumb("Other trailer"))
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", {
            "type": "interactive", "interactive": {"button_reply": {"id": "prikolica_koord",
                                                                    "title": "Javi Karthicku"}}}))
        args, kw = self.poslano[-1]
        self.assertEqual((args[0], args[1], args[2]), (KOORD, wo.PREDLOZAK_KOORD, "en"))
        vr = [p["text"] for p in kw["components"][0]["parameters"]]
        self.assertTrue(vr[-1].endswith("/prikapcanje"))
        self.assertEqual(self.postovi, [])

    def test_naknadni_odgovor_nakon_karthicka(self):
        """Stipo Lujić 10.12.2026.: „Javi Karthicku”, pa 7 min kasnije „DBL 507” — mora se upisati
        (bez „točno?”), Karthick dobije da samo potvrdi, a tekst poruka ostaje zapisan."""
        self.izlaz["prikolica"] = None
        self.regs.update({"323": "DBL507"})
        self._izadi("465")
        koord = _odg("prikolica_koord", "Javi Karthicku")
        self.assertTrue(wo.obradi_odgovor(BROJ, "Stipo", koord))
        self.assertEqual(self.poslano[-1][0][:2], (KOORD, wo.PREDLOZAK_KOORD))
        self.assertIn("upiši ovdje", self.tekstovi[-1])
        # obična poruka i dalje ide dalje (Telegram / ostalo)
        self.assertFalse(wo.obradi_odgovor(BROJ, "Stipo", _txt("ok hvala")))
        self.assertFalse(wo.obradi_odgovor(BROJ, "Stipo", _txt("da")))
        self.assertTrue(wo.obradi_odgovor(BROJ, "Stipo", _txt("DBL 507")))
        self.assertEqual(self._upisi(), [("prikaceno", "323", None)])
        self.assertIn("Karthick potvrdi", self.postovi[-1][1]["napomena"])
        self.assertIn("323", self.tekstovi[-1])
        vr = [p["text"] for p in self.poslano[-1][1]["components"][0]["parameters"]]
        self.assertEqual(self.poslano[-1][0][0], KOORD)
        self.assertIn("UPDATE", vr[4])
        self.assertIn("GB323", vr[4])
        self.assertIsNone(wo._dohvati_upit(BROJ))                       # riješeno → zatvoreno
        zapis = wo.poruke("465")
        self.assertEqual([(p["tekst"], p["ishod"]) for p in reversed(zapis)],
                         [("__koord__", "odgovor"), ("ok hvala", "nije_odgovor"),
                          ("da", "nije_odgovor"), ("DBL 507", "odgovor")])
        self.assertNotIn("broj", zapis[0])

    def test_nakon_karthicka_sat_vremena(self):
        self._izadi()
        wo.obradi_odgovor(BROJ, "Ivan", _odg("prikolica_koord", "Javi Karthicku"))
        with wo._db() as c:
            c.execute("UPDATE odlazak_upit SET koord_ts=koord_ts-?", (wo.NAKNADNO_S + 60,))
        self.assertFalse(wo.obradi_odgovor(BROJ, "Ivan", _txt("95")))   # prekasno → ide dalje
        self.assertEqual(self.postovi, [])

    def test_bez_prikolice_otkaci_na_parkingu(self):
        self._izadi()
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _gumb("Bez prikolice")))
        self.assertEqual(self._upisi(), [("otkaceno", "81", "Radiona")])
        self.assertIn("Radiona", self.tekstovi[-1])

    def test_da_bez_poznate_trazi_broj(self):
        self.izlaz["prikolica"] = None
        self._izadi()
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _gumb("Da")))
        self.assertEqual(self.postovi, [])
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _txt("77")))
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", TOCNO))
        self.assertEqual(self._upisi(), [("prikaceno", "77", None)])

    def test_neuspjeh_upisa_ostavlja_upit(self):
        self._izadi()
        self.flota_ok = False
        wo.obradi_odgovor(BROJ, "Ivan", _txt("81"))
        self.assertIn("nisam uspio", self.tekstovi[-1])
        self.flota_ok = True
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _txt("81")))

    def test_upit_ne_guta_ostale_poruke(self):
        self._izadi()
        for tekst in ("šaljem račun", "ok hvala", "gdje da parkiram?"):
            self.assertFalse(wo.obradi_odgovor(BROJ, "Ivan", _txt(tekst)), tekst)
        self.assertFalse(wo.obradi_odgovor(BROJ, "Ivan", {"type": "image"}))
        self.assertEqual(self.tekstovi, [])
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _txt("ZG 1234-AB")))
        self.assertIn("ne nalazim", self.gumbi[-1][0])   # tablica nije u šifrarniku (+ „Javi Karthicku”)

    def test_da_ne_pripada_paljenju_kad_ono_ceka(self):
        self._izadi()
        with mock.patch.object(wo, "_paljenje_ceka", return_value=True):
            self.assertFalse(wo.obradi_odgovor(BROJ, "Ivan", _txt("Da")))
            self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _gumb("Da")))   # gumb je naš

    def test_bez_upita_nista(self):
        self.assertFalse(wo.obradi_odgovor(BROJ, "Ivan", _txt("81")))

    # ---------- podsjetnici / poziv / koordinator ----------

    def _pomakni(self, sekundi):
        with wo._db() as c:
            c.execute("UPDATE odlazak_upit SET ts = ts - ?, zadnje = zadnje - ?", (sekundi, sekundi))

    def test_podsjetnici_pa_koordinator_bez_twilija(self):
        self._izadi()
        self._pomakni(301)
        wo.obradi_podsjetnike()
        # Toni 15.12.2026.: vozaču najviše 2 poruke
        self.assertEqual([a[1] for a, _ in self.poslano], [wo.PREDLOZAK] * 2)
        wo.obradi_podsjetnike()                      # premalo vremena → ništa
        self.assertEqual(len(self.poslano), 2)
        self._pomakni(301)
        wo.obradi_podsjetnike()                      # Twilio nije postavljen → Karthick
        self.assertEqual(self.poslano[-1][0][1], wo.PREDLOZAK_KOORD)
        self.assertEqual(len(self.poslano), 3)       # 2 vozaču + 1 Karthicku
        self._pomakni(301)
        wo.obradi_podsjetnike()                      # upit zatvoren → Karthicku samo jednom
        self.assertEqual(len(self.poslano), 3)
        self.assertFalse(wo.obradi_odgovor(BROJ, "Ivan", _gumb("Da")))   # upit zatvoren

    def test_poziv_samo_upozorenje(self):
        """Poziv = samo upozorenje (Toni 08.12.2026.): bez tipki; ide tek uz prekidač `poziv`=1."""
        self._izadi()
        # prekidač isključen → i uz postavljen Twilio nema poziva, ide Karthick
        wo.postavi("poziv", "0")
        for _ in range(2):
            self._pomakni(301)
            wo.obradi_podsjetnike()
        self._pomakni(301)
        with mock.patch.object(twilio_poziv, "konfiguriran", return_value=True), \
                mock.patch.object(twilio_poziv, "nazovi", return_value={"ok": True}) as nz:
            wo.obradi_podsjetnike()
        nz.assert_not_called()
        self.assertEqual(self.poslano[-1][0][1], wo.PREDLOZAK_KOORD)

    def test_poziv_ukljucen(self):
        self._izadi()
        wo.postavi("poziv", "1")
        for _ in range(2):
            self._pomakni(301)
            with mock.patch.object(twilio_poziv, "konfiguriran", return_value=True), \
                    mock.patch.object(twilio_poziv, "nazovi", return_value={"ok": True}) as nz:
                wo.obradi_podsjetnike()
        nz.assert_called_once()
        xml = nz.call_args[0][1]
        self.assertNotIn("Gather", xml)
        self.assertIn("Kamion 363 je izašao s lokacije Radiona", xml)
        self.assertIn("Hangup", xml)
        u = wo._dohvati_upit(BROJ)
        self.assertEqual(u["faza"], "zvano")
        # tipka na pozivu ništa ne bilježi
        self.assertIn("Hangup", wo.twilio_odgovor(u["token"], "1"))
        self.assertEqual(self._upisi(), [])
        # odgovor i dalje stiže WhatsAppom
        self.assertTrue(wo.obradi_odgovor(BROJ, "Ivan", _gumb("Da")))
        self.assertEqual(self._upisi(), [("prikaceno", "81", None)])
        wo.postavi("poziv", "0")

    def test_zone_i_env(self):
        nazivi = [z["naziv"] for z in wo.zone()]
        for n in ("Shopping centar", "Brezani", "Radiona", "Bad Soden", "Apital"):
            self.assertIn(n, nazivi)
        self.assertEqual(wo.zona_za(45.8742, 16.3966), "Apital")
        self.assertEqual(wo.zona_za(45.8809, 16.3899), "Shopping centar")
        os.environ["WHATSAPP_ODLAZAK_ZONE"] = "Apital=45.90,16.40,300; los"
        self.assertEqual(wo.zona_za(45.9001, 16.4001), "Apital")

    def test_prekidac_i_zone_iz_baze(self):
        os.environ.pop("WHATSAPP_ODLAZAK_ON", None)
        wo.postavi("ukljuceno", "0")
        self.assertFalse(wo._ukljuceno())
        wo.postavi("ukljuceno", "1")
        wo.postavi("zone", "Apital=45.95,16.45,200")
        self.assertTrue(wo._ukljuceno())
        self.assertEqual(wo.zona_za(45.9501, 16.4501), "Apital")
        with mock.patch.dict(os.environ, {"WHATSAPP_ODLAZAK_ON": "0"}):
            self.assertFalse(wo._ukljuceno())           # env ima prednost
        wo.postavi("ukljuceno", "0")
        wo.postavi("zone", "")

    def test_parse_prikolica(self):
        self.assertEqual(wo.parse_prikolica("prikolica 81"), "81")
        self.assertEqual(wo.parse_prikolica("gb081"), "081")
        self.assertIsNone(wo.parse_prikolica("ok"))
        self.assertIsNone(wo.parse_prikolica("81 i 82"))

    def test_je_tablica(self):
        for t in ("ZG 1234-AB", "ZG1234AB", "VŽ 123 AB", "DBL-AB 123"):
            self.assertTrue(wo._je_tablica(t), t)
        for t in ("81", "ok", "šaljem račun", "Da"):
            self.assertFalse(wo._je_tablica(t), t)


class TestTwilioPotpis(unittest.TestCase):
    def test_potpis(self):
        import base64
        import hashlib
        import hmac
        with mock.patch.dict(os.environ, {"TWILIO_AUTH_TOKEN": "tajna"}):
            url = "https://bravel-agent.fly.dev/twilio/prikolica?t=abc"
            par = {"Digits": "1", "CallSid": "CA1"}
            s = url + "CallSidCA1Digits1"
            p = base64.b64encode(hmac.new(b"tajna", s.encode(), hashlib.sha1).digest()).decode()
            self.assertTrue(twilio_poziv.potpis_ispravan(url, par, p))
            self.assertFalse(twilio_poziv.potpis_ispravan(url, par, "krivo"))


if __name__ == "__main__":
    unittest.main()
