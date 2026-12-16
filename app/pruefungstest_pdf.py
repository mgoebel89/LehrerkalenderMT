"""Papiertest als PDF (0.36.0): Klassenarbeit im DRS-Design mit reportlab.

Ein Blatt = Deckblatt + Aufgabenseiten (bzw. Loesung) einer Variante oder eines Schuelers, mit eigener Seitenzaehlung
("Seite x von y"); mehrere Blaetter werden mit pypdf zu einem PDF verbunden.

Schrift: Carlito (metrisch wie Calibri, Paket fonts-crosextra-carlito), sonst DejaVu Sans, sonst Helvetica. Zeichen fuer
Kaestchen kommen aus DejaVu. Texte der Sammlung sind bereinigtes HTML; einfache LaTeX-Formeln ($$…$$, \\(…\\)) werden
in Text mit Hoch-/Tiefstellung umgesetzt.
"""
import html
import html.parser
import io
import os
import re

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, Image, PageBreak,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)

from . import fragen, pruefungstest

BLAU = colors.Color(0, 0.388, 0.612)
FARBBAND = ((4, BLAU), (1, colors.Color(0.694, 0.784, 0.0)), (1, colors.Color(0.831, 0.0, 0.369)), (1, colors.Color(0.973, 0.706, 0.259)))
LEISE = colors.Color(0.365, 0.404, 0.475)
LINIE = colors.Color(0.15, 0.15, 0.15)
HELL = colors.Color(0.75, 0.75, 0.75)

RAND_L, RAND_R, RAND_O, RAND_U = 20 * mm, 15 * mm, 26 * mm, 22 * mm
GROESSE = 10.5

SCHRIFTEN = {
    "carlito": ("/usr/share/fonts/truetype/crosextra/Carlito-%s.ttf", ("Regular", "Bold", "Italic", "BoldItalic")),
    "dejavu": ("/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf", ("", "-Bold", "", "-Bold")),
}
_S = {}


def schriften():
    """Schriften einmal registrieren -> {normal, fett, kursiv, symbol, kasten, kreis}."""
    if _S:
        return _S
    for name, (muster, teile) in SCHRIFTEN.items():
        pfade = [muster % t for t in teile]
        if all(os.path.exists(p) for p in pfade):
            namen = ["Lk-" + name + x for x in ("", "-B", "-I", "-BI")]
            for n, p in zip(namen, pfade):
                pdfmetrics.registerFont(TTFont(n, p))
            pdfmetrics.registerFontFamily(namen[0], normal=namen[0], bold=namen[1], italic=namen[2], boldItalic=namen[3])
            _S.update(normal=namen[0], fett=namen[1], kursiv=namen[2])
            break
    else:
        _S.update(normal="Helvetica", fett="Helvetica-Bold", kursiv="Helvetica-Oblique")
    dv = SCHRIFTEN["dejavu"][0] % ""
    if os.path.exists(dv):
        pdfmetrics.registerFont(TTFont("Lk-Symbol", dv))
        _S.update(symbol="Lk-Symbol", kasten="☐", kreis="○")
    else:
        _S.update(symbol=_S["normal"], kasten="[  ]", kreis="( )")
    return _S


def stile():
    s = schriften()
    basis = ParagraphStyle("lk", fontName=s["normal"], fontSize=GROESSE, leading=GROESSE * 1.3, spaceAfter=3)
    return {
        "p": basis,
        "klein": ParagraphStyle("klein", parent=basis, fontSize=9, leading=11.5, spaceAfter=0),
        "leise": ParagraphStyle("leise", parent=basis, fontSize=9, leading=11.5, textColor=LEISE, spaceAfter=0),
        "fett": ParagraphStyle("fett", parent=basis, fontName=s["fett"], spaceAfter=0),
        "kopf": ParagraphStyle("kopf", parent=basis, fontName=s["fett"], fontSize=9.5, leading=11.5, alignment=TA_CENTER, spaceAfter=0),
        "zelle": ParagraphStyle("zelle", parent=basis, spaceAfter=0),
        "mitte": ParagraphStyle("mitte", parent=basis, alignment=TA_CENTER, spaceAfter=0),
        "rechts": ParagraphStyle("rechts", parent=basis, alignment=TA_RIGHT, spaceAfter=0),
        "h3": ParagraphStyle("h3", parent=basis, fontName=s["fett"], fontSize=12, leading=15, spaceBefore=3),
        "h4": ParagraphStyle("h4", parent=basis, fontName=s["fett"], fontSize=11, leading=14, spaceBefore=2),
        "pre": ParagraphStyle("pre", parent=basis, fontName="Courier", fontSize=9, leading=11),
        "titel": ParagraphStyle("titel", parent=basis, fontName=s["fett"], fontSize=12, leading=15, spaceAfter=2),
    }


def esc(text):
    return html.escape(text or "", quote=False)


# --- LaTeX (einfach) -> Absatz-Markup ---

GRIECH = {"alpha": "α", "beta": "β", "gamma": "γ", "Gamma": "Γ", "delta": "δ", "Delta": "Δ", "epsilon": "ε", "varepsilon": "ε",
          "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ", "Theta": "Θ", "kappa": "κ", "lambda": "λ", "Lambda": "Λ",
          "mu": "µ", "nu": "ν", "xi": "ξ", "pi": "π", "Pi": "Π", "rho": "ρ", "sigma": "σ", "Sigma": "Σ", "tau": "τ",
          "phi": "φ", "varphi": "φ", "Phi": "Φ", "chi": "χ", "psi": "ψ", "Psi": "Ψ", "omega": "ω", "Omega": "Ω",
          "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "approx": "≈", "neq": "≠", "ne": "≠", "le": "≤",
          "leq": "≤", "ge": "≥", "geq": "≥", "infty": "∞", "rightarrow": "→", "to": "→", "Rightarrow": "⇒", "leftarrow": "←",
          "degree": "°", "circ": "°", "ldots": "…", "dots": "…", "cdots": "⋯", "angle": "∠", "parallel": "∥", "perp": "⊥",
          "sum": "Σ", "int": "∫", "partial": "∂", "nabla": "∇", "Delta ": "Δ", "%": "%", "_": "_", "{": "{", "}": "}",
          "lt": "&lt;", "gt": "&gt;", "sim": "~", "equiv": "≡", "propto": "∝", "sqrt": "√", "ohm": "Ω", "micro": "µ"}
TEXT_BEFEHLE = ("text", "mathrm", "textrm", "mathit", "operatorname", "mbox", "mathsf", "textit", "rm", "it")
LEER_BEFEHLE = ("left", "right", "displaystyle", "textstyle", "limits", "!", "big", "Big", "bigl", "bigr")
LATEX = re.compile(r"\$\$(.+?)\$\$|\\\((.+?)\\\)|\\\[(.+?)\\\]", re.S)


def _arg(s, i):
    while i < len(s) and s[i] == " ":
        i += 1
    if i >= len(s):
        return "", i
    if s[i] == "{":
        tiefe, j = 0, i
        while j < len(s):
            if s[j] == "{" and (j == 0 or s[j - 1] != "\\"):
                tiefe += 1
            elif s[j] == "}" and s[j - 1] != "\\":
                tiefe -= 1
                if tiefe == 0:
                    return s[i + 1:j], j + 1
            j += 1
        return s[i + 1:], len(s)
    if s[i] == "\\":
        m = re.match(r"\\([A-Za-z]+|.)", s[i:])
        return m.group(0), i + len(m.group(0))
    if s.startswith("&", i):                 # bereits maskiertes Zeichen (&lt; …) als Ganzes
        m = re.match(r"&[a-z]+;|&#\d+;", s[i:])
        if m:
            return m.group(0), i + len(m.group(0))
    return s[i], i + 1


