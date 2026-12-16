"""Fragensammlung fuer Moodle-Tests und Papiertests (0.34.0, Stufe 1).

Aufbau wie in der Moodle-Fragensammlung: Lernfeld -> Kategorien (Themen, beliebig tief) -> Aufgaben. Eine Aufgabe hat
einen Ausgangstext (HTML, mit Bildern) und Teilaufgaben; eine einfache Frage ist eine Aufgabe mit genau einer
Teilaufgabe und leerem Ausgangstext, eine reine Beschreibung eine Aufgabe ohne Teilaufgaben.

Fragetypen der Teilaufgaben (daten als JSON):
  multichoice  {einzeln, mischen, nummerierung, antworten: [{text, anteil, feedback}]}  (anteil in Prozent)
  numerisch    {antworten: [{wert, toleranz, toleranzart (relativ in Prozent|absolut), anteil, feedback}],
                einheiten: [{name, faktor}], anzeige (auswahl|eingabe|keine), einheit_abzug (0..1),
                einheit_bewertung (1 = Anteil der Antwort, 2 = Anteil der Frage), einheit_links}
  freitext     {format, pflicht, zeilen, anhaenge, bewertungshinweis (HTML), vorlage (HTML)}
  berechnet    aus Moodle uebernommen (Formeln, Variablen mit Wertesaetzen, Einheiten); Bearbeiten folgt in Stufe 2
  wahrfalsch   {richtig (bool), feedback_wahr, feedback_falsch}  (Stufe 4a: eine Aussage je Frage wie in Moodle)
  zuordnung    {mischen, paare: [{frage (HTML), antwort (Text)}], ablenker: [Text]}  (Moodle "match")
  lueckentext  {darstellung (auswahl|ziehen), mischen, unbegrenzt, gruppen: [1..8 je Luecke], ablenker: [{wort, gruppe}]}
               Die Luecken stehen im Fragetext als [[Wort]]; Moodle "gapselect" (auswahl) bzw. "ddwtos" (ziehen)
  anordnung    {elemente: [HTML] in richtiger Reihenfolge, bewertung (Moodle gradingtype), layout, auswahl, anzahl, nummerierung}
               (Stufe 4b, Moodle "ordering")
  berechnet mit "auswahl": berechnete Multiple Choice (Stufe 4b, Moodle "calculatedmulti"): Rechnung wie oben, dazu
               auswahl = {einzeln, mischen, nummerierung, antworten: [{formel, anteil, einheit, feedback}]}; jede Antwort ist eine
               Formel aus Variablen und Zeilen, gerundet wie das Ergebnis (stellen, stellenart)
  bildziel     Bild beschriften (Stufe 4c, Moodle "ddimageortext"): {bild (Id des Hintergrundbilds), elemente [{text, bild (Id
               oder None), gruppe 1-8, unbegrenzt}], ziele [{element (Index), x, y}], mischen}; x/y = linke obere Ecke des
               Zielfelds als Anteil von Bildbreite/-hoehe (0-1), damit Verkleinern die Lage nicht verschiebt. Elemente ohne
               Zielfeld sind Ablenker; mehrere Zielfelder je Element nur mit "unbegrenzt"
  roh          andere Moodle-Fragetypen: {moodle_typ, xml}, werden unveraendert wieder exportiert

Sichtbar ist die Sammlung fuer alle Lehrkraefte (wie die Bausteine der Planung, je Bildungsgang); aendern darf nur,
wer etwas angelegt hat (und Admins). Uebernehmen = Kopie mit sich selbst als Besitzer.

Texte werden beim Speichern bereinigt (nur einfache Formatierung, Tabellen und Bilder der Sammlung). Bilder stehen in
der Datenbank (aufgabe_bild) und werden im Text als /api/aufgabenbild/<id> eingebunden; der Browser verkleinert sie
vor dem Hochladen.
"""
import base64
import html
import html.parser
import json
import math
import re
import struct

from . import db, formel, grunddaten, pdf

natuerlich = grunddaten.natuerlich

TYPEN = {"multichoice": "Multiple Choice", "numerisch": "Numerisch", "freitext": "Freitext", "berechnet": "Berechnet",
         "wahrfalsch": "Wahr/Falsch", "zuordnung": "Zuordnung", "lueckentext": "Lückentext", "anordnung": "Anordnung",
         "berechnet_mc": "Berechnete MC", "bildziel": "Bild beschriften", "roh": "aus Moodle"}
NEU_ERLAUBT = ("multichoice", "numerisch", "freitext", "berechnet", "wahrfalsch", "zuordnung", "lueckentext", "anordnung", "bildziel")   # roh nur beim Import
# Moodle "ordering": Bewertung (gradingtype) und weitere Einstellungen, die beim Import erhalten bleiben
ANORDNUNG_BEWERTUNG = ("ABSOLUTE_POSITION", "RELATIVE_NEXT_EXCLUDE_LAST", "ALL_OR_NOTHING", "RELATIVE_NEXT_INCLUDE_LAST",
                       "RELATIVE_ONE_PREVIOUS_AND_NEXT", "RELATIVE_ALL_PREVIOUS_AND_NEXT", "LONGEST_ORDERED_SUBSET",
                       "LONGEST_CONTIGUOUS_SUBSET", "RELATIVE_TO_CORRECT")
NUMMERIERUNGEN = ("abc", "ABCD", "123", "iii", "IIII", "none")
LUECKE = re.compile(r"\[\[([^\[\]]{1,300}?)\]\]")      # Luecke im Text eines Lueckentexts: [[Wort]]
MAX_GRUPPE = 8                                        # Moodle: Gruppen 1 bis 8
BAUARTEN = ("beschreibung", "einzeln")                      # mehrteilige Aufgaben fuer Moodle (Standard: beschreibung)
NUMMERIERUNG = ("abc", "ABCD", "123", "iii", "IIII", "none")
MAX_TEXT = 200000
MAX_BILD = 8 * 1024 * 1024
BILD_URL = re.compile(r"^/api/aufgabenbild/(\d+)$")
BILD_IN_TEXT = re.compile(r"/api/aufgabenbild/(\d+)")
BILD_ADRESSE = "/api/aufgabenbild/%d"


def _adresse_id(adresse):
    m = BILD_IN_TEXT.search(adresse or "")
    return int(m.group(1)) if m else None

VORGABEN = {"toleranz": 1.0, "toleranzart": "relativ", "stellen": 4, "stellenart": "signifikant", "einheit_abzug": 0.1,
            "abzug": 0.3333333, "wertesaetze": 20, "winkel": "grad", "vorsaetze": {"A": ["µ", "m", ""], "V": ["m", "", "k"], "Ω": ["", "k", "M"], "W": ["m", "", "k"]}}
VORSAETZE = {"p": 1e12, "n": 1e9, "µ": 1e6, "m": 1e3, "": 1.0, "k": 1e-3, "M": 1e-6, "G": 1e-9}


class FragenFehler(Exception):
    """Fehler mit einer Meldung, die direkt in der Oberflaeche erscheinen darf."""


# --- Texte bereinigen ---

ERLAUBT = {"p", "br", "b", "strong", "i", "em", "u", "sup", "sub", "ul", "ol", "li", "table", "thead", "tbody", "tr",
           "td", "th", "span", "div", "img", "h3", "h4", "pre", "code", "hr", "blockquote"}
LEER = {"br", "img", "hr"}
OHNE_INHALT = {"script", "style", "head", "title", "iframe", "object", "embed", "template", "noscript", "svg", "math",
               "textarea", "select", "button"}
AUSRICHTUNG = re.compile(r"text-align\s*:\s*(left|center|right|justify)", re.I)
BREITE = re.compile(r"(?:^|;)\s*width\s*:\s*(\d{1,3}(?:\.\d+)?)\s*(%|px)", re.I)


