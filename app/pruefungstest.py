"""Test einer Pruefung aus der Fragensammlung (0.36.0, Stufe 3).

Zusammenstellung (pruefung.test, JSON):
  {eintraege: [{art: "aufgabe", aufgabe_id, antwort: {teil_id: "eigenes"|"linien:n"|"kaestchen:n"|"frei:n"}}
               | {art: "thema", text (HTML)}],
   schlagwort, keys: {"aid:tid": "k3"}, druck: {...}}

Die Punkte der Teilaufgaben werden zur Aufgabenstruktur der Pruefung (Erfassung "Punkte je Aufgabe"): ein Kriterium
je Teilaufgabe, der Schluessel haengt an Aufgabe und Teilaufgabe (nicht an der Position), so bleiben Bewertungen beim
Umsortieren und bei Varianten mit getauschter Reihenfolge richtig zugeordnet.

Ausgaben:
  - Moodle-XML: eine Kategorie fuer den Test, Fragen nummeriert ("01 Name A"), alle mit dem Schlagwort, Bilder verkleinert.
  - Papiertest (PDF, reportlab) im Design der Klassenarbeits-Vorlage: Deckblatt, Aufgabenseiten (Thema-Bloecke,
    Tabelle Nr | Aufgabe | Punkte soll | Punkte ist), Kopf und Fuss je Seite. Werte berechneter Aufgaben aus einem
    Wertesatz; Varianten A, B, C … mit eigenem Wertesatz, wahlweise getauschter Reihenfolge und gemischten Antworten;
    Loesungsblatt je Variante; Blaetter je Schueler mit eigenen Werten und Loesungsliste.
"""
import datetime
import hashlib
import html
import html.parser
import io
import json
import math
import os
import random
import re

from . import db, formel, fragen, fragen_moodle, pruefungen, schule

MAX_EINTRAEGE = 60
MAX_VARIANTEN = 6
ANTWORT = re.compile(r"^(eigenes|linien:\d{1,2}|kaestchen:\d{1,2}|frei:\d{1,2})$")
HINWEISE = ("Alle Rechengänge sind vollständig auszuführen. Behauptungen sind zu begründen. Beschriften Sie alle "
            "Arbeitsblätter mit Ihrem Namen und der Aufgabennummer. Angegebene Zwischenergebnisse müssen ebenso ermittelt "
            "werden. Geben Sie die in Worten verlangten Antworten ausreichend umfassend an, drücken Sie sich präzise und in "
            "ganzen Sätzen aus und verwenden Sie die mathematische Fachsprache.")
DRUCK = {"deckblatt": True, "betrieb": True, "zeit": "", "hilfsmittel": "Taschenrechner, Tabellenbuch", "hinweise": None,
         "satz": 1, "varianten": 1, "tauschen": False, "mischen": False, "thema_seite": False, "antwort": "eigenes"}


class TestFehler(Exception):
    """Fehler mit einer Meldung fuer die Oberflaeche."""


def buchstabe(nr):
    return chr(96 + nr) if nr <= 26 else str(nr)


def _fmt(x):
    if x is None:
        return ""
    return str(int(round(x))) if abs(x - round(x)) < 1e-9 else ("%.2f" % x).rstrip("0").rstrip(".").replace(".", ",")


# --- Laden und Speichern ---

def _roh(p):
    try:
        t = json.loads(p["test"] or "{}")
    except ValueError:
        t = {}
    return t if isinstance(t, dict) else {}


def _druck_vorgabe(con, lid):
    d = dict(DRUCK)
    try:
        eigen = json.loads(db.einstellung(con, "pruefungstest_druck:%d" % lid, "{}") or "{}")
    except ValueError:
        eigen = {}
    if isinstance(eigen, dict):
        d.update({k: eigen[k] for k in DRUCK if k in eigen})
    if d["hinweise"] is None:
        v = fragen.vorgaben(con, lid)
        d["hinweise"] = HINWEISE + (" Runden Sie auf %d signifikante Stellen." % v["stellen"] if v["stellenart"] == "signifikant"
                                    else " Runden Sie auf %d Nachkommastellen." % v["stellen"])
    return d


def _aufgabe(con, aid):
    """Aufgabe mit Teilen (daten als dict) und Rechnung; None, wenn es sie nicht mehr gibt."""
    z = con.execute("SELECT * FROM aufgabe WHERE id = ?", (aid,)).fetchone()
    if z is None:
        return None
    a = dict(z)
    a["rechnung"] = json.loads(a["rechnung"]) if a.get("rechnung") else {}
    a["teile"] = []
    for t in con.execute("SELECT * FROM aufgabe_teil WHERE aufgabe_id = ? ORDER BY reihenfolge, id", (aid,)):
        t = dict(t)
        t["daten"] = json.loads(t["daten"] or "{}")
        a["teile"].append(t)
    return a


def _saetze(a):
    """Anzahl der Wertesaetze einer Aufgabe (0 = keine Werte)."""
    if a["rechnung"].get("saetze"):
        return len(a["rechnung"]["saetze"])
    alt = [len(v.get("werte") or []) for t in a["teile"] if t["typ"] == "berechnet" and "zeilen" not in t["daten"]
           for v in t["daten"].get("variablen", [])]
    return min(alt) if alt else 0


