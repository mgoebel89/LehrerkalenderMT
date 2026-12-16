"""Formeln fuer berechnete Fragen (0.35.0): Eingabe wie am Taschenrechner (Casio fx-991), mehrzeilig.

Eine Rechnung besteht aus Zeilen "Name = Ausdruck". Spaetere Zeilen benutzen Variablen der Aufgabe ({ur} oder ur) und
Ergebnisse frueherer Zeilen. Die letzte Zeile ist das Ergebnis. Fuer Moodle werden die Zeilen zu einer Formel
zusammengesetzt (pow, sqrt, deg2rad ...); umgekehrt lassen sich Moodle-Formeln wieder in diese Schreibweise bringen.

Schreibweise: Dezimalkomma (oder Punkt), Argumente mit Semikolon, Mal als * · ×, geteilt als / ÷ :, Potenz ^ ² ³,
Wurzel √( bzw. sqrt(, π, sin cos tan, sin⁻¹ bzw. asin ..., ln, log (Basis 10), log(Basis; Zahl), abs, exp,
1,5E-3 oder 1,5×10^-3, Mal darf fehlen (2π, 3(a+b)).
"""
import decimal
import html
import math
import re

GRAD = "grad"
BOGEN = "bogen"

# eigene Funktion -> Anzahl Argumente (min, max)
FUNKTIONEN = {"sin": (1, 1), "cos": (1, 1), "tan": (1, 1), "asin": (1, 1), "acos": (1, 1), "atan": (1, 1),
              "ln": (1, 1), "log": (1, 2), "sqrt": (1, 1), "abs": (1, 1), "exp": (1, 1)}
ANZEIGE = {"asin": "sin⁻¹", "acos": "cos⁻¹", "atan": "tan⁻¹"}
RESERVIERT = set(FUNKTIONEN) | {"pi", "e", "pow", "deg2rad", "rad2deg", "log10"}
NAME = re.compile(r"^[A-Za-zÄÖÜäöüßΑ-Ωα-ωµ][A-Za-z0-9ÄÖÜäöüß_Α-Ωα-ωµ]{0,29}$")
VARIABLE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,29}$")   # Moodle: Platzhalter {name}
PLATZHALTER = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*)\}")


class FormelFehler(ValueError):
    """Fehler mit einer Meldung fuer die Oberflaeche."""


# --- Zerlegen ---

_ZAHL = re.compile(r"(\d+(?:[.,]\d+)?|[.,]\d+)(?:[eE]([+-]?\d+))?")
_ZAHL_MOODLE = re.compile(r"(\d+(?:\.\d+)?|\.\d+)(?:[eE]([+-]?\d+))?")
_NAME_TOKEN = re.compile(r"(?:sin|cos|tan)⁻¹|[A-Za-zÄÖÜäöüßΑ-Ωα-ωµ_][A-Za-z0-9ÄÖÜäöüß_Α-Ωα-ωµ]*")
_ZEICHEN = {"+": "+", "-": "-", "−": "-", "–": "-", "*": "*", "·": "*", "×": "*", "⋅": "*", "/": "/", "÷": "/", ":": "/",
            "^": "^", "(": "(", ")": ")", "[": "(", "]": ")", ";": ";", "²": "²", "³": "³", "√": "√", "π": "π"}


def _zerlegen(text, moodle=False):
    """Text -> Liste von (art, wert, position). art: zahl, name, op."""
    aus, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if moodle and c == ",":
            aus.append(("op", ";", i))
            i += 1
            continue
        if c == "{":
            m = re.match(r"\{([A-Za-z][A-Za-z0-9_]*)\}", text[i:])
            if not m:
                raise FormelFehler("Platzhalter in geschweiften Klammern bitte als {name}.")
            aus.append(("name", m.group(1), i))
            i += m.end()
            continue
        m = (_ZAHL_MOODLE if moodle else _ZAHL).match(text, i) if (c.isdigit() or (c in ".," and i + 1 < n and text[i + 1].isdigit())) else None
        if m:
            aus.append(("zahl", m.group(0), i))
            i = m.end()
            continue
        if text.startswith("**", i) and moodle:
            aus.append(("op", "^", i))
            i += 2
            continue
        m = _NAME_TOKEN.match(text, i)
        if m:
            wort = m.group(0)
            if wort.endswith("⁻¹"):
                wort = "a" + wort[:-2]
            aus.append(("name", wort, i))
            i = m.end()
            continue
        if c in _ZEICHEN:
            aus.append(("op", _ZEICHEN[c], i))
            i += 1
            continue
        if c in ".,":
            raise FormelFehler("Nach dem Komma fehlt eine Ziffer.")
        if c == "%" and moodle:
            raise FormelFehler("Modulo (%) wird nicht unterstützt.")
        raise FormelFehler("Unbekanntes Zeichen „%s“." % c)
    return aus


