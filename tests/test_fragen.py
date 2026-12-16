"""Fragensammlung (0.34.0, berechnet 0.35.0): Bereinigen, Aufgaben mit Teilaufgaben und Bildern, Rechte, Moodle-XML einlesen und ausgeben.
Die Beispieldatei ist ausgedacht (keine echten Fragen)."""
import base64
import json
import shutil
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib

from app import db, formel, fragen, fragen_moodle, grunddaten, konten


def png(breite=4, hoehe=3):
    """Kleines gueltiges PNG."""
    def stueck(art, daten):
        return struct.pack(">I", len(daten)) + art + daten + struct.pack(">I", zlib.crc32(art + daten) & 0xffffffff)
    zeilen = b"".join(b"\0" + b"\xff\x00\x00" * breite for _ in range(hoehe))
    return (b"\x89PNG\r\n\x1a\n" + stueck(b"IHDR", struct.pack(">IIBBBBB", breite, hoehe, 8, 2, 0, 0, 0))
            + stueck(b"IDAT", zlib.compress(zeilen)) + stueck(b"IEND", b""))


BILD = base64.b64encode(png()).decode()

XML = """<?xml version="1.0" encoding="UTF-8"?>
<quiz>
  <question type="category"><category><text>$course$/top/Standard für Testkurs/Lernfeld 07/Messtechnik</text></category></question>
  <question type="multichoice">
    <name><text>Messgeraet</text></name>
    <questiontext format="moodle_auto_format"><text>Womit misst man Strom?</text></questiontext>
    <defaultgrade>1.0000000</defaultgrade><penalty>0.3333333</penalty>
    <single>true</single><shuffleanswers>true</shuffleanswers><answernumbering>abc</answernumbering>
    <answer fraction="100" format="moodle_auto_format"><text>Amperemeter</text></answer>
    <answer fraction="0" format="moodle_auto_format"><text>Voltmeter</text></answer>
  </question>
  <question type="description">
    <name><text>Spannungsteiler Beschreibung</text></name>
    <questiontext format="html"><text><![CDATA[<p dir="ltr" style="text-align: left;">Ein Teiler <img src="@@PLUGINFILE@@/Schaltung%201.png" width="300" class="img-fluid"> mit $$R_1$$.</p><script>alert(1)</script>]]></text>
      <file name="Schaltung 1.png" path="/" encoding="base64">{bild}</file></questiontext>
    <defaultgrade>0</defaultgrade>
  </question>
  <question type="numerical">
    <name><text>Spannungsteiler B</text></name>
    <questiontext format="html"><text><![CDATA[<p>Strom?</p>]]></text></questiontext>
    <defaultgrade>3.0000000</defaultgrade><penalty>0.1</penalty>
    <answer fraction="100"><text>0.002</text><tolerance>0</tolerance></answer>
    <units><unit><multiplier>1</multiplier><unit_name>A</unit_name></unit>
      <unit><multiplier>1000</multiplier><unit_name>mA</unit_name></unit>
      <unit><multiplier>1000000</multiplier><unit_name>$$\\mu$$A</unit_name></unit></units>
    <unitgradingtype>1</unitgradingtype><unitpenalty>0.15</unitpenalty><showunits>2</showunits><unitsleft>0</unitsleft>
  </question>
  <question type="essay">
    <name><text>Spannungsteiler A</text></name>
    <questiontext format="html"><text><![CDATA[<p>Erklären Sie.</p>]]></text></questiontext>
    <defaultgrade>2</defaultgrade><responseformat>editor</responseformat><responserequired>1</responserequired>
    <responsefieldlines>8</responsefieldlines><attachments>0</attachments>
    <graderinfo format="html"><text><![CDATA[<p>Teilung im Verhältnis der Widerstände</p>]]></text></graderinfo>
  </question>
  <question type="category"><category><text>$course$/top/Lernfeld 07/Rechnen</text></category></question>
  <question type="calculated">
    <name><text>Ohm</text></name>
    <questiontext format="html"><text><![CDATA[<p>U = {{u}} V, R = {{r}} Ohm. I?</p>]]></text></questiontext>
    <defaultgrade>2</defaultgrade><penalty>0.3333333</penalty><synchronize>0</synchronize>
    <answer fraction="100"><text>{{u}}/{{r}}</text><tolerance>0.01</tolerance><tolerancetype>1</tolerancetype>
      <correctanswerformat>2</correctanswerformat><correctanswerlength>4</correctanswerlength></answer>
    <unitgradingtype>0</unitgradingtype><unitpenalty>0.1</unitpenalty><showunits>3</showunits><unitsleft>0</unitsleft>
    <dataset_definitions>
      <dataset_definition><status><text>private</text></status><name><text>u</text></name><type>calculated</type>
        <distribution><text>uniform</text></distribution><minimum><text>10</text></minimum><maximum><text>20</text></maximum>
        <decimals><text>0</text></decimals><itemcount>2</itemcount>
        <dataset_items><dataset_item><number>1</number><value>12</value></dataset_item>
          <dataset_item><number>2</number><value>18</value></dataset_item></dataset_items><number_of_items>2</number_of_items></dataset_definition>
      <dataset_definition><status><text>private</text></status><name><text>r</text></name><type>calculated</type>
        <distribution><text>uniform</text></distribution><minimum><text>1</text></minimum><maximum><text>5</text></maximum>
        <decimals><text>1</text></decimals><itemcount>2</itemcount>
        <dataset_items><dataset_item><number>1</number><value>2.5</value></dataset_item>
          <dataset_item><number>2</number><value>4</value></dataset_item></dataset_items><number_of_items>2</number_of_items></dataset_definition>
    </dataset_definitions>
  </question>
  <question type="truefalse">
    <name><text>Wahr</text></name>
    <questiontext format="html"><text><![CDATA[<p>Strom fließt.</p>]]></text></questiontext>
    <defaultgrade>1</defaultgrade>
    <answer fraction="100"><text>true</text></answer><answer fraction="0"><text>false</text></answer>
  </question>
</quiz>
""".replace("{bild}", BILD).replace("{{", "{").replace("}}", "}")


class Basis(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.con = db.oeffnen(self.ordner)
        with db.transaktion(self.con):
            self.k = konten.anlegen(self.con, "gob", "Erste Lehrkraft", "lehrkraft", "geheim123", vorlaeufig=False)
            self.r = konten.anlegen(self.con, "rei", "Zweite Lehrkraft", "lehrkraft", "geheim123", vorlaeufig=False)
            self.bs = grunddaten.bildungsgang_speichern(self.con, {"name": "Mechatroniker/in", "kuerzel": "BSMT"})
            self.lf7 = grunddaten.lernfeld_speichern(self.con, {"bildungsgang_id": self.bs, "nummer": "LF 7", "name": "Steuerungen", "stunden": 80})
            self.lf9 = grunddaten.lernfeld_speichern(self.con, {"bildungsgang_id": self.bs, "nummer": "LF 9", "name": "Antriebe", "stunden": 60})
        self.k = dict(self.k, rolle="lehrkraft")
        self.r = dict(self.r, rolle="lehrkraft")

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.ordner, ignore_errors=True)

    def kategorie(self, name="Sensoren", konto=None, lf=None):
        with db.transaktion(self.con):
            return fragen.kategorie_speichern(self.con, konto or self.k, {"lernfeld_id": lf or self.lf9, "name": name})


class Bereinigen(unittest.TestCase):
    def test_nur_erlaubtes(self):
        t = fragen.bereinigen('<p style="color:red;text-align:center" onclick="x()">A<script>alert(1)</script><b>B</b>'
                              '<img src="/api/aufgabenbild/5" style="width:40%" onerror="x"><img src="http://x/y.png"><a href="j">C</a></p>')
        self.assertEqual(t, '<p style="text-align:center">A<b>B</b><img src="/api/aufgabenbild/5" alt="" style="width:40%">C</p>')
        self.assertEqual(fragen.bereinigen("<p><br></p>&nbsp;"), "")
        self.assertEqual(fragen.bereinigen("<b>offen"), "<b>offen</b>")
        self.assertEqual(fragen.bereinigen("a < b & c"), "a &lt; b &amp; c")

    def test_einheit_klar(self):
        self.assertEqual(fragen_moodle.einheit_klar("$$\\mu$$A")[:2], ("µA", True))
        self.assertEqual(fragen_moodle.einheit_klar("$$k\\Omega$$")[:2], ("kΩ", True))
        self.assertEqual(fragen_moodle.einheit_klar("mA"), ("mA", False, False))
        self.assertTrue(fragen_moodle.einheit_klar("$$\\frac{V}{A}$$")[2])

    def test_lernfeld_schluessel_und_pfad(self):
        self.assertEqual({fragen.lf_schluessel(x) for x in ("LF 9", "Lernfeld 09", "9", "lf09")}, {"9"})
        self.assertEqual(fragen_moodle.pfad_teilen("$course$/top/Standard für X/Lernfeld 09/A//B"), ["Lernfeld 09", "A/B"])
        self.assertEqual(fragen_moodle.lernfeld_aus_pfad(["Lernfeld 09"]), ("9", ["Allgemein"]))


