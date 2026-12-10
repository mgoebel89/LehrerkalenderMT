"""WireGuard je Lehrkraft fuer Paperless (0.38.0, app/tunnel.py) mit der wireproxy-Attrappe statt echtem WireGuard:
Datei einlesen, nur bekannte Werte weitergeben, Paperless durch den Tunnel (auch POST), Erlaubnis des Admins, Ende des
Tunnels, Meldungen ohne Antwort des Routers.
Aufruf im Repo-Ordner:  python -m unittest discover -s tests
"""
import base64
import os
import shutil
import sys
import tempfile
import time
import unittest

try:
    import cryptography   # noqa: F401
except ImportError:
    cryptography = None

from app import db, konten, paperless, tunnel
import paperless_attrappe as attrappe

ATTRAPPE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wireproxy_attrappe.py")
S1 = base64.b64encode(b"\x01" * 32).decode()
S2 = base64.b64encode(b"\x02" * 32).decode()
S3 = base64.b64encode(b"\x03" * 32).decode()

# so etwa erzeugt eine Fritzbox die Datei fuer "ein einzelnes Geraet"
FRITZBOX = """[Interface]
PrivateKey = %s
Address = 192.168.178.201/24
DNS = 192.168.178.1
DNS = fritz.box

[Peer]
PublicKey = %s
PresharedKey = %s
AllowedIPs = 192.168.178.0/24,0.0.0.0/0
Endpoint = abcdef123.myfritz.net:51820
PersistentKeepalive = 25
""" % (S1, S2, S3)


class Einlesen(unittest.TestCase):
    def test_fritzbox_datei(self):
        t = tunnel.einlesen(FRITZBOX)
        self.assertEqual(t["adressen"], ["192.168.178.201/24"])
        self.assertEqual(t["dns"], ["192.168.178.1"])          # Suchdomain fritz.box faellt weg
        self.assertEqual(t["erlaubt"], ["192.168.178.0/24", "0.0.0.0/0"])
        self.assertEqual(t["endpoint"], "abcdef123.myfritz.net:51820")
        self.assertEqual(t["psk"], S3)
        self.assertEqual(tunnel.pruefen(t), t)
        sicht = tunnel.sicht(t)
        self.assertNotIn(S1, str(sicht))
        self.assertNotIn(S3, str(sicht))

    def test_nur_bekannte_werte_gehen_an_wireproxy(self):
        """PostUp, WGConfig, eigene Tunnel-Abschnitte u. a. aus einer fremden Datei landen nie bei wireproxy."""
        text = FRITZBOX.replace("[Peer]", "PostUp = rm -rf /\nWGConfig = /etc/shadow\n\n[TCPServerTunnel]\nListenPort = 22\n"
                                "Target = 127.0.0.1:22\n\n[Peer]")
        konf = tunnel._config(tunnel.einlesen(text), 4000, "lk1", "geheim")
        for verboten in ("PostUp", "WGConfig", "TCPServerTunnel", "Socks5", "/etc/shadow"):
            self.assertNotIn(verboten, konf)
        self.assertIn("BindAddress = 127.0.0.1:4000", konf)
        self.assertIn("Password = geheim", konf)

    def test_fehler(self):
        with self.assertRaises(tunnel.TunnelFehler):
            tunnel.einlesen("")
        with self.assertRaisesRegex(tunnel.TunnelFehler, "PrivateKey"):
            tunnel.einlesen(FRITZBOX.replace(S1, "kaputt"))
        with self.assertRaisesRegex(tunnel.TunnelFehler, "Endpoint"):
            tunnel.einlesen(FRITZBOX.replace("abcdef123.myfritz.net:51820", "nur-ein-name"))
        with self.assertRaisesRegex(tunnel.TunnelFehler, "genau einen"):
            tunnel.einlesen(FRITZBOX + "\n[Peer]\nPublicKey = %s\nEndpoint = x.de:1\n" % S2)
        with self.assertRaisesRegex(tunnel.TunnelFehler, "Address"):
            tunnel.einlesen(FRITZBOX.replace("Address = 192.168.178.201/24", "Address = 300.1.1.1/24"))
        t = tunnel.einlesen(FRITZBOX.replace("abcdef123.myfritz.net:51820", "[2001:db8::1]:51820").replace("PersistentKeepalive = 25\n", ""))
        self.assertEqual(t["endpoint"], "[2001:db8::1]:51820")
        self.assertEqual(t["keepalive"], tunnel.KEEPALIVE)


