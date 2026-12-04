"""Tests fuer 0.30.0: Fotos aus einer Fotoliste (PDF) uebernehmen (app/fotoimport.py).

Die Fotolisten werden mit reportlab nachgebaut (Raster mit Namen darunter, Liste mit Namen daneben), jedes Foto in
einer eigenen Farbe, damit sich nach dem Zuschneiden pruefen laesst, welches Bild bei wem gelandet ist.
Braucht pypdf, reportlab und Pillow, sonst uebersprungen.
"""
import base64
import http.client
import io
import json
import threading
import unittest

try:
    import pypdf  # noqa: F401
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
except ImportError:
    Image = None

from app import db, fotoimport, fotos, schuelerliste, server
from test_kollegium import MitKollegin
from test_fotos import DATA_URL

FARBEN = {"Becker": (200, 40, 40), "Weiss": (40, 160, 40), "Yilmaz": (40, 40, 200), "Neumann": (200, 200, 40), "Logo": (90, 90, 90)}


def _bild(farbe, b=60, h=80):
    puffer = io.BytesIO()
    Image.new("RGB", (b, h), farbe).save(puffer, "JPEG", quality=95)
    puffer.seek(0)
    return ImageReader(puffer)


def raster_pdf():
    """Kopf mit breitem Logo; Raster 4 je Zeile, Name unter dem Foto; Schmitt mit Platzhalterbild (zweimal benutzt)."""
    puffer = io.BytesIO()
    c = canvas.Canvas(puffer, pagesize=(595, 842))
    c.drawImage(_bild(FARBEN["Logo"], 300, 60), 40, 770, 200, 40)
    c.setFont("Helvetica", 9)
    platzhalter = _bild((230, 230, 230))
    eintraege = [("Becker, Jonas", "Becker"), ("Weiss, Clara", "Weiss"), ("Yilmaz, Deniz", "Yilmaz"), ("Schmitt, Lea", None),
                 ("Neumann, Paul", "Neumann"), ("Hoffmann, Mia", None)]
    for i, (name, farbe) in enumerate(eintraege):
        x, y = 40 + (i % 4) * 130, 620 - (i // 4) * 140
        c.drawImage(_bild(FARBEN[farbe]) if farbe else platzhalter, x, y, 75, 100)
        c.drawString(x, y - 12, name)
    c.showPage()
    c.save()
    return puffer.getvalue()


def liste_pdf():
    """Liste: Foto links, rechts daneben 'Vorname Nachname' und Klasse."""
    puffer = io.BytesIO()
    c = canvas.Canvas(puffer, pagesize=(595, 842))
    for i, (name, farbe) in enumerate((("Deniz Yilmaz", "Yilmaz"), ("Jonas Becker", "Becker"))):   # Testschrift ohne ı
        y = 700 - i * 110
        c.drawImage(_bild(FARBEN[farbe]), 50, y, 60, 80)
        c.drawString(130, y + 50, name)
        c.drawString(130, y + 35, "BSMT 24a")
    c.showPage()
    c.save()
    return puffer.getvalue()


def scan_pdf():
    puffer = io.BytesIO()
    c = canvas.Canvas(puffer, pagesize=(595, 842))
    c.drawImage(_bild((250, 250, 250), 600, 840), 0, 0, 595, 842)
    c.showPage()
    c.save()
    return puffer.getvalue()


def als_url(pdf):
    return "data:application/pdf;base64," + base64.b64encode(pdf).decode()


def farbe_von(data_url):
    roh = base64.b64decode(data_url.split(",", 1)[1])
    im = Image.open(io.BytesIO(roh)).convert("RGB")
    return im.size, im.getpixel((200, 250))


def aehnlich(a, b):
    return all(abs(x - y) < 30 for x, y in zip(a, b))


@unittest.skipIf(Image is None, "pypdf/reportlab/Pillow fehlen")
class FotoImport(MitKollegin):
    def setUp(self):
        super().setUp()
        with db.transaktion(self.con):
            self.ids = {n: schuelerliste.speichern(self.con, self.rid, {"klasse_id": self.k24, "nachname": n, "vorname": v})
                        for n, v in (("Becker", "Jonas"), ("Weiß", "Clara"), ("Yılmaz", "Deniz"), ("Schmitt", "Lea"), ("Hoffmann", "Mia"))}

    def test_raster_namen_darunter(self):
        a = fotoimport.analysieren(self.con, self.rid, self.k24, als_url(raster_pdf()))
        k = a["kandidaten"]
        self.assertEqual(len(k), 4)                                           # Logo und Platzhalter (2x) fallen weg
        nach_farbe = {}
        for x in k:
            groesse, farbe = farbe_von(x["bild"])
            self.assertEqual(groesse, (400, 500))
            name = next(n for n, f in FARBEN.items() if aehnlich(f, farbe))
            nach_farbe[name] = x
        self.assertEqual(nach_farbe["Becker"]["schueler_id"], self.ids["Becker"])
        self.assertEqual(nach_farbe["Weiss"]["schueler_id"], self.ids["Weiß"])     # ss = ß
        self.assertEqual(nach_farbe["Yilmaz"]["schueler_id"], self.ids["Yılmaz"])  # i = ı
        self.assertTrue(nach_farbe["Becker"]["sicher"])
        self.assertIsNone(nach_farbe["Neumann"]["schueler_id"])                    # nicht in der Klasse
        self.assertEqual(nach_farbe["Neumann"]["text"], "Neumann, Paul")
        self.assertEqual([x["nr"] for x in k], [1, 2, 3, 4])
        self.assertEqual(len(a["schueler"]), 5)

    def test_liste_namen_daneben(self):
        k = fotoimport.analysieren(self.con, self.rid, self.k24, als_url(liste_pdf()))["kandidaten"]
        self.assertEqual([x["schueler_id"] for x in k], [self.ids["Yılmaz"], self.ids["Becker"]])
        self.assertTrue(all(x["sicher"] for x in k))

    def test_fehler(self):
        with self.assertRaises(fotoimport.ImportFehler):                     # Scan: keine einzelnen Fotos
            fotoimport.analysieren(self.con, self.rid, self.k24, als_url(scan_pdf()))
        with self.assertRaises(fotoimport.ImportFehler):
            fotoimport.analysieren(self.con, self.rid, self.k24, "data:application/pdf;base64," + base64.b64encode(b"kein pdf").decode())
        with self.assertRaises(fotoimport.ImportFehler):                     # rei kennt 25a nicht
            fotoimport.analysieren(self.con, self.rid, self.k25, als_url(raster_pdf()))
        with self.assertRaises(fotoimport.ImportFehler):                     # leere Klasse (gob, 25a)
            fotoimport.analysieren(self.con, self.lid, self.k25, als_url(raster_pdf()))

    def test_uebernehmen(self):
        k = fotoimport.analysieren(self.con, self.rid, self.k24, als_url(liste_pdf()))["kandidaten"]
        with db.transaktion(self.con):
            n = fotoimport.uebernehmen(self.con, self.rid, self.k24, [{"schueler_id": x["schueler_id"], "bild": x["bild"]} for x in k])
        self.assertEqual(n, 2)
        self.assertIsNotNone(fotos.holen(self.con, self.lid, self.ids["Becker"]))
        for falsch in ([], [{"schueler_id": self.ids["Becker"], "bild": DATA_URL}] * 2, [{"schueler_id": 9999, "bild": DATA_URL}]):
            with self.assertRaises(fotoimport.ImportFehler):
                fotoimport.uebernehmen(self.con, self.rid, self.k24, falsch)


@unittest.skipIf(Image is None, "pypdf/reportlab/Pillow fehlen")
class FotoImportUeberDenServer(FotoImport):
    def setUp(self):
        super().setUp()
        self.srv = server.HTTPServer(("127.0.0.1", 0), server.Handler)
        self.srv.db_pfad = db.pfad(self.ordner)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        _, _, kopf = self.anfrage("POST", "/api/anmelden", {"kuerzel": "rei", "passwort": "geheim123"})
        self.keks = kopf.get("Set-Cookie", "").split(";")[0]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def anfrage(self, methode, pfad, daten=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=20)
        k = {"X-Lehrerkalender": "1", "Content-Type": "application/json"}
        if getattr(self, "keks", None):
            k["Cookie"] = self.keks
        c.request(methode, pfad, body=json.dumps(daten).encode() if daten is not None else None, headers=k)
        r = c.getresponse()
        inhalt = r.read()
        c.close()
        return r.status, json.loads(inhalt or b"{}"), dict(r.getheaders())

    def test_ablauf_mit_grossem_pdf(self):
        gross = raster_pdf() + b"%" + b"x" * (1500 * 1024)                    # ueber der normalen 1-MB-Grenze
        status, a, _ = self.anfrage("POST", "/api/schueler/fotoimport/analyse", {"klasse_id": self.k24, "pdf": als_url(gross)})
        self.assertEqual(status, 200, a)
        paare = [{"schueler_id": x["schueler_id"], "bild": x["bild"]} for x in a["kandidaten"] if x["schueler_id"]]
        status, a, _ = self.anfrage("POST", "/api/schueler/fotoimport/uebernehmen", {"klasse_id": self.k24, "zuordnung": paare})
        self.assertEqual((status, a.get("uebernommen")), (200, 3), a)
        z = self.con.execute("SELECT wer, art FROM protokoll WHERE art = 'fotos_importiert'").fetchone()
        self.assertEqual(tuple(z), ("rei", "fotos_importiert"))