class _Reiniger(html.parser.HTMLParser):
    def __init__(self, bild_erlaubt):
        super().__init__(convert_charrefs=True)
        self.aus, self.offen, self.weg = [], [], 0
        self.bild_erlaubt = bild_erlaubt

    def handle_starttag(self, tag, attrs):
        if tag in OHNE_INHALT:
            if tag not in LEER:
                self.weg += 1
            return
        if self.weg or tag not in ERLAUBT:
            return
        a = dict((k, v or "") for k, v in attrs)
        teile = [tag]
        if tag == "img":
            m = BILD_URL.match(a.get("src", "").strip())
            if not m or not self.bild_erlaubt(int(m.group(1))):
                return
            teile.append('src="/api/aufgabenbild/%s"' % m.group(1))
            teile.append('alt="%s"' % html.escape(a.get("alt", "")[:200], quote=True))
            b = BREITE.search(a.get("style", ""))
            if b and 0 < float(b.group(1)) <= (100 if b.group(2) == "%" else 2000):
                teile.append('style="width:%s%s"' % (b.group(1), b.group(2)))
            elif a.get("width", "").isdigit() and 0 < int(a["width"]) <= 2000:
                teile.append('style="width:%spx"' % a["width"])
        elif tag in ("td", "th"):
            for k in ("colspan", "rowspan"):
                if a.get(k, "").isdigit() and 1 <= int(a[k]) <= 50:
                    teile.append('%s="%s"' % (k, a[k]))
        if tag in ("p", "div", "td", "th", "h3", "h4"):
            r = AUSRICHTUNG.search(a.get("style", ""))
            if r and r.group(1).lower() != "left":
                teile.append('style="text-align:%s"' % r.group(1).lower())
        self.aus.append("<%s>" % " ".join(teile))
        if tag not in LEER:
            self.offen.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in LEER and self.offen and self.offen[-1] == tag:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in OHNE_INHALT:
            if tag not in LEER and self.weg:
                self.weg -= 1
            return
        if self.weg or tag not in self.offen:
            return
        while self.offen:
            t = self.offen.pop()
            self.aus.append("</%s>" % t)
            if t == tag:
                break

    def handle_data(self, data):
        if not self.weg:
            self.aus.append(html.escape(data, quote=False))

    def ergebnis(self):
        self.close()
        while self.offen:
            self.aus.append("</%s>" % self.offen.pop())
        return "".join(self.aus)


def bereinigen(text, bild_erlaubt=lambda bid: True):
    """HTML auf die erlaubten Elemente kuerzen. Bilder nur aus der Sammlung (bild_erlaubt(id) entscheidet)."""
    if not text:
        return ""
    if not isinstance(text, str):
        raise FragenFehler("Ungültiger Text.")
    if len(text) > MAX_TEXT:
        raise FragenFehler("Der Text ist zu lang.")
    r = _Reiniger(bild_erlaubt)
    r.feed(text)
    aus = r.ergebnis().strip()
    leer = re.sub(r"<(p|div|br|span)>|</(p|div|span)>|&nbsp;|\s", "", aus.replace("\xa0", ""))
    return aus if leer else ""


def nur_text(text):
    """HTML -> reiner Text (fuer Listen und Antworten)."""
    t = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</tr>", " ", text or "", flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\s+", " ", t).strip()


def text_aus_klartext(text):
    """Klartext (z. B. Moodle 'moodle_auto_format' ohne HTML) -> HTML mit Zeilenumbruechen."""
    return "<br>".join(html.escape(z, quote=False) for z in (text or "").strip().split("\n")) if text and text.strip() else ""


# --- Hilfen ---

def _zahl(wert, feld, minimum=None, maximum=None):
    if isinstance(wert, str):
        wert = wert.strip().replace(" ", "").replace(",", ".")
    try:
        z = float(wert)
    except (TypeError, ValueError):
        raise FragenFehler("Bitte %s als Zahl angeben." % feld)
    if not math.isfinite(z) or (minimum is not None and z < minimum) or (maximum is not None and z > maximum):
        raise FragenFehler("%s liegt außerhalb des erlaubten Bereichs." % feld[:1].upper() + feld[1:])
    return z


def _name(wert, feld="einen Namen", max_len=200):
    t = " ".join(str(wert or "").split())
    if not t:
        raise FragenFehler("Bitte %s angeben." % feld)
    if len(t) > max_len:
        raise FragenFehler("Der Name ist zu lang (höchstens %d Zeichen)." % max_len)
    return t


def _id(wert):
    try:
        return int(wert) if wert not in (None, "") else None
    except (TypeError, ValueError):
        raise FragenFehler("Ungültige Angabe.")


def _darf(konto, besitzer_id):
    return konto["rolle"] == "admin" or besitzer_id == konto["id"]


def lf_schluessel(nummer):
    """'LF 9', 'Lernfeld 09', '9' -> '9' (zum Vergleichen); '12a' -> '12a'."""
    m = re.search(r"0*(\d+)\s*([a-z]?)\s*$", str(nummer or "").strip().lower())
    return m.group(1) + m.group(2) if m else str(nummer or "").strip().lower()


def _lernfeld_name(lf, einheit="lernfeld"):
    """Name des obersten Kategorie-Segments in Moodle, z. B. 'Lernfeld 09'."""
    schluessel = lf_schluessel(lf["nummer"])
    m = re.match(r"(\d+)(.*)$", schluessel)
    nummer = m.group(1).zfill(2) + m.group(2) if m else str(lf["nummer"])
    return ("Modul " if einheit == "modul" else "Lernfeld ") + nummer


# --- Vorgaben je Lehrkraft (Standardwerte neuer Fragen) ---

def vorgaben(con, lid):
    v = json.loads(json.dumps(VORGABEN))
    try:
        eigen = json.loads(db.einstellung(con, "fragen_vorgaben:%d" % lid, "{}") or "{}")
    except ValueError:
        eigen = {}
    if isinstance(eigen, dict):
        v.update({k: eigen[k] for k in VORGABEN if k in eigen})
    return v


def vorgaben_setzen(con, lid, daten):
    v = {
        "toleranz": _zahl(daten.get("toleranz"), "die Toleranz", 0, 100),
        "toleranzart": daten.get("toleranzart") if daten.get("toleranzart") in ("relativ", "absolut") else "relativ",
        "stellen": int(_zahl(daten.get("stellen"), "die Stellen", 1, 10)),
        "stellenart": daten.get("stellenart") if daten.get("stellenart") in ("signifikant", "nachkomma") else "signifikant",
        "einheit_abzug": _zahl(daten.get("einheit_abzug"), "den Abzug bei falscher Einheit", 0, 1),
        "abzug": _zahl(daten.get("abzug"), "den Abzug je Wiederholung", 0, 1),
        "wertesaetze": int(_zahl(daten.get("wertesaetze", 20), "die Anzahl der Wertesätze", 1, 100)),
        "winkel": "bogen" if daten.get("winkel") == "bogen" else "grad",
    }
    vs = daten.get("vorsaetze") or {}
    if not isinstance(vs, dict) or len(vs) > 40:
        raise FragenFehler("Ungültige Vorsatzzeichen.")
    v["vorsaetze"] = {}
    for einheit, liste in vs.items():
        einheit = _name(einheit, "eine Einheit", 20)
        if not isinstance(liste, list) or any(x not in VORSAETZE for x in liste):
            raise FragenFehler("Unbekanntes Vorsatzzeichen bei %s." % einheit)
        v["vorsaetze"][einheit] = [x for x in VORSAETZE if x in liste]
    db.einstellung_setzen(con, "fragen_vorgaben:%d" % lid, json.dumps(v, ensure_ascii=False))
    return v


# --- Kategorien ---

def _kategorie(con, kid):
    z = con.execute("SELECT * FROM frage_kategorie WHERE id = ?", (kid,)).fetchone()
    if z is None:
        raise FragenFehler("Diese Kategorie gibt es nicht.")
    return z


def kategorie_pfad(con, kid):
    """[Name, ...] von oben (unter dem Lernfeld) bis zur Kategorie."""
    pfad = []
    while kid:
        k = _kategorie(con, kid)
        pfad.insert(0, k["name"])
        kid = k["eltern_id"]
    return pfad


