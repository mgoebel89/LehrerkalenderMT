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

    def test_thema_als_tabelle_aufgaben_nicht_geteilt(self):
        """Jedes Thema ist eine Tabelle (Thema-Zeile, Spaltenkopf, Aufgaben); umgebrochen wird nur zwischen Aufgaben,
        auf der Folgeseite steht "Thema: … (Fortsetzung)". Nur eine Aufgabe hoeher als eine Seite wird geteilt."""
        with db.transaktion(self.con):
            ids = [fragen.aufgabe_speichern(self.con, self.k, {
                "kategorie_id": self.kat, "name": "MC %d" % n, "teile": [
                    {"typ": "multichoice", "text": "<p>Frage%02d: Welche Aussage zur Schutzklasse ist richtig? Bitte lesen Sie "
                     "alle Antworten sorgfältig durch.</p>" % n, "punkte": 1, "daten": {
                         "einzeln": True, "mischen": False, "nummerierung": "abc", "antworten": [
                             {"text": "Antwort%02d%s mit etwas mehr Text, damit die Aufgabe Platz braucht" % (n, x),
                              "anteil": 100 if x == "w" else 0} for x in "wxyz"]}}]}) for n in range(1, 15)]
            riese = fragen.aufgabe_speichern(self.con, self.k, {
                "kategorie_id": self.kat, "name": "Riese", "teile": [
                    {"typ": "freitext", "text": "".join("<p>Riesenzeile %d</p>" % i for i in range(70)), "punkte": 5, "daten": {}}]})
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": ids[0]},
                                  {"art": "thema", "text": "<p>Schutzklassen und Schutzarten</p><p>Lesen Sie den Text.</p>"}]
                       + [{"art": "aufgabe", "aufgabe_id": i} for i in ids[1:]]
                       + [{"art": "thema", "text": "<p>Großes Thema</p>"}, {"art": "aufgabe", "aufgabe_id": riese}],
                       druck={"deckblatt": False, "antwort": "linien:4"})
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "test")
        seiten = self.text(pdf)
        self.assertGreater(len(seiten), 3)
        for n in range(1, 15):
            seite = [s for s in seiten if "Frage%02d" % n in s]
            self.assertEqual(len(seite), 1, n)
            for x in "wxyz":                                  # alle Antworten auf derselben Seite wie die Frage
                self.assertIn("Antwort%02d%s" % (n, x), seite[0], n)
        weiter = [s for s in seiten if "(Fortsetzung)" in s]
        self.assertTrue(weiter)
        self.assertTrue(all("Schutzklassen und Schutzarten (Fortsetzung)" in " ".join(s.split()) or "Großes Thema" in s for s in weiter))
        for s in seiten:                                      # jede Seite mit Aufgaben hat den Spaltenkopf
            if "Frage" in s or "Riesenzeile" in s:
                self.assertIn("Punkte", s)
        self.assertEqual(sum(1 for s in seiten if "Lesen Sie den Text." in s), 1)   # Ausgangstext nur einmal
        # Multiple Choice mit genau einer richtigen Antwort: dasselbe Kaestchen wie bei mehreren, kein Kreis
        self.assertFalse(any("○" in s or "( )" in s for s in seiten))
        self.assertTrue(any("Riesenzeile 0" in s for s in seiten) and any("Riesenzeile 69" in s for s in seiten))


