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


class Akte(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