class Aufgaben(Basis):
    def mc(self):
        return {"typ": "multichoice", "text": "<p>Frage?</p>", "punkte": 2,
                "daten": {"einzeln": True, "antworten": [{"text": "ja", "anteil": 100}, {"text": "nein", "anteil": 0}]}}

    def test_anlegen_mit_teilen_und_bild(self):
        kid = self.kategorie()
        with db.transaktion(self.con):
            bid = fragen.bild_speichern(self.con, self.k["id"], "data:image/png;base64," + BILD, "Plan.png")
            aid = fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": kid, "name": "Heizung",
                                                              "text": '<p>Schaltung <img src="/api/aufgabenbild/%d"></p>' % bid,
                                                              "teile": [self.mc(), {"typ": "numerisch", "text": "Strom?", "punkte": 3, "daten": {
                                                                  "antworten": [{"wert": "0,5", "toleranz": 1, "toleranzart": "relativ", "anteil": 100}],
                                                                  "einheiten": [{"name": "A", "faktor": 1}, {"name": "mA", "faktor": 1000}]}}]})
        a = fragen.aufgabe_holen(self.con, self.k, aid)
        self.assertEqual([t["typ"] for t in a["teile"]], ["multichoice", "numerisch"])
        self.assertEqual(a["teile"][1]["daten"]["antworten"][0]["wert"], 0.5)
        self.assertEqual([b["id"] for b in a["bilder"]], [bid])
        liste = fragen.aufgaben(self.con, self.k, kid)
        self.assertEqual((liste[0]["punkte"], liste[0]["teile"], liste[0]["bilder"]), (5, 2, 1))
        # Bild aus dem Text genommen: faellt weg
        with db.transaktion(self.con):
            fragen.aufgabe_speichern(self.con, self.k, dict(a, text="<p>ohne Bild</p>"), aid)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM aufgabe_bild").fetchone()[0], 0)

    def test_pruefungen(self):
        kid = self.kategorie()
        falsch = [
            dict(self.mc(), daten={"einzeln": True, "antworten": [{"text": "ja", "anteil": 0}, {"text": "nein", "anteil": 0}]}),
            {"typ": "numerisch", "text": "x", "daten": {"antworten": [{"wert": "abc"}]}},
            {"typ": "numerisch", "text": "x", "daten": {"antworten": [{"wert": 1, "anteil": 100}], "einheiten": [{"name": "mA", "faktor": 1000}]}},
            {"typ": "berechnet", "text": "x", "daten": {}},
            dict(self.mc(), text=""),
        ]
        for teil in falsch:
            with self.subTest(teil=teil), self.assertRaises(fragen.FragenFehler):
                fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": kid, "name": "X", "teile": [teil]})

    def test_rechte_und_uebernehmen(self):
        kid = self.kategorie()
        with db.transaktion(self.con):
            aid = fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": kid, "name": "Meine", "teile": [self.mc()]})
        a = fragen.aufgabe_holen(self.con, self.r, aid)
        self.assertFalse(a["darf"])
        with self.assertRaises(fragen.FragenFehler):
            fragen.aufgabe_speichern(self.con, self.r, dict(a, name="Fremd"), aid)
        with self.assertRaises(fragen.FragenFehler):
            fragen.aufgabe_loeschen(self.con, self.r, aid)
        with self.assertRaises(fragen.FragenFehler):
            fragen.kategorie_loeschen(self.con, self.r, kid)
        with db.transaktion(self.con):
            kopie = fragen.aufgabe_kopieren(self.con, self.r, aid)
        self.assertTrue(fragen.aufgabe_holen(self.con, self.r, kopie)["darf"])
        # Kategorie mit fremder Aufgabe darf auch der Besitzer nicht loeschen
        with self.assertRaises(fragen.FragenFehler):
            fragen.kategorie_loeschen(self.con, self.k, kid)

    def test_vorgaben(self):
        self.assertEqual(fragen.vorgaben(self.con, self.k["id"])["stellen"], 4)
        with db.transaktion(self.con):
            fragen.vorgaben_setzen(self.con, self.k["id"], {"toleranz": "2", "toleranzart": "relativ", "stellen": 3, "stellenart": "signifikant",
                                                            "einheit_abzug": 0.2, "abzug": 0, "vorsaetze": {"A": ["m", "", "µ"]}})
        v = fragen.vorgaben(self.con, self.k["id"])
        self.assertEqual((v["toleranz"], v["stellen"], v["vorsaetze"]["A"]), (2.0, 3, ["µ", "m", ""]))
        self.assertEqual(fragen.vorgaben(self.con, self.r["id"])["toleranz"], 1.0)


class MoodleXml(Basis):
    def test_pruefen(self):
        v = fragen_moodle.pruefen(self.con, XML, self.bs)
        self.assertEqual((v["fragen"], v["aufgaben"]), (6, 4))
        self.assertEqual(v["mehrteilig"], [{"name": "Spannungsteiler", "teile": 2}])
        self.assertEqual([(k["lernfeld_id"], k["pfad"]) for k in v["kategorien"]], [(self.lf7, "Messtechnik"), (self.lf7, "Rechnen")])
        self.assertEqual(v["bilder"]["anzahl"], 1)
        self.assertTrue(any("Toleranz 0" in h for h in v["hinweise"]))
        self.assertTrue(any("µA" in h for h in v["hinweise"]))

    def test_einlesen_und_wieder_ausgeben(self):
        with db.transaktion(self.con):
            r = fragen_moodle.einlesen(self.con, self.k, XML, self.bs)
        self.assertEqual((r["aufgaben"], r["kategorien_neu"]), (4, 2))
        kat = {k["name"]: k["id"] for lf in fragen.sammlung(self.con, self.bs) for k in lf["kategorien"]}
        mess = fragen.aufgaben(self.con, self.k, kat["Messtechnik"])
        self.assertEqual([(a["name"], a["typen"]) for a in mess], [("Messgeraet", ["multichoice"]), ("Spannungsteiler", ["freitext", "numerisch"])])
        teiler = fragen.aufgabe_holen(self.con, self.k, mess[1]["id"])
        self.assertNotIn("script", teiler["text"])
        self.assertRegex(teiler["text"], r'<img src="/api/aufgabenbild/\d+" alt="" style="width:300px">')
        self.assertEqual([e["name"] for e in teiler["teile"][1]["daten"]["einheiten"]], ["A", "mA", "µA"])
        self.assertEqual(teiler["teile"][0]["daten"]["bewertungshinweis"], "<p>Teilung im Verhältnis der Widerstände</p>")
        rechnen = fragen.aufgaben(self.con, self.k, kat["Rechnen"])
        self.assertEqual([a["typen"] for a in rechnen], [["berechnet"], ["wahrfalsch"]])   # Wahr/Falsch seit 0.43.0 bearbeitbar
        # zweimal einlesen: nichts doppelt
        with db.transaktion(self.con):
            r = fragen_moodle.einlesen(self.con, self.k, XML, self.bs)
        self.assertEqual((r["aufgaben"], r["uebersprungen"]), (0, 4))

        # Ausgeben: Kategorien, Beschreibung + Teile, Bild als Datei, Einheiten, relative Toleranz umgerechnet
        with db.transaktion(self.con):
            t = teiler["teile"][1]
            t["daten"]["antworten"][0].update(toleranz=1, toleranzart="relativ")
            fragen.aufgabe_speichern(self.con, self.k, teiler, teiler["id"])
        ids = fragen_moodle.kategorie_aufgaben(self.con, kat["Messtechnik"]) + fragen_moodle.kategorie_aufgaben(self.con, kat["Rechnen"])
        aus = fragen_moodle.exportieren(self.con, ids)
        q = ET.fromstring(aus.encode())
        kategorien = [x.findtext("category/text") for x in q.findall("question[@type='category']")]
        self.assertEqual(kategorien, ["$course$/top/Lernfeld 07/Messtechnik", "$course$/top/Lernfeld 07/Rechnen"])
        namen = [(x.get("type"), x.findtext("name/text")) for x in q.findall("question") if x.get("type") != "category"]
        self.assertEqual(namen, [("multichoice", "Messgeraet"), ("description", "Spannungsteiler Beschreibung"), ("essay", "Spannungsteiler A"),
                                 ("numerical", "Spannungsteiler B"), ("calculated", "Ohm"), ("truefalse", "Wahr")])
        beschr = q.find("question[@type='description']/questiontext")
        self.assertIn("@@PLUGINFILE@@/Schaltung%201.png", beschr.findtext("text"))
        self.assertEqual(base64.b64decode(beschr.find("file").text), png())
        num = q.find("question[@type='numerical']")
        self.assertEqual((num.findtext("answer/text"), num.findtext("answer/tolerance")), ("0.002", "0.00002"))
        self.assertEqual([u.findtext("unit_name") for u in num.findall("units/unit")], ["A", "mA", "µA"])
        self.assertEqual(num.findtext("showunits"), "2")
        calc = q.find("question[@type='calculated']")
        self.assertEqual(calc.findtext("answer/text"), "{u}/{r}")
        self.assertEqual([i.findtext("value") for i in calc.findall("dataset_definitions/dataset_definition/dataset_items/dataset_item")],
                         ["12", "18", "2.5", "4"])
        # und die Ausgabe laesst sich wieder einlesen (gleiche Aufteilung)
        v = fragen_moodle.pruefen(self.con, aus, self.bs)
        self.assertEqual((v["fragen"], v["aufgaben"], v["doppelt"]), (6, 4, 4))

    def test_bauart_einzeln(self):
        with db.transaktion(self.con):
            fragen_moodle.einlesen(self.con, self.k, XML, self.bs)
        aid = self.con.execute("SELECT id FROM aufgabe WHERE name = 'Spannungsteiler'").fetchone()[0]
        a = fragen.aufgabe_holen(self.con, self.k, aid)
        with db.transaktion(self.con):
            fragen.aufgabe_speichern(self.con, self.k, dict(a, bauart="einzeln"), aid)
        q = ET.fromstring(fragen_moodle.exportieren(self.con, [aid]).encode())
        self.assertIsNone(q.find("question[@type='description']"))
        self.assertTrue(all("Ein Teiler" in x.findtext("questiontext/text") for x in q.findall("question")
                            if x.get("type") != "category"))

    def test_fehler(self):
        for text in ("", "kein xml", "<root/>", '<!DOCTYPE x [<!ENTITY a "b">]><quiz/>'):
            with self.subTest(text=text), self.assertRaises(fragen.FragenFehler):
                fragen_moodle.pruefen(self.con, text, self.bs)
        ohne = XML.replace("Lernfeld 07/", "")
        with self.assertRaises(fragen.FragenFehler):
            fragen_moodle.einlesen(self.con, self.k, ohne, self.bs)
        with db.transaktion(self.con):
            r = fragen_moodle.einlesen(self.con, self.k, ohne, self.bs, self.lf9)
        self.assertEqual(r["aufgaben"], 4)