def _kopfdaten(con, p):
    lf = con.execute("SELECT l.nummer, l.name, b.einheit FROM lernfeld l JOIN bildungsgang b ON b.id = l.bildungsgang_id "
                     "WHERE l.id = ?", (p["lernfeld_id"],)).fetchone() if p["lernfeld_id"] else None
    fach = ""
    if lf:
        fach = ("Modul " if lf["einheit"] == "modul" else "Lernfeld ") + fragen.lf_schluessel(lf["nummer"])
    kl = con.execute("SELECT name, bildungsgang_id FROM klasse WHERE id = ?", (p["klasse_id"],)).fetchone()
    sj = con.execute("SELECT name FROM schuljahr WHERE id = ?", (p["schuljahr_id"],)).fetchone()
    lk = con.execute("SELECT name FROM lehrkraft WHERE id = ?", (p["lehrkraft_id"],)).fetchone()
    datum = p["datum"] or p["fenster_bis"] or ""
    a = schule.angaben(con)
    return {"fach": fach, "klasse": kl["name"] if kl else "", "bildungsgang_id": kl["bildungsgang_id"] if kl else None,
            "schuljahr": sj["name"] if sj else "", "lehrkraft": lk["name"] if lk else "", "titel": p["titel"],
            "datum": datetime.date.fromisoformat(datum).strftime("%d.%m.%Y") if datum else "",
            "web": a["web"] or a["name"], "logo": schule.logo(con) if a["logo"] else None}


def _schlagwort(kd, p):
    roh = "%s %s %s" % (kd["klasse"], p["titel"], p["datum"] or p["fenster_bis"] or "")
    roh = roh.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("Ä", "Ae").replace("Ö", "Oe").replace("Ü", "Ue").replace("ß", "ss")
    return re.sub(r"-+", "-", re.sub(r"[^A-Za-z0-9]+", "-", roh)).strip("-")[:60] or "test"


def _nummern(eintraege, aufgaben):
    """Nummer je Aufgaben-Eintrag (Index -> Nr) in der Grundreihenfolge; reine Beschreibungen bekommen keine."""
    nr, aus = 0, {}
    for i, e in enumerate(eintraege):
        if e["art"] == "aufgabe" and aufgaben.get(e["aufgabe_id"]) and aufgaben[e["aufgabe_id"]]["teile"]:
            nr += 1
            aus[i] = nr
    return aus


def holen(con, konto, pid):
    p = pruefungen._pruefung(con, konto["id"], pid)
    t = _roh(p)
    kd = _kopfdaten(con, p)
    druck = _druck_vorgabe(con, konto["id"])
    druck.update({k: v for k, v in (t.get("druck") or {}).items() if k in DRUCK})
    eintraege, aufgaben, entfernt = [], {}, 0
    for e in t.get("eintraege") or []:
        if e.get("art") == "aufgabe":
            a = aufgaben.get(e["aufgabe_id"]) or _aufgabe(con, e["aufgabe_id"])
            if a is None:
                entfernt += 1
                continue
            aufgaben[a["id"]] = a
        eintraege.append(e)
    nummern = _nummern(eintraege, aufgaben)
    aus, summe, saetze = [], 0.0, []
    for i, e in enumerate(eintraege):
        if e["art"] == "thema":
            aus.append({"art": "thema", "text": e.get("text", "")})
            continue
        a = aufgaben[e["aufgabe_id"]]
        punkte = sum(x["punkte"] for x in a["teile"])
        summe += punkte
        if _saetze(a):
            saetze.append(_saetze(a))
        aus.append({"art": "aufgabe", "aufgabe_id": a["id"], "nr": nummern.get(i), "name": a["name"], "punkte": round(punkte, 4),
                    "kategorie": " › ".join(fragen.kategorie_pfad(con, a["kategorie_id"])), "kategorie_id": a["kategorie_id"],
                    "vorschau": fragen.nur_text(a["text"] or (a["teile"][0]["text"] if a["teile"] else ""))[:160],
                    "antwort": e.get("antwort") or {}, "saetze": _saetze(a), "werte": e.get("werte") or {},
                    "variablen": [{"name": v["name"], "stellen": v.get("stellen", 2), "satz": _werte(a, druck["satz"] - 1)[0].get(v["name"])}
                                  for v in a["rechnung"].get("variablen") or []],
                    "teile": [{"id": x["id"], "typ": x["typ"], "typname": fragen.TYPEN.get(fragen.typ_schluessel(x), x["typ"]), "punkte": x["punkte"],
                               "buchstabe": buchstabe(j) if len(a["teile"]) > 1 else ""} for j, x in enumerate(a["teile"], 1)]})
    lf = con.execute("SELECT lernfeld_id FROM pruefung WHERE id = ?", (pid,)).fetchone()[0]
    return {"eintraege": aus, "summe": round(summe, 4), "entfernt": entfernt, "druck": druck,
            "schlagwort": t.get("schlagwort") or _schlagwort(kd, p), "saetze": min(saetze) if saetze else 0,
            "bildungsgang_id": kd["bildungsgang_id"], "lernfeld_id": lf, "erfassung": p["erfassung"],
            "abgeschlossen": p["stand"] == "ausgewertet", "struktur_passt": _struktur_passt(p, t, aufgaben, eintraege)}


