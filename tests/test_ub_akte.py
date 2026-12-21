"""Anwaerter-Akte (0.47.0): Beratungsgespraeche und Notizen je Anwaerter, Anlaesse in den Einstellungen, Zeitleiste
und gesammelte Vereinbarungen; alles strikt privat wie die Besuche. Dazu die Migration 37 (altes Notizfeld -> erste
Notiz, Anlaesse fuer Lehrkraefte, die das Modul schon benutzen)."""
import base64
import io
import shutil
import sqlite3
import tempfile
import unittest

try:
    from PIL import Image
except ImportError:
    Image = None

from app import db, konten, server, ub


class Basis(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.con = db.oeffnen(self.ordner)
        with db.transaktion(self.con):
            a = konten.anlegen(self.con, "gob", "Matthias Göbel", "admin", "geheim123", vorlaeufig=False)
            b = konten.anlegen(self.con, "mus", "Erika Muster", "lehrkraft", "geheim123", vorlaeufig=False)
        self.k = ub.Kontext(self.con, a["id"] if isinstance(a, dict) else a, "Matthias Göbel")
        self.k2 = ub.Kontext(self.con, b["id"] if isinstance(b, dict) else b, "Erika Muster")
        with db.transaktion(self.con):
            ub.einstellung(self.k)
            self.bid = ub.besuch_anlegen(self.k, {"neuer_anwaerter": {"name": "Anna"}, "datum": "2026-11-20", "beginn": "07:45",
                                                  "thema": "Pneumatik", "vereinbarungen": "Mehr Wartezeit"})["id"]
        self.aid = self.con.execute("SELECT anwaerter_id FROM ub_besuch WHERE id = ?", (self.bid,)).fetchone()[0]

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.ordner, ignore_errors=True)

    def anlass(self, name):
        return next(o.id for o in ub.liste(self.k, None, "anlaesse") if o.name == name)