class Ersatz(Basis):
    """Ersatzwerte fuer Folgeaufgaben (0.37.0): wer IC aus a) nicht hat, rechnet in b) mit einem gerundeten Ersatzwert."""

    def folge(self, ersatz, formel_b="IC/150"):
        with db.transaktion(self.con):
            return fragen.aufgabe_speichern(self.con, self.k, {
                "kategorie_id": self.kat, "name": "Folge", "text": "<p>Lampe mit {p} W an {ub} V.</p>",
                "rechnung": {"variablen": [{"name": "ub", "von": 12, "bis": 24, "stellen": 0}, {"name": "p", "von": 10, "bis": 40, "stellen": 1}],
                             "saetze": [{"ub": 24, "p": 24.0}, {"ub": 12, "p": 18.5}], "winkel": "grad"},
                "teile": [
                    {"typ": "berechnet", "text": "<p>Kollektorstrom?</p>", "punkte": 2, "daten": {
                        "zeilen": [{"name": "IC", "formel": "p/ub", "einheit": "A"}], "toleranz": 1, "toleranzart": "relativ", "stellen": 4}},
                    {"typ": "berechnet", "text": "<p>Basisstrom?</p>", "punkte": 2, "daten": {
                        "zeilen": [{"name": "IB", "formel": formel_b, "einheit": "A"}], "toleranz": 1, "toleranzart": "relativ", "stellen": 4,
                        "einheiten": [{"name": "A", "faktor": 1}, {"name": "mA", "faktor": 1000}], "ersatz": ersatz}}]})

    def test_speichern_und_fehler(self):
        aid = self.folge([{"name": "IC", "formel": "IC·1,2", "stellen": 3, "einheit": "mA"}])
        a = fragen.aufgabe_holen(self.con, self.k, aid)
        self.assertEqual(a["teile"][1]["daten"]["ersatz"], [{"name": "IC", "formel": "IC·1,2", "stellen": 3, "einheit": "mA", "faktor": 1000}])
        self.assertNotIn("ersatz", a["teile"][0]["daten"])
        for ersatz, formel_b, meldung in (
                ([{"name": "IB"}], "IC/150", "keine?s? Ergebnis einer früheren"),
                ([{"name": "IC", "einheit": "V"}], "IC/150", "passt nicht"),
                ([{"name": "IC"}], "p/ub/150", "benutzt „IC“ nicht"),
                ([{"name": "IC", "formel": "IC/(ub−ub)"}], "IC/150", "Wertesatz 1 mit Ersatzwert"),
                ([{"name": "IC", "formel": "x"}], "IC/150", "weder Variable")):
            with self.subTest(meldung=meldung), self.assertRaisesRegex(fragen.FragenFehler, meldung):
                self.folge(ersatz, formel_b)

    def test_vorschau_warnt_bei_gleichem_wert(self):
        from app import formel
        r = {"variablen": [{"name": "ub"}, {"name": "p"}], "saetze": [{"ub": 24, "p": 24.0}, {"ub": 12, "p": 18.5}], "winkel": "grad"}
        teile = [{"zeilen": [{"name": "IC", "formel": "p/ub", "einheit": "A"}], "toleranz": 1, "toleranzart": "relativ"},
                 {"zeilen": [{"name": "IB", "formel": "IC/150", "einheit": "A"}], "ersatz": [{"name": "IC", "stellen": 4, "einheit": "mA"}]}]
        v = formel.vorschau(r, teile)["teile"][1]
        self.assertEqual(v["ersatz"][0]["gleich"], [1, 2])         # IC gerundet auf 4 Stellen = richtiges Ergebnis
        self.assertEqual(v["ersatz"][0]["text"], "1000")
        teile[1]["ersatz"][0].update(formel="IC·1,2", stellen=3)
        v = formel.vorschau(r, teile, 1)["teile"][1]
        self.assertEqual((v["ersatz"][0]["gleich"], v["ersatz"][0]["text"], v["mit_ersatz"]), ([], "1850", "0,01233"))
        teile[1]["ersatz"][0]["name"] = "IB"
        self.assertIn("früheren", formel.vorschau(r, teile)["teile"][1]["ersatz_fehler"])

    def test_moodle_und_wieder_einlesen(self):
        from app import fragen_moodle
        aid = self.folge([{"name": "IC", "formel": "IC·1,2", "stellen": 3, "einheit": "mA"}])
        xml = fragen_moodle.exportieren(self.con, [aid])
        b = [q for q in ET.fromstring(xml).findall("question[@type='calculated']")][1]
        formeln = [x.findtext("text") for x in b.findall("answer")]
        self.assertEqual(len(formeln), 2)
        self.assertRegex(formeln[0], r"^\(\{p_lk\w+\}/\{ub_lk\w+\}\)/150$")
        self.assertRegex(formeln[1], r"^\(\{ers1_lk[0-9a-f]{5}\}/1000\)/150$")
        self.assertEqual([x.get("fraction") for x in b.findall("answer")], ["100", "100"])
        ds = [d for d in b.findall("dataset_definitions/dataset_definition") if d.findtext("name/text").startswith("ers1_")][0]
        self.assertEqual((ds.findtext("status/text"), [i.findtext("value") for i in ds.findall("dataset_items/dataset_item")]), ("private", ["1200", "1850"]))
        self.assertIn("Falls Sie IC nicht berechnen konnten, rechnen Sie mit IC = {%s} mA weiter." % ds.findtext("name/text"), b.findtext("questiontext/text"))
        a = ET.fromstring(xml).findall("question[@type='calculated']")[0]
        self.assertEqual(len(a.findall("answer")), 1)
        self.assertNotIn("Falls Sie", a.findtext("questiontext/text"))
        # wieder einlesen: Ersatzwert faellt mit Hinweis weg, die Rechnung bleibt
        with db.transaktion(self.con):
            self.con.execute("DELETE FROM aufgabe")
            r = fragen_moodle.einlesen(self.con, self.k, xml, self.bs)
        self.assertTrue(any("Ersatzwerte" in str(h) for h in r["hinweise"]), r["hinweise"])
        neu = fragen.aufgabe_holen(self.con, self.k, self.con.execute("SELECT id FROM aufgabe").fetchone()[0])
        self.assertNotIn("Falls Sie", "".join(t["text"] for t in neu["teile"]))
        self.assertEqual([t["daten"]["zeilen"][0]["formel"] for t in neu["teile"]], ["p/ub", "p/ub/150"])

    def test_papiertest_und_loesung(self):
        aid = self.folge([{"name": "IC", "formel": "IC·1,2", "stellen": 3, "einheit": "mA"}])
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": aid}], druck={"varianten": 2})
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "test")
        alles = "\n".join(Ausgaben.text(self, pdf))
        self.assertIn("rechnen Sie mit IC = 1200 mA weiter", alles)
        self.assertIn("rechnen Sie mit IC = 1850 mA weiter", alles)
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "loesung", "A")
        l = " ".join(" ".join(Ausgaben.text(self, pdf)).split())
        self.assertIn("Mit Ersatzwert IC = 1200 mA: IB = 0,008 A", l)
        self.assertIn("mit Ersatzwert 0,008 A ebenfalls richtig", l)


