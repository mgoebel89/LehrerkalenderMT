# Moodle-Tests: Stand und offene Punkte

Stand 06.12.2026, Version 0.36.1. Die Planung (vier Stufen) liegt als Planungsseite vor. Dieser Text hält fest, was gebaut ist, was noch offen ist und wie berechnete Aufgaben nach Moodle kommen.

## Gebaut

| Stufe | Inhalt | Version |
|---|---|---|
| 1 | Fragensammlung nach Lernfeld und Thema, Multiple Choice, numerisch mit Einheiten, Freitext, mehrteilige Aufgaben, Bilder, Standardwerte, Moodle-XML einlesen und ausgeben (README D3a) | 0.34.0 |
| 2 | Berechnete Fragen: Variablen, Wertesätze, mehrzeilige Rechnung wie am Casio fx-991, Probe über alle Wertesätze (README D3b) | 0.35.0 |
| 3 | Test einer Prüfung: Aufgaben wählen und ordnen, Themen, Moodle-XML mit Schlagwort, Papiertest als PDF mit Gruppen und Lösungsblatt (README D3c) | 0.36.0 |
| – | Berechnete Fragen: Einheit der Ergebniszeile füllt das Einheiten-Auswahlmenü vor | 0.36.1 |

## Offen

### Zuerst: Test im Schulcampus (Moodle 4.5)

Der Import der exportierten XML-Datei ist nur gegen die XML-Struktur abgesichert, noch nicht in Moodle selbst. Zu prüfen:

- Import mit „Kategorie aus Datei“: Kategorie „Prüfungen/<Klasse> <Titel>“ entsteht, Fragen sind nummeriert.
- Filter nach Schlagwort findet alle Fragen des Tests.
- Einheiten erscheinen als Auswahlmenü, falsche Einheit gibt Abzug.
- Aufgabe mit berechneten Teilaufgaben a) und b): Beide Teile zeigen in einem Versuch dieselben Werte (geteilte, synchronisierte Wertesätze).
- Bilder sind sichtbar und klein genug.

### Kleinere Reste aus Stufe 1 bis 3

1. **LaTeX-Vorschau im Frage-Editor.** Formeln mit `$$…$$` erscheinen im Editor noch nicht gesetzt. Im PDF werden sie schon richtig dargestellt.
2. **Variabler Ersatzwert für Folgeaufgaben.** Bisher steht der Ersatzwert („Nimm I = 15 A, falls du a) nicht lösen konntest“) nur als fester Text da. Er passt deshalb nicht zu jedem Wertesatz. Geplant ist ein eigenes Feld mit Formel (z. B. „IB gerundet“ oder „IB · 1,2“). Daraus entstehen der Hinweistext und die Rechnung von b). Eine Warnung erscheint, wenn der Ersatzwert gleich dem richtigen Ergebnis ist.
3. **Papiertest mit eigenen Werten.** Statt nur einen Wertesatz zu wählen, sollen die Werte auch selbst eingetragen werden können.
4. **Moodle-Anleitung mit Bildschirmfotos.** Bisher gibt es sie nur als Text.

### Stufe 4: weitere Fragetypen

Wahr/Falsch, Zuordnung, Lückentext (Cloze), Anordnung (ab Moodle 4.4), Drag-and-Drop, berechnete Multiple Choice. Solche Fragen werden beim Einlesen schon übernommen und unverändert wieder exportiert („roh“). Bearbeiten kann man sie im Lehrerkalender aber noch nicht, und im Papiertest fehlen sie. Vorschlag: mit Wahr/Falsch, Zuordnung und Lückentext beginnen.

## Berechnete Aufgaben mit Teilaufgaben

### Variablen

Die Variablen gehören zur ganzen Aufgabe, nicht zu einer einzelnen Teilaufgabe. Alle berechneten Teilaufgaben benutzen dieselben Wertesätze. Jede Teilaufgabe hat ihre eigene mehrzeilige Rechnung und darf die Ergebnisse früherer Teilaufgaben verwenden. Beim Speichern werden alle Wertesätze für alle Teile durchgerechnet (`fragen.pruefe_berechnet`).

### Zwischenergebnisse in Moodle

Moodle kennt keine Zwischenergebnisse. Eine berechnete Frage hat genau eine Formel, und die darf nur Platzhalter wie `{p}` und `{ub}` enthalten. Der Export setzt deshalb jedes Zwischenergebnis ein (`formel.moodle`):

| Zeile im Lehrerkalender | Formel in Moodle |
|---|---|
| `IC = p / ub` | `{p}/{ub}` |
| `IB = IC / b` | `({p}/{ub})/{b}` |
| `RV = (5 − 0,7) / IB` | `(5-0.7)/(({p}/{ub})/{b})` |

Daraus folgt:

- b) wird in Moodle aus denselben Variablenwerten neu berechnet, nicht aus der Antwort zu a). Folgefehler kann Moodle deshalb nicht berücksichtigen (dafür bräuchte es die Plugins Formulas oder STACK, und die gibt es auf dem Schulcampus nicht). Abhilfe ist nur ein Ersatzwert, siehe Punkt 2 oben.
- Moodle rechnet ungerundet weiter. Wer im Heft rundet, liegt leicht daneben. Die Toleranz von 1 % relativ fängt das normalerweise ab.
- Im Lehrerkalender (Probe-Tabelle, Lösungsblatt) bleiben die Zwischenergebnisse einzeln sichtbar.

### Gleiche Variablennamen in verschiedenen Aufgaben

Gleiche Namen in verschiedenen Aufgaben sind erlaubt. Der Export hält sie auseinander:

- **Eine berechnete Frage in der Aufgabe:** Die Wertesätze werden *privat* exportiert und gehören nur zu dieser Frage.
- **Mehrere berechnete Teilaufgaben:** Die Wertesätze werden *geteilt* und *synchronisiert*, damit a) und b) dieselben Werte ziehen. Moodle teilt Wertesätze nach dem Namen innerhalb einer Kategorie. Der Export benennt die Variablen deshalb eindeutig um, z. B. `ub` → `ub_lk3f9a1` (`fragen_moodle._geteilt_name`). Das Kürzel entsteht aus der Aufgabe und ihren Wertesätzen. Nach einer Änderung von Bereich oder Werten ändert es sich, sodass Moodle beim erneuten Import nicht den alten Wertesatz übernimmt. Die Schüler*innen sehen den Namen nicht. Beim Wiedereinlesen wird daraus wieder `ub`.
- **Papiertest:** Jede Aufgabe bekommt ihren eigenen Wertesatz, und die Werte werden direkt in den Text eingesetzt.
