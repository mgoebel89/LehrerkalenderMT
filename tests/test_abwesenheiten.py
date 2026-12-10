"""Tests fuer 0.31.0: Abwesenheiten aus dem WebUntis-Bericht (app/abwesenheiten.py).
Aufruf im Repo-Ordner:  python -m unittest discover -s tests
"""
import datetime
import unittest

from app import abwesenheiten, db, schuelerliste
from test_kollegium import MitKollegin

KOPF = ("Langname\tVorname\tID\tKlasse\tBeginndatum\tBeginnzeit\tEnddatum\tEndzeit\tUnterbrechungen\tAbwesenheitsgrund\t"
        "Text/Grund\tEntschuldigungsnummer\tStatus\tEntschuldigungstext\tgemeldet von Schüler*in")
HEUTE = datetime.date(2026, 12, 4)
DATEI = "AbsenceList_20261204_0905.csv"


def zeile(nach, vor, von, vz, bis, bz, grund, status, text="", klasse="BSMT 24", etext=""):
    return "\t".join([nach, vor, "1234", klasse, von, vz, bis, bz, "", grund, text, "35", status, etext, "false"])


BERICHT = "\r\n".join([
    KOPF,
    zeile("Wirth", "Björn", "18.11.2026", "07:45", "18.11.2026", "20:45", "K", "entsch."),
    zeile("Wirth", "Björn", "23.11.2026", "07:45", "23.11.2026", "07:59", "V", "entsch."),
    zeile("Albers", "Ahmet", "20.11.2026", "08:30", "20.11.2026", "09:15", "P", "nicht entsch."),
    zeile("Albers", "Ahmet", "25.11.2026", "07:45", "30.11.2026", "20:45", "K", "offen", text="Attest folgt"),
    zeile("Neu", "Xaver", "16.11.2026", "07:45", "16.11.2026", "20:45", "K", "entsch."),
    zeile("Clausen", "Clara", "02.12.2026", "07:45", "02.12.2026", "20:45", "Prüfung", "entsch."),
    zeile("Fremd", "Fritz", "18.11.2026", "07:45", "18.11.2026", "20:45", "K", "entsch.", klasse="FT 1"),
]) + "\r\n"


class MitSchuelern(MitKollegin):
    def setUp(self):
        super().setUp()
        with db.transaktion(self.con):
            for nach, vor in (("Wirth", "Björn"), ("Albers", "Ahmet"), ("Clausen", "Clara")):
                schuelerliste.speichern(self.con, self.lid, {"klasse_id": self.k24, "nachname": nach, "vorname": vor})

    def einlesen(self, lid=None, text=BERICHT, von="2026-11-16", bis="2026-12-04", klasse="BSMT 24"):
        with db.transaktion(self.con):
            return abwesenheiten.einlesen(self.con, lid or self.lid, self.k24, text, von, bis, klasse_in_datei=klasse, dateiname=DATEI)


