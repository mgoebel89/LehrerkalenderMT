"""Formel-Editor fuer berechnete Fragen (0.35.0): Schreibweise wie am Taschenrechner, Rechnen, Moodle hin und zurueck."""
import math
import unittest

from app import formel


def rechne(text, winkel=formel.GRAD, **werte):
    return formel.auswerten(formel.lesen(text), werte, winkel)


class Lesen(unittest.TestCase):
    def test_rangfolge_wie_am_taschenrechner(self):
        faelle = {"1 + 2·3": 7, "-2²": -4, "(-2)²": 4, "2^3^2": 512, "2^-1": 0.5, "2π": 2 * math.pi, "3(1+1)": 6,
                  "10/4": 2.5, "10÷4·2": 5, "1,5E-3·1000": 1.5, "1.5": 1.5, "√(16)+√9": 7, "√4²": 4, "2³": 8,
                  "log(1000)": 3, "log(2; 8)": 3, "ln(exp(2))": 2, "abs(-3)": 3, "1,5×10^3": 1500, "[1+1]·2": 4}
        for text, soll in faelle.items():
            with self.subTest(text=text):
                self.assertAlmostEqual(rechne(text), soll)

    def test_variablen_und_zeilen(self):
        self.assertAlmostEqual(rechne("ur/(2^n − 1)/0,1", ur=5.1, n=8), 0.2)
        self.assertAlmostEqual(rechne("{ur}·2", ur=3), 6)   # Moodle-Schreibweise mit Klammern geht auch
        self.assertEqual(formel.namen(formel.lesen("U_LSB/R + 2U_LSB")), ["U_LSB", "R"])

    def test_winkel(self):
        self.assertAlmostEqual(rechne("sin(30)"), 0.5)
        self.assertAlmostEqual(rechne("sin⁻¹(0,5)"), 30)
        self.assertAlmostEqual(rechne("asin(0,5)"), 30)
        self.assertAlmostEqual(rechne("sin(π/6)", formel.BOGEN), 0.5)
        self.assertAlmostEqual(rechne("tan⁻¹(1)", formel.BOGEN), math.pi / 4)

    def test_fehler(self):
        for text, teil in (("2/(3", "Klammer"), ("2)", "Klammer"), ("sin 30", "Klammer"), ("a+", "endet"), ("2 # 3", "Zeichen"),
                           ("0,", "Komma"), ("", "leer"), ("log(1;2;3)", "log")):
            with self.subTest(text=text), self.assertRaisesRegex(formel.FormelFehler, teil):
                rechne(text, a=1)
        for text, teil in (("1/0", "Division durch 0"), ("√(-1)", "negativ"), ("ln(0)", "positive"), ("tan(90)", "nicht definiert"),
                           ("sin⁻¹(2)", "zwischen"), ("(-8)^(1/3)", "Bruch"), ("x", "nicht bekannt"), ("foo(2)", "nicht bekannt"), ("10^400", "groß")):
            with self.subTest(text=text), self.assertRaisesRegex(formel.FormelFehler, teil):
                rechne(text)


