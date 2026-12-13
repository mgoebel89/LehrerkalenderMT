"""0.41.0: Lehrerkalender als App am PC installieren (Web-App-Beschreibung, Symbole)."""
import http.client
import json
import pathlib
import re
import shutil
import struct
import tempfile
import threading
import unittest

from app import db, server

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"
MANIFEST = "/static/lehrerkalender.webmanifest"


class WebApp(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        db.oeffnen(self.ordner).close()
        self.server = server.HTTPServer(("127.0.0.1", 0), server.Handler, db.pfad(self.ordner))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.ordner, ignore_errors=True)

    def holen(self, pfad):
        """GET ohne Anmeldung (der Browser holt das Manifest ohne Cookie)."""
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        c.request("GET", pfad)
        r = c.getresponse()
        inhalt = r.read()
        c.close()
        return r.status, r.getheader("Content-Type") or "", inhalt

    def test_manifest_ohne_anmeldung(self):
        status, typ, inhalt = self.holen(MANIFEST)
        self.assertEqual(status, 200)
        self.assertTrue(typ.startswith("application/manifest+json"), typ)
        m = json.loads(inhalt.decode("utf-8"))
        self.assertEqual(m["name"], "Lehrerkalender MT")
        self.assertEqual(m["display"], "standalone")
        self.assertEqual((m["start_url"], m["scope"], m["id"]), ("/", "/", "/"))
        self.assertEqual(self.holen(m["start_url"])[0], 303)   # weiter zu Einrichtung, Anmeldung oder App

    def test_symbole_passen_zur_angabe(self):
        m = json.loads(self.holen(MANIFEST)[2].decode("utf-8"))
        groessen = set()
        for s in m["icons"]:
            with self.subTest(symbol=s["src"]):
                status, typ, inhalt = self.holen(s["src"])
                self.assertEqual(status, 200)
                self.assertTrue(typ.startswith(s["type"]), typ)
                if s["type"] == "image/png":
                    self.assertEqual(inhalt[:8], b"\x89PNG\r\n\x1a\n")
                    breite, hoehe = struct.unpack(">II", inhalt[16:24])
                    self.assertEqual("%dx%d" % (breite, hoehe), s["sizes"])
                    groessen.add((s["sizes"], s.get("purpose", "any")))
        # Chrome will zum Installieren 192 und 512 px, fuer Android/ChromeOS zusaetzlich eine maskierbare Fassung
        self.assertLessEqual({("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")}, groessen)

    def test_schnellzugriffe_zeigen_auf_menuepunkte(self):
        m = json.loads(self.holen(MANIFEST)[2].decode("utf-8"))
        bereiche = set(re.findall(r"\{ a: '([a-z-]+)'", (WEB / "rahmen.js").read_text(encoding="utf-8")))
        for s in m["shortcuts"]:
            with self.subTest(schnellzugriff=s["name"]):
                self.assertRegex(s["url"], r"^/app#[a-z-]+$")
                self.assertIn(s["url"].split("#")[1], bereiche)

    def test_seiten_verweisen_auf_manifest(self):
        for name in ("anmelden", "app", "einladung", "einrichtung", "ub-besuch", "ub-einstellungen", "ub-erfassen",
                     "ub-uebersicht"):
            with self.subTest(seite=name):
                html = (WEB / (name + ".html")).read_text(encoding="utf-8")
                self.assertIn('<link rel="manifest" href="%s">' % MANIFEST, html)
                self.assertIn('name="theme-color"', html)
        # das eigenstaendige Abwesenheiten-Programm ist keine Lehrerkalender-App
        self.assertNotIn("manifest", (WEB / "aw-app.html").read_text(encoding="utf-8"))

    def test_nur_erlaubte_statische_dateien(self):
        self.assertEqual(self.holen("/static/../app/db.py")[0], 404)
        self.assertEqual(self.holen("/static/gibtsnicht.webmanifest")[0], 404)


if __name__ == "__main__":
    unittest.main()
