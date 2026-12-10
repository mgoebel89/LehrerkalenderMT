"""Abwesenheiten aus WebUntis (0.31.0): Uebersicht je Klasse, nur zur Anzeige.

Gefuehrt wird die Anwesenheit ausschliesslich in WebUntis. Der Kalender liest den WebUntis-Bericht "Abwesenheiten"
(AbsenceList_JJJJMMTT_HHMM.csv, Tabulator) ein und zeigt je Schueler eine Zeile, je Berufsschultag eine Spalte:
  ·      den ganzen Tag da (nur an Tagen, die ein eingelesener Bericht abdeckt)
  |      Abwesenheit offen (senkrechter Strich; noch nicht entschuldigt oder abgelehnt)
  V12    Verspaetung (Abwesenheitsgrund V) mit Minuten
  K, P … Kuerzel aus der Spalte Abwesenheitsgrund; gruen entschuldigt, rot nicht entschuldigt; nur ein Teil des Tages: Minuten darunter (½, wenn das Unterrichtsende unbekannt ist)
Text/Grund und Entschuldigungstext erscheinen als Kommentar beim Darueberfahren bzw. Antippen.

Berufsschultage einer Klasse: alle Tage, an denen irgendeine Lehrkraft die Klasse laut Stundenplan hat (ohne Ferien und
Feiertage), dazu jeder Tag mit einer Abwesenheit. Ein neuer Bericht ersetzt die Eintraege der Klasse im gewaehlten
Zeitraum. Zugriff wie bei der gemeinsamen Schuelerliste (alle Lehrkraefte der Klasse, der Admin).

Uebernommen werden nur Name, WebUntis-Id, Zeiten, Grund, Status und die beiden Texte; "gemeldet von" und die
Entschuldigungsnummer bleiben draussen.
"""
import base64
import csv
import datetime
import io
import re

from . import db, grunddaten, schuelerliste, stundenplan


class AbwesenheitFehler(Exception):
    """Fehler mit einer Meldung, die direkt in der Oberflaeche erscheinen darf."""


# Ueberschriften des Berichts (klein, nur Buchstaben), je Feld in Vorrang-Reihenfolge; deutsch und englisch
SPALTEN = {
    "nachname": ("langname", "nachname", "longname", "lastname", "name"),
    "vorname": ("vorname", "forename", "firstname"),
    "untis_id": ("id",),
    "klasse": ("klasse", "klassename", "class"),
    "von_datum": ("beginndatum", "startdate", "datumvon"),
    "von_zeit": ("beginnzeit", "starttime", "zeitvon"),
    "bis_datum": ("enddatum", "enddate", "datumbis"),
    "bis_zeit": ("endzeit", "endtime", "zeitbis"),
    "unterbrechungen": ("unterbrechungen", "interruptions"),
    "grund": ("abwesenheitsgrund", "absencereason", "reasonofabsence", "grund", "reason"),
    "text": ("textgrund", "textreason", "text"),
    "status": ("status", "excusestatus", "entschuldigungsstatus"),
    "entschuldigungstext": ("entschuldigungstext", "excusetext", "excusenote"),
}
TOLERANZ = 10          # Minuten: so viel spaeter kommen bzw. frueher gehen gilt noch als ganzer Tag
TAGESBEGINN, TAGESENDE = 7 * 60 + 45, 20 * 60 + 45   # WebUntis traegt ganze Tage von 07:45 bis 20:45 ein
MAX_TAGE = 400         # laengster Zeitraum einer Ansicht


def _datum(text):
    t = (text or "").strip()
    d = schuelerliste._csv_datum(t)
    if d is None and re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{2}", t):
        try:
            d = datetime.datetime.strptime(t, "%d.%m.%y").date()
        except ValueError:
            d = None
    return d


def _zeit(text):
    """'8:05', '08:05', '0805', '08:05:00' -> '08:05'; sonst ''."""
    t = (text or "").strip()
    m = re.fullmatch(r"(\d{1,2}):?(\d{2})(?::\d{2})?", t)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return ""
    return "%02d:%02d" % (int(m.group(1)), int(m.group(2)))


def _minuten(zeit):
    return int(zeit[:2]) * 60 + int(zeit[3:5]) if zeit else None


def _status(text):
    t = (text or "").strip().lower()
    if "nicht" in t or "unentsch" in t or "not" in t or "abgelehnt" in t:
        return "nicht_entschuldigt"
    if "entsch" in t or "excused" in t:
        return "entschuldigt"
    return "offen"


def _iso(wert, feld):
    try:
        return datetime.date.fromisoformat(str(wert or ""))
    except ValueError:
        raise AbwesenheitFehler("Bitte ein gültiges Datum für „%s“ angeben." % feld) from None


def exportdatum(dateiname):
    """AbsenceList_20261204_0905.csv -> date(2026, 12, 4); sonst None."""
    m = re.search(r"(\d{8})_\d{4}", dateiname or "")
    return schuelerliste._csv_datum(m.group(1)) if m else None