class Akte(Basis):
    def test_anlaesse_vorbelegt_und_pflegbar(self):
        self.assertEqual([o.name for o in ub.liste(self.k, None, "anlaesse")],
                         ["Vorbesprechung", "Nachbesprechung", "Zwischengespräch", "Bilanzgespräch", "Sonstiges"])
        s = ub.seite_einstellungen(self.k)
        self.assertEqual(len(s["daten"]["anlaesse"]), 5)
        with db.transaktion(self.con):
            neu = ub.einstellung_anlegen(self.k, "anlaesse", {"name": "Hospitation"})["obj"]
            ub.gespraech_anlegen(self.k, self.aid, {"datum": "2026-11-21", "anlass_id": neu["id"]})
        self.assertEqual(ub.nutzung(self.k, "anlaesse", neu["id"]), 1)
        with self.assertRaises(ub.UbFehler):           # benutzt: nur stilllegen
            with db.transaktion(self.con):
                ub.einstellung_loeschen(self.k, "anlaesse", neu["id"])

    def test_gespraech_und_notiz_in_der_akte(self):
        kr = [o.id for o in ub.liste(self.k, None, "kriterien")]
        with db.transaktion(self.con):
            g = ub.gespraech_anlegen(self.k, self.aid, {"datum": "2026-11-20", "beginn": "10:00", "ende": "10:30",
                                                        "anlass_id": self.anlass("Nachbesprechung"), "besuch_id": self.bid,
                                                        "thema": "Reflexion", "notizen": "Einstieg stark",
                                                        "vereinbarungen": "Sicherung planen", "schwerpunkte": [kr[1], kr[0], 999]})["gespraech"]
            n = ub.notiz_anlegen(self.k, self.aid, {"datum": "2026-11-25", "text": "Klassenführung besser", "schwerpunkte": [kr[2]]})["notiz"]
        self.assertEqual(g["anlass"], "Nachbesprechung")
        self.assertEqual(g["besuch"]["id"], self.bid)
        self.assertEqual([s["id"] for s in g["schwerpunkte"]], [kr[1], kr[0]])    # Reihenfolge der Wahl, fremde id weg
        d = ub.seite_akte(self.k, self.aid, "2026-12-21")
        # neueste zuerst; am selben Tag das Gespraech (10:00) vor dem Besuch (07:45)
        self.assertEqual([(e["art"], e["id"]) for e in d["zeitleiste"]], [("notiz", n["id"]), ("gespraech", g["id"]), ("besuch", self.bid)])
        self.assertEqual([(v["art"], v["text"]) for v in d["vereinbarungen"]], [("gespraech", "Sicherung planen"), ("besuch", "Mehr Wartezeit")])
        self.assertEqual((d["anwaerter"]["besuche"], d["anwaerter"]["gespraeche"], d["anwaerter"]["notizen"]), (1, 1, 1))
        self.assertEqual([a["gespraeche"] for a in ub.anwaerter_liste(self.k)], [1])
        self.assertEqual(ub.nutzung(self.k, "kriterien", kr[0]), 1)
        # aendern und loeschen
        with db.transaktion(self.con):
            g2 = ub.gespraech_speichern(self.k, g["id"], {"thema": "Reflexion 1", "besuch_id": None, "schwerpunkte": []})["gespraech"]
        self.assertEqual((g2["thema"], g2["besuch"], g2["schwerpunkte"]), ("Reflexion 1", None, []))
        with db.transaktion(self.con):
            ub.gespraech_loeschen(self.k, g["id"])
            ub.notiz_loeschen(self.k, n["id"])
        self.assertEqual([e["art"] for e in ub.akte(self.k, self.aid)["zeitleiste"]], ["besuch"])

    def test_pflichtfelder_und_fremde_besuche(self):
        for falsch in ({"datum": ""}, {"datum": "gestern"}):
            with self.assertRaises(ub.UbFehler):
                with db.transaktion(self.con):
                    ub.gespraech_anlegen(self.k, self.aid, falsch)
        with self.assertRaises(ub.UbFehler):
            with db.transaktion(self.con):
                ub.notiz_anlegen(self.k, self.aid, {"datum": "2026-11-25", "text": "  "})
        with db.transaktion(self.con):    # ein Besuch eines anderen Anwaerters passt nicht
            andere = ub.besuch_anlegen(self.k, {"neuer_anwaerter": {"name": "Ben"}, "datum": "2026-11-22"})["id"]
        with self.assertRaises(ub.UbFehler):
            with db.transaktion(self.con):
                ub.gespraech_anlegen(self.k, self.aid, {"datum": "2026-11-23", "besuch_id": andere})

    def test_strikt_privat(self):
        with db.transaktion(self.con):
            ub.einstellung(self.k2)
            g = ub.gespraech_anlegen(self.k, self.aid, {"datum": "2026-11-21"})["gespraech"]
            n = ub.notiz_anlegen(self.k, self.aid, {"datum": "2026-11-21", "text": "privat"})["notiz"]
        for aufruf in (lambda: ub.akte(self.k2, self.aid), lambda: ub.gespraech_anlegen(self.k2, self.aid, {"datum": "2026-11-21"}),
                       lambda: ub.gespraech_speichern(self.k2, g["id"], {"thema": "x"}), lambda: ub.gespraech_loeschen(self.k2, g["id"]),
                       lambda: ub.notiz_speichern(self.k2, n["id"], {"text": "x"}), lambda: ub.notiz_loeschen(self.k2, n["id"])):
            with self.assertRaises(ub.UbFehler) as f:
                with db.transaktion(self.con):
                    aufruf()
            self.assertEqual(f.exception.status, 404)
        kr2 = [o.id for o in ub.liste(self.k2, None, "kriterien")]
        with db.transaktion(self.con):    # fremde Schwerpunkte zaehlen nicht
            n2 = ub.notiz_speichern(self.k, n["id"], {"schwerpunkte": kr2[:2]})["notiz"]
        self.assertEqual(n2["schwerpunkte"], [])

    def test_anwaerter_loeschen_nur_ohne_akte(self):
        with db.transaktion(self.con):
            leer = ub.anwaerter_anlegen(self.k, {"name": "Clara"})
            ub.notiz_anlegen(self.k, leer, {"datum": "2026-11-25", "text": "x"})
        with self.assertRaises(ub.UbFehler) as f:
            with db.transaktion(self.con):
                ub.anwaerter_loeschen(self.k, leer)
        self.assertIn("1 Notiz", str(f.exception))

    @unittest.skipIf(Image is None, "Pillow fehlt")
    def test_notiz_foto(self):
        puffer = io.BytesIO()
        Image.new("RGB", (40, 30), (0, 99, 156)).save(puffer, "JPEG")
        url = "data:image/jpeg;base64," + base64.b64encode(puffer.getvalue()).decode()
        with db.transaktion(self.con):
            n = ub.notiz_anlegen(self.k, self.aid, {"datum": "2026-11-25", "text": "", "foto_folgt": True})["notiz"]
            n = ub.notiz_foto_speichern(self.k, n["id"], {"datei": url})["notiz"]
        uuid_ = n["foto"].split("/")[3]
        self.assertIsNotNone(ub.datei(self.k, uuid_))
        self.assertIsNone(ub.datei(self.k2, uuid_))          # fremde Lehrkraft sieht das Foto nicht
        with self.assertRaises(ub.UbFehler):                   # ohne Text darf das Foto nicht weg
            with db.transaktion(self.con):
                ub.notiz_foto_loeschen(self.k, n["id"])
        with db.transaktion(self.con):
            ub.notiz_loeschen(self.k, n["id"])
        self.assertIsNone(ub.datei(self.k, uuid_))           # mit der Notiz geht das Foto