class Abwesenheiten(MitSchuelern):
    def test_lesen(self):
        e = abwesenheiten.lesen(BERICHT)
        self.assertEqual(len(e), 7)
        self.assertEqual((e[0]["nachname"], e[0]["von_datum"], e[0]["von_zeit"], e[0]["status"]),
                         ("Wirth", datetime.date(2026, 11, 18), "07:45", "entschuldigt"))
        self.assertEqual([x["status"] for x in e[2:4]], ["nicht_entschuldigt", "offen"])
        with self.assertRaises(abwesenheiten.AbwesenheitFehler):   # Schuelerliste statt Bericht
            abwesenheiten.lesen("longName\tforeName\tklasse.name\nA\tB\tBSMT 24a\n")
        self.assertEqual(abwesenheiten.exportdatum(DATEI), HEUTE)

    def test_pruefen_mit_rueckfrage_zur_klasse(self):
        p = abwesenheiten.pruefen(self.con, self.lid, self.k24, BERICHT, DATEI, heute=HEUTE)
        self.assertEqual((p["klasse"], p["passend"], p["vorschlag"]), ("BSMT 24a", None, "BSMT 24"))
        self.assertEqual(p["klassen"], ["BSMT 24", "FT 1"])
        self.assertEqual((p["von"], p["bis"], p["eintraege"]), ("2026-11-16", "2026-12-04", 6))
        with self.assertRaises(abwesenheiten.AbwesenheitFehler):   # ohne Bestaetigung nichts einlesen
            self.einlesen(klasse=None)

    def test_uebersicht(self):
        r = self.einlesen()
        self.assertEqual((r["eintraege"], r["ersetzt"], r["ohne_schueler"]), (6, 0, ["Neu, Xaver"]))
        u = abwesenheiten.uebersicht(self.con, self.lid, self.k24, heute=HEUTE)
        # Mo und Fr (gob), Mi (rei); Brueckentag 27.11. frei
        self.assertEqual([t["datum"][5:] for t in u["tage"]],
                         ["11-16", "11-18", "11-20", "11-23", "11-25", "11-30", "12-02", "12-04"])
        s = {x["name"]: x for x in u["schueler"]}
        self.assertEqual([x["name"] for x in u["schueler"]], ["Albers, Ahmet", "Clausen, Clara", "Wirth, Björn", "Neu, Xaver"])
        w = s["Wirth, Björn"]["zellen"]
        self.assertEqual((w["2026-11-18"]["kuerzel"], w["2026-11-18"]["farbe"]), ("K", "gruen"))
        self.assertEqual((w["2026-11-23"]["kuerzel"], w["2026-11-23"]["minuten"], w["2026-11-23"]["farbe"]), ("V", "14", "gelb"))
        self.assertEqual(w["2026-11-18"]["minuten"], "")
        a = s["Albers, Ahmet"]["zellen"]
        # nur ein Teil des Tages (08:30-09:15): Fehlzeit in Minuten unter dem Kuerzel statt "½"
        self.assertEqual((a["2026-11-20"]["kuerzel"], a["2026-11-20"]["minuten"], a["2026-11-20"]["farbe"]), ("P", "45", "rot"))
        for zeiten, erwartet in ((["07:45", "13:00"], ("B", 180)), (None, ("B½", None))):   # ohne Unterrichtsende bleibt "½"
            e = abwesenheiten.lesen(KOPF + "\n" + zeile("A", "B", "23.11.2026", "10:00", "23.11.2026", "20:45", "B", "entsch."))[0]
            e = dict(e, von_datum=e["von_datum"].isoformat(), bis_datum=e["bis_datum"].isoformat())
            z = abwesenheiten._teil_zelle(e, "2026-11-23", zeiten)
            self.assertEqual((z["kuerzel"], z["minuten"]), erwartet)
        self.assertEqual(sorted(i for i in a if a[i]["kuerzel"] == "|"), ["2026-11-25", "2026-11-30"])
        self.assertTrue(a["2026-11-25"]["kommentar"])
        self.assertEqual(a["2026-11-25"]["eintraege"][0]["text"], "Attest folgt")
        self.assertEqual(s["Albers, Ahmet"]["summe"], {"fehltage": 3, "unentschuldigt": 1, "offen": 2, "verspaetungen": 0, "minuten": 0})
        self.assertEqual(s["Wirth, Björn"]["summe"]["verspaetungen"], 1)
        for status, farbe in (("entsch.", "gelb"), ("nicht entsch.", "rot"), ("offen", "offen")):   # Verspaetung nach Status
            e = abwesenheiten.lesen(KOPF + "\n" + zeile("A", "B", "23.11.2026", "07:45", "23.11.2026", "07:55", "V", status))[0]
            e = dict(e, von_datum=e["von_datum"].isoformat(), bis_datum=e["bis_datum"].isoformat())
            self.assertEqual(abwesenheiten._teil_zelle(e, "2026-11-23", ["07:45", "09:15"])["farbe"], farbe)
        # offene Fehlzeit nur fuer einen Teil des Tages: Minuten unter dem Strich (in der Unterrichtszeit)
        for von, bis, zeiten, minuten in (("08:30", "10:00", ["07:45", "13:00"], 90), ("07:45", "20:45", ["07:45", "13:00"], None),
                                          ("10:00", "20:45", ["07:45", "13:00"], 180), ("07:45", "11:00", None, 195),
                                          ("10:00", "20:45", None, None)):   # frueher gegangen, Unterrichtsende unbekannt
            e = abwesenheiten.lesen(KOPF + "\n" + zeile("A", "B", "23.11.2026", von, "23.11.2026", bis, "K", "offen"))[0]
            e = dict(e, von_datum=e["von_datum"].isoformat(), bis_datum=e["bis_datum"].isoformat())
            z = abwesenheiten._teil_zelle(e, "2026-11-23", zeiten)
            self.assertEqual((z["kuerzel"], z["minuten"]), ("|", minuten))
        c = s["Clausen, Clara"]["zellen"]
        self.assertEqual(list(c), ["2026-12-02"])
        self.assertEqual((c["2026-12-02"]["kuerzel"], c["2026-12-02"]["eintraege"][0]["grund"]), ("Pr", "Prüfung"))
        self.assertTrue(s["Neu, Xaver"]["fremd"])
        self.assertTrue(all(t["abgedeckt"] for t in u["tage"]))

    def test_neuer_bericht_ersetzt_den_zeitraum(self):
        self.einlesen()
        neu = "\r\n".join([KOPF, zeile("Wirth", "Björn", "18.11.2026", "07:45", "18.11.2026", "20:45", "K", "entsch.")])
        r = self.einlesen(text=neu, von="2026-11-18", bis="2026-11-23")
        self.assertEqual((r["eintraege"], r["ersetzt"]), (1, 3))   # 18. (K), 20. (P), 23. (V) ersetzt
        u = abwesenheiten.uebersicht(self.con, self.lid, self.k24, heute=HEUTE)
        s = {x["name"]: x for x in u["schueler"]}
        self.assertNotIn("2026-11-23", s["Wirth, Björn"]["zellen"])
        self.assertIn("2026-11-25", s["Albers, Ahmet"]["zellen"])       # ausserhalb des Zeitraums bleibt
        self.assertEqual(len(u["importe"]), 2)

    def test_kuerzel(self):
        self.assertEqual([abwesenheiten.kurz(g) for g in ("K", "BS", "Prüfung", "", " krank ")], ["K", "BS", "Pr", "A", "kr"])

    def test_pdf(self):
        self.einlesen()
        inhalt, name = abwesenheiten.bericht_pdf(self.con, self.lid, self.k24, "2026-11-16", "2026-12-04", lehrkraft="Matthias Göbel")
        self.assertTrue(inhalt.startswith(b"%PDF"))
        self.assertIn(b"Attest folgt", inhalt)
        self.assertEqual(name, "Abwesenheiten BSMT 24a 2026-11-16 bis 2026-12-04.pdf")

    def test_zugriff(self):
        # Kollege rei hat die Klasse im Stundenplan: darf sehen und einlesen; eine fremde Lehrkraft nicht
        self.einlesen(lid=self.rid)
        self.assertTrue(abwesenheiten.uebersicht(self.con, self.rid, self.k24, heute=HEUTE)["schueler"])
        with self.assertRaises(schuelerliste.SchuelerFehler):
            abwesenheiten.uebersicht(self.con, self.rid, self.k25, heute=HEUTE)
        with db.transaktion(self.con):
            self.assertEqual(abwesenheiten.loeschen(self.con, self.lid, self.k24), 6)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM abwesenheit_import").fetchone()[0], 0)