def _klammer(x):
    roh = re.sub(r"</?(super|sub|b|i)>", "", x)
    return x if re.fullmatch(r"[\w.,µΩ°]+", roh) else "(" + x + ")"


def latex(s):
    """LaTeX-Formel -> Markup (Hoch-/Tiefstellung, griechische Buchstaben, Brueche als a/b)."""
    aus, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", s[i:])
            if not m:
                i += 1
                continue
            name = m.group(1)
            i += len(m.group(0))
            if name in ("frac", "dfrac", "tfrac"):
                a, i = _arg(s, i)
                b, i = _arg(s, i)
                aus.append(_klammer(latex(a)) + "/" + _klammer(latex(b)))
            elif name == "sqrt":
                n = ""
                if s[i:i + 1] == "[":
                    j = s.find("]", i)
                    n, i = s[i + 1:j], j + 1
                a, i = _arg(s, i)
                aus.append(("<super>%s</super>" % latex(n) if n else "") + "√" + _klammer(latex(a)))
            elif name in TEXT_BEFEHLE:
                a, i = _arg(s, i)
                aus.append(latex(a))
            elif name in ("mathbf", "textbf", "boldsymbol", "bf"):
                a, i = _arg(s, i)
                aus.append("<b>%s</b>" % latex(a))
            elif name in ("overline", "vec", "hat", "underline"):
                a, i = _arg(s, i)
                aus.append(latex(a))
            elif name in LEER_BEFEHLE:
                pass
            elif name in (",", ":", ";", " ", "quad", "qquad", "\\"):
                aus.append(" ")
            elif name in GRIECH:
                aus.append(GRIECH[name])
            else:
                aus.append(name)
        elif c in "^_":
            a, i = _arg(s, i + 1)
            tag = "super" if c == "^" else "sub"
            aus.append("<%s>%s</%s>" % (tag, latex(a), tag))
        elif c == "{":
            a, i = _arg(s, i)
            aus.append(latex(a))
        elif c == "}":
            i += 1
        elif c == "~":
            aus.append(" ")
            i += 1
        else:
            aus.append(c)
            i += 1
    return "".join(aus)


def mit_latex(markup):
    return LATEX.sub(lambda m: latex(next(g for g in m.groups() if g is not None)), markup)


def formel_markup(text):
    """Formel in eigener Schreibweise (formel.text) -> Markup: x^y hoch, U_LSB tief."""
    t = esc(text)
    for _ in range(3):
        t = re.sub(r"\^\(([^()]*)\)", r"<super>\1</super>", t)
    t = re.sub(r"\^(−?[\w,]+)", r"<super>\1</super>", t)
    t = re.sub(r"(?<![\w])([A-Za-zΑ-Ωα-ωµ]+)_([A-Za-z0-9]+)", r"\1<sub>\2</sub>", t)
    return t


# --- HTML -> Flowables ---

LEER = {"br", "img", "hr"}
BLOCK = {"p", "div", "h3", "h4", "ul", "ol", "li", "table", "thead", "tbody", "tr", "td", "th", "pre", "blockquote", "hr", "img"}
INLINE = {"b": ("<b>", "</b>"), "strong": ("<b>", "</b>"), "i": ("<i>", "</i>"), "em": ("<i>", "</i>"), "u": ("<u>", "</u>"),
          "sup": ("<super>", "</super>"), "sub": ("<sub>", "</sub>"), "code": ('<font face="Courier">', "</font>")}


