"""Abwesenheiten (WebUntis) als eigenstaendiges Programm (0.33.0, Anleitung: standalone/README.md).

Nur die Abwesenheitsliste des Lehrerkalenders, ohne Schulserver: Ein Doppelklick auf die Startdatei (Windows .exe,
macOS, Linux) startet einen kleinen Webserver nur fuer diesen Rechner (127.0.0.1) und oeffnet den Browser. Alle Daten
kommen aus WebUntis-Exporten:
  - Schuelerliste   (Stammdaten > Schueler > Export, CSV)  -> legt die Klassen und Schueler an
  - Unterrichtstage (Bericht "Unterricht der Klasse", PDF/CSV)
  - Abwesenheiten   (Bericht "Abwesenheiten", AbsenceList_....csv)
Ansicht, PDF-Bericht und Einlesen sind dieselben wie im Lehrerkalender (app/abwesenheiten.py, web/abwesenheiten.js).

Daten: eine SQLite-Datei im Benutzerordner (Windows %APPDATA%, macOS ~/Library/Application Support, Linux
~/.local/share), Ordner "Abwesenheiten-WebUntis". Liegt neben der Startdatei ein Ordner "Abwesenheiten-Daten", wird
dieser benutzt (z. B. auf einem verschluesselten USB-Stick). ABWESENHEITEN_DATEN setzt den Ordner ausdruecklich.

Schutz: nur 127.0.0.1; Zugang nur mit dem Zugangsschluessel aus dem Datenordner (die Startdatei oeffnet den Browser mit
?zugang=..., danach ein Cookie); Host-Kopf muss 127.0.0.1/localhost sein (gegen DNS-Rebinding); POST nur mit dem
Kopf X-Lehrerkalender wie im Lehrerkalender.

Aufruf ohne Startdatei:  python3 -m app.standalone   (im Repo-Ordner; Optionen: --port N, --ohne-browser)
"""
import hmac
import html
import json
import mimetypes
import os
import re
import secrets
import socket
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, abwesenheiten, db, grunddaten, konten, schuelerliste

NAME = "Abwesenheiten (WebUntis)"
PORT = 47811
COOKIE = "aw_zugang"
KOPF = "X-Lehrerkalender"
MAX_BODY = 16 * 1024 * 1024
DATEIEN = {"aw-app.js", "gemeinsam.js", "abwesenheiten.js", "stil.css", "symbol.svg", "symbol-192.png",
           "aw-webuntis-klassenliste.png", "aw-webuntis-unterricht.png", "aw-webuntis-abwesenheiten.png"}
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")
FEHLER = (abwesenheiten.AbwesenheitFehler, schuelerliste.SchuelerFehler, grunddaten.GrunddatenFehler, konten.KontoFehler)


class Fehler(Exception):
    def __init__(self, status, meldung):
        super().__init__(meldung)
        self.status, self.meldung = status, meldung


def basis():
    """Ordner mit app/ und web/: im PyInstaller-Paket der Entpack-Ordner, sonst das Repo."""
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def daten_ordner():
    if os.environ.get("ABWESENHEITEN_DATEN"):
        return os.environ["ABWESENHEITEN_DATEN"]
    programm = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else sys.argv[0] or "."))
    portabel = os.path.join(programm, "Abwesenheiten-Daten")
    if os.path.isdir(portabel):
        return portabel
    if sys.platform.startswith("win"):
        oben = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        oben = os.path.expanduser("~/Library/Application Support")
    else:
        oben = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(oben, "Abwesenheiten-WebUntis")


def zugangsschluessel(ordner):
    pfad = os.path.join(ordner, "zugang.txt")
    try:
        with open(pfad, encoding="ascii") as f:
            wert = f.read().strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{32,}", wert):
            return wert
    except OSError:
        pass
    wert = secrets.token_urlsafe(32)
    fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(wert)
    return wert


def einrichten(con):
    """Lokales Konto (fuer die Zugriffsregeln der Schuelerliste: Admin sieht alle Klassen) und Bildungsgang fuer die
    Klassen aus WebUntis. Rueckgabe: id des Kontos."""
    with db.transaktion(con):
        z = con.execute("SELECT id FROM lehrkraft WHERE kuerzel = 'lokal'").fetchone()
        lid = z["id"] if z else konten.anlegen(con, "lokal", "Lokal", "admin", secrets.token_urlsafe(24), vorlaeufig=False)["id"]
        if not con.execute("SELECT 1 FROM bildungsgang WHERE name = 'WebUntis'").fetchone():
            grunddaten.bildungsgang_speichern(con, {"name": "WebUntis"})
    return lid