def _druck_pruefen(d, alt):
    if not isinstance(d, dict):
        return alt
    neu = dict(alt)
    for k in ("deckblatt", "betrieb", "tauschen", "mischen", "thema_seite"):
        if k in d:
            neu[k] = bool(d[k])
    for k, laenge in (("zeit", 40), ("hilfsmittel", 200), ("hinweise", 2000)):
        if k in d:
            neu[k] = str(d[k] or "").strip()[:laenge]
    for k, hoch in (("satz", 100), ("varianten", MAX_VARIANTEN)):
        if k in d:
            try:
                neu[k] = max(1, min(hoch, int(d[k])))
            except (TypeError, ValueError):
                raise TestFehler("Ungültige Zahl bei „%s“." % {"satz": "Wertesatz", "varianten": "Varianten"}[k])
    if "antwort" in d:
        if not ANTWORT.match(str(d["antwort"])):
            raise TestFehler("Unbekannter Antwortplatz.")
        neu["antwort"] = d["antwort"]
    return neu


def speichern(con, konto, pid, daten):
    """Zusammenstellung, Schlagwort und Druckeinstellungen speichern. Bei Erfassung 'Punkte je Aufgabe' folgt die
    Aufgabenstruktur der Pruefung dem Test. Rueckgabe: True, wenn sich die Struktur geaendert hat."""
    p = pruefungen._pruefung(con, konto["id"], pid)
    t = _roh(p)
    eintraege, gesehen = [], set()
    roh = daten.get("eintraege")
    if roh is not None:
        if not isinstance(roh, list) or len(roh) > MAX_EINTRAEGE:
            raise TestFehler("Ein Test hat höchstens %d Einträge." % MAX_EINTRAEGE)
        for e in roh:
            if not isinstance(e, dict):
                raise TestFehler("Ungültiger Eintrag.")
            if e.get("art") == "thema":
                # Bilder nur aus Aufgaben der Sammlung (frisch hochgeladene ohne Aufgabe raeumt die Sammlung nach einem Tag weg)
                text = fragen.bereinigen(str(e.get("text") or ""), lambda bid: con.execute(
                    "SELECT 1 FROM aufgabe_bild WHERE id = ? AND aufgabe_id IS NOT NULL", (bid,)).fetchone() is not None)
                if len(text) > fragen.MAX_TEXT:
                    raise TestFehler("Der Text eines Themas ist zu lang.")
                eintraege.append({"art": "thema", "text": text})
                continue
            try:
                aid = int(e.get("aufgabe_id"))
            except (TypeError, ValueError):
                raise TestFehler("Ungültige Aufgabe.")
            a = _aufgabe(con, aid)
            if a is None:
                raise TestFehler("Eine Aufgabe gibt es nicht mehr. Bitte neu laden.")
            if aid in gesehen:
                raise TestFehler("„%s“ steht schon im Test." % a["name"])
            gesehen.add(aid)
            teil_ids = {str(x["id"]) for x in a["teile"]}
            antwort = {}
            for k, v in (e.get("antwort") or {}).items():
                if str(k) in teil_ids and ANTWORT.match(str(v)) and v != "standard":
                    antwort[str(k)] = v
            eintrag = {"art": "aufgabe", "aufgabe_id": aid, "antwort": antwort}
            werte = _eigene_werte(a, e.get("werte"))
            if werte:
                eintrag["werte"] = werte
            eintraege.append(eintrag)
        t["eintraege"] = eintraege
    if "schlagwort" in daten:
        sw = re.sub(r"\s+", " ", str(daten.get("schlagwort") or "")).strip()[:60]
        if sw and not re.fullmatch(r"[\w .,:+-]+", sw):
            raise TestFehler("Das Schlagwort darf nur Buchstaben, Ziffern, Leerzeichen und - _ . , : + enthalten.")
        t["schlagwort"] = sw
    if "druck" in daten:
        alt = _druck_vorgabe(con, konto["id"])
        alt.update({k: v for k, v in (t.get("druck") or {}).items() if k in DRUCK})
        t["druck"] = _druck_pruefen(daten["druck"], alt)
        merken = {k: v for k, v in t["druck"].items() if k not in ("satz", "zeit")}
        db.einstellung_setzen(con, "pruefungstest_druck:%d" % konto["id"], json.dumps(merken, ensure_ascii=False))
    con.execute("UPDATE pruefung SET test = ?, geaendert = ? WHERE id = ?", (json.dumps(t, ensure_ascii=False), db.jetzt(), pid))
    if p["erfassung"] == "aufgaben" and p["stand"] != "ausgewertet" and t.get("eintraege"):
        return struktur_uebernehmen(con, konto, pid, still=True)
    return False


def _eigene_werte(a, roh):
    """Eigene Werte fuer den Papiertest pruefen: {variable: zahl} fuer alle Variablen der Aufgabe, oder {} (Wertesatz)."""
    if not roh:
        return {}
    namen = [v["name"] for v in a["rechnung"].get("variablen") or []]
    if not isinstance(roh, dict) or not namen:
        raise TestFehler("„%s“ hat keine Variablen für eigene Werte." % a["name"])
    werte = {}
    for n in namen:
        x = roh.get(n)
        if x in (None, ""):
            raise TestFehler("„%s“: Bitte einen Wert für %s eintragen." % (a["name"], n))
        try:
            x = float(str(x).replace(",", ".").replace(" ", ""))
        except ValueError:
            raise TestFehler("„%s“: „%s“ ist keine Zahl (%s)." % (a["name"], roh.get(n), n))
        if not math.isfinite(x):
            raise TestFehler("„%s“: Ungültiger Wert für %s." % (a["name"], n))
        werte[n] = x
    _, fehler, _ = _rechnen(a, werte)
    if fehler:
        name, text = next(iter(fehler.items()))
        raise TestFehler("„%s“ mit diesen Werten: %s (%s)." % (a["name"], text.rstrip("."), name))
    return werte