class Berechnet(Basis):
    """Berechnete Teilaufgaben mit mehrzeiliger Rechnung, gemeinsamen Variablen und Wertesaetzen (0.35.0)."""

    def aufgabe(self, **mehr):
        rechnung = {"variablen": [{"name": "ub", "von": 12, "bis": 24, "stellen": 0}, {"name": "p", "von": 10, "bis": 40, "stellen": 1}],
                    "saetze": [{"ub": 24, "p": 24.0}, {"ub": 12, "p": 18.5}, {"ub": 18, "p": 30}], "winkel": "grad"}
        daten = {"kategorie_id": self.kategorie("Transistor"), "name": "Heizung", "text": "<p>Heizung mit {p} W an {ub} V.</p>",
                 "rechnung": rechnung, "teile": [
                     {"typ": "berechnet", "text": "<p>Strom?</p>", "punkte": 2, "daten": {
                         "zeilen": [{"name": "I_C", "formel": "p/ub", "einheit": "A"}], "toleranz": 1, "toleranzart": "relativ",
                         "stellen": 4, "stellenart": "signifikant", "einheiten": [{"name": "A", "faktor": 1}, {"name": "mA", "faktor": 1000}],
                         "anzeige": "auswahl", "einheit_abzug": 0.1}},
                     {"typ": "freitext", "text": "<p>Warum?</p>", "punkte": 1, "daten": {"bewertungshinweis": "", "vorlage": ""}},
                     {"typ": "berechnet", "text": "<p>Basisstrom bei B = 150?</p>", "punkte": 3, "daten": {
                         "zeilen": [{"name": "I_B", "formel": "I_C/150", "einheit": "A"}, {"name": "I_Bue", "formel": "3·I_B"}],
                         "toleranz": 0.01, "toleranzart": "absolut", "stellen": 3, "stellenart": "nachkomma"}}]}
        daten.update(mehr)
        with db.transaktion(self.con):
            return fragen.aufgabe_speichern(self.con, self.k, daten)

    def test_speichern_und_pruefen(self):
        aid = self.aufgabe()
        a = fragen.aufgabe_holen(self.con, self.k, aid)
        self.assertEqual([v["name"] for v in a["rechnung"]["variablen"]], ["ub", "p"])
        self.assertEqual(a["teile"][2]["daten"]["zeilen"][1], {"name": "I_Bue", "formel": "3·I_B", "einheit": ""})
        self.assertEqual(a["teile"][0]["daten"]["einheiten"][1]["name"], "mA")
        self.assertEqual(fragen.aufgaben(self.con, self.k, a["kategorie_id"])[0]["typen"], ["berechnet", "freitext", "berechnet"])
        # Kopie behaelt die Rechnung
        with db.transaktion(self.con):
            neu = fragen.aufgabe_kopieren(self.con, self.r, aid)
        self.assertEqual(fragen.aufgabe_holen(self.con, self.r, neu)["rechnung"], a["rechnung"])
        fehler = (
            ({"teile": [{"typ": "berechnet", "text": "x", "daten": {"zeilen": [{"name": "E", "formel": "1/(ub-12)"}]}}]}, "Wertesatz 2: Division durch 0"),
            ({"teile": [{"typ": "berechnet", "text": "x", "daten": {"zeilen": [{"name": "E", "formel": "ub·R"}]}}]}, "weder Variable"),
            ({"teile": [{"typ": "berechnet", "text": "x", "daten": {"zeilen": [{"name": "E", "formel": "2·3"}]}}]}, "keiner Variable"),
            ({"teile": [{"typ": "berechnet", "text": "x", "daten": {"zeilen": [{"name": "ub", "formel": "p"}]}}]}, "schon eine Variable"),
            ({"rechnung": None, "teile": [{"typ": "berechnet", "text": "x", "daten": {"zeilen": [{"name": "E", "formel": "2"}]}}]}, "Variable anlegen"),
            ({"rechnung": {"variablen": [{"name": "1x", "von": 1, "bis": 2}], "saetze": [{}]}}, "Buchstaben"),
            ({"rechnung": {"variablen": [{"name": "sin", "von": 1, "bis": 2}], "saetze": [{}]}}, "Funktion"),
            ({"rechnung": {"variablen": [{"name": "x", "von": 3, "bis": 2}], "saetze": [{"x": 1}]}}, "kleiner"),
            ({"rechnung": {"variablen": [{"name": "x", "von": 1, "bis": 2}], "saetze": []}}, "Wertesätze"),
            ({"rechnung": {"variablen": [{"name": "x", "von": 1, "bis": 2}], "saetze": [{"y": 1}]}}, "Wert von x in Wertesatz 1"),
        )
        for mehr, teil in fehler:
            with self.subTest(teil=teil), self.assertRaisesRegex(fragen.FragenFehler, teil):
                self.aufgabe(**mehr)

    def test_export_mit_geteilten_variablen_und_wieder_einlesen(self):
        aid = self.aufgabe()
        q = ET.fromstring(fragen_moodle.exportieren(self.con, [aid]).encode())
        fr = [x for x in q.findall("question") if x.get("type") != "category"]
        # Variablen im Ausgangstext: keine Beschreibung, der Text steht bei jeder Teilaufgabe
        self.assertEqual([(x.get("type"), x.findtext("name/text")) for x in fr],
                         [("calculated", "Heizung A"), ("essay", "Heizung B"), ("calculated", "Heizung C")])
        a, c = fr[0], fr[2]
        namen = [d.findtext("name/text") for d in a.findall("dataset_definitions/dataset_definition")]
        self.assertTrue(all(n.split("_lk")[0] in ("ub", "p") and len(n.split("_lk")[1]) == 5 for n in namen), namen)
        ub, p = sorted(namen, reverse=True)
        self.assertEqual(a.findtext("answer/text"), "{%s}/{%s}" % (p, ub))
        self.assertEqual(c.findtext("answer/text"), "3*(({%s}/{%s})/150)" % (p, ub))
        self.assertIn("{%s} W an {%s} V" % (p, ub), a.findtext("questiontext/text"))
        self.assertEqual({d.findtext("status/text") for x in (a, c) for d in x.findall("dataset_definitions/dataset_definition")}, {"shared"})
        self.assertEqual((a.findtext("synchronize"), c.findtext("synchronize")), ("1", "1"))
        def_p = [d for d in a.findall("dataset_definitions/dataset_definition") if d.findtext("name/text") == p][0]
        self.assertEqual([i.findtext("value") for i in def_p.findall("dataset_items/dataset_item")], ["24", "18.5", "30"])
        self.assertEqual((a.findtext("answer/tolerance"), a.findtext("answer/tolerancetype"), a.findtext("answer/correctanswerformat"),
                          a.findtext("answer/correctanswerlength")), ("0.01", "1", "2", "4"))
        self.assertEqual((c.findtext("answer/tolerance"), c.findtext("answer/tolerancetype"), c.findtext("answer/correctanswerformat")), ("0.01", "2", "1"))
        self.assertEqual([u.findtext("unit_name") for u in a.findall("units/unit")], ["A", "mA"])
        # wieder einlesen: eine Aufgabe mit Ausgangstext, Namen ohne Zusatz, eine gemeinsame Rechnung, Formeln als Zeilen
        xml = fragen_moodle.exportieren(self.con, [aid])
        with db.transaktion(self.con):
            self.con.execute("DELETE FROM aufgabe")
            r = fragen_moodle.einlesen(self.con, self.k, xml, self.bs)
        self.assertEqual(r["aufgaben"], 1)
        neu = fragen.aufgabe_holen(self.con, self.k, self.con.execute("SELECT id FROM aufgabe").fetchone()[0])
        self.assertEqual((neu["name"], neu["text"], neu["bauart"]), ("Heizung", "<p>Heizung mit {p} W an {ub} V.</p>", "einzeln"))
        self.assertEqual([t["text"] for t in neu["teile"]], ["<p>Strom?</p>", "<p>Warum?</p>", "<p>Basisstrom bei B = 150?</p>"])
        self.assertEqual([v["name"] for v in neu["rechnung"]["variablen"]], ["ub", "p"])
        self.assertEqual(neu["rechnung"]["saetze"][1], {"ub": 12, "p": 18.5})
        self.assertEqual([t["daten"]["zeilen"][0]["formel"] for t in neu["teile"] if t["typ"] == "berechnet"], ["p/ub", "3·p/ub/150"])
        self.assertEqual([t["daten"]["zeilen"][0]["name"] for t in neu["teile"] if t["typ"] == "berechnet"], ["Ergebnis_A", "Ergebnis_B"])

    def test_export_einzeln_privat(self):
        aid = self.aufgabe(text="", teile=[{"typ": "berechnet", "text": "<p>I bei {p} W?</p>", "punkte": 2, "daten": {
            "zeilen": [{"name": "I", "formel": "p/ub"}], "toleranz": 1, "toleranzart": "relativ", "stellen": 4, "stellenart": "signifikant"}}])
        q = ET.fromstring(fragen_moodle.exportieren(self.con, [aid]).encode())
        calc = q.find("question[@type='calculated']")
        self.assertEqual(calc.findtext("answer/text"), "{p}/{ub}")
        self.assertEqual([d.findtext("status/text") + ":" + d.findtext("name/text") for d in calc.findall("dataset_definitions/dataset_definition")],
                         ["private:ub", "private:p"])
        self.assertEqual(calc.findtext("synchronize"), "0")

    def test_import_unbekannte_formel_bleibt(self):
        xml = XML.replace("{u}/{r}", "fmod({u},{r})")
        with db.transaktion(self.con):
            fragen_moodle.einlesen(self.con, self.k, xml, self.bs)
        z = self.con.execute("SELECT a.rechnung, t.daten FROM aufgabe a JOIN aufgabe_teil t ON t.aufgabe_id = a.id WHERE a.name = 'Ohm'").fetchone()
        self.assertEqual(z["rechnung"], "")
        self.assertEqual(json.loads(z["daten"])["antworten"][0]["formel"], "fmod({u},{r})")
        q = ET.fromstring(fragen_moodle.exportieren(self.con, [self.con.execute("SELECT id FROM aufgabe WHERE name = 'Ohm'").fetchone()[0]]).encode())
        self.assertEqual(q.findtext("question[@type='calculated']/answer/text"), "fmod({u},{r})")

    def test_import_wird_rechnung(self):
        with db.transaktion(self.con):
            fragen_moodle.einlesen(self.con, self.k, XML, self.bs)
        aid = self.con.execute("SELECT id FROM aufgabe WHERE name = 'Ohm'").fetchone()[0]
        a = fragen.aufgabe_holen(self.con, self.k, aid)
        self.assertEqual(a["rechnung"]["saetze"], [{"u": 12, "r": 2.5}, {"u": 18, "r": 4}])
        self.assertEqual(a["teile"][0]["daten"]["zeilen"], [{"name": "Ergebnis", "formel": "u/r", "einheit": ""}])
        self.assertEqual((a["teile"][0]["daten"]["toleranz"], a["teile"][0]["daten"]["toleranzart"]), (1.0, "relativ"))
        # bearbeiten wie im Editor: Zwischenergebnis davor
        a["teile"][0]["daten"]["zeilen"] = [{"name": "G", "formel": "1/r"}, {"name": "Ergebnis", "formel": "u·G"}]
        with db.transaktion(self.con):
            fragen.aufgabe_speichern(self.con, self.k, a, aid)
        q = ET.fromstring(fragen_moodle.exportieren(self.con, [aid]).encode())
        self.assertEqual(q.findtext("question[@type='calculated']/answer/text"), "{u}*(1/{r})")