def sammlung(con, bildungsgang_id):
    """Lernfelder eines Bildungsgangs mit ihrem Kategorienbaum (flach, mit eltern_id und Anzahl der Aufgaben)."""
    lernfelder = [dict(z) for z in con.execute("SELECT id, nummer, name FROM lernfeld WHERE bildungsgang_id = ? AND aktiv = 1",
                                               (bildungsgang_id,))]
    lernfelder.sort(key=lambda lf: natuerlich(lf["nummer"]))
    namen = {z["id"]: z["name"] for z in con.execute("SELECT id, name FROM lehrkraft")}
    anzahl = {z[0]: z[1] for z in con.execute("SELECT kategorie_id, COUNT(*) FROM aufgabe GROUP BY kategorie_id")}
    for lf in lernfelder:
        lf["kategorien"] = []
        for z in con.execute("SELECT * FROM frage_kategorie WHERE lernfeld_id = ? ORDER BY reihenfolge, id", (lf["id"],)):
            lf["kategorien"].append({"id": z["id"], "name": z["name"], "eltern_id": z["eltern_id"], "besitzer_id": z["besitzer_id"],
                                     "besitzer": namen.get(z["besitzer_id"], ""), "aufgaben": anzahl.get(z["id"], 0)})
        lf["aufgaben"] = sum(k["aufgaben"] for k in lf["kategorien"])
    return lernfelder


def kategorie_speichern(con, konto, daten, kid=None):
    name = _name(daten.get("name"), "einen Namen für die Kategorie", 100)
    if kid is not None:
        k = _kategorie(con, kid)
        if not _darf(konto, k["besitzer_id"]):
            raise FragenFehler("Umbenennen darf nur, wer die Kategorie angelegt hat.")
        con.execute("UPDATE frage_kategorie SET name = ? WHERE id = ?", (name, kid))
        return kid
    eltern = _id(daten.get("eltern_id"))
    if eltern is not None:
        lfid = _kategorie(con, eltern)["lernfeld_id"]
    else:
        lfid = _id(daten.get("lernfeld_id"))
        if lfid is None or con.execute("SELECT 1 FROM lernfeld WHERE id = ?", (lfid,)).fetchone() is None:
            raise FragenFehler("Bitte ein Lernfeld wählen.")
    return _kategorie_anlegen(con, konto["id"], lfid, eltern, name)


def _kategorie_anlegen(con, lid, lfid, eltern, name):
    reihe = con.execute("SELECT COALESCE(MAX(reihenfolge), 0) + 1 FROM frage_kategorie WHERE lernfeld_id = ? AND "
                        "COALESCE(eltern_id, 0) = ?", (lfid, eltern or 0)).fetchone()[0]
    return con.execute("INSERT INTO frage_kategorie (lernfeld_id, eltern_id, name, reihenfolge, besitzer_id, erstellt) "
                       "VALUES (?, ?, ?, ?, ?, ?)", (lfid, eltern, name, reihe, lid, db.jetzt())).lastrowid


def _unterkategorien(con, kid):
    ids, offen = [], [kid]
    while offen:
        k = offen.pop()
        ids.append(k)
        offen.extend(z[0] for z in con.execute("SELECT id FROM frage_kategorie WHERE eltern_id = ?", (k,)))
    return ids


def kategorie_loeschen(con, konto, kid):
    k = _kategorie(con, kid)
    if not _darf(konto, k["besitzer_id"]):
        raise FragenFehler("Löschen darf nur, wer die Kategorie angelegt hat.")
    ids = _unterkategorien(con, kid)
    fremd = con.execute("SELECT COUNT(*) FROM aufgabe WHERE kategorie_id IN (%s) AND COALESCE(besitzer_id, 0) != ?"
                        % ",".join("?" * len(ids)), (*ids, konto["id"])).fetchone()[0]
    if fremd and konto["rolle"] != "admin":
        raise FragenFehler("In der Kategorie liegen Aufgaben von anderen (%d). Sie bleibt deshalb stehen." % fremd)
    con.execute("DELETE FROM frage_kategorie WHERE id = ?", (kid,))


# --- Bilder ---

def bild_masse(daten):
    """(Typ, Breite, Hoehe) fuer PNG, JPEG und GIF, sonst None."""
    if daten[:8] == b"\x89PNG\r\n\x1a\n" and len(daten) > 24 and daten[12:16] == b"IHDR":
        b, h = struct.unpack(">II", daten[16:24])
        return "image/png", b, h
    if daten[:6] in (b"GIF87a", b"GIF89a") and len(daten) > 10:
        b, h = struct.unpack("<HH", daten[6:10])
        return "image/gif", b, h
    if daten[:3] == b"\xff\xd8\xff":
        m = pdf.jpeg_masse(daten)
        if m:
            return "image/jpeg", m[0], m[1]
    return None


ENDUNG = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif"}


