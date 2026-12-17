"""Halbjahresplan unter "Woche" (0.46.0): Schulhalbjahre, Blaettern ueber die Sommerferien, Termine ohne Merker,
Abo-Termine ohne Ferien-Doppel, Pruefungen (Termin, getrennte Gruppen, Zeitfenster) und das PDF (A4 quer)."""

import io
import shutil
import tempfile
import unittest

from app import abos, db, grunddaten, halbjahr, konten, pruefungen, stundenplan


class Halbjahr(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.con = db.oeffnen(self.ordner)
        with db.transaktion(self.con):
            k = konten.anlegen(self.con, "gob", "Matthias Göbel", "lehrkraft", "geheim123", vorlaeufig=False)
            self.lid = k["id"]
            self.bs = grunddaten.bildungsgang_speichern(self.con, {"name": "Mechatroniker/in", "kuerzel": "BSMT"})
            self.lf = grunddaten.lernfeld_speichern(self.con, {"bildungsgang_id": self.bs, "nummer": "LF 7", "name": "Steuerungen", "stunden": 80})
            grunddaten.zeitraster_speichern(self.con, None, [{"bezeichnung": "1. Block", "beginn": "07:45", "ende": "09:15"}])
            self.kl = grunddaten.klasse_speichern(self.con, {"name": "BSMT 24a", "bildungsgang_id": self.bs})
            self.sj = grunddaten.schuljahr_speichern(self.con, {"name": "2026/27", "beginn": "2026-08-10", "ende": "2027-07-02"})
            grunddaten.schuljahr_speichern(self.con, {"name": "2027/28", "beginn": "2027-08-16", "ende": "2028-06-30"})
            grunddaten.ferien_anlegen(self.con, {"name": "Herbstferien", "von": "2026-10-12", "bis": "2026-10-23"})

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.ordner, ignore_errors=True)

    def termin(self, **daten):
        with db.transaktion(self.con):
            return stundenplan.termin_speichern(self.con, self.lid, daten)

    def test_grenzen_und_blaettern(self):
        h = halbjahr.halbjahr(self.con, self.lid, "2026-12-17")
        self.assertEqual((h["von"], h["bis"], h["titel"]), ("2026-08-10", "2027-01-31", "1. Halbjahr 2026/27"))
        self.assertEqual([m["name"] for m in h["monate"]], ["August", "September", "Oktober", "November", "Dezember", "Januar"])
        zweites = halbjahr.halbjahr(self.con, self.lid, h["nachher"])
        self.assertEqual((zweites["von"], zweites["bis"]), ("2027-02-01", "2027-07-02"))
        # ueber die Sommerferien ins naechste Schuljahr und zurueck
        naechstes = halbjahr.halbjahr(self.con, self.lid, zweites["nachher"])
        self.assertEqual((naechstes["von"], naechstes["titel"]), ("2027-08-16", "1. Halbjahr 2027/28"))
        self.assertEqual(halbjahr.halbjahr(self.con, self.lid, naechstes["vorher"])["von"], "2027-02-01")
        self.assertEqual(halbjahr.halbjahr(self.con, self.lid, h["vorher"])["titel"], "2. Halbjahr 2025/26")   # ohne Schuljahr: Kalender

    def test_eintraege(self):
        self.termin(art="dienst", titel="Zeugniskonferenz", datum="2027-01-20", beginn="14:00")
        self.termin(art="privat", titel="Zahnarzt", datum="2026-12-03")
        self.termin(art="dienst", titel="Klassenfahrt", datum="2026-09-14", bis="2026-09-18")
        self.termin(art="merker", titel="Folien mitnehmen", datum="2026-12-07", beginn="07:45", klasse_id=self.kl)
        with db.transaktion(self.con):
            abo = self.con.execute("INSERT INTO kalender_abo (lehrkraft_id, art, name, url, erstellt) VALUES (NULL, 'termine', 'Schule', "
                                   "'https://x', '2026-08-01')").lastrowid
            self.con.executemany("INSERT INTO abo_termin (abo_id, titel, datum, bis) VALUES (?, ?, ?, ?)",
                                 [(abo, "Herbstferien", "2026-10-12", "2026-10-23"), (abo, "Pädagogischer Tag", "2026-11-04", None)])
            pid = pruefungen.pruefung_speichern(self.con, self.lid, {
                "klasse_id": self.kl, "schuljahr_id": self.sj, "titel": "KA Pneumatik", "form": "termin", "datum": "2026-12-03",
                "beginn": "07:45", "erfassung": "gesamt", "max_punkte": 50, "lernfeld_id": self.lf})
            pruefungen.pruefung_speichern(self.con, self.lid, {
                "klasse_id": self.kl, "schuljahr_id": self.sj, "titel": "Portfolio", "form": "fenster", "fenster_von": "2026-11-02",
                "fenster_bis": "2026-11-20", "erfassung": "gesamt", "max_punkte": 20, "lernfeld_id": self.lf})
        h = halbjahr.halbjahr(self.con, self.lid, "2026-12-17")
        e = [(x["art"], x["datum"], halbjahr.kurztext(x)) for x in h["eintraege"]]
        self.assertIn(("dienst", "2026-09-14", "Klassenfahrt"), e)
        self.assertIn(("dienst", "2027-01-20", "14:00 Zeugniskonferenz"), e)
        self.assertIn(("schule", "2026-11-04", "Pädagogischer Tag"), e)
        self.assertIn(("pruefung", "2026-11-02", "BSMT 24a · Portfolio (Zeitraum)"), e)
        self.assertNotIn("Folien mitnehmen", str(e))                 # Merker bleiben in der Woche
        self.assertNotIn(("schule", "2026-10-12", "Herbstferien"), e)  # steht schon als Ferien da
        am3 = [x for x in e if x[1] == "2026-12-03"]
        self.assertEqual([x[0] for x in am3], ["pruefung", "privat"])  # Pruefung zuerst
        self.assertEqual(h["frei"]["2026-10-14"], {"name": "Herbstferien", "art": "ferien"})
        self.assertEqual(h["frei"]["2026-10-03"], {"name": "Tag der Deutschen Einheit", "art": "feiertag"})
        self.assertEqual(next(x for x in h["eintraege"] if x["art"] == "pruefung" and x["datum"] == "2026-12-03")["id"], pid)

    def test_pdf_a4_quer_privat_waehlbar(self):
        self.termin(art="privat", titel="Zahnarzt Dr. Beispiel", datum="2026-12-03")
        self.termin(art="dienst", titel="Fachkonferenz Mechatronik", datum="2026-12-04")
        from pypdf import PdfReader
        inhalt, name = halbjahr.pdf(self.con, self.lid, "2026-12-17", False, "Matthias Göbel")
        self.assertEqual(name, "Halbjahresplan 1. Halbjahr 2026-27.pdf")
        r = PdfReader(io.BytesIO(inhalt))
        self.assertEqual(len(r.pages), 1)
        box = r.pages[0].mediabox
        self.assertGreater(float(box.width), float(box.height))     # quer
        text = r.pages[0].extract_text()
        self.assertIn("Fachkonferenz", text)
        self.assertIn("Herbstferien", text)
        self.assertNotIn("Zahnarzt", text)
        mit = PdfReader(io.BytesIO(halbjahr.pdf(self.con, self.lid, "2026-12-17", True)[0])).pages[0].extract_text()
        self.assertIn("Zahnarzt", mit)

    def test_privates_abo(self):
        """Termine aus einem eigenen, privaten Kalender-Abo zaehlen wie Privattermine (0.46.1)."""
        konto = {"id": self.lid, "rolle": "lehrkraft"}
        with db.transaktion(self.con):
            privat = abos.speichern(self.con, konto, {"name": "Familie", "url": "https://example.org/a.ics", "privat": True})
            dienst = abos.speichern(self.con, konto, {"name": "Outlook dienstlich", "url": "https://example.org/b.ics"})
            self.con.executemany("INSERT INTO abo_termin (abo_id, titel, datum, beginn) VALUES (?, ?, ?, ?)",
                                 [(privat, "Geburtstag Oma", "2026-12-05", "15:00"), (dienst, "Steuergruppe", "2026-12-08", "14:00")])
        self.assertEqual({a["name"]: a["privat"] for a in abos.liste(self.con, konto)}, {"Familie": True, "Outlook dienstlich": False})
        arten = {t["titel"]: t["art"] for t in halbjahr.halbjahr(self.con, self.lid, "2026-12-17")["eintraege"]}
        self.assertEqual((arten["Geburtstag Oma"], arten["Steuergruppe"]), ("privat", "abo"))
        from pypdf import PdfReader
        ohne = PdfReader(io.BytesIO(halbjahr.pdf(self.con, self.lid, "2026-12-17")[0])).pages[0].extract_text()
        self.assertNotIn("Geburtstag", ohne)
        self.assertIn("Steuergruppe", ohne)
        # umstellen: dienstlich wird privat
        with db.transaktion(self.con):
            abos.speichern(self.con, konto, {"name": "Outlook dienstlich", "url": "https://example.org/b.ics", "privat": True}, dienst)
        arten = {t["titel"]: t["art"] for t in halbjahr.halbjahr(self.con, self.lid, "2026-12-17")["eintraege"]}
        self.assertEqual(arten["Steuergruppe"], "privat")

    def test_migration_36_eigene_abos_privat(self):
        self.assertGreaterEqual(self.con.execute("PRAGMA user_version").fetchone()[0], 36)
        spalten = [z[1] for z in self.con.execute("PRAGMA table_info(kalender_abo)")]
        self.assertIn("privat", spalten)


if __name__ == "__main__":
    unittest.main()