class EigeneWerte(Basis):
    """Eigene Werte statt Wertesatz im Papiertest (0.38.2)."""

    def test_eigene_werte(self):
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": self.heizung, "werte": {"ub": "20", "p": "40,5"}}], druck={"varianten": 2})
        e = pruefungstest.holen(self.con, self.k, self.pid)["eintraege"][0]
        self.assertEqual(e["werte"], {"ub": 20.0, "p": 40.5})
        self.assertEqual([(v["name"], v["satz"]) for v in e["variablen"]], [("ub", 24.0), ("p", 24.0)])
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "test")
        alles = "\n".join(Ausgaben.text(self, pdf))
        self.assertEqual(alles.count("40,5 W an 20 V"), 2)          # beide Gruppen
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "loesung", "B")
        l = " ".join(" ".join(Ausgaben.text(self, pdf)).split())
        self.assertIn("eigene Werte: ub = 20, p = 40,5", l)
        self.assertIn("2,025 A", l)
        # zurueck zum Wertesatz
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": self.heizung}])
        self.assertEqual(pruefungstest.holen(self.con, self.k, self.pid)["eintraege"][0]["werte"], {})

    def test_fehler(self):
        for werte, meldung in (({"ub": "20"}, "Wert für p"), ({"ub": "x", "p": "1"}, "keine Zahl"),
                               ({"ub": "0", "p": "1"}, "mit diesen Werten")):
            with self.subTest(meldung=meldung), self.assertRaisesRegex(pruefungstest.TestFehler, meldung):
                self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": self.heizung, "werte": werte}])
        with self.assertRaisesRegex(pruefungstest.TestFehler, "keine Variablen"):
            self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": self.mc, "werte": {"a": 1}}])


