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
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET

from . import db, fragen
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
            schluessel = hashlib.sha1(dateien[name].encode()).hexdigest()
            if schluessel not in self._cache:
                try:
                    roh_bild = base64.b64decode(dateien[name])
                except (ValueError, TypeError):
                    return m.group(0)
                if not fragen.bild_masse(roh_bild):
                    self.bilder["fremd"] += 1
                    self.hinweis("Dateien, die keine PNG-, JPEG- oder GIF-Bilder sind (z. B. SVG), wurden weggelassen.")
                    return m.group(0)
                self.bilder["anzahl"] += 1
                self.bilder["bytes"] += len(roh_bild)
                if len(roh_bild) > GROSS:
                    self.bilder["gross"] += 1
                self._cache[schluessel] = self.bild(name, roh_bild)
            return "/api/aufgabenbild/%d" % self._cache[schluessel]
        return re.sub(r"@@PLUGINFILE@@/([^\"'\s>?#]+)", ersetzen, text)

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
        elif mt in ("calculated", "calculatedsimple"):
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
        else:
            e["typ"] = "roh"
            e["daten"] = {"moodle_typ": mt, "xml": e["xml"]}
            self.hinweis("Fragetypen ohne eigene Bearbeitung (%s) werden unverändert übernommen und so auch wieder exportiert."
                         % MOODLE_TYPEN.get(mt, mt))
        return e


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
    aufgaben = []
    for i, e in enumerate(eintraege):
        if i in benutzt:
            continue
        if i in gruppen:
            basis, teile = gruppen[i]
            aufgaben.append({"name": basis if teile else e["name"], "text": e["text"], "lf": e["lf"], "kategorie": e["kategorie"],
                             "teile": [eintraege[j] for j in teile]})
        else:
            aufgaben.append({"name": e["name"], "text": "", "lf": e["lf"], "kategorie": e["kategorie"], "teile": [e]})
    return aufgaben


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
            "mehrteilig": [{"name": a["name"], "teile": len(a["teile"])} for a in aufgaben if a["text"] and a["teile"]],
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
        jetzt = db.jetzt()
        reihe = con.execute("SELECT COALESCE(MAX(reihenfolge), 0) + 1 FROM aufgabe WHERE kategorie_id = ?", (eltern,)).fetchone()[0]
        aid = con.execute("INSERT INTO aufgabe (kategorie_id, name, text, reihenfolge, quelle, besitzer_id, erstellt, geaendert) "
                          "VALUES (?, ?, ?, ?, 'moodle', ?, ?, ?)", (eltern, name, fragen.bereinigen(a["text"]), reihe, lid, jetzt, jetzt)).lastrowid
        fragen._teile_schreiben(con, lid, aid, fragen.bereinigen(a["text"]), teile)
        angelegt += 1
    if als_roh:
        leser.hinweis("%d Frage(n) ließen sich nicht in die Bearbeitung übernehmen und bleiben unverändert wie aus Moodle." % als_roh)
    gross = [b for b in gross if con.execute("SELECT aufgabe_id FROM aufgabe_bild WHERE id = ?", (b,)).fetchone() is not None]
    return {"aufgaben": angelegt, "uebersprungen": uebersprungen, "kategorien_neu": kategorien_neu, "grosse_bilder": gross,
            "hinweise": leser.hinweise}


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
        elif e["typ"] == "berechnet":
            teil["daten"] = fragen._pruefe_berechnet(teil["daten"])
            for a in teil["daten"]["antworten"]:
                a["feedback"] = fragen.bereinigen(a["feedback"])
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
    def __init__(self, con):
        self.con = con
        self.zeilen = ['<?xml version="1.0" encoding="UTF-8"?>', "<quiz>"]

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
                name, stamm, nr = z["name"], z["name"].rsplit(".", 1), 2
                while name in namen.values():
                    name = "%s-%d.%s" % (stamm[0], nr, stamm[1] if len(stamm) > 1 else "png")
                    nr += 1
                namen[bid] = name
                dateien.append('<file name="%s" path="/" encoding="base64">%s</file>'
                               % (html.escape(name, quote=True), base64.b64encode(z["daten"]).decode()))
            return "@@PLUGINFILE@@/" + urllib.parse.quote(namen[bid])
        text = fragen.BILD_IN_TEXT.sub(ersetzen, text or "")
        return _cdata(text), "".join(dateien)

    def kategorie(self, segmente):
        pfad = "$course$/top/" + "/".join(s.replace("/", "//") for s in segmente)
        self.zeilen.append('<question type="category"><category><text>%s</text></category><info format="html"><text></text></info>'
                           '<idnumber></idnumber></question>' % _esc(pfad))

    def kopf(self, typ, name, text, punkte, abzug, feedback=""):
        return ['<question type="%s">' % typ, "<name><text>%s</text></name>" % _esc(name), self.textfeld("questiontext", text),
                self.textfeld("generalfeedback", feedback), "<defaultgrade>%.7f</defaultgrade>" % punkte,
                "<penalty>%.7f</penalty>" % abzug, "<hidden>0</hidden>", "<idnumber></idnumber>"]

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

    def teil(self, t, name, text):
        d = t["daten"]
        if t["typ"] == "roh":
            self.zeilen.append(_roh_umbenennen(d["xml"], name, t["punkte"]))
            return
        typ = {"multichoice": "multichoice", "numerisch": "numerical", "freitext": "essay"}.get(t["typ"]) or d.get("moodle_typ", "calculated")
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
        elif t["typ"] == "freitext":
            z += ["<responseformat>%s</responseformat>" % d["format"], "<responserequired>%d</responserequired>" % (1 if d["pflicht"] else 0),
                  "<responsefieldlines>%d</responsefieldlines>" % d["zeilen"], "<minwordlimit></minwordlimit>", "<maxwordlimit></maxwordlimit>",
                  "<attachments>%d</attachments>" % d["anhaenge"], "<attachmentsrequired>0</attachmentsrequired>", "<maxbytes>0</maxbytes>",
                  "<filetypeslist></filetypeslist>", self.textfeld("graderinfo", d["bewertungshinweis"]),
                  self.textfeld("responsetemplate", d["vorlage"])]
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

    def ergebnis(self):
        return "\n".join(self.zeilen + ["</quiz>", ""])


def _roh_umbenennen(xml_text, name, punkte):
    q = ET.fromstring(xml_text)
    n = q.find("name/text")
    if n is not None:
        n.text = name
    g = q.find("defaultgrade")
    if g is not None:
        g.text = "%.7f" % punkte
    return ET.tostring(q, encoding="unicode")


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
        teile = [dict(z) for z in con.execute("SELECT * FROM aufgabe_teil WHERE aufgabe_id = ? ORDER BY reihenfolge, id", (aid,))]
        for t in teile:
            t["daten"] = json.loads(t["daten"] or "{}")
        if not teile:
            s.beschreibung(a["name"], a["text"])
        elif len(teile) == 1 and not a["text"]:
            s.teil(teile[0], a["name"], teile[0]["text"])
        else:
            bauart = a["bauart"] or bauart_vorgabe
            if bauart == "beschreibung" and a["text"]:
                s.beschreibung(a["name"] + " Beschreibung", a["text"])
            for nr, t in enumerate(teile, 1):
                text = t["text"] if bauart == "beschreibung" else (a["text"] or "") + t["text"]
                s.teil(t, "%s %s" % (a["name"], buchstabe(nr)), text)
    return s.ergebnis()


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
