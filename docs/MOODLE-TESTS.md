# Moodle-Tests: Stand und offene Punkte

Stand 06.12.2026, Version 0.38.2. Die Planung (vier Stufen) liegt als Planungsseite vor. Dieser Text hält fest, was gebaut ist, was noch offen ist und wie berechnete Aufgaben nach Moodle kommen.

## Gebaut

| Stufe | Inhalt | Version |
|---|---|---|
| 1 | Fragensammlung nach Lernfeld und Thema, Multiple Choice, numerisch mit Einheiten, Freitext, mehrteilige Aufgaben, Bilder, Standardwerte, Moodle-XML einlesen und ausgeben (README D3a) | 0.34.0 |
| 2 | Berechnete Fragen: Variablen, Wertesätze, mehrzeilige Rechnung wie am Casio fx-991, Probe über alle Wertesätze (README D3b) | 0.35.0 |
| 3 | Test einer Prüfung: Aufgaben wählen und ordnen, Themen, Moodle-XML mit Schlagwort, Papiertest als PDF mit Gruppen und Lösungsblatt (README D3c) | 0.36.0 |
| – | Berechnete Fragen: Einheit der Ergebniszeile füllt das Einheiten-Auswahlmenü vor | 0.36.1 |
| – | Variable Ersatzwerte für Folgeaufgaben (README D3d) | 0.37.0 |
| – | LaTeX-Vorschau im Frage-Editor (README D3e) | 0.37.1 |
| – | Papiertest mit eigenen Werten (README D3f) | 0.38.2 |
| – | Papiertest: Thema als eigene Tabelle, Aufgaben nie über zwei Seiten (README D3g) | 0.38.6 |
| – | Papiertest: Multiple Choice immer mit demselben Kästchen, egal ob eine oder mehrere Antworten richtig sind | 0.38.7 |

## Offen

### Test im Schulcampus (Moodle 4.5)

Am 06.12.2026 erfolgreich geprüft: Import, Aufgaben, berechnete Fragen mit geteilten Wertesätzen und Einheiten-Auswahl. Noch nicht in Moodle geprüft sind die Ersatzwerte (0.37.0). Die ursprüngliche Prüfliste:

- Import mit „Kategorie aus Datei“: Kategorie „Prüfungen/<Klasse> <Titel>“ entsteht, Fragen sind nummeriert.
- Filter nach Schlagwort findet alle Fragen des Tests.
- Einheiten erscheinen als Auswahlmenü, falsche Einheit gibt Abzug.
- Aufgabe mit berechneten Teilaufgaben a) und b): Beide Teile zeigen in einem Versuch dieselben Werte (geteilte, synchronisierte Wertesätze).
- Bilder sind sichtbar und klein genug.

### Kleinere Reste aus Stufe 1 bis 3

1. ~~LaTeX-Vorschau im Frage-Editor~~ gebaut in 0.37.1.
2. ~~Variabler Ersatzwert für Folgeaufgaben~~ gebaut in 0.37.0, siehe unten.
3. ~~Papiertest mit eigenen Werten~~ gebaut in 0.38.2. Eigene Werte gelten für alle Gruppen einer Aufgabe.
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

- b) wird in Moodle aus denselben Variablenwerten neu berechnet, nicht aus der Antwort zu a). Folgefehler kann Moodle deshalb nicht berücksichtigen (dafür bräuchte es die Plugins Formulas oder STACK, und die gibt es auf dem Schulcampus nicht). Abhilfe ist ein Ersatzwert, siehe nächster Abschnitt.
- Moodle rechnet ungerundet weiter. Wer im Heft rundet, liegt leicht daneben. Die Toleranz von 1 % relativ fängt das normalerweise ab.
- Im Lehrerkalender (Probe-Tabelle, Lösungsblatt) bleiben die Zwischenergebnisse einzeln sichtbar.

### Gleiche Variablennamen in verschiedenen Aufgaben

Gleiche Namen in verschiedenen Aufgaben sind erlaubt. Der Export hält sie auseinander:

- **Eine berechnete Frage in der Aufgabe:** Die Wertesätze werden *privat* exportiert und gehören nur zu dieser Frage.
- **Mehrere berechnete Teilaufgaben:** Die Wertesätze werden *geteilt* und *synchronisiert*, damit a) und b) dieselben Werte ziehen. Moodle teilt Wertesätze nach dem Namen innerhalb einer Kategorie. Der Export benennt die Variablen deshalb eindeutig um, z. B. `ub` → `ub_lk3f9a1` (`fragen_moodle._geteilt_name`). Das Kürzel entsteht aus der Aufgabe und ihren Wertesätzen. Nach einer Änderung von Bereich oder Werten ändert es sich, sodass Moodle beim erneuten Import nicht den alten Wertesatz übernimmt. Die Schüler*innen sehen den Namen nicht. Beim Wiedereinlesen wird daraus wieder `ub`.
- **Papiertest:** Jede Aufgabe bekommt ihren eigenen Wertesatz, und die Werte werden direkt in den Text eingesetzt.

## Ersatzwerte für Folgeaufgaben (0.37.0)

In einer berechneten Teilaufgabe kann ein Ergebnis einer früheren Teilaufgabe einen Ersatzwert bekommen (höchstens drei je Teilaufgabe):

- **Formel:** Standard ist das Ergebnis selbst, z. B. `I_B`. Besser ist eine Abwandlung wie `I_B·1,2`, sonst verrät der Ersatzwert die Lösung. Erlaubt sind Variablen und Ergebnisse früherer Teilaufgaben.
- **Rundung und Einheit:** auf 1 bis 6 signifikante Stellen, in einer Einheit mit Vorsatzzeichen zur Einheit des Ergebnisses (mA bei A, kΩ bei Ω).
- **Hinweis im Text:** „Falls Sie I<sub>B</sub> nicht berechnen konnten, rechnen Sie mit I<sub>B</sub> = 8 mA weiter.“ Er wird automatisch angehängt, mit dem Wert des jeweiligen Wertesatzes.
- **Moodle:** Der Ersatzwert ist ein eigener, privater Datensatz (`ers1_lk…`) mit den gerundeten Werten je Wertesatz. Die Frage bekommt eine zweite Antwort mit 100 %: dieselbe Rechnung, aber mit dem Ersatzwert. Wer mit dem richtigen Ergebnis oder mit dem Ersatzwert weiterrechnet, bekommt die volle Punktzahl. Beim Wiedereinlesen fallen Ersatzwerte mit einem Hinweis weg.
- **Papiertest:** Der Hinweis steht mit Zahl im Blatt. Das Lösungsblatt zeigt das Ergebnis mit Ersatzwert zusätzlich.
- **Warnung im Editor:** Liegt der Ersatzwert in einem Wertesatz innerhalb der Toleranz der früheren Teilaufgabe, nennt der Editor die betroffenen Wertesätze.