class Berichte(Basis):
    """0.48.0: Gespraechsprotokoll und Gesamtbericht als PDF und ODT."""

    def pdf_text(self, inhalt):
        from pypdf import PdfReader
        return "\n".join(s.extract_text() for s in PdfReader(io.BytesIO(inhalt)).pages)

    def odt_text(self, inhalt):
        import zipfile
        with zipfile.ZipFile(io.BytesIO(inhalt)) as z:
            self.assertEqual(z.namelist()[0], "mimetype")
            return z.read("content.xml").decode("utf-8")

    def daten(self):
        from app import ub_bericht
        kr = [o.id for o in ub.liste(self.k, None, "kriterien")]
        with db.transaktion(self.con):
            ub.besuch_speichern(self.k, self.bid, {"reflexion": "Gute Selbsteinschätzung"})
            g0 = ub.gespraech_anlegen(self.k, self.aid, {"datum": "2026-11-10", "anlass_id": self.anlass("Vorbesprechung"),
                                                         "vereinbarungen": "Lernziele schärfen"})["gespraech"]
            g = ub.gespraech_anlegen(self.k, self.aid, {"datum": "2026-11-20", "beginn": "10:00", "ende": "10:30", "besuch_id": self.bid,
                                                        "anlass_id": self.anlass("Nachbesprechung"), "thema": "Reflexion Pneumatik",
                                                        "notizen": "Einstieg stark", "vereinbarungen": "Sicherung planen",
                                                        "schwerpunkte": [kr[0]]})["gespraech"]
            ub.notiz_anlegen(self.k, self.aid, {"datum": "2026-11-25", "text": "Private Beobachtung", "schwerpunkte": [kr[0]]})
        return ub_bericht, g0, g

    def test_gespraechsprotokoll(self):
        ub_bericht, g0, g = self.daten()
        br = ub_bericht.gespraech_bericht(self.k, g["id"])
        # Vereinbarungen vom letzten Mal: die Vorbesprechung, nicht der verknuepfte Besuch
        self.assertEqual(br.vorige, {"titel": "Vereinbarungen aus dem Gespräch am 10.11.2026", "text": "Lernziele schärfen"})
        self.assertIn(("Anlass", "Nachbesprechung"), br.kopf)
        self.assertIsNone(ub_bericht.gespraech_bericht(self.k, g0["id"]).vorige)
        t = self.pdf_text(ub_bericht.pdf(self.k, br))
        for stueck in ("Protokoll Beratungsgespräch", "Anna", "Einstieg stark", "Sicherung planen", "Lernziele schärfen", "Klassenführung"):
            self.assertIn(stueck, t)
        x = self.odt_text(ub_bericht.odt(self.k, br))
        self.assertIn("Einstieg stark", x)
        self.assertEqual(br.dateiname, "Beratungsgespraech_2026-11-20_Anna")
        with self.assertRaises(ub.UbFehler):
            ub_bericht.gespraech_bericht(self.k2, g["id"])

    def test_gesamtbericht(self):
        ub_bericht, g0, g = self.daten()
        br = ub_bericht.gesamtbericht(self.k, self.aid, heute="2026-12-21")
        self.assertIn(("Umfang", "1 Unterrichtsbesuch, 2 Beratungsgespräche"), br.kopf)
        self.assertIn(("Zeitraum", "10.11.2026 bis 20.11.2026"), br.kopf)
        t = self.pdf_text(ub_bericht.pdf(self.k, br))
        for stueck in ("Gesamtbericht", "Übersicht", "Gute Selbsteinschätzung", "Mehr Wartezeit", "Einstieg stark", "Lernziele schärfen"):
            self.assertIn(stueck, t)
        self.assertNotIn("Private Beobachtung", t)              # Notizen nur mit Haken
        self.assertLess(t.index("Lernziele schärfen"), t.index("Einstieg stark"))   # aeltestes zuerst
        mit = ub_bericht.gesamtbericht(self.k, self.aid, mit_notizen=True)
        self.assertIn("Private Beobachtung", self.pdf_text(ub_bericht.pdf(self.k, mit)))
        self.assertIn("Private Beobachtung", self.odt_text(ub_bericht.odt(self.k, mit)))
        # Schwerpunkt-Tabelle zaehlt je Art
        tab = [b for b in mit.bloecke if b[0] == "tabelle" and b[1][0] == "Beratungsschwerpunkt"][0]
        self.assertIn(["Klassenführung", "–", "1", "1"], tab[2])
        # Zeitraum
        nur = ub_bericht.gesamtbericht(self.k, self.aid, von="2026-11-15", bis="2026-11-30")
        self.assertIn(("Umfang", "1 Unterrichtsbesuch, 1 Beratungsgespräch"), nur.kopf)
        leer = ub_bericht.gesamtbericht(self.k, self.aid, von="2027-01-01")
        self.assertEqual(leer.bloecke, [("leer", "In diesem Zeitraum gibt es keine Einträge.")])
        ub_bericht.pdf(self.k, leer)
        with self.assertRaises(ub.UbFehler):
            ub_bericht.gesamtbericht(self.k2, self.aid)

    @unittest.skipIf(Image is None, "Pillow fehlt")
    def test_notizfoto_im_bericht(self):
        ub_bericht, _, _ = self.daten()
        puffer = io.BytesIO()
        Image.new("RGB", (80, 60), (0, 99, 156)).save(puffer, "JPEG")
        with db.transaktion(self.con):
            n = ub.notiz_anlegen(self.k, self.aid, {"datum": "2026-11-26", "text": "Tafelbild"})["notiz"]
            ub.notiz_foto_speichern(self.k, n["id"], {"datei": "data:image/jpeg;base64," + base64.b64encode(puffer.getvalue()).decode()})
        br = ub_bericht.gesamtbericht(self.k, self.aid, mit_notizen=True)
        self.assertTrue(any(b[0] == "foto" for b in br.bloecke))
        self.assertFalse(any(b[0] == "foto" for b in ub_bericht.gesamtbericht(self.k, self.aid, mit_notizen=True, mit_fotos=False).bloecke))
        import zipfile
        with zipfile.ZipFile(io.BytesIO(ub_bericht.odt(self.k, br))) as z:
            self.assertTrue(any(x.startswith("Pictures/notiz_") for x in z.namelist()))
        ub_bericht.pdf(self.k, br)


