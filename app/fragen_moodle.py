"""Moodle-XML fuer die Fragensammlung (0.34.0): einlesen (Export aus einer Moodle-Fragensammlung) und ausgeben.

Einlesen: Kategorien kommen als Pseudo-Fragen <question type="category"> mit Pfaden wie
"$course$/top/Lernfeld 09/Sensortechnik". Das Segment "Lernfeld 09" (auch "LF 9", "Modul 3") bestimmt das Lernfeld
im gewaehlten Bildungsgang, die Segmente darunter werden Kategorien. Mehrteilige Aufgaben werden erkannt wie man sie in
Moodle baut: eine Beschreibung "X Beschreibung" und Fragen "X A", "X B", ... in derselben Kategorie.
Bilder (Base64 in <file>) landen in der Sammlung; grosse Bilder verkleinert danach der Browser.
Einheiten in LaTeX ($$\\mu$$A, $$k\\Omega$$) werden zu einfachen Zeichen (µA, kΩ), weil das Auswahlmenue in Moodle keine
Formeln darstellt.

Ausgeben: dieselbe Struktur zurueck (Kategorie-Pfade, Bilder als @@PLUGINFILE@@, Einheiten, Toleranzen). Relative
Toleranzen numerischer Fragen werden in die absolute Toleranz umgerechnet, die Moodle dort erwartet.
"""
import base64
import decimal
import hashlib
import html
import itertools
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET

from . import db, formel, fragen
from .fragen import FragenFehler, natuerlich

MAX_XML = 30 * 1024 * 1024
LF_SEGMENT = re.compile(r"^(?:Lernfeld|LF|Modul)\s*0*([0-9]+[a-zA-Z]?)\b", re.I)
STANDARD_SEGMENT = re.compile(r"^(Standard für|Default for|Voreinstellung für)\b", re.I)
BESCHREIBUNG = re.compile(r"\s*[-–:]?\s*(Beschreibung|Ausgangssituation|Einleitung|Situation)$", re.I)
GROSS = 400 * 1024
MOODLE_TYPEN = {"multichoice": "Multiple Choice", "numerical": "Numerisch", "essay": "Freitext", "description": "Beschreibung",
                "calculated": "Berechnet", "calculatedsimple": "Berechnet (einfach)", "calculatedmulti": "Berechnet (Multiple Choice)",
                "truefalse": "Wahr/Falsch", "shortanswer": "Kurzantwort", "match": "Zuordnung", "multianswer": "Lückentext (Cloze)",
                "ordering": "Anordnung", "ddwtos": "Drag-and-Drop in Text", "gapselect": "Lückentext-Auswahl",
                "ddimageortext": "Drag-and-Drop auf Bild", "ddmarker": "Drag-and-Drop-Markierungen", "randomsamatch": "Zufällige Kurzantwort-Zuordnung"}
LATEX_ZEICHEN = [(r"\Omega", "Ω"), (r"\omega", "ω"), (r"\mu", "µ"), (r"\cdot", "·"), (r"\circ", "°"), (r"\degree", "°"),
                 (r"\%", "%"), (r"\,", ""), (r"\;", ""), (r"\ ", "")]


# --- Einlesen ---

def _xml(text):
    if not isinstance(text, str) or not text.strip():
        raise FragenFehler("Keine Datei übertragen.")
    if len(text) > MAX_XML:
        raise FragenFehler("Die Datei ist zu groß.")
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise FragenFehler("Die Datei enthält nicht erlaubte Angaben (DOCTYPE).")
    try:
        wurzel = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as f:
        raise FragenFehler("Das ist keine lesbare XML-Datei (%s)." % f)
    if wurzel.tag != "quiz":
        raise FragenFehler("Das ist kein Moodle-XML-Export (es fehlt <quiz>). In Moodle: Fragensammlung → Export → „Moodle-XML-Format“.")
    return wurzel


def _text(el, pfad, vorgabe=""):
    x = el.find(pfad)
    if x is None:
        return vorgabe
    t = x.find("text")
    return ((t.text if t is not None else x.text) or "").strip()


def _wahr(text, vorgabe=False):
    t = (text or "").strip().lower()
    return vorgabe if not t else t in ("true", "1", "yes")


ORDNUNG_BEWERTUNG = {"-1": "ALL_OR_NOTHING", "0": "ABSOLUTE_POSITION", "1": "RELATIVE_NEXT_EXCLUDE_LAST", "2": "RELATIVE_NEXT_INCLUDE_LAST",
                     "3": "RELATIVE_ONE_PREVIOUS_AND_NEXT", "4": "RELATIVE_ALL_PREVIOUS_AND_NEXT", "5": "LONGEST_ORDERED_SUBSET",
                     "6": "LONGEST_CONTIGUOUS_SUBSET", "7": "RELATIVE_TO_CORRECT"}


def _wahl(text, nummern, vorgabe):
    """Einstellung aus Moodle: als Zahl (alte Exporte) oder als Name."""
    t = (text or "").strip()
    if t in nummern:
        return nummern[t]
    return t.upper() if t.upper() in nummern.values() else vorgabe


def _zahl(text, vorgabe=0.0):
    try:
        return float(str(text).strip().replace(",", "."))
    except (TypeError, ValueError):
        return vorgabe


def pfad_teilen(pfad):
    """Moodle-Kategoriepfad -> Segmente (ohne $course$/top). '//' steht fuer einen Schraegstrich im Namen."""
    teile = [t.replace("\0", "/") for t in pfad.replace("//", "\0").split("/")]
    teile = [t.strip() for t in teile if t.strip()]
    if teile and teile[0].startswith("$") and teile[0].endswith("$"):
        teile = teile[1:]
    if teile and teile[0] == "top":
        teile = teile[1:]
    return [t for t in teile if not STANDARD_SEGMENT.match(t)]


def lernfeld_aus_pfad(segmente):
    """(Nummer des Lernfelds oder None, Kategorien darunter)."""
    for i, s in enumerate(segmente):
        m = LF_SEGMENT.match(s)
        if m:
            return m.group(1), segmente[i + 1:] or ["Allgemein"]
    return None, segmente or ["Allgemein"]


def einheit_klar(name):
    """LaTeX in Einheitennamen -> einfache Zeichen. Rueckgabe (name, geaendert, unklar)."""
    if "$" not in name and "\\" not in name:
        return name, False, False
    t = name.replace("$$", "").replace("$", "").replace(r"\(", "").replace(r"\)", "")
    t = re.sub(r"\\(?:mathrm|text|mbox)\{([^}]*)\}", r"\1", t)
    for alt, neu in LATEX_ZEICHEN:
        t = t.replace(alt, neu)
    t = t.replace("{", "").replace("}", "").replace(" ", "").strip()
    if "\\" in t or not t:
        return name, False, True
    return t, True, False