def lesen(text):
    """CSV-Text des Berichts -> [eintrag, ...] (dict je Zeile, Datum als date). Zeilen ohne Namen oder Datum fallen weg."""
    text = (text or "").lstrip("﻿")
    if not text.strip():
        raise AbwesenheitFehler("Die Datei ist leer.")
    erste = text.splitlines()[0]
    trenner = max(("\t", ";", ","), key=lambda t: erste.count(t))
    leser = csv.reader(io.StringIO(text), delimiter=trenner)
    kopf = [re.sub(r"[^a-z]", "", (k or "").lower()) for k in next(leser, [])]
    spalte = {}
    for feld, namen in SPALTEN.items():
        for n in namen:
            if n in kopf:
                spalte[feld] = kopf.index(n)
                break
    fehlt = [t for f, t in (("nachname", "Langname"), ("von_datum", "Beginndatum")) if f not in spalte]
    if fehlt or "grund" not in spalte and "status" not in spalte:
        raise AbwesenheitFehler("Das sieht nicht nach dem WebUntis-Bericht „Abwesenheiten“ aus (es fehlt die Spalte %s). "
                                "In WebUntis den Bericht „Abwesenheiten“ der Klasse als CSV exportieren."
                                % " / ".join("„%s“" % t for t in (fehlt or ["Abwesenheitsgrund"])))
    eintraege = []
    for z in leser:
        wert = lambda f: z[spalte[f]].strip() if f in spalte and spalte[f] < len(z) else ""   # noqa: E731
        von = _datum(wert("von_datum"))
        if not wert("nachname") or von is None:
            continue
        bis = _datum(wert("bis_datum")) or von
        eintraege.append({
            "nachname": wert("nachname")[:80], "vorname": wert("vorname")[:80], "untis_id": wert("untis_id")[:30],
            "klasse": wert("klasse"), "von_datum": von, "bis_datum": max(bis, von),
            "von_zeit": _zeit(wert("von_zeit")), "bis_zeit": _zeit(wert("bis_zeit")),
            "grund": wert("grund")[:20], "text": wert("text")[:500], "status": _status(wert("status")),
            "status_text": wert("status")[:40], "entschuldigungstext": wert("entschuldigungstext")[:500],
            "unterbrechungen": wert("unterbrechungen")[:200],
        })
    return eintraege


def _vorschlag(klassenname, in_der_datei):
    """Wie bei der Schuelerliste (Vorsilbe "BS" weggelassen), dazu Anfang gleich ("BSMT 24" zu "BSMT 24a")."""
    v = schuelerliste._vorschlag_klasse(klassenname, in_der_datei)
    if v:
        return v
    ziel = schuelerliste._klassenschluessel(klassenname)
    gleich = sorted(k for k in in_der_datei if len(schuelerliste._klassenschluessel(k)) >= 3 and len(ziel) >= 3
                    and (ziel.startswith(schuelerliste._klassenschluessel(k)) or schuelerliste._klassenschluessel(k).startswith(ziel)))
    return gleich[0] if len(gleich) == 1 else None


def _klassen_der_datei(eintraege):
    return sorted({e["klasse"] for e in eintraege if e["klasse"]})


def _der_klasse(eintraege, schluessel):
    """Eintraege der gemeinten Klasse; Zeilen ohne Klasse zaehlen immer mit."""
    return [e for e in eintraege if not e["klasse"] or schuelerliste._klassenschluessel(e["klasse"]) == schluessel]


def _klassenname(con, kid):
    return con.execute("SELECT name FROM klasse WHERE id = ?", (kid,)).fetchone()["name"]


def pruefen(con, lid, kid, text, dateiname="", heute=None):
    """Erster Schritt beim Hochladen: was steht in der Datei? Rueckgabe {klasse, klassen (in der Datei), passend
    (Klasse der Datei mit gleichem Namen oder None), vorschlag, je_klasse {name: anzahl}, von, bis, eintraege}.
    von/bis: Vorschlag fuer den Zeitraum, den der Bericht abdeckt (erster Eintrag bzw. Exportdatum)."""
    kid = schuelerliste.klasse_pruefen(con, lid, kid)
    heute = heute or db.heute()
    eintraege = lesen(text)
    name = _klassenname(con, kid)
    klassen = _klassen_der_datei(eintraege)
    passend = next((k for k in klassen if schuelerliste._klassenschluessel(k) == schuelerliste._klassenschluessel(name)), None)
    vorschlag = passend or (_vorschlag(name, klassen) if klassen else None)
    gemeint = _der_klasse(eintraege, schuelerliste._klassenschluessel(vorschlag)) if klassen and vorschlag else (eintraege if not klassen else [])
    export = exportdatum(dateiname)
    if export and export > heute:
        export = None
    daten = [e["von_datum"] for e in gemeint]
    bis = max([e["bis_datum"] for e in gemeint] + ([export] if export else []) + ([] if gemeint or export else [heute]))
    von = min(daten) if daten else bis
    if not con.execute("SELECT 1 FROM abwesenheit_import WHERE klasse_id = ?", (kid,)).fetchone():
        # erster Bericht der Klasse: es gibt nichts zu ersetzen, also ab Schuljahresbeginn (Punkte auch fuer die Wochen davor)
        sj = grunddaten.schuljahr_zum(con, von)
        if sj and sj["beginn"] < von.isoformat():
            von = datetime.date.fromisoformat(sj["beginn"])
    je_klasse = {}
    for e in eintraege:
        je_klasse[e["klasse"] or "–"] = je_klasse.get(e["klasse"] or "–", 0) + 1
    return {"klasse": name, "klassen": klassen, "passend": passend, "vorschlag": vorschlag, "je_klasse": je_klasse,
            "von": von.isoformat(), "bis": bis.isoformat(), "eintraege": len(gemeint), "zeilen": len(eintraege)}


