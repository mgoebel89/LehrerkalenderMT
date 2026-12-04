"""Gemeinsame Schuelerliste je Klasse (0.24.0).

Eine Liste je Klasse fuer alle Lehrkraefte der Klasse: Name, E-Mail und "in der Klasse" (aktiv) sind gemeinsam; jede
Lehrkraft der Klasse darf Schueler anlegen, aendern, einlesen und auf "nicht mehr in der Klasse" stellen. Privat
bleiben die Gruppeneinteilung (schueler_gruppe, je Lehrkraft) sowie Pruefungen und Noten.

Zugriff auf die Liste einer Klasse hat
  - der Admin (alle Klassen),
  - wer die Klasse in einer eigenen Stundenplan-Version hat (auch einer vergangenen),
  - wer in der Klasse eigene Pruefungen hat oder dort Schueler angelegt hat (z. B. aus der Zeit der privaten Listen).

Grundregel wie bisher: ein Import legt nur neue Schueler an und aendert nie Namen.
"""
import csv
import datetime
import io
import re
import unicodedata

from . import db


class SchuelerFehler(Exception):
    """Fehler mit einer Meldung, die direkt in der Oberflaeche erscheinen darf."""


def normalisiert(text):
    """Namen robust vergleichen: Umlaute ausschreiben, Akzente weg, nur Buchstaben, klein."""
    t = (text or "").lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss").replace("ı", "i").replace("ł", "l")
    t = unicodedata.normalize("NFKD", t)
    return re.sub(r"[^a-z]", "", "".join(c for c in t if not unicodedata.combining(c)))


def _namensschluessel(z):
    return normalisiert(z["nachname"]) + "|" + normalisiert(z["vorname"])


def _id(wert):
    if wert in (None, "", 0, "0"):
        return None
    try:
        return int(wert)
    except (TypeError, ValueError):
        raise SchuelerFehler("Ungültige Auswahl.")


def _text(wert, feld, max_len, pflicht=True):
    wert = wert.strip() if isinstance(wert, str) else ""
    if pflicht and not wert:
        raise SchuelerFehler("Bitte %s angeben." % feld)
    if len(wert) > max_len:
        raise SchuelerFehler("%s darf höchstens %d Zeichen haben." % (feld[0].upper() + feld[1:], max_len))
    return wert


def _name(z):
    return z["nachname"] + (", " + z["vorname"] if z["vorname"] else "")


# --- Zugriff ---

def _ist_admin(con, lid):
    z = con.execute("SELECT rolle FROM lehrkraft WHERE id = ?", (lid,)).fetchone()
    return bool(z) and z["rolle"] == "admin"


def klassen_der_lehrkraft(con, lid):
    """Ids der Klassen, deren Liste die Lehrkraft nutzen darf (ohne die Admin-Regel)."""
    return {z[0] for z in con.execute(
        "SELECT e.klasse_id FROM stundenplan_eintrag e JOIN stundenplan_version v ON v.id = e.version_id WHERE v.lehrkraft_id = ? "
        "UNION SELECT klasse_id FROM pruefung WHERE lehrkraft_id = ? "
        "UNION SELECT klasse_id FROM schueler WHERE erstellt_von = ?", (lid, lid, lid)) if z[0] is not None}


def darf_klasse(con, lid, kid):
    return _ist_admin(con, lid) or kid in klassen_der_lehrkraft(con, lid)


def klasse_pruefen(con, lid, kid):
    if kid is None or con.execute("SELECT 1 FROM klasse WHERE id = ?", (kid,)).fetchone() is None:
        raise SchuelerFehler("Bitte eine Klasse wählen.")
    if not darf_klasse(con, lid, kid):
        raise SchuelerFehler("Die Schülerliste dieser Klasse sehen nur die Lehrkräfte, die in der Klasse unterrichten.")
    return kid