class _Leser:
    """Liest die Fragen einer Moodle-XML-Datei in eine einfache Liste. bild(name, base64) -> id legt Bilder ab."""

    def __init__(self, bild):
        self.bild = bild
        self.hinweise = []
        self.bilder = {"anzahl": 0, "bytes": 0, "gross": 0, "fremd": 0}
        self._cache = {}

    def hinweis(self, text):
        if text not in self.hinweise:
            self.hinweise.append(text)

    def textfeld(self, el, name):
        x = el.find(name)
        if x is None:
            return ""
        return self.html(x)

    def html(self, x):
        fmt = x.get("format", "html")
        t = x.find("text")
        roh = (t.text or "") if t is not None else ""
        dateien = {f.get("name", ""): (f.text or "") for f in x.findall("file")}
        text = roh if fmt == "html" or re.search(r"<[a-zA-Z/]", roh) else fragen.text_aus_klartext(roh)

        def ersetzen(m):
            name = urllib.parse.unquote(m.group(1))
            if name not in dateien:
                return m.group(0)
            x = self.ablegen(name, dateien[name])
            return "/api/aufgabenbild/%d" % x[0] if x else m.group(0)
        return re.sub(r"@@PLUGINFILE@@/([^\"'\s>?#]+)", ersetzen, text)

    def ablegen(self, name, b64):
        """Bild aus Moodle ablegen (gleiche Bilder nur einmal) -> (id, (typ, breite, hoehe)) oder None."""
        schluessel = hashlib.sha1((b64 or "").encode()).hexdigest()
        if schluessel not in self._cache:
            try:
                roh_bild = base64.b64decode(b64 or "")
            except (ValueError, TypeError):
                return None
            masse = fragen.bild_masse(roh_bild)
            if not masse:
                self.bilder["fremd"] += 1
                self.hinweis("Dateien, die keine PNG-, JPEG- oder GIF-Bilder sind (z. B. SVG), wurden weggelassen.")
                return None
            self.bilder["anzahl"] += 1
            self.bilder["bytes"] += len(roh_bild)
            if len(roh_bild) > GROSS:
                self.bilder["gross"] += 1
            self._cache[schluessel] = (self.bild(name, roh_bild), masse)
        return self._cache[schluessel]

    def datei(self, el):
        """<file name=… encoding="base64">…</file> -> (id, (typ, breite, hoehe)) oder None."""
        return None if el is None else self.ablegen(el.get("name", "bild.png"), el.text or "")

    def einheiten(self, q, name):
        aus = []
        for u in q.findall("units/unit"):
            n = (u.findtext("unit_name") or "").strip()
            if not n:
                continue
            klar, geaendert, unklar = einheit_klar(n)
            if geaendert:
                self.hinweis("Einheiten in LaTeX wurden in einfache Zeichen umgewandelt (z. B. $$\\mu$$A → µA), "
                             "weil das Auswahlmenü in Moodle keine Formeln darstellt.")
            if unklar:
                self.hinweis("„%s“: Die Einheit %s enthält LaTeX, das nicht umgewandelt werden konnte." % (name, n))
            if klar.endswith("ω"):
                self.hinweis("„%s“: Einheit „%s“ – ω ist die Kreisfrequenz. Gemeint ist vermutlich Ω (Ohm)." % (name, klar))
            aus.append({"name": klar, "faktor": _zahl(u.findtext("multiplier"), 1.0)})
        aus.sort(key=lambda e: abs(e["faktor"] - 1) > 1e-12)   # Grundeinheit (Faktor 1) zuerst
        return aus

    def einheit_optionen(self, q, name):
        einheiten = self.einheiten(q, name)
        anzeige = {"0": "eingabe", "1": "auswahl", "2": "auswahl", "3": "keine"}.get((q.findtext("showunits") or "3").strip(), "keine")
        bewertung = (q.findtext("unitgradingtype") or "0").strip()
        return {"einheiten": einheiten, "anzeige": anzeige if einheiten else "keine",
                "einheit_abzug": _zahl(q.findtext("unitpenalty"), 0.1), "einheit_bewertung": 2 if bewertung == "2" else 1,
                "einheit_links": (q.findtext("unitsleft") or "0").strip() == "1"}

    def bildziel(self, q):
        return _bildziel_lesen(self, q)

    def rueckmeldungen(self, q):
        """Kombinierte Rueckmeldungen (richtig / teilweise / falsch) von Zuordnung und Lueckentext, unveraendert fuer den Export."""
        aus = {}
        for tag, schluessel in (("correctfeedback", "rm_richtig"), ("partiallycorrectfeedback", "rm_teilweise"), ("incorrectfeedback", "rm_falsch")):
            t = self.textfeld(q, tag)
            if fragen.nur_text(t) or "<img" in t:
                aus[schluessel] = t
        return aus

    def frage(self, q):
        """Eine <question> -> {typ, moodle_typ, name, text, punkte, abzug, feedback, daten} (typ = Teil-Typ oder beschreibung)."""
        mt = q.get("type")
        name = _text(q, "name") or "Ohne Namen"
        e = {"moodle_typ": mt, "name": name, "text": self.textfeld(q, "questiontext"),
             "punkte": _zahl(q.findtext("defaultgrade"), 1.0), "abzug": _zahl(q.findtext("penalty"), 0.0),
             "feedback": self.textfeld(q, "generalfeedback"), "xml": ET.tostring(q, encoding="unicode")}
        if mt == "description":
            e["typ"] = "beschreibung"
        elif mt == "multichoice":
            e["typ"] = "multichoice"
            einzeln = (q.findtext("single") or "true").strip().lower() in ("true", "1")
            e["daten"] = {"einzeln": einzeln, "mischen": (q.findtext("shuffleanswers") or "true").strip().lower() in ("true", "1"),
                          "nummerierung": (q.findtext("answernumbering") or "abc").strip(),
                          "antworten": [{"text": self.html(a), "anteil": _zahl(a.get("fraction"), 0),
                                         "feedback": self.textfeld(a, "feedback")} for a in q.findall("answer")]}
        elif mt == "numerical":
            e["typ"] = "numerisch"
            antworten = []
            for a in q.findall("answer"):
                wert = _text(a, ".")
                if wert == "*":
                    self.hinweis("„%s“: Die Antwort „*“ (jede andere Antwort) wurde weggelassen." % name)
                    continue
                antworten.append({"wert": _zahl(wert), "toleranz": _zahl(a.findtext("tolerance"), 0), "toleranzart": "absolut",
                                  "anteil": _zahl(a.get("fraction"), 0), "feedback": self.textfeld(a, "feedback")})
            if any(x["toleranz"] == 0 and x["anteil"] > 0 for x in antworten):
                self.hinweis("Numerische Fragen mit Toleranz 0 verlangen den exakten Wert. Sie sind in der Liste markiert.")
            e["daten"] = dict({"antworten": antworten}, **self.einheit_optionen(q, name))
        elif mt == "essay":
            e["typ"] = "freitext"
            e["daten"] = {"format": (q.findtext("responseformat") or "editor").strip(),
                          "pflicht": (q.findtext("responserequired") or "1").strip() == "1",
                          "zeilen": int(_zahl(q.findtext("responsefieldlines"), 10)) or 10,
                          "anhaenge": int(_zahl(q.findtext("attachments"), 0)),
                          "bewertungshinweis": self.textfeld(q, "graderinfo"), "vorlage": self.textfeld(q, "responsetemplate")}
        elif mt in ("calculated", "calculatedsimple", "calculatedmulti"):
            e["typ"] = "berechnet"
            variablen = []
            for d in q.findall("dataset_definitions/dataset_definition"):
                werte = sorted(((int(_zahl(i.findtext("number"), 0)), _zahl(i.findtext("value"), 0))
                                for i in d.findall("dataset_items/dataset_item")), key=lambda x: x[0])
                variablen.append({"name": _text(d, "name"), "status": _text(d, "status") or "private",
                                  "verteilung": _text(d, "distribution") or "uniform", "min": _zahl(_text(d, "minimum")),
                                  "max": _zahl(_text(d, "maximum")), "stellen": int(_zahl(_text(d, "decimals"), 0)),
                                  "werte": [w for _, w in werte]})
            e["daten"] = dict({"moodle_typ": mt, "synchronisieren": int(_zahl(q.findtext("synchronize"), 0)),
                               "antworten": [{"formel": _text(a, "."), "toleranz": _zahl(a.findtext("tolerance"), 0.01),
                                              "toleranzart": int(_zahl(a.findtext("tolerancetype"), 1)),
                                              "format": int(_zahl(a.findtext("correctanswerformat"), 2)),
                                              "stellen": int(_zahl(a.findtext("correctanswerlength"), 4)),
                                              "anteil": _zahl(a.get("fraction"), 0), "feedback": self.textfeld(a, "feedback")}
                                             for a in q.findall("answer")],
                               "variablen": variablen}, **self.einheit_optionen(q, name))
            if mt == "calculatedmulti":   # Antworten sind Texte mit {=Formel}, z. B. "{={u}/{r}} A"
                for a, x in zip(q.findall("answer"), e["daten"]["antworten"]):
                    x["formel"] = fragen.nur_text(_text(a, "."))
                e["daten"].update(einzeln=_wahr(q.findtext("single"), True), mischen=_wahr(q.findtext("shuffleanswers"), True),
                                  nummerierung=(q.findtext("answernumbering") or "abc").strip())
            ersatz = [v["name"] for v in variablen if ERSATZ.match(v["name"])]
            if ersatz:            # Ersatzwerte aus dem eigenen Export: Hinweis, Antworten und Datensaetze weg
                variablen[:] = [v for v in variablen if v["name"] not in ersatz]
                e["daten"]["antworten"] = [a for a in e["daten"]["antworten"] if not any("{%s}" % n in a["formel"] for n in ersatz)]
                e["text"] = re.sub(r"<p>(?:(?!</p>).)*\{ers\d+_lk[0-9a-f]{5}\}(?:(?!</p>).)*</p>", "", e["text"], flags=re.S)
                self.hinweis("Ersatzwerte für Folgeaufgaben werden nicht eingelesen. Bitte bei Bedarf in der Teilaufgabe neu anlegen.")
            for v in variablen:   # beim Export geteilte Variablen (ub_lk1a2b3) wieder unter ihrem Namen
                m = GETEILT.match(v["name"])
                if m and v["status"] == "shared":
                    e["text"] = e["text"].replace("{%s}" % v["name"], "{%s}" % m.group(1))
                    for x in e["daten"]["antworten"]:
                        x["formel"] = x["formel"].replace("{%s}" % v["name"], "{%s}" % m.group(1))
                    v["name"] = m.group(1)
        elif mt == "truefalse":
            e["typ"] = "wahrfalsch"
            richtig, rueck = True, {"true": "", "false": ""}
            for a in q.findall("answer"):
                wert = _text(a, ".").lower()
                if wert in rueck:
                    rueck[wert] = self.textfeld(a, "feedback")
                    if _zahl(a.get("fraction"), 0) > 0:
                        richtig = wert == "true"
            e["daten"] = {"richtig": richtig, "feedback_wahr": rueck["true"], "feedback_falsch": rueck["false"]}
        elif mt == "match":
            e["typ"] = "zuordnung"
            paare, ablenker = [], []
            for x in q.findall("subquestion"):
                frage, antwort = self.html(x), _text(x, "answer")
                if fragen.nur_text(frage) or "<img" in frage:
                    paare.append({"frage": frage, "antwort": antwort})
                elif antwort:
                    ablenker.append(antwort)
            e["daten"] = dict({"mischen": _wahr(q.findtext("shuffleanswers"), True), "paare": paare, "ablenker": ablenker}, **self.rueckmeldungen(q))
        elif mt == "ordering":
            e["typ"] = "anordnung"
            antworten = q.findall("answer")
            reihe = sorted(range(len(antworten)), key=lambda i: (_zahl(antworten[i].get("fraction"), i + 1), i))
            e["daten"] = dict({"elemente": [self.html(antworten[i]) for i in reihe],
                               "bewertung": _wahl(q.findtext("gradingtype"), ORDNUNG_BEWERTUNG, "ABSOLUTE_POSITION"),
                               "layout": _wahl(q.findtext("layouttype"), {"0": "VERTICAL", "1": "HORIZONTAL"}, "VERTICAL"),
                               "auswahl": _wahl(q.findtext("selecttype"), {"0": "ALL", "1": "RANDOM", "2": "CONTIGUOUS"}, "ALL"),
                               "anzahl": int(_zahl(q.findtext("selectcount"), 0)),
                               "nummerierung": (q.findtext("numberingstyle") or "none").strip()}, **self.rueckmeldungen(q))
        elif mt == "ddimageortext":
            e["typ"] = "bildziel"
            try:
                e["daten"] = self.bildziel(q)
            except FragenFehler:
                e["typ"], e["daten"] = "roh", {"moodle_typ": mt, "xml": e["xml"]}
        elif mt in ("gapselect", "ddwtos"):
            e["typ"] = "lueckentext"
            wahl = [(_text(x, "text"), int(_zahl(x.findtext("group"), 1)), x.find("infinite") is not None)
                    for x in q.findall("selectoption" if mt == "gapselect" else "dragbox")]
            benutzt, gruppen = set(), []

            def luecke(m):
                n = int(m.group(1))
                if not 1 <= n <= len(wahl) or not wahl[n - 1][0] or re.search(r"[\[\]]", wahl[n - 1][0]):
                    raise FragenFehler("Lücke ohne passende Auswahl")
                benutzt.add(n)
                gruppen.append(wahl[n - 1][1])
                return "[[%s]]" % html.escape(wahl[n - 1][0], quote=False)
            try:
                e["text"] = re.sub(r"\[\[(\d+)\]\]", luecke, e["text"])
                e["daten"] = dict({"darstellung": "auswahl" if mt == "gapselect" else "ziehen",
                                   "mischen": _wahr(q.findtext("shuffleanswers"), True), "unbegrenzt": any(w[2] for w in wahl),
                                   "gruppen": gruppen, "ablenker": [{"wort": w[0], "gruppe": w[1]} for n, w in enumerate(wahl, 1)
                                                                    if n not in benutzt and w[0]]}, **self.rueckmeldungen(q))
            except FragenFehler:
                e["typ"], e["daten"] = "roh", {"moodle_typ": mt, "xml": e["xml"]}
        else:
            e["typ"] = "roh"
            e["daten"] = {"moodle_typ": mt, "xml": e["xml"]}
            self.hinweis("Fragetypen ohne eigene Bearbeitung (%s) werden unverändert übernommen und so auch wieder exportiert."
                         % MOODLE_TYPEN.get(mt, mt))
        return e


