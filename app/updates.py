"""Update ueber den Lehrerbereich (nur Admins) und Sicherung als ZIP, Bauweise wie im TrackingDRS.

Der Webdienst darf nichts installieren (eigener Benutzer, ProtectSystem=strict). Er legt nur eine leere Anfrage-Datei in
<daten>/update/ ab: "pruefen" oder "ausfuehren". systemd-.path-Units sehen die Datei und starten als root
lehrerkalender-selbstupdate (deploy/selbstupdate.sh). Das holt den neuesten Stand von GitHub, legt vor einem Update eine
Sicherung in <daten>/sicherungen/ an und schreibt die Ergebnisse nach /var/lib/lehrerkalender-update:
  stand.json     letzte Pruefung: installiert, verfuegbar, Aenderungen (taeglich und auf Knopfdruck)
  lauf.json      letztes Update: beginn, ende, ergebnis (ok | fehler)
  protokoll.txt  Ausgabe des letzten Updates
"""
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile

from . import VERSION, db

STAND_DIR = os.environ.get("LEHRERKALENDER_UPDATE_DIR", "/var/lib/lehrerkalender-update")
EINHEIT = os.environ.get("LEHRERKALENDER_UPDATE_EINHEIT", "/etc/systemd/system/lehrerkalender-update-ausfuehren.path")
ARTEN = ("pruefen", "ausfuehren")
# Abgelegte Sicherungen: vor-<art>-JJJJ-MM-TT_HH-MM-SS.zip, art wie bei sicherung_ablegen
SICHERUNG = re.compile(r"vor-(?:update|wiederherstellung|konto-loeschen)-([0-9_-]+)\.zip")


class UpdateFehler(Exception):
    pass


def _json(name):
    try:
        with open(os.path.join(STAND_DIR, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _protokoll():
    try:
        with open(os.path.join(STAND_DIR, "protokoll.txt"), encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-200:])
    except OSError:
        return ""


def _zeitpunkt(name):
    """Zeitstempel aus dem Dateinamen (JJJJ-MM-TT_HH-MM-SS), unabhaengig von der Art davor."""
    return SICHERUNG.fullmatch(name).group(1)


def sicherungen(daten_dir):
    """Abgelegte Sicherungen aller Arten, neueste zuerst (nach Zeitstempel, nicht nach Art)."""
    ordner = os.path.join(daten_dir, "sicherungen")
    try:
        namen = [n for n in os.listdir(ordner) if SICHERUNG.fullmatch(n)]
    except OSError:
        return []
    namen.sort(key=lambda n: (_zeitpunkt(n), n), reverse=True)
    return [{"name": n, "groesse": os.path.getsize(os.path.join(ordner, n))} for n in namen]


def eingerichtet():
    return os.path.exists(EINHEIT)


def kurz():
    """Fuer /api/ich (Admins): gibt es eine neuere Version?"""
    s = _json("stand.json") or {}
    if not eingerichtet() or not s.get("neu") or (s.get("installiert") or {}).get("version") != VERSION:
        return None
    return {"neu": s["neu"], "version": (s.get("verfuegbar") or {}).get("version")}


def stand(daten_dir):
    anfrage = os.path.join(daten_dir, "update")
    lauf = _json("lauf.json")
    return {
        "eingerichtet": eingerichtet(),
        "version": VERSION,
        "pruefung": _json("stand.json"),
        "lauf": lauf,
        "laeuft": bool(lauf and lauf.get("beginn") and not lauf.get("ende")),
        "wartet": {a: os.path.exists(os.path.join(anfrage, a)) for a in ARTEN},
        "protokoll": _protokoll(),
        "sicherungen": sicherungen(daten_dir),
    }


def anfordern(daten_dir, art):
    if art not in ARTEN:
        raise UpdateFehler("Unbekannte Aktion.")
    if not eingerichtet():
        raise UpdateFehler("Das Update über die Seite geht nur im Container.")
    s = stand(daten_dir)
    if s["laeuft"] or s["wartet"]["ausfuehren"]:
        raise UpdateFehler("Es läuft schon ein Update.")
    ordner = os.path.join(daten_dir, "update")
    os.makedirs(ordner, exist_ok=True)
    with open(os.path.join(ordner, art), "w", encoding="utf-8") as f:
        f.write(db.jetzt())


def sicherung_pfad(daten_dir, name):
    if not SICHERUNG.fullmatch(name or ""):
        raise UpdateFehler("Diese Sicherung gibt es nicht.")
    pfad = os.path.join(daten_dir, "sicherungen", name)
    if not os.path.isfile(pfad):
        raise UpdateFehler("Diese Sicherung gibt es nicht.")
    return pfad


def sicherung(con):
    """ZIP mit der Datenbank (konsistente Kopie per SQLite-Backup), ohne TLS-Schluessel.
    Rueckgabe: Pfad einer temporaeren Datei (der Aufrufer loescht sie)."""
    fd, zip_pfad = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    db_kopie = zip_pfad + ".sqlite"
    ziel = sqlite3.connect(db_kopie)
    try:
        con.backup(ziel)
    finally:
        ziel.close()
    try:
        with zipfile.ZipFile(zip_pfad, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(db_kopie, db.DATEINAME)
            z.writestr("LIESMICH.txt", (
                "Lehrerkalender-MT-Sicherung vom %s (Version %s)\n\nWiederherstellen (im Container als root):\n"
                "  systemctl stop lehrerkalender\n"
                "  %s aus dem ZIP nach /var/lib/lehrerkalender kopieren\n"
                "  chown lehrerkalender:lehrerkalender /var/lib/lehrerkalender/%s\n"
                "  systemctl start lehrerkalender\n" % (db.jetzt(), VERSION, db.DATEINAME, db.DATEINAME)).encode("utf-8"))
    finally:
        os.remove(db_kopie)
    return zip_pfad


def sicherung_ablegen(con, daten_dir, behalten=5, art="update"):
    """Sicherung vor einem Update, dem Einspielen einer Sicherung oder dem Loeschen eines Kontos
    (art="update" | "wiederherstellung" | "konto-loeschen"; Konsole: lehrerkalender sicherung).
    Ueber alle Arten zusammen bleiben die neuesten `behalten`, aeltere werden geloescht."""
    ordner = os.path.join(daten_dir, "sicherungen")
    os.makedirs(ordner, mode=0o750, exist_ok=True)
    ziel = os.path.join(ordner, "vor-%s-%s.zip" % (art, db.jetzt()[:19].replace("T", "_").replace(":", "-")))
    shutil.move(sicherung(con), ziel)
    os.chmod(ziel, 0o640)
    for alt in sicherungen(daten_dir)[behalten:]:
        os.remove(os.path.join(ordner, alt["name"]))
    return ziel