class _Baum(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.wurzel = ("root", {}, [])
        self.stapel = [self.wurzel]

    def handle_starttag(self, tag, attrs):
        k = (tag, dict(attrs), [])
        self.stapel[-1][2].append(k)
        if tag not in LEER:
            self.stapel.append(k)

    def handle_startendtag(self, tag, attrs):
        self.stapel[-1][2].append((tag, dict(attrs), []))

    def handle_endtag(self, tag):
        for j in range(len(self.stapel) - 1, 0, -1):
            if self.stapel[j][0] == tag:
                del self.stapel[j:]
                return

    def handle_data(self, data):
        self.stapel[-1][2].append(data)


def _hat_block(k):
    return not isinstance(k, str) and (k[0] in BLOCK or any(_hat_block(x) for x in k[2]))


class Wandler:
    """Wandelt bereinigtes HTML in Flowables fuer eine Breite um. bild(bid) -> (bytes, breite_px, hoehe_px) oder None."""

    def __init__(self, st, bild, texte=None):
        self.st, self.bild, self.texte = st, bild, texte or {}

    def __call__(self, text, breite, stil=None):
        text = pruefungstest._einsetzen(text, self.texte)
        b = _Baum()
        b.feed(text or "")
        b.close()
        return self.bloecke(b.wurzel, breite, stil or self.st["p"])

    def inline(self, k, pre=False):
        if isinstance(k, str):
            t = k if pre else re.sub(r"\s+", " ", k)
            return mit_latex(esc(t)).replace("\n", "<br/>") if pre else mit_latex(esc(t))
        tag = k[0]
        innen = "".join(self.inline(x, pre) for x in k[2])
        if tag == "br":
            return "<br/>"
        if tag in INLINE:
            a, z = INLINE[tag]
            return a + innen + z if innen.strip() else innen
        return innen

    def absatz(self, markup, stil, ausrichtung=None):
        markup = markup.strip()
        markup = re.sub(r"^(<br/>\s*)+|(<br/>\s*)+$", "", markup)
        if not re.sub(r"<[^>]+>|\s|&nbsp;", "", markup):
            return None
        if ausrichtung:
            stil = ParagraphStyle(stil.name + ausrichtung, parent=stil,
                                  alignment={"center": TA_CENTER, "right": TA_RIGHT, "justify": TA_JUSTIFY}.get(ausrichtung, TA_LEFT))
        try:
            return _p(markup, stil)
        except ValueError:                       # kaputtes Markup (z. B. aus LaTeX): lieber als reiner Text
            return Paragraph(esc(re.sub(r"<[^>]+>", "", markup)), stil)

    def bloecke(self, k, breite, stil):
        aus, lauf = [], []
        ausrichtung = None
        m = re.search(r"text-align:(\w+)", k[1].get("style", "")) if not isinstance(k, str) else None
        if m:
            ausrichtung = m.group(1)

        def leeren():
            if lauf:
                p = self.absatz("".join(lauf), stil, ausrichtung)
                if p:
                    aus.append(p)
                lauf.clear()
        for x in k[2]:
            if isinstance(x, str) or (x[0] not in BLOCK and not _hat_block(x)):
                lauf.append(self.inline(x))
                continue
            leeren()
            aus.extend(self.block(x, breite, stil))
        leeren()
        return aus

    def block(self, k, breite, stil):
        tag = k[0]
        if tag in ("p", "div", "blockquote", "li", "td", "th", "tbody", "thead", "tr"):
            innen = self.bloecke(k, breite - (8 * mm if tag == "blockquote" else 0), stil)
            if tag == "blockquote" and innen:
                t = Table([[innen]], colWidths=[breite - 8 * mm])
                t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 6), ("LINEBEFORE", (0, 0), (0, -1), 1.5, HELL)]))
                return [t]
            return innen
        if tag in ("h3", "h4"):
            p = self.absatz("".join(self.inline(x) for x in k[2]), self.st[tag])
            return [p] if p else []
        if tag == "pre":
            p = self.absatz("".join(self.inline(x, True) for x in k[2]), self.st["pre"])
            return [p] if p else []
        if tag == "hr":
            t = Table([[""]], colWidths=[breite], rowHeights=[4])
            t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.5, HELL)]))
            return [t]
        if tag == "img":
            return self.bildfluss(k, breite)
        if tag in ("ul", "ol"):
            zeilen = []
            nr = 0
            for li in k[2]:
                if isinstance(li, str):
                    continue
                nr += 1
                zeichen = "%d." % nr if tag == "ol" else "•"
                innen = self.bloecke(li, breite - 7 * mm, stil) or [_p("", stil)]
                zeilen.append([_p(zeichen, stil), innen])
            if not zeilen:
                return []
            t = Table(zeilen, colWidths=[7 * mm, breite - 7 * mm])
            t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
            return [t, Spacer(1, 3)]
        if tag == "table":
            return self.tabelle(k, breite, stil)
        return self.bloecke(k, breite, stil)

    def tabelle(self, k, breite, stil):
        reihen = []

        def sammeln(x):
            for y in x[2]:
                if isinstance(y, str):
                    continue
                if y[0] == "tr":
                    reihen.append([z for z in y[2] if not isinstance(z, str) and z[0] in ("td", "th")])
                elif y[0] in ("thead", "tbody"):
                    sammeln(y)
        sammeln(k)
        if not reihen:
            return []
        spalten = max(sum(int(z[1].get("colspan", 1)) for z in r) for r in reihen) or 1
        w = breite / spalten
        klein = ParagraphStyle("tz", parent=stil, fontSize=min(stil.fontSize, 9.5), leading=min(stil.leading, 12), spaceAfter=0)
        fett = ParagraphStyle("tzb", parent=klein, fontName=schriften()["fett"])
        daten, befehle = [], [("GRID", (0, 0), (-1, -1), 0.5, HELL), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                              ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
        belegt = set()
        for ri, r in enumerate(reihen):
            zeile, ci = [""] * spalten, 0
            for z in r:
                while (ri, ci) in belegt and ci < spalten:
                    ci += 1
                if ci >= spalten:
                    break
                cs = min(int(z[1].get("colspan", 1)), spalten - ci)
                rs = min(int(z[1].get("rowspan", 1)), len(reihen) - ri)
                zeile[ci] = self.bloecke(z, w * cs - 6, fett if z[0] == "th" else klein) or ""
                if z[0] == "th":
                    befehle.append(("BACKGROUND", (ci, ri), (ci + cs - 1, ri + rs - 1), colors.Color(0.93, 0.94, 0.96)))
                if cs > 1 or rs > 1:
                    befehle.append(("SPAN", (ci, ri), (ci + cs - 1, ri + rs - 1)))
                for a in range(ri, ri + rs):
                    for b in range(ci, ci + cs):
                        belegt.add((a, b))
                ci += cs
            daten.append(zeile)
        t = Table(daten, colWidths=[w] * spalten, splitInRow=1)
        t.setStyle(TableStyle(befehle))
        return [t, Spacer(1, 4)]

    def bildfluss(self, k, breite):
        m = fragen.BILD_URL.match(k[1].get("src", ""))
        z = self.bild(int(m.group(1))) if m else None
        if not z:
            return []
        daten, bp, hp = z
        if not bp or not hp:
            return []
        b = fragen.BREITE.search(k[1].get("style", ""))
        if b and b.group(2) == "%":
            w = breite * float(b.group(1)) / 100
        elif b:
            w = float(b.group(1)) * 0.75
        else:
            w = bp * 0.75                       # 96 dpi
        w = min(w, breite)
        h = w * hp / bp
        if h > 150 * mm:
            h = 150 * mm
            w = h * bp / hp
        try:
            bild = Image(io.BytesIO(daten), width=w, height=h)
        except Exception:
            return []
        bild.hAlign = "LEFT"
        return [bild, Spacer(1, 3)]


# --- Freiraum fuer Antworten ---

class Linien(Flowable):
    def __init__(self, anzahl, abstand=8 * mm):
        super().__init__()
        self.anzahl, self.abstand = anzahl, abstand

    def wrap(self, verf_breite, verf_hoehe):
        self.breite = verf_breite
        return verf_breite, self.anzahl * self.abstand + 2 * mm

    def split(self, verf_breite, verf_hoehe):
        passt = int((verf_hoehe - 2 * mm) // self.abstand)
        if passt <= 0:
            return []
        if passt >= self.anzahl:
            return [self]
        return [Linien(passt, self.abstand), Linien(self.anzahl - passt, self.abstand)]

    def draw(self):
        c = self.canv
        c.setStrokeColor(HELL)
        c.setLineWidth(0.5)
        for i in range(self.anzahl):
            y = (self.anzahl - i - 1) * self.abstand + 2 * mm
            c.line(0, y, self.breite, y)


class Kaestchen(Flowable):
    def __init__(self, hoehe_cm=None, hoehe=None):
        super().__init__()
        self.hoehe = hoehe if hoehe is not None else hoehe_cm * 10 * mm

    def split(self, verf_breite, verf_hoehe):
        passt = (verf_hoehe - 2 * mm) // (5 * mm) * 5 * mm
        if passt < 10 * mm:
            return []
        if passt >= self.hoehe:
            return [self]
        return [Kaestchen(hoehe=passt), Kaestchen(hoehe=self.hoehe - passt)]

    def wrap(self, verf_breite, verf_hoehe):
        self.breite = verf_breite - (verf_breite % (5 * mm))
        return verf_breite, self.hoehe + 2 * mm

    def draw(self):
        c = self.canv
        c.setStrokeColor(colors.Color(0.82, 0.86, 0.9))
        c.setLineWidth(0.3)
        y0 = 1 * mm
        x = 0
        while x <= self.breite + 0.1:
            c.line(x, y0, x, y0 + self.hoehe)
            x += 5 * mm
        y = 0
        while y <= self.hoehe + 0.1:
            c.line(0, y0 + y, self.breite, y0 + y)
            y += 5 * mm


def antwortplatz(wert):
    art, _, n = (wert or "eigenes").partition(":")
    n = int(n or 0)
    if art == "linien" and n:
        return [Spacer(1, 2 * mm), Linien(n)]
    if art == "kaestchen" and n:
        return [Spacer(1, 2 * mm), Kaestchen(n)]
    if art == "frei" and n:
        return [Spacer(1, n * 10 * mm)]
    return []


# --- Seiten mit Kopf und Fuss ---

def _leinwand(kopf):
    class Leinwand(rl_canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._seiten = []

        def showPage(self):
            self._seiten.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            n = len(self._seiten)
            for i, zustand in enumerate(self._seiten, 1):
                self.__dict__.update(zustand)
                kopf(self, i, n)
                super().showPage()
            super().save()
    return Leinwand


def _kopf_fuss(kd, blatt, unter=""):
    s = schriften()

    def zeichnen(c, nr, gesamt):
        b, h = c._pagesize
        c.saveState()
        oben = h - 13 * mm
        c.setFont(s["normal"], 10)
        c.setFillColor(colors.black)
        c.drawString(RAND_L, oben, kd["fach"])
        c.drawString(RAND_L + 35 * mm, oben, kd["klasse"])
        rechts = kd["titel"] + (" · Gruppe " + blatt["buchstabe"] if blatt["buchstabe"] else "") + (" · " + unter if unter else "")
        c.setFont(s["fett"], 10)
        c.drawRightString(b - RAND_R, oben, rechts)
        c.setFont(s["normal"], 10)
        y = oben - 6.5 * mm
        c.drawString(RAND_L, y, "Name:")
        if blatt["name"]:
            c.setFont(s["fett"], 10.5)
            c.drawString(RAND_L + 12 * mm, y, blatt["name"])
            c.setFont(s["normal"], 10)
        else:
            c.setStrokeColor(HELL)
            c.setLineWidth(0.5)
            c.line(RAND_L + 12 * mm, y - 1, RAND_L + 95 * mm, y - 1)
        c.drawRightString(b - RAND_R, y, kd["datum"])
        # Fuss: Farbband, Webadresse und Lehrkraft links, Seite in der Mitte, Logo rechts
        x = RAND_L
        breite, luecke = 38 * mm, 0.8 * mm
        teil = (breite - 3 * luecke) / 7
        for anteil, farbe in FARBBAND:
            c.setFillColor(farbe)
            c.rect(x, 15.5 * mm, anteil * teil, 1.0 * mm, stroke=0, fill=1)
            x += anteil * teil + luecke
        c.setFillColor(LEISE)
        c.setFont(s["normal"], 8)
        c.drawString(RAND_L, 11 * mm, "© %s · %s" % (kd["lehrkraft"], kd["web"]) if kd["web"] else "© " + kd["lehrkraft"])
        c.setFillColor(colors.black)
        c.setFont(s["normal"], 9)
        mitte = b / 2
        text_a, text_b, text_c, text_d = "Seite ", str(nr), " von ", str(gesamt)
        w = sum(c.stringWidth(t, s["fett"] if t in (text_b, text_d) and i % 2 else s["normal"], 9)
                for i, t in enumerate((text_a, text_b, text_c, text_d)))
        x = mitte - w / 2
        for i, t in enumerate((text_a, text_b, text_c, text_d)):
            f = s["fett"] if i % 2 else s["normal"]
            c.setFont(f, 9)
            c.drawString(x, 11 * mm, t)
            x += c.stringWidth(t, f, 9)
        if kd.get("logo"):
            try:
                bild = ImageReader(io.BytesIO(kd["logo"]))
                bp, hp = bild.getSize()
                hoehe = 10 * mm
                w = min(hoehe * bp / hp, 45 * mm)
                hoehe = w * hp / bp
                c.drawImage(bild, b - RAND_R - w, 8 * mm, w, hoehe, mask="auto")
            except Exception:
                pass
        c.restoreState()
    return zeichnen


def _dokument(puffer, seite):
    doc = BaseDocTemplate(puffer, pagesize=seite, leftMargin=RAND_L, rightMargin=RAND_R, topMargin=RAND_O, bottomMargin=RAND_U,
                          title="Klassenarbeit", author="Lehrerkalender MT")
    rahmen = Frame(RAND_L, RAND_U, seite[0] - RAND_L - RAND_R, seite[1] - RAND_O - RAND_U, id="f", leftPadding=0, rightPadding=0,
                   topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="s", frames=[rahmen])])
    return doc


# --- Bausteine ---

def _hochtief(markup, groesse):
    """Hoch-/Tiefstellung dezent (reportlab setzt sie sonst sehr weit nach unten)."""
    return markup.replace("<sub>", '<sub rise="%.1f">' % (groesse * 0.2))   # rise bei sub: nach unten


def _p(text, stil):
    return Paragraph(_hochtief(text, stil.fontSize), stil)


def deckblatt(st, kd, druck, summe):
    s = schriften()
    breite = A4[0] - RAND_L - RAND_R
    z = st["zelle"]
    f = st["fett"]

    def zwei(oben, unten):
        return [_p(esc(oben), z), _p(esc(unten), z)]
    hinweise = esc(druck["hinweise"]).replace("\n", "<br/>")
    # "Runden Sie auf 4 signifikante Stellen." wie in der Vorlage fett
    hinweise = re.sub(r"(auf )(\d+ (signifikante Stellen|Nachkommastellen))", r"\1<b>\2</b>", hinweise)
    kopf = [[zwei("Schuljahr", kd["schuljahr"]), zwei("Datum:", kd["datum"]), zwei("Fach:", kd["fach"]), zwei("Klasse:", kd["klasse"])],
            [_p("Lehrer", z), _p(esc(kd["lehrkraft"]), z), "", ""],
            [_p("Hinweise", z), _p("Bearbeitungszeit:", z), _p(esc(druck["zeit"]), z), ""],
            [_p("", z), _p("Hilfsmittel:", z), _p(esc(druck["hilfsmittel"]), z), ""],
            ["", _p(hinweise, z), "", ""]]
    t1 = Table(kopf, colWidths=[25 * mm, 50 * mm, 55 * mm, breite - 130 * mm])
    t1.setStyle(TableStyle([("GRID", (0, 0), (-1, 1), 0.6, LINIE), ("BOX", (0, 2), (-1, 4), 0.6, LINIE),
                            ("LINEAFTER", (0, 2), (0, 4), 0.6, LINIE), ("SPAN", (1, 1), (3, 1)), ("SPAN", (0, 2), (0, 4)),
                            ("SPAN", (2, 2), (3, 2)), ("SPAN", (2, 3), (3, 3)), ("SPAN", (1, 4), (3, 4)),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    bw = [30 * mm, 25 * mm, breite - 120 * mm, 30 * mm, 35 * mm]
    t2 = Table([[_p("Bewertung", z), "", "", "", ""],
                [_p(x, z) for x in ("Punkte", "Prozent", "Note", "Datum", "Unterschrift")],
                [_p("/%s P." % pruefungstest._fmt(summe), st["rechts"]), _p("%", st["rechts"]), "", "", ""]],
               colWidths=bw, rowHeights=[None, None, 11 * mm])
    t2.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, LINIE), ("SPAN", (0, 0), (-1, 0)), ("VALIGN", (0, 2), (-1, 2), "MIDDLE")]))
    nw = (breite - 25 * mm) / 7
    t3 = Table([[_p("Notenspiegel", z)] + [""] * 7, [_p("Note", z)] + [_p(x, st["mitte"]) for x in ("1", "2", "3", "4", "5", "6", "Ø")],
                [_p("Anzahl", z)] + [""] * 7], colWidths=[25 * mm] + [nw] * 7, rowHeights=[None, None, 9 * mm])
    t3.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, LINIE), ("SPAN", (0, 0), (-1, 0))]))
    teile = [t1, Spacer(1, 9 * mm), t2, Spacer(1, 9 * mm), t3]
    if druck["betrieb"]:
        t4 = Table([[_p("Kenntnisnahme des Betriebes", z)], [""], [_p("Datum, Unterschrift, Stempel", z)]],
                   colWidths=[105 * mm], rowHeights=[None, 34 * mm, None])
        t4.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, LINIE)]))
        t4.hAlign = "LEFT"
        teile += [Spacer(1, 12 * mm), t4]
    return teile + [PageBreak()]


