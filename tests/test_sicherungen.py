"""Abgelegte Sicherungen (Admin > System): alle Arten (Update, Wiederherstellung, Konto loeschen) in einer Liste,
neueste zuerst nach Zeitstempel, herunterladbar, beim Aufraeumen gemeinsam gezaehlt."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from app import db, updates


class Sicherungen(unittest.TestCase):
    def setUp(self):
        self.daten = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.daten, True)
        self.ordner = os.path.join(self.daten, "sicherungen")
        os.makedirs(self.ordner)
        self.con = db.oeffnen(self.daten)
        self.addCleanup(self.con.close)

    def datei(self, name):
        with open(os.path.join(self.ordner, name), "wb") as f:
            f.write(b"x")

    def namen(self):
        return [s["name"] for s in updates.sicherungen(self.daten)]

    def test_alle_arten_nach_zeitstempel(self):
        # Absichtlich so gewaehlt, dass die Sortierung nach Dateinamen (Art) eine andere Reihenfolge ergaebe
        erwartet = [
            "vor-konto-loeschen-2026-12-09_10-00-00.zip",
            "vor-update-2026-12-08_23-59-59.zip",
            "vor-wiederherstellung-2026-12-08_12-00-00.zip",
            "vor-konto-loeschen-2026-11-30_08-15-00.zip",
            "vor-update-2026-01-01_00-00-00.zip",
        ]
        for n in sorted(erwartet):
            self.datei(n)
        self.datei("fremd.zip")                                  # wird nicht gelistet
        self.datei("vor-sonstwas-2026-12-09_11-00-00.zip")       # unbekannte Art auch nicht
        self.assertEqual(self.namen(), erwartet)
        self.assertEqual(updates._zeitpunkt(erwartet[0]), "2026-12-09_10-00-00")

    def test_konto_loeschen_herunterladbar(self):
        name = "vor-konto-loeschen-2026-12-09_10-00-00.zip"
        self.datei(name)
        self.assertEqual(updates.sicherung_pfad(self.daten, name), os.path.join(self.ordner, name))
        for falsch in ("../vor-konto-loeschen-2026-12-09_10-00-00.zip", "vor-konto-loeschen-.zip", None):
            with self.assertRaises(updates.UpdateFehler):
                updates.sicherung_pfad(self.daten, falsch)

    def test_ablegen_behaelt_die_fuenf_neuesten(self):
        vorhanden = [
            "vor-update-2026-12-01_10-00-00.zip",
            "vor-wiederherstellung-2026-12-02_10-00-00.zip",
            "vor-konto-loeschen-2026-12-03_10-00-00.zip",
            "vor-update-2026-12-04_10-00-00.zip",
            "vor-wiederherstellung-2026-12-05_10-00-00.zip",
            "vor-konto-loeschen-2026-12-06_10-00-00.zip",
        ]
        for n in vorhanden:
            self.datei(n)
        with mock.patch.object(db, "jetzt", return_value="2026-12-09T10:00:00"):
            pfad = updates.sicherung_ablegen(self.con, self.daten, art="konto-loeschen")
        self.assertEqual(os.path.basename(pfad), "vor-konto-loeschen-2026-12-09_10-00-00.zip")
        # Die neue plus die vier neuesten alten, gleich welcher Art; die zwei aeltesten sind weg
        self.assertEqual(self.namen(), ["vor-konto-loeschen-2026-12-09_10-00-00.zip"] + vorhanden[:1:-1])
        self.assertEqual(sorted(os.listdir(self.ordner)), sorted(self.namen()))


if __name__ == "__main__":
    unittest.main()