def _bildziel_lesen(leser, q):
    """Drag and Drop auf Bild: Hintergrund, Elemente (<drag>) und Zielfelder (<drop>, Pixel -> Anteil am Bild)."""
    hinten = leser.datei(q.find("file"))
    if not hinten:
        raise FragenFehler("Hintergrundbild")
    bid, (_, breite, hoehe) = hinten
    if not breite or not hoehe:
        raise FragenFehler("Hintergrundbild")
    nummer, elemente = {}, []
    for x in sorted(q.findall("drag"), key=lambda x: _zahl(x.findtext("no"), 0)):
        nummer[int(_zahl(x.findtext("no"), 0))] = len(elemente)
        bild = leser.datei(x.find("file"))
        elemente.append({"text": fragen.nur_text(x.findtext("text") or ""), "bild": bild[0] if bild else None,
                         "gruppe": int(_zahl(x.findtext("draggroup"), 1)), "unbegrenzt": x.find("infinite") is not None})
    ziele = []
    for z in q.findall("drop"):
        wahl = int(_zahl(z.findtext("choice"), 0))
        if wahl not in nummer:
            raise FragenFehler("Zielfeld ohne Element")
        ziele.append({"element": nummer[wahl], "x": min(1.0, max(0.0, _zahl(z.findtext("xleft"), 0) / breite)),
                      "y": min(1.0, max(0.0, _zahl(z.findtext("ytop"), 0) / hoehe))})
    mischen = q.find("shuffleanswers")      # Moodle schreibt <shuffleanswers/> nur, wenn gemischt wird
    return dict({"bild": bid, "elemente": elemente, "ziele": ziele, "mischen": mischen is not None and _wahr(mischen.text, True)},
                **leser.rueckmeldungen(q))


def _lesen(wurzel, bild):
    """Alle Fragen mit Kategoriepfad -> (eintraege, leser)."""
    leser = _Leser(bild)
    pfad, eintraege = [], []
    for q in wurzel.findall("question"):
        if q.get("type") == "category":
            pfad = pfad_teilen(_text(q, "category"))
            continue
        if q.get("type") == "random":
            leser.hinweis("Zufallsfragen-Platzhalter („random“) wurden weggelassen.")
            continue
        e = leser.frage(q)
        e["lf"], e["kategorie"] = lernfeld_aus_pfad(pfad)
        eintraege.append(e)
    return eintraege, leser


def _gruppieren(eintraege):
    """Eintraege -> Aufgaben: Beschreibung "X Beschreibung" + "X A", "X B" ... derselben Kategorie werden eine Aufgabe."""
    benutzt, gruppen = set(), {}
    for i, e in enumerate(eintraege):
        if e["typ"] != "beschreibung":
            continue
        basis = BESCHREIBUNG.sub("", e["name"]).strip() or e["name"]
        muster = re.compile(r"^%s\s*[-–:]?\s*(?:Teil\s*)?([A-Za-z]|\d{1,2})\)?$" % re.escape(basis), re.I)
        teile = []
        for j, x in enumerate(eintraege):
            if j in benutzt or x["typ"] == "beschreibung" or (x["lf"], x["kategorie"]) != (e["lf"], e["kategorie"]):
                continue
            m = muster.match(x["name"])
            if m:
                k = m.group(1)
                teile.append((int(k) if k.isdigit() else ord(k.upper()) - 64, j))
        teile.sort()
        gruppen[i] = (basis, [j for _, j in teile])
        benutzt.update(j for _, j in teile)
    # ohne Beschreibung: "X A", "X B", ... derselben Kategorie (Export "Ausgangstext bei jeder Teilaufgabe")
    reihen = {}
    for j, x in enumerate(eintraege):
        m = re.match(r"^(.*\S)\s+([A-Z])$", x["name"])
        if j not in benutzt and j not in gruppen and x["typ"] != "beschreibung" and m:
            reihen.setdefault((x["lf"], tuple(x["kategorie"]), m.group(1)), []).append((ord(m.group(2)) - 64, j))
    ohne = {}
    for (_, _, basis), liste in reihen.items():
        liste.sort()
        if len(liste) >= 2 and [n for n, _ in liste] == list(range(1, len(liste) + 1)):
            ohne[liste[0][1]] = (basis, [j for _, j in liste])
            benutzt.update(j for _, j in liste[1:])
    aufgaben = []
    for i, e in enumerate(eintraege):
        if i in benutzt:
            continue
        if i in ohne:
            basis, teile = ohne[i]
            teile = [eintraege[j] for j in teile]
            text = _gemeinsamer_anfang([t["text"] for t in teile])
            if text:
                for t in teile:
                    t["text"] = t["text"][len(text):]
            aufgaben.append({"name": basis, "text": text, "lf": e["lf"], "kategorie": e["kategorie"], "teile": teile,
                             "bauart": "einzeln" if text else ""})
        elif i in gruppen:
            basis, teile = gruppen[i]
            aufgaben.append({"name": basis if teile else e["name"], "text": e["text"], "lf": e["lf"], "kategorie": e["kategorie"],
                             "teile": [eintraege[j] for j in teile]})
        else:
            aufgaben.append({"name": e["name"], "text": "", "lf": e["lf"], "kategorie": e["kategorie"], "teile": [e]})
    return aufgaben


def _gemeinsamer_anfang(texte):
    """Gleicher Anfang aller Texte bis zum Ende eines Absatzes (Ausgangstext, der bei jeder Teilaufgabe steht)."""
    anfang = texte[0]
    for t in texte[1:]:
        n = 0
        while n < min(len(anfang), len(t)) and anfang[n] == t[n]:
            n += 1
        anfang = anfang[:n]
    ende = max(anfang.rfind("</p>"), anfang.rfind("</div>"), anfang.rfind("</table>"))
    if ende < 0:
        return ""
    anfang = anfang[:anfang.index(">", ende) + 1]
    return anfang if all(t[len(anfang):].strip() for t in texte) else ""


def _lernfelder(con, bildungsgang_id):
    return {fragen.lf_schluessel(z["nummer"]): z["id"] for z in con.execute(
        "SELECT id, nummer FROM lernfeld WHERE bildungsgang_id = ? AND aktiv = 1", (bildungsgang_id,))} if bildungsgang_id else {}


def _lf_id(lfs, nummer, ersatz):
    return lfs.get(fragen.lf_schluessel(nummer), ersatz) if nummer else ersatz


def _kategorie_finden(con, lfid, pfad):
    eltern = None
    for name in pfad:
        z = con.execute("SELECT id FROM frage_kategorie WHERE lernfeld_id = ? AND COALESCE(eltern_id, 0) = ? AND name = ?",
                        (lfid, eltern or 0, name)).fetchone()
        if z is None:
            return None
        eltern = z["id"]
    return eltern