NR, BU, SOLL, IST = 12 * mm, 7 * mm, 17 * mm, 17 * mm     # Nr | a) | Aufgabe | Punkte soll | Punkte ist


def _zerlegen(fluss):
    """Bloecke so klein machen, dass eine Tabelle zwischen ihren Zeilen umbrechen kann (Linien einzeln, Kaestchen je cm)."""
    aus = []
    for f in fluss:
        if isinstance(f, Linien):
            aus += [Linien(1, f.abstand) for _ in range(f.anzahl)]
        elif isinstance(f, Kaestchen):
            rest = f.hoehe
            while rest > 0.1:
                aus.append(Kaestchen(hoehe=min(10 * mm, rest)))
                rest -= 10 * mm
        else:
            aus.append(f)
    return aus


THEMA_GRAU = colors.Color(0.93, 0.95, 0.98)


def _thema_titel(text, laenge=90):
    """Kurzer Titel eines Themas fuer die Folgeseite: erste Zeile des Ausgangstextes ohne Auszeichnung."""
    roh = re.sub(r"<(br|/p|/div|/li|/h\d)[^>]*>", "\n", text or "", flags=re.I)
    roh = html.unescape(re.sub(r"<[^>]+>", "", roh))
    zeile = next((z.strip() for z in roh.split("\n") if z.strip()), "")
    return zeile if len(zeile) <= laenge else zeile[:laenge - 1].rstrip() + "…"


