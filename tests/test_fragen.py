"""Fragensammlung (0.34.0): Bereinigen, Aufgaben mit Teilaufgaben und Bildern, Rechte, Moodle-XML einlesen und ausgeben.
Die Beispieldatei ist ausgedacht (keine echten Fragen)."""
import base64
import json
import shutil
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib

from app import db, fragen, fragen_moodle, grunddaten, konten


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
        self.assertEqual([a["typen"] for a in rechnen], [["berechnet"], ["roh"]])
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


if __name__ == "__main__":
    unittest.main()