def pruefen(con, text, bildungsgang_id=None, lernfeld_id=None):
    """Vorschau vor dem Einlesen: was steckt in der Datei, wohin kommt es, was faellt auf."""
    eintraege, leser = _lesen(_xml(text), lambda name, roh: 0)
    aufgaben = _gruppieren(eintraege)
    lfs = _lernfelder(con, bildungsgang_id)
    namen = {z["id"]: "%s %s" % (z["nummer"], z["name"]) for z in con.execute("SELECT id, nummer, name FROM lernfeld")}
    typen = {}
    for e in eintraege:
        n = MOODLE_TYPEN.get(e["moodle_typ"], e["moodle_typ"])
        typen[n] = typen.get(n, 0) + 1
    kategorien, doppelt = {}, 0
    for a in aufgaben:
        lfid = _lf_id(lfs, a["lf"], _id(lernfeld_id))
        schluessel = (a["lf"] or "", " › ".join(a["kategorie"]))
        k = kategorien.setdefault(schluessel, {"lernfeld_nummer": a["lf"], "lernfeld_id": lfid, "lernfeld": namen.get(lfid, ""),
                                               "pfad": " › ".join(a["kategorie"]), "aufgaben": 0})
        k["aufgaben"] += 1
        if lfid:
            kid = _kategorie_finden(con, lfid, a["kategorie"])
            if kid and con.execute("SELECT 1 FROM aufgabe WHERE kategorie_id = ? AND name = ?", (kid, a["name"])).fetchone():
                doppelt += 1
    nummern = sorted({a["lf"] for a in aufgaben if a["lf"]}, key=natuerlich)
    return {"fragen": len(eintraege), "aufgaben": len(aufgaben), "typen": typen,
            "mehrteilig": [{"name": a["name"], "teile": len(a["teile"])} for a in aufgaben if len(a["teile"]) > 1 or a["text"] and a["teile"]],
            "kategorien": list(kategorien.values()), "lernfeld_nummern": nummern,
            "ohne_lernfeld": any(k["lernfeld_id"] is None for k in kategorien.values()),
            "bilder": leser.bilder, "hinweise": leser.hinweise, "doppelt": doppelt}


def _id(wert):
    try:
        return int(wert) if wert not in (None, "") else None
    except (TypeError, ValueError):
        return None


def einlesen(con, konto, text, bildungsgang_id=None, lernfeld_id=None, doppelte="ueberspringen"):
    """Fragen aus Moodle-XML in die Sammlung uebernehmen. Rueckgabe mit den Ids grosser Bilder (zum Verkleinern)."""
    lid = konto["id"]
    lfs = _lernfelder(con, bildungsgang_id)
    ersatz = _id(lernfeld_id)
    if ersatz is not None and con.execute("SELECT 1 FROM lernfeld WHERE id = ?", (ersatz,)).fetchone() is None:
        raise FragenFehler("Dieses Lernfeld gibt es nicht.")
    gross = []

    def bild(name, roh):
        bid = fragen.bild_speichern(con, lid, roh, name)
        if len(roh) > GROSS:
            gross.append(bid)
        return bid

    eintraege, leser = _lesen(_xml(text), bild)
    aufgaben = _gruppieren(eintraege)
    if any(_lf_id(lfs, a["lf"], ersatz) is None for a in aufgaben):
        raise FragenFehler("Bitte ein Lernfeld wählen, in das die Fragen kommen.")
    kategorien_neu, angelegt, uebersprungen, als_roh = 0, 0, 0, 0
    for a in aufgaben:
        lfid = _lf_id(lfs, a["lf"], ersatz)
        eltern = None
        for name in a["kategorie"]:
            z = con.execute("SELECT id FROM frage_kategorie WHERE lernfeld_id = ? AND COALESCE(eltern_id, 0) = ? AND name = ?",
                            (lfid, eltern or 0, name[:100])).fetchone()
            if z is None:
                eltern = fragen._kategorie_anlegen(con, lid, lfid, eltern, name[:100])
                kategorien_neu += 1
            else:
                eltern = z["id"]
        name = " ".join(a["name"].split())[:200] or "Ohne Namen"
        if doppelte == "ueberspringen" and con.execute("SELECT 1 FROM aufgabe WHERE kategorie_id = ? AND name = ?", (eltern, name)).fetchone():
            uebersprungen += 1
            continue
        teile = []
        for t in a["teile"]:
            teil, roh = _teil_aus_moodle(t)
            als_roh += roh
            teile.append(teil)
        rechnung = _rechnung_zusammenfuehren(teile)
        for t in teile:
            t.pop("_umwandlung", None)
            t.pop("_neu", None)
            roh_daten = t.pop("_roh", None)
            if roh_daten and "zeilen" not in t["daten"]:     # berechnete MC nur mit Rechnung bearbeitbar, sonst unveraendert
                t.update(typ="roh", daten=roh_daten)
                als_roh += 1
        jetzt = db.jetzt()
        reihe = con.execute("SELECT COALESCE(MAX(reihenfolge), 0) + 1 FROM aufgabe WHERE kategorie_id = ?", (eltern,)).fetchone()[0]
        aid = con.execute("INSERT INTO aufgabe (kategorie_id, name, text, bauart, reihenfolge, quelle, besitzer_id, erstellt, geaendert, rechnung) "
                          "VALUES (?, ?, ?, ?, ?, 'moodle', ?, ?, ?, ?)", (eltern, name, fragen.bereinigen(a["text"]), a.get("bauart", ""), reihe, lid,
                                                                           jetzt, jetzt, json.dumps(rechnung, ensure_ascii=False) if rechnung else "")).lastrowid
        fragen._teile_schreiben(con, lid, aid, fragen.bereinigen(a["text"]), teile)
        angelegt += 1
    if als_roh:
        leser.hinweis("%d Frage(n) ließen sich nicht in die Bearbeitung übernehmen und bleiben unverändert wie aus Moodle." % als_roh)
    gross = [b for b in gross if con.execute("SELECT aufgabe_id FROM aufgabe_bild WHERE id = ?", (b,)).fetchone() is not None]
    return {"aufgaben": angelegt, "uebersprungen": uebersprungen, "kategorien_neu": kategorien_neu, "grosse_bilder": gross,
            "hinweise": leser.hinweise}


GETEILT = re.compile(r"^([A-Za-z][A-Za-z0-9_]*?)_lk[0-9a-f]{5}$")   # beim Export geteilte Variablen (siehe _geteilt_name)
ERSATZ = re.compile(r"^ers\d+_lk[0-9a-f]{5}$")                     # Ersatzwerte fuer Folgeaufgaben (siehe _Schreiber.ersatz)


def _ersetze_namen(text, alt, neu, klammern):
    if klammern:
        return text.replace("{%s}" % alt, "{%s}" % neu)
    return re.sub(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(alt), neu, text)


def _berechnet_umwandeln(teil):
    """Moodle-Daten einer berechneten Frage -> neue Form mit Rechnung (eine Zeile) oder None, wenn das nicht sicher geht.
    Rueckgabe (daten, variablen [{name, von, bis, stellen, werte}], winkel); Text und Formel mit bereinigten Namen."""
    d = teil["daten"]
    if d.get("moodle_typ") == "calculatedmulti":
        return _berechnet_mc_umwandeln(teil)
    antworten = d.get("antworten") or []
    if len(antworten) != 1 or antworten[0]["anteil"] < 99.99 or antworten[0]["toleranzart"] not in (1, 2):
        return None
    a = antworten[0]
    moodle_formel = a["formel"]
    variablen = []
    for v in d.get("variablen") or []:
        name = v["name"]
        m = GETEILT.match(name)
        if m and v.get("status") == "shared":
            moodle_formel = _ersetze_namen(moodle_formel, name, m.group(1), True)
            teil["text"] = _ersetze_namen(teil["text"], name, m.group(1), True)
            name = m.group(1)
        if not formel.VARIABLE.match(name) or name in formel.RESERVIERT or not v.get("werte"):
            return None
        variablen.append({"name": name, "von": min(v["min"], v["max"]), "bis": max(v["min"], v["max"]), "stellen": max(0, min(10, v["stellen"])),
                          "werte": v["werte"]})
    try:
        text, winkel = formel.aus_moodle(moodle_formel)
    except formel.FormelFehler:
        return None
    daten = {"zeilen": [{"name": "Ergebnis", "formel": text, "einheit": ""}],
             "toleranz": a["toleranz"] * 100 if a["toleranzart"] == 1 else a["toleranz"],
             "toleranzart": "relativ" if a["toleranzart"] == 1 else "absolut",
             "stellen": a["stellen"], "stellenart": "nachkomma" if a["format"] == 1 else "signifikant"}
    for k in ("einheiten", "anzeige", "einheit_abzug", "einheit_bewertung", "einheit_links"):
        if k in d:
            daten[k] = d[k]
    return daten, variablen, winkel


def _berechnet_mc_umwandeln(teil):
    """Berechnete Multiple Choice aus Moodle: jede Antwort "{=Formel} Einheit" -> Rechnung mit einer Zeile (die erste richtige
    Antwort) und Antworten als Formeln. None, wenn eine Antwort anders aufgebaut ist."""
    d = teil["daten"]
    antworten = d.get("antworten") or []
    if len(antworten) < 2 or not any(a["anteil"] > 0 for a in antworten):
        return None
    variablen, umbenannt = [], {}
    for v in d.get("variablen") or []:
        name = v["name"]
        m = GETEILT.match(name)
        if m and v.get("status") == "shared":
            umbenannt[name] = m.group(1)
            teil["text"] = _ersetze_namen(teil["text"], name, m.group(1), True)
            name = m.group(1)
        if not formel.VARIABLE.match(name) or name in formel.RESERVIERT or not v.get("werte"):
            return None
        variablen.append({"name": name, "von": min(v["min"], v["max"]), "bis": max(v["min"], v["max"]), "stellen": max(0, min(10, v["stellen"])),
                          "werte": v["werte"]})
    aus, winkel = [], None
    for a in antworten:
        m = re.fullmatch(r"\{=(.+)\}\s*([^{}]{0,20})", a["formel"].strip(), re.S)
        if not m:
            return None
        f = m.group(1)
        for alt, neu in umbenannt.items():
            f = _ersetze_namen(f, alt, neu, True)
        try:
            text, w = formel.aus_moodle(f)
        except formel.FormelFehler:
            return None
        if re.search(r"sin|cos|tan", f):
            if winkel is not None and w != winkel:
                return None
            winkel = w
        aus.append({"formel": text, "anteil": a["anteil"], "einheit": m.group(2).strip(), "feedback": a.get("feedback", "")})
    richtig = next(a for a in aus if a["anteil"] > 0)
    zeilen = [{"name": "Ergebnis", "formel": richtig["formel"], "einheit": richtig["einheit"]}]
    for a in aus:
        if a["formel"] == richtig["formel"]:
            a["formel"] = "Ergebnis"
    a0 = antworten[0]
    daten = {"zeilen": zeilen, "toleranz": 1, "toleranzart": "relativ", "stellen": a0["stellen"],
             "stellenart": "nachkomma" if a0["format"] == 1 else "signifikant",
             "auswahl": {"einzeln": d.get("einzeln", True), "mischen": d.get("mischen", True), "nummerierung": d.get("nummerierung", "abc"),
                         "antworten": aus}}
    return daten, variablen, winkel or formel.GRAD