def _kriterien(t, aufgaben, eintraege):
    """Kriterien der Aufgabenstruktur aus dem Test (Grundreihenfolge) und die Schluessel je Aufgabe/Teilaufgabe."""
    keys = dict(t.get("keys") or {})
    belegt = set(keys.values())
    nummern = _nummern(eintraege, aufgaben)
    kriterien, naechster = [], 1
    for i, e in enumerate(eintraege):
        if e["art"] != "aufgabe" or i not in nummern:
            continue
        a = aufgaben[e["aufgabe_id"]]
        mehr = len(a["teile"]) > 1
        for j, x in enumerate(a["teile"], 1):
            if x["punkte"] <= 0:
                continue
            schluessel = "%d:%d" % (a["id"], x["id"])
            if schluessel not in keys:
                while "k%d" % naechster in belegt:
                    naechster += 1
                keys[schluessel] = "k%d" % naechster
                belegt.add(keys[schluessel])
            name = "%d%s · %s" % (nummern[i], buchstabe(j) if mehr else "", a["name"])
            kriterien.append({"key": keys[schluessel], "name": name[:120], "typ": "punkte", "max": x["punkte"]})
    return kriterien, keys


def _struktur_passt(p, t, aufgaben, eintraege):
    if not eintraege:
        return True
    kriterien, _ = _kriterien(t, aufgaben, eintraege)
    if p["erfassung"] != "aufgaben":
        return False
    try:
        ist = json.loads(p["struktur"])["bereiche"][0]["kriterien"]
    except (ValueError, KeyError, IndexError):
        return False
    return [(k["key"], k["name"], k.get("max")) for k in ist] == [(k["key"], k["name"], k["max"]) for k in kriterien]


def struktur_uebernehmen(con, konto, pid, still=False):
    """Punkte des Tests als Aufgabenstruktur (Erfassung 'Punkte je Aufgabe'). Rueckgabe: True bei Aenderung."""
    p = pruefungen._pruefung(con, konto["id"], pid)
    if p["stand"] == "ausgewertet":
        raise TestFehler("Die Prüfung ist abgeschlossen. Bitte zuerst wieder öffnen.")
    t = _roh(p)
    aufgaben = {}
    eintraege = []
    for e in t.get("eintraege") or []:
        if e.get("art") == "aufgabe":
            a = _aufgabe(con, e["aufgabe_id"])
            if a is None:
                continue
            aufgaben[a["id"]] = a
        eintraege.append(e)
    kriterien, keys = _kriterien(t, aufgaben, eintraege)
    if not kriterien:
        if still:
            return False
        raise TestFehler("Der Test hat noch keine Aufgaben mit Punkten.")
    if len(kriterien) > 60:
        raise TestFehler("Mehr als 60 Teilaufgaben mit Punkten: das passt nicht in die Bewertungstabelle.")
    struktur = json.loads(p["struktur"]) if p["erfassung"] == "aufgaben" else {}
    neu = pruefungen.struktur_pruefen({"bereiche": [{"name": "Aufgaben", "gewicht": 1, "kriterien": kriterien}]})
    t["keys"] = keys
    if neu == struktur:
        con.execute("UPDATE pruefung SET test = ? WHERE id = ?", (json.dumps(t, ensure_ascii=False), pid))
        return False
    con.execute("UPDATE pruefung SET erfassung = 'aufgaben', struktur = ?, max_punkte = NULL, test = ?, geaendert = ? WHERE id = ?",
                (json.dumps(neu, ensure_ascii=False), json.dumps(t, ensure_ascii=False), db.jetzt(), pid))
    return True


def _laden(con, konto, pid):
    """Pruefung, Test, Aufgaben (nur vorhandene Eintraege), Kopfdaten."""
    p = pruefungen._pruefung(con, konto["id"], pid)
    t = _roh(p)
    druck = _druck_vorgabe(con, konto["id"])
    druck.update({k: v for k, v in (t.get("druck") or {}).items() if k in DRUCK})
    aufgaben, eintraege = {}, []
    for e in t.get("eintraege") or []:
        if e.get("art") == "aufgabe":
            a = _aufgabe(con, e["aufgabe_id"])
            if a is None:
                continue
            aufgaben[a["id"]] = a
        eintraege.append(e)
    if not any(e["art"] == "aufgabe" for e in eintraege):
        raise TestFehler("Der Test hat noch keine Aufgaben.")
    return p, t, druck, aufgaben, eintraege, _kopfdaten(con, p)


# --- Moodle ---

def moodle_xml(con, konto, pid):
    p, t, druck, aufgaben, eintraege, kd = _laden(con, konto, pid)
    schlagwort = t.get("schlagwort") or _schlagwort(kd, p)
    s = fragen_moodle._Schreiber(con, schlagwort=schlagwort, verkleinern=True)
    s.kategorie(["Prüfungen", ("%s %s" % (kd["klasse"], p["titel"])).strip()])
    nummern = _nummern(eintraege, aufgaben)
    for i, e in enumerate(eintraege):
        # Nummer vorne: in der Fragensammlung (sortiert nach Name) stehen die Fragen in Testreihenfolge
        nr = nummern.get(i) or (min([n for j, n in nummern.items() if j > i] or [len(nummern) + 1]))
        if e["art"] == "thema":
            kurz = fragen.nur_text(e.get("text", "")).strip()
            if len(kurz) > 50:
                kurz = kurz[:50].rsplit(" ", 1)[0] + " …"
            kurz = kurz or "Thema"
            s.beschreibung("%02d (Thema) %s" % (nr, kurz), e.get("text", ""))
            continue
        a = aufgaben[e["aufgabe_id"]]
        roh = dict(a, rechnung=json.dumps(a["rechnung"], ensure_ascii=False) if a["rechnung"] else "")
        fragen_moodle.aufgabe_schreiben(s, roh, "%02d %s" % (nr, a["name"]))
    name = "moodle-%s.xml" % schlagwort
    return s.ergebnis(), name, schlagwort