if __name__ == "__main__":
    unittest.main()


# --- Stufe 4a (0.43.0): Wahr/Falsch, Zuordnung, Lueckentext ---

XML_4A = """<?xml version="1.0" encoding="UTF-8"?>
<quiz>
  <question type="category"><category><text>$course$/top/Lernfeld 07/Schuetzschaltung</text></category></question>
  <question type="truefalse">
    <name><text>Oeffner</text></name>
    <questiontext format="html"><text><![CDATA[<p>Ein Öffner ist in Ruhe geschlossen.</p>]]></text></questiontext>
    <defaultgrade>1</defaultgrade><penalty>1</penalty>
    <answer fraction="0"><text>true</text><feedback><text>Leider nein.</text></feedback></answer>
    <answer fraction="100"><text>false</text><feedback><text>Genau.</text></feedback></answer>
  </question>
  <question type="match">
    <name><text>Kennbuchstaben</text></name>
    <questiontext format="html"><text><![CDATA[<p>Ordnen Sie zu.</p>]]></text></questiontext>
    <defaultgrade>3</defaultgrade><shuffleanswers>true</shuffleanswers>
    <correctfeedback format="html"><text><![CDATA[<p>Alles richtig.</p>]]></text></correctfeedback>
    <subquestion format="html"><text><![CDATA[<p>Q <img src="@@PLUGINFILE@@/q.png"></p>]]></text>
      <file name="q.png" path="/" encoding="base64">{bild}</file><answer><text>Schalten</text></answer></subquestion>
    <subquestion format="html"><text><![CDATA[<p>K</p>]]></text><answer><text>Verarbeiten</text></answer></subquestion>
    <subquestion format="html"><text></text><answer><text>Speichern</text></answer></subquestion>
  </question>
  <question type="gapselect">
    <name><text>Anlauf</text></name>
    <questiontext format="html"><text><![CDATA[<p>Erst [[1]], dann [[2]]; der Strom sinkt auf [[3]], wieder [[1]].</p>]]></text></questiontext>
    <defaultgrade>4</defaultgrade><shuffleanswers>0</shuffleanswers>
    <selectoption><text>Stern</text><group>1</group></selectoption>
    <selectoption><text>Dreieck</text><group>1</group></selectoption>
    <selectoption><text>ein Drittel</text><group>2</group></selectoption>
    <selectoption><text>Reihe</text><group>1</group></selectoption>
    <selectoption><text>die Hälfte</text><group>2</group></selectoption>
  </question>
  <question type="ddwtos">
    <name><text>Kaputt</text></name>
    <questiontext format="html"><text><![CDATA[<p>Lücke [[4]] ohne Wort.</p>]]></text></questiontext>
    <dragbox><text>A</text><group>1</group></dragbox>
  </question>
</quiz>
""".replace("{bild}", BILD)