class Kopie(Basis):
    """Pruefung mit Test fuer eine Parallelklasse kopieren (0.39.0)."""

    def test_fuer_parallelklasse(self):
        import json
        with db.transaktion(self.con):
            k2 = grunddaten.klasse_speichern(self.con, {"name": "MT 98", "bildungsgang_id": self.bs})
        self.zusammenstellen(zeit="90 Minuten", thema_seite=True)
        self.speichern(schlagwort="MT-99-eigenes")
        with db.transaktion(self.con):
            pruefungen.frage_speichern(self.con, self.k["id"], self.pid, {"text": "Was ist ein Transistor?", "kategorie": "Grundlagen"})
        alt = dict(self.con.execute("SELECT * FROM pruefung WHERE id = ?", (self.pid,)).fetchone())
        struktur = json.loads(alt["struktur"])
        daten = {"klasse_id": k2, "titel": alt["titel"], "art": alt["art"], "form": "termin", "datum": "2026-11-30", "beginn": "07:45",
                 "erfassung": "aufgaben", "lernfeld_id": self.lf,
                 "aufgaben": [{"key": k["key"], "name": k["name"], "max": k["max"]} for k in struktur["bereiche"][0]["kriterien"]]}
        with db.transaktion(self.con):
            neu = pruefungen.kopieren(self.con, self.k, self.pid, daten)
        n = dict(self.con.execute("SELECT * FROM pruefung WHERE id = ?", (neu,)).fetchone())
        self.assertEqual((n["klasse_id"], n["schuljahr_id"], n["datum"], n["titel"]), (k2, self.sj, "2026-11-30", "Klassenarbeit Nr. 1"))
        self.assertEqual(json.loads(n["struktur"]), struktur)                 # gleiche Schluessel: die Bewertung passt zum Test
        t_alt, t_neu = json.loads(alt["test"]), json.loads(n["test"])
        self.assertEqual(t_neu["eintraege"], t_alt["eintraege"])
        self.assertEqual(t_neu["druck"], t_alt["druck"])
        self.assertNotIn("schlagwort", t_neu)
        t = pruefungstest.holen(self.con, self.k, neu)
        self.assertTrue(t["struktur_passt"])
        self.assertTrue(t["schlagwort"].startswith("MT-98-Klassenarbeit"))   # neu fuer die Klasse gebildet
        self.assertEqual([f["text"] for f in pruefungen.fragen(self.con, neu)], ["Was ist ein Transistor?"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM bewertung WHERE pruefung_id = ?", (neu,)).fetchone()[0], 0)
        # beide sind danach unabhaengig
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": self.mc}])
        self.assertEqual(len(json.loads(self.con.execute("SELECT test FROM pruefung WHERE id = ?", (neu,)).fetchone()[0])["eintraege"]), 5)
        self.assertEqual(pruefungstest.holen(self.con, self.k, self.pid)["schlagwort"], "MT-99-eigenes")
        # die neue Pruefung erscheint in der Liste der Klasse MT 98, der Papiertest laesst sich erzeugen
        self.assertEqual([p["id"] for p in pruefungen.pruefungen(self.con, self.k["id"], k2, None, self.sj)], [neu])
        with self.assertRaises(pruefungen.PruefungFehler):
            with db.transaktion(self.con):
                pruefungen.kopieren(self.con, self.k, 9999, daten)


class Stufe4a(Basis):
    """Wahr/Falsch, Zuordnung und Lueckentext auf Papier (0.43.0)."""
    def setUp(self):
        super().setUp()
        with db.transaktion(self.con):
            self.wf = fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat, "name": "Aussagen", "teile": [
                {"typ": "wahrfalsch", "text": "<p>Ein Öffner ist in Ruhe geschlossen.</p>", "punkte": 1, "daten": {"richtig": True}},
                {"typ": "wahrfalsch", "text": "<p>Ein Motorschutzschalter schützt vor Überspannung.</p>", "punkte": 1, "daten": {"richtig": False}}]})
            self.wf2 = fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat, "name": "Noch eine", "teile": [
                {"typ": "wahrfalsch", "text": "<p>Ein Schließer ist in Ruhe offen.</p>", "punkte": 1, "daten": {"richtig": True}}]})
            self.zo = fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat, "name": "Kennbuchstaben", "teile": [
                {"typ": "zuordnung", "text": "<p>Ordnen Sie zu.</p>", "punkte": 4, "daten": {"paare": [
                    {"frage": "Q", "antwort": "Schalten"}, {"frage": "K", "antwort": "Verarbeiten"}, {"frage": "B", "antwort": "Erfassen"},
                    {"frage": "M", "antwort": "Antreiben"}], "ablenker": ["Speichern von Energie"]}}]})
            self.lz = fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat, "name": "Anlauf", "teile": [
                {"typ": "lueckentext", "text": "<p>Erst [[Stern]], dann [[Dreieck]]; Strom [[ein Drittel]].</p>", "punkte": 3,
                 "daten": {"darstellung": "ziehen", "gruppen": [1, 1, 2], "ablenker": [{"wort": "Reihe", "gruppe": 1}]}},
                {"typ": "lueckentext", "text": "<p>Im Anlauf: [[Stern]]</p>", "punkte": 1,
                 "daten": {"darstellung": "auswahl", "ablenker": [{"wort": "Dreieck", "gruppe": 1}, {"wort": "Reihe", "gruppe": 1}]}}]})

    def text(self, pdf):
        from pypdf import PdfReader
        return "\n".join(s.extract_text() for s in PdfReader(io.BytesIO(pdf)).pages)

    def test_papier(self):
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": x} for x in (self.wf, self.wf2, self.zo, self.lz)],
                       druck={"varianten": 2, "mischen": True, "deckblatt": False})
        t = pruefungstest.holen(self.con, self.k, self.pid)
        self.assertEqual(t["summe"], 11)
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "test", "A")
        a = self.text(pdf)
        self.assertEqual(a.count("Aussage"), 1)            # drei Aussagen hintereinander: ein Spaltenkopf
        if pruefungstest_pdf.schriften()["kasten"] == "☐":   # ohne DejaVu (lokal unter Windows) steht dort [  ]
            self.assertEqual(a.count("☐"), 6)
        self.assertIn("Tragen Sie den passenden Buchstaben", a)
        self.assertIn("e)", a)                              # vier Antworten + Ablenker rechts
        self.assertIn("(1)", a)
        self.assertNotIn("[[", a)
        self.assertGreater(a.index("Wörter für die Lücken"), a.index("Strom"))   # Wortliste unter dem Text
        self.assertRegex(a, r"\(\s*(Stern|Dreieck|Reihe)\s*/\s*(Stern|Dreieck|Reihe)\s*/\s*(Stern|Dreieck|Reihe)\s*\)")
        # Reihenfolge rechts: gemischt, je Gruppe fest; Loesung passt dazu
        zo = fragen.aufgabe_holen(self.con, self.k, self.zo)["teile"][0]
        druck = pruefungstest.holen(self.con, self.k, self.pid)["druck"]
        ra, rb = (pruefungstest.reihe(self.pid, zo, druck, v) for v in (0, 1))
        self.assertEqual(sorted(ra), sorted(["Schalten", "Verarbeiten", "Erfassen", "Antreiben", "Speichern von Energie"]))
        self.assertNotEqual(ra, ["Schalten", "Verarbeiten", "Erfassen", "Antreiben", "Speichern von Energie"])
        self.assertEqual(ra, pruefungstest.reihe(self.pid, zo, druck, 0))
        self.assertNotEqual(ra, rb)
        for x in ("Schalten", "Antreiben"):
            self.assertRegex(a, r"%s\)\s*%s" % (pruefungstest.wahl_zeichen(ra.index(x)), x))
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "loesung", "A")
        l = self.text(pdf)
        self.assertIn("Die Aussage ist wahr.", l)
        self.assertIn("Die Aussage ist falsch.", l)
        self.assertIn("1. Q → %s) Schalten" % pruefungstest.wahl_zeichen(ra.index("Schalten")), l)
        self.assertRegex(l, r"\(1\) Stern")
        # Loesungsliste: Zuordnung mit den Buchstaben der Gruppe
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "liste")
        kurz = " ".join("%d%s" % (i, pruefungstest.wahl_zeichen(ra.index(x))) for i, x in
                        enumerate(["Schalten", "Verarbeiten", "Erfassen", "Antreiben"], 1))
        self.assertIn(kurz, self.text(pdf))

    def test_ohne_mischen(self):
        with db.transaktion(self.con):
            a = fragen.aufgabe_holen(self.con, self.k, self.zo)
            a["teile"][0]["daten"]["mischen"] = False
            fragen.aufgabe_speichern(self.con, self.k, a, self.zo)
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": self.zo}], druck={"varianten": 2, "mischen": True})
        zo = fragen.aufgabe_holen(self.con, self.k, self.zo)["teile"][0]
        druck = pruefungstest.holen(self.con, self.k, self.pid)["druck"]
        self.assertEqual(pruefungstest.reihe(self.pid, zo, druck, 1), ["Schalten", "Verarbeiten", "Erfassen", "Antreiben", "Speichern von Energie"])