# --- Werte, Reihenfolge, Loesungen ---

def _werte(a, index, eigene=None):
    """(werte, texte) des Wertesatzes index (wird zyklisch genommen) fuer die Variablen der Aufgabe; eigene Werte
    (aus dem Test) gehen vor."""
    if eigene:
        return dict(eigene), {n: formel.zahl_text(x) for n, x in eigene.items()}
    werte, texte = {}, {}
    r = a["rechnung"]
    if r.get("saetze"):
        satz = r["saetze"][index % len(r["saetze"])]
        stellen = {v["name"]: int(v.get("stellen", 2)) for v in r.get("variablen", [])}
        werte = formel._satz_werte(satz, list(stellen))
        texte = {n: formel.zahl_text(x, stellen[n], "nachkomma") for n, x in werte.items()}
    for t in a["teile"]:
        if t["typ"] == "berechnet" and "zeilen" not in t["daten"]:
            for v in t["daten"].get("variablen", []):
                liste = v.get("werte") or []
                if liste and v.get("name"):
                    x = float(liste[index % len(liste)])
                    werte[v["name"]] = x
                    texte[v["name"]] = formel.zahl_text(x, int(v.get("stellen", 2)), "nachkomma")
    return werte, texte


def _einsetzen(text, texte):
    if not texte:
        return text or ""
    return formel.PLATZHALTER.sub(lambda m: texte.get(m.group(1), m.group(0)), text or "")


def _rechnen(a, werte):
    """Alle Zeilen der Rechnung ausrechnen -> (env, fehler, baeume)."""
    baeume = []
    for t in a["teile"]:
        if t["typ"] == "berechnet" and "zeilen" in t["daten"]:
            for z in t["daten"]["zeilen"]:
                try:
                    baeume.append((z["name"], formel.lesen(z["formel"])))
                except formel.FormelFehler:
                    pass
    winkel = formel.BOGEN if a["rechnung"].get("winkel") == formel.BOGEN else formel.GRAD
    env, fehler = formel.kette(baeume, werte, winkel)
    return env, fehler, dict(baeume)


def mit_ersatz(a, werte):
    """Aufgabe fuer das Blatt: berechnete Teilaufgaben mit Ersatzwerten bekommen den Hinweis mit eingesetzten Zahlen."""
    if not any(t["typ"] == "berechnet" and t["daten"].get("ersatz") for t in a["teile"]):
        return a
    _, _, baeume = _rechnen(a, werte)
    winkel = formel.BOGEN if a["rechnung"].get("winkel") == formel.BOGEN else formel.GRAD
    teile = []
    for t in a["teile"]:
        ersatz = t["daten"].get("ersatz") if t["typ"] == "berechnet" else None
        if ersatz:
            _, fehler, fest = formel.ersatz_kette(list(baeume.items()), werte, ersatz, winkel)
            if all(e["name"] in fest for e in ersatz):
                t = dict(t, text=(t["text"] or "") + formel.ersatz_hinweis(ersatz, lambda i, e: formel.zahl_text(fest[e["name"]][0])))
        teile.append(t)
    return dict(a, teile=teile)


def auswahl_texte(a, t, env):
    """Berechnete Multiple Choice: Text jeder Antwort mit den Werten env (gerundet wie das Ergebnis, mit Einheit)."""
    d = t["daten"]
    winkel = formel.BOGEN if a["rechnung"].get("winkel") == formel.BOGEN else formel.GRAD
    aus = []
    for x in d["auswahl"]["antworten"]:
        try:
            wert = formel.auswerten(formel.lesen(x["formel"]), env, winkel)
            aus.append((formel.zahl_text(wert, d.get("stellen", 4), d.get("stellenart", "signifikant")) + " " + x.get("einheit", "")).strip())
        except (formel.FormelFehler, KeyError, TypeError, ValueError):
            aus.append("?")
    return aus


def mit_auswahl(a, werte):
    """Aufgabe fuer das Blatt: berechnete Multiple Choice bekommt ihre Antworten als Text (daten.antworten wie Multiple Choice)."""
    if not any(t["typ"] == "berechnet" and "auswahl" in t["daten"] for t in a["teile"]):
        return a
    env, _, _ = _rechnen(a, werte)
    teile = []
    for t in a["teile"]:
        if t["typ"] == "berechnet" and "auswahl" in t["daten"]:
            texte = auswahl_texte(a, t, env)
            au = t["daten"]["auswahl"]
            t = dict(t, daten=dict(t["daten"], antworten=[{"text": html.escape(x, quote=False), "anteil": y["anteil"]}
                                                          for x, y in zip(texte, au["antworten"])], nummerierung=au["nummerierung"]))
        teile.append(t)
    return dict(a, teile=teile)


def _gruppen(eintraege):
    gruppen = [{"thema": None, "eintraege": []}]
    for i, e in enumerate(eintraege):
        if e["art"] == "thema":
            gruppen.append({"thema": e, "eintraege": []})
        else:
            gruppen[-1]["eintraege"].append(i)
    return [g for g in gruppen if g["thema"] or g["eintraege"]]