def _rechnung_zusammenfuehren(teile):
    """Berechnete Teile einer Aufgabe (neue Form) bekommen gemeinsame Variablen; gleiche Namen mit anderen Werten werden
    umbenannt (u2). Rueckgabe: Rechnung fuer die Aufgabe oder {} (dann bleiben die Teile in der Moodle-Form)."""
    rechner = [t for t in teile if t.get("_umwandlung")]
    if not rechner:
        return {}
    variablen, winkel = {}, None
    for t in rechner:
        daten, vs, w = t["_umwandlung"]
        if winkel is not None and w != winkel:
            return {}
        winkel = w
        for v in vs:
            name, nr = v["name"], 2
            while name in variablen and variablen[name]["werte"] != v["werte"]:
                name = "%s%d" % (v["name"], nr)
                nr += 1
            if name != v["name"]:
                daten["zeilen"][0]["formel"] = _ersetze_namen(daten["zeilen"][0]["formel"], v["name"], name, False)
                for a in (daten.get("auswahl") or {}).get("antworten", []):
                    a["formel"] = _ersetze_namen(a["formel"], v["name"], name, False)
                t["text"] = _ersetze_namen(t["text"], v["name"], name, True)
            variablen.setdefault(name, dict(v, name=name))
    anzahl = min(len(v["werte"]) for v in variablen.values())
    rechnung = {"variablen": [{k: v[k] for k in ("name", "von", "bis", "stellen")} for v in variablen.values()],
                "saetze": [{n: v["werte"][i] for n, v in variablen.items()} for i in range(min(anzahl, 100))], "winkel": winkel}
    try:
        rechnung = fragen.pruefe_rechnung(rechnung)
        bekannte = []
        for nr, t in enumerate(rechner, 1):
            daten = t["_umwandlung"][0]
            if len(rechner) > 1:
                daten["zeilen"][0]["name"] = "Ergebnis_%s" % buchstabe(nr)
                for a in (daten.get("auswahl") or {}).get("antworten", []):
                    a["formel"] = _ersetze_namen(a["formel"], "Ergebnis", daten["zeilen"][0]["name"], False)
            t["_neu"] = fragen.pruefe_berechnet(daten, rechnung, bekannte)
    except FragenFehler:
        return {}
    for t in rechner:
        t["daten"] = t.pop("_neu")
    return rechnung


def _teil_aus_moodle(e):
    """Eintrag -> Teil fuer fragen._teile_schreiben. Was sich nicht pruefen laesst, bleibt als roh (unveraendert)."""
    teil = {"id": None, "typ": e["typ"], "name": e["name"][:200], "text": fragen.bereinigen(e["text"]),
            "punkte": max(0.0, min(1000.0, e["punkte"])), "abzug": max(0.0, min(1.0, e["abzug"])),
            "feedback": fragen.bereinigen(e["feedback"]), "daten": e.get("daten") or {}}
    try:
        if e["typ"] == "multichoice":
            teil["daten"] = fragen._pruefe_multichoice(teil["daten"])
        elif e["typ"] == "numerisch":
            teil["daten"] = fragen._pruefe_numerisch(teil["daten"])
        elif e["typ"] == "freitext":
            teil["daten"] = fragen._pruefe_freitext(teil["daten"], lambda bid: True)
        elif e["typ"] in ("wahrfalsch", "zuordnung", "lueckentext"):
            if e["typ"] == "wahrfalsch":
                teil["daten"] = fragen._pruefe_wahrfalsch(teil["daten"])
            elif e["typ"] == "zuordnung":
                teil["daten"] = fragen._pruefe_zuordnung(teil["daten"])
            else:
                teil["daten"] = fragen._pruefe_lueckentext(teil["daten"], teil["text"])
                if len(fragen.luecken_woerter(teil["text"])) != len(e["daten"]["gruppen"]):
                    raise FragenFehler("Lücken")
        elif e["typ"] == "anordnung":
            teil["daten"] = fragen._pruefe_anordnung(teil["daten"])
        elif e["typ"] == "bildziel":
            teil["daten"] = fragen._pruefe_bildziel(teil["daten"])
        elif e["typ"] == "berechnet":
            teil["daten"] = fragen._pruefe_berechnet(teil["daten"])
            for a in teil["daten"]["antworten"]:
                a["feedback"] = fragen.bereinigen(a["feedback"])
            teil["_umwandlung"] = _berechnet_umwandeln(teil)
            if e["moodle_typ"] == "calculatedmulti":
                if not teil["_umwandlung"]:
                    raise FragenFehler("berechnete Multiple Choice")
                teil["_roh"] = {"moodle_typ": e["moodle_typ"], "xml": e["xml"]}   # falls die Rechnung nicht zusammenpasst
        elif e["typ"] == "beschreibung":   # einzelne Beschreibung ohne Teile kommt hier nicht an
            raise FragenFehler("Beschreibung")
        return teil, 0
    except FragenFehler:
        teil.update(typ="roh", daten={"moodle_typ": e["moodle_typ"], "xml": e["xml"]})
        return teil, 1


# --- Ausgeben ---