def thema_kopf(st, wandler, text, breite):
    """Graue Thema-Zeile ueber dem Spaltenkopf: "Thema" und der Ausgangstext (mit Bildern)."""
    innen = _zerlegen(wandler(text, breite - 8)) or [_p("", st["p"])]
    daten = [[_p("<b>Thema</b>", ParagraphStyle("th", parent=st["p"], fontSize=12, leading=14, spaceAfter=0))]] + [[f] for f in innen]
    t = Table(daten, colWidths=[breite])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, LINIE), ("BACKGROUND", (0, 0), (-1, -1), THEMA_GRAU),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, 0), 3), ("TOPPADDING", (0, 1), (-1, 1), 2), ("BOTTOMPADDING", (0, -1), (-1, -1), 4)]))
    return t


def thema_weiter(st, text, breite):
    """Thema-Zeile auf der Folgeseite: nur der Titel mit "(Fortsetzung)"."""
    titel = _thema_titel(text)
    t = Table([[_p("<b>Thema</b>" + (": " + esc(titel) if titel else "") + " <i>(Fortsetzung)</i>", st["zelle"])]], colWidths=[breite])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, LINIE), ("BACKGROUND", (0, 0), (-1, -1), THEMA_GRAU),
                           ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _spalten(breite):
    return [NR, BU, breite - NR - BU - SOLL - IST, SOLL, IST]


def spaltenkopf(st, breite):
    t = Table([[_p("Nr", st["kopf"]), _p("Aufgabe", st["kopf"]), "", _p("Punkte soll", st["kopf"]), _p("Punkte ist", st["kopf"])]],
              colWidths=_spalten(breite))
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, LINIE), ("SPAN", (1, 0), (2, 0)), ("LINEAFTER", (0, 0), (0, 0), 0.6, LINIE),
                           ("LINEAFTER", (2, 0), (3, 0), 0.6, LINIE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


class ThemaTabelle(Flowable):
    """Ein Thema (oder die Aufgaben vor dem ersten Thema) als eine Tabelle: Thema-Zeile, Spaltenkopf, Aufgaben.
    Umgebrochen wird nur zwischen zwei Aufgaben; passt die naechste Aufgabe nicht mehr ganz auf die Seite, beginnt sie
    auf der naechsten, dort oben "Thema: … (Fortsetzung)" und der Spaltenkopf. Die Thema-Zeile steht nie allein unten.
    Nur eine Aufgabe, die hoeher als eine ganze Seite ist, wird geteilt."""

    def __init__(self, kopf, kopf_weiter, spaltenkopf, aufgaben, seite_h, weiter=False):
        Flowable.__init__(self)
        self.kopf, self.kopf_weiter, self.spaltenkopf = kopf, kopf_weiter, spaltenkopf
        self.aufgaben, self.seite_h, self.weiter = aufgaben, seite_h, weiter

    def _oben(self):
        k = self.kopf_weiter if self.weiter else self.kopf
        return ([k] if k is not None else []) + [self.spaltenkopf]

    def _neu(self, aufgaben, weiter):
        return ThemaTabelle(self.kopf, self.kopf_weiter, self.spaltenkopf, aufgaben, self.seite_h, weiter)

    def wrap(self, aW, aH):
        self._teile = self._oben() + self.aufgaben
        self._hoehen = [t.wrap(aW, 1e7)[1] for t in self._teile]
        self.width, self.height = aW, sum(self._hoehen)
        return self.width, self.height

    def draw(self):
        y = self.height
        for t, h in zip(self._teile, self._hoehen):
            y -= h
            t.drawOn(self.canv, 0, y)

    def split(self, aW, aH):
        platz = aH - sum(t.wrap(aW, 1e7)[1] for t in self._oben())
        n, summe = 0, 0
        for t in self.aufgaben:
            h = t.wrap(aW, 1e7)[1]
            if summe + h > platz + 0.01:
                break
            summe += h
            n += 1
        if n == len(self.aufgaben):
            return [self]
        if n:
            return [self._neu(self.aufgaben[:n], self.weiter), self._neu(self.aufgaben[n:], True)]
        if aH < self.seite_h - 1:
            return []      # nicht am Seitenanfang: das Ganze beginnt auf der naechsten Seite
        # Am Seitenanfang passt nicht einmal die erste Aufgabe: nur dann wird sie geteilt
        teile = self.aufgaben[0].split(aW, platz) if platz > 20 else []
        if len(teile) >= 2:
            return [self._neu([teile[0]], self.weiter), self._neu(list(teile[1:]) + self.aufgaben[1:], True)]
        if self.kopf is not None and not self.weiter:
            return [self._neu([], False), self._neu(self.aufgaben, True)]   # sehr langer Ausgangstext: Thema allein
        return []


def _mc(st, wandler, t, reihe, breite):
    """Antworten einer Multiple-Choice-Teilaufgabe: je Antwort eine kleine Tabelle (Kaestchen, Zeichen, Text)."""
    s = schriften()
    d = t["daten"]
    zeichen = s["kasten"]   # immer dasselbe Kaestchen: das Zeichen darf nicht verraten, ob eine oder mehrere Antworten richtig sind
    aus = [Spacer(1, 1.5 * mm)]
    for pos, i in enumerate(reihe):
        a = d["antworten"][i]
        nr = pruefungstest._mc_zeichen(d.get("nummerierung", "abc"), pos)
        innen = wandler(a["text"], breite - 14 * mm, st["zelle"]) or [_p("", st["zelle"])]
        tab = Table([[_p('<font name="%s">%s</font>' % (s["symbol"], zeichen), st["zelle"]), _p(nr, st["zelle"]), innen]],
                    colWidths=[6 * mm, 8 * mm, breite - 14 * mm])
        tab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                 ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        aus.append(tab)
    return aus


WF = 14 * mm      # Spaltenbreite wahr / falsch


def _wf(st, wandler, t, breite, kopf):
    """Wahr/Falsch: Aussage | ☐ wahr | ☐ falsch. Folgen mehrere Aussagen aufeinander, hat nur die erste den Spaltenkopf:
    untereinander wirken sie wie eine Tabelle, die Punkte bleiben je Aussage."""
    s = schriften()
    kasten = _p('<font name="%s">%s</font>' % (s["symbol"], s["kasten"]), st["mitte"])
    zeilen = [[_p("Aussage", st["leise"]), _p("wahr", st["kopf"]), _p("falsch", st["kopf"])]] if kopf else []
    zeilen.append([wandler(t["text"], breite - 2 * WF - 2, st["zelle"]) or [_p("", st["zelle"])], kasten, kasten])
    tab = Table(zeilen, colWidths=[breite - 2 * WF, WF, WF])
    stil = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    if kopf:
        stil.append(("LINEBELOW", (0, 0), (-1, 0), 0.4, HELL))
    tab.setStyle(TableStyle(stil))
    return [tab]


def _zuordnung(st, wandler, t, rechts, breite):
    """Zuordnung: links die Fragen mit Kaestchen fuer den Buchstaben, rechts die Antworten a), b), … (gemischt)."""
    d = t["daten"]
    paare = d.get("paare", [])
    lb = breite * 0.58
    sp = [7 * mm, lb - 7 * mm - 9 * mm - 5 * mm, 9 * mm, 5 * mm, 7 * mm, breite - lb - 7 * mm]
    zeilen, stil = [], [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    for i in range(max(len(paare), len(rechts))):
        z = ["", "", "", ""]
        if i < len(paare):
            kasten = Table([[""]], colWidths=[8 * mm], rowHeights=[6.5 * mm])
            kasten.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.7, LINIE)]))
            z = [_p("%d." % (i + 1), st["zelle"]), wandler(paare[i]["frage"], sp[1] - 4, st["zelle"]) or [_p("", st["zelle"])], kasten, ""]
        z += [_p("%s)" % pruefungstest.wahl_zeichen(i), st["zelle"]), _p(mit_latex(esc(rechts[i])), st["zelle"])] if i < len(rechts) else ["", ""]
        zeilen.append(z)
    tab = Table(zeilen, colWidths=sp)
    tab.setStyle(TableStyle(stil))
    return [Spacer(1, 1 * mm), _p("Tragen Sie den passenden Buchstaben in das Kästchen ein.", st["leise"]), Spacer(1, 1 * mm), tab]


