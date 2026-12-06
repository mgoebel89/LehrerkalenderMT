"""Test einer Pruefung aus der Fragensammlung (0.36.0): Zusammenstellung, Aufgabenstruktur, Moodle-XML mit Schlagwort,
Papiertest als PDF (Varianten, Loesung, je Person). Alle Daten sind ausgedacht."""
import base64
import io
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

from app import db, fragen, grunddaten, konten, pruefungen, pruefungstest, pruefungstest_pdf, stundenplan

from tests.test_fragen import png


class Basis(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.con = db.oeffnen(self.ordner)
        with db.transaktion(self.con):
            k = konten.anlegen(self.con, "tst", "Erste Lehrkraft", "lehrkraft", "geheim123", vorlaeufig=False)
            self.k = dict(k, rolle="lehrkraft")
            self.bs = grunddaten.bildungsgang_speichern(self.con, {"name": "Mechatroniker/in", "kuerzel": "BSMT"})
            self.lf = grunddaten.lernfeld_speichern(self.con, {"bildungsgang_id": self.bs, "nummer": "9", "name": "Antriebe", "stunden": 60})
            grunddaten.zeitraster_speichern(self.con, None, [{"bezeichnung": "1. Block", "beginn": "07:45", "ende": "09:15"}])
            self.kl = grunddaten.klasse_speichern(self.con, {"name": "MT 99", "bildungsgang_id": self.bs})
            self.sj = grunddaten.schuljahr_speichern(self.con, {"name": "2026/27", "beginn": "2026-11-16", "ende": "2026-12-11"})
            v = stundenplan.version_anlegen(self.con, self.k["id"], {"ab": "2026-08-01"})
            stundenplan.feld_setzen(self.con, self.k["id"], v, {"wochentag": 1, "beginn": "07:45", "ende": "09:15", "eintraege": [{"klasse_id": self.kl}]})
            pruefungen.moodle_csv(self.con, self.k["id"], self.kl, "Vorname;Nachname;E-Mail-Adresse\nAnna;Probe;\nBen;Beispiel;\nCem;Muster;\n")
            self.kat = fragen.kategorie_speichern(self.con, self.k, {"lernfeld_id": self.lf, "name": "Transistor"})
            self.pid = pruefungen.pruefung_speichern(self.con, self.k["id"], {
                "klasse_id": self.kl, "schuljahr_id": self.sj, "titel": "Klassenarbeit Nr. 1", "form": "termin", "datum": "2026-11-23",
                "beginn": "07:45", "erfassung": "aufgaben", "aufgaben": [{"name": "Aufgabe 1", "max": 10}], "lernfeld_id": self.lf})
            bid = fragen.bild_speichern(self.con, self.k["id"], base64.b64encode(png(40, 20)).decode(), "Plan.png")
            self.heizung = fragen.aufgabe_speichern(self.con, self.k, {
                "kategorie_id": self.kat, "name": "Heizung", "text": '<p>Eine Heizung mit {p} W an {ub} V. <img src="/api/aufgabenbild/%d"></p>' % bid,
                "rechnung": {"variablen": [{"name": "ub", "von": 12, "bis": 24, "stellen": 0}, {"name": "p", "von": 10, "bis": 40, "stellen": 1}],
                             "saetze": [{"ub": 24, "p": 24.0}, {"ub": 12, "p": 18.5}, {"ub": 18, "p": 30}], "winkel": "grad"},
                "teile": [
                    {"typ": "berechnet", "text": "<p>Berechnen Sie den Strom $$I_C$$.</p>", "punkte": 2, "daten": {
                        "zeilen": [{"name": "I_C", "formel": "p/ub", "einheit": "A"}], "toleranz": 1, "toleranzart": "relativ",
                        "stellen": 4, "stellenart": "signifikant"}},
                    {"typ": "berechnet", "text": "<p>Basisstrom bei B = 150?</p>", "punkte": 3, "daten": {
                        "zeilen": [{"name": "I_B", "formel": "I_C/150", "einheit": "A"}, {"name": "I_mA", "formel": "I_B·1000", "einheit": "mA"}],
                        "toleranz": 1, "toleranzart": "relativ", "stellen": 3, "stellenart": "signifikant"}},
                    {"typ": "freitext", "text": "<p>Warum <b>erwärmt</b> sich der Transistor?</p>", "punkte": 2,
                     "daten": {"bewertungshinweis": "<p>Verlustleistung U<sub>CE</sub>·I<sub>C</sub></p>", "vorlage": ""}}]})
            self.mc = fragen.aufgabe_speichern(self.con, self.k, {
                "kategorie_id": self.kat, "name": "Bauteil", "teile": [
                    {"typ": "multichoice", "text": "<p>Welches Bauteil sperrt in eine Richtung?</p>", "punkte": 1, "daten": {
                        "einzeln": True, "mischen": True, "nummerierung": "abc", "antworten": [
                            {"text": "Widerstand", "anteil": 0}, {"text": "Diode", "anteil": 100}, {"text": "Spule", "anteil": 0},
                            {"text": "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>", "anteil": 0}]}}]})
            self.num = fragen.aufgabe_speichern(self.con, self.k, {
                "kategorie_id": self.kat, "name": "Ohm", "teile": [
                    {"typ": "numerisch", "text": "<ul><li>U = 10 V</li><li>R = 5 Ω</li></ul><p>Strom?</p>", "punkte": 2, "daten": {
                        "antworten": [{"wert": 2, "toleranz": 1, "toleranzart": "relativ", "anteil": 100}],
                        "einheiten": [{"name": "A", "faktor": 1}]}}]})

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.ordner, ignore_errors=True)

    def speichern(self, **daten):
        with db.transaktion(self.con):
            return pruefungstest.speichern(self.con, self.k, self.pid, daten)

    def zusammenstellen(self, **druck):
        return self.speichern(eintraege=[
            {"art": "thema", "text": "<p>In einer Werkstatt wird eine Steuerung gebaut.</p>"},
            {"art": "aufgabe", "aufgabe_id": self.heizung, "antwort": {}},
            {"art": "aufgabe", "aufgabe_id": self.mc},
            {"art": "thema", "text": "<p>Messung</p>"},
            {"art": "aufgabe", "aufgabe_id": self.num}], druck=druck)