class Stufe4b(Basis):
    """Anordnung und berechnete Multiple Choice auf Papier (0.44.0)."""
    ELEMENTE = ["Sichtprüfung", "Isolationsmessung", "Spannung zuschalten", "Funktionsprüfung"]

    def setUp(self):
        super().setUp()
        with db.transaktion(self.con):
            self.an = fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat, "name": "Inbetriebnahme", "teile": [
                {"typ": "anordnung", "text": "<p>Bringen Sie die Schritte in die richtige Reihenfolge.</p>", "punkte": 2,
                 "daten": {"elemente": self.ELEMENTE}}]})
            self.mc = fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat, "name": "Strom", "rechnung": {
                "variablen": [{"name": "U", "von": 10, "bis": 30, "stellen": 0}, {"name": "R", "von": 100, "bis": 500, "stellen": 0}],
                "saetze": [{"U": 12, "R": 120}, {"U": 24, "R": 480}], "winkel": "grad"}, "teile": [
                {"typ": "berechnet", "text": "<p>{R} Ω an {U} V. Strom?</p>", "punkte": 2, "daten": {
                    "zeilen": [{"name": "I", "formel": "U/R", "einheit": "A"}], "stellen": 3, "stellenart": "signifikant",
                    "auswahl": {"antworten": [{"formel": "I", "anteil": 100}, {"formel": "U·R", "einheit": "W"}, {"formel": "I·1000"}]}}}]})

    def text(self, pdf):
        from pypdf import PdfReader
        return "\n".join(s.extract_text() for s in PdfReader(io.BytesIO(pdf)).pages)

    def test_papier(self):
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": x} for x in (self.an, self.mc)],
                       druck={"varianten": 2, "mischen": True, "deckblatt": False})
        an = fragen.aufgabe_holen(self.con, self.k, self.an)["teile"][0]
        druck = pruefungstest.holen(self.con, self.k, self.pid)["druck"]
        ra, rb = (pruefungstest.reihe(self.pid, an, druck, v) for v in (0, 1))
        self.assertEqual(sorted(ra), [0, 1, 2, 3])
        self.assertNotEqual(ra, [0, 1, 2, 3])                 # nie schon richtig sortiert
        self.assertEqual(ra, pruefungstest.reihe(self.pid, an, dict(druck, mischen=False), 5))
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "test", "A")
        a = self.text(pdf)
        self.assertIn("Tragen Sie die richtige Reihenfolge", a)
        lage = [a.index(self.ELEMENTE[i]) for i in ra]
        self.assertEqual(lage, sorted(lage))                  # in der gemischten Reihenfolge untereinander
        self.assertIn("0,1 A", a)                             # Werte aus Wertesatz 1: 12 V / 120 Ω
        self.assertIn("1440 W", a)
        self.assertIn("100 A", a)
        self.assertNotIn("{", a)
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "loesung", "A")
        l = self.text(pdf)
        self.assertIn("1. Sichtprüfung", l)
        self.assertIn("Nummern auf dem Blatt von oben nach unten: " + " · ".join(str(i + 1) for i in ra), l)
        mc = fragen.aufgabe_holen(self.con, self.k, self.mc)["teile"][0]
        r = pruefungstest.reihe(self.pid, mc, druck, 0)
        self.assertIn("Richtig: %s. 0,1 A" % "abc"[r.index(0)], l)
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "liste")
        self.assertIn(" ".join(str(i + 1) for i in ra), self.text(pdf))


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