def einlesen(con, lid, kid, text, von, bis, klasse_in_datei=None, dateiname=""):
    """Zweiter Schritt: Eintraege der Klasse im Zeitraum von-bis durch die der Datei ersetzen. Rueckgabe
    {eintraege, ersetzt, ausserhalb, ohne_schueler: [namen, die nicht in der Schuelerliste stehen]}."""
    kid = schuelerliste.klasse_pruefen(con, lid, kid)
    von, bis = _iso(von, "von"), _iso(bis, "bis")
    if bis < von:
        raise AbwesenheitFehler("Der Zeitraum endet vor seinem Beginn.")
    if (bis - von).days > MAX_TAGE:
        raise AbwesenheitFehler("Der Zeitraum ist zu lang (höchstens etwa ein Schuljahr).")
    eintraege = lesen(text)
    klassen = _klassen_der_datei(eintraege)
    if klassen:
        name = _klassenname(con, kid)
        gewaehlt = klasse_in_datei or next((k for k in klassen if schuelerliste._klassenschluessel(k) == schuelerliste._klassenschluessel(name)), None)
        if not gewaehlt:
            raise AbwesenheitFehler("Bitte bestätigen, welche Klasse der Datei %s ist." % name)
        schluessel = schuelerliste._klassenschluessel(gewaehlt)
        if schluessel not in {schuelerliste._klassenschluessel(k) for k in klassen}:
            raise AbwesenheitFehler("Die Klasse %s steht nicht in der Datei." % gewaehlt)
        eintraege = _der_klasse(eintraege, schluessel)
    drin = [e for e in eintraege if von <= e["von_datum"] <= bis]
    ersetzt = con.execute("DELETE FROM abwesenheit WHERE klasse_id = ? AND von_datum BETWEEN ? AND ?",
                          (kid, von.isoformat(), bis.isoformat())).rowcount
    imp = con.execute("INSERT INTO abwesenheit_import (klasse_id, von, bis, dateiname, eintraege, lehrkraft_id, zeit) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)", (kid, von.isoformat(), bis.isoformat(), (dateiname or "")[:120], len(drin),
                                                       lid, db.jetzt())).lastrowid
    for e in drin:
        con.execute("INSERT INTO abwesenheit (klasse_id, import_id, untis_id, nachname, vorname, von_datum, von_zeit, bis_datum, "
                    "bis_zeit, grund, text, status, status_text, entschuldigungstext, unterbrechungen) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (kid, imp, e["untis_id"], e["nachname"], e["vorname"], e["von_datum"].isoformat(), e["von_zeit"],
                     e["bis_datum"].isoformat(), e["bis_zeit"], e["grund"], e["text"], e["status"], e["status_text"],
                     e["entschuldigungstext"], e["unterbrechungen"]))
    bekannt = {schuelerliste._namensschluessel(s) for s in schuelerliste.liste(con, lid, kid)}
    ohne = sorted({e["nachname"] + (", " + e["vorname"] if e["vorname"] else "") for e in drin
                   if schuelerliste.normalisiert(e["nachname"]) + "|" + schuelerliste.normalisiert(e["vorname"]) not in bekannt})
    return {"eintraege": len(drin), "ersetzt": ersetzt, "ausserhalb": len(eintraege) - len(drin), "ohne_schueler": ohne}


def loeschen(con, lid, kid):
    """Alle eingelesenen Abwesenheiten einer Klasse entfernen (in WebUntis bleibt alles)."""
    kid = schuelerliste.klasse_pruefen(con, lid, kid)
    n = con.execute("DELETE FROM abwesenheit WHERE klasse_id = ?", (kid,)).rowcount
    con.execute("DELETE FROM abwesenheit_import WHERE klasse_id = ?", (kid,))
    return n


# --- Uebersicht ---

def schultage(con, kid, von, bis):
    """{iso: [beginn, ende]} der Schultage der Klasse. Im Zeitraum eines eingelesenen WebUntis-Berichts "Unterricht der
    Klasse" gelten genau dessen Tage; sonst die Tage, an denen eine Lehrkraft die Klasse laut Stundenplan hat."""
    tage = {}
    imp = schultage_quelle(con, kid)
    if imp:
        for z in con.execute("SELECT datum, beginn, ende FROM klasse_schultag WHERE klasse_id = ? AND datum BETWEEN ? AND ?",
                             (kid, von.isoformat(), bis.isoformat())):
            tage[z["datum"]] = [z["beginn"], z["ende"]]
    importiert = (lambda d: imp["von"] <= d.isoformat() <= imp["bis"]) if imp else (lambda d: False)   # noqa: E731
    lehrkraefte = [z[0] for z in con.execute(
        "SELECT DISTINCT v.lehrkraft_id FROM stundenplan_version v JOIN stundenplan_eintrag e ON e.version_id = v.id "
        "WHERE e.klasse_id = ?", (kid,))]
    if not lehrkraefte or (imp and imp["von"] <= von.isoformat() and bis.isoformat() <= imp["bis"]):
        return tage
    frei = stundenplan.freie_tage(con, von, bis)
    regel = stundenplan.a_woche_regel(con)
    zeitraum = grunddaten.klassen_zeitraum(con)
    for lid in lehrkraefte:
        liste = stundenplan.versionen(con, lid)
        d = von
        while d <= bis:
            if not importiert(d):
                for e in stundenplan._regulaere_stunden(con, lid, d, liste, regel, frei, zeitraum):
                    if e["klasse_id"] == kid:
                        t = tage.setdefault(d.isoformat(), [e["beginn"], e["ende"]])
                        t[0], t[1] = min(t[0], e["beginn"]), max(t[1], e["ende"])
            d += datetime.timedelta(days=1)
    return tage


# --- Schultage aus dem WebUntis-Bericht "Unterricht der Klasse" (PDF oder CSV) ---

MAX_UNTERRICHT = 10 * 1024 * 1024
STUNDE = re.compile(r"(\d{1,2}\.\d{1,2}\.\d{4})[ \t;,]+(\d{1,2}:\d{2})[ \t;,]*-?[ \t;,]*(\d{1,2}:\d{2})")


