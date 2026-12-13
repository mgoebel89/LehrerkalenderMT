"""0.42.0: Vertraute Geraete - nach dem Code aus der App 30 Tage lang nur das Passwort."""
import http.client
import json
import shutil
import tempfile
import threading
import time
import unittest

from app import db, konten, server, totp

UHR = 1_800_000_000   # feste Zeit fuer die Tests ohne Server


class MitKonto(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.con = db.oeffnen(self.ordner)
        with db.transaktion(self.con):
            self.k = konten.anlegen(self.con, "gob", "Konto GOB", "admin", "geheim123", vorlaeufig=False)
            self.geheimnis = totp.geheimnis_neu()
            konten.totp_einschalten(self.con, self.k["id"], self.geheimnis,
                                    totp.code(self.geheimnis, totp.zaehler_jetzt(UHR)), uhr=UHR)

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.ordner, ignore_errors=True)

    def merken(self, uhr=UHR, name="Chrome unter Linux"):
        with db.transaktion(self.con):
            return konten.geraet_merken(self.con, self.k["id"], name, uhr=uhr)

    def anmelden(self, wert, uhr=UHR, passwort="geheim123"):
        return konten.anmelden(self.con, "gob", passwort, uhr=uhr, geraete={self.k["id"]: wert} if wert else None)


class Konten(MitKonto):
    def test_ohne_geraet_wird_der_code_verlangt(self):
        wert, _, zwischen = self.anmelden(None)
        self.assertIsNone(wert)
        self.assertTrue(zwischen)

    def test_vertrautes_geraet_braucht_nur_das_passwort(self):
        g = self.merken()
        wert, konto, zwischen = self.anmelden(g, uhr=UHR + 29 * 86400)
        self.assertIsNone(zwischen)
        self.assertEqual(konten.sitzung_pruefen(self.con, wert, uhr=UHR + 29 * 86400)["kuerzel"], "gob")
        # das Passwort bleibt Pflicht
        with self.assertRaises(konten.KontoFehler):
            self.anmelden(g, passwort="falsch1234")

    def test_nach_30_tagen_wieder_mit_code(self):
        g = self.merken()
        self.assertIsNone(self.anmelden(g, uhr=UHR + 30 * 86400 - 1)[2])
        self.assertTrue(self.anmelden(g, uhr=UHR + 30 * 86400 + 1)[2])   # keine Verlaengerung durch Benutzung

    def test_falscher_oder_fremder_wert_hilft_nicht(self):
        g = self.merken()
        self.assertTrue(self.anmelden(g[:-1] + ("A" if g[-1] != "A" else "B"))[2])
        with db.transaktion(self.con):
            andere = konten.anlegen(self.con, "rei", "Konto REI", "lehrkraft", "geheim456", vorlaeufig=False)
        # das Cookie von gob gilt nicht fuer ein anderes Konto
        self.assertFalse(konten.geraet_pruefen(self.con, andere["id"], g, uhr=UHR))
        # in der Datenbank steht nur die Pruefsumme
        self.assertFalse(self.con.execute("SELECT 1 FROM vertrautes_geraet WHERE kennung = ?", (g,)).fetchone())

    def test_erlischt_bei_passwort_sperre_und_faktor(self):
        for aktion in ("passwort", "admin_passwort", "sperre", "faktor_aus", "faktor_zurueck"):
            with self.subTest(aktion=aktion):
                if aktion in ("faktor_aus", "faktor_zurueck") and not konten.holen(self.con, self.k["id"])["zweiter_faktor"]:
                    with db.transaktion(self.con):
                        self.geheimnis = totp.geheimnis_neu()
                        konten.totp_einschalten(self.con, self.k["id"], self.geheimnis,
                                                totp.code(self.geheimnis, totp.zaehler_jetzt()))
                g = self.merken(uhr=time.time())
                self.assertTrue(konten.geraet_pruefen(self.con, self.k["id"], g))
                with db.transaktion(self.con):
                    if aktion == "passwort":
                        konten.passwort_aendern(self.con, self.k["id"], "geheim123", "geheim999")
                        konten.passwort_setzen(self.con, self.k["id"], "geheim123", vorlaeufig=False)
                    elif aktion == "admin_passwort":
                        konten.passwort_setzen(self.con, self.k["id"], "geheim123", vorlaeufig=False)
                    elif aktion == "sperre":
                        konten.anlegen(self.con, "adm%d" % len(aktion), "Zweiter Admin", "admin", "geheim789", vorlaeufig=False)
                        konten.aendern(self.con, self.k["id"], gesperrt=True)
                        konten.aendern(self.con, self.k["id"], gesperrt=False)
                    elif aktion == "faktor_aus":
                        konten.totp_ausschalten(self.con, self.k["id"], "geheim123")
                    else:
                        konten.totp_zuruecksetzen(self.con, self.k["id"])
                self.assertFalse(konten.geraet_pruefen(self.con, self.k["id"], g))
                self.assertEqual(konten.geraete(self.con, self.k["id"]), [])

    def test_veralteter_stand_gilt_nicht(self):
        """Auch ohne Loeschen der Zeile: aendert sich der Stand des Kontos, ist das Geraet ungueltig."""
        g = self.merken()
        self.con.execute("UPDATE lehrkraft SET stand = stand + 1 WHERE id = ?", (self.k["id"],))
        self.assertTrue(self.anmelden(g)[2])

    def test_liste_vergessen_und_hoechstzahl(self):
        g1 = self.merken(name="Chrome unter Linux")
        g2 = self.merken(uhr=UHR + 60, name="Edge unter Windows")
        liste = konten.geraete(self.con, self.k["id"], g2, uhr=UHR + 120)
        self.assertEqual([x["name"] for x in liste if x["dieses"]], ["Edge unter Windows"])
        self.assertEqual(len(liste), 2)
        self.assertRegex(liste[0]["bis"], r"^\d{4}-\d{2}-\d{2}$")
        with db.transaktion(self.con):
            konten.geraet_vergessen(self.con, self.k["id"], [x["id"] for x in liste if x["dieses"]][0])
        self.assertTrue(self.anmelden(g2)[2])
        self.assertIsNone(self.anmelden(g1)[2])
        with self.assertRaises(konten.KontoFehler):
            konten.geraet_vergessen(self.con, self.k["id"], 99999)
        for i in range(konten.GERAETE_MAX + 3):
            self.merken(uhr=UHR + 200 + i)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM vertrautes_geraet").fetchone()[0], konten.GERAETE_MAX)
        with db.transaktion(self.con):
            self.assertEqual(konten.geraete_vergessen(self.con, self.k["id"]), konten.GERAETE_MAX)

    def test_nur_mit_zweitem_faktor(self):
        with db.transaktion(self.con):
            konten.totp_ausschalten(self.con, self.k["id"], "geheim123")
            with self.assertRaises(konten.KontoFehler):
                konten.geraet_merken(self.con, self.k["id"], "x")

    def test_geraetename(self):
        for ua, name in (
                ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36", "Chrome unter Linux"),
                ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 Edg/131.0", "Edge unter Windows"),
                ("Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0", "Firefox unter Linux"),
                ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Version/18.1 Mobile/15E148 Safari/604.1", "Safari unter iPhone"),
                ("", "Browser")):
            with self.subTest(ua=ua):
                self.assertEqual(konten.geraet_name(ua), name)


