"""Abwesenheiten aus WebUntis (0.31.0): Uebersicht je Klasse, nur zur Anzeige.

Gefuehrt wird die Anwesenheit ausschliesslich in WebUntis. Der Kalender liest den WebUntis-Bericht "Abwesenheiten"
(AbsenceList_JJJJMMTT_HHMM.csv, Tabulator) ein und zeigt je Schueler eine Zeile, je Berufsschultag eine Spalte:
  ·      den ganzen Tag da (nur an Tagen, die ein eingelesener Bericht abdeckt)
  –      Abwesenheit offen (noch nicht entschuldigt oder abgelehnt)
  V12    Verspaetung (Abwesenheitsgrund V) mit Minuten
  K, P … Kuerzel aus der Spalte Abwesenheitsgrund; gruen entschuldigt, rot nicht entschuldigt; ½ = nur ein Teil des Tages
Text/Grund und Entschuldigungstext erscheinen als Kommentar beim Darueberfahren bzw. Antippen.

Berufsschultage einer Klasse: alle Tage, an denen irgendeine Lehrkraft die Klasse laut Stundenplan hat (ohne Ferien und
Feiertage), dazu jeder Tag mit einer Abwesenheit. Ein neuer Bericht ersetzt die Eintraege der Klasse im gewaehlten
Zeitraum. Zugriff wie bei der gemeinsamen Schuelerliste (alle Lehrkraefte der Klasse, der Admin).

Uebernommen werden nur Name, WebUntis-Id, Zeiten, Grund, Status und die beiden Texte; "gemeldet von" und die
Entschuldigungsnummer bleiben draussen.
"""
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
    """{iso: [beginn, ende]} der Tage, an denen die Klasse laut den Stundenplaenen aller Lehrkraefte Unterricht hat."""
    tage = {}
    lehrkraefte = [z[0] for z in con.execute(
        "SELECT DISTINCT v.lehrkraft_id FROM stundenplan_version v JOIN stundenplan_eintrag e ON e.version_id = v.id "
        "WHERE e.klasse_id = ?", (kid,))]
    if not lehrkraefte:
        return tage
    frei = stundenplan.freie_tage(con, von, bis)
    regel = stundenplan.a_woche_regel(con)
    zeitraum = grunddaten.klassen_zeitraum(con)
    for lid in lehrkraefte:
        liste = stundenplan.versionen(con, lid)
        d = von
        while d <= bis:
            for e in stundenplan._regulaere_stunden(con, lid, d, liste, regel, frei, zeitraum):
                if e["klasse_id"] == kid:
                    t = tage.setdefault(d.isoformat(), [e["beginn"], e["ende"]])
                    t[0], t[1] = min(t[0], e["beginn"]), max(t[1], e["ende"])
            d += datetime.timedelta(days=1)
    return tage


def _teil(e, iso, zeiten):
    """Nur ein Teil des Schultags? (erst spaeter gekommen bzw. frueher gegangen)"""
    if not zeiten:
        return False
    beginn, ende = _minuten(zeiten[0]), _minuten(zeiten[1])
    spaeter = iso == e["von_datum"] and e["von_zeit"] and _minuten(e["von_zeit"]) > beginn + TOLERANZ
    frueher = iso == e["bis_datum"] and e["bis_zeit"] and _minuten(e["bis_zeit"]) < ende - TOLERANZ
    return bool(spaeter or frueher)


def _teil_zelle(e, iso, zeiten):
    """Ein Eintrag an einem Tag -> {kuerzel, farbe, ...}. farbe: gruen (entschuldigt), rot (nicht entschuldigt), offen."""
    verspaetung = e["grund"].strip().upper() == "V"
    teil = not verspaetung and _teil(e, iso, zeiten)
    farbe = {"entschuldigt": "gruen", "nicht_entschuldigt": "rot"}.get(e["status"], "offen")
    if verspaetung:
        minuten = None
        if e["von_datum"] == e["bis_datum"] and e["von_zeit"] and e["bis_zeit"]:
            minuten = max(0, _minuten(e["bis_zeit"]) - _minuten(e["von_zeit"]))
        kuerzel = "V" + (str(minuten) if minuten is not None else "")
    elif farbe == "offen":
        kuerzel, minuten = "–", None
    else:
        kuerzel, minuten = (e["grund"] or "A") + ("½" if teil else ""), None
    return {"kuerzel": kuerzel, "farbe": farbe, "verspaetung": verspaetung, "minuten": minuten, "teil": teil,
            "grund": e["grund"], "status": e["status"], "status_text": e["status_text"], "text": e["text"],
            "entschuldigungstext": e["entschuldigungstext"], "unterbrechungen": e["unterbrechungen"],
            "von_datum": e["von_datum"], "von_zeit": e["von_zeit"], "bis_datum": e["bis_datum"], "bis_zeit": e["bis_zeit"]}


RANG = {"rot": 3, "offen": 2, "gruen": 1}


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
    # Tage je Eintrag: Schultage dazwischen, dazu erster und letzter Tag (sofern Mo-Fr und nicht frei)
    for e in eintraege:
        for iso in (e["von_datum"], e["bis_datum"]):
            d = datetime.date.fromisoformat(iso)
            if v_iso <= iso <= b_iso and d.isoweekday() <= 5 and iso not in frei:
                tage.setdefault(iso, None)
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
            zellen[iso] = {"kuerzel": " ".join(kuerzel), "farbe": max((t["farbe"] for t in teile), key=lambda f: RANG[f]),
                           "kommentar": any(t["text"] or t["entschuldigungstext"] for t in teile), "eintraege": teile}
        r["zellen"], r["summe"] = zellen, summe
    reihen = [r for r in reihen if r["aktiv"] or r["zellen"]]
    reihen.sort(key=lambda r: (r["fremd"], schuelerliste.normalisiert(r["name"])))
    return {"klasse": {"id": kid, "name": _klassenname(con, kid)}, "von": v_iso, "bis": b_iso, "heute": h_iso,
            "tage": [{"datum": iso, "beginn": (tage[iso] or [None, None])[0], "ende": (tage[iso] or [None, None])[1],
                      "abgedeckt": any(a <= iso <= b for a, b in abgedeckt)} for iso in sorted(tage)],
            "schueler": reihen, "importe": importe[:5], "abgedeckt": [list(a) for a in abgedeckt]}