def _klasse_finden(con, name):
    schluessel = schuelerliste._klassenschluessel(name)
    for k in con.execute("SELECT id, name FROM klasse"):
        if schuelerliste._klassenschluessel(k["name"]) == schluessel:
            return k["id"]
    return None


def schueler_pruefen(con, text):
    """Klassen in der Schueler-CSV: [{name, schueler, vorhanden}]."""
    return [{"name": n, "schueler": a, "vorhanden": _klasse_finden(con, n) is not None}
            for n, a in sorted(schuelerliste.klassen_in_csv(text).items())]


def schueler_einlesen(con, lid, text, klassen, neue_klasse=""):
    """Schueler der gewaehlten Klassen einlesen; fehlende Klassen werden angelegt (Name wie in WebUntis). Ohne Spalte
    Klasse (z. B. Moodle-CSV) kommen alle Zeilen in neue_klasse. Rueckgabe {klassen: [{name, id, neu, vorhanden, ...}]}."""
    in_datei = schuelerliste.klassen_in_csv(text)
    if not in_datei:
        name = (neue_klasse or "").strip()
        if not name:
            raise Fehler(400, "In der Datei steht keine Klasse. Bitte den Klassennamen angeben.")
        ziele = [(name, None)]
    else:
        ziele = [(n, n) for n in klassen if n in in_datei]
        if not ziele:
            raise Fehler(400, "Bitte mindestens eine Klasse auswählen.")
    bg = con.execute("SELECT id FROM bildungsgang WHERE name = 'WebUntis'").fetchone()["id"]
    ergebnis = []
    for name, in_der_datei in ziele:
        kid = _klasse_finden(con, name) or grunddaten.klasse_speichern(con, {"name": name[:30], "bildungsgang_id": bg})
        r = schuelerliste.csv_einlesen(con, lid, kid, text, klasse_in_datei=in_der_datei)
        ergebnis.append({"name": name, "id": kid, "neu": len(r["neu"]), "vorhanden": len(r["vorhanden"]),
                         "ausgetreten": len(r["ausgetreten"])})
    return {"klassen": ergebnis}


def klasse_loeschen(con, kid):
    """Klasse mit Schuelern, Abwesenheiten und Unterrichtstagen entfernen (in WebUntis bleibt alles)."""
    if con.execute("SELECT 1 FROM klasse WHERE id = ?", (kid,)).fetchone() is None:
        raise Fehler(404, "Diese Klasse gibt es nicht.")
    con.execute("DELETE FROM schueler WHERE klasse_id = ?", (kid,))
    con.execute("DELETE FROM klasse WHERE id = ?", (kid,))


# --- HTTP ---

def _zahl(wert):
    try:
        return int(wert)
    except (TypeError, ValueError):
        raise Fehler(400, "Ungültige Angabe.") from None


