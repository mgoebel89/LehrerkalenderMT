"""Startet die gebaute Programmdatei ohne Browser und prueft, ob sie antwortet (fuer den Bau in GitHub Actions).

    python standalone/rauchtest.py dist/Abwesenheiten[.exe]
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

PORT = 47899


def main():
    daten = tempfile.mkdtemp()
    umgebung = dict(os.environ, ABWESENHEITEN_DATEN=daten)
    p = subprocess.Popen([sys.argv[1], "--port", str(PORT), "--ohne-browser"], env=umgebung)
    try:
        for _ in range(60):
            time.sleep(1)
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/api/aw/ping" % PORT, timeout=2) as r:
                    antwort = json.loads(r.read().decode("utf-8"))
                break
            except OSError:
                if p.poll() is not None:
                    sys.exit("Das Programm ist sofort beendet (Code %s)." % p.returncode)
        else:
            sys.exit("Das Programm antwortet nicht.")
        zugang = open(os.path.join(daten, "zugang.txt"), encoding="ascii").read().strip()
        anfrage = urllib.request.Request("http://127.0.0.1:%d/api/aw/stand" % PORT, headers={"Cookie": "aw_zugang=" + zugang})
        with urllib.request.urlopen(anfrage, timeout=5) as r:
            stand = json.loads(r.read().decode("utf-8"))
        seite = urllib.request.Request("http://127.0.0.1:%d/" % PORT, headers={"Cookie": "aw_zugang=" + zugang})
        with urllib.request.urlopen(seite, timeout=5) as r:
            seite = r.read().decode("utf-8")
        if "aw-app.js" not in seite:
            sys.exit("Die Seite fehlt im Paket.")
        for bild in ("aw-webuntis-klassenliste.png", "aw-webuntis-unterricht.png", "aw-webuntis-abwesenheiten.png"):
            anfrage = urllib.request.Request("http://127.0.0.1:%d/static/%s" % (PORT, bild), headers={"Cookie": "aw_zugang=" + zugang})
            with urllib.request.urlopen(anfrage, timeout=5) as r:
                if not r.read(8).startswith(b"\x89PNG"):
                    sys.exit("Bild %s fehlt im Paket." % bild)
        print("ok:", antwort["name"], stand["version"])
    finally:
        p.terminate()
        p.wait(10)


if __name__ == "__main__":
    main()
