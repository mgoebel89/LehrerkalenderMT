"""Abgelegte Sicherungen (Admin > System): Reihenfolge und Aufraeumen in sicherung_ablegen.

Sortiert wird nach dem Zeitstempel im Dateinamen, nicht nach dem ganzen Namen. Sonst stuenden alle
vor-wiederherstellung-* vor allen vor-update-*, und ab fuenf Wiederherstellungs-Sicherungen loeschte
sicherung_ablegen jede Update-Sicherung, auch die gerade angelegte.
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from app import db, updates

# Wiederherstellungs-Sicherungen und Update-Sicherungen durcheinander (Zeitstempel wie in sicherung_ablegen)
ALT = [
    "vor-wiederherstellung-2026-12-01_10-00-00.zip",
    "vor-update-2026-12-02_10-00-00.zip",
    "vor-wiederherstellung-2026-12-03_10-00-00.zip",
    "vor-wiederherstellung-2026-12-04_10-00-00.zip",
    "vor-update-2026-12-05_10-00-00.zip",
    "vor-wiederherstellung-2026-12-06_10-00-00.zip",
    "vor-wiederherstellung-2026-12-07_10-00-00.zip",
    "vor-wiederherstellung-2026-12-08_10-00-00.zip",
]


class Sicherungen(unittest.TestCase):
    def setUp(self):
        self.daten = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.daten, True)
        self.ordner = os.path.join(self.daten, "sicherungen")
        os.makedirs(self.ordner)
        for name in ALT:
            with open(os.path.join(self.ordner, name), "wb") as f:
                f.write(b"alt")

    def namen(self):
        return [s["name"] for s in updates.sicherungen(self.daten)]

    def test_neueste_zuerst_egal_welche_art(self):
        self.assertEqual(self.namen(), sorted(ALT, key=lambda n: n[-23:], reverse=True))
        self.assertEqual(self.namen()[0], "vor-wiederherstellung-2026-12-08_10-00-00.zip")
        self.assertEqual(self.namen()[3], "vor-update-2026-12-05_10-00-00.zip")   # vor den aelteren Wiederherstellungen

    def test_ablegen_behaelt_die_fuenf_neuesten(self):
        con = db.oeffnen(self.daten)
        try:
            with mock.patch.object(db, "jetzt", return_value="2026-12-09T10:00:00"):
                ziel = updates.sicherung_ablegen(con, self.daten)
        finally:
            con.close()
        self.assertEqual(os.path.basename(ziel), "vor-update-2026-12-09_10-00-00.zip")
        self.assertTrue(os.path.isfile(ziel))   # die gerade angelegte bleibt
        self.assertEqual(self.namen(), [
            "vor-update-2026-12-09_10-00-00.zip",
            "vor-wiederherstellung-2026-12-08_10-00-00.zip",
            "vor-wiederherstellung-2026-12-07_10-00-00.zip",
            "vor-wiederherstellung-2026-12-06_10-00-00.zip",
            "vor-update-2026-12-05_10-00-00.zip",
        ])
        self.assertEqual(sorted(os.listdir(self.ordner)), sorted(self.namen()))   # die aelteren sind geloescht


if __name__ == "__main__":
    unittest.main()