class Zusammenstellung(Basis):
    def test_struktur_folgt_dem_test(self):
        self.assertTrue(self.zusammenstellen())
        e = pruefungen.ergebnis(self.con, self.k["id"], self.pid)
        ks = e["pruefung"]["struktur"]["bereiche"][0]["kriterien"]
        self.assertEqual([k["name"] for k in ks], ["1a · Heizung", "1b · Heizung", "1c · Heizung", "2 · Bauteil", "3 · Ohm"])
        self.assertEqual([k["max"] for k in ks], [2, 3, 2, 1, 2])
        t = pruefungstest.holen(self.con, self.k, self.pid)
        self.assertEqual((t["summe"], t["saetze"], t["struktur_passt"]), (10, 3, True))
        self.assertEqual([x.get("nr") for x in t["eintraege"]], [None, 1, 2, None, 3])
        # Bewertung haengt an Aufgabe und Teilaufgabe: nach dem Umsortieren bleibt der Schluessel
        sid = pruefungen.schueler(self.con, self.k["id"], self.kl)[0]["id"]
        key_ohm = ks[4]["key"]
        with db.transaktion(self.con):
            pruefungen.bewertung_setzen(self.con, self.k["id"], self.pid, sid, {"werte": {key_ohm: 2}})
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": self.num}, {"art": "aufgabe", "aufgabe_id": self.heizung}])
        ks2 = pruefungen.ergebnis(self.con, self.k["id"], self.pid)["pruefung"]["struktur"]["bereiche"][0]["kriterien"]
        self.assertEqual((ks2[0]["name"], ks2[0]["key"]), ("1 · Ohm", key_ohm))
        self.assertEqual(len(ks2), 4)

    def test_pruefen(self):
        for daten, teil in (({"eintraege": [{"art": "aufgabe", "aufgabe_id": 999}]}, "nicht mehr"),
                            ({"eintraege": [{"art": "aufgabe", "aufgabe_id": self.mc}] * 2}, "schon"),
                            ({"schlagwort": "<b>"}, "Schlagwort"),
                            ({"druck": {"antwort": "irgendwo"}}, "Antwortplatz")):
            with self.subTest(teil=teil), self.assertRaisesRegex(pruefungstest.TestFehler, teil):
                pruefungstest.speichern(self.con, self.k, self.pid, daten)
        self.zusammenstellen(varianten=9, satz=0, hilfsmittel="Formelsammlung")
        d = pruefungstest.holen(self.con, self.k, self.pid)["druck"]
        self.assertEqual((d["varianten"], d["satz"], d["hilfsmittel"]), (6, 1, "Formelsammlung"))
        self.assertIn("4 signifikante Stellen", d["hinweise"])
        # Druckeinstellungen gelten fuer den naechsten Test
        with db.transaktion(self.con):
            p2 = pruefungen.pruefung_speichern(self.con, self.k["id"], {"klasse_id": self.kl, "schuljahr_id": self.sj, "titel": "KA 2",
                                                                       "form": "termin", "datum": "2026-11-30", "beginn": "07:45",
                                                                       "erfassung": "gesamt", "max_punkte": 20})
        d2 = pruefungstest.holen(self.con, self.k, p2)["druck"]
        self.assertEqual((d2["hilfsmittel"], d2["varianten"]), ("Formelsammlung", 6))
        # Erfassung Gesamtpunkte: Struktur erst auf Wunsch
        with db.transaktion(self.con):
            self.assertFalse(pruefungstest.speichern(self.con, self.k, p2, {"eintraege": [{"art": "aufgabe", "aufgabe_id": self.mc}]}))
            self.assertFalse(pruefungstest.holen(self.con, self.k, p2)["struktur_passt"])
            self.assertTrue(pruefungstest.struktur_uebernehmen(self.con, self.k, p2))
        self.assertEqual(pruefungen.ergebnis(self.con, self.k["id"], p2)["pruefung"]["erfassung"], "aufgaben")

    def test_geloeschte_aufgabe_faellt_weg(self):
        self.zusammenstellen()
        with db.transaktion(self.con):
            fragen.aufgabe_loeschen(self.con, self.k, self.mc)
        t = pruefungstest.holen(self.con, self.k, self.pid)
        self.assertEqual(t["entfernt"], 1)
        self.assertEqual([x.get("nr") for x in t["eintraege"]], [None, 1, None, 2])