class Kalender(Basis):
    """0.49.0: Besuche und Gespraeche als dienstliche Termine (nur lesen, Link in die Akte)."""

    def test_termine_in_woche_und_halbjahr(self):
        import datetime
        from app import halbjahr, stundenplan, wochenblatt
        with db.transaktion(self.con):
            ub.gespraech_anlegen(self.k, self.aid, {"datum": "2026-11-19", "beginn": "14:00", "ende": "14:30",
                                                    "anlass_id": self.anlass("Vorbesprechung"), "thema": "Planung"})
        von, bis = datetime.date(2026, 11, 16), datetime.date(2026, 11, 22)
        self.assertEqual(stundenplan._termine(self.con, self.k.lid, von, bis), [])        # Modul aus: nichts
        self.con.execute("UPDATE lehrkraft SET ub_an = 1 WHERE id = ?", (self.k.lid,))
        t = stundenplan._termine(self.con, self.k.lid, von, bis)
        self.assertEqual([(x["id"], x["titel"], x["art"], x["beginn"]) for x in t],
                         [("ub-g1", "Vorbesprechung: Anna", "dienst", "14:00"), ("ub-b%d" % self.bid, "Unterrichtsbesuch: Anna", "dienst", "07:45")])
        self.assertEqual(t[0]["link"], "/unterrichtsbesuche/anwaerter/%d#gespraech-1" % self.aid)
        self.assertEqual(t[1]["link"], "/unterrichtsbesuche/anwaerter/%d#besuch-%d" % (self.aid, self.bid))
        self.assertEqual(t[1]["notiz"], "Pneumatik")
        # ausserhalb des Zeitraums nichts, fremde Lehrkraft nichts
        self.assertEqual(stundenplan._termine(self.con, self.k.lid, bis + datetime.timedelta(days=1), bis + datetime.timedelta(days=7)), [])
        self.con.execute("UPDATE lehrkraft SET ub_an = 1 WHERE id = ?", (self.k2.lid,))
        self.assertEqual(stundenplan._termine(self.con, self.k2.lid, von, bis), [])
        # Startseite, Woche, Halbjahr (samt PDFs)
        w = stundenplan.woche(self.con, self.k.lid, von, "2026-11-18T08:00")
        self.assertEqual([x["id"] for x in w["termine"]], ["ub-g1", "ub-b%d" % self.bid])
        self.assertEqual(len(wochenblatt.woche(self.con, self.k.lid, von, "2026-11-18T08:00")["termine"]), 2)
        h = halbjahr.halbjahr(self.con, self.k.lid, "2026-11-18")
        self.assertEqual({x["id"] for x in h["eintraege"] if x.get("link")}, {"ub-b%d" % self.bid, "ub-g1"})
        self.assertTrue(halbjahr.pdf(self.con, self.k.lid, "2026-11-18")[0].startswith(b"%PDF"))
        inhalt = wochenblatt.pdf(self.con, self.k.lid, von)
        self.assertTrue((inhalt[0] if isinstance(inhalt, tuple) else inhalt).startswith(b"%PDF"))