class _Parser:
    """Rekursiver Abstieg. Knoten: ("z", wert, text) ("n", name) ("pi",) ("+"|"-"|"*"|"/"|"^", a, b) ("neg", a) ("f", name, [args])."""

    def __init__(self, text, moodle=False):
        self.text = text
        self.moodle = moodle
        self.t = _zerlegen(text, moodle)
        self.i = 0

    def sieht(self, *werte):
        return self.i < len(self.t) and self.t[self.i][0] == "op" and self.t[self.i][1] in werte

    def nimm(self, wert):
        if not self.sieht(wert):
            if wert == ")":
                raise FormelFehler("Es fehlt eine schließende Klammer.")
            raise FormelFehler("Erwartet: „%s“." % wert)
        self.i += 1

    def ganz(self):
        if not self.t:
            raise FormelFehler("Die Zeile ist leer.")
        b = self.summe()
        if self.i < len(self.t):
            art, wert, _ = self.t[self.i]
            if wert == ")":
                raise FormelFehler("Eine Klammer wird geschlossen, die nicht geöffnet wurde.")
            raise FormelFehler("Unerwartet: „%s“." % wert)
        return b

    def summe(self):
        a = self.produkt()
        while self.sieht("+", "-"):
            op = self.t[self.i][1]
            self.i += 1
            a = (op, a, self.produkt())
        return a

    def beginnt_faktor(self):
        if self.i >= len(self.t):
            return False
        art, wert, _ = self.t[self.i]
        return art in ("zahl", "name") or wert in ("(", "√", "π")

    def produkt(self):
        a = self.vorzeichen()
        while True:
            if self.sieht("*", "/"):
                op = self.t[self.i][1]
                self.i += 1
                a = (op, a, self.vorzeichen())
            elif not self.moodle and self.beginnt_faktor():
                a = ("*", a, self.potenz())   # Mal darf fehlen: 2π, 3(a+b)
            else:
                return a

    def vorzeichen(self):
        if self.sieht("-"):
            self.i += 1
            return ("neg", self.vorzeichen())
        if self.sieht("+"):
            self.i += 1
            return self.vorzeichen()
        return self.potenz()

    def potenz(self):
        a = self.hoch()
        if self.sieht("^"):
            self.i += 1
            return ("^", a, self.vorzeichen())
        return a

    def hoch(self):
        a = self.einfach()
        while self.sieht("²", "³"):
            a = ("^", a, ("z", 2.0 if self.t[self.i][1] == "²" else 3.0, "2" if self.t[self.i][1] == "²" else "3"))
            self.i += 1
        return a

    def einfach(self):
        if self.i >= len(self.t):
            raise FormelFehler("Die Formel endet zu früh.")
        art, wert, _ = self.t[self.i]
        if art == "zahl":
            self.i += 1
            return ("z", _zahl_wert(wert), wert)
        if wert == "π":
            self.i += 1
            return ("pi",)
        if wert == "(":
            self.i += 1
            a = self.summe()
            self.nimm(")")
            return a
        if wert == "√":
            self.i += 1
            return ("f", "sqrt", [self.hoch()])
        if art == "name":
            self.i += 1
            if self.sieht("(") and (wert in FUNKTIONEN or self.moodle or wert in ("pi", "pow", "log10", "deg2rad", "rad2deg")):
                self.i += 1
                args = [] if self.sieht(")") else [self.summe()]
                while self.sieht(";"):
                    self.i += 1
                    args.append(self.summe())
                self.nimm(")")
                return ("f", wert, args)
            if wert in FUNKTIONEN:
                raise FormelFehler("Nach %s bitte eine Klammer: %s(…)." % (ANZEIGE.get(wert, wert), ANZEIGE.get(wert, wert)))
            if wert == "pi":
                return ("pi",)
            return ("n", wert)
        raise FormelFehler("Unerwartet: „%s“." % wert)


def _zahl_wert(text):
    return float(text.replace(",", "."))


def lesen(text):
    """Eigene Schreibweise -> Baum (FormelFehler bei Fehlern)."""
    b = _Parser(str(text or ""), moodle=False).ganz()
    _funktionen_pruefen(b)
    return b


def _funktionen_pruefen(b):
    if b[0] == "f":
        if b[1] not in FUNKTIONEN:
            raise FormelFehler("Unbekannte Funktion „%s“." % b[1])
        lo, hi = FUNKTIONEN[b[1]]
        if not lo <= len(b[2]) <= hi:
            raise FormelFehler("%s erwartet %s." % (ANZEIGE.get(b[1], b[1]), "eine Zahl" if hi == 1 else "eine Zahl oder (Basis; Zahl)"))
        for x in b[2]:
            _funktionen_pruefen(x)
    elif b[0] in ("+", "-", "*", "/", "^"):
        _funktionen_pruefen(b[1])
        _funktionen_pruefen(b[2])
    elif b[0] == "neg":
        _funktionen_pruefen(b[1])


def namen(b, aus=None):
    """Alle Namen (Variablen und Zeilen) im Baum, in Reihenfolge."""
    aus = [] if aus is None else aus
    if b[0] == "n":
        if b[1] not in aus:
            aus.append(b[1])
    elif b[0] == "f":
        for x in b[2]:
            namen(x, aus)
    elif b[0] in ("+", "-", "*", "/", "^"):
        namen(b[1], aus)
        namen(b[2], aus)
    elif b[0] == "neg":
        namen(b[1], aus)
    return aus


# --- Rechnen ---