def _unterricht_text(datei):
    """Text des Berichts: aus einem PDF (data-URL) mit pypdf, sonst der Text selbst (CSV-Export)."""
    datei = datei or ""
    m = re.match(r"data:([a-z/+.-]*);base64,", datei)
    if not m:
        return datei
    try:
        roh = base64.b64decode(datei[m.end():])
    except ValueError:
        raise AbwesenheitFehler("Die Datei lässt sich nicht lesen.") from None
    if len(roh) > MAX_UNTERRICHT:
        raise AbwesenheitFehler("Die Datei ist zu groß (höchstens %d MB)." % (MAX_UNTERRICHT // 1024 // 1024))
    if not roh.startswith(b"%PDF"):
        for kodierung in ("utf-8", "cp1252"):
            try:
                return roh.decode(kodierung).lstrip("\ufeff")
            except UnicodeDecodeError:
                continue
    try:
        import pypdf
    except ImportError:
        raise AbwesenheitFehler("Zum Lesen von PDFs fehlt auf dem Server das Paket python3-pypdf (Admin: Update ausführen).") from None
    try:
        leser = pypdf.PdfReader(io.BytesIO(roh))
        if leser.is_encrypted:
            leser.decrypt("")
        return "\n".join((seite.extract_text() or "") for seite in leser.pages[:300])
    except Exception:
        raise AbwesenheitFehler("Das PDF lässt sich nicht lesen.") from None


def unterricht_lesen(text):
    """Bericht "Unterricht der Klasse" -> {klasse, von, bis, tage: {iso: [beginn, ende]}, stunden}. Jede Zeile
    "Di. 18.08.2026 09:45 - 10:30" ist eine Stunde; von/bis aus dem Kopf (Zeitraum des Berichts), sonst erster/letzter Tag."""
    tage, stunden = {}, 0
    for d, b, e in STUNDE.findall(text or ""):
        datum, beginn, ende = _datum(d), _zeit(b), _zeit(e)
        if not datum or not beginn or not ende:
            continue
        stunden += 1
        t = tage.setdefault(datum.isoformat(), [beginn, ende])
        t[0], t[1] = min(t[0], beginn), max(t[1], ende)
    if not tage:
        raise AbwesenheitFehler("In der Datei stehen keine Unterrichtsstunden. Bitte in WebUntis den Bericht „Unterricht der Klasse“ "
                                "(Liste aller Stunden mit Datum und Uhrzeit) als PDF oder CSV exportieren.")
    k = re.search(r"Unterricht der Klasse[ \t:]*([^\n\r]+)", text)
    z = re.search(r"(\d{1,2}\.\d{1,2}\.\d{4})\s*[-–]\s*(\d{1,2}\.\d{1,2}\.\d{4})", text)
    von, bis = (_datum(z.group(1)), _datum(z.group(2))) if z else (None, None)
    erster, letzter = min(tage), max(tage)
    von = min(von.isoformat(), erster) if von else erster
    bis = max(bis.isoformat(), letzter) if bis else letzter
    return {"klasse": k.group(1).strip()[:40] if k else "", "von": von, "bis": bis, "tage": tage, "stunden": stunden}


def schultage_quelle(con, kid):
    z = con.execute("SELECT i.*, l.name AS wer FROM klasse_schultage_import i LEFT JOIN lehrkraft l ON l.id = i.lehrkraft_id "
                    "WHERE i.klasse_id = ?", (kid,)).fetchone()
    return dict(z) if z else None


def schultage_pruefen(con, lid, kid, datei):
    """Was steht im Bericht? {klasse, klasse_datei, passend, von, bis, tage, stunden, wochentage: {Mo: n, ...}}."""
    kid = schuelerliste.klasse_pruefen(con, lid, kid)
    u = unterricht_lesen(_unterricht_text(datei))
    name = _klassenname(con, kid)
    passend = not u["klasse"] or schuelerliste._klassenschluessel(u["klasse"]) == schuelerliste._klassenschluessel(name)
    wochentage = {}
    for iso in sorted(u["tage"], key=lambda i: datetime.date.fromisoformat(i).weekday()):
        w = WOCHENTAGE[datetime.date.fromisoformat(iso).weekday()]
        wochentage[w] = wochentage.get(w, 0) + 1
    return {"klasse": name, "klasse_datei": u["klasse"], "passend": passend, "von": u["von"], "bis": u["bis"],
            "tage": len(u["tage"]), "stunden": u["stunden"], "wochentage": wochentage, "vorher": schultage_quelle(con, kid)}


def schultage_einlesen(con, lid, kid, datei, dateiname="", bestaetigt=False):
    """Schultage der Klasse durch die des Berichts ersetzen. Heisst die Klasse in der Datei anders, nur mit bestaetigt."""
    kid = schuelerliste.klasse_pruefen(con, lid, kid)
    u = unterricht_lesen(_unterricht_text(datei))
    name = _klassenname(con, kid)
    if u["klasse"] and schuelerliste._klassenschluessel(u["klasse"]) != schuelerliste._klassenschluessel(name) and not bestaetigt:
        raise AbwesenheitFehler("Der Bericht gehört zur Klasse %s, nicht zu %s. Bitte bestätigen." % (u["klasse"], name))
    con.execute("DELETE FROM klasse_schultag WHERE klasse_id = ?", (kid,))
    con.executemany("INSERT INTO klasse_schultag (klasse_id, datum, beginn, ende) VALUES (?, ?, ?, ?)",
                    [(kid, iso, t[0], t[1]) for iso, t in sorted(u["tage"].items())])
    con.execute("INSERT OR REPLACE INTO klasse_schultage_import (klasse_id, von, bis, klasse_datei, dateiname, tage, stunden, "
                "lehrkraft_id, zeit) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (kid, u["von"], u["bis"], u["klasse"], (dateiname or "")[:120], len(u["tage"]), u["stunden"], lid, db.jetzt()))
    return {"tage": len(u["tage"]), "stunden": u["stunden"], "von": u["von"], "bis": u["bis"]}


def schultage_loeschen(con, lid, kid):
    """Eingelesene Schultage entfernen; danach gelten wieder die Stundenplaene der Lehrkraefte."""
    kid = schuelerliste.klasse_pruefen(con, lid, kid)
    con.execute("DELETE FROM klasse_schultag WHERE klasse_id = ?", (kid,))
    return con.execute("DELETE FROM klasse_schultage_import WHERE klasse_id = ?", (kid,)).rowcount


def _tageszeit(zeiten):
    """Beginn und Ende des Schultags in Minuten; ohne bekannte Unterrichtszeiten der ganze Tag aus WebUntis."""
    return (_minuten(zeiten[0]), _minuten(zeiten[1])) if zeiten else (TAGESBEGINN, TAGESENDE)


def _teil(e, iso, zeiten):
    """Nur ein Teil des Schultags? (erst spaeter gekommen bzw. frueher gegangen)"""
    beginn, ende = _tageszeit(zeiten)
    spaeter = iso == e["von_datum"] and e["von_zeit"] and _minuten(e["von_zeit"]) > beginn + TOLERANZ
    frueher = iso == e["bis_datum"] and e["bis_zeit"] and _minuten(e["bis_zeit"]) < ende - TOLERANZ
    return bool(spaeter or frueher)


def _fehlminuten(e, iso, zeiten):
    """Minuten, die der Eintrag an diesem Tag abdeckt, nur bis zum Unterrichtsende des Tages (aus dem Bericht
    "Unterricht der Klasse" bzw. den Stundenplaenen). WebUntis traegt beim frueheren Gehen "bis 20:45" ein; ist das
    Unterrichtsende des Tages nicht bekannt, bleiben die Minuten daher offen (None)."""
    beginn, ende = _tageszeit(zeiten)
    a = _minuten(e["von_zeit"]) if iso == e["von_datum"] and e["von_zeit"] else beginn
    b = _minuten(e["bis_zeit"]) if iso == e["bis_datum"] and e["bis_zeit"] else ende
    if not zeiten and b >= TAGESENDE - TOLERANZ:
        return None
    return max(0, min(b, ende) - max(a, beginn))


def _ist_verspaetung(grund):
    g = (grund or "").strip().lower()
    return g == "v" or g.startswith("versp")


def kurz(grund):
    """Kuerzel fuer die Zelle: laengere Woerter auf die ersten 2 Buchstaben ("Prüfung" -> "Pr"); leer -> "A"."""
    g = (grund or "").strip()
    return (g[:2] if len(g) > 2 else g) or "A"


def _teil_zelle(e, iso, zeiten):
    """Ein Eintrag an einem Tag -> {kuerzel, farbe, ...}. farbe: gruen (entschuldigt), rot (nicht entschuldigt), offen,
    gelb (entschuldigte Verspaetung; nicht entschuldigte rot, offene grau)."""
    verspaetung = _ist_verspaetung(e["grund"])
    teil = not verspaetung and _teil(e, iso, zeiten)
    farbe = {"entschuldigt": "gruen", "nicht_entschuldigt": "rot"}.get(e["status"], "offen")
    if verspaetung:
        minuten = None
        if e["von_datum"] == e["bis_datum"] and e["von_zeit"] and e["bis_zeit"]:
            minuten = max(0, _minuten(e["bis_zeit"]) - _minuten(e["von_zeit"]))
        kuerzel = "V"
        farbe = "gelb" if farbe == "gruen" else farbe
    else:
        # nur ein Teil des Tages: Fehlzeit in Minuten unter dem Kuerzel wie bei Verspaetungen; ist das
        # Unterrichtsende unbekannt, bleibt bei Kuerzeln wie K, B das "½" stehen
        minuten = _fehlminuten(e, iso, zeiten) if teil else None
        kuerzel = "|" if farbe == "offen" else kurz(e["grund"]) + ("½" if teil and minuten is None else "")
    return {"kuerzel": kuerzel, "farbe": farbe, "verspaetung": verspaetung, "minuten": minuten, "teil": teil,
            "grund": e["grund"], "status": e["status"], "status_text": e["status_text"], "text": e["text"],
            "entschuldigungstext": e["entschuldigungstext"], "unterbrechungen": e["unterbrechungen"],
            "von_datum": e["von_datum"], "von_zeit": e["von_zeit"], "bis_datum": e["bis_datum"], "bis_zeit": e["bis_zeit"]}


RANG = {"rot": 4, "offen": 3, "gruen": 2, "gelb": 1}


def uebersicht(con, lid, kid, von=None, bis=None, heute=None):
    """Tabelle der Klasse: {klasse, von, bis, tage: [{datum, beginn, ende}], schueler: [{id, name, foto, aktiv, zellen:
    {iso: {kuerzel, farbe, kommentar, eintraege}}, summe}], importe, abgedeckt: [[von, bis]]}. Zellen ohne Eintrag an
    abgedeckten vergangenen Schultagen bekommen den Punkt."""
    kid = schuelerliste.klasse_pruefen(con, lid, kid)
    heute = heute or db.heute()
    if bis:
        bis = _iso(bis, "bis")
    else:
        bis = heute
    if von:
        von = _iso(von, "von")
    else:
        sj = grunddaten.schuljahr_zum(con, bis)
        von = datetime.date.fromisoformat(sj["beginn"]) if sj else bis - datetime.timedelta(days=120)
    if bis < von:
        raise AbwesenheitFehler("Der Zeitraum endet vor seinem Beginn.")
    if (bis - von).days > MAX_TAGE:
        von = bis - datetime.timedelta(days=MAX_TAGE)
    v_iso, b_iso = von.isoformat(), bis.isoformat()
    tage = schultage(con, kid, von, bis)
    frei = stundenplan.freie_tage(con, von, bis)
    eintraege = [dict(z) for z in con.execute(
        "SELECT * FROM abwesenheit WHERE klasse_id = ? AND von_datum <= ? AND bis_datum >= ? ORDER BY von_datum, von_zeit",
        (kid, b_iso, v_iso))]
    # Tage je Eintrag: die Schultage darin. Liegt eine Abwesenheit ganz ausserhalb der bekannten Schultage (z. B. ein
    # eintaegiger Termin an einem anderen Tag), bekommt ihr erster bzw. letzter Tag eine eigene Spalte ("extra").
    schultag = set(tage)
    extra = set()
    for e in eintraege:
        if any(e["von_datum"] <= iso <= e["bis_datum"] for iso in schultag):
            continue
        for iso in {e["von_datum"], e["bis_datum"]}:
            d = datetime.date.fromisoformat(iso)
            if v_iso <= iso <= b_iso and d.isoweekday() <= 5 and iso not in frei and iso not in tage:
                tage[iso] = None
                extra.add(iso)
    reihen, nach_name = [], {}
    for s in schuelerliste.liste(con, lid, kid):
        r = {"id": s["id"], "name": s["name"], "foto": s.get("foto"), "aktiv": bool(s["aktiv"]), "zellen": {}, "fremd": False}
        reihen.append(r)
        nach_name.setdefault(schuelerliste._namensschluessel(s), r)
    for e in eintraege:
        schluessel = schuelerliste.normalisiert(e["nachname"]) + "|" + schuelerliste.normalisiert(e["vorname"])
        r = nach_name.get(schluessel)
        if r is None:
            r = nach_name[schluessel] = {"id": None, "name": e["nachname"] + (", " + e["vorname"] if e["vorname"] else ""),
                                          "foto": None, "aktiv": True, "zellen": {}, "fremd": True}
            reihen.append(r)
        for iso in sorted(tage):
            if e["von_datum"] <= iso <= e["bis_datum"] and (tage[iso] is not None or iso in (e["von_datum"], e["bis_datum"])):
                r["zellen"].setdefault(iso, []).append(_teil_zelle(e, iso, tage[iso]))
    importe = [dict(z) for z in con.execute(
        "SELECT i.von, i.bis, i.dateiname, i.eintraege, i.zeit, l.name AS wer FROM abwesenheit_import i "
        "LEFT JOIN lehrkraft l ON l.id = i.lehrkraft_id WHERE i.klasse_id = ? ORDER BY i.zeit DESC, i.id DESC", (kid,))]
    abgedeckt = sorted({(i["von"], i["bis"]) for i in importe})
    h_iso = heute.isoformat()
    for r in reihen:
        summe = {"fehltage": 0, "unentschuldigt": 0, "offen": 0, "verspaetungen": 0, "minuten": 0}
        zellen = {}
        for iso, teile in r["zellen"].items():
            fehl = [t for t in teile if not t["verspaetung"]]
            summe["fehltage"] += 1 if fehl else 0
            summe["unentschuldigt"] += 1 if any(t["farbe"] == "rot" for t in fehl) else 0
            summe["offen"] += 1 if any(t["farbe"] == "offen" for t in fehl) else 0
            for t in teile:
                if t["verspaetung"]:
                    summe["verspaetungen"] += 1
                    summe["minuten"] += t["minuten"] or 0
            kuerzel = []
            for t in teile:
                if t["kuerzel"] not in kuerzel:
                    kuerzel.append(t["kuerzel"])
            # Minuten unter dem Kuerzel: Verspaetungen und offene Fehlzeiten, die nur einen Teil des Tages dauern
            unten = " ".join(str(t["minuten"]) for t in teile if t["minuten"] is not None)
            zellen[iso] = {"kuerzel": " ".join(kuerzel), "minuten": unten,
                           "farbe": max((t["farbe"] for t in teile), key=lambda f: RANG[f]),
                           "kommentar": any(t["text"] or t["entschuldigungstext"] for t in teile), "eintraege": teile}
        r["zellen"], r["summe"] = zellen, summe
    reihen = [r for r in reihen if r["aktiv"] or r["zellen"]]
    reihen.sort(key=lambda r: (r["fremd"], schuelerliste.normalisiert(r["name"])))
    return {"klasse": {"id": kid, "name": _klassenname(con, kid)}, "von": v_iso, "bis": b_iso, "heute": h_iso,
            "tage": [{"datum": iso, "beginn": (tage[iso] or [None, None])[0], "ende": (tage[iso] or [None, None])[1],
                      "abgedeckt": any(a <= iso <= b for a, b in abgedeckt), "extra": iso in extra} for iso in sorted(tage)],
            "schueler": reihen, "importe": importe[:5], "abgedeckt": [list(a) for a in abgedeckt],
            "schultage": schultage_quelle(con, kid)}


# --- PDF-Bericht (A4 quer): dieselbe Tabelle, danach alle Kommentare (auf Papier gibt es kein Darueberfahren) ---

PDF_FARBEN = {   # Hintergrund, Schrift
    "gruen": ((0.93, 0.96, 0.85), (0.29, 0.42, 0.0)),
    "rot": ((0.98, 0.91, 0.94), (0.83, 0.0, 0.37)),
    "gelb": ((0.99, 0.945, 0.84), (0.54, 0.35, 0.0)),
    "offen": ((0.945, 0.953, 0.965), (0.11, 0.14, 0.2)),
}
PDF_STATUS = {"entschuldigt": "entschuldigt", "nicht_entschuldigt": "nicht entschuldigt", "offen": "offen"}


def _tag_text(iso):
    return "%s.%s.%s" % (iso[8:10], iso[5:7], iso[:4]) if iso else ""


def bericht_pdf(con, lid, kid, von=None, bis=None, lehrkraft=""):
    """Abwesenheiten der Klasse als PDF (A4 quer). Rueckgabe (pdf, dateiname)."""
    from . import exporte, fotos, pdf
    MM, B, H = pdf.MM, pdf.A4_QUER[0], pdf.A4_QUER[1]
    A = uebersicht(con, lid, kid, von, bis)
    if not A["tage"]:
        raise AbwesenheitFehler("In diesem Zeitraum hat die Klasse laut den Stundenplänen keinen Unterricht.")
    kd = exporte._kopfdaten(con)
    klasse = A["klasse"]["name"]
    links, rechts = 15 * MM, B - 15 * MM
    name_b, summe_b, zeile_h = 46 * MM, 9 * MM, 5.2 * MM
    summen = (("fehltage", "Fehlt."), ("unentschuldigt", "unent."), ("offen", "offen"), ("verspaetungen", "V"))
    flaeche = rechts - links - name_b - len(summen) * summe_b - 2 * MM
    je_seite = max(1, int(flaeche // (6 * MM)))
    anzahl = -(-len(A["tage"]) // je_seite)              # gleich grosse Bloecke statt einer kurzen letzten Seite
    je_seite = -(-len(A["tage"]) // anzahl)
    bloecke = [A["tage"][i:i + je_seite] for i in range(0, len(A["tage"]), je_seite)]
    letzter = A["importe"][0] if A["importe"] else None
    fehltage = sum(s["summe"]["fehltage"] for s in A["schueler"])
    unter = "%s bis %s · %d Schultage (%s) · %d Fehltage in der Klasse · %s" % (
        _tag_text(A["von"]), _tag_text(A["bis"]), len(A["tage"]), "laut WebUntis" if A["schultage"] else "laut Stundenplänen", fehltage,
        ("WebUntis-Bericht vom %s" % _tag_text(letzter["zeit"][:10])) if letzter else "noch kein WebUntis-Bericht eingelesen")
    seiten = []
    mitte = lambda s, x, w, y, t, g, fett=False, farbe=exporte.TEXT: s.text(x + (w - pdf.textbreite(t, g, fett)) / 2, y, t, g, fett, farbe)  # noqa: E731

    def zelle_text(s, x, w, unten, kuerzel, minuten, farbe):
        """Kuerzel in der Zelle; Minuten (Verspaetung, offene Teilzeit) klein darunter, Zeilenhoehe bleibt."""
        if minuten:
            mitte(s, x, w, unten + 2.75 * MM, pdf.kuerzen(kuerzel, 6, w - 0.8 * MM, True), 6, True, farbe)
            mitte(s, x, w, unten + 0.75 * MM, pdf.kuerzen(minuten, 5, w - 0.8 * MM), 5, False, farbe)
        else:
            mitte(s, x, w, unten + 1.6 * MM, pdf.kuerzen(kuerzel, 6.5, w - 0.8 * MM, True), 6.5, True, farbe)

    def neue_seite(zusatz=""):
        s = pdf.Seite(pdf.A4_QUER)
        seiten.append(s)
        if len(seiten) == 1:
            return s, fotos.kopf(s, kd, klasse, "Abwesenheiten " + klasse, unter)
        s.text(links, H - 15 * MM, pdf.kuerzen("Abwesenheiten %s%s" % (klasse, zusatz), 11, rechts - links, True), 11, True, exporte.BLAU)
        return s, H - 22 * MM

    def tabellenkopf(s, y, block, spalte_b):
        x0 = links + name_b
        s.rechteck(links, y - 12 * MM, x0 - links + len(block) * spalte_b, 12 * MM, exporte.HELL)
        s.text(links + 1 * MM, y - 10 * MM, "Schüler", 8, True, exporte.LEISE)
        anfang = 0
        for j, t in enumerate(block + [None]):
            if t is None or (j and t["datum"][:7] != block[j - 1]["datum"][:7]):
                monat = block[anfang]["datum"]
                breite = (j - anfang) * spalte_b
                text = ("%s %s" % (MONATE[int(monat[5:7]) - 1], monat[:4])) if breite > 22 * MM else MONATE[int(monat[5:7]) - 1][:3]
                s.text(x0 + anfang * spalte_b + 1 * MM, y - 4 * MM, pdf.kuerzen(text, 7, breite - 1.5 * MM, True), 7, True, exporte.LEISE)
                if anfang:
                    s.linie(x0 + anfang * spalte_b, y, x0 + anfang * spalte_b, y - 12 * MM, (0.7, 0.73, 0.78), 0.8)
                anfang = j
            if t is not None:
                x = x0 + j * spalte_b
                farbe = exporte.BLAU if t["datum"] == A["heute"] else exporte.LEISE
                mitte(s, x, spalte_b, y - 7.8 * MM, WOCHENTAGE[datetime.date.fromisoformat(t["datum"]).weekday()], 5.5, False, farbe)
                mitte(s, x, spalte_b, y - 11 * MM, t["datum"][8:10], 7, True, farbe)
        sx = x0 + len(block) * spalte_b + 2 * MM
        s.rechteck(sx, y - 12 * MM, len(summen) * summe_b, 12 * MM, exporte.HELL)
        for i, (_, t) in enumerate(summen):
            mitte(s, sx + i * summe_b, summe_b, y - 11 * MM, t, 6.5, True, exporte.LEISE)
        return y - 12 * MM

    def reihe(s, y, r, block, spalte_b):
        x0, unten = links + name_b, y - zeile_h
        name = r["name"] + (" (nicht in der Liste)" if r["fremd"] else "")
        s.text(links + 1 * MM, unten + 1.6 * MM, pdf.kuerzen(name, 8, name_b - 2 * MM), 8,
               farbe=exporte.LEISE if r["fremd"] or not r["aktiv"] else exporte.TEXT)
        for j, t in enumerate(block):
            x, z = x0 + j * spalte_b, r["zellen"].get(t["datum"])
            if z:
                hg, schrift = PDF_FARBEN[z["farbe"]]
                s.rechteck(x + 0.3 * MM, unten + 0.3 * MM, spalte_b - 0.6 * MM, zeile_h - 0.6 * MM, hg)
                zelle_text(s, x, spalte_b, unten, z["kuerzel"], z["minuten"], schrift)
                if z["kommentar"]:
                    s.rechteck(x + spalte_b - 1.5 * MM, y - 1.5 * MM, 1.1 * MM, 1.1 * MM, exporte.BLAU)
            elif not t["abgedeckt"]:
                s.rechteck(x, unten, spalte_b, zeile_h, (0.965, 0.97, 0.975))
            elif t["datum"] <= A["heute"]:
                mitte(s, x, spalte_b, unten + 1.6 * MM, "·", 8, False, exporte.LEISE)
        sx = x0 + len(block) * spalte_b + 2 * MM
        for i, (k, _) in enumerate(summen):
            n = r["summe"][k]
            mitte(s, sx + i * summe_b, summe_b, unten + 1.6 * MM, str(n) if n else "–", 7.5, bool(n),
                  PDF_FARBEN["rot"][1] if n and k == "unentschuldigt" else (exporte.TEXT if n else exporte.LEISE))
        ende = sx + len(summen) * summe_b
        s.linie(links, unten, ende, unten, (0.88, 0.89, 0.91), 0.4)
        for j, t in enumerate(block):
            if j and t["datum"][:7] != block[j - 1]["datum"][:7]:
                s.linie(x0 + j * spalte_b, y, x0 + j * spalte_b, unten, (0.7, 0.73, 0.78), 0.8)
        s.linie(x0, y, x0, unten, (0.7, 0.73, 0.78), 0.8)
        s.linie(sx, y, sx, unten, (0.7, 0.73, 0.78), 0.8)

    def legende(s, y):
        """Legende unter der Tabelle; reicht eine Zeile nicht, geht es in einer zweiten weiter."""
        teile = [("·", "", None, "da"), ("|", "", "offen", "offen"), ("|", "45", "offen", "offen, Teil des Tages (Min.)"),
                 ("V", "12", "gelb", "Verspätung entsch. (Min.)"), ("V", "12", "rot", "Verspätung nicht entsch."),
                 ("K", "", "gruen", "entschuldigt"), ("K", "", "rot", "nicht entschuldigt"), ("K", "45", "gruen", "Teil des Tages (Min.)"),
                 ("", "", "kommentar", "Kommentar (Liste am Ende)"), ("", "", "unbekannt", "kein Bericht für den Tag")]
        x = links
        for kuerzel, minuten, farbe, text in teile:
            breite = (2.5 * MM if farbe == "kommentar" else 8 * MM) + pdf.textbreite(text, 6.5)
            if x > links and x + breite > rechts:
                x, y = links, y - 5.5 * MM
            if farbe == "kommentar":
                s.rechteck(x, y + 1.3 * MM, 1.1 * MM, 1.1 * MM, exporte.BLAU)
            elif farbe == "unbekannt":
                s.rechteck(x, y - 1.6 * MM, 7 * MM, zeile_h - 0.6 * MM, (0.965, 0.97, 0.975))
            else:
                if farbe:
                    s.rechteck(x, y - 1.6 * MM, 7 * MM, zeile_h - 0.6 * MM, PDF_FARBEN[farbe][0])
                zelle_text(s, x, 7 * MM, y - 1.3 * MM, kuerzel, minuten, PDF_FARBEN[farbe][1] if farbe else exporte.LEISE)
            s.text(x + breite - pdf.textbreite(text, 6.5), y, text, 6.5, farbe=exporte.LEISE)
            x += breite + 5 * MM
        s.text(links, y - 5 * MM, "Kürzel aus der Spalte „Abwesenheitsgrund“ in WebUntis, längere Wörter auf die ersten 2 Buchstaben gekürzt. "
               "Fehlt. = Tage mit Fehlzeit (ohne Verspätungen), unent. = davon nicht entschuldigt, offen = davon offen, V = Verspätungen.",
               6.5, farbe=exporte.LEISE)

    for bi, block in enumerate(bloecke):
        spalte_b = min(10 * MM, flaeche / len(block))
        zusatz = " · %s bis %s" % (_tag_text(block[0]["datum"]), _tag_text(block[-1]["datum"]))
        reihen, start = A["schueler"], 0
        while True:
            s, y = neue_seite(zusatz)
            y = tabellenkopf(s, y, block, spalte_b)
            platz = max(1, int((y - 42 * MM) // zeile_h))   # Platz fuer die zweizeilige Legende
            for r in reihen[start:start + platz]:
                reihe(s, y, r, block, spalte_b)
                y -= zeile_h
            start += platz
            legende(s, y - 6 * MM)
            if start >= len(reihen):
                break

    # Kommentare: alle Eintraege mit Text/Grund, Entschuldigungstext oder Unterbrechungen
    kommentare = []
    for r in A["schueler"]:
        gesehen = set()
        for iso in sorted(r["zellen"]):
            for e in r["zellen"][iso]["eintraege"]:
                schluessel = (e["von_datum"], e["von_zeit"], e["grund"], e["text"])
                if (e["text"] or e["entschuldigungstext"] or e["unterbrechungen"]) and schluessel not in gesehen:
                    gesehen.add(schluessel)
                    kommentare.append((r["name"], e))
    if kommentare:
        spalten = ((links, "Datum"), (links + 40 * MM, "Schüler"), (links + 88 * MM, "Grund"), (links + 112 * MM, "Status"),
                   (links + 140 * MM, "Kommentar"))
        text_b = rechts - links - 140 * MM
        s, y = neue_seite(" · Kommentare")
        y -= 3 * MM

        def kopfzeile(s, y):
            s.rechteck(links, y - 2 * MM, rechts - links, 6.5 * MM, exporte.HELL)
            for x, t in spalten:
                s.text(x + 1 * MM, y, t, 8, True)
            return y - 7 * MM

        y = kopfzeile(s, y)
        for name, e in kommentare:
            zeilen = []
            for etikett, wert in (("", e["text"]), ("Entschuldigung: ", e["entschuldigungstext"]), ("Unterbrechungen: ", e["unterbrechungen"])):
                if wert:
                    zeilen += pdf.umbrechen(etikett + wert, 8, text_b - 2 * MM)
            hoehe = max(1, len(zeilen)) * 3.8 * MM + 2.5 * MM
            if y - hoehe < 24 * MM:
                s, y = neue_seite(" · Kommentare")
                y = kopfzeile(s, y)
            datum = _tag_text(e["von_datum"]) + (" – " + _tag_text(e["bis_datum"]) if e["bis_datum"] != e["von_datum"] else "")
            zeit = (e["von_zeit"] + "–" + e["bis_zeit"]) if e["von_datum"] == e["bis_datum"] and e["von_zeit"] else ""
            s.text(links + 1 * MM, y, pdf.kuerzen(datum, 8, 38 * MM), 8)
            if zeit:
                s.text(links + 1 * MM, y - 3.8 * MM, zeit, 7, farbe=exporte.LEISE)
            s.text(links + 41 * MM, y, pdf.kuerzen(name, 8, 46 * MM), 8)
            grund = ("Verspätung" + (" %d Min." % e["minuten"] if e["minuten"] is not None else "")) if e["verspaetung"] else (e["grund"] or "–")
            s.text(links + 89 * MM, y, pdf.kuerzen(grund, 8, 22 * MM), 8)
            s.text(links + 113 * MM, y, PDF_STATUS[e["status"]], 8, farbe=PDF_FARBEN["rot"][1] if e["status"] == "nicht_entschuldigt" else exporte.TEXT)
            for i, z in enumerate(zeilen):
                s.text(links + 141 * MM, y - i * 3.8 * MM, z, 8)
            unten = y - (max(1, len(zeilen), 2 if zeit else 1) - 1) * 3.8 * MM - 2 * MM
            s.linie(links, unten, rechts, unten, (0.9, 0.91, 0.93), 0.4)
            y = unten - 4.5 * MM
    for nr, seite in enumerate(seiten, 1):
        exporte._fuss(seite, nr, len(seiten), (lehrkraft + " · " if lehrkraft else "") + "nur zur Übersicht, geführt wird in WebUntis · vertraulich", kd)
    name = "Abwesenheiten %s %s bis %s.pdf" % (klasse, A["von"], A["bis"])
    return pdf.dokument(seiten, titel="Abwesenheiten " + klasse), name


MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
WOCHENTAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
