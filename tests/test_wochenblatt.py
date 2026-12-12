"""Menuepunkt "Woche" (0.40.0): Wochendaten mit Inhalt, Leiste wie im Planer, Merker in freien Bloecken,
Inhalt bei "Vertretung fuer andere" (Migration 34), Ferien/Feiertage und das PDF (zwei A4-Seiten hoch)."""

import unittest

from app import db, planung, stundenplan, wochenblatt
from test_stufe_c import MitPlanung

MONTAG = "2026-11-16"   # Mo 16.11. und Fr 20.11. je 1. Block BSMT 24a (siehe MitPlanung)


class Woche(MitPlanung):
    def setUp(self):
        super().setUp()
        planung.thema_speichern(self.con, self.lid, self.strang(titel="SPS", bloecke=3))

    def woche(self, montag=MONTAG):
        return wochenblatt.woche(self.con, self.lid, wochenblatt.montag_aus(montag), jetzt="2026-11-18T12:00:00")

    def aendern(self, **daten):
        with db.transaktion(self.con):
            return stundenplan.aenderung_anlegen(self.con, self.lid, daten)

    def inhalt(self, **daten):
        with db.transaktion(self.con):
            return wochenblatt.inhalt_setzen(self.con, self.lid, daten)

    def test_leiste_wie_im_planer(self):
        z = self.woche()["zeilen"]
        self.assertEqual([(x["stunden"], x["unter"], x["immer"]) for x in z],
                         [("1./2. Std.", "Block 1 · 07:45", True), ("3./4. Std.", "Block 2 · 09:30", True),
                          ("5./6. Std.", "Block 3 · 11:30", True)])

    def test_inhalt_wie_im_stunden_fenster(self):
        self.assertEqual(self.inhalt(datum="2026-11-16", beginn="07:45", inhalt="  SPS: Aufbau \r\n"), "SPS: Aufbau")
        s = planung.stunde(self.con, self.lid, "2026-11-16", "07:45", jetzt="2026-11-18T12:00:00")
        self.assertEqual(s["eintrag"]["inhalt"], "SPS: Aufbau")
        # Notizen aus dem Stunden-Fenster bleiben unberuehrt
        with db.transaktion(self.con):
            planung.eintrag_setzen(self.con, self.lid, "2026-11-16", "07:45", {"notizen": "Laptops"})
        self.inhalt(datum="2026-11-16", beginn="07:45", inhalt="SPS: Aufbau und Verdrahtung")
        s = planung.stunde(self.con, self.lid, "2026-11-16", "07:45", jetzt="2026-11-18T12:00:00")
        self.assertEqual((s["eintrag"]["inhalt"], s["eintrag"]["notizen"]), ("SPS: Aufbau und Verdrahtung", "Laptops"))
        b = next(b for b in self.woche()["bloecke"] if b["datum"] == "2026-11-16")
        self.assertEqual((b["inhalt"], b["inhalt_bearbeitbar"]), ("SPS: Aufbau und Verdrahtung", True))
        # Vorausplanen: kuenftige Stunde
        self.inhalt(datum="2026-11-20", beginn="07:45", inhalt="Test schreiben")
        self.assertEqual(next(b for b in self.woche()["bloecke"] if b["datum"] == "2026-11-20")["inhalt"], "Test schreiben")
        with self.assertRaises(wochenblatt.WochenblattFehler):
            self.inhalt(datum="2026-11-16", beginn="07:45", inhalt="x" * (planung.INHALT_MAX + 1))
        with self.assertRaises(wochenblatt.WochenblattFehler):
            self.inhalt(datum="2026-11-16", beginn="07:45", inhalt=None)
        with self.assertRaises(planung.PlanungFehler):   # Dienstag: keine Stunde
            self.inhalt(datum="2026-11-17", beginn="07:45", inhalt="x")

    def test_ausfall_wie_auf_der_startseite(self):
        self.inhalt(datum="2026-11-16", beginn="07:45", inhalt="vorher eingetragen")
        self.aendern(art="ausfall", datum="2026-11-16", beginn="07:45", grund="Fortbildung")
        b = next(b for b in self.woche()["bloecke"] if b["datum"] == "2026-11-16")
        self.assertEqual((b["zustand"], b["inhalt"], b["inhalt_bearbeitbar"]), ("ausfall", "", False))
        with self.assertRaises(planung.PlanungFehler):
            self.inhalt(datum="2026-11-16", beginn="07:45", inhalt="geht nicht")
        # verschoben: am neuen Platz leer und bearbeitbar
        self.aendern(art="verschoben", datum="2026-11-20", beginn="07:45", ziel_datum="2026-11-19", ziel_beginn="09:30")
        w = self.woche()
        alt = next(b for b in w["bloecke"] if b["datum"] == "2026-11-20")
        neu = next(b for b in w["bloecke"] if b["datum"] == "2026-11-19")
        self.assertEqual((alt["inhalt_bearbeitbar"], neu["art"], neu["inhalt"], neu["inhalt_bearbeitbar"]), (False, "verschoben", "", True))
        self.inhalt(datum="2026-11-19", beginn="09:30", inhalt="am neuen Platz")
        self.assertEqual(next(b for b in self.woche()["bloecke"] if b["datum"] == "2026-11-19")["inhalt"], "am neuen Platz")

    def test_vertretung_fuer_andere_mit_inhalt(self):
        aid = self.aendern(art="vertretung", datum="2026-11-17", beginn="09:30", ende="11:00", klasse_text="IT 23", wer="Kollegin M.")
        b = next(b for b in self.woche()["bloecke"] if b["art"] == "vertretung")
        self.assertEqual((b["inhalt"], b["inhalt_bearbeitbar"]), ("", True))
        self.assertEqual(self.inhalt(aenderung_id=aid, inhalt="Arbeitsblatt Unfallverhütung"), "Arbeitsblatt Unfallverhütung")
        self.assertEqual(next(b for b in self.woche()["bloecke"] if b["art"] == "vertretung")["inhalt"], "Arbeitsblatt Unfallverhütung")
        with self.assertRaises(wochenblatt.WochenblattFehler):   # fremde/falsche Aenderung
            self.inhalt(aenderung_id=aid + 99, inhalt="x")
        ausfall = self.aendern(art="ausfall", datum="2026-11-16", beginn="07:45")
        with self.assertRaises(wochenblatt.WochenblattFehler):   # nur Vertretungen tragen einen Inhalt
            self.inhalt(aenderung_id=ausfall, inhalt="x")
        with self.assertRaises(wochenblatt.WochenblattFehler):   # andere Lehrkraft
            with db.transaktion(self.con):
                wochenblatt.inhalt_setzen(self.con, self.r["id"], {"aenderung_id": aid, "inhalt": "x"})

    def test_merker_im_freien_block(self):
        with db.transaktion(self.con):
            tid = stundenplan.termin_speichern(self.con, self.lid, {"art": "merker", "titel": "Raum 212 aufschliessen", "datum": "2026-11-17",
                                                                    "beginn": "09:30"})
            stundenplan.termin_speichern(self.con, self.lid, {"art": "merker", "titel": "Kopien", "datum": "2026-11-16",
                                                              "beginn": "07:45", "klasse_id": self.k24})
        w = self.woche()
        self.assertIn((tid, None), [(m["id"], m["klasse_id"]) for m in w["merker"]])
        b = next(b for b in w["bloecke"] if b["datum"] == "2026-11-16")
        self.assertEqual([m["text"] for m in b["merker"]], ["Kopien"])
        # spaeter liegt dort eine Zusatzstunde: der Merker haengt dann an ihr
        self.aendern(art="zusatz", datum="2026-11-17", beginn="09:30", ende="11:00", klasse_id=self.k24)
        b = next(b for b in self.woche()["bloecke"] if b["datum"] == "2026-11-17")
        self.assertEqual([m["text"] for m in b["merker"]], ["Raum 212 aufschliessen"])
        with self.assertRaises(stundenplan.StundenplanFehler):
            stundenplan.termin_speichern(self.con, self.lid, {"art": "merker", "titel": "x", "datum": "2026-11-17", "beginn": "09:30",
                                                              "klasse_id": 9999})

    def test_ferien_feiertag_und_samstag(self):
        w = self.woche("2026-11-23")   # Fr 27.11. Brueckentag (Ferien)
        fr = w["tage"][4]
        self.assertEqual((fr["frei"], fr["ferien"], fr["feiertag"]), ("Brückentag", "Brückentag", None))
        self.assertIsNone(w["samstag"])
        w = self.woche("2026-12-21")   # Fr 25.12. Feiertag
        self.assertEqual(w["tage"][4]["feiertag"], "1. Weihnachtstag")
        with db.transaktion(self.con):
            stundenplan.termin_speichern(self.con, self.lid, {"art": "dienst", "titel": "Tag der offenen Tür", "datum": "2026-11-21"})
        w = self.woche()
        self.assertEqual([t["titel"] for t in w["samstag"]["termine"]], ["Tag der offenen Tür"])
        self.assertEqual(w["samstag"]["datum"], "2026-11-21")
        # ganztaegiger Termin, der nur die Ferien wiederholt (z. B. aus dem Schulkalender), entfaellt; der Samstag dann auch
        with db.transaktion(self.con):
            stundenplan.termin_speichern(self.con, self.lid, {"art": "dienst", "titel": "Brückentag", "datum": "2026-11-27", "bis": "2026-11-28"})
            stundenplan.termin_speichern(self.con, self.lid, {"art": "dienst", "titel": "Brückentag", "datum": "2026-11-26", "beginn": "08:00"})
        w = self.woche("2026-11-23")
        self.assertEqual([(t["datum"], t["titel"]) for t in w["termine"]], [("2026-11-26", "Brückentag")])
        self.assertIsNone(w["samstag"])

    def test_geteilte_klassentermine_anderer_fehlen(self):
        w = self.woche()
        self.assertFalse(any(t.get("fremd") for t in w["termine"]))

    def test_pdf_zwei_seiten_hoch(self):
        self.inhalt(datum="2026-11-16", beginn="07:45", inhalt="SPS: Aufbau " * 30)
        self.aendern(art="ausfall", datum="2026-11-20", beginn="07:45", grund="Exkursion")
        aid = self.aendern(art="vertretung", datum="2026-11-17", beginn="09:30", ende="11:00", klasse_text="IT 23", wer="Kollegin M.")
        self.inhalt(aenderung_id=aid, inhalt="Arbeitsblatt")
        with db.transaktion(self.con):
            stundenplan.termin_speichern(self.con, self.lid, {"art": "merker", "titel": "Laptops", "datum": "2026-11-18", "beginn": "11:30"})
            stundenplan.termin_speichern(self.con, self.lid, {"art": "dienst", "titel": "Konferenz", "datum": "2026-11-21"})
        inhalt, name = wochenblatt.pdf(self.con, self.lid, wochenblatt.montag_aus(MONTAG), "Matthias Göbel")
        self.assertTrue(inhalt.startswith(b"%PDF"))
        self.assertEqual(name, "Woche KW 47 2026.pdf")
        self.assertEqual(inhalt.count(b"/Type /Page "), 2)
        for text in (b"Montag - Mittwoch", b"Donnerstag - Samstag", b"Arbeitsblatt", b"Laptops", b"Konferenz", b"1./2. Std."):
            self.assertIn(text, inhalt)
        # sehr lange Inhalte an allen Stunden: weitere Seite statt Ueberlauf
        for d in ("2026-11-16",):
            self.inhalt(datum=d, beginn="07:45", inhalt=("Sehr langer Text mit vielen Wörtern " * 55)[:planung.INHALT_MAX])
        with db.transaktion(self.con):
            for tag, beginn in ((2, "07:45"), (2, "09:30"), (2, "11:30"), (3, "07:45"), (3, "09:30"), (3, "11:30"), (1, "09:30"), (1, "11:30")):
                stundenplan.feld_setzen(self.con, self.lid, self.v, {"wochentag": tag, "beginn": beginn, "ende": {"07:45": "09:15", "09:30": "11:00", "11:30": "13:00"}[beginn],
                                                                     "eintraege": [{"klasse_id": self.k24}]})
        for d in ("2026-11-17", "2026-11-18"):
            for beginn in ("07:45", "11:30"):
                self.inhalt(datum=d, beginn=beginn, inhalt=("Langer Text " * 200)[:planung.INHALT_MAX])
        inhalt, _ = wochenblatt.pdf(self.con, self.lid, wochenblatt.montag_aus(MONTAG), "")
        self.assertGreater(inhalt.count(b"/Type /Page "), 2)
        self.assertIn(b"Fortsetzung", inhalt)


class Migration(unittest.TestCase):
    def test_aenderung_hat_inhalt(self):
        import tempfile, shutil
        ordner = tempfile.mkdtemp()
        try:
            con = db.oeffnen(ordner)
            spalten = [z[1] for z in con.execute("PRAGMA table_info(aenderung)")]
            self.assertIn("inhalt", spalten)
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], len(db.MIGRATIONEN))
            con.close()
        finally:
            shutil.rmtree(ordner, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