def auswerten(b, werte, winkel=GRAD):
    """Baum mit {name: zahl} ausrechnen. FormelFehler bei Division durch 0, Wurzel aus negativer Zahl usw."""
    art = b[0]
    if art == "z":
        return b[1]
    if art == "pi":
        return math.pi
    if art == "n":
        if b[1] not in werte:
            raise FormelFehler("„%s“ ist nicht bekannt." % b[1])
        return werte[b[1]]
    if art == "neg":
        return -auswerten(b[1], werte, winkel)
    if art == "f":
        args = [auswerten(x, werte, winkel) for x in b[2]]
        return _funktion(b[1], args, winkel)
    x, y = auswerten(b[1], werte, winkel), auswerten(b[2], werte, winkel)
    try:
        if art == "+":
            r = x + y
        elif art == "-":
            r = x - y
        elif art == "*":
            r = x * y
        elif art == "/":
            if y == 0:
                raise FormelFehler("Division durch 0.")
            r = x / y
        else:
            if x == 0 and y < 0:
                raise FormelFehler("Division durch 0 (0 hoch negative Zahl).")
            if x < 0 and y != int(y):
                raise FormelFehler("Negative Zahl hoch Bruch ist nicht definiert.")
            r = math.pow(x, y)
    except OverflowError:
        raise FormelFehler("Die Zahl wird zu groß.")
    if not math.isfinite(r):
        raise FormelFehler("Die Zahl wird zu groß.")
    return r


def _funktion(name, a, winkel):
    x = a[0]
    rad = (lambda v: math.radians(v)) if winkel == GRAD else (lambda v: v)
    zurueck = (lambda v: math.degrees(v)) if winkel == GRAD else (lambda v: v)
    if name in ("sin", "cos", "tan"):
        if name == "tan" and winkel == GRAD and abs(math.remainder(x - 90, 180)) < 1e-12:
            raise FormelFehler("tan(90°) ist nicht definiert.")
        return getattr(math, name)(rad(x))
    if name in ("asin", "acos"):
        if not -1 <= x <= 1:
            raise FormelFehler("%s braucht eine Zahl zwischen −1 und 1." % ANZEIGE[name])
        return zurueck(getattr(math, name)(x))
    if name == "atan":
        return zurueck(math.atan(x))
    if name == "sqrt":
        if x < 0:
            raise FormelFehler("Wurzel aus einer negativen Zahl.")
        return math.sqrt(x)
    if name == "abs":
        return abs(x)
    if name == "exp":
        try:
            return math.exp(x)
        except OverflowError:
            raise FormelFehler("Die Zahl wird zu groß.")
    if name == "ln" or (name == "log" and len(a) == 1):
        if x <= 0:
            raise FormelFehler("Logarithmus braucht eine positive Zahl.")
        return math.log(x) if name == "ln" else math.log10(x)
    basis, zahl = a
    if basis <= 0 or basis == 1 or zahl <= 0:
        raise FormelFehler("log(Basis; Zahl) braucht positive Zahlen und eine Basis ungleich 1.")
    return math.log(zahl) / math.log(basis)


def runden(x, stellen=4, art="signifikant"):
    if x == 0 or not math.isfinite(x):
        return x
    if art == "signifikant":
        return float("%.*g" % (max(1, stellen), x))
    return round(x, stellen)