class Stufe4a(Basis):
    def neu(self, teile, name="Schuetz", text=""):
        if not hasattr(self, "kat4a"):
            self.kat4a = self.kategorie("Schuetz", lf=self.lf7)
        kat = self.kat4a
        with db.transaktion(self.con):
            return fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": kat, "name": name, "text": text, "teile": teile})

    def test_speichern_und_pruefen(self):
        aid = self.neu([
            {"typ": "wahrfalsch", "text": "<p>Aussage</p>", "daten": {"richtig": False, "feedback_wahr": "<p>Nein</p><script>x</script>"}},
            {"typ": "zuordnung", "text": "<p>Zuordnen</p>", "punkte": 3, "daten": {"mischen": False, "paare": [
                {"frage": "<p>Q</p>", "antwort": "<b>Schalten</b>"}, {"frage": "K", "antwort": "  Verarbeiten "}], "ablenker": ["Speichern", " "]}},
            {"typ": "lueckentext", "text": "<p>Erst [[Stern]], dann [[ Dreieck ]].</p>", "punkte": 2,
             "daten": {"darstellung": "ziehen", "gruppen": [1, 99], "ablenker": [{"wort": "Reihe", "gruppe": 1}, {"wort": "[x]"}], "unbegrenzt": 1}}])
        a = fragen.aufgabe_holen(self.con, self.k, aid)
        wf, zo, lt = a["teile"]
        self.assertEqual(wf["daten"], {"richtig": False, "feedback_wahr": "<p>Nein</p>", "feedback_falsch": ""})
        self.assertEqual(zo["daten"], {"mischen": False, "paare": [{"frage": "<p>Q</p>", "antwort": "Schalten"},
                                                                   {"frage": "K", "antwort": "Verarbeiten"}], "ablenker": ["Speichern"]})
        self.assertEqual(lt["daten"], {"darstellung": "ziehen", "mischen": True, "unbegrenzt": True, "gruppen": [1, 1],
                                       "ablenker": [{"wort": "Reihe", "gruppe": 1}]})
        self.assertEqual(fragen.luecken_woerter(lt["text"]), ["Stern", "Dreieck"])
        self.assertEqual(fragen.aufgaben(self.con, self.k, a["kategorie_id"])[0]["typen"], ["wahrfalsch", "zuordnung", "lueckentext"])
        for teil, fehler in (({"typ": "zuordnung", "text": "x", "daten": {"paare": [{"frage": "a", "antwort": "b"}]}}, "zwei Paare"),
                             ({"typ": "zuordnung", "text": "x", "daten": {"paare": [{"frage": "a", "antwort": "b"}, {"frage": "c", "antwort": "d"}]}},
                              "drei verschiedene"),
                             ({"typ": "zuordnung", "text": "x", "daten": {"paare": [{"frage": "a", "antwort": "b"}, {"frage": "", "antwort": "d"}],
                                                                          "ablenker": ["e"]}}, "Paar 2"),
                             ({"typ": "lueckentext", "text": "<p>ohne Lücke</p>", "daten": {}}, "mindestens eine Lücke")):
            with self.subTest(fehler=fehler), self.assertRaisesRegex(fragen.FragenFehler, fehler):
                self.neu([teil], name="Fehler")
        # Auswahl ohne zweites Wort in einer Gruppe: Hinweis in der Liste
        aid = self.neu([{"typ": "lueckentext", "text": "<p>[[Stern]]</p>", "daten": {"darstellung": "auswahl"}}], name="Einsam")
        liste = {x["name"]: x for x in fragen.aufgaben(self.con, self.k, a["kategorie_id"])}
        self.assertIn("Lücke ohne Auswahl", liste["Einsam"]["hinweise"])

    def test_moodle_hin_und_zurueck(self):
        with db.transaktion(self.con):
            r = fragen_moodle.einlesen(self.con, self.k, XML_4A, self.bs)
        self.assertEqual(r["aufgaben"], 4)
        kat = {k["name"]: k["id"] for lf in fragen.sammlung(self.con, self.bs) for k in lf["kategorien"]}["Schuetzschaltung"]
        liste = {x["name"]: x for x in fragen.aufgaben(self.con, self.k, kat)}
        self.assertEqual({n: x["typen"] for n, x in liste.items()},
                         {"Oeffner": ["wahrfalsch"], "Kennbuchstaben": ["zuordnung"], "Anlauf": ["lueckentext"], "Kaputt": ["roh"]})
        wf = fragen.aufgabe_holen(self.con, self.k, liste["Oeffner"]["id"])["teile"][0]
        self.assertEqual(wf["daten"], {"richtig": False, "feedback_wahr": "Leider nein.", "feedback_falsch": "Genau."})
        zo = fragen.aufgabe_holen(self.con, self.k, liste["Kennbuchstaben"]["id"])["teile"][0]
        self.assertRegex(zo["daten"]["paare"][0]["frage"], r'<img src="/api/aufgabenbild/\d+"')
        self.assertEqual((zo["daten"]["ablenker"], zo["daten"]["rm_richtig"]), (["Speichern"], "<p>Alles richtig.</p>"))
        lt = fragen.aufgabe_holen(self.con, self.k, liste["Anlauf"]["id"])["teile"][0]
        self.assertEqual(lt["text"], "<p>Erst [[Stern]], dann [[Dreieck]]; der Strom sinkt auf [[ein Drittel]], wieder [[Stern]].</p>")
        self.assertEqual(lt["daten"], {"darstellung": "auswahl", "mischen": False, "unbegrenzt": False, "gruppen": [1, 1, 2, 1],
                                       "ablenker": [{"wort": "Reihe", "gruppe": 1}, {"wort": "die Hälfte", "gruppe": 2}]})
        # Ausgeben und wieder einlesen
        aus = fragen_moodle.exportieren(self.con, fragen_moodle.kategorie_aufgaben(self.con, kat))
        q = ET.fromstring(aus.encode())
        self.assertEqual([x.get("type") for x in q.findall("question") if x.get("type") != "category"],
                         ["truefalse", "match", "gapselect", "ddwtos"])
        tf = q.find("question[@type='truefalse']")
        self.assertEqual([(x.get("fraction"), x.findtext("text"), x.findtext("feedback/text")) for x in tf.findall("answer")],
                         [("0", "true", "Leider nein."), ("100", "false", "Genau.")])
        m = q.find("question[@type='match']")
        self.assertEqual([x.findtext("answer/text") for x in m.findall("subquestion")], ["Schalten", "Verarbeiten", "Speichern"])
        self.assertIn("@@PLUGINFILE@@/q.png", m.find("subquestion/text").text)
        self.assertEqual(base64.b64decode(m.find("subquestion/file").text), png())
        self.assertEqual(m.findtext("correctfeedback/text"), "<p>Alles richtig.</p>")
        g = q.find("question[@type='gapselect']")
        self.assertIn("Erst [[1]], dann [[2]]; der Strom sinkt auf [[3]], wieder [[1]].", g.findtext("questiontext/text"))
        self.assertEqual([(x.findtext("text"), x.findtext("group")) for x in g.findall("selectoption")],
                         [("Stern", "1"), ("Dreieck", "1"), ("ein Drittel", "2"), ("Reihe", "1"), ("die Hälfte", "2")])
        self.assertEqual(g.findtext("shuffleanswers"), "0")
        v = fragen_moodle.pruefen(self.con, aus, self.bs)
        self.assertEqual((v["fragen"], v["aufgaben"], v["doppelt"]), (4, 4, 4))

    def test_ziehen_mehrfach_und_unbegrenzt(self):
        aid = self.neu([{"typ": "lueckentext", "text": "<p>[[Stern]] und [[Stern]] und [[Dreieck]]</p>",
                         "daten": {"darstellung": "ziehen", "ablenker": [{"wort": "Reihe", "gruppe": 2}]}}])
        q = ET.fromstring(fragen_moodle.exportieren(self.con, [aid]).encode()).find("question[@type='ddwtos']")
        self.assertIn("[[1]] und [[1]] und [[2]]", q.findtext("questiontext/text"))
        self.assertEqual([(x.findtext("text"), x.findtext("group"), x.find("infinite") is not None) for x in q.findall("dragbox")],
                         [("Stern", "1", True), ("Dreieck", "1", False), ("Reihe", "2", False)])

    def test_umwandeln(self):
        with db.transaktion(self.con):
            fragen_moodle.einlesen(self.con, self.k, XML, self.bs)     # Wahr/Falsch dort ist heute schon bearbeitbar
        kat = {k["name"]: k["id"] for lf in fragen.sammlung(self.con, self.bs) for k in lf["kategorien"]}["Rechnen"]
        aid = [x for x in fragen.aufgaben(self.con, self.k, kat) if x["name"] == "Wahr"][0]["id"]
        # so lag eine Wahr/Falsch-Frage vor 0.43.0 in der Sammlung: unveraendert aus Moodle
        q = ET.fromstring(XML.encode()).find("question[@type='truefalse']")
        with db.transaktion(self.con):
            self.con.execute("UPDATE aufgabe_teil SET typ = 'roh', daten = ? WHERE aufgabe_id = ?",
                             (json.dumps({"moodle_typ": "truefalse", "xml": ET.tostring(q, encoding="unicode")}), aid))
        a = fragen.aufgabe_holen(self.con, self.k, aid)
        tid = a["teile"][0]["id"]
        with self.assertRaisesRegex(fragen.FragenFehler, "angelegt"):
            fragen_moodle.umwandeln(self.con, self.r, tid)
        with db.transaktion(self.con):
            r = fragen_moodle.umwandeln(self.con, self.k, tid)
        self.assertEqual((r["teil"]["typ"], r["teil"]["id"], r["teil"]["daten"]["richtig"]), ("wahrfalsch", None, True))
        self.assertEqual(fragen.aufgabe_holen(self.con, self.k, aid)["teile"][0]["typ"], "roh")   # erst mit dem Speichern
        with db.transaktion(self.con):
            fragen.aufgabe_speichern(self.con, self.k, dict(a, teile=[r["teil"]]), aid)
        neu = fragen.aufgabe_holen(self.con, self.k, aid)["teile"]
        self.assertEqual([(t["typ"], t["text"]) for t in neu], [("wahrfalsch", "<p>Strom fließt.</p>")])
        with self.assertRaisesRegex(fragen.FragenFehler, "nicht \\(mehr\\)"):
            fragen_moodle.umwandeln(self.con, self.k, tid)
        # andere Moodle-Typen: noch nicht
        q = ET.fromstring(XML_4A.encode()).find("question[@type='ddwtos']")
        with db.transaktion(self.con):
            self.con.execute("UPDATE aufgabe_teil SET typ = 'roh', daten = ? WHERE aufgabe_id = ?",
                             (json.dumps({"moodle_typ": "ddmarker", "xml": ET.tostring(q, encoding="unicode").replace("ddwtos", "ddmarker")}), aid))
        tid = fragen.aufgabe_holen(self.con, self.k, aid)["teile"][0]["id"]
        with self.assertRaisesRegex(fragen.FragenFehler, "noch nicht umwandeln"):
            fragen_moodle.umwandeln(self.con, self.k, tid)