def _anordnung(st, wandler, t, reihe, breite):
    """Anordnung: Elemente gemischt untereinander, davor ein Kaestchen fuer die Nummer der richtigen Reihenfolge."""
    elemente = t["daten"].get("elemente", [])
    zeilen = []
    for i in reihe:
        kasten = Table([[""]], colWidths=[8 * mm], rowHeights=[6.5 * mm])
        kasten.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.7, LINIE)]))
        zeilen.append([kasten, wandler(elemente[i], breite - 13 * mm, st["zelle"]) or [_p("", st["zelle"])]])
    tab = Table(zeilen, colWidths=[13 * mm, breite - 13 * mm])
    tab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                             ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    return [Spacer(1, 1 * mm), _p("Tragen Sie die richtige Reihenfolge (1, 2, 3 …) in die Kästchen ein.",
                                  st["leise"]), Spacer(1, 1 * mm), tab]


class BildZiele(Flowable):
    """Bild beschriften: Hintergrundbild mit 8-mm-Kaestchen an der linken oberen Ecke jedes Zielfelds, weiss hinterlegt.
    kaesten = [(x, y, zeichen, begriff)] mit x/y als Anteil am Bild; zeichen/begriff nur auf dem Loesungsblatt."""
    KASTEN = 8 * mm

    def __init__(self, daten, bp, hp, kaesten, breite):
        super().__init__()
        self.daten, self.kaesten = daten, kaesten
        self.w = min(breite, bp * 0.75, 170 * mm)
        self.h = self.w * hp / bp
        if self.h > 150 * mm:
            self.h = 150 * mm
            self.w = self.h * bp / hp

    def wrap(self, verf_breite, verf_hoehe):
        return self.w, self.h + 2 * mm

    def draw(self):
        c, k = self.canv, self.KASTEN
        y0 = 2 * mm
        c.drawImage(ImageReader(io.BytesIO(self.daten)), 0, y0, self.w, self.h, mask="auto")
        c.setStrokeColor(HELL)
        c.setLineWidth(0.4)
        c.rect(0, y0, self.w, self.h)
        s = schriften()
        for x, y, zeichen, begriff in self.kaesten:
            kx = min(max(0, x * self.w), self.w - k)
            ky = y0 + self.h - min(max(0, y * self.h), self.h - k) - k
            c.setFillColor(colors.white)
            c.setStrokeColor(LINIE)
            c.setLineWidth(0.9)
            c.rect(kx, ky, k, k, fill=1, stroke=1)
            if zeichen:
                c.setFillColor(BLAU)
                c.setFont(s["fett"], 11)
                c.drawCentredString(kx + k / 2, ky + k / 2 - 3.8, zeichen)
            if begriff:
                c.setFont(s["fett"], 8.5)
                tw = c.stringWidth(begriff, s["fett"], 8.5)
                bx = kx + k + 1.2 * mm if kx + k + 1.5 * mm + tw <= self.w else max(0, kx - 1.2 * mm - tw)
                c.setFillColor(colors.Color(1, 1, 1, alpha=0.85))
                c.rect(bx - 0.6 * mm, ky + k / 2 - 2.2 * mm, tw + 1.2 * mm, 4.4 * mm, fill=1, stroke=0)
                c.setFillColor(BLAU)
                c.drawString(bx, ky + k / 2 - 3, begriff)


