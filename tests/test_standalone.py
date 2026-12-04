"""Abwesenheiten (WebUntis) als eigenes Programm: Klassen aus der Schuelerliste, Zugriffsschutz des lokalen Servers."""
import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest

from app import abwesenheiten, db, schuelerliste, standalone

SCHUELER = ("Name;Langname;Vorname;Klasse\n"
            "MusMa;Muster;Max;BS MT 24a\n"
            "BeiEr;Beispiel;Erika;BS MT 24a\n"
            "TesTi;Test;Tim;FT 1\n")


class Programm(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.con = db.oeffnen(self.ordner)
        self.lid = standalone.einrichten(self.con)

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.ordner, ignore_errors=True)

    def test_einrichten_nur_einmal(self):
        self.assertEqual(standalone.einrichten(self.con), self.lid)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM lehrkraft").fetchone()[0], 1)

    def test_klassen_in_csv(self):
        self.assertEqual(schuelerliste.klassen_in_csv(SCHUELER), {"BS MT 24a": 2, "FT 1": 1})
        self.assertEqual(schuelerliste.klassen_in_csv("Vorname,Nachname\nMax,Muster\n"), {})
        with self.assertRaises(schuelerliste.SchuelerFehler):
            schuelerliste.klassen_in_csv("a;b\n1;2\n")

    def test_langname_ist_der_nachname(self):
        with db.transaktion(self.con):
            standalone.schueler_einlesen(self.con, self.lid, SCHUELER, ["BS MT 24a"])
        namen = {r["nachname"] for r in self.con.execute("SELECT nachname FROM schueler")}
        self.assertEqual(namen, {"Muster", "Beispiel"})

    def test_schueler_legt_klassen_an(self):
        self.assertEqual(standalone.schueler_pruefen(self.con, SCHUELER),
                         [{"name": "BS MT 24a", "schueler": 2, "vorhanden": False}, {"name": "FT 1", "schueler": 1, "vorhanden": False}])
        with db.transaktion(self.con):
            r = standalone.schueler_einlesen(self.con, self.lid, SCHUELER, ["BS MT 24a", "FT 1"])
        self.assertEqual([(k["name"], k["neu"]) for k in r["klassen"]], [("BS MT 24a", 2), ("FT 1", 1)])
        self.assertEqual([k["name"] for k in schuelerliste.klassen(self.con, self.lid)], ["BS MT 24a", "FT 1"])
        # zweites Einlesen: dieselbe Klasse, nichts doppelt
        with db.transaktion(self.con):
            r = standalone.schueler_einlesen(self.con, self.lid, SCHUELER, ["BS MT 24a"])
        self.assertEqual((r["klassen"][0]["neu"], r["klassen"][0]["vorhanden"]), (0, 2))
        self.assertTrue(standalone.schueler_pruefen(self.con, SCHUELER)[0]["vorhanden"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM klasse").fetchone()[0], 2)

    def test_ohne_spalte_klasse(self):
        text = "Vorname,Nachname\nMax,Muster\n"
        with self.assertRaises(standalone.Fehler):
            standalone.schueler_einlesen(self.con, self.lid, text, [])
        with db.transaktion(self.con):
            r = standalone.schueler_einlesen(self.con, self.lid, text, [], "BS MT 25b")
        self.assertEqual((r["klassen"][0]["name"], r["klassen"][0]["neu"]), ("BS MT 25b", 1))

    def test_keine_klasse_gewaehlt(self):
        with self.assertRaises(standalone.Fehler):
            standalone.schueler_einlesen(self.con, self.lid, SCHUELER, ["gibt es nicht"])

    def test_klasse_loeschen(self):
        with db.transaktion(self.con):
            r = standalone.schueler_einlesen(self.con, self.lid, SCHUELER, ["BS MT 24a"])
        kid = r["klassen"][0]["id"]
        zeile = ("Langname\tVorname\tID\tKlasse\tBeginndatum\tBeginnzeit\tEnddatum\tEndzeit\tUnterbrechungen\tAbwesenheitsgrund\t"
                 "Text/Grund\tEntschuldigungsnummer\tStatus\tEntschuldigungstext\n"
                 "Muster\tMax\t1\tBS MT 24a\t17.11.2026\t07:45\t17.11.2026\t16:00\t\tK\t\t1\tentsch.\t\n")
        with db.transaktion(self.con):
            abwesenheiten.einlesen(self.con, self.lid, kid, zeile, "2026-11-01", "2026-11-30")
        with db.transaktion(self.con):
            standalone.klasse_loeschen(self.con, kid)
        for tabelle in ("klasse", "schueler", "abwesenheit", "abwesenheit_import"):
            self.assertEqual(self.con.execute("SELECT COUNT(*) FROM %s" % tabelle).fetchone()[0], 0, tabelle)
        with self.assertRaises(standalone.Fehler):
            standalone.klasse_loeschen(self.con, kid)

    def test_daten_ordner(self):
        alt = os.environ.get("ABWESENHEITEN_DATEN")
        os.environ["ABWESENHEITEN_DATEN"] = self.ordner
        try:
            self.assertEqual(standalone.daten_ordner(), self.ordner)
        finally:
            if alt is None:
                del os.environ["ABWESENHEITEN_DATEN"]
            else:
                os.environ["ABWESENHEITEN_DATEN"] = alt
        schluessel = standalone.zugangsschluessel(self.ordner)
        self.assertGreaterEqual(len(schluessel), 32)
        self.assertEqual(standalone.zugangsschluessel(self.ordner), schluessel)


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ordner = tempfile.mkdtemp()
        con = db.oeffnen(cls.ordner)
        lid = standalone.einrichten(con)
        con.close()
        cls.server = standalone.Server(("127.0.0.1", 0), standalone.Handler)
        cls.server.port = cls.server.server_address[1]
        cls.server.db_pfad, cls.server.zugang, cls.server.lid, cls.server.ordner = db.pfad(cls.ordner), "z" * 40, lid, cls.ordner
        cls.faden = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.faden.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.ordner, ignore_errors=True)

    def anfrage(self, methode, pfad, daten=None, host=None, zugang=True, kopf=True):
        v = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        h = {"Host": host or "127.0.0.1:%d" % self.server.port}
        if zugang:
            h["Cookie"] = "aw_zugang=" + "z" * 40
        if kopf:
            h["X-Lehrerkalender"] = "1"
        body = json.dumps(daten).encode() if daten is not None else None
        if body:
            h["Content-Type"] = "application/json"
        v.request(methode, pfad, body=body, headers=h)
        r = v.getresponse()
        inhalt = r.read()
        v.close()
        return r.status, r.getheader("Set-Cookie"), r.getheader("Location"), inhalt

    def test_ping_ohne_zugang(self):
        status, _, _, inhalt = self.anfrage("GET", "/api/aw/ping", zugang=False)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(inhalt)["name"], standalone.NAME)

    def test_zugang(self):
        self.assertEqual(self.anfrage("GET", "/", zugang=False)[0], 403)
        self.assertEqual(self.anfrage("GET", "/?zugang=falsch", zugang=False)[0], 403)
        status, cookie, ort, _ = self.anfrage("GET", "/?zugang=" + "z" * 40, zugang=False)
        self.assertEqual((status, ort), (303, "/"))
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        status, _, _, inhalt = self.anfrage("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"aw-app.js", inhalt)
        self.assertEqual(self.anfrage("GET", "/api/aw/stand", zugang=False)[0], 401)

    def test_host_und_kopf(self):
        self.assertEqual(self.anfrage("GET", "/api/aw/stand", host="boese.example:%d" % self.server.port)[0], 403)
        self.assertEqual(self.anfrage("GET", "/api/aw/stand", host="localhost:%d" % self.server.port)[0], 200)
        self.assertEqual(self.anfrage("POST", "/api/aw/fuehrung", {"an": False}, kopf=False)[0], 403)

    def test_nur_freigegebene_dateien(self):
        self.assertEqual(self.anfrage("GET", "/static/abwesenheiten.js")[0], 200)
        for bild in ("aw-webuntis-klassenliste.png", "aw-webuntis-unterricht.png", "aw-webuntis-abwesenheiten.png"):
            status, _, _, inhalt = self.anfrage("GET", "/static/" + bild)
            self.assertEqual((status, inhalt[:4]), (200, b"\x89PNG"), bild)
        self.assertEqual(self.anfrage("GET", "/static/app.js")[0], 404)
        self.assertEqual(self.anfrage("GET", "/static/../app/db.py")[0], 404)

    def test_fuehrung_und_einlesen(self):
        status, _, _, inhalt = self.anfrage("GET", "/api/aw/stand")
        self.assertTrue(json.loads(inhalt)["fuehrung"])
        self.assertEqual(self.anfrage("POST", "/api/aw/fuehrung", {"an": False})[0], 200)
        self.assertFalse(json.loads(self.anfrage("GET", "/api/aw/stand")[3])["fuehrung"])
        self.anfrage("POST", "/api/aw/fuehrung", {"an": True})
        status, _, _, inhalt = self.anfrage("POST", "/api/aw/schueler/pruefen", {"text": SCHUELER})
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(inhalt)["klassen"]), 2)
        status, _, _, inhalt = self.anfrage("POST", "/api/aw/schueler/einlesen", {"text": SCHUELER, "klassen": ["FT 1"]})
        self.assertEqual(status, 200)
        kid = json.loads(inhalt)["klassen"][0]["id"]
        status, _, _, inhalt = self.anfrage("GET", "/api/abwesenheiten?klasse=%d" % kid)
        self.assertEqual(status, 200)
        self.assertEqual([s["name"] for s in json.loads(inhalt)["schueler"]], ["Test, Tim"])
        status, _, _, inhalt = self.anfrage("POST", "/api/aw/schueler/einlesen", {"text": SCHUELER, "klassen": []})
        self.assertEqual(status, 400)
        self.assertIn("fehler", json.loads(inhalt))


if __name__ == "__main__":
    unittest.main()
