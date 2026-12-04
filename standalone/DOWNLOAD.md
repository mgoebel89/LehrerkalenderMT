**Abwesenheiten (WebUntis)** – die Abwesenheitsliste aus dem Lehrerkalender als eigenes Programm. Ohne Installation und ohne Server: Doppelklick, die Liste öffnet sich im Browser. Alle Daten kommen aus drei WebUntis-Exporten und bleiben auf dem eigenen Rechner.

| System | Datei | Start |
|---|---|---|
| Windows 10/11 | **Abwesenheiten-Windows.exe** | Doppelklick. Warnt Windows („Der Computer wurde geschützt“): *Weitere Informationen → Trotzdem ausführen*. |
| macOS (Apple-Chip, M1 oder neuer) | **Abwesenheiten-macOS.tar.gz** | Doppelklick entpackt `Abwesenheiten`, dann Doppelklick darauf. Meldet macOS „kann nicht geöffnet werden“: *Systemeinstellungen → Datenschutz & Sicherheit → Dennoch öffnen*. |
| Linux (64 Bit) | **Abwesenheiten-Linux.tar.gz** | Entpacken, `./Abwesenheiten` starten. |

Beim ersten Start führt eine Anleitung Schritt für Schritt durch die drei Exporte aus WebUntis; sie lässt sich ausblenden:

1. **Klassenliste** (CSV): Stammdaten → Schüler*innen → Klasse wählen → Berichte → CSV
2. **Unterrichtstage** (PDF): Unterricht → Klasse → Klasse wählen → Bericht → PDF
3. **Abwesenheiten** (CSV): Klassenbuch → Abwesenheiten → Klasse wählen, Status „- Alle -“ → Berichte → CSV

**Wichtig:** Bei allen drei Exporten als Schuljahr bzw. Zeitraum „Aktuelles Schuljahr“ einstellen. Ausführliche Anleitung: [standalone/README.md](../../blob/main/standalone/README.md).

Die Anwesenheit wird weiterhin ausschließlich in WebUntis geführt; das Programm dient nur der Übersicht.