XML_4B = """<?xml version="1.0" encoding="UTF-8"?>
<quiz>
  <question type="category"><category><text>$course$/top/Lernfeld 07/Ablauf</text></category></question>
  <question type="ordering">
    <name><text>Inbetriebnahme</text></name>
    <questiontext format="html"><text><![CDATA[<p>Bringen Sie die Schritte in die richtige Reihenfolge.</p>]]></text></questiontext>
    <defaultgrade>3</defaultgrade>
    <layouttype>VERTICAL</layouttype><selecttype>ALL</selecttype><selectcount>0</selectcount>
    <gradingtype>RELATIVE_NEXT_EXCLUDE_LAST</gradingtype><showgrading>SHOW</showgrading><numberingstyle>none</numberingstyle>
    <correctfeedback format="html"><text>Gut.</text></correctfeedback>
    <answer fraction="3" format="html"><text><![CDATA[<p>Spannung zuschalten</p>]]></text></answer>
    <answer fraction="1" format="html"><text>Sichtprüfung</text></answer>
    <answer fraction="2" format="html"><text><![CDATA[Isolationsmessung <b>500 V</b>]]></text></answer>
    <answer fraction="4" format="html"><text>Funktionsprüfung</text></answer>
  </question>
  <question type="ordering">
    <name><text>Alt</text></name>
    <questiontext format="html"><text>Alte Zahlen</text></questiontext>
    <layouttype>0</layouttype><selecttype>0</selecttype><gradingtype>-1</gradingtype>
    <answer fraction="1" format="html"><text>eins</text></answer>
    <answer fraction="2" format="html"><text>zwei</text></answer>
  </question>
  <question type="calculatedmulti">
    <name><text>Strom</text></name>
    <questiontext format="html"><text><![CDATA[<p>Ein Widerstand mit {R} Ω liegt an {U} V. Wie groß ist der Strom?</p>]]></text></questiontext>
    <defaultgrade>2</defaultgrade>
    <synchronize>0</synchronize><single>1</single><answernumbering>abc</answernumbering><shuffleanswers>1</shuffleanswers>
    <answer fraction="100"><text>{={U}/{R}} A</text><tolerance>0.01</tolerance><tolerancetype>1</tolerancetype>
      <correctanswerformat>2</correctanswerformat><correctanswerlength>3</correctanswerlength><feedback format="html"><text>Richtig</text></feedback></answer>
    <answer fraction="0"><text>{={U}*{R}} A</text><tolerance>0.01</tolerance><tolerancetype>1</tolerancetype>
      <correctanswerformat>2</correctanswerformat><correctanswerlength>3</correctanswerlength><feedback format="html"><text></text></feedback></answer>
    <answer fraction="0"><text>{={R}/{U}} A</text><tolerance>0.01</tolerance><tolerancetype>1</tolerancetype>
      <correctanswerformat>2</correctanswerformat><correctanswerlength>3</correctanswerlength><feedback format="html"><text></text></feedback></answer>
    <dataset_definitions>
      <dataset_definition><status><text>private</text></status><name><text>U</text></name><type>calculated</type>
        <distribution><text>uniform</text></distribution><minimum><text>10</text></minimum><maximum><text>30</text></maximum>
        <decimals><text>0</text></decimals><itemcount>2</itemcount>
        <dataset_items><dataset_item><number>1</number><value>12</value></dataset_item><dataset_item><number>2</number><value>24</value></dataset_item></dataset_items>
        <number_of_items>2</number_of_items></dataset_definition>
      <dataset_definition><status><text>private</text></status><name><text>R</text></name><type>calculated</type>
        <distribution><text>uniform</text></distribution><minimum><text>100</text></minimum><maximum><text>500</text></maximum>
        <decimals><text>0</text></decimals><itemcount>2</itemcount>
        <dataset_items><dataset_item><number>1</number><value>120</value></dataset_item><dataset_item><number>2</number><value>480</value></dataset_item></dataset_items>
        <number_of_items>2</number_of_items></dataset_definition>
    </dataset_definitions>
  </question>
</quiz>"""