class Handler(BaseHTTPRequestHandler):
    server_version = "Abwesenheiten"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, fmt, *args):
        pass

    def _senden(self, status, inhalt, typ, extra=()):
        if not isinstance(inhalt, bytes):
            inhalt = json.dumps(inhalt, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(inhalt)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        for name, wert in extra:
            self.send_header(name, wert)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(inhalt)

    def antwort(self, status, daten):
        self._senden(status, daten, "application/json; charset=utf-8")

    def abfrage(self, name):
        werte = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get(name)
        return werte[0] if werte else None

    def body(self):
        laenge = _zahl(self.headers.get("Content-Length") or 0)
        if laenge > MAX_BODY:
            self.close_connection = True
            raise Fehler(413, "Die Datei ist zu groß.")
        roh = self.rfile.read(laenge) if laenge else b""
        if self.headers.get(KOPF) != "1":
            raise Fehler(403, "Anfrage abgelehnt.")
        try:
            daten = json.loads(roh.decode("utf-8")) if roh else {}
        except (ValueError, UnicodeDecodeError):
            raise Fehler(400, "Ungültige Daten.") from None
        if not isinstance(daten, dict):
            raise Fehler(400, "Ungültige Daten.")
        return daten

    def _host_ok(self):
        host = (self.headers.get("Host") or "").lower()
        return host in ("127.0.0.1:%d" % self.server.port, "localhost:%d" % self.server.port)

    def _zugang_ok(self):
        for teil in (self.headers.get("Cookie") or "").split(";"):
            name, _, wert = teil.strip().partition("=")
            if name == COOKIE and hmac.compare_digest(wert, self.server.zugang):
                return True
        return False

    def do_GET(self):
        self._verteilen("GET")

    def do_HEAD(self):
        self._verteilen("GET")

    def do_POST(self):
        self._verteilen("POST")

    def _verteilen(self, methode):
        pfad = urllib.parse.urlsplit(self.path).path
        con = None
        try:
            if not self._host_ok():
                raise Fehler(403, "Nur auf diesem Rechner erreichbar.")
            if methode == "GET" and not pfad.startswith("/api/"):
                return self.seite(pfad)
            if pfad == "/api/aw/ping":       # zweiter Start: laeuft schon? (ohne Inhalt, ohne Daten)
                return self.antwort(200, {"name": NAME, "version": VERSION})
            daten = self.body() if methode == "POST" else {}
            if not self._zugang_ok():
                raise Fehler(401, "Bitte das Programm über die Startdatei öffnen.")
            con = db.verbinden(self.server.db_pfad)
            self.api(con, methode, pfad, daten)
        except Fehler as f:
            self.fehler(f.status, f.meldung)
        except FEHLER as f:
            self.fehler(400, str(f))
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass
        except Exception as f:   # unerwartet: im Fenster melden, nichts Internes an den Browser
            print("FEHLER %s %s: %r" % (methode, pfad, f), file=sys.stderr, flush=True)
            try:
                self.fehler(500, "Interner Fehler.")
            except OSError:
                pass
        finally:
            if con is not None:
                con.close()

    def fehler(self, status, meldung):
        if self.command in ("GET", "HEAD") and self.abfrage("ansehen") == "1":
            seite = ("<!doctype html><meta charset=\"utf-8\"><title>%s</title><body style=\"font-family:system-ui,sans-serif;"
                     "max-width:40em;margin:3em auto;padding:0 1em\"><h1 style=\"font-size:1.3em\">Das PDF lässt sich nicht "
                     "anzeigen</h1><p>%s</p></body>") % (NAME, html.escape(meldung))
            return self._senden(status, seite.encode("utf-8"), "text/html; charset=utf-8")
        self.antwort(status, {"fehler": meldung})

    def seite(self, pfad):
        web = os.path.join(basis(), "web")
        if pfad == "/":
            zugang = self.abfrage("zugang")
            if zugang and hmac.compare_digest(zugang, self.server.zugang):
                cookie = "%s=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000" % (COOKIE, self.server.zugang)
                return self._senden(303, b"", "text/plain", [("Location", "/"), ("Set-Cookie", cookie)])
            if not self._zugang_ok():
                text = ("<!doctype html><meta charset=\"utf-8\"><title>%s</title><body style=\"font-family:system-ui,sans-serif;"
                        "max-width:40em;margin:3em auto;padding:0 1em\"><h1 style=\"font-size:1.3em\">%s</h1><p>Bitte das "
                        "Programm über die Startdatei öffnen; sie öffnet diese Seite mit dem Zugang.</p></body>") % (NAME, NAME)
                return self._senden(403, text.encode("utf-8"), "text/html; charset=utf-8")
            return self._datei(os.path.join(web, "aw-app.html"), "text/html; charset=utf-8")
        m = re.fullmatch(r"/static/([a-z0-9_-]+\.(?:css|js|svg|png))", pfad)
        if m and m.group(1) in DATEIEN:
            typ = mimetypes.guess_type(m.group(1))[0] or "application/octet-stream"
            return self._datei(os.path.join(web, m.group(1)), typ + ("; charset=utf-8" if not typ.startswith("image/png") else ""))
        if pfad == "/favicon.ico":
            return self._datei(os.path.join(web, "symbol.svg"), "image/svg+xml; charset=utf-8")
        raise Fehler(404, "Nicht gefunden.")

    def _datei(self, pfad, typ):
        try:
            with open(pfad, "rb") as f:
                inhalt = f.read()
        except OSError:
            raise Fehler(404, "Nicht gefunden.") from None
        self._senden(200, inhalt, typ)

    def api(self, con, methode, pfad, d):
        lid = self.server.lid
        frage = self.abfrage
        if methode == "GET":
            if pfad == "/api/aw/stand":
                return self.antwort(200, {"name": NAME, "version": VERSION, "daten": self.server.ordner,
                                          "fuehrung": db.einstellung(con, "aw_fuehrung", "1") == "1"})
            if pfad == "/api/schueler/klassen":
                return self.antwort(200, {"klassen": schuelerliste.klassen(con, lid)})
            if pfad == "/api/abwesenheiten":
                return self.antwort(200, abwesenheiten.uebersicht(con, lid, _zahl(frage("klasse")), frage("von"), frage("bis")))
            if pfad == "/api/abwesenheiten/bericht.pdf":
                inhalt, name = abwesenheiten.bericht_pdf(con, lid, _zahl(frage("klasse")), frage("von"), frage("bis"))
                art = "inline" if frage("ansehen") == "1" else "attachment"
                return self._senden(200, inhalt, "application/pdf",
                                    [("Content-Disposition", "%s; filename*=UTF-8''%s" % (art, urllib.parse.quote(name)))])
            raise Fehler(404, "Nicht gefunden.")
        kid = lambda: _zahl(d.get("klasse_id"))   # noqa: E731
        if pfad == "/api/abwesenheiten/pruefen":
            return self.antwort(200, abwesenheiten.pruefen(con, lid, kid(), d.get("text"), d.get("dateiname") or ""))
        if pfad == "/api/abwesenheiten/schultage/pruefen":
            return self.antwort(200, abwesenheiten.schultage_pruefen(con, lid, kid(), d.get("datei")))
        if pfad == "/api/aw/schueler/pruefen":
            return self.antwort(200, {"klassen": schueler_pruefen(con, d.get("text"))})
        if pfad == "/api/aw/beenden":
            self.antwort(200, {"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return None
        schritte = {
            "/api/abwesenheiten/einlesen": lambda: abwesenheiten.einlesen(
                con, lid, kid(), d.get("text"), d.get("von"), d.get("bis"), klasse_in_datei=d.get("klasse_in_datei") or None,
                dateiname=d.get("dateiname") or ""),
            "/api/abwesenheiten/loeschen": lambda: {"geloescht": abwesenheiten.loeschen(con, lid, kid())},
            "/api/abwesenheiten/schultage/einlesen": lambda: abwesenheiten.schultage_einlesen(
                con, lid, kid(), d.get("datei"), d.get("dateiname") or "", bool(d.get("bestaetigt"))),
            "/api/abwesenheiten/schultage/loeschen": lambda: {"entfernt": abwesenheiten.schultage_loeschen(con, lid, kid())},
            "/api/aw/schueler/einlesen": lambda: schueler_einlesen(con, lid, d.get("text"), d.get("klassen") or [], d.get("neue_klasse") or ""),
            "/api/aw/klasse/loeschen": lambda: klasse_loeschen(con, kid()) or {"ok": True},
            "/api/aw/fuehrung": lambda: db.einstellung_setzen(con, "aw_fuehrung", "1" if d.get("an") else "0") or {"fuehrung": bool(d.get("an"))},
        }
        if pfad not in schritte:
            raise Fehler(404, "Nicht gefunden.")
        with db.transaktion(con):
            ergebnis = schritte[pfad]()
        self.antwort(200, ergebnis)


class Server(ThreadingHTTPServer):
    daemon_threads = True


def _laeuft_schon(port):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/aw/ping" % port, timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8")).get("name") == NAME
    except Exception:
        return False


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    for strom in (sys.stdout, sys.stderr):   # Windows-Konsole: Anfuehrungszeichen und Umlaute nie als Absturz
        try:
            strom.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    port = int(argv[argv.index("--port") + 1]) if "--port" in argv else int(os.environ.get("ABWESENHEITEN_PORT", PORT))
    browser = "--ohne-browser" not in argv
    ordner = daten_ordner()
    os.makedirs(ordner, exist_ok=True)
    zugang = zugangsschluessel(ordner)
    if _laeuft_schon(port):   # zweiter Doppelklick: nur den Browser oeffnen
        print("%s läuft schon. Der Browser wird geöffnet." % NAME)
        if browser:
            webbrowser.open("http://127.0.0.1:%d/?zugang=%s" % (port, zugang))
        return
    con = db.oeffnen(ordner)
    lid = einrichten(con)
    con.close()
    try:
        server = Server(("127.0.0.1", port), Handler)
    except OSError:
        server = Server(("127.0.0.1", 0), Handler)   # Port belegt: einen freien nehmen
    server.port = server.server_address[1]
    server.db_pfad, server.zugang, server.lid, server.ordner = db.pfad(ordner), zugang, lid, ordner
    adresse = "http://127.0.0.1:%d/?zugang=%s" % (server.port, zugang)
    print("%s %s\nDaten: %s\nIm Browser: http://127.0.0.1:%d\nZum Beenden dieses Fenster schließen oder in der Seite auf "
          "„Beenden“ klicken." % (NAME, VERSION, ordner, server.port), flush=True)
    if browser:
        threading.Timer(0.6, lambda: webbrowser.open(adresse)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    print("Beendet.")


if __name__ == "__main__":
    main()