def bildziel_fluss(st, wandler, t, reihe, breite, loesung=None):
    """Bild beschriften auf Papier: Bild mit Kaestchen, darunter die Begriffe a), b), … (gemischt, Bilder klein)."""
    d = t["daten"]
    z = wandler.bild(d.get("bild")) if d.get("bild") else None
    if not z or not z[1] or not z[2]:
        return [_p("(Bild fehlt)", st["leise"])]
    if loesung is not None:
        return [Spacer(1, 1 * mm), BildZiele(z[0], z[1], z[2], loesung, breite)]
    fluss = [Spacer(1, 1 * mm), _p("Tragen Sie den Buchstaben des passenden Begriffs in das Kästchen ein.", st["leise"]), Spacer(1, 1 * mm),
             BildZiele(z[0], z[1], z[2], [(x["x"], x["y"], "", "") for x in d.get("ziele", [])], breite), Spacer(1, 2 * mm)]
    elemente = d.get("elemente", [])
    reihe = reihe if reihe is not None else list(range(len(elemente)))
    spalten = 3
    sb = breite / spalten
    zellen = []
    for pos, i in enumerate(reihe):
        e = elemente[i]
        inhalt = None
        if e.get("bild"):
            b = wandler.bild(e["bild"])
            if b and b[1] and b[2]:
                h = min(12 * mm, b[2] * 0.75)
                w = h * b[1] / b[2]
                if w > sb - 10 * mm:
                    w = sb - 10 * mm
                    h = w * b[2] / b[1]
                try:
                    inhalt = Image(io.BytesIO(b[0]), width=w, height=h)
                    inhalt.hAlign = "LEFT"
                except Exception:
                    inhalt = None
        if inhalt is None:
            inhalt = _p(mit_latex(esc(e.get("text") or "(Bild)")), st["zelle"])
        zellen.append(Table([[_p("<b>%s)</b>" % pruefungstest.wahl_zeichen(pos), st["zelle"]), inhalt]], colWidths=[7 * mm, sb - 9 * mm],
                            style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                   ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    zeilen = [zellen[i:i + spalten] + [""] * (spalten - len(zellen[i:i + spalten])) for i in range(0, len(zellen), spalten)]
    if zeilen:
        tab = Table(zeilen, colWidths=[sb] * spalten)
        tab.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.7, LINIE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        fluss.append(tab)
    return fluss


def _luecken_text(t, wahl):
    """Text eines Lueckentexts fuer Papier: Ziehen -> nummerierte Luecken (1) ______; Auswahl -> ( Stern / Dreieck / Reihe )."""
    d = t["daten"]
    gruppen = d.get("gruppen") or []
    zaehler = iter(range(10 ** 6))

    def ersetzen(m):
        i = next(zaehler)
        if d.get("darstellung") == "ziehen":
            return "<b>(%d)</b>&nbsp;%s" % (i + 1, "_" * 16)
        g = gruppen[i] if i < len(gruppen) else 1
        return "<b>(</b>&nbsp;%s&nbsp;<b>)</b>" % "&nbsp;/ ".join(html.escape(w, quote=False) for w, x in wahl if x == g)
    return fragen.LUECKE.sub(ersetzen, t["text"] or "")


def _wortkasten(st, t, wahl, breite):
    """Woerter zum Einsetzen (Ziehen) unter dem Text, umrahmt."""
    woerter = []
    for w, _ in wahl:
        if w not in woerter:
            woerter.append(w)
    zeile = "&nbsp;&nbsp;&nbsp;·&nbsp;&nbsp;&nbsp; ".join(mit_latex(esc(w)) for w in woerter)
    innen = [_p("Wörter für die Lücken" + (" (auch mehrfach verwendbar)" if t["daten"].get("unbegrenzt") else "") + ":", st["leise"]),
             _p(zeile, st["zelle"])]
    tab = Table([[innen]], colWidths=[breite])
    tab.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.7, LINIE), ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return [Spacer(1, 2 * mm), tab]


def _teil_inhalt(st, wandler, t, breite, antwort, reihe, lauf=None):
    lauf = {} if lauf is None else lauf
    if t["typ"] == "wahrfalsch":
        teile = _wf(st, wandler, t, breite, not lauf.get("wf"))
    elif t["typ"] == "lueckentext":
        wahl = reihe if reihe is not None else pruefungstest.wahl_liste(t)
        teile = wandler(_luecken_text(t, wahl), breite) or []
        if t["daten"].get("darstellung") == "ziehen":
            teile += _wortkasten(st, t, wahl, breite)
        else:
            teile.append(_p("Unterstreichen Sie in jeder Klammer das richtige Wort.", st["leise"]))
    else:
        teile = wandler(t["text"], breite) or []
    if t["typ"] == "multichoice" or (t["typ"] == "berechnet" and "auswahl" in t["daten"]):
        teile += _mc(st, wandler, t, reihe or list(range(len(t["daten"].get("antworten", [])))), breite)
    elif t["typ"] == "bildziel":
        teile += bildziel_fluss(st, wandler, t, reihe, breite)
    elif t["typ"] == "anordnung":
        teile += _anordnung(st, wandler, t, reihe if reihe is not None else pruefungstest.reihe(0, t, {"mischen": False}, 0), breite)
    elif t["typ"] == "zuordnung":
        teile += _zuordnung(st, wandler, t, reihe if reihe is not None else pruefungstest.wahl_liste(t), breite)
    lauf["wf"] = t["typ"] == "wahrfalsch"
    teile += antwortplatz(antwort)
    return _zerlegen(teile) or [_p("", st["zelle"])]


def aufgabe_tabelle(st, wandler, a, nr, breite, antworten, druck, reihen, lauf=None):
    """Zeilen einer Aufgabe in der Thema-Tabelle (Nr | Aufgabe | Punkte soll | Punkte ist), ohne Spaltenkopf. Jeder Block
    (Absatz, Bild, Antwortzeile …) ist eine eigene Tabellenzeile ohne Linie dazwischen: so laesst sich eine Aufgabe, die
    hoeher als eine Seite ist, notfalls doch teilen (siehe ThemaTabelle)."""
    spalten = _spalten(breite)
    inhalt = spalten[2]
    daten = []
    befehle = [("LINEAFTER", (0, 0), (0, -1), 0.6, LINIE), ("LINEAFTER", (2, 0), (3, -1), 0.6, LINIE)]
    nr_text = _p(str(nr) if nr else "", st["zelle"])

    def bloecke(fluss, buchst, punkte, breit):
        nonlocal nr_text
        erste = len(daten)
        for k, f in enumerate(fluss):
            zeile = len(daten)
            if breit:
                daten.append([nr_text if k == 0 else "", f, "", punkte if k == 0 else "", ""])
                befehle.append(("SPAN", (1, zeile), (2, zeile)))
            else:
                daten.append([nr_text if k == 0 else "", buchst if k == 0 else "", f, punkte if k == 0 else "", ""])
            nr_text = nr_text if k < 0 else ""
        befehle.append(("TOPPADDING", (0, erste), (-1, erste), 4))
        befehle.append(("BOTTOMPADDING", (0, len(daten) - 1), (-1, len(daten) - 1), 3))

    lauf = {} if lauf is None else lauf     # lauf["wf"]: die Zeile davor war eine Wahr/Falsch-Aussage (dann ohne Spaltenkopf)
    if a["text"] or not a["teile"]:
        bloecke(_zerlegen(wandler(a["text"], inhalt + BU - 8)) or [_p("", st["zelle"])], "", "", True)
        lauf["wf"] = False
    mehr = len(a["teile"]) > 1
    for j, t in enumerate(a["teile"], 1):
        antwort = antworten.get(str(t["id"])) or druck["antwort"]
        punkte = _p("%s P." % pruefungstest._fmt(t["punkte"]), st["zelle"]) if t["punkte"] else ""
        if mehr:
            bloecke(_teil_inhalt(st, wandler, t, inhalt - 8, antwort, reihen.get(t["id"]), lauf), _p(buchstabe(j) + ")", st["zelle"]), punkte, False)
        else:
            bloecke(_teil_inhalt(st, wandler, t, inhalt + BU - 8, antwort, reihen.get(t["id"]), lauf), "", punkte, True)
    tab = Table(daten, colWidths=spalten, splitInRow=1)
    tab.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, LINIE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                             ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                             ("LINEBELOW", (0, "splitlast"), (-1, "splitlast"), 0.8, LINIE),
                             ("LINEABOVE", (0, "splitfirst"), (-1, "splitfirst"), 0.8, LINIE)] + befehle))
    return tab


buchstabe = pruefungstest.buchstabe


def _bild_laden(con):
    cache = {}

    def bild(bid):
        if bid not in cache:
            z = con.execute("SELECT daten, breite, hoehe FROM aufgabe_bild WHERE id = ?", (bid,)).fetchone()
            cache[bid] = (z["daten"], z["breite"], z["hoehe"]) if z else None
        return cache[bid]
    return bild


def _satz(druck, a, blatt):
    n = pruefungstest._saetze(a)
    return (druck["satz"] - 1 + blatt["offset"]) % n if n else 0


def test_blatt(con, st, bild, blatt, p, druck, aufgaben, eintraege, kd):
    breite = A4[0] - RAND_L - RAND_R
    summe = sum(t["punkte"] for e in eintraege if e["art"] == "aufgabe" for t in aufgaben[e["aufgabe_id"]]["teile"])
    fluss = deckblatt(st, kd, druck, summe) if druck["deckblatt"] else []
    seite_h = A4[1] - RAND_O - RAND_U
    nr = 0
    for g in (pruefungstest._anordnung(p["id"], eintraege, druck, blatt["v"])):
        kopf = kopf_weiter = None
        if g["thema"]:
            if druck["thema_seite"] and fluss and not isinstance(fluss[-1], PageBreak):
                fluss.append(PageBreak())
            text = g["thema"].get("text", "")
            kopf, kopf_weiter = thema_kopf(st, Wandler(st, bild), text, breite), thema_weiter(st, text, breite)
        zeilen, lauf = [], {}
        for i in g["eintraege"]:
            e = eintraege[i]
            a = aufgaben[e["aufgabe_id"]]
            werte, texte = pruefungstest._werte(a, _satz(druck, a, blatt), e.get("werte"))
            a = pruefungstest.mit_auswahl(pruefungstest.mit_ersatz(a, werte), werte)
            if a["teile"]:
                nr += 1
            reihen = {t["id"]: pruefungstest.reihe(p["id"], t, druck, blatt["v"]) for t in a["teile"]}
            zeilen.append(aufgabe_tabelle(st, Wandler(st, bild, texte), a, nr if a["teile"] else None, breite, e.get("antwort") or {},
                                          druck, reihen, lauf))
        fluss += [ThemaTabelle(kopf, kopf_weiter, spaltenkopf(st, breite), zeilen, seite_h), Spacer(1, 5 * mm)]
    return fluss


