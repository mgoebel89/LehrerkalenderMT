# Abwesenheiten (WebUntis) – eigenes Programm

Die Abwesenheitsliste aus dem Lehrerkalender als einzelne Programmdatei, ganz ohne Schulserver. Ein Doppelklick
startet das Programm, die Liste öffnet sich im Browser. Alle Daten kommen aus drei Exporten aus WebUntis und
bleiben auf dem eigenen Rechner. Geführt wird die Anwesenheit weiterhin ausschließlich in WebUntis.

## Download

Die fertigen Programmdateien stehen im neuesten Release des Repositorys
([Releases](https://github.com/mgoebel89/LehrerkalenderMT/releases/latest)); direkt:

- Windows 10/11: [Abwesenheiten-Windows.exe](https://github.com/mgoebel89/LehrerkalenderMT/releases/latest/download/Abwesenheiten-Windows.exe)
- macOS (Apple-Chip, M1 oder neuer): [Abwesenheiten-macOS.tar.gz](https://github.com/mgoebel89/LehrerkalenderMT/releases/latest/download/Abwesenheiten-macOS.tar.gz)
- Linux (64 Bit): [Abwesenheiten-Linux.tar.gz](https://github.com/mgoebel89/LehrerkalenderMT/releases/latest/download/Abwesenheiten-Linux.tar.gz)

Mehr braucht es nicht: keine Installation, kein Python, kein Lehrerkalender. Das Release wird bei jeder Änderung auf
`main` automatisch neu gebaut (siehe „Bauen“).

## Starten

| System  | Datei                          | So geht's                                                                                       |
|---------|--------------------------------|-------------------------------------------------------------------------------------------------|
| Windows | `Abwesenheiten-Windows.exe`    | Doppelklick. Beim ersten Mal warnt Windows evtl. („Der Computer wurde geschützt“): **Weitere Informationen → Trotzdem ausführen**. |
| macOS   | `Abwesenheiten-macOS.tar.gz`   | Doppelklick entpackt `Abwesenheiten`, dann Doppelklick darauf. Meldet macOS „kann nicht geöffnet werden“: **Systemeinstellungen → Datenschutz & Sicherheit → Dennoch öffnen** (ältere Versionen: Rechtsklick → Öffnen). |
| Linux   | `Abwesenheiten-Linux.tar.gz`   | Entpacken, `./Abwesenheiten` starten.                                                            |

Es öffnet sich ein kleines Fenster (es zeigt den Datenordner) und der Browser mit der Liste. Beenden: Knopf
**Beenden** oben rechts oder das Fenster schließen. Ein zweiter Doppelklick, während das Programm läuft, öffnet nur
den Browser erneut.

## Die Anleitung im Programm

Beim ersten Start führt das Programm Schritt für Schritt durch die drei Exporte: Der aktuelle Schritt ist blau
markiert, darunter steht, wo es in WebUntis zu finden ist – mit einem Bildschirmfoto, dessen rote Nummern den
Schritten entsprechen (Klick vergrößert), und dem Knopf **Datei wählen …**. Erledigte Schritte
bekommen einen grünen Haken. Die Anleitung lässt sich mit **Anleitung ausblenden** abschalten und über den Knopf
**Anleitung** oben rechts jederzeit wieder einblenden; die Einstellung bleibt gespeichert.

Auch ohne Anleitung zeigen die Knöpfe **Klassenliste einlesen**, **Unterrichtstage einlesen** und **Abwesenheiten
einlesen** zuerst den Weg in WebUntis mit dem Bildschirmfoto; dort geht es mit **Datei wählen …** weiter, oder man
zieht die Datei in dieses Fenster.

Statt **Datei wählen** kann man jede Datei auch einfach ins Fenster ziehen, auch alle drei auf einmal: Das Programm
erkennt selbst, ob es die Klassenliste, die Unterrichtstage oder die Abwesenheiten sind.

## Die drei Exporte aus WebUntis

> **Wichtig:** Bei allen drei Exporten als Schuljahr bzw. Zeitraum **„Aktuelles Schuljahr“** einstellen.

1. **Klassenliste (CSV)** – legt die Klasse(n) an. Übernommen werden nur Familienname, Vorname, Klasse und
   Austrittsdatum (kein Geburtsdatum usw.).
   1. **Stammdaten → Schüler*innen**
   2. oben bei **Klasse** die Klasse wählen
   3. bei **Schuljahr** „Aktuelles Schuljahr“ einstellen
   4. unten **Berichte** → CSV, Datei speichern

   ![Klassenliste in WebUntis](../web/aw-webuntis-klassenliste.png)
2. **Unterrichtstage (PDF, Datei `Lesson_….pdf`)** – daraus entstehen die Spalten: jeder Tag mit Unterricht, mit
   Beginn und Ende. Nur nötig, wenn sich der Stundenplan ändert.
   1. **Unterricht → Klasse**
   2. oben bei **Klassen** die Klasse wählen
   3. bei **Zeitraum** „Aktuelles Schuljahr“ einstellen
   4. unten **Bericht** → PDF, Datei speichern

   ![Unterrichtstage in WebUntis](../web/aw-webuntis-unterricht.png)
3. **Abwesenheiten (CSV, Datei `AbsenceList_….csv`)** – Fehlzeiten mit Grund und Status. Für einen neuen Stand
   einfach erneut exportieren und einlesen: Der Zeitraum wird ersetzt.
   1. **Klassenbuch → Abwesenheiten**
   2. oben bei **Klasse** die Klasse wählen
   3. bei **Zeitraum** „Aktuelles Schuljahr“ einstellen, bei **Status** „- Alle -“ lassen
   4. unten **Berichte** → CSV, Datei speichern

   ![Abwesenheiten in WebUntis](../web/aw-webuntis-abwesenheiten.png)

Danach: Tabelle mit allen Schultagen, Kürzeln und Farben (entschuldigt grün, Verspätung gelb, nicht entschuldigt rot,
offen „|“), Kommentare beim Darüberfahren, PDF-Bericht (A4 quer) über den Knopf **PDF**. Bei Verspätungen und bei
Fehlzeiten, die nur einen Teil des Tages dauern (z. B. früher gegangen, in WebUntis „bis 20:45“), steht die Zeit in
Minuten klein unter dem Kürzel („V“, „K“, „|“ …); gezählt wird nur bis zum Unterrichtsende des Tages aus den
Unterrichtstagen. „½“ erscheint nur, wenn für den Tag keine Unterrichtszeit bekannt ist.

## Daten

Eine SQLite-Datei im Benutzerordner, Ordner `Abwesenheiten-WebUntis`:
Windows `%APPDATA%`, macOS `~/Library/Application Support`, Linux `~/.local/share`. Liegt neben der Programmdatei
ein Ordner `Abwesenheiten-Daten`, wird stattdessen dieser benutzt (z. B. auf einem verschlüsselten USB-Stick).
Unten auf der Seite steht der verwendete Ordner; dort lässt sich auch eine Klasse wieder entfernen.

Schutz: Das Programm ist nur auf dem eigenen Rechner erreichbar (127.0.0.1), und der Browser braucht den
Zugangsschlüssel aus dem Datenordner, den die Programmdatei beim Öffnen mitgibt. Andere Benutzer desselben Rechners
und Webseiten im Browser kommen nicht an die Daten.

## Bauen

Die Programmdateien baut GitHub Actions (`.github/workflows/abwesenheiten.yml`) auf Windows, macOS und Linux,
testet sie und startet sie einmal zur Probe. Bei einem Pull Request liegen die Dateien nur beim Lauf unter **Actions**;
nach jeder Änderung auf `main` (oder über **Actions → Abwesenheiten-Programm → Run workflow**) wird das
Release `abwesenheiten-v<Version>` angelegt; jedes System legt seine Datei hinein, sobald sie fertig ist – darauf
zeigen die festen Links unter „Download“. Text der Release-Seite: `standalone/DOWNLOAD.md`.

Von Hand (auf dem jeweiligen Zielsystem, im Repo-Ordner):

```bash
python3 -m pip install pyinstaller pypdf tzdata
```

```bash
pyinstaller --noconfirm standalone/abwesenheiten.spec
```

Ohne Bauen zum Ausprobieren: `python3 -m app.standalone` (Optionen `--port N`, `--ohne-browser`; Datenordner mit
`ABWESENHEITEN_DATEN=…` festlegen). Code: `app/standalone.py` (Server), `web/aw-app.html`, `web/aw-app.js`
(Oberfläche und Anleitung); Liste, Einlesen und PDF sind dieselben wie im Lehrerkalender (`app/abwesenheiten.py`,
`web/abwesenheiten.js`).