def _bild_daten(daten):
    if isinstance(daten, str):
        if daten.startswith("data:"):
            daten = daten.partition(",")[2]
        try:
            daten = base64.b64decode(daten, validate=True)
        except (ValueError, TypeError):
            raise FragenFehler("Das Bild ist beschädigt.")
    if not isinstance(daten, (bytes, bytearray)) or not daten:
        raise FragenFehler("Kein Bild übertragen.")
    if len(daten) > MAX_BILD:
        raise FragenFehler("Das Bild ist zu groß (höchstens %d MB)." % (MAX_BILD // (1024 * 1024)))
    art = bild_masse(daten)
    if not art or not (0 < art[1] <= 10000 and 0 < art[2] <= 10000):
        raise FragenFehler("Das ist kein lesbares Bild (PNG, JPEG oder GIF).")
    return bytes(daten), art


def _bildname(name, typ):
    stamm = re.sub(r"[^A-Za-z0-9ÄÖÜäöüß_. -]", "", (name or "").rsplit(".", 1)[0]).strip()[:60] or "bild"
    return "%s.%s" % (stamm, ENDUNG[typ])


def bild_speichern(con, lid, daten, name="", aufgabe_id=None):
    roh, (typ, b, h) = _bild_daten(daten)
    # liegengebliebene Bilder (hochgeladen, Aufgabe nie gespeichert) nach einem Tag aufraeumen
    con.execute("DELETE FROM aufgabe_bild WHERE aufgabe_id IS NULL AND erstellt < datetime(?, '-1 day')", (db.jetzt(),))
    return con.execute("INSERT INTO aufgabe_bild (aufgabe_id, besitzer_id, name, typ, daten, breite, hoehe, erstellt) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (aufgabe_id, lid, _bildname(name, typ), typ, roh, b, h, db.jetzt())).lastrowid


def bild(con, bid):
    z = con.execute("SELECT typ, daten FROM aufgabe_bild WHERE id = ?", (bid,)).fetchone()
    if z is None:
        raise FragenFehler("Dieses Bild gibt es nicht.")
    return z["typ"], z["daten"]


def bild_ersetzen(con, konto, bid, daten):
    """Bild durch eine (verkleinerte) Fassung ersetzen; Adresse und Einbindung bleiben."""
    z = con.execute("SELECT b.*, a.besitzer_id AS a_besitzer FROM aufgabe_bild b LEFT JOIN aufgabe a ON a.id = b.aufgabe_id "
                    "WHERE b.id = ?", (bid,)).fetchone()
    if z is None:
        raise FragenFehler("Dieses Bild gibt es nicht.")
    if not _darf(konto, z["a_besitzer"] if z["aufgabe_id"] else z["besitzer_id"]):
        raise FragenFehler("Ändern darf nur, wer die Aufgabe angelegt hat.")
    roh, (typ, b, h) = _bild_daten(daten)
    con.execute("UPDATE aufgabe_bild SET daten = ?, typ = ?, breite = ?, hoehe = ?, name = ? WHERE id = ?",
                (roh, typ, b, h, _bildname(z["name"], typ), bid))
    return {"id": bid, "bytes": len(roh), "breite": b, "hoehe": h}


def _bilder_zuordnen(con, lid, aid, texte):
    """Nach dem Speichern: Bilder in den Texten gehoeren zur Aufgabe. Bilder einer anderen Aufgabe (kopiert) werden
    verdoppelt und umgeschrieben; nicht mehr benutzte Bilder der Aufgabe fallen weg. Rueckgabe: Texte (umgeschrieben)."""
    ersatz = {}
    for t in texte:
        for bid in set(int(x) for x in BILD_IN_TEXT.findall(t)):
            if bid in ersatz:
                continue
            z = con.execute("SELECT * FROM aufgabe_bild WHERE id = ?", (bid,)).fetchone()
            if z is None:
                continue
            if z["aufgabe_id"] == aid:
                ersatz[bid] = bid
            elif z["aufgabe_id"] is None and z["besitzer_id"] == lid:
                con.execute("UPDATE aufgabe_bild SET aufgabe_id = ? WHERE id = ?", (aid, bid))
                ersatz[bid] = bid
            else:
                ersatz[bid] = con.execute("INSERT INTO aufgabe_bild (aufgabe_id, besitzer_id, name, typ, daten, breite, hoehe, erstellt) "
                                          "SELECT ?, ?, name, typ, daten, breite, hoehe, ? FROM aufgabe_bild WHERE id = ?",
                                          (aid, lid, db.jetzt(), bid)).lastrowid
    neu = [BILD_IN_TEXT.sub(lambda m: "/api/aufgabenbild/%d" % ersatz.get(int(m.group(1)), int(m.group(1))), t) for t in texte]
    behalten = set(ersatz.values())
    for z in con.execute("SELECT id FROM aufgabe_bild WHERE aufgabe_id = ?", (aid,)).fetchall():
        if z["id"] not in behalten:
            con.execute("DELETE FROM aufgabe_bild WHERE id = ?", (z["id"],))
    return neu


# --- Aufgaben ---

def _aufgabe(con, aid):
    z = con.execute("SELECT * FROM aufgabe WHERE id = ?", (aid,)).fetchone()
    if z is None:
        raise FragenFehler("Diese Aufgabe gibt es nicht.")
    return z


def _teil_dict(z):
    d = dict(z)
    d["daten"] = json.loads(z["daten"] or "{}")
    if d["typ"] == "roh":
        d["daten"] = {"moodle_typ": d["daten"].get("moodle_typ", "")}   # das rohe XML braucht die Oberflaeche nicht
    return d


def typ_schluessel(t):
    """Typ fuer Anzeige und Liste: berechnete Multiple Choice ist ein berechneter Teil mit Antwortliste."""
    d = t["daten"] if isinstance(t["daten"], dict) else json.loads(t["daten"] or "{}")
    return "berechnet_mc" if t["typ"] == "berechnet" and "auswahl" in d else t["typ"]


def hinweise_teil(t):
    """Kurze Warnungen fuer die Liste (z. B. Toleranz 0)."""
    h = []
    d = t["daten"] if isinstance(t["daten"], dict) else json.loads(t["daten"] or "{}")
    if t["typ"] == "numerisch":
        if any(float(a.get("toleranz") or 0) == 0 for a in d.get("antworten", []) if float(a.get("anteil") or 0) > 0):
            h.append("Toleranz 0")
        if any("$" in e.get("name", "") or "\\" in e.get("name", "") for e in d.get("einheiten", [])):
            h.append("LaTeX in Einheit")
        if any(e.get("name", "").endswith("ω") or e.get("name", "") == "ω" for e in d.get("einheiten", [])):
            h.append("ω statt Ω?")
    elif t["typ"] == "berechnet" and "zeilen" in d and "auswahl" not in d:
        if float(d.get("toleranz") or 0) == 0:
            h.append("Toleranz 0")
    elif t["typ"] == "lueckentext" and d.get("darstellung") == "auswahl":
        woerter = luecken_woerter(t.get("text") or "")
        gruppen = (d.get("gruppen") or []) + [1] * len(woerter)
        for g in set(gruppen[:len(woerter)]):
            alle = {w for w, x in zip(woerter, gruppen) if x == g} | {a["wort"] for a in d.get("ablenker", []) if a.get("gruppe") == g}
            if len(alle) < 2:
                h.append("Lücke ohne Auswahl")
                break
    return h


def aufgabe_holen(con, konto, aid):
    a = dict(_aufgabe(con, aid))
    a["rechnung"] = json.loads(a["rechnung"]) if a.get("rechnung") else {}
    a["teile"] = [_teil_dict(z) for z in con.execute("SELECT * FROM aufgabe_teil WHERE aufgabe_id = ? ORDER BY reihenfolge, id", (aid,))]
    a["darf"] = _darf(konto, a["besitzer_id"])
    a["kategorie_pfad"] = kategorie_pfad(con, a["kategorie_id"])
    lf = con.execute("SELECT l.id, l.nummer, l.name, l.bildungsgang_id FROM lernfeld l JOIN frage_kategorie k ON k.lernfeld_id = l.id "
                     "WHERE k.id = ?", (a["kategorie_id"],)).fetchone()
    a["lernfeld"] = dict(lf) if lf else None
    z = con.execute("SELECT name FROM lehrkraft WHERE id = ?", (a["besitzer_id"],)).fetchone()
    a["besitzer"] = z["name"] if z else ""
    a["bilder"] = [dict(b) for b in con.execute("SELECT id, name, typ, breite, hoehe, LENGTH(daten) AS bytes FROM aufgabe_bild "
                                                "WHERE aufgabe_id = ?", (aid,))]
    return a


def aufgaben(con, konto, kid):
    """Aufgaben einer Kategorie fuer die Liste."""
    _kategorie(con, kid)
    namen = {z["id"]: z["name"] for z in con.execute("SELECT id, name FROM lehrkraft")}
    aus = []
    for a in con.execute("SELECT * FROM aufgabe WHERE kategorie_id = ? ORDER BY reihenfolge, id", (kid,)):
        teile = [dict(t) for t in con.execute("SELECT typ, punkte, daten, text FROM aufgabe_teil WHERE aufgabe_id = ? "
                                              "ORDER BY reihenfolge, id", (a["id"],))]
        hinweise = []
        for t in teile:
            hinweise += [x for x in hinweise_teil(t) if x not in hinweise]
        vorschau = nur_text(a["text"] or (teile[0]["text"] if teile else ""))
        aus.append({"id": a["id"], "name": a["name"], "besitzer": namen.get(a["besitzer_id"], ""), "darf": _darf(konto, a["besitzer_id"]),
                    "typen": [typ_schluessel(t) for t in teile], "punkte": round(sum(t["punkte"] for t in teile), 4),
                    "teile": len(teile), "vorschau": vorschau[:160], "hinweise": hinweise,
                    "bilder": con.execute("SELECT COUNT(*) FROM aufgabe_bild WHERE aufgabe_id = ?", (a["id"],)).fetchone()[0]})
    return aus


def _anteil(wert):
    return _zahl(wert if wert not in (None, "") else 0, "den Anteil", -100, 100)


def _pruefe_multichoice(d, bild_ok=lambda bid: True):
    antworten = d.get("antworten")
    if not isinstance(antworten, list) or len(antworten) < 2:
        raise FragenFehler("Multiple Choice braucht mindestens zwei Antworten.")
    if len(antworten) > 30:
        raise FragenFehler("Zu viele Antworten.")
    aus = []
    for a in antworten:
        text = bereinigen(str(a.get("text") or ""), bild_ok)
        if not text:
            raise FragenFehler("Bitte alle Antworten ausfüllen (oder leere entfernen).")
        aus.append({"text": text, "anteil": _anteil(a.get("anteil")), "feedback": bereinigen(str(a.get("feedback") or ""), bild_ok)})
    einzeln = bool(d.get("einzeln", True))
    if einzeln and not any(abs(a["anteil"] - 100) < 1e-6 for a in aus):
        raise FragenFehler("Bitte die richtige Antwort markieren.")
    if not einzeln and sum(a["anteil"] for a in aus if a["anteil"] > 0) < 99.9:
        raise FragenFehler("Bitte mindestens eine richtige Antwort markieren.")
    return {"einzeln": einzeln, "mischen": bool(d.get("mischen", True)),
            "nummerierung": d.get("nummerierung") if d.get("nummerierung") in NUMMERIERUNG else "abc", "antworten": aus}


def _pruefe_wahrfalsch(d, bild_ok=lambda bid: True):
    return {"richtig": d.get("richtig", True) not in (False, 0, "0", "false", "falsch"),
            "feedback_wahr": bereinigen(str(d.get("feedback_wahr") or ""), bild_ok),
            "feedback_falsch": bereinigen(str(d.get("feedback_falsch") or ""), bild_ok)}


RUECKMELDUNGEN = ("rm_richtig", "rm_teilweise", "rm_falsch")   # kombinierte Rueckmeldungen aus Moodle (nur durchgereicht)


def _rueckmeldungen(d, bild_ok):
    return {k: bereinigen(str(d[k]), bild_ok) for k in RUECKMELDUNGEN if d.get(k)}


def _kurztext(wert, max_len=300):
    """Antwort einer Zuordnung bzw. Wort eines Lueckentexts: reiner Text in einer Zeile (Moodle zeigt dort kein HTML)."""
    return " ".join(nur_text(str(wert or "")).split())[:max_len]


def _pruefe_zuordnung(d, bild_ok=lambda bid: True):
    paare = d.get("paare")
    if not isinstance(paare, list) or len(paare) < 2:
        raise FragenFehler("Eine Zuordnung braucht mindestens zwei Paare.")
    if len(paare) > 30:
        raise FragenFehler("Höchstens 30 Paare.")
    aus = []
    for nr, x in enumerate(paare, 1):
        frage = bereinigen(str((x or {}).get("frage") or ""), bild_ok)
        antwort = _kurztext((x or {}).get("antwort"))
        if not frage or not antwort:
            raise FragenFehler("Bitte bei Paar %d links und rechts etwas eintragen (oder das Paar entfernen)." % nr)
        aus.append({"frage": frage, "antwort": antwort})
    ablenker = d.get("ablenker") or []
    if not isinstance(ablenker, list) or len(ablenker) > 20:
        raise FragenFehler("Höchstens 20 Ablenker.")
    ablenker = [w for w in (_kurztext(a) for a in ablenker) if w]
    if len({a["antwort"] for a in aus} | set(ablenker)) < 3:
        raise FragenFehler("Moodle verlangt rechts mindestens drei verschiedene Antworten. Bitte ein drittes Paar oder einen Ablenker ergänzen.")
    return dict({"mischen": d.get("mischen", True) not in (False, 0, "0", "false"), "paare": aus, "ablenker": ablenker},
                **_rueckmeldungen(d, bild_ok))


def _pruefe_anordnung(d, bild_ok=lambda bid: True):
    elemente = d.get("elemente")
    if not isinstance(elemente, list) or len(elemente) < 2:
        raise FragenFehler("Eine Anordnung braucht mindestens zwei Elemente.")
    if len(elemente) > 30:
        raise FragenFehler("Höchstens 30 Elemente.")
    aus = []
    for nr, x in enumerate(elemente, 1):
        x = bereinigen(str(x or ""), bild_ok)
        if not nur_text(x) and "<img" not in x:
            raise FragenFehler("Element %d ist leer. Bitte etwas eintragen oder das Element entfernen." % nr)
        aus.append(x)
    if len({nur_text(x) for x in aus if "<img" not in x}) < len([x for x in aus if "<img" not in x]):
        raise FragenFehler("Zwei Elemente sind gleich. Moodle könnte sie nicht unterscheiden.")
    anzahl = int(_zahl(d.get("anzahl") or 0, "die Anzahl", 0, len(aus)))
    auswahl = d.get("auswahl") if d.get("auswahl") in ("ALL", "RANDOM", "CONTIGUOUS") else "ALL"
    return dict({"elemente": aus,
                 "bewertung": d.get("bewertung") if d.get("bewertung") in ANORDNUNG_BEWERTUNG else "ABSOLUTE_POSITION",
                 "layout": "HORIZONTAL" if d.get("layout") == "HORIZONTAL" else "VERTICAL",
                 "auswahl": auswahl, "anzahl": anzahl if auswahl != "ALL" else 0,
                 "nummerierung": d.get("nummerierung") if d.get("nummerierung") in NUMMERIERUNGEN else "none"},
                **_rueckmeldungen(d, bild_ok))


def _bild_id(x, bild_ok, was):
    try:
        bid = int(x)
    except (TypeError, ValueError):
        raise FragenFehler("Bitte %s einsetzen." % was)
    if bid <= 0 or not bild_ok(bid):
        raise FragenFehler("Das Bild für %s gibt es nicht (mehr)." % was)
    return bid


def _pruefe_bildziel(d, bild_ok=lambda bid: True):
    """Bild beschriften: Hintergrundbild, Ziehelemente (Text oder kleines Bild) und Zielfelder."""
    bild = _bild_id(d.get("bild"), bild_ok, "das Hintergrundbild")
    elemente = d.get("elemente")
    if not isinstance(elemente, list) or not elemente:
        raise FragenFehler("Bitte mindestens ein Ziehelement anlegen.")
    if len(elemente) > 40:
        raise FragenFehler("Höchstens 40 Ziehelemente.")
    aus = []
    for nr, x in enumerate(elemente, 1):
        x = x if isinstance(x, dict) else {}
        text = " ".join(nur_text(str(x.get("text") or "")).split())[:100]
        eb = _bild_id(x["bild"], bild_ok, "Element %d" % nr) if x.get("bild") else None
        if not text and eb is None:
            raise FragenFehler("Element %d ist leer. Bitte einen Begriff oder ein Bild eintragen oder das Element entfernen." % nr)
        aus.append({"text": text, "bild": eb, "gruppe": _gruppe(x.get("gruppe")), "unbegrenzt": x.get("unbegrenzt") in (True, 1, "1", "true")})
    ziele = d.get("ziele")
    if not isinstance(ziele, list) or not ziele:
        raise FragenFehler("Bitte mindestens ein Zielfeld ins Bild setzen.")
    if len(ziele) > 40:
        raise FragenFehler("Höchstens 40 Zielfelder.")
    zaus, belegt = [], {}
    for z in ziele:
        z = z if isinstance(z, dict) else {}
        try:
            i = int(z.get("element"))
        except (TypeError, ValueError):
            i = -1
        if not 0 <= i < len(aus):
            raise FragenFehler("Ein Zielfeld gehört zu keinem Element.")
        belegt[i] = belegt.get(i, 0) + 1
        if belegt[i] > 1 and not aus[i]["unbegrenzt"]:
            raise FragenFehler("Element %d hat mehrere Zielfelder. Dafür bitte „beliebig oft verwendbar“ anhaken." % (i + 1))
        zaus.append({"element": i, "x": round(_zahl(z.get("x"), "die Lage", 0, 1), 4), "y": round(_zahl(z.get("y"), "die Lage", 0, 1), 4)})
    return dict({"bild": bild, "elemente": aus, "ziele": zaus, "mischen": d.get("mischen", True) not in (False, 0, "0", "false")},
                **_rueckmeldungen(d, bild_ok))


def luecken_woerter(text):
    """Woerter der Luecken [[Wort]] im Text, in Reihenfolge."""
    return [_kurztext(m, 200) for m in LUECKE.findall(text or "")]


def _gruppe(wert):
    try:
        g = int(wert)
    except (TypeError, ValueError):
        return 1
    return g if 1 <= g <= MAX_GRUPPE else 1


def _pruefe_lueckentext(d, text, bild_ok=lambda bid: True):
    woerter = luecken_woerter(text)
    if not woerter:
        raise FragenFehler("Bitte im Text mindestens eine Lücke markieren: das Wort in doppelte eckige Klammern setzen, z. B. [[Stern]].")
    if len(woerter) > 50:
        raise FragenFehler("Höchstens 50 Lücken.")
    if not all(woerter):
        raise FragenFehler("Eine Lücke ist leer. Bitte zwischen [[ und ]] das richtige Wort eintragen.")
    gruppen = d.get("gruppen") if isinstance(d.get("gruppen"), list) else []
    gruppen = [_gruppe(g) for g in gruppen[:len(woerter)]] + [1] * max(0, len(woerter) - len(gruppen))
    ablenker = d.get("ablenker") or []
    if not isinstance(ablenker, list) or len(ablenker) > 40:
        raise FragenFehler("Höchstens 40 Ablenker.")
    aus = []
    for a in ablenker:
        wort = _kurztext((a or {}).get("wort") if isinstance(a, dict) else a, 200)
        if wort and "[" not in wort and "]" not in wort:
            aus.append({"wort": wort, "gruppe": _gruppe((a or {}).get("gruppe") if isinstance(a, dict) else 1)})
    return dict({"darstellung": "ziehen" if d.get("darstellung") == "ziehen" else "auswahl",
                 "mischen": d.get("mischen", True) not in (False, 0, "0", "false"), "unbegrenzt": bool(d.get("unbegrenzt")),
                 "gruppen": gruppen, "ablenker": aus}, **_rueckmeldungen(d, bild_ok))


def _einheiten(liste):
    if not isinstance(liste, list) or len(liste) > 20:
        raise FragenFehler("Ungültige Einheiten.")
    aus, namen = [], set()
    for e in liste:
        name = str(e.get("name") or "").strip()
        if not name:
            continue
        if len(name) > 30:
            raise FragenFehler("Der Einheitenname „%s“ ist zu lang." % name[:30])
        if name in namen:
            raise FragenFehler("Die Einheit „%s“ steht doppelt in der Liste." % name)
        namen.add(name)
        aus.append({"name": name, "faktor": _zahl(e.get("faktor"), "den Faktor der Einheit " + name, 1e-30, 1e30)})
    if aus and abs(aus[0]["faktor"] - 1) > 1e-12:
        raise FragenFehler("Die erste Einheit ist die Grundeinheit und braucht den Faktor 1.")
    return aus


def _einheit_optionen(d, einheiten):
    anzeige = d.get("anzeige") if d.get("anzeige") in ("auswahl", "eingabe", "keine") else "auswahl"
    return {"einheiten": einheiten, "anzeige": anzeige if einheiten else "keine",
            "einheit_abzug": _zahl(d.get("einheit_abzug", 0.1), "den Abzug bei falscher Einheit", 0, 1),
            "einheit_bewertung": 2 if d.get("einheit_bewertung") in (2, "2") else 1, "einheit_links": bool(d.get("einheit_links"))}


def _pruefe_numerisch(d):
    antworten = d.get("antworten")
    if not isinstance(antworten, list) or not antworten:
        raise FragenFehler("Bitte die richtige Antwort angeben.")
    aus = []
    for a in antworten[:10]:
        art = a.get("toleranzart") if a.get("toleranzart") in ("relativ", "absolut") else "absolut"
        aus.append({"wert": _zahl(a.get("wert"), "die Antwort"), "toleranz": _zahl(a.get("toleranz") or 0, "die Toleranz", 0),
                    "toleranzart": art, "anteil": _zahl(a.get("anteil", 100), "den Anteil", 0, 100),
                    "feedback": str(a.get("feedback") or "")[:2000]})
    if not any(abs(a["anteil"] - 100) < 1e-6 for a in aus):
        raise FragenFehler("Eine Antwort muss voll richtig sein (100 %).")
    return dict({"antworten": aus}, **_einheit_optionen(d, _einheiten(d.get("einheiten") or [])))


def _pruefe_freitext(d, bild_ok):
    return {"format": d.get("format") if d.get("format") in ("editor", "plain", "monospaced", "noinline") else "editor",
            "pflicht": bool(d.get("pflicht", True)), "zeilen": int(_zahl(d.get("zeilen", 10), "die Zeilen", 2, 60)),
            "anhaenge": int(_zahl(d.get("anhaenge", 0), "die Anhänge", -1, 10)),
            "bewertungshinweis": bereinigen(d.get("bewertungshinweis") or "", bild_ok),
            "vorlage": bereinigen(d.get("vorlage") or "", bild_ok)}


def _pruefe_berechnet(d):
    """Aus Moodle uebernommene berechnete Frage: Aufbau pruefen (Bearbeiten der Formeln folgt in Stufe 2)."""
    if not isinstance(d, dict) or not isinstance(d.get("antworten"), list) or not isinstance(d.get("variablen"), list):
        raise FragenFehler("Ungültige berechnete Frage.")
    if len(json.dumps(d)) > 400000:
        raise FragenFehler("Die berechnete Frage ist zu groß.")
    return d


def pruefe_rechnung(r, vorgabe_winkel="grad"):
    """Variablen, Wertesaetze und Winkelmodus einer Aufgabe -> normiert (leeres dict ohne Variablen)."""
    if not r:
        return {}
    if not isinstance(r, dict):
        raise FragenFehler("Ungültige Variablen.")
    variablen = r.get("variablen") or []
    if not isinstance(variablen, list) or len(variablen) > 20:
        raise FragenFehler("Höchstens 20 Variablen.")
    aus, namen = [], set()
    for v in variablen:
        name = str((v or {}).get("name") or "").strip().strip("{}")
        if not formel.VARIABLE.match(name):
            raise FragenFehler("Variablen heißen wie in Moodle: Buchstaben, Ziffern und _, zuerst ein Buchstabe (z. B. ur, U1, R_v)."
                               + (" „%s“ geht nicht." % name if name else ""))
        if name in formel.RESERVIERT:
            raise FragenFehler("„%s“ ist eine Funktion und kann keine Variable sein." % name)
        if name in namen:
            raise FragenFehler("Die Variable „%s“ steht doppelt in der Liste." % name)
        namen.add(name)
        von = _zahl(v.get("von"), "den Anfang des Bereichs von " + name, -1e12, 1e12)
        bis = _zahl(v.get("bis"), "das Ende des Bereichs von " + name, -1e12, 1e12)
        if bis < von:
            raise FragenFehler("Bei %s ist „bis“ kleiner als „von“." % name)
        aus.append({"name": name, "von": von, "bis": bis, "stellen": int(_zahl(v.get("stellen", 0), "die Nachkommastellen", 0, 10))})
    if not aus:
        return {}
    saetze = r.get("saetze") or []
    if not isinstance(saetze, list) or not 1 <= len(saetze) <= 100:
        raise FragenFehler("Bitte 1 bis 100 Wertesätze erzeugen.")
    neu = []
    for nr, satz in enumerate(saetze, 1):
        if not isinstance(satz, dict):
            raise FragenFehler("Ungültiger Wertesatz.")
        neu.append({v["name"]: _zahl(satz.get(v["name"]), "den Wert von %s in Wertesatz %d" % (v["name"], nr), -1e15, 1e15) for v in aus})
    winkel = r.get("winkel") if r.get("winkel") in (formel.GRAD, formel.BOGEN) else vorgabe_winkel
    return {"variablen": aus, "saetze": neu, "winkel": winkel}


def pruefe_berechnet(d, rechnung, bekannte, einheiten=None):
    """Berechnete Teilaufgabe (mehrzeilige Rechnung) pruefen. bekannte: [(name, baum)] frueherer Teile, wird ergaenzt;
    einheiten: {zeile: einheit} frueherer Teile, wird ergaenzt (fuer Ersatzwerte).
    Rechnet alle Wertesaetze durch: Division durch 0 usw. faellt so vor dem Export auf."""
    einheiten = {} if einheiten is None else einheiten
    zeilen = d.get("zeilen")
    if not isinstance(zeilen, list) or not zeilen:
        raise FragenFehler("Bitte die Rechnung eingeben.")
    if len(zeilen) > 30:
        raise FragenFehler("Höchstens 30 Zeilen je Rechnung.")
    if not rechnung:
        raise FragenFehler("Bitte mindestens eine Variable anlegen (z. B. ur von 1 bis 10).")
    vnamen = [v["name"] for v in rechnung["variablen"]]
    try:
        baeume = formel.zeilen_lesen(zeilen, [n for n, _ in bekannte], vnamen)
    except formel.FormelFehler as f:
        raise FragenFehler(str(f))
    alle = bekannte + baeume
    letzte = baeume[-1]
    if "{" not in formel.moodle(letzte[1], dict(alle), rechnung["winkel"]):
        raise FragenFehler("Das Ergebnis hängt von keiner Variable ab. Dafür bitte eine numerische Frage nehmen.")
    for nr, satz in enumerate(rechnung["saetze"], 1):
        env, fehler = formel.kette(alle, satz, rechnung["winkel"])
        if letzte[0] in fehler:
            raise FragenFehler("Wertesatz %d: %s" % (nr, fehler[letzte[0]]))
    frueher = [n for n, _ in bekannte]
    for z in zeilen:
        einheiten[str(z.get("name")).strip()] = str(z.get("einheit") or "").strip()[:20]
    try:
        ersatz = formel.ersatz_lesen(d.get("ersatz"), frueher, vnamen, einheiten, baeume)
    except formel.FormelFehler as f:
        raise FragenFehler(str(f))
    for nr, satz in enumerate(rechnung["saetze"], 1):
        if not ersatz:
            break
        env, fehler, _ = formel.ersatz_kette(alle, satz, ersatz, rechnung["winkel"])
        kaputt = [k for k in fehler if k.startswith("Ersatz ")] or ([letzte[0]] if letzte[0] in fehler else [])
        if kaputt:
            raise FragenFehler("Wertesatz %d mit Ersatzwert: %s" % (nr, fehler[kaputt[0]]))
    stellenart = d.get("stellenart") if d.get("stellenart") in ("signifikant", "nachkomma") else "signifikant"
    stellen = int(_zahl(d.get("stellen", 4), "die Stellen", 0 if stellenart == "nachkomma" else 1, 10))
    auswahl = _pruefe_auswahl(d["auswahl"], rechnung, alle, vnamen, stellen, stellenart, zeilen) if d.get("auswahl") else None
    bekannte.extend(baeume)
    aus = {"zeilen": [{"name": str(z.get("name")).strip(), "formel": str(z.get("formel") or "").strip()[:500],
                       "einheit": str(z.get("einheit") or "").strip()[:20]} for z in zeilen],
           "toleranz": _zahl(d.get("toleranz") if d.get("toleranz") not in (None, "") else 1, "die Toleranz", 0, 1e9),
           "toleranzart": "absolut" if d.get("toleranzart") == "absolut" else "relativ",
           "stellen": int(_zahl(d.get("stellen", 4), "die Stellen", 0 if stellenart == "nachkomma" else 1, 10)),
           "stellenart": stellenart}
    if auswahl:
        aus["auswahl"] = auswahl
        return aus           # Multiple Choice: keine Einheiten-Auswahl, keine Ersatzwerte (Moodle "calculatedmulti")
    aus.update(_einheit_optionen(d, _einheiten(d.get("einheiten") or [])))
    if ersatz:
        aus["ersatz"] = ersatz
    return aus


def _pruefe_auswahl(a, rechnung, alle, vnamen, stellen, stellenart, zeilen):
    """Antworten einer berechneten Multiple-Choice-Frage: Formeln pruefen und in allen Wertesaetzen ausrechnen. Zwei Antworten
    mit gleichem gerundetem Wert waeren in Moodle nicht zu unterscheiden -> Fehler mit dem Wertesatz."""
    antworten = a.get("antworten") if isinstance(a, dict) else None
    if not isinstance(antworten, list) or len(antworten) < 2:
        raise FragenFehler("Bitte mindestens zwei Antworten angeben (die richtige und eine falsche).")
    if len(antworten) > 10:
        raise FragenFehler("Höchstens 10 Antworten.")
    einzeln = a.get("einzeln", True) not in (False, 0, "0", "false")
    bekannt = set(vnamen) | {n for n, _ in alle}
    ergebnis_einheit = str(zeilen[-1].get("einheit") or "").strip()[:20]
    aus, baeume = [], []
    for nr, x in enumerate(antworten, 1):
        x = x if isinstance(x, dict) else {}
        try:
            b = formel.lesen(x.get("formel"))
        except formel.FormelFehler as f:
            raise FragenFehler("Antwort %d: %s" % (nr, f))
        fehlt = [n for n in formel.namen(b) if n not in bekannt]
        if fehlt:
            raise FragenFehler("Antwort %d: „%s“ ist weder Variable noch Zeile der Rechnung." % (nr, fehlt[0]))
        anteil = _zahl(x.get("anteil", 0), "den Anteil", -100, 100)
        aus.append({"formel": str(x.get("formel") or "").strip()[:500], "anteil": anteil,
                    "einheit": str(x.get("einheit") if x.get("einheit") is not None else ergebnis_einheit).strip()[:20],
                    "feedback": bereinigen(str(x.get("feedback") or ""))})
        baeume.append(b)
    richtig = [x for x in aus if x["anteil"] > 0]
    if not richtig:
        raise FragenFehler("Bitte die richtige Antwort ankreuzen.")
    if einzeln:
        erste = aus.index(richtig[0])
        for i, x in enumerate(aus):
            x["anteil"] = 100.0 if i == erste else 0.0
    for nr, satz in enumerate(rechnung["saetze"], 1):
        env, fehler = formel.kette(alle, satz, rechnung["winkel"])
        gesehen = {}
        for i, b in enumerate(baeume):
            if any(n in fehler for n in formel.namen(b)):
                raise FragenFehler("Wertesatz %d, Antwort %d: %s" % (nr, i + 1, next(fehler[n] for n in formel.namen(b) if n in fehler)))
            try:
                wert = formel.auswerten(b, env, rechnung["winkel"])
            except formel.FormelFehler as f:
                raise FragenFehler("Wertesatz %d, Antwort %d: %s" % (nr, i + 1, f))
            text = formel.zahl_text(wert, stellen, stellenart) + " " + aus[i]["einheit"]
            if text in gesehen:
                raise FragenFehler("Wertesatz %d: Antwort %d und %d ergeben beide %s. Bitte eine falsche Antwort ändern."
                                   % (nr, gesehen[text] + 1, i + 1, text.strip()))
            gesehen[text] = i
    return {"einzeln": einzeln, "mischen": a.get("mischen", True) not in (False, 0, "0", "false"),
            "nummerierung": a.get("nummerierung") if a.get("nummerierung") in NUMMERIERUNGEN else "abc", "antworten": aus}


def aufgabe_speichern(con, konto, daten, aid=None):
    """Aufgabe mit Teilaufgaben anlegen oder aendern. Teile mit id werden geaendert, ohne id neu angelegt, fehlende
    geloescht. Berechnete und aus Moodle uebernommene Teile behalten ihre Daten (nur Text und Punkte aenderbar)."""
    lid = konto["id"]
    if aid is not None:
        alt = _aufgabe(con, aid)
        if not _darf(konto, alt["besitzer_id"]):
            raise FragenFehler("Ändern darf nur, wer die Aufgabe angelegt hat. Mit „Übernehmen“ bekommst du eine eigene Kopie.")
    kid = _id(daten.get("kategorie_id"))
    if kid is None:
        raise FragenFehler("Bitte eine Kategorie wählen.")
    _kategorie(con, kid)
    name = _name(daten.get("name"), "einen Namen für die Aufgabe")
    bauart = daten.get("bauart") if daten.get("bauart") in BAUARTEN else ""

    def bild_ok(bid):
        z = con.execute("SELECT aufgabe_id, besitzer_id FROM aufgabe_bild WHERE id = ?", (bid,)).fetchone()
        return z is not None   # gesehen hat das Bild, wer die Sammlung sieht (alle Lehrkraefte); kopiert wird beim Zuordnen

    text = bereinigen(daten.get("text") or "", bild_ok)
    teile_ein = daten.get("teile") or []
    if not isinstance(teile_ein, list) or len(teile_ein) > 26:
        raise FragenFehler("Höchstens 26 Teilaufgaben.")
    if not teile_ein and not text:
        raise FragenFehler("Bitte einen Text oder eine Teilaufgabe eingeben.")
    alte_teile = {} if aid is None else {z["id"]: z for z in con.execute("SELECT * FROM aufgabe_teil WHERE aufgabe_id = ?", (aid,))}
    rechnung = pruefe_rechnung(daten.get("rechnung"), vorgaben(con, lid)["winkel"])
    bekannte, einheiten, mit_rechnung = [], {}, False
    teile = []
    for nr, t in enumerate(teile_ein, 1):
        tid = _id(t.get("id"))
        if tid is not None and tid not in alte_teile:
            raise FragenFehler("Ungültige Teilaufgabe.")
        typ = alte_teile[tid]["typ"] if tid is not None else t.get("typ")
        if tid is None and typ not in NEU_ERLAUBT:
            raise FragenFehler("Unbekannter Fragetyp.")
        d = t.get("daten") or {}
        teiltext = bereinigen(t.get("text") or "", bild_ok)
        if typ == "multichoice":
            d = _pruefe_multichoice(d, bild_ok)
        elif typ == "wahrfalsch":
            d = _pruefe_wahrfalsch(d, bild_ok)
        elif typ == "zuordnung":
            d = _pruefe_zuordnung(d, bild_ok)
        elif typ == "anordnung":
            d = _pruefe_anordnung(d, bild_ok)
        elif typ == "bildziel":
            d = _pruefe_bildziel(d, bild_ok)
        elif typ == "lueckentext":
            try:
                d = _pruefe_lueckentext(d, teiltext, bild_ok)
            except FragenFehler as f:
                raise FragenFehler(("Teilaufgabe %s: " % chr(64 + nr) if len(teile_ein) > 1 else "") + str(f))
        elif typ == "numerisch":
            d = _pruefe_numerisch(d)
        elif typ == "freitext":
            d = _pruefe_freitext(d, bild_ok)
        elif typ == "berechnet" and "zeilen" in d:
            try:
                d = pruefe_berechnet(d, rechnung, bekannte, einheiten)
            except FragenFehler as f:
                raise FragenFehler(("Teilaufgabe %s: " % chr(64 + nr) if len(teile_ein) > 1 else "") + str(f))
            mit_rechnung = True
        elif typ in ("berechnet", "roh"):
            if tid is None:
                raise FragenFehler("Bitte die Rechnung eingeben.")
            d = json.loads(alte_teile[tid]["daten"])
        if not teiltext and typ != "roh":
            raise FragenFehler("Bitte bei Teilaufgabe %s den Fragetext eingeben." % chr(64 + nr) if len(teile_ein) > 1
                               else "Bitte den Fragetext eingeben.")
        teile.append({"id": tid, "typ": typ, "name": str(t.get("name") or "")[:200], "text": teiltext,
                      "punkte": _zahl(t.get("punkte", 1), "die Punkte", 0, 1000),
                      "abzug": _zahl(t.get("abzug", 0), "den Abzug", 0, 1),
                      "feedback": bereinigen(t.get("feedback") or "", bild_ok), "daten": d})
    jetzt = db.jetzt()
    rechnung_text = json.dumps(rechnung, ensure_ascii=False) if mit_rechnung else ""
    if aid is None:
        reihe = con.execute("SELECT COALESCE(MAX(reihenfolge), 0) + 1 FROM aufgabe WHERE kategorie_id = ?", (kid,)).fetchone()[0]
        aid = con.execute("INSERT INTO aufgabe (kategorie_id, name, text, bauart, reihenfolge, besitzer_id, erstellt, geaendert, rechnung) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (kid, name, text, bauart, reihe, lid, jetzt, jetzt, rechnung_text)).lastrowid
    else:
        con.execute("UPDATE aufgabe SET kategorie_id = ?, name = ?, text = ?, bauart = ?, geaendert = ?, rechnung = ? WHERE id = ?",
                    (kid, name, text, bauart, jetzt, rechnung_text, aid))
    _teile_schreiben(con, lid, aid, text, teile, alte_teile)
    return aid


def _teile_schreiben(con, lid, aid, text, teile, alte_teile=None):
    """Teile speichern und die Bilder aller Texte der Aufgabe zuordnen."""
    alte_teile = alte_teile or {}
    texte = [text]
    for t in teile:
        texte += [t["text"], t["feedback"]]
        if t["typ"] == "freitext":
            texte += [t["daten"]["bewertungshinweis"], t["daten"]["vorlage"]]
        elif t["typ"] == "multichoice":
            for a in t["daten"]["antworten"]:
                texte += [a["text"], a["feedback"]]
        elif t["typ"] == "wahrfalsch":
            texte += [t["daten"]["feedback_wahr"], t["daten"]["feedback_falsch"]]
        elif t["typ"] == "zuordnung":
            texte += [x["frage"] for x in t["daten"]["paare"]]
        elif t["typ"] == "anordnung":
            texte += t["daten"]["elemente"]
        elif t["typ"] == "bildziel":       # Bilder als Adresse, damit sie zur Aufgabe gehoeren (und beim Kopieren mitkommen)
            texte += [BILD_ADRESSE % t["daten"]["bild"]] + [BILD_ADRESSE % e["bild"] for e in t["daten"]["elemente"] if e.get("bild")]
        if t["typ"] in ("zuordnung", "lueckentext", "anordnung", "bildziel"):
            texte += [t["daten"][k] for k in RUECKMELDUNGEN if k in t["daten"]]
    neu = iter(_bilder_zuordnen(con, lid, aid, texte))
    con.execute("UPDATE aufgabe SET text = ? WHERE id = ?", (next(neu), aid))
    for t in teile:
        t["text"], t["feedback"] = next(neu), next(neu)
        if t["typ"] == "freitext":
            t["daten"]["bewertungshinweis"], t["daten"]["vorlage"] = next(neu), next(neu)
        elif t["typ"] == "multichoice":
            for a in t["daten"]["antworten"]:
                a["text"], a["feedback"] = next(neu), next(neu)
        elif t["typ"] == "wahrfalsch":
            t["daten"]["feedback_wahr"], t["daten"]["feedback_falsch"] = next(neu), next(neu)
        elif t["typ"] == "zuordnung":
            for x in t["daten"]["paare"]:
                x["frage"] = next(neu)
        elif t["typ"] == "anordnung":
            t["daten"]["elemente"] = [next(neu) for _ in t["daten"]["elemente"]]
        elif t["typ"] == "bildziel":
            t["daten"]["bild"] = _adresse_id(next(neu))
            for e in t["daten"]["elemente"]:
                if e.get("bild"):
                    e["bild"] = _adresse_id(next(neu))
        if t["typ"] in ("zuordnung", "lueckentext", "anordnung", "bildziel"):
            for k in RUECKMELDUNGEN:
                if k in t["daten"]:
                    t["daten"][k] = next(neu)
    behalten = set()
    for nr, t in enumerate(teile, 1):
        werte = (nr, t["typ"], t["name"], t["text"], t["punkte"], t["abzug"], t["feedback"], json.dumps(t["daten"], ensure_ascii=False))
        if t.get("id"):
            con.execute("UPDATE aufgabe_teil SET reihenfolge = ?, typ = ?, name = ?, text = ?, punkte = ?, abzug = ?, feedback = ?, "
                        "daten = ? WHERE id = ?", werte + (t["id"],))
            behalten.add(t["id"])
        else:
            con.execute("INSERT INTO aufgabe_teil (aufgabe_id, reihenfolge, typ, name, text, punkte, abzug, feedback, daten) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (aid,) + werte)
    for tid in alte_teile:
        if tid not in behalten:
            con.execute("DELETE FROM aufgabe_teil WHERE id = ?", (tid,))


def aufgabe_loeschen(con, konto, aid):
    if not _darf(konto, _aufgabe(con, aid)["besitzer_id"]):
        raise FragenFehler("Löschen darf nur, wer die Aufgabe angelegt hat.")
    con.execute("DELETE FROM aufgabe WHERE id = ?", (aid,))


def aufgabe_kopieren(con, konto, aid, kategorie_id=None):
    """Eigene Kopie (z. B. eine Aufgabe von Kolleg*innen uebernehmen), mit eigenen Bildern."""
    a = _aufgabe(con, aid)
    kid = _id(kategorie_id) or a["kategorie_id"]
    _kategorie(con, kid)
    jetzt = db.jetzt()
    name = a["name"] if a["besitzer_id"] != konto["id"] or kid != a["kategorie_id"] else a["name"] + " (Kopie)"
    reihe = con.execute("SELECT COALESCE(MAX(reihenfolge), 0) + 1 FROM aufgabe WHERE kategorie_id = ?", (kid,)).fetchone()[0]
    neu = con.execute("INSERT INTO aufgabe (kategorie_id, name, text, bauart, reihenfolge, quelle, besitzer_id, erstellt, geaendert, "
                      "rechnung) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (kid, name, a["text"], a["bauart"], reihe, "kopie:%d" % aid,
                                                                         konto["id"], jetzt, jetzt, a["rechnung"])).lastrowid
    teile = []
    for z in con.execute("SELECT * FROM aufgabe_teil WHERE aufgabe_id = ? ORDER BY reihenfolge, id", (aid,)):
        teile.append({"id": None, "typ": z["typ"], "name": z["name"], "text": z["text"], "punkte": z["punkte"], "abzug": z["abzug"],
                      "feedback": z["feedback"], "daten": json.loads(z["daten"])})
    _teile_schreiben(con, konto["id"], neu, a["text"], teile)
    return neu
