# Quickstart — Exobiologie-Route in 3 Schritten

Voraussetzungen (bereits eingerichtet): Python, EDMC mit SpanshRouter-Plugin.
Bei Fehlern → Fehlertabelle in der README.md.

## 1. Spansh-Export holen (oder überspringen)

**Neu: ohne Export.** In der Oberfläche Quelle „Spansh-Suche online“ wählen (Standard) und
„Route berechnen“, oder `route_spansh.bat` doppelklicken: Die Bodies kommen direkt von Spansh,
rund um deine aktuelle Position, mit den eingebauten Filtern. Dann weiter mit Schritt 3.

Mit Export:

- https://spansh.co.uk → Body-Suche → Kriterien setzen, Referenz = aktuelle Position
- **Spalten X, Y, Z mit exportieren** (vor dem Download prüfen)
- Einfach herunterladen — die Datei kann im Downloads-Ordner bleiben

## 2. Route erstellen: Doppelklick auf `gui.bat` (oder `route.bat`)

**Oberfläche:** `gui.bat` → Reiter „Route“ → „Route berechnen“. Die Route steht danach als
Tabelle im Fenster und in `route.csv`. „Nächstes System kopieren“ → in der Galaxy Map Strg+V.
Die Reiter „Proben an Bord“ und „Statistik“ ersetzen `onhand.bat` und `stats.bat`.
Mit dem Haken „Live“ (unten rechts) folgt das Fenster deinen Sprüngen und Scans von selbst.

**Ohne Oberfläche:** Doppelklick auf `route.bat`.

Das Skript findet den neuesten Spansh-Export automatisch (Downloads + Projektordner),
liest deine aktuelle Position aus den Elite-Journal-Dateien und schreibt `route.csv`.

Kurzcheck der Ausgabe: richtige Export-Datei? richtiges System? „Koordinaten in CSV: ja"?

Varianten (gleicher Ablauf, eigene Ausgabedatei):
- `route_alle.bat` → auch Systeme mit nur 1 Kandidaten → `route_alle.csv`
- `route_korridor.bat` → nur Ziele auf dem Weg Richtung Sagittarius A* → `route_korridor.csv`
  (im Terminal z. B. `route_korridor.bat --ziel Colonia --korridor 300`)

Optional per Terminal statt Doppelklick:
```powershell
python optimizer.py                  # Vollautomatik
python optimizer.py --min-bodies 3   # nur dichtere Systeme
python optimizer.py --ohne-besuchte 30   # Systeme der letzten 30 Tage auslassen
python optimizer.py export.csv --start "System XY"   # alles manuell wie frueher
```

## 3. Fliegen

**Mit der Oberfläche (empfohlen, SpanshRouter nicht nötig):** Fenster offen lassen, Haken
„Live“ und „Nach Sprung automatisch kopieren“ an (Standard). Einmal „Nächstes System kopieren“,
dann Galaxy Map → **Strg+V** → plotten → springen. Nach jedem Sprung auf ein Routensystem liegt
das nächste Ziel automatisch in der Zwischenablage, auch nach einem Tankstopp daneben.

**Alternative mit SpanshRouter (EDMC-Plugin)**, nicht gleichzeitig mit der Oberfläche:

- EDMC starten (bleibt die ganze Session offen)
- SpanshRouter → Import → **`route.csv`** (nicht den Spansh-Export!)
- Kurzcheck: Wegpunktanzahl = gefilterte Systeme + 1
- Falls du noch im Startsystem stehst: einmal Relog (Hauptmenü und zurück)
- Galaxy Map → Suchfeld → **Strg+V** → Route plotten → springen;
  jeder erreichte Wegpunkt legt den nächsten automatisch ins Clipboard
- Clipboard leer? → Button „Next waypoint". Aufhören geht jederzeit,
  der Fortschritt wird gespeichert.

## Extra: Was habe ich dabei?

- Doppelklick auf **`onhand.py`** (oder `onhand.bat`) → Proben nach Art und Uhrzeit
- Fenster bleibt offen bis Enter

## Extra: Wie lief es?

- Doppelklick auf **`stats.bat`** → Proben/h, Sprünge, Verkäufe der letzten 7 Tage