class Stufe4b(Basis):
    """Anordnung und berechnete Multiple Choice (0.44.0)."""
    RECHNUNG = {"variablen": [{"name": "ub", "von": 12, "bis": 24, "stellen": 0}, {"name": "p", "von": 10, "bis": 40, "stellen": 1}],
                "saetze": [{"ub": 24, "p": 24.0}, {"ub": 12, "p": 18.5}], "winkel": "grad"}

    def neu(self, teile, name="Ablauf", rechnung=None):
        if not hasattr(self, "kat4b"):
            self.kat4b = self.kategorie("Ablauf", lf=self.lf7)
        with db.transaktion(self.con):
            return fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat4b, "name": name, "teile": teile, "rechnung": rechnung})

    def mc(self, antworten, **mehr):
        d = {"zeilen": [{"name": "I_C", "formel": "p/ub", "einheit": "A"}], "stellen": 3, "stellenart": "signifikant",
             "auswahl": {"einzeln": True, "antworten": antworten}}
        d.update(mehr)
        return {"typ": "berechnet", "text": "<p>Strom bei {p} W und {ub} V?</p>", "punkte": 2, "daten": d}

    def test_anordnung_speichern(self):
        aid = self.neu([{"typ": "anordnung", "text": "<p>Reihenfolge?</p>", "punkte": 3, "daten": {
            "elemente": ["<p>Sichtprüfung</p><script>x</script>", "Messen", "Einschalten"], "bewertung": "quatsch"}}])
        t = fragen.aufgabe_holen(self.con, self.k, aid)["teile"][0]
        self.assertEqual(t["daten"], {"elemente": ["<p>Sichtprüfung</p>", "Messen", "Einschalten"], "bewertung": "ABSOLUTE_POSITION",
                                      "layout": "VERTICAL", "auswahl": "ALL", "anzahl": 0, "nummerierung": "none"})
        self.assertEqual(fragen.aufgaben(self.con, self.k, self.kat4b)[0]["typen"], ["anordnung"])
        for daten, fehler in (({"elemente": ["a"]}, "mindestens zwei"), ({"elemente": ["a", " "]}, "Element 2 ist leer"),
                              ({"elemente": ["a", "<b>a</b>"]}, "gleich")):
            with self.subTest(fehler=fehler), self.assertRaisesRegex(fragen.FragenFehler, fehler):
                self.neu([{"typ": "anordnung", "text": "x", "daten": daten}], name="Fehler")

    def test_berechnet_mc_speichern(self):
        aid = self.neu([self.mc([{"formel": "I_C", "anteil": 100}, {"formel": "(I_C)·1000", "anteil": 100}, {"formel": "1/(I_C)", "einheit": "A⁻¹"}])],
                       rechnung=self.RECHNUNG)
        t = fragen.aufgabe_holen(self.con, self.k, aid)["teile"][0]
        self.assertEqual(t["daten"]["auswahl"], {"einzeln": True, "mischen": True, "nummerierung": "abc", "antworten": [
            {"formel": "I_C", "anteil": 100.0, "einheit": "A", "feedback": ""}, {"formel": "(I_C)·1000", "anteil": 0.0, "einheit": "A", "feedback": ""},
            {"formel": "1/(I_C)", "anteil": 0.0, "einheit": "A⁻¹", "feedback": ""}]})
        self.assertNotIn("einheiten", t["daten"])
        self.assertEqual(fragen.aufgaben(self.con, self.k, self.kat4b)[0]["typen"], ["berechnet_mc"])
        for antworten, fehler in (([{"formel": "I_C", "anteil": 100}], "mindestens zwei"),
                                  ([{"formel": "I_C"}, {"formel": "p/ub"}], "richtige Antwort ankreuzen"),
                                  ([{"formel": "I_C", "anteil": 100}, {"formel": "R·2"}], "weder Variable"),
                                  ([{"formel": "I_C", "anteil": 100}, {"formel": "p/ub"}], "Wertesatz 1: Antwort 1 und 2 ergeben beide 1 A"),
                                  ([{"formel": "I_C", "anteil": 100}, {"formel": "1/(ub-24)"}], "Wertesatz 1, Antwort 2: Division durch 0")):
            with self.subTest(fehler=fehler), self.assertRaisesRegex(fragen.FragenFehler, fehler):
                self.neu([self.mc(antworten)], name="Fehler", rechnung=self.RECHNUNG)
        # Vorschau im Editor: Werte der Antworten und gleiche Werte je Satz
        v = formel.vorschau(self.RECHNUNG, [{"zeilen": [{"name": "I_C", "formel": "p/ub"}], "stellen": 3,
                                             "auswahl": [{"formel": "I_C", "einheit": "A"}, {"formel": "I_C·1000", "einheit": "A"},
                                                         {"formel": "p/ub", "einheit": "A"}, {"formel": "R"}]}], 1)
        t = v["teile"][0]
        self.assertEqual([x["text"] for x in t["auswahl"]], ["1,54", "1540", "1,54", ""])
        self.assertIn("weder Variable", t["auswahl"][3]["fehler"])
        self.assertEqual(t["auswahl_gleich"], [1, 2])

    def test_moodle_hin_und_zurueck(self):
        with db.transaktion(self.con):
            r = fragen_moodle.einlesen(self.con, self.k, XML_4B, self.bs)
        self.assertEqual(r["aufgaben"], 3)
        kat = {k["name"]: k["id"] for lf in fragen.sammlung(self.con, self.bs) for k in lf["kategorien"]}["Ablauf"]
        liste = {x["name"]: x for x in fragen.aufgaben(self.con, self.k, kat)}
        self.assertEqual({n: x["typen"] for n, x in liste.items()}, {"Inbetriebnahme": ["anordnung"], "Alt": ["anordnung"], "Strom": ["berechnet_mc"]})
        an = fragen.aufgabe_holen(self.con, self.k, liste["Inbetriebnahme"]["id"])["teile"][0]
        self.assertEqual(an["daten"]["elemente"], ["Sichtprüfung", "Isolationsmessung <b>500 V</b>", "<p>Spannung zuschalten</p>", "Funktionsprüfung"])
        self.assertEqual((an["daten"]["bewertung"], an["daten"]["rm_richtig"], an["punkte"]), ("RELATIVE_NEXT_EXCLUDE_LAST", "Gut.", 3))
        alt = fragen.aufgabe_holen(self.con, self.k, liste["Alt"]["id"])["teile"][0]
        self.assertEqual(alt["daten"]["bewertung"], "ALL_OR_NOTHING")
        st = fragen.aufgabe_holen(self.con, self.k, liste["Strom"]["id"])
        self.assertEqual(st["rechnung"]["saetze"], [{"U": 12, "R": 120}, {"U": 24, "R": 480}])
        d = st["teile"][0]["daten"]
        self.assertEqual(d["zeilen"], [{"name": "Ergebnis", "formel": "U/R", "einheit": "A"}])
        self.assertEqual([(x["formel"], x["anteil"], x["einheit"]) for x in d["auswahl"]["antworten"]],
                         [("Ergebnis", 100.0, "A"), ("U·R", 0.0, "A"), ("R/U", 0.0, "A")])
        self.assertEqual((d["stellen"], d["stellenart"]), (3, "signifikant"))
        # Ausgeben und wieder einlesen
        aus = fragen_moodle.exportieren(self.con, fragen_moodle.kategorie_aufgaben(self.con, kat))
        q = ET.fromstring(aus.encode())
        o = q.find("question[@type='ordering']")
        self.assertEqual([(x.get("fraction"), x.findtext("text")) for x in o.findall("answer")][:2],
                         [("1.0000000", "Sichtprüfung"), ("2.0000000", "Isolationsmessung <b>500 V</b>")])
        self.assertEqual((o.findtext("gradingtype"), o.findtext("correctfeedback/text")), ("RELATIVE_NEXT_EXCLUDE_LAST", "Gut."))
        c = q.find("question[@type='calculatedmulti']")
        self.assertEqual([x.findtext("text") for x in c.findall("answer")], ["{=({U}/{R})} A", "{={U}*{R}} A", "{={R}/{U}} A"])
        self.assertEqual((c.findtext("single"), len(c.findall("dataset_definitions/dataset_definition"))), ("1", 2))
        v = fragen_moodle.pruefen(self.con, aus, self.bs)
        self.assertEqual((v["fragen"], v["doppelt"]), (3, 3))
        with db.transaktion(self.con):
            fragen_moodle.einlesen(self.con, self.k, aus.replace("Lernfeld 07/Ablauf", "Lernfeld 07/Zurueck"), self.bs)
        kat2 = {k["name"]: k["id"] for lf in fragen.sammlung(self.con, self.bs) for k in lf["kategorien"]}["Zurueck"]
        zurueck = {x["name"]: x["typen"] for x in fragen.aufgaben(self.con, self.k, kat2)}
        self.assertEqual(zurueck, {"Inbetriebnahme": ["anordnung"], "Alt": ["anordnung"], "Strom": ["berechnet_mc"]})

    def test_mehrere_mc_in_einer_aufgabe(self):
        aid = self.neu([self.mc([{"formel": "I_C", "anteil": 100}, {"formel": "I_C·10"}]),
                        dict(self.mc([{"formel": "I_B", "anteil": 100}, {"formel": "I_C"}]),
                             daten={"zeilen": [{"name": "I_B", "formel": "I_C/150", "einheit": "A"}], "stellen": 2,
                                    "auswahl": {"antworten": [{"formel": "I_B", "anteil": 100}, {"formel": "I_C"}]}})], rechnung=self.RECHNUNG)
        q = ET.fromstring(fragen_moodle.exportieren(self.con, [aid]).encode())
        texte = [x.findtext("text") for x in q.findall("question[@type='calculatedmulti']/answer")]
        self.assertRegex(" ".join(texte[2:]), r"^\{=\(\(\{p_lk\w+\}/\{ub_lk\w+\}\)/150\)\} A \{=\(\{p_lk\w+\}/\{ub_lk\w+\}\)\} A$")

    def test_umwandeln_ordering(self):
        q = ET.fromstring(XML_4B.encode()).find("question[@type='ordering']")
        aid = self.neu([{"typ": "anordnung", "text": "x", "daten": {"elemente": ["a", "b"]}}], name="Roh")
        with db.transaktion(self.con):
            self.con.execute("UPDATE aufgabe_teil SET typ = 'roh', daten = ? WHERE aufgabe_id = ?",
                             (json.dumps({"moodle_typ": "ordering", "xml": ET.tostring(q, encoding="unicode")}), aid))
        tid = fragen.aufgabe_holen(self.con, self.k, aid)["teile"][0]["id"]
        with db.transaktion(self.con):
            r = fragen_moodle.umwandeln(self.con, self.k, tid)
        self.assertEqual((r["teil"]["typ"], r["teil"]["daten"]["elemente"][0]), ("anordnung", "Sichtprüfung"))


XML_4C = """<?xml version="1.0" encoding="UTF-8"?>
<quiz>
  <question type="category"><category><text>$course$/top/Standard/Lernfeld 07/Stromlaufplan</text></category></question>
  <question type="ddimageortext">
    <name><text>Hauptstromkreis</text></name>
    <questiontext format="html"><text><![CDATA[<p>Beschriften Sie die Betriebsmittel.</p>]]></text></questiontext>
    <generalfeedback format="html"><text></text></generalfeedback>
    <defaultgrade>4.0000000</defaultgrade><penalty>0.3333333</penalty><hidden>0</hidden>
    <shuffleanswers/>
    <correctfeedback format="html"><text>Gut.</text></correctfeedback>
    <file name="plan.png" path="/" encoding="base64">{hinten}</file>
    <drag><no>1</no><text>Sicherung</text><draggroup>1</draggroup></drag>
    <drag><no>2</no><text>Schütz</text><draggroup>1</draggroup></drag>
    <drag><no>3</no><text>Motor</text><draggroup>1</draggroup><infinite/></drag>
    <drag><no>4</no><text>Erde</text><draggroup>2</draggroup><file name="erde.png" path="/" encoding="base64">{klein}</file></drag>
    <drag><no>5</no><text>Taster</text><draggroup>1</draggroup></drag>
    <drop><text></text><no>1</no><choice>2</choice><xleft>100</xleft><ytop>50</ytop></drop>
    <drop><text></text><no>2</no><choice>1</choice><xleft>20</xleft><ytop>10</ytop></drop>
    <drop><text></text><no>3</no><choice>3</choice><xleft>150</xleft><ytop>80</ytop></drop>
    <drop><text></text><no>4</no><choice>3</choice><xleft>50</xleft><ytop>80</ytop></drop>
    <drop><text></text><no>5</no><choice>4</choice><xleft>0</xleft><ytop>90</ytop></drop>
  </question>
</quiz>""".replace("{hinten}", base64.b64encode(png(200, 100)).decode()).replace("{klein}", base64.b64encode(png(10, 8)).decode())