UNTERRICHT = """Unterricht der Klasse BSMT 24
16.11.2026 - 11.12.2026
FachKlasse Std. TermineU-Nr Lehrkraft
10100 BBU_M
BSMT 24 4 Di. 17.11.2026 09:45 - 10:30
Di. 17.11.2026 10:30 - 11:15
Do. 19.11.2026 08:00 - 08:45
Do. 19.11.2026 13:30 - 15:00
Di. 01.12.2026 09:45 - 10:30
WebUntis Seite 1 von 1
"""


class Schultage(MitSchuelern):
    def test_lesen(self):
        u = abwesenheiten.unterricht_lesen(UNTERRICHT)
        self.assertEqual((u["klasse"], u["von"], u["bis"], u["stunden"]), ("BSMT 24", "2026-11-16", "2026-12-11", 5))
        self.assertEqual(u["tage"], {"2026-11-17": ["09:45", "11:15"], "2026-11-19": ["08:00", "15:00"], "2026-12-01": ["09:45", "10:30"]})
        with self.assertRaises(abwesenheiten.AbwesenheitFehler):
            abwesenheiten.unterricht_lesen("Unterricht der Klasse BSMT 24\nkeine Termine")

    def test_ersetzen_die_stundenplaene(self):
        p = abwesenheiten.schultage_pruefen(self.con, self.lid, self.k24, UNTERRICHT)
        self.assertEqual((p["klasse_datei"], p["passend"], p["tage"], p["wochentage"]), ("BSMT 24", False, 3, {"Di": 2, "Do": 1}))
        with self.assertRaises(abwesenheiten.AbwesenheitFehler):   # andere Klasse in der Datei: nur nach Bestaetigung
            abwesenheiten.schultage_einlesen(self.con, self.lid, self.k24, UNTERRICHT)
        with db.transaktion(self.con):
            abwesenheiten.schultage_einlesen(self.con, self.lid, self.k24, UNTERRICHT, "Lesson.pdf", bestaetigt=True)
        self.einlesen()
        u = abwesenheiten.uebersicht(self.con, self.lid, self.k24, heute=HEUTE)
        # im Zeitraum des Berichts nur dessen Tage; dazu Tage mit Abwesenheiten (Mo-Fr, nicht frei)
        self.assertEqual([t["datum"][5:] for t in u["tage"]],
                         ["11-16", "11-17", "11-18", "11-19", "11-20", "11-23", "11-25", "11-30", "12-01", "12-02"])
        self.assertEqual(u["schultage"]["tage"], 3)
        self.assertEqual([t["datum"][5:] for t in u["tage"] if not t["extra"]], ["11-17", "11-19", "12-01"])
        # vor dem Zeitraum des Berichts gelten weiter die Stundenplaene (Mo, Mi, Fr)
        vorher = abwesenheiten.uebersicht(self.con, self.lid, self.k24, "2026-11-09", "2026-11-13", heute=HEUTE)
        self.assertEqual([t["datum"][5:] for t in vorher["tage"]], ["11-09", "11-11", "11-13"])
        with db.transaktion(self.con):
            abwesenheiten.schultage_loeschen(self.con, self.lid, self.k24)
        self.assertIsNone(abwesenheiten.uebersicht(self.con, self.lid, self.k24, heute=HEUTE)["schultage"])

    def test_fehlminuten_bis_zum_unterrichtsende_aus_dem_bericht(self):
        """Frueher gegangen: WebUntis traegt "bis 20:45" ein, gezaehlt wird nur bis zum Ende der letzten Stunde laut Bericht."""
        with db.transaktion(self.con):
            abwesenheiten.schultage_einlesen(self.con, self.lid, self.k24, UNTERRICHT, "Lesson.pdf", bestaetigt=True)
        text = "\r\n".join([KOPF,
                             zeile("Wirth", "Björn", "19.11.2026", "10:00", "19.11.2026", "20:45", "K", "offen"),    # Unterricht 08:00-15:00
                             zeile("Albers", "Ahmet", "17.11.2026", "07:45", "17.11.2026", "10:15", "K", "offen"),   # Unterricht ab 09:45
                             zeile("Clausen", "Clara", "01.12.2026", "07:45", "01.12.2026", "20:45", "K", "offen")]) + "\r\n"
        self.einlesen(text=text)
        s = {x["name"]: x["zellen"] for x in abwesenheiten.uebersicht(self.con, self.lid, self.k24, heute=HEUTE)["schueler"]}
        self.assertEqual((s["Wirth, Björn"]["2026-11-19"]["kuerzel"], s["Wirth, Björn"]["2026-11-19"]["minuten"]), ("|", "300"))
        self.assertEqual(s["Albers, Ahmet"]["2026-11-17"]["minuten"], "30")
        self.assertEqual(s["Clausen, Clara"]["2026-12-01"]["minuten"], "")   # ganzer Tag: nur der Strich

    def test_pdf_datei(self):
        try:
            from reportlab.pdfgen import canvas
        except ImportError:
            self.skipTest("reportlab fehlt")
        import base64
        import io
        puffer = io.BytesIO()
        c = canvas.Canvas(puffer)
        for i, z in enumerate(UNTERRICHT.splitlines()):
            c.drawString(40, 800 - i * 14, z)
        c.save()
        datei = "data:application/pdf;base64," + base64.b64encode(puffer.getvalue()).decode()
        p = abwesenheiten.schultage_pruefen(self.con, self.lid, self.k24, datei)
        self.assertEqual((p["tage"], p["stunden"], p["von"]), (3, 5, "2026-11-16"))


if __name__ == "__main__":
    unittest.main()