@unittest.skipIf(cryptography is None, "cryptography fehlt (python3-cryptography)")
class DurchDenTunnel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.url = attrappe.starten()
        cls.alt = tunnel.BEFEHL
        tunnel.BEFEHL = [sys.executable, ATTRAPPE]

    @classmethod
    def tearDownClass(cls):
        tunnel.BEFEHL = cls.alt
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        attrappe.Attrappe.D = attrappe.daten_neu()
        self.ordner = tempfile.mkdtemp()
        self.con = db.oeffnen(self.ordner)
        with db.transaktion(self.con):
            self.a = konten.anlegen(self.con, "gob", "Matthias Göbel", "admin", "geheim123", vorlaeufig=False)
            self.b = konten.anlegen(self.con, "mus", "Erika Muster", "lehrkraft", "geheim123", vorlaeufig=False)

    def tearDown(self):
        tunnel.alle_beenden()
        self.con.close()
        shutil.rmtree(self.ordner, ignore_errors=True)

    def speichern(self, lid, **mehr):
        with db.transaktion(self.con):
            return paperless.konfig_speichern(self.con, lid, self.ordner, dict({"url": self.url, "token": attrappe.TOKEN}, **mehr))

    def erlauben(self, an=True):
        with db.transaktion(self.con):
            tunnel.erlauben(self.con, an)

    def test_nur_mit_erlaubnis(self):
        with self.assertRaisesRegex(paperless.PaperlessFehler, "nicht freigegeben"):
            self.speichern(self.a["id"], wireguard=FRITZBOX)
        self.assertFalse(paperless.konfig_oeffentlich(self.con, self.a["id"], self.ordner)["wireguard"]["erlaubt"])

    def test_paperless_durch_den_tunnel(self):
        self.erlauben()
        self.assertEqual(self.speichern(self.a["id"], wireguard=FRITZBOX), 3)
        lauf = tunnel._LAEUFE[self.a["id"]]
        # die Datei mit dem Schluessel liegt nach dem Start nicht mehr herum, wireproxy hat die erzeugte bekommen
        self.assertFalse(os.path.exists(os.path.join(self.ordner, "tunnel", "%d.conf" % self.a["id"])))
        with open(os.path.join(self.ordner, "tunnel", "%d.conf.gelesen" % self.a["id"])) as f:
            gelesen = f.read()
        self.assertIn("Endpoint = abcdef123.myfritz.net:51820", gelesen)
        self.assertIn("[http]", gelesen)
        # Liste (GET) und Ablegen (POST, multipart) gehen durch den Tunnel
        self.assertEqual(paperless.stammlisten(self.con, self.a["id"], self.ordner)["tags"][0]["name"], "Schule")
        o = paperless.konfig_oeffentlich(self.con, self.a["id"], self.ordner)
        self.assertEqual(o["wireguard"]["endpoint"], "abcdef123.myfritz.net:51820")
        self.assertTrue(o["wireguard"]["zustand"]["laeuft"])
        self.assertIsNotNone(o["wireguard"]["zustand"]["handshake_vor_s"])
        self.assertNotIn(S1, str(o))
        # Tags aendern ohne neue Datei: WireGuard bleibt, derselbe Prozess
        self.speichern(self.a["id"], token="", tags=[1])
        self.assertIs(tunnel._LAEUFE[self.a["id"]], lauf)
        roh = self.con.execute("SELECT paperless FROM lehrkraft WHERE id = ?", (self.a["id"],)).fetchone()[0]
        self.assertNotIn(S1, roh)
        # Proxy-Zugang ist nur mit dem Zufallspasswort nutzbar
        with self.assertRaises(Exception):
            tunnel.oeffner((lauf.port, lauf.nutzer, "falsch")).open(self.url + "/api/tags/", timeout=5)
        # entfernen: Tunnel endet, Paperless direkt
        self.speichern(self.a["id"], token="", wireguard_entfernen=True)
        self.assertNotIn(self.a["id"], tunnel._LAEUFE)
        self.assertIsNotNone(lauf.prozess.poll())

    def test_post_durch_den_tunnel(self):
        self.erlauben()
        self.speichern(self.a["id"], wireguard=FRITZBOX, upload_tag=3)
        k = paperless.konfig(self.con, self.a["id"], self.ordner)
        status, inhalt, _ = paperless._anfrage(k, "PATCH", "/api/documents/1/", json_inhalt={"title": "Neu"})
        self.assertEqual(status, 200)
        self.assertEqual(attrappe.Attrappe.D["documents"][1]["title"], "Neu")

    def test_zwei_lehrkraefte_zwei_tunnel(self):
        self.erlauben()
        self.speichern(self.a["id"], wireguard=FRITZBOX)
        self.speichern(self.b["id"], wireguard=FRITZBOX.replace(S1, S3))
        self.assertNotEqual(tunnel._LAEUFE[self.a["id"]].port, tunnel._LAEUFE[self.b["id"]].port)

    def test_admin_schaltet_aus(self):
        self.erlauben()
        self.speichern(self.a["id"], wireguard=FRITZBOX)
        self.erlauben(False)
        self.assertEqual(tunnel._LAEUFE, {})
        with self.assertRaisesRegex(paperless.PaperlessFehler, "ausgeschaltet"):
            paperless.stammlisten(self.con, self.a["id"], self.ordner)
        self.erlauben()
        self.assertEqual(len(paperless.stammlisten(self.con, self.a["id"], self.ordner)["tags"]), 4)

    def test_router_antwortet_nicht(self):
        self.erlauben()
        with self.assertRaisesRegex(paperless.PaperlessFehler, "Gegenstelle antwortet nicht") as f:
            self.speichern(self.a["id"], wireguard=FRITZBOX.replace("abcdef123.myfritz.net", "unerreichbar.example"))
        self.assertEqual(f.exception.status, 502)
        self.assertFalse(paperless.verbunden(self.con, self.a["id"]))   # nicht gespeichert

    def test_wireproxy_startet_nicht(self):
        self.erlauben()
        alt = tunnel.BEFEHL
        tunnel.BEFEHL = [sys.executable, "-c", "import sys; print('error parsing config: kaputt'); sys.exit(1)"]
        try:
            with self.assertRaisesRegex(paperless.PaperlessFehler, "kaputt"):
                self.speichern(self.a["id"], wireguard=FRITZBOX)
        finally:
            tunnel.BEFEHL = alt

    def test_leerlauf_beendet(self):
        self.erlauben()
        self.speichern(self.a["id"], wireguard=FRITZBOX)
        tunnel._LAEUFE[self.a["id"]].zuletzt = time.time() - tunnel.LEERLAUF_S - 1
        tunnel.aufraeumen_einmal()
        self.assertEqual(tunnel._LAEUFE, {})
        self.assertEqual(paperless.stammlisten(self.con, self.a["id"], self.ordner)["tags"][0]["id"], 1)   # startet neu


if __name__ == "__main__":
    unittest.main()