class Migration(unittest.TestCase):
    def test_migration_35(self):
        ordner = tempfile.mkdtemp()
        try:
            con = db.oeffnen(ordner)
            self.assertGreaterEqual(con.execute("PRAGMA user_version").fetchone()[0], 35)
            spalten = [z[1] for z in con.execute("PRAGMA table_info(vertrautes_geraet)")]
            self.assertEqual(spalten, ["id", "lehrkraft_id", "kennung", "name", "angelegt", "zuletzt", "ablauf", "stand"])
            con.close()
        finally:
            shutil.rmtree(ordner, ignore_errors=True)


class UeberServer(unittest.TestCase):
    """Ganzer Ablauf mit echten Cookies (mehrere Set-Cookie je Antwort)."""

    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        db.oeffnen(self.ordner).close()
        self.server = server.HTTPServer(("127.0.0.1", 0), server.Handler, db.pfad(self.ordner))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.dose = {}
        server.sperren_zuruecksetzen()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.ordner, ignore_errors=True)

    def anfrage(self, methode, pfad, daten=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        koepfe = {"Content-Type": "application/json", "X-Lehrerkalender": "1",
                  "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"}
        if self.dose:
            koepfe["Cookie"] = "; ".join("%s=%s" % p for p in self.dose.items())
        c.request(methode, pfad, body=json.dumps(daten).encode() if daten is not None else None, headers=koepfe)
        r = c.getresponse()
        inhalt = r.read()
        self.gesetzt = r.msg.get_all("Set-Cookie") or []
        for zeile in self.gesetzt:
            name, _, rest = zeile.partition("=")
            wert = rest.split(";")[0]
            if "Max-Age=0" in zeile:
                self.dose.pop(name, None)
            else:
                self.dose[name] = wert
        c.close()
        return r.status, json.loads(inhalt)

    def abmelden(self):
        self.anfrage("POST", "/api/abmelden", {})
        self.assertNotIn("lkmt", self.dose)
        # Sitzungs-Cookies derselben Sekunde sind gleich; das abgemeldete waere sonst gleich wieder gesperrt
        sekunde = int(time.time())
        while int(time.time()) == sekunde:
            time.sleep(0.05)

    def test_ablauf(self):
        con = db.verbinden(db.pfad(self.ordner))
        code = konten.einrichtungscode(con)
        con.close()
        self.assertEqual(self.anfrage("POST", "/api/einrichtung", {"code": code, "kuerzel": "gob", "name": "Konto GOB",
                                                                   "passwort": "geheim123"})[0], 200)
        _, start = self.anfrage("POST", "/api/zweiter-faktor/beginnen", {})
        _, r = self.anfrage("POST", "/api/zweiter-faktor/einschalten",
                            {"geheimnis": start["geheimnis"], "code": totp.code(start["geheimnis"], totp.zaehler_jetzt())})
        ersatz = r["ersatzcodes"]
        lid = r["konto"]["id"]
        geraet = "lkmt_geraet_%d" % lid
        self.assertEqual(self.anfrage("GET", "/api/konto/geraete")[1]["geraete"], [])
        self.abmelden()

        # 1. ohne Haken: Code noetig, kein Geraete-Cookie
        _, r = self.anfrage("POST", "/api/anmelden", {"kuerzel": "gob", "passwort": "geheim123"})
        self.assertTrue(r["zweiter_faktor"])
        status, _ = self.anfrage("POST", "/api/anmelden/code", {"zwischen": r["zwischen"], "code": ersatz[0]})
        self.assertEqual(status, 200)
        self.assertNotIn(geraet, self.dose)
        self.abmelden()

        # 2. mit Haken: Geraete-Cookie (HttpOnly, SameSite=Strict, 30 Tage)
        _, r = self.anfrage("POST", "/api/anmelden", {"kuerzel": "gob", "passwort": "geheim123"})
        self.anfrage("POST", "/api/anmelden/code", {"zwischen": r["zwischen"], "code": ersatz[1], "merken": True})
        self.assertIn(geraet, self.dose)
        zeile = [z for z in self.gesetzt if z.startswith(geraet + "=")][0]
        self.assertIn("HttpOnly", zeile)
        self.assertIn("SameSite=Strict", zeile)
        self.assertIn("Max-Age=%d" % (30 * 86400), zeile)
        _, g = self.anfrage("GET", "/api/konto/geraete")
        self.assertEqual([(x["name"], x["dieses"]) for x in g["geraete"]], [("Chrome unter Linux", True)])
        self.abmelden()
        self.assertIn(geraet, self.dose)   # Abmelden vergisst das Geraet nicht

        # 3. jetzt nur das Passwort
        status, r = self.anfrage("POST", "/api/anmelden", {"kuerzel": "gob", "passwort": "geheim123"})
        self.assertEqual(status, 200)
        self.assertNotIn("zweiter_faktor", r)
        self.assertEqual(self.anfrage("GET", "/api/ich")[1]["konto"]["kuerzel"], "gob")

        # 4. vergessen: Cookie weg, beim naechsten Mal wieder der Code
        _, g = self.anfrage("POST", "/api/konto/geraete/%d/vergessen" % g["geraete"][0]["id"], {})
        self.assertEqual(g["geraete"], [])
        self.abmelden()
        _, r = self.anfrage("POST", "/api/anmelden", {"kuerzel": "gob", "passwort": "geheim123"})
        self.assertTrue(r["zweiter_faktor"])
        self.assertNotIn(geraet, self.dose)   # das ungueltige Cookie raeumt die Anmeldung weg

        # 5. "Alle vergessen" loescht auch das Cookie dieses Geraets
        self.anfrage("POST", "/api/anmelden/code", {"zwischen": r["zwischen"], "code": ersatz[2], "merken": True})
        self.assertIn(geraet, self.dose)
        _, g = self.anfrage("POST", "/api/konto/geraete/vergessen", {})
        self.assertEqual(g["anzahl"], 1)
        self.assertNotIn(geraet, self.dose)

        # fremde Geraete-Nummern im Pfad gehen ins Leere
        self.assertEqual(self.anfrage("POST", "/api/konto/geraete/12345/vergessen", {})[0], 400)


if __name__ == "__main__":
    unittest.main()