class Ausgeben(unittest.TestCase):
    def test_moodle(self):
        faelle = {"ur/(2^n − 1)/0,1": "{ur}/(pow(2,{n})-1)/0.1", "2π·r": "2*pi()*{r}", "sin(a)": "sin(deg2rad({a}))",
                  "sin⁻¹(a)": "rad2deg(asin({a}))", "ln(a) + log(a)": "log({a})+log10({a})", "log(2; a)": "log({a},2)",
                  "a − −b": "{a}-(-{b})", "-(a+b)": "-({a}+{b})", "1,5E-3·a": "0.0015*{a}", "√(a²)": "sqrt(pow({a},2))"}
        for text, soll in faelle.items():
            with self.subTest(text=text):
                self.assertEqual(formel.moodle(formel.lesen(text)), soll)
        self.assertEqual(formel.moodle(formel.lesen("sin(a)"), winkel=formel.BOGEN), "sin({a})")

    def test_zeilen_werden_eingesetzt(self):
        zeilen = {"U_LSB": formel.lesen("ur/(2^n-1)")}
        self.assertEqual(formel.moodle(formel.lesen("U_LSB/0,1"), zeilen), "({ur}/(pow(2,{n})-1))/0.1")
        self.assertEqual(formel.moodle(formel.lesen("a·b"), umbenennen={"a": "a_lk12345"}), "{a_lk12345}*{b}")

    def test_aus_moodle_und_zurueck(self):
        for m in ("({ur}/((pow(2,{n})-1)*0.1))", "{u1}*0.9", "sqrt(pow({a},2)+pow({b},2))", "rad2deg(atan({x}/{y}))",
                  "sin(deg2rad({w}))*{l}", "log10({p})*10", "-{a}+pi()*2", "exp({t}/{tau})", "log({x},2)"):
            with self.subTest(m=m):
                text, winkel = formel.aus_moodle(m)
                werte = {"ur": 5, "n": 8, "u1": 230, "a": 3, "b": 4, "x": 1, "y": 2, "w": 30, "l": 2, "p": 100, "t": 1, "tau": 2}
                hin = formel.auswerten(formel.lesen(text), werte, winkel)
                # Moodle-Formel mit Python nachrechnen (PHP-Funktionen nachgebildet)
                php = {"pow": math.pow, "sqrt": math.sqrt, "rad2deg": math.degrees, "deg2rad": math.radians, "atan": math.atan,
                       "sin": math.sin, "log10": math.log10, "pi": lambda: math.pi, "exp": math.exp, "log": math.log}
                py = m
                for k, v in werte.items():
                    py = py.replace("{%s}" % k, repr(float(v)))
                self.assertAlmostEqual(hin, eval(py, {"__builtins__": {}}, php))
                self.assertAlmostEqual(formel.auswerten(formel.lesen(formel.text(formel.lesen(text))), werte, winkel), hin)
        self.assertEqual(formel.aus_moodle("sin({w})")[1], formel.BOGEN)
        for m in ("fmod({a},2)", "sin(deg2rad({a}))+cos({b})", "{a}%2", "round({a},1)"):
            with self.subTest(m=m), self.assertRaises(formel.FormelFehler):
                formel.aus_moodle(m)

    def test_html_wie_im_heft(self):
        h = formel.als_html(formel.lesen("ur/(2^n − 1)"), ["ur", "n"])
        self.assertIn('<span class="fm-bruch"><span class="fm-zaehler"><i class="fm-var">ur</i></span>', h)
        self.assertIn('<sup><i class="fm-var">n</i></sup>', h)
        self.assertIn('U<sub>LSB</sub>', formel.als_html(formel.lesen("U_LSB")))
        self.assertIn('fm-wurzel', formel.als_html(formel.lesen("√(2)")))
        self.assertNotIn("<script", formel.als_html(formel.lesen("a")))

    def test_zahlen(self):
        self.assertEqual(formel.zahl_text(0.207843137, 4), "0,2078")
        self.assertEqual(formel.zahl_text(1333.333, 4), "1333")
        self.assertEqual(formel.zahl_text(123456, 2), "120000")
        self.assertEqual(formel.zahl_text(2.5, 2, "nachkomma"), "2,50")
        self.assertEqual(formel.zahl_text(1.234e-7), "1,234·10^-7")
        self.assertEqual(formel.zahl_text(-0.0), "0")


class Vorschau(unittest.TestCase):
    def test_zeilen_probe_und_unbekannte(self):
        r = {"variablen": [{"name": "ur"}, {"name": "n"}], "saetze": [{"ur": 5.1, "n": 8}, {"ur": 2, "n": 0}], "winkel": "grad"}
        v = formel.vorschau(r, [{"zeilen": [{"name": "U_LSB", "formel": "ur/(2^n-1)"}, {"name": "I", "formel": "U_LSB/0,1"}]}, None,
                                {"zeilen": [{"name": "P", "formel": "I²·R"}]}])
        a, leer, c = v["teile"]
        self.assertIsNone(leer)
        self.assertEqual([z["text"] for z in a["zeilen"]], ["0,02", "0,2"])
        self.assertEqual(a["moodle"], "({ur}/(pow(2,{n})-1))/0.1")
        self.assertEqual(a["probe"][0]["gerundet"], "0,2")
        self.assertIn("folgt aus dem Fehler in „U_LSB“", a["probe"][1]["fehler"])   # 2^0 − 1 = 0
        self.assertEqual(a["fehler_saetze"], 1)
        self.assertEqual(c["unbekannt"], ["R"])
        self.assertIn("keine Variable", c["zeilen"][0]["fehler"])
        # wirft nie, auch bei Unsinn
        self.assertEqual(formel.vorschau("x", "y")["teile"], [])
        self.assertTrue(formel.vorschau({}, [{"zeilen": [{"name": "1a", "formel": "(("}]}])["teile"][0]["zeilen"][0]["fehler"])

    def test_zeilen_lesen(self):
        with self.assertRaisesRegex(formel.FormelFehler, "Zeile 2.*gibt es schon"):
            formel.zeilen_lesen([{"name": "A", "formel": "x"}, {"name": "A", "formel": "x"}], [], ["x"])
        with self.assertRaisesRegex(formel.FormelFehler, "Variable"):
            formel.zeilen_lesen([{"name": "x", "formel": "1"}], [], ["x"])
        with self.assertRaisesRegex(formel.FormelFehler, "weder Variable"):
            formel.zeilen_lesen([{"name": "A", "formel": "B+1"}, {"name": "B", "formel": "x"}], [], ["x"])
        self.assertEqual([n for n, _ in formel.zeilen_lesen([{"name": "B", "formel": "A·2"}], ["A"], ["x"])], ["B"])


if __name__ == "__main__":
    unittest.main()