class Ausgaben(Basis):
    def test_moodle(self):
        self.zusammenstellen()
        self.speichern(schlagwort="MT99 KA1")
        xml, name, sw = pruefungstest.moodle_xml(self.con, self.k, self.pid)
        self.assertEqual(sw, "MT99 KA1")
        q = ET.fromstring(xml)
        self.assertEqual(q.find("question[@type='category']/category/text").text, "$course$/top/Prüfungen/MT 99 Klassenarbeit Nr. 1")
        namen = [x.find("name/text").text for x in q.findall("question") if x.get("type") != "category"]
        self.assertEqual(namen, ["01 (Thema) In einer Werkstatt wird eine Steuerung gebaut.", "01 Heizung A", "01 Heizung B",
                                 "01 Heizung C", "02 Bauteil", "03 (Thema) Messung", "03 Ohm"])
        for x in q.findall("question"):
            if x.get("type") != "category":
                self.assertEqual([t.text for t in x.findall("tags/tag/text")], ["MT99 KA1"])
        self.assertEqual(q.findall("question")[2].find("defaultgrade").text, "2.0000000")

    def test_bild_verkleinert(self):
        from app import fragen_moodle
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow fehlt")
        roh = io.BytesIO()
        Image.new("RGB", (3000, 1500), (200, 30, 30)).save(roh, "PNG")
        daten, name = fragen_moodle.verkleinert(roh.getvalue(), "gross.png")
        self.assertEqual(fragen.bild_masse(daten)[1:], (1600, 800))
        klein = png()
        self.assertEqual(fragen_moodle.verkleinert(klein, "k.png"), (klein, "k.png"))

    def text(self, pdf):
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(pdf))
        return [s.extract_text() for s in r.pages]

    def test_papiertest_und_loesung(self):
        self.zusammenstellen(varianten=2, tauschen=True, mischen=True, zeit="90 Minuten")
        pdf, name = pruefungstest.papier_pdf(self.con, self.k, self.pid, "test")
        self.assertEqual(name, "MT_99_Klassenarbeit_Nr._1.pdf")
        seiten = self.text(pdf)
        alles = "\n".join(seiten)
        self.assertIn("Kenntnisnahme des Betriebes", seiten[0])
        self.assertIn("/10 P.", seiten[0])
        self.assertIn("90 Minuten", seiten[0])
        self.assertIn("Gruppe A", seiten[0])
        self.assertIn("Gruppe B", alles)
        self.assertRegex(seiten[0], r"Seite\s*1\s*von\s*\d")
        # Wertesatz 1 in Gruppe A, Satz 2 in Gruppe B
        a = "\n".join(s for s in seiten if "Gruppe A" in s)
        b = "\n".join(s for s in seiten if "Gruppe B" in s)
        self.assertIn("24,0 W an 24 V", a)
        self.assertIn("18,5 W an 12 V", b)
        self.assertIn("Thema", a)
        # Loesung: Zwischenergebnisse mit eingesetzten Werten, Bewertungshinweis
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "loesung", "A")
        l = "\n".join(self.text(pdf))
        self.assertIn("24/24", l)
        self.assertIn("Verlustleistung", l)
        self.assertIn("b. Diode", l)
        self.assertIn("IB·1000 = 0,006666667·1000 = 6,666667 mA", l)
        self.assertIn("Ergebnis gerundet: 6,67 mA", l)
        with self.assertRaisesRegex(pruefungstest.TestFehler, "Variante"):
            pruefungstest.papier_pdf(self.con, self.k, self.pid, "loesung", "F")

    def test_je_person_und_liste(self):
        self.zusammenstellen(deckblatt=False, antwort="linien:4", thema_seite=True)
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "personen")
        seiten = self.text(pdf)
        namen = [s for s in seiten if "Probe, Anna" in s or "Anna Probe" in s]
        self.assertTrue(namen)
        self.assertNotIn("Kenntnisnahme", "\n".join(seiten))
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "liste")
        l = "\n".join(self.text(pdf))
        self.assertIn("Lösungsliste", l)
        self.assertIn("1a", l)
        for wert in ("1 A", "1,542 A", "1,667 A"):     # drei Schueler, drei Wertesaetze
            self.assertIn(wert, l)

    def test_ohne_aufgaben(self):
        with self.assertRaisesRegex(pruefungstest.TestFehler, "keine Aufgaben"):
            pruefungstest.papier_pdf(self.con, self.k, self.pid, "test")


class Latex(unittest.TestCase):
    def test_latex(self):
        self.assertEqual(pruefungstest_pdf.latex(r"R_1 = \frac{U}{I}"), "R<sub>1</sub> = U/I")
        self.assertEqual(pruefungstest_pdf.latex(r"\frac{U_1}{R_1 + R_2}"), "U<sub>1</sub>/(R<sub>1</sub> + R<sub>2</sub>)")
        self.assertEqual(pruefungstest_pdf.latex(r"10\,k\Omega \cdot x^{2}"), "10 kΩ · x<super>2</super>")
        self.assertEqual(pruefungstest_pdf.latex(r"\sqrt{2}\mu\text{A}"), "√2µA")
        self.assertEqual(pruefungstest_pdf.mit_latex("a $$x^2$$ b"), "a x<super>2</super> b")
        self.assertEqual(pruefungstest_pdf.formel_markup("U_LSB = ur/(2^n − 1)"), "U<sub>LSB</sub> = ur/(2<super>n</super> − 1)")


if __name__ == "__main__":
    unittest.main()
