"""Betrieb im Internet hinter einem Proxy (LEHRERKALENDER_PROXY): nur der Proxy darf anfragen, Besucheradresse aus
X-Forwarded-For, zweiter Faktor als Pflicht, Sperre je Adresse und Konto (eine Schule = eine Adresse).
Aufruf im Repo-Ordner:  python -m unittest discover -s tests
"""
import http.client
import json
import shutil
import tempfile
import threading
import time
import unittest

from app import db, konten, server, totp

PROXY = "127.0.0.2"


class Internet(unittest.TestCase):
    def setUp(self):
        self.alt = (server.PROXY, server.DOMAIN)
        server.PROXY, server.DOMAIN = (PROXY,), "kalender.example.de"
        self.ordner = tempfile.mkdtemp()
        db.oeffnen(self.ordner).close()
        self.server = server.HTTPServer(("127.0.0.1", 0), server.Handler, db.pfad(self.ordner))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.cookie = None
        server.sperren_zuruecksetzen()

    def tearDown(self):
        server.PROXY, server.DOMAIN = self.alt
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.ordner, ignore_errors=True)
        server.sperren_zuruecksetzen()

    def anfrage(self, methode, pfad, daten=None, von=PROXY, besucher="198.51.100.7", roh=False):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10, source_address=(von, 0))
        koepfe = {"Content-Type": "application/json", "X-Lehrerkalender": "1"}
        if besucher:
            koepfe["X-Forwarded-For"] = "10.0.0.1, " + besucher   # links: vom Besucher gefaelscht, rechts: vom Proxy
        if self.cookie:
            koepfe["Cookie"] = self.cookie
        c.request(methode, pfad, body=json.dumps(daten).encode() if daten is not None else None, headers=koepfe)
        r = c.getresponse()
        inhalt = r.read()
        neu = r.getheader("Set-Cookie")
        if neu:
            self.cookie = neu.split(";")[0]
            self.letztes_cookie = neu
        c.close()
        if roh:
            return r
        try:
            return r.status, json.loads(inhalt)
        except ValueError:
            return r.status, inhalt

    def einrichten(self):
        con = db.verbinden(db.pfad(self.ordner))
        code = konten.einrichtungscode(con)
        con.close()
        status, _ = self.anfrage("POST", "/api/einrichtung", {"code": code, "kuerzel": "gob", "name": "Matthias Göbel",
                                                               "passwort": "geheim123"})
        self.assertEqual(status, 200)

    def zweiter_faktor(self):
        status, start = self.anfrage("POST", "/api/zweiter-faktor/beginnen", {})
        self.assertEqual(status, 200)
        code = totp.code(start["geheimnis"], int(time.time()) // 30)
        status, r = self.anfrage("POST", "/api/zweiter-faktor/einschalten", {"geheimnis": start["geheimnis"], "code": code})
        self.assertEqual(status, 200, r)
        return start["geheimnis"]

    def test_nur_ueber_den_proxy(self):
        status, r = self.anfrage("GET", "/api/status", von="127.0.0.3")
        self.assertEqual(status, 403)
        self.assertIn("https://kalender.example.de", r["fehler"])
        self.assertEqual(self.anfrage("GET", "/api/status")[0], 200)
        self.assertEqual(self.anfrage("GET", "/api/status", von="127.0.0.1")[0], 200)   # lokal (install.sh prueft so)
        self.assertEqual(self.anfrage("GET", "/ca.crt")[0], 404)                          # Zertifikat macht der Proxy

    def test_https_kopfzeilen(self):
        r = self.anfrage("GET", "/api/status", roh=True)
        self.assertEqual(r.getheader("Strict-Transport-Security"), "max-age=31536000")
        self.einrichten()
        self.assertIn("Secure", self.letztes_cookie)

    def test_zweiter_faktor_ist_pflicht(self):
        self.einrichten()
        status, ich = self.anfrage("GET", "/api/ich")
        self.assertEqual(status, 200)
        self.assertTrue(ich["zwei_faktor_pflicht"])
        self.assertEqual(ich["betrieb"], "internet")
        status, r = self.anfrage("GET", "/api/grunddaten")
        self.assertEqual(status, 403)
        self.assertIn("zweiten Faktor", r["fehler"])
        geheimnis = self.zweiter_faktor()
        self.assertEqual(self.anfrage("GET", "/api/grunddaten")[0], 200)
        status, r = self.anfrage("POST", "/api/zweiter-faktor/ausschalten", {"passwort": "geheim123"})
        self.assertEqual(status, 400)
        self.assertIn("Pflicht", r["fehler"])
        status, r = self.anfrage("POST", "/api/admin/vpn", {"aktion": "status"})
        self.assertEqual(status, 400)
        self.assertIn("kein VPN", r["fehler"])
        # neu anmelden: Passwort, dann Code
        self.cookie = None
        status, r = self.anfrage("POST", "/api/anmelden", {"kuerzel": "gob", "passwort": "geheim123"})
        self.assertTrue(r["zweiter_faktor"])
        falsch = "000000" if totp.code(geheimnis, int(time.time()) // 30) != "000000" else "111111"
        self.assertEqual(self.anfrage("POST", "/api/anmelden/code", {"zwischen": r["zwischen"], "code": falsch})[0], 400)
        status, _ = self.anfrage("POST", "/api/anmelden/code", {"zwischen": r["zwischen"], "code": konten_ersatz(self)})
        self.assertEqual(status, 200)
        self.assertEqual(self.anfrage("GET", "/api/grunddaten")[0], 200)

    def test_sperre_je_adresse_und_konto(self):
        """Fuenf Tippfehler von rei sperren rei an dieser Adresse, aber nicht gob an derselben Adresse (Schule)."""
        self.einrichten()
        self.zweiter_faktor()
        self.cookie = None
        for _ in range(konten.FEHLVERSUCHE):
            self.assertEqual(self.anfrage("POST", "/api/anmelden", {"kuerzel": "rei", "passwort": "falsch"})[0], 400)
        self.assertEqual(self.anfrage("POST", "/api/anmelden", {"kuerzel": "rei", "passwort": "falsch"})[0], 429)
        self.assertEqual(self.anfrage("POST", "/api/anmelden", {"kuerzel": "REI ", "passwort": "falsch"})[0], 429)
        status, r = self.anfrage("POST", "/api/anmelden", {"kuerzel": "gob", "passwort": "geheim123"})
        self.assertEqual(status, 200)
        self.assertTrue(r["zweiter_faktor"])
        # andere Adresse: rei nicht gesperrt; gefaelschte Eintraege links in X-Forwarded-For zaehlen nicht
        self.assertEqual(self.anfrage("POST", "/api/anmelden", {"kuerzel": "rei", "passwort": "falsch"},
                                      besucher="203.0.113.9")[0], 400)

    def test_viele_kuerzel_von_einer_adresse(self):
        self.einrichten()
        for i in range(konten.FEHLVERSUCHE_ADRESSE):
            self.anfrage("POST", "/api/anmelden", {"kuerzel": "x%d" % i, "passwort": "falsch"})
        self.assertEqual(self.anfrage("POST", "/api/anmelden", {"kuerzel": "neu", "passwort": "falsch"})[0], 429)
        self.assertEqual(self.anfrage("POST", "/api/anmelden", {"kuerzel": "neu", "passwort": "falsch"},
                                      besucher="203.0.113.9")[0], 400)

    def test_adresse_nur_vom_proxy_geglaubt(self):
        """Ohne Proxy-Absender zaehlt die echte Adresse, nicht der Kopf."""
        self.einrichten()
        for i in range(konten.FEHLVERSUCHE):
            self.anfrage("POST", "/api/anmelden", {"kuerzel": "rei", "passwort": "falsch"}, von="127.0.0.1",
                         besucher="192.0.2.%d" % i)
        self.assertEqual(self.anfrage("POST", "/api/anmelden", {"kuerzel": "rei", "passwort": "falsch"}, von="127.0.0.1",
                                      besucher="192.0.2.99")[0], 429)


def konten_ersatz(test):
    """Neue Ersatzcodes holen und den ersten zurueckgeben (fuer die Anmeldung ohne Handy)."""
    con = db.verbinden(db.pfad(test.ordner))
    with db.transaktion(con):
        lid = con.execute("SELECT id FROM lehrkraft WHERE kuerzel = 'gob'").fetchone()[0]
        codes = konten.ersatzcodes_erneuern(con, lid)
    con.close()
    return codes[0]


class Schulbetrieb(unittest.TestCase):
    """Ohne Proxy bleibt alles wie bisher: zweiter Faktor freiwillig, X-Forwarded-For wird ignoriert."""

    def test_freiwillig(self):
        self.assertFalse(server.im_internet())
        self.assertFalse(server.zwei_faktor_pflicht())


if __name__ == "__main__":
    unittest.main()