class Stufe4c(Basis):
    """Bild beschriften auf Papier (0.45.0)."""

    def test_papier(self):
        with db.transaktion(self.con):
            hinten = fragen.bild_speichern(self.con, self.k["id"], base64.b64encode(png(200, 100)).decode(), "plan.png")
            self.bz = fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat, "name": "Plan", "teile": [
                {"typ": "bildziel", "text": "<p>Beschriften Sie den Plan.</p>", "punkte": 3, "daten": {"bild": hinten, "elemente": [
                    {"text": "Sicherung"}, {"text": "Schütz"}, {"text": "Motor"}, {"text": "Taster"}],
                    "ziele": [{"element": 2, "x": 0.6, "y": 0.7}, {"element": 0, "x": 0.1, "y": 0.1}, {"element": 1, "x": 0.5, "y": 0.1}]}}]})
        self.speichern(eintraege=[{"art": "aufgabe", "aufgabe_id": self.bz}], druck={"varianten": 2, "mischen": True, "deckblatt": False})
        t = fragen.aufgabe_holen(self.con, self.k, self.bz)["teile"][0]
        druck = pruefungstest.holen(self.con, self.k, self.pid)["druck"]
        r = pruefungstest.reihe(self.pid, t, druck, 0)
        self.assertEqual(sorted(r), [0, 1, 2, 3])
        self.assertNotEqual(r, [0, 1, 2, 3])
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "test", "A")
        a = Stufe4b.text(self, pdf)
        self.assertIn("Tragen Sie den Buchstaben des passenden Begriffs", a)
        for pos, i in enumerate(r):
            self.assertIn("%s)" % "abcd"[pos], a)
        lage = [a.index(["Sicherung", "Schütz", "Motor", "Taster"][i]) for i in r]
        self.assertEqual(lage, sorted(lage))
        # Loesung: Kaestchen von oben nach unten (bei gleicher Hoehe von links): Sicherung, Schuetz, Motor
        kurz = " ".join("%d%s" % (n, "abcd"[r.index(e)]) for n, e in enumerate((0, 1, 2), 1))
        l = pruefungstest.loesung(fragen.aufgabe_holen(self.con, self.k, self.bz), t, {}, {}, {}, {}, r)
        self.assertEqual(l["kurz"], kurz)
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "loesung", "A")
        self.assertIn("1. %s) Sicherung" % "abcd"[r.index(0)], Stufe4b.text(self, pdf))
        pdf, _ = pruefungstest.papier_pdf(self.con, self.k, self.pid, "liste")
        self.assertIn(kurz, Stufe4b.text(self, pdf))