def zahl_text(x, stellen=None, art="signifikant", komma=True):
    """Zahl fuer die Anzeige: ohne Exponent bis 1e-6 / 1e12, sonst a·10^b; stellen=None -> 7 signifikante Stellen."""
    if x is None:
        return ""
    if stellen is None:
        x = float("%.7g" % x)
    else:
        x = runden(x, stellen, art)
    if x != 0 and (abs(x) < 1e-6 or abs(x) >= 1e12):
        m, e = ("%.6e" % x).split("e")
        m = m.rstrip("0").rstrip(".")
        s = "%s·10^%d" % (m, int(e))
    else:
        s = format(decimal.Decimal(repr(x)), "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        if s in ("-0", ""):
            s = "0"
        if stellen is not None and art == "nachkomma" and stellen > 0:
            ganz, _, nach = s.partition(".")
            s = ganz + "." + nach.ljust(stellen, "0")
    return s.replace(".", ",") if komma else s


# --- Ausgeben: eigene Schreibweise, Moodle, HTML ---

_STUFE = {"+": 1, "-": 1, "*": 2, "/": 2, "neg": 3, "^": 4}


def _stufe(b):
    return _STUFE.get(b[0], 5)


def _zahl_moodle(b):
    t = b[2] if len(b) > 2 else repr(b[1])
    try:
        s = format(decimal.Decimal(t.replace(",", ".")), "f")
    except decimal.InvalidOperation:
        s = repr(b[1])
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def text(b):
    """Baum -> eigene Schreibweise (Komma, ·, ^, √, π)."""
    return _aus(b, "text", {}, GRAD)


def eingesetzt(b, werte, stellen=None):
    """Baum mit eingesetzten Zahlen (fuers Loesungsblatt): Namen aus werte -> Zahl (negative in Klammern)."""
    def ersetzen(x):
        if x[0] == "n" and x[1] in werte:
            t = zahl_text(werte[x[1]], stellen)
            if t.startswith("-") or "·10^" in t:
                t = "(" + t.replace("-", "−", 1) + ")"
            return ("w", t)
        if x[0] in ("neg",):
            return (x[0], ersetzen(x[1]))
        if x[0] == "f":
            return ("f", x[1], [ersetzen(a) for a in x[2]])
        if x[0] in _STUFE:
            return (x[0], ersetzen(x[1]), ersetzen(x[2]))
        return x
    return text(ersetzen(b))


def moodle(b, zeilen=None, winkel=GRAD, umbenennen=None):
    """Baum -> Moodle-Formel. zeilen: {name: baum} werden eingesetzt, alle anderen Namen werden {name}."""
    return _aus(b, "moodle", zeilen or {}, winkel, umbenennen or {})


def _aus(b, art, zeilen, winkel, umbenennen=None):
    def sub(x, klammer):
        s = _aus(x, art, zeilen, winkel, umbenennen)
        return "(" + s + ")" if klammer else s

    k = b[0]
    if k == "w":            # eingesetzter Wert (Text), siehe eingesetzt()
        return b[1]
    if k == "z":
        s = _zahl_moodle(b)
        return s.replace(".", ",") if art == "text" else s
    if k == "pi":
        return "π" if art == "text" else "pi()"
    if k == "n":
        if art == "text":
            return b[1]
        if b[1] in zeilen:
            return "(" + _aus(zeilen[b[1]], art, zeilen, winkel, umbenennen) + ")"
        return "{%s}" % (umbenennen or {}).get(b[1], b[1])
    if k == "neg":
        return "-" + sub(b[1], _stufe(b[1]) < 3)
    if k == "f":
        args = [_aus(x, art, zeilen, winkel, umbenennen) for x in b[2]]
        if art == "text":
            if b[1] == "sqrt":
                return "√(" + args[0] + ")"
            return ANZEIGE.get(b[1], b[1]) + "(" + "; ".join(args) + ")"
        n = b[1]
        if n in ("sin", "cos", "tan"):
            return "%s(%s)" % (n, "deg2rad(%s)" % args[0] if winkel == GRAD else args[0])
        if n in ("asin", "acos", "atan"):
            return "rad2deg(%s(%s))" % (n, args[0]) if winkel == GRAD else "%s(%s)" % (n, args[0])
        if n == "ln":
            return "log(%s)" % args[0]
        if n == "log":
            return "log10(%s)" % args[0] if len(args) == 1 else "log(%s,%s)" % (args[1], args[0])
        return "%s(%s)" % (n, ",".join(args))
    if k == "^":
        if art == "moodle":
            return "pow(%s,%s)" % (_aus(b[1], art, zeilen, winkel, umbenennen), _aus(b[2], art, zeilen, winkel, umbenennen))
        return sub(b[1], _stufe(b[1]) < 5) + "^" + sub(b[2], _stufe(b[2]) < 5)
    st = _STUFE[k]
    links = sub(b[1], _stufe(b[1]) < st)
    rechts = sub(b[2], b[2][0] == "neg" or (_stufe(b[2]) <= st if k in ("-", "/") else _stufe(b[2]) < st))
    zeichen = {"+": " + ", "-": " − " if art == "text" else "-", "*": "·" if art == "text" else "*", "/": "/"}[k]
    if art == "moodle" and k == "+":
        zeichen = "+"
    return links + zeichen + rechts


def _name_html(name, klasse):
    teile = name.split("_", 1)
    h = html.escape(teile[0])
    if len(teile) > 1 and teile[1]:
        h += "<sub>%s</sub>" % html.escape(teile[1].replace("_", " "))
    return '<i class="%s">%s</i>' % (klasse, h)


def als_html(b, variablen=()):
    """Baum -> HTML wie im Heft: Brueche uebereinander, Wurzel mit Strich, Hochzahlen, Indizes bei Namen."""
    def sub(x, klammer=False):
        s = als_html(x, variablen)
        return '<span class="fm-k">(</span>' + s + '<span class="fm-k">)</span>' if klammer else s

    k = b[0]
    if k == "z":
        return '<span class="fm-z">%s</span>' % html.escape(_zahl_moodle(b).replace(".", ","))
    if k == "pi":
        return "π"
    if k == "n":
        return _name_html(b[1], "fm-var" if b[1] in variablen else "fm-name")
    if k == "neg":
        return "−" + sub(b[1], _stufe(b[1]) < 3)
    if k == "f":
        if b[1] == "sqrt":
            return '<span class="fm-wurzel"><span class="fm-wz">√</span><span class="fm-unter">%s</span></span>' % als_html(b[2][0], variablen)
        if b[1] == "log" and len(b[2]) == 2:
            return 'log<sub>%s</sub>%s' % (als_html(b[2][0], variablen), sub(b[2][1], True))
        if b[1] == "exp":
            return 'e<sup>%s</sup>' % als_html(b[2][0], variablen)
        if b[1] == "abs":
            return '|%s|' % als_html(b[2][0], variablen)
        return '<span class="fm-f">%s</span>%s' % (html.escape(ANZEIGE.get(b[1], b[1])), sub(b[2][0], True))
    if k == "/":
        return ('<span class="fm-bruch"><span class="fm-zaehler">%s</span><span class="fm-nenner">%s</span></span>'
                % (als_html(b[1], variablen), als_html(b[2], variablen)))
    if k == "^":
        return sub(b[1], _stufe(b[1]) < 5) + "<sup>%s</sup>" % als_html(b[2], variablen)
    st = _STUFE[k]
    links = sub(b[1], _stufe(b[1]) < st and b[1][0] != "/")
    rechts = sub(b[2], (_stufe(b[2]) <= st if k == "-" else _stufe(b[2]) < st) and b[2][0] != "/" or b[2][0] == "neg")
    if k == "*":
        # 2π, 3·x: Zahl vor Name/Klammer/Funktion ohne Malpunkt (wie im Heft), sonst ·
        ohne = b[1][0] == "z" and b[2][0] in ("n", "pi", "f") and not rechts.startswith('<span class="fm-k">')
        return links + ("" if ohne else '<span class="fm-op">·</span>') + rechts
    return links + '<span class="fm-op">%s</span>' % {"+": "+", "-": "−"}[k] + rechts


# --- Moodle-Formel lesen ---

def aus_moodle(formel):
    """Moodle-Formel -> (eigene Schreibweise, winkel). FormelFehler, wenn sie sich nicht sicher uebersetzen laesst."""
    b = _Parser(str(formel or ""), moodle=True).ganz()
    trig = _trig_art(b)
    if trig == "gemischt":
        raise FormelFehler("Winkelfunktionen teils mit, teils ohne deg2rad.")
    winkel = BOGEN if trig == "bogen" else GRAD
    b = _von_moodle(b, winkel)
    _funktionen_pruefen(b)
    return text(b), winkel


def _trig_art(b):
    """grad (alle Winkelfunktionen mit deg2rad/rad2deg), bogen (ohne), keine oder gemischt."""
    arten = set()

    def gehen(x, eltern=None):
        if x[0] == "f":
            n, a = x[1], x[2]
            if n in ("sin", "cos", "tan"):
                arten.add("grad" if len(a) == 1 and a[0][0] == "f" and a[0][1] == "deg2rad" else "bogen")
            elif n in ("asin", "acos", "atan"):
                arten.add("grad" if eltern == "rad2deg" else "bogen")
            elif n == "rad2deg" and not (len(a) == 1 and a[0][0] == "f" and a[0][1] in ("asin", "acos", "atan")):
                arten.add("gemischt")
            elif n == "deg2rad" and eltern not in ("sin", "cos", "tan"):
                arten.add("gemischt")
            for y in a:
                gehen(y, n)
        elif x[0] in ("+", "-", "*", "/", "^"):
            gehen(x[1])
            gehen(x[2])
        elif x[0] == "neg":
            gehen(x[1])
    gehen(b)
    if "gemischt" in arten or len(arten) > 1:
        return "gemischt"
    return arten.pop() if arten else "keine"


def _von_moodle(b, winkel):
    k = b[0]
    if k in ("+", "-", "*", "/", "^"):
        return (k, _von_moodle(b[1], winkel), _von_moodle(b[2], winkel))
    if k == "neg":
        return ("neg", _von_moodle(b[1], winkel))
    if k != "f":
        return b
    n, a = b[1], [_von_moodle(x, winkel) for x in b[2]]
    if n == "pi" and not a:
        return ("pi",)
    if n == "pow" and len(a) == 2:
        return ("^", a[0], a[1])
    if n == "deg2rad" and len(a) == 1 and winkel == GRAD:
        return a[0]
    if n == "rad2deg" and len(a) == 1 and winkel == GRAD:
        return a[0]
    if n == "log10" and len(a) == 1:
        return ("f", "log", a)
    if n == "log" and len(a) == 1:
        return ("f", "ln", a)
    if n == "log" and len(a) == 2:
        return ("f", "log", [a[1], a[0]])
    if n in ("sin", "cos", "tan", "asin", "acos", "atan", "sqrt", "abs", "exp") and len(a) == 1:
        return ("f", n, a)
    raise FormelFehler("Die Moodle-Funktion „%s“ wird nicht unterstützt." % n)


# --- Rechnung einer Aufgabe ---

def zeilen_lesen(zeilen, bekannte, variablen):
    """Zeilen [{name, formel}] pruefen -> [(name, baum)]. bekannte: Namen frueherer Zeilen (anderer Teile)."""
    aus, gesehen = [], set(bekannte)
    for nr, z in enumerate(zeilen, 1):
        name = str(z.get("name") or "").strip()
        if not NAME.match(name):
            raise FormelFehler("Zeile %d: Bitte einen Namen aus Buchstaben, Ziffern und _ (z. B. U_LSB)." % nr)
        if name in RESERVIERT or name in variablen:
            raise FormelFehler("Zeile %d: „%s“ ist schon %s." % (nr, name, "eine Variable" if name in variablen else "vergeben"))
        if name in gesehen:
            raise FormelFehler("Zeile %d: Den Namen „%s“ gibt es schon." % (nr, name))
        try:
            b = lesen(z.get("formel"))
        except FormelFehler as f:
            raise FormelFehler("Zeile %d: %s" % (nr, f))
        for n in namen(b):
            if n not in variablen and n not in gesehen:
                raise FormelFehler("Zeile %d: „%s“ ist weder Variable noch frühere Zeile." % (nr, n))
        gesehen.add(name)
        aus.append((name, b))
    return aus


def _satz_werte(satz, vnamen):
    w = {}
    for n in vnamen:
        try:
            x = float(str((satz or {}).get(n)).replace(",", "."))
        except (TypeError, ValueError):
            continue
        if math.isfinite(x):
            w[n] = x
    return w


def kette(baeume, werte, winkel):
    """Zeilen [(name, baum)] nacheinander ausrechnen -> (werte inkl. Zeilen, {name: fehler})."""
    env, fehler = dict(werte), {}
    for name, b in baeume:
        kaputt = [n for n in namen(b) if n in fehler]
        if kaputt:
            fehler[name] = "folgt aus dem Fehler in „%s“." % kaputt[0]
            continue
        try:
            env[name] = auswerten(b, env, winkel)
        except FormelFehler as f:
            fehler[name] = str(f)
    return env, fehler


# --- Ersatzwerte fuer Folgeaufgaben ---
# Eine Teilaufgabe rechnet mit dem Ergebnis einer frueheren (z. B. I_B aus a). Wer a) nicht loesen konnte, rechnet mit
# einem Ersatzwert weiter, der hier je Wertesatz aus einer Formel entsteht und auf wenige Stellen gerundet wird.

VORSATZ = {"": 0, "p": -12, "n": -9, "µ": -6, "μ": -6, "u": -6, "m": -3, "c": -2, "d": -1, "k": 3, "M": 6, "G": 9}
MAX_ERSATZ = 3


def ersatz_faktor(einheit, grund):
    """Faktor fuer die Anzeige in einheit, wenn die Rechnung in grund rechnet (mA bei A -> 1000); None, wenn unklar."""
    einheit, grund = (einheit or "").strip(), (grund or "").strip()
    if einheit == grund:
        return 1
    for vg, eg in VORSATZ.items():
        if not grund.startswith(vg) or len(grund) <= len(vg):
            continue
        basis = grund[len(vg):]
        if einheit.endswith(basis) and einheit[:-len(basis)] in VORSATZ:
            n = eg - VORSATZ[einheit[:-len(basis)]]
            return 10 ** n if n >= 0 else float("1e%d" % n)
    return None


def ersatz_lesen(liste, frueher, variablen, einheiten, eigene):
    """Ersatzwerte einer Teilaufgabe pruefen -> [{name, formel, stellen, einheit, faktor}] (FormelFehler bei Fehlern).
    frueher: Zeilennamen frueherer Teilaufgaben, einheiten: {zeile: einheit}, eigene: [(name, baum)] dieser Teilaufgabe."""
    if not liste:
        return []
    if not isinstance(liste, list) or len(liste) > MAX_ERSATZ:
        raise FormelFehler("Höchstens %d Ersatzwerte je Teilaufgabe." % MAX_ERSATZ)
    aus, gesehen = [], set()
    benutzt = set()
    for _, b in eigene:
        benutzt.update(namen(b))
    for e in liste:
        e = e if isinstance(e, dict) else {}
        name = str(e.get("name") or "").strip()
        if not name:
            continue
        if name not in frueher:
            raise FormelFehler("Ersatzwert: „%s“ ist kein Ergebnis einer früheren Teilaufgabe." % name)
        if name in gesehen:
            raise FormelFehler("Ersatzwert: „%s“ steht doppelt." % name)
        gesehen.add(name)
        if name not in benutzt:
            raise FormelFehler("Ersatzwert: Die Rechnung dieser Teilaufgabe benutzt „%s“ nicht." % name)
        text = str(e.get("formel") or "").strip() or name
        try:
            b = lesen(text)
        except FormelFehler as f:
            raise FormelFehler("Ersatzwert für „%s“: %s" % (name, f))
        for n in namen(b):
            if n not in variablen and n not in frueher:
                raise FormelFehler("Ersatzwert für „%s“: „%s“ ist weder Variable noch Ergebnis einer früheren Teilaufgabe." % (name, n))
        try:
            stellen = int(e.get("stellen") if e.get("stellen") not in (None, "") else 2)
        except (TypeError, ValueError):
            raise FormelFehler("Ersatzwert für „%s“: Bitte die Stellen als Zahl angeben." % name)
        if not 1 <= stellen <= 6:
            raise FormelFehler("Ersatzwert für „%s“: 1 bis 6 signifikante Stellen." % name)
        einheit = str(e.get("einheit") or einheiten.get(name, "")).strip()[:20]
        faktor = ersatz_faktor(einheit, einheiten.get(name, ""))
        if faktor is None:
            raise FormelFehler("Ersatzwert für „%s“: Die Einheit „%s“ passt nicht zu „%s“." % (name, einheit, einheiten.get(name, "")))
        aus.append({"name": name, "formel": text[:200], "stellen": stellen, "einheit": einheit, "faktor": faktor})
    return aus


def ersatz_kette(baeume, werte, ersatz, winkel):
    """Rechnung mit Ersatzwerten: Ersatz aus den richtigen Werten, dann alle Zeilen neu mit den Ersatzwerten fest.
    -> (env, fehler, {name: (anzeige, wert)}); anzeige ist gerundet in der Einheit des Ersatzwerts."""
    env, fehler = kette(baeume, werte, winkel)
    fest = {}
    for e in ersatz:
        try:
            x = auswerten(lesen(e["formel"]), env, winkel)
        except FormelFehler as f:
            fehler["Ersatz " + e["name"]] = str(f)
            continue
        anzeige = runden(x * e["faktor"], e["stellen"], "signifikant")
        fest[e["name"]] = (anzeige, anzeige / e["faktor"])
    start = dict(werte)
    start.update({n: w for n, (_, w) in fest.items()})
    env2, fehler2 = kette([(n, b) for n, b in baeume if n not in fest], start, winkel)
    for k, v in fehler.items():
        if k.startswith("Ersatz "):
            fehler2[k] = v
    return env2, fehler2, fest


def ersatz_gleich(wahr, wert, toleranz, art):
    """Ist der Ersatzwert (praktisch) das richtige Ergebnis? Dann verraet er die fruehere Teilaufgabe."""
    if art == "relativ":
        grenze = abs(wahr) * max(toleranz, 0.001) / 100
    else:
        grenze = max(toleranz, abs(wahr) * 1e-9)
    return abs(wert - wahr) <= grenze


def ersatz_name_html(name):
    teile = name.split("_", 1)
    h = html.escape(teile[0])
    if len(teile) > 1 and teile[1]:
        h += "<sub>%s</sub>" % html.escape(teile[1].replace("_", " "))
    return h


def ersatz_hinweis(ersatz, wert_text):
    """Hinweis unter der Teilaufgabe. wert_text(i, e) -> Text fuer den Wert (Zahl im Papiertest, {platzhalter} in Moodle)."""
    if not ersatz:
        return ""
    teile = ["%s = %s%s" % (ersatz_name_html(e["name"]), wert_text(i, e), (" " + html.escape(e["einheit"])) if e["einheit"] else "")
             for i, e in enumerate(ersatz)]
    namen_ = [ersatz_name_html(e["name"]) for e in ersatz]
    liste = teile[0] if len(teile) == 1 else ", ".join(teile[:-1]) + " und " + teile[-1]
    wer = namen_[0] if len(namen_) == 1 else ", ".join(namen_[:-1]) + " oder " + namen_[-1]
    return "<p><i>Falls Sie %s nicht berechnen konnten, rechnen Sie mit %s weiter.</i></p>" % (wer, liste)


def vorschau(rechnung, teile, satz=0):
    """Live-Ansicht fuer den Editor, wirft nie: je berechnetem Teil die Zeilen (HTML, Wert im gewaehlten Satz, Fehler),
    die Moodle-Formel, die Probe ueber alle Wertesaetze und unbekannte Namen (zum Anlegen als Variable).
    teile: Liste mit {zeilen, stellen, stellenart} oder None fuer Teile anderer Art."""
    rechnung = rechnung if isinstance(rechnung, dict) else {}
    vnamen = [str(v.get("name")) for v in (rechnung.get("variablen") or []) if isinstance(v, dict) and VARIABLE.match(str(v.get("name") or ""))]
    winkel = BOGEN if rechnung.get("winkel") == BOGEN else GRAD
    saetze = [s for s in (rechnung.get("saetze") or []) if isinstance(s, dict)][:100]
    satz = satz if isinstance(satz, int) and 0 <= satz < len(saetze) else 0
    alle, aus = [], []          # alle gueltigen Zeilen in Reihenfolge (auch aus frueheren Teilen)
    bekannt, einheiten, toleranz, ersaetze = {}, {}, {}, []
    for t in teile if isinstance(teile, list) else []:
        if not isinstance(t, dict):
            aus.append(None)
            ersaetze.append([])
            continue
        vorher, eigene = list(bekannt), []
        zeilen, unbekannt = [], []
        for nr, z in enumerate((t.get("zeilen") or [])[:30], 1):
            z = z if isinstance(z, dict) else {}
            name = str(z.get("name") or "").strip()
            e = {"name": name, "html": "", "fehler": None, "gueltig": False}
            try:
                b = lesen(z.get("formel"))
                e["html"] = als_html(b, vnamen)
                if not NAME.match(name):
                    raise FormelFehler("Bitte einen Namen aus Buchstaben, Ziffern und _ (z. B. U_LSB).")
                if name in vnamen or name in RESERVIERT:
                    raise FormelFehler("„%s“ ist schon %s." % (name, "eine Variable" if name in vnamen else "vergeben"))
                if name in bekannt:
                    raise FormelFehler("Den Namen „%s“ gibt es schon." % name)
                fehlend = [n for n in namen(b) if n not in vnamen and n not in bekannt]
                if fehlend:
                    unbekannt += [n for n in fehlend if VARIABLE.match(n) and n not in unbekannt and n not in RESERVIERT]
                    raise FormelFehler("„%s“ ist noch keine Variable." % fehlend[0] if VARIABLE.match(fehlend[0])
                                       else "„%s“ ist weder Variable noch frühere Zeile." % fehlend[0])
                bekannt[name] = b
                alle.append((name, b))
                eigene.append((name, b))
                einheiten[name] = str(z.get("einheit") or "").strip()
                toleranz[name] = (_zahl_oder(t.get("toleranz"), 1), "absolut" if t.get("toleranzart") == "absolut" else "relativ")
                e["gueltig"] = True
            except FormelFehler as f:
                e["fehler"] = str(f)
            zeilen.append(e)
        ersatz, ersatz_fehler = [], None
        if t.get("ersatz"):
            try:
                ersatz = ersatz_lesen(t.get("ersatz"), vorher, vnamen, einheiten, eigene)
            except FormelFehler as f:
                ersatz_fehler = str(f)
        ersaetze.append(ersatz)
        aus.append({"ersatz_fehler": ersatz_fehler, "zeilen": zeilen, "unbekannt": unbekannt, "stellen": int(t.get("stellen") or 4) if str(t.get("stellen") or "4").isdigit() else 4,
                    "stellenart": "nachkomma" if t.get("stellenart") == "nachkomma" else "signifikant"})
    # rechnen: gewaehlter Satz fuer die Zeilen, alle Saetze fuer die Probe
    ergebnisse = []
    for s in (saetze or [{}]):
        ergebnisse.append(kette(alle, _satz_werte(s, vnamen), winkel))
    for t in aus:
        if t is None:
            continue
        env, fehler = ergebnisse[satz] if saetze else ({}, {})
        for e in t["zeilen"]:
            if e["gueltig"] and saetze:
                if e["name"] in fehler:
                    e["fehler"] = fehler[e["name"]]
                else:
                    e["wert"] = env[e["name"]]
                    e["text"] = zahl_text(env[e["name"]])
        letzte = t["zeilen"][-1] if t["zeilen"] else None
        t["moodle"] = ""
        t["probe"] = []
        if letzte and letzte["gueltig"]:
            b = bekannt[letzte["name"]]
            t["moodle"] = moodle(b, bekannt, winkel)
            t["ohne_variable"] = "{" not in t["moodle"]
            for env, fehler in ergebnisse if saetze else []:
                if letzte["name"] in fehler:
                    t["probe"].append({"fehler": fehler[letzte["name"]]})
                else:
                    x = env[letzte["name"]]
                    t["probe"].append({"wert": x, "text": zahl_text(x), "gerundet": zahl_text(x, t["stellen"], t["stellenart"])})
        t["fehler_saetze"] = sum(1 for p in t["probe"] if p.get("fehler"))
    for t, ersatz in zip(aus, ersaetze):
        if t is None or not ersatz:
            continue
        t["ersatz"] = [{"name": e["name"], "einheit": e["einheit"], "text": "", "gleich": [], "fehler": None} for e in ersatz]
        letzte = t["zeilen"][-1] if t["zeilen"] else None
        for k, s in enumerate(saetze):
            werte = _satz_werte(s, vnamen)
            env, fehler, fest = ersatz_kette(alle, werte, ersatz, winkel)
            wahr = ergebnisse[k][0]
            for e, info in zip(ersatz, t["ersatz"]):
                if "Ersatz " + e["name"] in fehler:
                    if info["fehler"] is None:
                        info["fehler"] = "Wertesatz %d: %s" % (k + 1, fehler["Ersatz " + e["name"]])
                    continue
                anzeige, wert = fest[e["name"]]
                if k == satz:
                    info["text"] = zahl_text(anzeige)
                tol, art = toleranz.get(e["name"], (1, "relativ"))
                if e["name"] in wahr and ersatz_gleich(wahr[e["name"]], wert, tol, art):
                    info["gleich"].append(k + 1)
            if k == satz and letzte and letzte["gueltig"]:
                if letzte["name"] in fehler:
                    t["mit_ersatz_fehler"] = fehler[letzte["name"]]
                elif letzte["name"] in env:
                    t["mit_ersatz"] = zahl_text(env[letzte["name"]], t["stellen"], t["stellenart"])
    for roh, t in zip(teile if isinstance(teile, list) else [], aus):
        if t is not None and isinstance(roh, dict) and isinstance(roh.get("auswahl"), list):
            _auswahl_vorschau(t, roh["auswahl"][:10], vnamen, bekannt, ergebnisse if saetze else [], satz, winkel)
    return {"teile": aus, "satz": satz}


def _auswahl_vorschau(t, antworten, vnamen, bekannt, ergebnisse, satz, winkel):
    """Berechnete Multiple Choice: Wert jeder Antwort im gewaehlten Satz, dazu die Saetze, in denen zwei Antworten gleich sind."""
    liste, baeume = [], []
    for x in antworten:
        x = x if isinstance(x, dict) else {}
        e = {"text": "", "fehler": None}
        try:
            b = lesen(x.get("formel"))
            fehlt = [n for n in namen(b) if n not in vnamen and n not in bekannt]
            if fehlt:
                raise FormelFehler("„%s“ ist weder Variable noch Zeile der Rechnung." % fehlt[0])
            baeume.append((b, str(x.get("einheit") or "")))
            if ergebnisse:
                env, fehler = ergebnisse[satz]
                kaputt = [n for n in namen(b) if n in fehler]
                if kaputt:
                    raise FormelFehler(fehler[kaputt[0]])
                e["text"] = zahl_text(auswerten(b, env, winkel), t["stellen"], t["stellenart"])
        except FormelFehler as f:
            if len(baeume) < len(liste) + 1:
                baeume.append(None)
            e["fehler"] = str(f)
        liste.append(e)
    gleich = []
    for k, (env, _) in enumerate(ergebnisse):
        texte = []
        for x in baeume:
            if x is None:
                continue
            try:
                texte.append(zahl_text(auswerten(x[0], env, winkel), t["stellen"], t["stellenart"]) + " " + x[1])
            except FormelFehler:
                pass
        if len(texte) != len(set(texte)):
            gleich.append(k + 1)
    t["auswahl"], t["auswahl_gleich"] = liste, gleich


def _zahl_oder(x, vorgabe):
    try:
        x = float(str(x).replace(",", "."))
        return x if math.isfinite(x) and x >= 0 else vorgabe
    except (TypeError, ValueError):
        return vorgabe