def _zufall(pid, *teile):
    return random.Random(hashlib.sha1(("%s|" % pid + "|".join(str(x) for x in teile)).encode()).hexdigest())


def _anordnung(pid, eintraege, druck, v):
    """Gruppen (Thema + Indizes der Aufgaben) fuer Variante v; ab B wahlweise getauscht (innerhalb eines Themas)."""
    gruppen = _gruppen(eintraege)
    if v and druck["tauschen"]:
        for g in gruppen:
            reihe = list(g["eintraege"])
            if len(reihe) > 1:
                z = _zufall(pid, "reihe", v, g["eintraege"][0])
                for _ in range(5):              # moeglichst anders als Variante A
                    z.shuffle(reihe)
                    if reihe != g["eintraege"]:
                        break
            g["eintraege"] = reihe
    return gruppen


def mc_daten(t):
    """Antworten und Einstellungen einer Multiple-Choice-Teilaufgabe, auch der berechneten (dort unter daten.auswahl)."""
    return t["daten"].get("auswahl") or {} if t["typ"] == "berechnet" else t["daten"]


def _antworten(pid, t, druck, v):
    """Reihenfolge der Antworten einer Multiple-Choice-Teilaufgabe (Indizes) fuer Variante v."""
    n = len(mc_daten(t).get("antworten", []))
    reihe = list(range(n))
    if v and druck["mischen"] and mc_daten(t).get("mischen", True):
        z = _zufall(pid, "mc", v, t["id"])
        for _ in range(5):
            z.shuffle(reihe)
            if reihe != list(range(n)) or n < 2:
                break
    return reihe


def wahl_liste(t):
    """Was zur Wahl steht, in der Reihenfolge der Bearbeitung: Zuordnung -> Antworten rechts (jede einmal, dann die Ablenker);
    Lueckentext -> [(Wort, Gruppe)] wie im Moodle-Export (Woerter der Luecken, dann Ablenker)."""
    d = t["daten"]
    if t["typ"] == "zuordnung":
        aus = []
        for w in [x["antwort"] for x in d.get("paare", [])] + list(d.get("ablenker", [])):
            if w not in aus:
                aus.append(w)
        return aus
    if t["typ"] == "lueckentext":
        return [(w, g) for w, g, _ in fragen_moodle.luecken_nummern(t["text"], d)[1]]
    return []


def reihe(pid, t, druck, v):
    """Reihenfolge fuer Variante v: Multiple Choice -> Indizes der Antworten (ab Gruppe B gemischt); Zuordnung und Lueckentext ->
    wahl_liste, gemischt, wenn die Frage es vorsieht. Auf Papier auch in Gruppe A, sonst stuende die Loesung in der Reihenfolge da;
    ohne „Antworten mischen“ im Test haben alle Gruppen dieselbe Reihenfolge."""
    if t["typ"] == "multichoice" or (t["typ"] == "berechnet" and "auswahl" in t["daten"]):
        return _antworten(pid, t, druck, v)
    if t["typ"] == "anordnung":     # Elemente immer gemischt (wie in Moodle), nie in der richtigen Reihenfolge
        n = len(t["daten"].get("elemente", []))
        liste = list(range(n))
        z = _zufall(pid, "ordnung", v if druck["mischen"] else 0, t["id"])
        for _ in range(10):
            z.shuffle(liste)
            if liste != list(range(n)) or n < 2:
                break
        return liste
    if t["typ"] == "bildziel":       # Begriffsliste unter dem Bild: Indizes der Elemente
        liste = list(range(len(t["daten"].get("elemente", []))))
        if t["daten"].get("mischen", True) and len(liste) > 1:
            z = _zufall(pid, "wahl", v if druck["mischen"] else 0, t["id"])
            for _ in range(5):
                z.shuffle(liste)
                if liste != list(range(len(liste))):
                    break
        return liste
    if t["typ"] not in ("zuordnung", "lueckentext"):
        return None
    liste = wahl_liste(t)
    if t["daten"].get("mischen", True) and len(liste) > 1:
        z = _zufall(pid, "wahl", v if druck["mischen"] else 0, t["id"])
        vorher = list(liste)
        for _ in range(5):
            z.shuffle(liste)
            if liste != vorher:
                break
    return liste


def ziele_sortiert(d):
    """Zielfelder von oben nach unten (bei gleicher Hoehe von links): so zaehlen Loesungsblatt und Loesungsliste."""
    return sorted(d.get("ziele", []), key=lambda z: (round(z["y"], 2), z["x"]))


def element_name(e, nr=None):
    return e.get("text") or ("Bild %d" % nr if nr else "Bild")


