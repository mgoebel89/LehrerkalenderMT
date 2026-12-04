# PyInstaller-Bauplan fuer "Abwesenheiten (WebUntis)": eine einzige Startdatei je Betriebssystem.
#   pip install pyinstaller pypdf tzdata
#   pyinstaller standalone/abwesenheiten.spec        (im Repo-Ordner; Ergebnis in dist/)
# Gebaut wird immer auf dem Zielsystem (Windows-.exe unter Windows usw.), siehe .github/workflows/abwesenheiten.yml.
import os

repo = os.path.abspath(os.path.join(SPECPATH, ".."))
web = [os.path.join(repo, "web", n) for n in
       ("aw-app.html", "aw-app.js", "gemeinsam.js", "abwesenheiten.js", "stil.css", "symbol.svg", "symbol-192.png",
        "aw-webuntis-klassenliste.png", "aw-webuntis-unterricht.png", "aw-webuntis-abwesenheiten.png")]

a = Analysis(
    [os.path.join(repo, "standalone", "abwesenheiten.py")],
    pathex=[repo],
    datas=[(p, "web") for p in web],
    hiddenimports=["pypdf", "tzdata"],
    excludes=["tkinter", "unittest", "pydoc", "icalendar", "reportlab", "PIL"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="Abwesenheiten",
    console=True,          # das Fenster zeigt Adresse und Datenordner; Schliessen beendet das Programm
    upx=False,
    icon=os.path.join(repo, "standalone", "symbol.ico") if os.path.exists(os.path.join(repo, "standalone", "symbol.ico")) else None,
)