def klassen(con, lid):
    """Klassen, deren Liste die Lehrkraft nutzen darf: [{id, name, aktiv, meine, schueler}]; meine = laut eigenem
    Stundenplan. Der Admin bekommt alle Klassen."""
    admin = _ist_admin(con, lid)
    erlaubt = klassen_der_lehrkraft(con, lid)
    stundenplan = {z[0] for z in con.execute("SELECT e.klasse_id FROM stundenplan_eintrag e JOIN stundenplan_version v "
                                             "ON v.id = e.version_id WHERE v.lehrkraft_id = ?", (lid,))}
    anzahl = {z[0]: z[1] for z in con.execute("SELECT klasse_id, COUNT(*) FROM schueler WHERE aktiv = 1 GROUP BY klasse_id")}
    liste = [{"id": k["id"], "name": k["name"], "aktiv": bool(k["aktiv"]), "meine": k["id"] in stundenplan,
              "schueler": anzahl.get(k["id"], 0)}
             for k in con.execute("SELECT id, name, aktiv FROM klasse ORDER BY name") if admin or k["id"] in erlaubt]
    return [k for k in liste if k["aktiv"] or k["meine"] or k["schueler"] or not admin]


# --- Lesen ---

def entlassungen_nachziehen(con, heute=None):
    """Ausgeschulte Schueler sind ab dem Tag nach dem letzten Unterrichtstag nicht mehr in der Klasse."""
    con.execute("UPDATE schueler SET aktiv = 0 WHERE aktiv = 1 AND entlassen_zum IS NOT NULL AND entlassen_zum < ?",
                ((heute or db.heute()).isoformat(),))


def liste(con, lid, kid, nur_aktive=False):
    """Alle Schueler der Klasse mit der Gruppe DIESER Lehrkraft (gruppe_id, gruppe)."""
    klasse_pruefen(con, lid, kid)
    entlassungen_nachziehen(con)
    zeilen = con.execute(
        "SELECT s.id, s.nachname, s.vorname, s.email, s.aktiv, s.foto_geaendert, s.foto IS NOT NULL AS hat_foto, s.entlassen_zum, "
        "sg.gruppe_id, g.name AS gruppe, l.name AS angelegt_von FROM schueler s "
        "LEFT JOIN schueler_gruppe sg ON sg.schueler_id = s.id AND sg.lehrkraft_id = ? "
        "LEFT JOIN gruppe g ON g.id = sg.gruppe_id LEFT JOIN lehrkraft l ON l.id = s.erstellt_von "
        "WHERE s.klasse_id = ?" + (" AND s.aktiv = 1" if nur_aktive else ""), (lid, kid)).fetchall()
    ergebnis = [{"id": z["id"], "nachname": z["nachname"], "vorname": z["vorname"], "email": z["email"], "gruppe_id": z["gruppe_id"],
                 "gruppe": z["gruppe"], "aktiv": bool(z["aktiv"]), "name": _name(z), "angelegt_von": z["angelegt_von"] or "",
                 "foto": z["foto_geaendert"] if z["hat_foto"] else None, "entlassen_zum": z["entlassen_zum"]}
                for z in zeilen]
    ergebnis.sort(key=lambda s: (not s["aktiv"], normalisiert(s["nachname"]), normalisiert(s["vorname"])))
    return ergebnis


def zeile(con, lid, sid):
    """Rohzeile eines Schuelers, wenn die Lehrkraft die Liste seiner Klasse nutzen darf."""
    z = con.execute("SELECT * FROM schueler WHERE id = ?", (sid,)).fetchone()
    if z is None or not darf_klasse(con, lid, z["klasse_id"]):
        raise SchuelerFehler("Diesen Schüler gibt es nicht.")
    return z


# --- Aendern ---

def _gruppe_setzen(con, lid, sid, kid, gid):
    if gid is not None and con.execute("SELECT 1 FROM gruppe WHERE id = ? AND lehrkraft_id = ? AND klasse_id = ?",
                                       (gid, lid, kid)).fetchone() is None:
        raise SchuelerFehler("Diese Gruppe gehört nicht zur Klasse.")
    con.execute("DELETE FROM schueler_gruppe WHERE lehrkraft_id = ? AND schueler_id = ?", (lid, sid))
    if gid is not None:
        con.execute("INSERT INTO schueler_gruppe (lehrkraft_id, schueler_id, gruppe_id) VALUES (?, ?, ?)", (lid, sid, gid))