class Stufe4c(Basis):
    """Bild beschriften (Drag and Drop auf Bild, 0.45.0)."""

    def bilder(self):
        with db.transaktion(self.con):
            return (fragen.bild_speichern(self.con, self.k["id"], base64.b64encode(png(200, 100)).decode(), "plan.png"),
                    fragen.bild_speichern(self.con, self.k["id"], base64.b64encode(png(10, 8)).decode(), "erde.png"))

    def neu(self, daten, name="Plan"):
        if not hasattr(self, "kat4c"):
            self.kat4c = self.kategorie("Stromlaufplan", lf=self.lf7)
        with db.transaktion(self.con):
            return fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat4c, "name": name, "teile": [
                {"typ": "bildziel", "text": "<p>Beschriften Sie.</p>", "punkte": 3, "daten": daten}]})

    def test_speichern_und_kopieren(self):
        hinten, klein = self.bilder()
        aid = self.neu({"bild": hinten, "mischen": False, "elemente": [
            {"text": "Sicherung"}, {"text": "<b>Motor</b>", "unbegrenzt": True}, {"text": "", "bild": klein, "gruppe": 2}, {"text": "Taster"}],
            "ziele": [{"element": 0, "x": 0.1, "y": 0.2}, {"element": 1, "x": "0,5", "y": 0.5}, {"element": 1, "x": 0.7, "y": 0.5},
                      {"element": 2, "x": 0, "y": 1}]})
        a = fragen.aufgabe_holen(self.con, self.k, aid)
        d = a["teile"][0]["daten"]
        self.assertEqual(d["bild"], hinten)
        self.assertEqual(d["elemente"][1], {"text": "Motor", "bild": None, "gruppe": 1, "unbegrenzt": True})
        self.assertEqual((d["elemente"][2]["bild"], d["elemente"][2]["gruppe"]), (klein, 2))
        self.assertEqual(d["ziele"][1], {"element": 1, "x": 0.5, "y": 0.5})
        self.assertFalse(d["mischen"])
        self.assertEqual(fragen.aufgaben(self.con, self.k, self.kat4c)[0]["typen"], ["bildziel"])
        # Bilder gehoeren zur Aufgabe und kommen beim Kopieren als eigene Bilder mit
        self.assertEqual({r[0] for r in self.con.execute("SELECT aufgabe_id FROM aufgabe_bild WHERE id IN (?, ?)", (hinten, klein))}, {aid})
        with db.transaktion(self.con):
            kopie = fragen.aufgabe_kopieren(self.con, self.k, aid)
        dk = fragen.aufgabe_holen(self.con, self.k, kopie)["teile"][0]["daten"]
        self.assertNotIn(dk["bild"], (hinten, klein))
        self.assertEqual(self.con.execute("SELECT aufgabe_id FROM aufgabe_bild WHERE id = ?", (dk["elemente"][2]["bild"],)).fetchone()[0], kopie)
        for daten, fehler in (({"elemente": [{"text": "a"}], "ziele": [{"element": 0, "x": 0, "y": 0}]}, "Hintergrundbild"),
                              ({"bild": hinten, "elemente": [], "ziele": []}, "mindestens ein Ziehelement"),
                              ({"bild": hinten, "elemente": [{"text": "a"}], "ziele": []}, "mindestens ein Zielfeld"),
                              ({"bild": hinten, "elemente": [{"text": " "}], "ziele": [{"element": 0, "x": 0, "y": 0}]}, "Element 1 ist leer"),
                              ({"bild": hinten, "elemente": [{"text": "a"}], "ziele": [{"element": 3, "x": 0, "y": 0}]}, "zu keinem Element"),
                              ({"bild": hinten, "elemente": [{"text": "a"}], "ziele": [{"element": 0, "x": 2, "y": 0}]}, "außerhalb"),
                              ({"bild": hinten, "elemente": [{"text": "a"}], "ziele": [{"element": 0, "x": 0, "y": 0}] * 2}, "beliebig oft"),
                              ({"bild": 99999, "elemente": [{"text": "a"}], "ziele": [{"element": 0, "x": 0, "y": 0}]}, "gibt es nicht")):
            with self.subTest(fehler=fehler), self.assertRaisesRegex(fragen.FragenFehler, fehler):
                self.neu(daten, name="Fehler")

    def test_moodle_hin_und_zurueck(self):
        with db.transaktion(self.con):
            r = fragen_moodle.einlesen(self.con, self.k, XML_4C, self.bs)
        self.assertEqual(r["aufgaben"], 1)
        kat = {k["name"]: k["id"] for lf in fragen.sammlung(self.con, self.bs) for k in lf["kategorien"]}["Stromlaufplan"]
        a = fragen.aufgaben(self.con, self.k, kat)[0]
        self.assertEqual(a["typen"], ["bildziel"])
        t = fragen.aufgabe_holen(self.con, self.k, a["id"])["teile"][0]
        d = t["daten"]
        self.assertEqual([e["text"] for e in d["elemente"]], ["Sicherung", "Schütz", "Motor", "Erde", "Taster"])
        self.assertEqual([e["unbegrenzt"] for e in d["elemente"]], [False, False, True, False, False])
        self.assertIsNotNone(d["elemente"][3]["bild"])
        self.assertEqual(d["ziele"][:2], [{"element": 1, "x": 0.5, "y": 0.5}, {"element": 0, "x": 0.1, "y": 0.1}])
        self.assertEqual((d["mischen"], d["rm_richtig"], t["punkte"]), (True, "Gut.", 4))
        aus = fragen_moodle.exportieren(self.con, fragen_moodle.kategorie_aufgaben(self.con, kat))
        q = ET.fromstring(aus.encode()).find("question[@type='ddimageortext']")
        self.assertIsNotNone(q.find("shuffleanswers"))
        self.assertEqual([(x.findtext("no"), x.findtext("text"), x.find("infinite") is not None, x.find("file") is not None) for x in q.findall("drag")][2:4],
                         [("3", "Motor", True, False), ("4", "Erde", False, True)])
        self.assertEqual([(x.findtext("choice"), x.findtext("xleft"), x.findtext("ytop")) for x in q.findall("drop")][:2],
                         [("2", "100", "50"), ("1", "20", "10")])
        self.assertTrue(q.find("file").text)
        with db.transaktion(self.con):
            fragen_moodle.einlesen(self.con, self.k, aus.replace("Lernfeld 07/Stromlaufplan", "Lernfeld 07/Zurueck"), self.bs)
        kat2 = {k["name"]: k["id"] for lf in fragen.sammlung(self.con, self.bs) for k in lf["kategorien"]}["Zurueck"]
        t2 = fragen.aufgabe_holen(self.con, self.k, fragen.aufgaben(self.con, self.k, kat2)[0]["id"])["teile"][0]
        self.assertEqual(t2["daten"]["ziele"], d["ziele"])

    def test_umwandeln(self):
        hinten, _ = self.bilder()
        aid = self.neu({"bild": hinten, "elemente": [{"text": "a"}], "ziele": [{"element": 0, "x": 0, "y": 0}]}, name="Roh")
        q = ET.fromstring(XML_4C.encode()).find("question[@type='ddimageortext']")
        with db.transaktion(self.con):
            self.con.execute("UPDATE aufgabe_teil SET typ = 'roh', daten = ? WHERE aufgabe_id = ?",
                             (json.dumps({"moodle_typ": "ddimageortext", "xml": ET.tostring(q, encoding="unicode")}), aid))
        tid = fragen.aufgabe_holen(self.con, self.k, aid)["teile"][0]["id"]
        with db.transaktion(self.con):
            r = fragen_moodle.umwandeln(self.con, self.k, tid)
        self.assertEqual((r["teil"]["typ"], len(r["teil"]["daten"]["ziele"])), ("bildziel", 5))
        with db.transaktion(self.con):         # gespeichert wird erst mit der Aufgabe; dann gehoert das Bild zu ihr
            fragen.aufgabe_speichern(self.con, self.k, {"kategorie_id": self.kat4c, "name": "Roh", "teile": [r["teil"]]}, aid)
        d = fragen.aufgabe_holen(self.con, self.k, aid)["teile"][0]["daten"]
        self.assertEqual(self.con.execute("SELECT aufgabe_id FROM aufgabe_bild WHERE id = ?", (d["bild"],)).fetchone()[0], aid)