def loesung_blatt(con, st, bild, blatt, p, druck, aufgaben, eintraege, kd, keys):
    breite = A4[0] - RAND_L - RAND_R
    fluss = [_p("Lösung" + (" · Gruppe " + blatt["buchstabe"] if blatt["buchstabe"] else ""), st["titel"])]
    if blatt["buchstabe"]:
        fluss.append(_p(esc("Wertesatz je Aufgabe und Reihenfolge dieser Gruppe. „Bewertung“ nennt die Spalte in der Bewertungstabelle "
                            "(Aufgabe in Grundreihenfolge)."), st["leise"]))
    fluss.append(Spacer(1, 3 * mm))
    grund = pruefungstest._nummern(eintraege, aufgaben)
    nr = 0
    spalten = [12 * mm, breite - 12 * mm - 17 * mm - 38 * mm, 17 * mm, 38 * mm]
    for g in pruefungstest._anordnung(p["id"], eintraege, druck, blatt["v"]):
        for i in g["eintraege"]:
            e = eintraege[i]
            a = aufgaben[e["aufgabe_id"]]
            if not a["teile"]:
                continue
            nr += 1
            satz = _satz(druck, a, blatt)
            werte, texte = pruefungstest._werte(a, satz, e.get("werte"))
            env, fehler, baeume = pruefungstest._rechnen(a, werte)
            wandler = Wandler(st, bild, texte)
            titel = "<b>%d · %s</b>" % (nr, esc(a["name"]))
            if e.get("werte"):
                titel += '  <font color="#5d6779" size="9">eigene Werte: %s</font>' % esc(", ".join("%s = %s" % (k, v) for k, v in texte.items()))
            elif pruefungstest._saetze(a):
                titel += '  <font color="#5d6779" size="9">Wertesatz %d: %s</font>' % (
                    satz + 1, esc(", ".join("%s = %s" % (k, v) for k, v in texte.items())))
            daten = [[_p(titel, st["zelle"]), "", "", ""],
                     [_p(x, st["kopf"]) for x in ("Nr", "Lösung", "Punkte", "Bewertung")]]
            mehr = len(a["teile"]) > 1
            for j, t in enumerate(a["teile"], 1):
                l = pruefungstest.loesung(a, t, env, fehler, baeume, texte, pruefungstest.reihe(p["id"], t, druck, blatt["v"]))
                inhalt = [_p(formel_markup(z) if t["typ"] == "berechnet" else mit_latex(esc(z)), st["zelle"]) for z in l["zeilen"]]
                if l["html"]:
                    inhalt += wandler(l["html"], spalten[1] - 8, st["zelle"])
                if l.get("bild"):
                    inhalt += bildziel_fluss(st, wandler, t, None, spalten[1] - 8, l["bild"][1])
                if l["hinweis"]:
                    inhalt.append(_p("<b>%s</b>" % esc(l["hinweis"]), st["zelle"]))
                if not inhalt:
                    inhalt = [_p("–", st["zelle"])]
                key = (keys or {}).get("%d:%d" % (a["id"], t["id"]))
                bewertung = "%d%s" % (grund.get(i, 0), buchstabe(j) if mehr else "") if key and t["punkte"] > 0 else ""
                daten.append([_p("%d%s" % (nr, buchstabe(j) if mehr else ""), st["zelle"]), inhalt,
                              _p("%s P." % pruefungstest._fmt(t["punkte"]), st["zelle"]), _p(esc(bewertung), st["zelle"])])
            tab = Table(daten, colWidths=spalten, repeatRows=2, splitInRow=1)
            tab.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, LINIE), ("SPAN", (0, 0), (-1, 0)),
                                     ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.93, 0.95, 0.98)),
                                     ("LINEBELOW", (0, 0), (-1, 1), 0.6, LINIE), ("LINEBELOW", (0, 2), (-1, -2), 0.3, HELL),
                                     ("LINEAFTER", (0, 1), (2, -1), 0.6, LINIE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                     ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
            fluss += [CondPageBreak(35 * mm), tab, Spacer(1, 4 * mm)]
    return fluss


def liste_blatt(st, blaetter, p, druck, aufgaben, eintraege):
    """Loesungsliste: je Schueler die Ergebnisse seiner Werte (Spalten in Grundreihenfolge)."""
    breite = landscape(A4)[0] - RAND_L - RAND_R
    grund = pruefungstest._nummern(eintraege, aufgaben)
    spalten = []
    for i, e in enumerate(eintraege):
        if e["art"] != "aufgabe" or i not in grund:
            continue
        a = aufgaben[e["aufgabe_id"]]
        for j, t in enumerate(a["teile"], 1):
            if t["typ"] in ("berechnet", "numerisch", "multichoice", "zuordnung", "anordnung", "bildziel"):
                spalten.append((a, t, "%d%s" % (grund[i], buchstabe(j) if len(a["teile"]) > 1 else ""), e.get("werte")))
    if not spalten:
        return [_p("Der Test hat keine Aufgaben mit Ergebnissen (berechnet, numerisch, Multiple Choice, Zuordnung, Anordnung oder Bild beschriften).", st["p"])]
    klein = ParagraphStyle("lz", parent=st["zelle"], fontSize=8.5, leading=10.5)
    fett = ParagraphStyle("lzb", parent=klein, fontName=schriften()["fett"])
    fluss = [_p("Lösungsliste je Person", st["titel"]),
             _p(esc("Spalten = Aufgaben in der Grundreihenfolge (wie in der Bewertungstabelle). Werte gerundet wie in Moodle."), st["leise"]),
             Spacer(1, 3 * mm)]
    je = 9
    for start in range(0, len(spalten), je):
        stueck = spalten[start:start + je]
        daten = [[_p("Name", fett), _p("Gr.", fett)] + [_p(esc(s[2]), fett) for s in stueck]]
        for blatt in blaetter:
            zeile = [_p(esc(blatt["name"]), klein), _p(blatt["buchstabe"] or "–", klein)]
            for a, t, _, eigene in stueck:
                satz = _satz(druck, a, blatt)
                werte, texte = pruefungstest._werte(a, satz, eigene)
                env, fehler, baeume = pruefungstest._rechnen(a, werte)
                l = pruefungstest.loesung(a, t, env, fehler, baeume, texte, pruefungstest.reihe(p["id"], t, druck, blatt["v"]))
                zeile.append(_p(formel_markup(l["kurz"]) if l["kurz"] else "–", klein))
            daten.append(zeile)
        rest = breite - 55 * mm - 10 * mm
        tab = Table(daten, colWidths=[55 * mm, 10 * mm] + [rest / len(stueck)] * len(stueck), repeatRows=1)
        tab.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, HELL), ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.93, 0.95, 0.98)),
                                 ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.Color(0.97, 0.97, 0.97)])]))
        fluss += [tab, Spacer(1, 6 * mm)]
    return fluss


def _bauen(fluss, kd, blatt, seite=A4, unter=""):
    puffer = io.BytesIO()
    doc = _dokument(puffer, seite)
    doc.build(fluss, canvasmaker=_leinwand(_kopf_fuss(kd, blatt, unter)))
    return puffer.getvalue()


def erzeugen(con, art, blaetter, p, t, druck, aufgaben, eintraege, kd):
    st = stile()
    bild = _bild_laden(con)
    if art == "liste":
        leer = {"v": 0, "buchstabe": "", "name": "", "offset": 0}
        return _bauen(liste_blatt(st, blaetter, p, druck, aufgaben, eintraege), dict(kd, titel=kd["titel"] + " · Lösungsliste"),
                      dict(leer, name="—"), landscape(A4))
    teile = []
    for blatt in blaetter:
        if art == "loesung":
            fluss = loesung_blatt(con, st, bild, blatt, p, druck, aufgaben, eintraege, kd, t.get("keys"))
            teile.append(_bauen(fluss, kd, dict(blatt, name="Lösung"), unter=""))
        else:
            teile.append(_bauen(test_blatt(con, st, bild, blatt, p, druck, aufgaben, eintraege, kd), kd, blatt))
    if len(teile) == 1:
        return teile[0]
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    for inhalt in teile:
        for seite in PdfReader(io.BytesIO(inhalt)).pages:
            w.add_page(seite)
    aus = io.BytesIO()
    w.write(aus)
    return aus.getvalue()