class Migration37(unittest.TestCase):
    def test_altes_notizfeld_wird_erste_notiz(self):
        ordner = tempfile.mkdtemp()
        try:
            con = db.oeffnen(ordner)
            with db.transaktion(con):
                a = konten.anlegen(con, "gob", "Matthias Göbel", "admin", "geheim123", vorlaeufig=False)
                k = ub.Kontext(con, a["id"] if isinstance(a, dict) else a)
                ub.einstellung(k)
                aid = ub.anwaerter_anlegen(k, {"name": "Anna", "notiz": "Kommt aus der Industrie"})
                ub.anwaerter_anlegen(k, {"name": "Ben", "notiz": "  "})
                con.execute("DELETE FROM ub_anlass")
                con.execute("DROP TABLE ub_notiz_schwerpunkt")
                con.execute("DROP TABLE ub_notiz")
                con.execute("DROP TABLE ub_gespraech_schwerpunkt")
                con.execute("DROP TABLE ub_gespraech")
                con.execute("DROP TABLE ub_anlass")
            stand = len(db.MIGRATIONEN)
            con.execute("PRAGMA user_version = %d" % (stand - 1))
            con.close()
            con = db.oeffnen(ordner)          # spielt Migration 37 erneut
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], stand)
            self.assertEqual([tuple(z) for z in con.execute("SELECT anwaerter_id, text FROM ub_notiz")], [(aid, "Kommt aus der Industrie")])
            self.assertEqual(con.execute("SELECT notiz FROM ub_anwaerter WHERE id = ?", (aid,)).fetchone()[0], "Kommt aus der Industrie")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM ub_anlass").fetchone()[0], 5)
            con.close()
        finally:
            shutil.rmtree(ordner, ignore_errors=True)


class Routen(unittest.TestCase):
    def test_seite_und_routen(self):
        pfade = {r[1].pattern if hasattr(r[1], "pattern") else r[1] for r in server.ROUTEN}
        for p in (r"/api/ub/anwaerter/(\d+)/gespraeche", r"/api/ub/notizen/(\d+)/foto"):
            self.assertTrue(any(p in x for x in pfade), p)
        self.assertEqual(server.UB_SEITEN["/anwaerter"], "ub-anwaerter.html")
        bericht = [r for r in server.ROUTEN if r[2] is server.api_ub_bericht][0][1]
        self.assertEqual(bericht.fullmatch("/unterrichtsbesuche/anwaerter/3/bericht.odt").groups(), ("anwaerter", "3", "odt"))
        self.assertEqual(bericht.fullmatch("/unterrichtsbesuche/gespraech/7/protokoll.pdf").groups(), ("gespraech", "7", "pdf"))
        for p in ("/unterrichtsbesuche/anwaerter/3/bericht.odt", "/unterrichtsbesuche/gespraech/7/protokoll.pdf", "/unterrichtsbesuche/5/protokoll.pdf"):
            self.assertTrue(server.UB_PROTOKOLL.fullmatch(p), p)     # sonst nimmt die Seitenauslieferung die Adresse


if __name__ == "__main__":
    unittest.main()