def speichern(con, lid, daten, sid=None):
    """Schueler anlegen bzw. aendern. Die Gruppe (gruppe_id) gilt nur fuer die eigene Einteilung dieser Lehrkraft."""
    if sid is None:
        kid = klasse_pruefen(con, lid, _id(daten.get("klasse_id")))
    else:
        kid = zeile(con, lid, sid)["klasse_id"]
    nachname = _text(daten.get("nachname"), "den Nachnamen", 80)
    vorname = _text(daten.get("vorname"), "den Vornamen", 80, pflicht=False)
    email = _text(daten.get("email"), "die E-Mail", 120, pflicht=False)
    aktiv = 0 if daten.get("aktiv") is False else 1
    if sid is None:
        sid = con.execute("INSERT INTO schueler (klasse_id, nachname, vorname, email, aktiv, erstellt, erstellt_von) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?)", (kid, nachname, vorname, email, aktiv, db.jetzt(), lid)).lastrowid
    else:
        vorher = zeile(con, lid, sid)
        con.execute("UPDATE schueler SET nachname = ?, vorname = ?, email = ?, aktiv = ? WHERE id = ?",
                    (nachname, vorname, email, aktiv, sid))
        if aktiv and not vorher["aktiv"]:   # wieder in der Klasse: eine Ausschulung gilt nicht mehr
            con.execute("UPDATE schueler SET entlassen_zum = NULL, entlassen_von = NULL WHERE id = ?", (sid,))
    if "gruppe_id" in daten:
        _gruppe_setzen(con, lid, sid, kid, _id(daten.get("gruppe_id")))
    return sid


def loeschen(con, lid, sid):
    z = zeile(con, lid, sid)
    if con.execute("SELECT 1 FROM bewertung WHERE schueler_id = ? AND (werte != '{}' OR fehlt = 1 OR notiz != '')", (sid,)).fetchone():
        raise SchuelerFehler("Für diesen Schüler gibt es Bewertungen (auch von Kolleginnen und Kollegen). "
                             "Bitte stattdessen auf „nicht mehr in der Klasse“ stellen.")
    if con.execute("SELECT 1 FROM beobachtung WHERE schueler_id = ? LIMIT 1", (sid,)).fetchone():
        raise SchuelerFehler("Zu diesem Schüler gibt es Beobachtungen (vielleicht auch von Kolleginnen und Kollegen). "
                             "Bitte stattdessen auf „nicht mehr in der Klasse“ stellen.")
    con.execute("DELETE FROM schueler WHERE id = ?", (sid,))
    return z


# Spalten der Schuelerliste in einer CSV: je Feld die moeglichen Ueberschriften in Vorrang-Reihenfolge (klein, nur
# Buchstaben). Moodle: Vorname, Nachname, E-Mail-Adresse. WebUntis (Stammdaten > Schueler, Export, Tabulator):
# name (= Kurzname!), longName (Nachname), foreName (Vorname), klasse.name, exitDate, address.email ... Uebernommen werden
# nur Name, Vorname und E-Mail; Geburtsdatum, Adresse, Attest, Nachteilsausgleich usw. bleiben bewusst draussen.
SPALTEN = {
    "nachname": ("nachname", "longname", "langname", "familienname", "lastname", "surname", "name"),
    "vorname": ("vorname", "forename", "rufname", "firstname"),
    "email": ("emailadresse", "email", "addressemail", "emailaddress", "mail"),
    "klasse": ("klassename", "klasse", "class"),
    "austritt": ("exitdate", "austrittsdatum", "austritt"),
}