def _z(x):
    """Zahl ohne Exponent und ohne ueberfluessige Nullen."""
    s = format(decimal.Decimal(repr(float(x))), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _cdata(s):
    return "<![CDATA[" + (s or "").replace("]]>", "]]]]><![CDATA[>") + "]]>"


def _esc(s):
    return html.escape(s or "", quote=False)


class _Schreiber:
    def __init__(self, con, schlagwort="", verkleinern=False):
        self.con = con
        self.schlagwort = schlagwort
        self.verkleinern = verkleinern
        self.zeilen = ['<?xml version="1.0" encoding="UTF-8"?>', "<quiz>"]

    def tags(self):
        return "<tags><tag><text>%s</text></tag></tags>" % _esc(self.schlagwort) if self.schlagwort else ""

    def textfeld(self, tag, text):
        """HTML mit Bildern der Sammlung -> <tag format="html"><text>…</text><file …/></tag>."""
        inhalt, dateien = self.text_und_dateien(text)
        return '<%s format="html"><text>%s</text>%s</%s>' % (tag, inhalt, dateien, tag)

    def text_und_dateien(self, text):
        """(<![CDATA[html]]> mit @@PLUGINFILE@@-Verweisen, <file>-Elemente)."""
        dateien, namen = [], {}

        def ersetzen(m):
            bid = int(m.group(1))
            if bid not in namen:
                z = self.con.execute("SELECT name, daten FROM aufgabe_bild WHERE id = ?", (bid,)).fetchone()
                if z is None:
                    return m.group(0)
                daten, name = z["daten"], z["name"]
                if self.verkleinern:
                    daten, name = verkleinert(daten, name)
                stamm, nr = name.rsplit(".", 1), 2
                while name in namen.values():
                    name = "%s-%d.%s" % (stamm[0], nr, stamm[1] if len(stamm) > 1 else "png")
                    nr += 1
                namen[bid] = name
                dateien.append('<file name="%s" path="/" encoding="base64">%s</file>'
                               % (html.escape(name, quote=True), base64.b64encode(daten).decode()))
            return "@@PLUGINFILE@@/" + urllib.parse.quote(namen[bid])
        text = fragen.BILD_IN_TEXT.sub(ersetzen, text or "")
        return _cdata(text), "".join(dateien)

    def bilddatei(self, bid):
        """Bild der Sammlung als <file>-Element -> (xml, breite, hoehe); ("", 0, 0), wenn es fehlt."""
        z = self.con.execute("SELECT name, daten FROM aufgabe_bild WHERE id = ?", (bid,)).fetchone()
        if z is None:
            return "", 0, 0
        daten, name = z["daten"], z["name"]
        if self.verkleinern:
            daten, name = verkleinert(daten, name)
        _, breite, hoehe = fragen.bild_masse(daten) or ("", 0, 0)
        return ('<file name="%s" path="/" encoding="base64">%s</file>' % (html.escape(name, quote=True), base64.b64encode(daten).decode()),
                breite, hoehe)

    def bildziel(self, d):
        """Drag and Drop auf Bild: Lage der Zielfelder in Pixeln des ausgegebenen Hintergrundbilds."""
        z = ["<shuffleanswers/>"] if d.get("mischen", True) else []
        z += self.rueckmeldungen(d)
        datei, breite, hoehe = self.bilddatei(d["bild"])
        z.append(datei)
        for nr, e in enumerate(d["elemente"], 1):
            bild = self.bilddatei(e["bild"])[0] if e.get("bild") else ""
            z.append("<drag><no>%d</no><text>%s</text><draggroup>%d</draggroup>%s%s</drag>"
                     % (nr, _esc(e["text"] or ("Bild %d" % nr)), e["gruppe"], "<infinite/>" if e.get("unbegrenzt") else "", bild))
        for nr, ziel in enumerate(d["ziele"], 1):
            z.append("<drop><text></text><no>%d</no><choice>%d</choice><xleft>%d</xleft><ytop>%d</ytop></drop>"
                     % (nr, ziel["element"] + 1, round(ziel["x"] * breite), round(ziel["y"] * hoehe)))
        return z

    def kategorie(self, segmente):
        pfad = "$course$/top/" + "/".join(s.replace("/", "//") for s in segmente)
        self.zeilen.append('<question type="category"><category><text>%s</text></category><info format="html"><text></text></info>'
                           '<idnumber></idnumber></question>' % _esc(pfad))

    def kopf(self, typ, name, text, punkte, abzug, feedback=""):
        return ['<question type="%s">' % typ, "<name><text>%s</text></name>" % _esc(name), self.textfeld("questiontext", text),
                self.textfeld("generalfeedback", feedback), "<defaultgrade>%.7f</defaultgrade>" % punkte,
                "<penalty>%.7f</penalty>" % abzug, "<hidden>0</hidden>", "<idnumber></idnumber>", self.tags()]

    def einheiten(self, d):
        z = []
        if d.get("einheiten"):
            z.append("<units>" + "".join("<unit><multiplier>%s</multiplier><unit_name>%s</unit_name></unit>"
                                         % (_z(e["faktor"]), _esc(e["name"])) for e in d["einheiten"]) + "</units>")
        anzeige = d.get("anzeige", "keine") if d.get("einheiten") else "keine"
        z.append("<unitgradingtype>%d</unitgradingtype>" % (0 if anzeige == "keine" else d.get("einheit_bewertung", 1)))
        z.append("<unitpenalty>%.7f</unitpenalty>" % d.get("einheit_abzug", 0.1))
        z.append("<showunits>%d</showunits>" % {"eingabe": 0, "auswahl": 2, "keine": 3}[anzeige])
        z.append("<unitsleft>%d</unitsleft>" % (1 if d.get("einheit_links") else 0))
        return z

    def beschreibung(self, name, text):
        self.zeilen += self.kopf("description", name, text, 0, 0) + ["</question>"]

    @staticmethod
    def ersatz(d, r):
        """Ersatzwerte einer Teilaufgabe fuer Moodle: [(ersatz, datensatzname, werte je Wertesatz)]. Moodle kennt keine
        Zwischenergebnisse; der Ersatzwert ist deshalb ein eigener (privater) Datensatz mit den gerundeten Werten."""
        aus = []
        if not d.get("ersatz") or not r.get("saetze"):
            return aus
        reihen = []
        for satz in r["saetze"]:
            _, fehler, fest = formel.ersatz_kette(r["baeume"], satz, d["ersatz"], r["winkel"])
            if any(k.startswith("Ersatz ") for k in fehler):
                return []
            reihen.append(fest)
        for i, e in enumerate(d["ersatz"], 1):
            werte = [f[e["name"]][0] for f in reihen]
            roh = "%s|%s|%s|%s|%s" % (e["name"], e["formel"], e["einheit"], e["stellen"], werte)
            aus.append((e, "ers%d_lk%s" % (i, hashlib.sha1(roh.encode()).hexdigest()[:5]), werte))
        return aus

    def berechnet(self, d, text, r, ersatz=()):
        """Berechnete Frage mit Rechnung: Zeilen zu einer Formel zusammensetzen, Variablen als Datensaetze. Mit Ersatzwerten
        gibt es weitere richtige Antworten: dieselbe Rechnung mit den Ersatzwerten statt der frueheren Ergebnisse."""
        baeume, geteilt = r["baeume"], r["geteilt"]
        ziel = dict(baeume)[d["zeilen"][-1]["name"]]
        formeln = [formel.moodle(ziel, dict(baeume), r["winkel"], r["umbenennen"])]
        for k in range(1, len(ersatz) + 1):
            for auswahl in itertools.combinations(ersatz, k):
                zeilen = dict(baeume)
                for e, ds, _ in auswahl:
                    zeilen[e["name"]] = ("n", ds) if e["faktor"] == 1 else ("/", ("n", ds), ("z", float(e["faktor"])))
                f = formel.moodle(ziel, zeilen, r["winkel"], r["umbenennen"])
                if f not in formeln:
                    formeln.append(f)
        formel_text = " ".join(formeln)
        benutzt = re.findall(r"\{([A-Za-z][A-Za-z0-9_]*)\}", formel_text) + re.findall(r"\{([A-Za-z][A-Za-z0-9_]*)\}", text or "")
        relativ = d["toleranzart"] == "relativ"
        z = ["<synchronize>%d</synchronize>" % (1 if geteilt else 0), "<single>0</single>", "<answernumbering>abc</answernumbering>",
             "<shuffleanswers>1</shuffleanswers>", "<correctfeedback><text></text></correctfeedback>",
             "<partiallycorrectfeedback><text></text></partiallycorrectfeedback>", "<incorrectfeedback><text></text></incorrectfeedback>"]
        for nr, f in enumerate(formeln):
            z.append('<answer fraction="100"><text>%s</text><tolerance>%s</tolerance><tolerancetype>%d</tolerancetype>'
                     '<correctanswerformat>%d</correctanswerformat><correctanswerlength>%d</correctanswerlength>'
                     '<feedback format="html"><text>%s</text></feedback></answer>'
                     % (_esc(f), _z(d["toleranz"] / 100 if relativ else d["toleranz"]), 1 if relativ else 2,
                        2 if d["stellenart"] == "signifikant" else 1, d["stellen"], "" if nr == 0 else "Richtig mit dem Ersatzwert gerechnet."))
        z += self.einheiten(d)
        z.append("<dataset_definitions>")
        for e, ds, werte in ersatz:
            stellen = max(len(_z(w).partition(".")[2]) for w in werte)
            z.append("<dataset_definition><status><text>private</text></status><name><text>%s</text></name><type>calculated</type>"
                     "<distribution><text>uniform</text></distribution><minimum><text>%s</text></minimum><maximum><text>%s</text></maximum>"
                     "<decimals><text>%d</text></decimals><itemcount>%d</itemcount><dataset_items>%s</dataset_items>"
                     "<number_of_items>%d</number_of_items></dataset_definition>"
                     % (ds, _z(min(werte)), _z(max(werte)), min(stellen, 10), len(werte),
                        "".join("<dataset_item><number>%d</number><value>%s</value></dataset_item>" % (i, _z(w))
                                for i, w in enumerate(werte, 1)), len(werte)))
        z += self.datensaetze(r, benutzt)
        z.append("</dataset_definitions>")
        return z

    def berechnet_mc(self, d, text, r):
        """Berechnete Multiple Choice: jede Antwort "{=Formel} Einheit", gerundet wie das Ergebnis; Variablen als Datensaetze."""
        baeume, a = dict(r["baeume"]), d["auswahl"]
        z = ["<synchronize>%d</synchronize>" % (1 if r["geteilt"] else 0), "<single>%d</single>" % (1 if a["einzeln"] else 0),
             "<answernumbering>%s</answernumbering>" % a["nummerierung"], "<shuffleanswers>%d</shuffleanswers>" % (1 if a["mischen"] else 0),
             "<correctfeedback format=\"html\"><text></text></correctfeedback>",
             "<partiallycorrectfeedback format=\"html\"><text></text></partiallycorrectfeedback>",
             "<incorrectfeedback format=\"html\"><text></text></incorrectfeedback>"]
        formeln = ""
        for x in a["antworten"]:
            f = formel.moodle(formel.lesen(x["formel"]), baeume, r["winkel"], r["umbenennen"])
            formeln += " " + f
            z.append('<answer fraction="%s" format="moodle_auto_format"><text>%s</text><tolerance>0.01</tolerance><tolerancetype>1</tolerancetype>'
                     '<correctanswerformat>%d</correctanswerformat><correctanswerlength>%d</correctanswerlength>%s</answer>'
                     % (_z(round(x["anteil"], 5)), _esc("{=%s}%s" % (f, " " + x["einheit"] if x["einheit"] else "")),
                        2 if d["stellenart"] == "signifikant" else 1, d["stellen"], self.textfeld("feedback", x["feedback"])))
        z += ["<unitgradingtype>0</unitgradingtype>", "<unitpenalty>0.1000000</unitpenalty>", "<showunits>3</showunits>", "<unitsleft>0</unitsleft>"]
        benutzt = re.findall(r"\{([A-Za-z][A-Za-z0-9_]*)\}", formeln) + re.findall(r"\{([A-Za-z][A-Za-z0-9_]*)\}", text or "")
        return z + ["<dataset_definitions>"] + self.datensaetze(r, benutzt) + ["</dataset_definitions>"]

    @staticmethod
    def datensaetze(r, benutzt):
        z = []
        for v in r["variablen"]:
            name = r["umbenennen"].get(v["name"], v["name"])
            if name not in benutzt:
                continue
            werte = [s[v["name"]] for s in r["saetze"]]
            z.append("<dataset_definition><status><text>%s</text></status><name><text>%s</text></name><type>calculated</type>"
                     "<distribution><text>uniform</text></distribution><minimum><text>%s</text></minimum><maximum><text>%s</text></maximum>"
                     "<decimals><text>%d</text></decimals><itemcount>%d</itemcount><dataset_items>%s</dataset_items>"
                     "<number_of_items>%d</number_of_items></dataset_definition>"
                     % ("shared" if r["geteilt"] else "private", _esc(name), _z(v["von"]), _z(v["bis"]), v["stellen"], len(werte),
                        "".join("<dataset_item><number>%d</number><value>%s</value></dataset_item>" % (i, _z(w))
                                for i, w in enumerate(werte, 1)), len(werte)))
        return z

    def teil(self, t, name, text, rechnung=None):
        d = t["daten"]
        if t["typ"] == "roh":
            self.zeilen.append(_roh_umbenennen(d["xml"], name, t["punkte"], self.schlagwort))
            return
        typ = {"multichoice": "multichoice", "numerisch": "numerical", "freitext": "essay", "wahrfalsch": "truefalse", "zuordnung": "match",
               "anordnung": "ordering", "bildziel": "ddimageortext",
               "lueckentext": "ddwtos" if d.get("darstellung") == "ziehen" else "gapselect"}.get(t["typ"]) or d.get("moodle_typ", "calculated")
        if t["typ"] == "lueckentext":
            text, wahl = luecken_nummern(text, d)
        ersatz = []
        if t["typ"] == "berechnet" and "zeilen" in d:
            typ = "calculatedmulti" if d.get("auswahl") else "calculated"
            if rechnung["umbenennen"]:
                text = formel.PLATZHALTER.sub(lambda m: "{%s}" % rechnung["umbenennen"].get(m.group(1), m.group(1)), text or "")
            ersatz = self.ersatz(d, rechnung)
            if ersatz:
                text = (text or "") + formel.ersatz_hinweis([x[0] for x in ersatz], lambda i, e: "{%s}" % ersatz[i][1])
        z = self.kopf(typ, name, text, t["punkte"], t["abzug"], t["feedback"])
        if t["typ"] == "multichoice":
            z += ["<single>%s</single>" % ("true" if d["einzeln"] else "false"),
                  "<shuffleanswers>%s</shuffleanswers>" % ("true" if d["mischen"] else "false"),
                  "<answernumbering>%s</answernumbering>" % d["nummerierung"], "<showstandardinstruction>0</showstandardinstruction>",
                  "<correctfeedback format=\"html\"><text></text></correctfeedback>",
                  "<partiallycorrectfeedback format=\"html\"><text></text></partiallycorrectfeedback>",
                  "<incorrectfeedback format=\"html\"><text></text></incorrectfeedback>"]
            for a in d["antworten"]:
                inhalt, dateien = self.text_und_dateien(a["text"])
                z.append('<answer fraction="%s" format="html"><text>%s</text>%s%s</answer>'
                         % (_z(round(a["anteil"], 5)), inhalt, dateien, self.textfeld("feedback", a["feedback"])))
        elif t["typ"] == "numerisch":
            for a in d["antworten"]:
                tol = abs(a["wert"]) * a["toleranz"] / 100 if a["toleranzart"] == "relativ" else a["toleranz"]
                z.append('<answer fraction="%s" format="moodle_auto_format"><text>%s</text>%s<tolerance>%s</tolerance></answer>'
                         % (_z(a["anteil"]), _z(a["wert"]), self.textfeld("feedback", a["feedback"]), _z(float("%.6g" % tol))))
            z += self.einheiten(d)
        elif t["typ"] == "wahrfalsch":
            z.append("<showstandardinstruction>0</showstandardinstruction>")
            for wert, rm in (("true", d["feedback_wahr"]), ("false", d["feedback_falsch"])):
                z.append('<answer fraction="%d" format="moodle_auto_format"><text>%s</text>%s</answer>'
                         % (100 if d["richtig"] == (wert == "true") else 0, wert, self.textfeld("feedback", rm)))
        elif t["typ"] == "zuordnung":
            z += ["<shuffleanswers>%s</shuffleanswers>" % ("true" if d["mischen"] else "false")] + self.rueckmeldungen(d)
            for x in d["paare"]:
                inhalt, dateien = self.text_und_dateien(x["frage"])
                z.append('<subquestion format="html"><text>%s</text>%s<answer><text>%s</text></answer></subquestion>'
                         % (inhalt, dateien, _esc(x["antwort"])))
            for a in d["ablenker"]:
                z.append('<subquestion format="html"><text></text><answer><text>%s</text></answer></subquestion>' % _esc(a))
        elif t["typ"] == "lueckentext":
            z += ["<shuffleanswers>%d</shuffleanswers>" % (1 if d["mischen"] else 0)] + self.rueckmeldungen(d)
            for wort, gruppe, mehrfach in wahl:
                if typ == "gapselect":
                    z.append("<selectoption><text>%s</text><group>%d</group></selectoption>" % (_esc(wort), gruppe))
                else:
                    z.append("<dragbox><text>%s</text><group>%d</group>%s</dragbox>" % (_esc(wort), gruppe, "<infinite/>" if mehrfach else ""))
        elif t["typ"] == "freitext":
            z += ["<responseformat>%s</responseformat>" % d["format"], "<responserequired>%d</responserequired>" % (1 if d["pflicht"] else 0),
                  "<responsefieldlines>%d</responsefieldlines>" % d["zeilen"], "<minwordlimit></minwordlimit>", "<maxwordlimit></maxwordlimit>",
                  "<attachments>%d</attachments>" % d["anhaenge"], "<attachmentsrequired>0</attachmentsrequired>", "<maxbytes>0</maxbytes>",
                  "<filetypeslist></filetypeslist>", self.textfeld("graderinfo", d["bewertungshinweis"]),
                  self.textfeld("responsetemplate", d["vorlage"])]
        elif t["typ"] == "berechnet" and d.get("auswahl"):
            z += self.berechnet_mc(d, text, rechnung)
        elif t["typ"] == "berechnet" and "zeilen" in d:
            z += self.berechnet(d, text, rechnung, ersatz)
        elif t["typ"] == "bildziel":
            z += self.bildziel(d)
        elif t["typ"] == "anordnung":
            z += ["<layouttype>%s</layouttype>" % d["layout"], "<selecttype>%s</selecttype>" % d["auswahl"],
                  "<selectcount>%d</selectcount>" % d["anzahl"], "<gradingtype>%s</gradingtype>" % d["bewertung"],
                  "<showgrading>SHOW</showgrading>", "<numberingstyle>%s</numberingstyle>" % d["nummerierung"]] + self.rueckmeldungen(d)
            for i, x in enumerate(d["elemente"], 1):
                inhalt, dateien = self.text_und_dateien(x)
                z.append('<answer fraction="%d.0000000" format="html"><text>%s</text>%s<feedback format="html"><text></text></feedback></answer>'
                         % (i, inhalt, dateien))
        elif t["typ"] == "berechnet":
            z += ["<synchronize>%d</synchronize>" % d.get("synchronisieren", 0), "<single>0</single>", "<answernumbering>abc</answernumbering>",
                  "<shuffleanswers>1</shuffleanswers>", "<correctfeedback><text></text></correctfeedback>",
                  "<partiallycorrectfeedback><text></text></partiallycorrectfeedback>", "<incorrectfeedback><text></text></incorrectfeedback>"]
            for a in d["antworten"]:
                z.append('<answer fraction="%s"><text>%s</text><tolerance>%s</tolerance><tolerancetype>%d</tolerancetype>'
                         '<correctanswerformat>%d</correctanswerformat><correctanswerlength>%d</correctanswerlength>%s</answer>'
                         % (_z(a["anteil"]), _esc(a["formel"]), _z(a["toleranz"]), a["toleranzart"], a["format"], a["stellen"],
                            self.textfeld("feedback", a.get("feedback", ""))))
            z += self.einheiten(d)
            z.append("<dataset_definitions>")
            for v in d["variablen"]:
                z.append("<dataset_definition><status><text>%s</text></status><name><text>%s</text></name><type>calculated</type>"
                         "<distribution><text>%s</text></distribution><minimum><text>%s</text></minimum><maximum><text>%s</text></maximum>"
                         "<decimals><text>%d</text></decimals><itemcount>%d</itemcount><dataset_items>%s</dataset_items>"
                         "<number_of_items>%d</number_of_items></dataset_definition>"
                         % (_esc(v["status"]), _esc(v["name"]), _esc(v["verteilung"]), _z(v["min"]), _z(v["max"]), v["stellen"],
                            len(v["werte"]), "".join("<dataset_item><number>%d</number><value>%s</value></dataset_item>" % (i, _z(w))
                                                     for i, w in enumerate(v["werte"], 1)), len(v["werte"])))
            z.append("</dataset_definitions>")
        z.append("</question>")
        self.zeilen += z

    def rueckmeldungen(self, d):
        return [self.textfeld(tag, d.get(k, "")) + ("<shownumcorrect/>" if tag == "incorrectfeedback" else "")
                for tag, k in (("correctfeedback", "rm_richtig"), ("partiallycorrectfeedback", "rm_teilweise"), ("incorrectfeedback", "rm_falsch"))]

    def ergebnis(self):
        return "\n".join(self.zeilen + ["</quiz>", ""])


def luecken_nummern(text, d):
    """Lueckentext fuer Moodle: [[Wort]] -> [[n]]. Rueckgabe (text, [(wort, gruppe, mehrfach)]): erst die Woerter der Luecken
    (gleiches Wort in derselben Gruppe nur einmal), dann die Ablenker. Beim Ziehen muss ein Wort, das in mehreren Luecken
    gebraucht wird, beliebig oft verwendbar sein."""
    wahl, nummer, zaehler = [], {}, {}
    gruppen = list(d.get("gruppen") or [])
    k = iter(range(10 ** 6))

    def ersetzen(m):
        i = next(k)
        schluessel = (fragen._kurztext(m.group(1), 200), gruppen[i] if i < len(gruppen) else 1)
        if schluessel not in nummer:
            wahl.append(schluessel)
            nummer[schluessel] = len(wahl)
        zaehler[schluessel] = zaehler.get(schluessel, 0) + 1
        return "[[%d]]" % nummer[schluessel]
    text = fragen.LUECKE.sub(ersetzen, text or "")
    for a in d.get("ablenker") or []:
        if (a["wort"], a["gruppe"]) not in nummer:
            nummer[(a["wort"], a["gruppe"])] = 0
            wahl.append((a["wort"], a["gruppe"]))
    return text, [(w, g, bool(d.get("unbegrenzt")) or zaehler.get((w, g), 0) > 1) for w, g in wahl]


def umwandeln(con, konto, teil_id):
    """Unveraendert uebernommene Moodle-Frage (roh) in eine bearbeitbare Teilaufgabe umwandeln (Stufe 4a). Rueckgabe: der Teil
    ohne id; gespeichert wird er erst mit der Aufgabe (der alte Teil faellt dann weg). Bilder kommen erneut in die Sammlung."""
    z = con.execute("SELECT t.typ, t.daten, a.besitzer_id FROM aufgabe_teil t JOIN aufgabe a ON a.id = t.aufgabe_id WHERE t.id = ?",
                    (teil_id,)).fetchone()
    if z is None or z["typ"] != "roh":
        raise FragenFehler("Diese Teilaufgabe gibt es nicht (mehr) unverändert aus Moodle.")
    if not fragen._darf(konto, z["besitzer_id"]):
        raise FragenFehler("Umwandeln darf nur, wer die Aufgabe angelegt hat.")
    xml_text = json.loads(z["daten"]).get("xml")
    try:
        q = ET.fromstring(xml_text or "")
    except ET.ParseError:
        raise FragenFehler("Die gespeicherte Moodle-Frage lässt sich nicht lesen.")
    if q.tag != "question":
        raise FragenFehler("Die gespeicherte Moodle-Frage lässt sich nicht lesen.")
    leser = _Leser(lambda name, roh: fragen.bild_speichern(con, konto["id"], roh, name))
    e = leser.frage(q)
    if e["typ"] not in ("wahrfalsch", "zuordnung", "lueckentext", "anordnung", "bildziel"):
        raise FragenFehler("Fragen der Art „%s“ lassen sich noch nicht umwandeln." % MOODLE_TYPEN.get(q.get("type"), q.get("type")))
    teil, roh = _teil_aus_moodle(e)
    if roh:
        raise FragenFehler("Diese Frage lässt sich nicht umwandeln: Moodle-Daten passen nicht zur Bearbeitung. Sie bleibt unverändert.")
    teil.pop("_umwandlung", None)
    teil.pop("_neu", None)
    return {"teil": teil, "hinweise": leser.hinweise}


def _roh_umbenennen(xml_text, name, punkte, schlagwort=""):
    q = ET.fromstring(xml_text)
    n = q.find("name/text")
    if n is not None:
        n.text = name
    g = q.find("defaultgrade")
    if g is not None:
        g.text = "%.7f" % punkte
    if schlagwort:
        tags = q.find("tags")
        if tags is None:
            tags = ET.SubElement(q, "tags")
        if schlagwort not in [t.text for t in tags.findall("tag/text")]:
            ET.SubElement(ET.SubElement(tags, "tag"), "text").text = schlagwort
    return ET.tostring(q, encoding="unicode")


MAX_KANTE = 1600            # Bilder fuer Moodle-Tests: laengste Kante in Pixel
MAX_BYTES = 300 * 1024


def verkleinert(daten, name):
    """Grosse Bilder fuer den Moodle-Export verkleinern (laengste Kante 1600 px, sonst als JPEG neu kodieren);
    kleine bleiben, wie sie sind. Ohne Pillow: unveraendert."""
    masse = fragen.bild_masse(daten)
    if not masse or (max(masse[1], masse[2]) <= MAX_KANTE and len(daten) <= MAX_BYTES):
        return daten, name
    try:
        from PIL import Image
        import io
        bild = Image.open(io.BytesIO(daten))
        bild.load()
        bild.thumbnail((MAX_KANTE, MAX_KANTE))
        aus = io.BytesIO()
        stamm = name.rsplit(".", 1)[0]
        if bild.mode in ("RGBA", "LA", "P") and masse[0] != "image/jpeg":
            bild.save(aus, "PNG", optimize=True)
            neu, endung = aus.getvalue(), "png"
            if len(neu) > MAX_BYTES:          # Foto als PNG: lieber JPEG auf weissem Grund
                grund = Image.new("RGB", bild.size, (255, 255, 255))
                grund.paste(bild.convert("RGBA"), mask=bild.convert("RGBA").split()[3])
                aus = io.BytesIO()
                grund.save(aus, "JPEG", quality=85, optimize=True)
                neu, endung = aus.getvalue(), "jpg"
        else:
            bild.convert("RGB").save(aus, "JPEG", quality=85, optimize=True)
            neu, endung = aus.getvalue(), "jpg"
        return (neu, "%s.%s" % (stamm, endung)) if len(neu) < len(daten) else (daten, name)
    except Exception:          # kaputtes oder exotisches Bild: lieber unveraendert exportieren
        return daten, name


def buchstabe(nr):
    return chr(64 + nr) if nr <= 26 else str(nr)


def exportieren(con, aufgabe_ids, bauart_vorgabe="beschreibung"):
    """Aufgaben -> Moodle-XML-Text (mit Kategorien)."""
    s = _Schreiber(con)
    letzte = None
    for aid in aufgabe_ids:
        a = fragen._aufgabe(con, aid)
        lf = con.execute("SELECT l.nummer, b.einheit FROM frage_kategorie k JOIN lernfeld l ON l.id = k.lernfeld_id "
                         "JOIN bildungsgang b ON b.id = l.bildungsgang_id WHERE k.id = ?", (a["kategorie_id"],)).fetchone()
        segmente = [fragen._lernfeld_name(lf, lf["einheit"])] + fragen.kategorie_pfad(con, a["kategorie_id"])
        if segmente != letzte:
            s.kategorie(segmente)
            letzte = segmente
        aufgabe_schreiben(s, a, a["name"], bauart_vorgabe)
    return s.ergebnis()


def aufgabe_schreiben(s, a, name, bauart_vorgabe="beschreibung"):
    """Eine Aufgabe als Frage(n): einfache Frage, Beschreibung oder Ausgangstext + Teilaufgaben 'Name A', 'Name B' …"""
    teile = [dict(z) for z in s.con.execute("SELECT * FROM aufgabe_teil WHERE aufgabe_id = ? ORDER BY reihenfolge, id", (a["id"],))]
    for t in teile:
        t["daten"] = json.loads(t["daten"] or "{}")
    rechnung = _rechnung_export(a, teile)
    if not teile:
        s.beschreibung(name, a["text"])
    elif len(teile) == 1 and not a["text"]:
        s.teil(teile[0], name, teile[0]["text"], rechnung)
    else:
        bauart = a["bauart"] or bauart_vorgabe
        if rechnung and set(formel.PLATZHALTER.findall(a["text"] or "")) & {v["name"] for v in rechnung["variablen"]}:
            bauart = "einzeln"   # Moodle setzt Variablen nur in berechneten Fragen ein, nicht in der Beschreibung
        if bauart == "beschreibung" and a["text"]:
            s.beschreibung(name + " Beschreibung", a["text"])
        for nr, t in enumerate(teile, 1):
            text = t["text"] if bauart == "beschreibung" else (a["text"] or "") + t["text"]
            s.teil(t, "%s %s" % (name, buchstabe(nr)), text, rechnung)


def _geteilt_name(aid, v, saetze):
    """Name einer geteilten Variable: eindeutig je Aufgabe und Wertesaetzen (Moodle teilt Datensaetze je Kategorie und
    nimmt bei gleichem Namen und Bereich den vorhandenen, auch nach einer Aenderung)."""
    roh = "%s|%s|%s|%s|%s|%s" % (aid, v["name"], v["von"], v["bis"], v["stellen"], [s[v["name"]] for s in saetze])
    return "%s_lk%s" % (v["name"], hashlib.sha1(roh.encode()).hexdigest()[:5])


def _rechnung_export(a, teile):
    """Rechnung der Aufgabe fuer den Export: Baeume aller Zeilen, bei mehreren berechneten Teilen geteilte Variablen."""
    if not a["rechnung"]:
        return None
    r = json.loads(a["rechnung"])
    r["baeume"] = []
    rechner = [t for t in teile if t["typ"] == "berechnet" and "zeilen" in t["daten"]]
    for t in rechner:
        r["baeume"] += [(z["name"], formel.lesen(z["formel"])) for z in t["daten"]["zeilen"]]
    r["geteilt"] = len(rechner) > 1
    r["umbenennen"] = {v["name"]: _geteilt_name(a["id"], v, r["saetze"]) for v in r["variablen"]} if r["geteilt"] else {}
    return r


def kategorie_aufgaben(con, kid, mit_unterkategorien=True):
    """Ids der Aufgaben einer Kategorie (und ihrer Unterkategorien) in Anzeigereihenfolge."""
    ids = []

    def sammeln(k):
        ids.extend(z[0] for z in con.execute("SELECT id FROM aufgabe WHERE kategorie_id = ? ORDER BY reihenfolge, id", (k,)))
        if mit_unterkategorien:
            for u in con.execute("SELECT id FROM frage_kategorie WHERE eltern_id = ? ORDER BY reihenfolge, id", (k,)).fetchall():
                sammeln(u[0])
    sammeln(kid)
    return ids