def wahl_zeichen(i):
    """a) b) … z) aa) ab) … fuer die rechte Spalte einer Zuordnung."""
    return chr(97 + i) if i < 26 else chr(96 + i // 26) + chr(97 + i % 26)


ROEMISCH = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"]


def _mc_zeichen(art, i):
    if art == "abc":
        return "%s." % chr(97 + i)
    if art == "ABCD":
        return "%s." % chr(65 + i)
    if art == "123":
        return "%d." % (i + 1)
    if art == "iii":
        return ROEMISCH[i] + "." if i < len(ROEMISCH) else "%d." % (i + 1)
    if art == "IIII":
        return ROEMISCH[i].upper() + "." if i < len(ROEMISCH) else "%d." % (i + 1)
    return ""


def loesung(a, t, env, fehler, baeume, texte, reihe=None):
    """Loesung einer Teilaufgabe: {kurz (Text fuer die Liste), zeilen [Text], html (Bewertungshinweis), hinweis}."""
    d = t["daten"]
    aus = {"kurz": "", "zeilen": [], "html": "", "hinweis": ""}
    if t["typ"] == "multichoice":
        reihe = reihe if reihe is not None else list(range(len(d.get("antworten", []))))
        richtige = []
        for pos, i in enumerate(reihe):
            ant = d["antworten"][i]
            if ant.get("anteil", 0) > 0:
                zeichen = _mc_zeichen(d.get("nummerierung", "abc"), pos) or "•"
                richtige.append(zeichen.rstrip("."))
                aus["zeilen"].append("%s %s%s" % (zeichen, fragen.nur_text(_einsetzen(ant["text"], texte)),
                                                  "" if ant["anteil"] >= 100 else " (%s %%)" % _fmt(ant["anteil"])))
        aus["kurz"] = ", ".join(richtige)
    elif t["typ"] == "numerisch":
        einheit = d["einheiten"][0]["name"] if d.get("einheiten") else ""
        for ant in d.get("antworten", []):
            if ant.get("anteil", 0) <= 0:
                continue
            tol = ("± %s %%" % _fmt(ant["toleranz"])) if ant.get("toleranzart") == "relativ" else "± %s" % formel.zahl_text(ant["toleranz"])
            wert = formel.zahl_text(ant["wert"])
            aus["zeilen"].append("%s %s (%s)%s" % (wert, einheit, tol, "" if ant["anteil"] >= 100 else ", %s %%" % _fmt(ant["anteil"])))
            if not aus["kurz"]:
                aus["kurz"] = ("%s %s" % (wert, einheit)).strip()
    elif t["typ"] == "freitext":
        aus["html"] = d.get("bewertungshinweis", "")
        aus["kurz"] = "–"
    elif t["typ"] == "berechnet" and "zeilen" in d:
        for z in d["zeilen"]:
            name = z["name"]
            if name in fehler:
                aus["zeilen"].append("%s: %s" % (name, fehler[name]))
                continue
            b = baeume.get(name)
            if b is None or name not in env:
                continue
            roh = formel.text(b)
            ein = formel.eingesetzt(b, env)
            teile = [name, roh] + ([ein] if ein != roh else [])
            aus["zeilen"].append(" = ".join(teile) + " = " + formel.zahl_text(env[name]) + (" " + z["einheit"] if z.get("einheit") else ""))
        letzte = d["zeilen"][-1]
        if letzte["name"] in env:
            gerundet = formel.zahl_text(env[letzte["name"]], d.get("stellen", 4), d.get("stellenart", "signifikant"))
            aus["kurz"] = ("%s %s" % (gerundet, letzte.get("einheit", ""))).strip()
            tol = "± %s %%" % _fmt(d.get("toleranz", 0)) if d.get("toleranzart") == "relativ" else "± %s" % formel.zahl_text(d.get("toleranz", 0))
            aus["hinweis"] = "Ergebnis gerundet: %s (%s)" % (aus["kurz"], tol)
        if d.get("ersatz"):
            werte = {k: v for k, v in env.items() if k not in baeume}
            winkel = formel.BOGEN if a["rechnung"].get("winkel") == formel.BOGEN else formel.GRAD
            env2, fehler2, fest = formel.ersatz_kette(list(baeume.items()), werte, d["ersatz"], winkel)
            if all(e["name"] in fest for e in d["ersatz"]) and letzte["name"] in env2:
                mit = ", ".join("%s = %s%s" % (e["name"], formel.zahl_text(fest[e["name"]][0]), " " + e["einheit"] if e["einheit"] else "")
                                for e in d["ersatz"])
                gerundet = formel.zahl_text(env2[letzte["name"]], d.get("stellen", 4), d.get("stellenart", "signifikant"))
                aus["zeilen"].append("Mit Ersatzwert %s: %s = %s %s" % (mit, letzte["name"], gerundet, letzte.get("einheit", "")))
                aus["hinweis"] += "; mit Ersatzwert %s %s ebenfalls richtig" % (gerundet, letzte.get("einheit", ""))
        if d.get("auswahl"):
            werte = auswahl_texte(a, t, env)
            au = d["auswahl"]
            reihe = reihe if reihe is not None else list(range(len(werte)))
            richtige = ["%s %s" % (_mc_zeichen(au.get("nummerierung", "abc"), pos) or "•", werte[i])
                        for pos, i in enumerate(reihe) if au["antworten"][i]["anteil"] > 0]
            aus["kurz"] = ", ".join(richtige)
            aus["hinweis"] = "Richtig: " + ", ".join(richtige)
    elif t["typ"] == "berechnet":
        for ant in d.get("antworten", []):
            if ant.get("anteil", 0) <= 0:
                continue
            try:
                text, winkel = formel.aus_moodle(ant["formel"])
                b = formel.lesen(text)
                x = formel.auswerten(b, env, winkel)
                einheit = d["einheiten"][0]["name"] if d.get("einheiten") else ""
                art = "signifikant" if ant.get("format", 2) == 2 else "nachkomma"
                aus["zeilen"].append("%s = %s = %s %s" % (text, formel.eingesetzt(b, env), formel.zahl_text(x), einheit))
                if not aus["kurz"]:
                    aus["kurz"] = ("%s %s" % (formel.zahl_text(x, ant.get("stellen", 4), art), einheit)).strip()
            except (formel.FormelFehler, KeyError, TypeError, ValueError):
                aus["zeilen"].append("Formel (Moodle): %s" % ant.get("formel", ""))
    elif t["typ"] == "wahrfalsch":
        aus["kurz"] = "wahr" if d.get("richtig", True) else "falsch"
        aus["zeilen"].append("Die Aussage ist %s." % aus["kurz"])
    elif t["typ"] == "zuordnung":
        rechts = reihe if reihe is not None else wahl_liste(t)
        kurz = []
        for i, x in enumerate(d.get("paare", []), 1):
            z = wahl_zeichen(rechts.index(x["antwort"])) if x["antwort"] in rechts else "?"
            kurz.append("%d%s" % (i, z))
            frage = fragen.nur_text(_einsetzen(x["frage"], texte)) or "(Bild)"
            aus["zeilen"].append("%d. %s → %s) %s" % (i, frage if len(frage) <= 60 else frage[:58] + " …", z, x["antwort"]))
        aus["kurz"] = " ".join(kurz)
    elif t["typ"] == "bildziel":
        elemente = d.get("elemente", [])
        liste = reihe if reihe is not None else list(range(len(elemente)))
        kurz, kaesten = [], []
        for nr, z in enumerate(ziele_sortiert(d), 1):
            zeichen = wahl_zeichen(liste.index(z["element"])) if z["element"] in liste else "?"
            name = element_name(elemente[z["element"]], z["element"] + 1)
            kurz.append("%d%s" % (nr, zeichen))
            aus["zeilen"].append("%d. %s) %s" % (nr, zeichen, name))
            kaesten.append((z["x"], z["y"], zeichen, name))
        aus["kurz"] = " ".join(kurz)
        aus["hinweis"] = "Kästchen von oben nach unten gezählt"
        aus["bild"] = (d.get("bild"), kaesten)
    elif t["typ"] == "anordnung":
        elemente = d.get("elemente", [])
        reihe = reihe if reihe is not None else list(range(len(elemente)))
        for i, x in enumerate(elemente, 1):
            aus["zeilen"].append("%d. %s" % (i, fragen.nur_text(_einsetzen(x, texte)) or "(Bild)"))
        aus["kurz"] = " ".join(str(i + 1) for i in reihe)
        aus["hinweis"] = "Nummern auf dem Blatt von oben nach unten: " + " · ".join(str(i + 1) for i in reihe)
    elif t["typ"] == "lueckentext":
        woerter = fragen.luecken_woerter(t["text"])
        ziehen = d.get("darstellung") == "ziehen"
        nummer = iter(range(1, len(woerter) + 1))
        aus["html"] = fragen.LUECKE.sub(lambda m: "<b><u>%s%s</u></b>" % ("(%d) " % next(nummer) if ziehen else "",
                                                                         html.escape(fragen._kurztext(m.group(1), 200), quote=False)), t["text"])
        aus["kurz"] = ", ".join(woerter)
    else:
        aus["hinweis"] = "Moodle-Fragetyp „%s“: Lösung siehe Moodle." % d.get("moodle_typ", "?")
    return aus


def blaetter(con, konto, pid, art, variante=None):
    """Was gedruckt wird: Liste von Blaettern {v, buchstabe, name, offset}."""
    p, t, druck, aufgaben, eintraege, kd = _laden(con, konto, pid)
    anzahl = druck["varianten"]
    if art == "personen" or art == "liste":
        leute = [s for s in pruefungen.schueler(con, konto["id"], p["klasse_id"]) if s["aktiv"]]
        if not leute:
            raise TestFehler("Für diese Klasse gibt es keine aktiven Schüler.")
        return [{"v": i % anzahl, "buchstabe": chr(65 + i % anzahl) if anzahl > 1 else "", "name": s["name"], "offset": i}
                for i, s in enumerate(leute)], (p, t, druck, aufgaben, eintraege, kd)
    vs = range(anzahl)
    if variante:
        v = ord(str(variante).upper()[:1]) - 65
        if not 0 <= v < anzahl:
            raise TestFehler("Diese Variante gibt es nicht.")
        vs = [v]
    return [{"v": v, "buchstabe": chr(65 + v) if anzahl > 1 else "", "name": "", "offset": v} for v in vs], \
        (p, t, druck, aufgaben, eintraege, kd)


def papier_pdf(con, konto, pid, art="test", variante=None):
    """art: test | loesung | personen | liste. Rueckgabe (PDF-Bytes, Dateiname)."""
    if art not in ("test", "loesung", "personen", "liste"):
        raise TestFehler("Unbekannte Ausgabe.")
    from . import pruefungstest_pdf
    liste, daten = blaetter(con, konto, pid, art, variante)
    p, t, druck, aufgaben, eintraege, kd = daten
    inhalt = pruefungstest_pdf.erzeugen(con, art, liste, p, t, druck, aufgaben, eintraege, kd)
    stamm = re.sub(r"[^\w.-]+", "_", "%s_%s" % (kd["klasse"], p["titel"])).strip("_")
    zusatz = {"test": "", "loesung": "_Loesung", "personen": "_je_Person", "liste": "_Loesungsliste"}[art]
    if variante and art in ("test", "loesung"):
        zusatz += "_" + str(variante).upper()[:1]
    return inhalt, "%s%s.pdf" % (stamm, zusatz)


def schrift_da():
    return os.path.exists("/usr/share/fonts/truetype/crosextra/Carlito-Regular.ttf") or \
        os.path.exists("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