def _csv_datum(text):
    """20250731, 2025-07-31 oder 31.07.2025 -> date; sonst None."""
    t = (text or "").strip()
    for muster, form in ((r"\d{8}", "%Y%m%d"), (r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d"), (r"\d{1,2}\.\d{1,2}\.\d{4}", "%d.%m.%Y")):
        if re.fullmatch(muster, t):
            try:
                return datetime.datetime.strptime(t, form).date()
            except ValueError:
                return None
    return None


def _klassenschluessel(name):
    """Klassenname zum Vergleichen: klein, ohne Leerzeichen und Sonderzeichen ("BSMT 26 a" -> "bsmt26a")."""
    return re.sub(r"[^0-9a-zäöüß]", "", (name or "").lower())


def _vorschlag_klasse(klassenname, in_der_datei):
    """Welche Klasse der Datei ist vermutlich gemeint, wenn keine genau gleich heisst? Eine, die auf den Namen im Kalender
    endet bzw. umgekehrt (Vorsilben wie "BS" laesst man oft weg: "BSMT 26 a" zu "MT26a"); sonst None."""
    ziel = _klassenschluessel(klassenname)
    endet = sorted(k for k in in_der_datei if k and min(len(_klassenschluessel(k)), len(ziel)) >= 3
                   and (_klassenschluessel(k).endswith(ziel) or ziel.endswith(_klassenschluessel(k))))
    return endet[0] if len({_klassenschluessel(k) for k in endet}) == 1 else None


def klassen_in_csv(text):
    """Welche Klassen stehen in einer Schueler-CSV (WebUntis-Export)? {name: anzahl Schueler}; ohne Spalte Klasse {}.
    Fuer das eigenstaendige Abwesenheiten-Programm, das seine Klassen aus der Datei anlegt."""
    text = (text or "").lstrip("﻿")
    if not text.strip():
        raise SchuelerFehler("Die Datei ist leer.")
    erste = text.splitlines()[0]
    trenner = max((";", "\t", ","), key=lambda t: erste.count(t))
    leser = csv.reader(io.StringIO(text), delimiter=trenner)
    kopf = [re.sub(r"[^a-z]", "", (k or "").lower()) for k in next(leser, [])]
    spalte = {f: kopf.index(n) for f, namen in SPALTEN.items() for n in reversed(namen) if n in kopf}
    if "nachname" not in spalte:
        raise SchuelerFehler("In der Datei fehlt die Spalte „Nachname“ (WebUntis: Stammdaten → Schüler*innen → Berichte → CSV).")
    anzahl = {}
    if "klasse" not in spalte:
        return anzahl
    for z in leser:
        name = z[spalte["klasse"]].strip() if spalte["klasse"] < len(z) else ""
        if name and spalte["nachname"] < len(z) and z[spalte["nachname"]].strip():
            anzahl[name] = anzahl.get(name, 0) + 1
    return anzahl


def csv_einlesen(con, lid, kid, text, heute=None, klasse_in_datei=None):
    """Schuelerliste aus einer CSV (Moodle-Teilnehmerliste oder WebUntis-Export) in die gemeinsame Liste einlesen: neue
    Schueler anlegen, vorhandene (gleiche E-Mail oder gleicher Name) nur erkennen, nie umbenennen. Hat die Datei eine
    Spalte Klasse (WebUntis), zaehlen nur Zeilen der gewaehlten Klasse. Austritt (exitDate): vorbei -> vorhandene Schueler
    sind nicht mehr in der Klasse, neue werden nicht angelegt; kuenftig -> letzter Tag wie bei einer Ausschulung.
    Heisst keine Klasse der Datei genau wie die gewaehlte, wird nichts eingelesen, sondern nachgefragt: Rueckgabe
    {frage: True, klasse, klassen: [in der Datei], vorschlag}; mit klasse_in_datei (bestaetigt) wird dann eingelesen.
    Rueckgabe sonst {neu, vorhanden, leer, andere_klasse, ausgetreten: [namen], austritt_geplant: [namen], uebersprungen}."""
    kid = klasse_pruefen(con, lid, kid)
    heute = heute or db.heute()
    text = (text or "").lstrip("\ufeff")
    if not text.strip():
        raise SchuelerFehler("Die Datei ist leer.")
    erste = text.splitlines()[0]
    trenner = max((";", "\t", ","), key=lambda t: erste.count(t))
    leser = csv.reader(io.StringIO(text), delimiter=trenner)
    kopf = [re.sub(r"[^a-z]", "", (k or "").lower()) for k in next(leser, [])]
    spalte = {}
    for feld, namen in SPALTEN.items():
        for n in namen:
            if n in kopf:
                spalte[feld] = kopf.index(n)
                break
    if "nachname" not in spalte:
        raise SchuelerFehler("In der Datei fehlt die Spalte „Nachname“ (Moodle: Teilnehmer/innen → Download als CSV; "
                             "WebUntis: Stammdaten → Schüler*innen → Berichte → CSV).")
    klassenname = con.execute("SELECT name FROM klasse WHERE id = ?", (kid,)).fetchone()["name"]
    vorhanden = liste(con, lid, kid)
    nach_mail = {s["email"].lower(): s for s in vorhanden if s["email"]}
    nach_name = {_namensschluessel(s): s for s in vorhanden}
    ergebnis = {"neu": [], "vorhanden": [], "leer": 0, "andere_klasse": 0, "ausgetreten": [], "austritt_geplant": [], "uebersprungen": 0}
    zeilen = list(leser)
    gemeint = None
    if "klasse" in spalte:
        in_der_datei = {z[spalte["klasse"]].strip() for z in zeilen if spalte["klasse"] < len(z) and z[spalte["klasse"]].strip()}
        schluessel = {_klassenschluessel(k) for k in in_der_datei}
        if klasse_in_datei:                       # nach Rueckfrage bestaetigt
            if _klassenschluessel(klasse_in_datei) not in schluessel:
                raise SchuelerFehler("Die Klasse %s steht nicht in der Datei." % klasse_in_datei)
            gemeint = {_klassenschluessel(klasse_in_datei)}
        elif _klassenschluessel(klassenname) in schluessel:
            gemeint = {_klassenschluessel(klassenname)}
        elif in_der_datei:                        # anderer Name: erst nachfragen, nichts einlesen
            return {"frage": True, "klasse": klassenname, "klassen": sorted(in_der_datei),
                    "vorschlag": _vorschlag_klasse(klassenname, in_der_datei)}
    for z in zeilen:
        wert = lambda f: z[spalte[f]].strip() if f in spalte and spalte[f] < len(z) else ""   # noqa: E731
        nachname, vorname, email = wert("nachname"), wert("vorname"), wert("email")
        if not nachname:
            ergebnis["leer"] += 1
            continue
        if "klasse" in spalte and wert("klasse") and _klassenschluessel(wert("klasse")) not in (gemeint or ()):
            ergebnis["andere_klasse"] += 1
            continue
        austritt = _csv_datum(wert("austritt"))
        treffer = nach_mail.get(email.lower()) if email else None
        treffer = treffer or nach_name.get(normalisiert(nachname) + "|" + normalisiert(vorname))
        if austritt and austritt < heute:
            # ausgetreten: nicht neu anlegen; wer schon in der Liste ist, ist ab jetzt nicht mehr in der Klasse
            if treffer and treffer.get("aktiv", True):
                con.execute("UPDATE schueler SET aktiv = 0, entlassen_zum = COALESCE(entlassen_zum, ?) WHERE id = ?",
                            (austritt.isoformat(), treffer["id"]))
                treffer["aktiv"] = False
                ergebnis["ausgetreten"].append(treffer["name"])
            else:
                ergebnis["uebersprungen"] += 1
            continue
        if treffer:
            if austritt and treffer.get("aktiv", True) and not treffer.get("entlassen_zum"):
                # Austritt steht schon fest: letzter Tag wie bei einer Ausschulung, danach automatisch nicht mehr in der Klasse
                con.execute("UPDATE schueler SET entlassen_zum = ? WHERE id = ?", (austritt.isoformat(), treffer["id"]))
                treffer["entlassen_zum"] = austritt.isoformat()
                ergebnis["austritt_geplant"].append(treffer["name"])
            if email and not treffer["email"]:   # nur fehlende E-Mail ergaenzen, Namen bleiben
                con.execute("UPDATE schueler SET email = ? WHERE id = ?", (email[:120], treffer["id"]))
                treffer["email"] = email[:120]
            ergebnis["vorhanden"].append(treffer["name"])
            continue
        neu = speichern(con, lid, {"klasse_id": kid, "nachname": nachname, "vorname": vorname, "email": email})
        if austritt:
            con.execute("UPDATE schueler SET entlassen_zum = ? WHERE id = ?", (austritt.isoformat(), neu))
            ergebnis["austritt_geplant"].append(nachname + (", " + vorname if vorname else ""))
        s = {"id": neu, "nachname": nachname, "vorname": vorname, "email": email, "name": nachname + (", " + vorname if vorname else "")}
        nach_name[normalisiert(nachname) + "|" + normalisiert(vorname)] = s
        if email:
            nach_mail[email.lower()] = s
        ergebnis["neu"].append(s["name"])
    return ergebnis


moodle_csv = csv_einlesen    # frueherer Name (Moodle-Teilnehmerliste)


# --- Doppelungen und Zusammenfuehren ---

def doppelungen(con, lid, kid):
    """Moegliche Doppelungen in der Klasse: gleicher Name oder gleiche E-Mail, nicht als "verschieden" bestaetigt.
    [{a: schueler, b: schueler}]"""
    alle = liste(con, lid, kid)
    verschieden = {(z[0], z[1]) for z in con.execute("SELECT a, b FROM schueler_verschieden")}
    paare = []
    for i, x in enumerate(alle):
        for y in alle[i + 1:]:
            gleich = _namensschluessel(x) == _namensschluessel(y) or (x["email"] and x["email"].lower() == (y["email"] or "").lower())
            a, b = sorted((x["id"], y["id"]))
            if gleich and (a, b) not in verschieden:
                paare.append({"a": x if x["id"] == a else y, "b": y if x["id"] == a else x})
    return paare


def verschieden_markieren(con, lid, a, b):
    za, zb = zeile(con, lid, a), zeile(con, lid, b)
    if za["klasse_id"] != zb["klasse_id"] or a == b:
        raise SchuelerFehler("Ungültige Auswahl.")
    a, b = sorted((a, b))
    con.execute("INSERT OR IGNORE INTO schueler_verschieden (a, b) VALUES (?, ?)", (a, b))


def _tabellen_mit_schueler(con):
    """Alle Tabellen mit einer Spalte schueler_id (auch kuenftige, z. B. Beobachtungen)."""
    namen = [z[0] for z in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return [t for t in namen if any(s[1] == "schueler_id" for s in con.execute("PRAGMA table_info(%s)" % t))]


def _zusammen(con, ziel, quelle):
    """quelle in ziel aufgehen lassen: alle Verweise umhaengen, E-Mail ergaenzen, aktiv wenn einer aktiv war."""
    for tabelle, art in (("bewertung", "Bewertungen"), ("pruefung_team_mitglied", "Teams")):
        if con.execute("SELECT 1 FROM %s a JOIN %s b ON a.pruefung_id = b.pruefung_id WHERE a.schueler_id = ? AND b.schueler_id = ?"
                       % (tabelle, tabelle), (ziel, quelle)).fetchone():
            raise SchuelerFehler("Beide stehen in derselben Prüfung (%s) – zusammenführen geht dann nicht." % art)
    # eigene Gruppe: die des Ziels gilt, sonst die der Quelle
    con.execute("DELETE FROM schueler_gruppe WHERE schueler_id = ? AND lehrkraft_id IN "
                "(SELECT lehrkraft_id FROM schueler_gruppe WHERE schueler_id = ?)", (quelle, ziel))
    for tabelle in _tabellen_mit_schueler(con):
        con.execute("UPDATE %s SET schueler_id = ? WHERE schueler_id = ?" % tabelle, (ziel, quelle))
    z, q = (con.execute("SELECT * FROM schueler WHERE id = ?", (i,)).fetchone() for i in (ziel, quelle))
    con.execute("UPDATE schueler SET email = ?, aktiv = ? WHERE id = ?",
                (z["email"] or q["email"], 1 if (z["aktiv"] or q["aktiv"]) else 0, ziel))
    if "foto" in z.keys() and z["foto"] is None and q["foto"] is not None:   # Foto: das des Ziels, sonst das der Quelle
        con.execute("UPDATE schueler SET foto = ?, foto_geaendert = ? WHERE id = ?", (q["foto"], q["foto_geaendert"], ziel))
    con.execute("DELETE FROM schueler WHERE id = ?", (quelle,))


def zusammenfuehren(con, lid, ziel, quelle):
    """Zwei Eintraege derselben Klasse zu einem machen (Name und Angaben von ziel bleiben)."""
    z, q = zeile(con, lid, ziel), zeile(con, lid, quelle)
    if z["klasse_id"] != q["klasse_id"] or ziel == quelle:
        raise SchuelerFehler("Zusammenführen geht nur mit zwei Schülern derselben Klasse.")
    _zusammen(con, ziel, quelle)
    return z


def migration_zusammenfuehren(con):
    """Migration 24: die frueheren privaten Listen einer Klasse zusammenfuehren. Ein Paar gilt als derselbe Schueler bei
    gleicher E-Mail oder gleichem Namen, wenn sich keine zwei verschiedenen E-Mails widersprechen. Gruppen mit zwei
    Eintraegen derselben Lehrkraft bleiben getrennt (die zeigt die Liste dann als moegliche Doppelung)."""
    for (kid,) in con.execute("SELECT DISTINCT klasse_id FROM schueler").fetchall():
        zeilen = [dict(z) for z in con.execute("SELECT * FROM schueler WHERE klasse_id = ? ORDER BY id", (kid,))]
        gruppen = []                      # [[zeilen]]
        for z in zeilen:
            mail = z["email"].strip().lower()
            passend = [g for g in gruppen if any((mail and mail == y["email"].strip().lower()) or _namensschluessel(y) == _namensschluessel(z)
                                                 for y in g)]
            mails = {y["email"].strip().lower() for g in passend for y in g if y["email"].strip()} | ({mail} if mail else set())
            if len(passend) == 1 and len(mails) <= 1:
                passend[0].append(z)
            else:
                gruppen.append([z])
        for g in gruppen:
            lehrkraefte = [y["erstellt_von"] for y in g]
            if len(g) < 2 or len(set(lehrkraefte)) < len(lehrkraefte):
                continue
            ziel = g[0]["id"]
            for y in g[1:]:
                _zusammen(con, ziel, y["id"])
        db.protokoll(con, "system", "schuelerlisten_zusammengefuehrt", klasse_id=kid,
                     vorher=len(zeilen), nachher=con.execute("SELECT COUNT(*) FROM schueler WHERE klasse_id = ?", (kid,)).fetchone()[0])


def entlassungen_im_kollegium(con, lid, heute=None, tage=14):
    """Fuer die Startseite: Schueler meiner Klassen, die jemand anderes ausgeschult hat (letzter Tag ab vor tage Tagen)."""
    heute = heute or db.heute()
    meine = klassen_der_lehrkraft(con, lid)
    if not meine:
        return []
    ab = (heute - datetime.timedelta(days=tage)).isoformat()
    zeilen = con.execute("SELECT s.nachname, s.vorname, s.entlassen_zum, k.name AS klasse, k.id AS klasse_id, l.name AS von FROM schueler s "
                         "JOIN klasse k ON k.id = s.klasse_id LEFT JOIN lehrkraft l ON l.id = s.entlassen_von "
                         "WHERE s.entlassen_zum IS NOT NULL AND s.entlassen_zum >= ? AND COALESCE(s.entlassen_von, 0) != ? "
                         "ORDER BY s.entlassen_zum DESC", (ab, lid)).fetchall()
    return [{"name": _name(z), "klasse": z["klasse"], "zum": z["entlassen_zum"], "von": z["von"] or ""} for z in zeilen if z["klasse_id"] in meine]
