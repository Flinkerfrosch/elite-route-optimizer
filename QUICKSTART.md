# Quickstart — Exobiologie-Route in 3 Schritten

Voraussetzung: Python. Bei Fehlern → Fehlertabelle in der README.md.

## 1. Oberfläche starten

Elite starten, dann Doppelklick auf **`gui.bat`**. Das Fenster bleibt die ganze Session offen
(„Immer im Vordergrund“ unten rechts hält es über Elite im rahmenlosen Fenstermodus). Solange
Elite vorne ist, geht die Maus durch das Fenster; zum Bedienen Alt+Tab.

## 2. Route berechnen

Reiter „Einstellungen“ → Quelle **„Spansh-Suche online“** (Standard) → **„Route berechnen“**.
Die Route erscheint im Reiter „Route“ (Flugansicht); dort berechnet „Route berechnen“ später
mit denselben Einstellungen neu.
Die Bodies kommen direkt von Spansh, rund um deine aktuelle Position, mit den eingebauten
Filtern. Ist die Route zu lang: „max. Bodies“ kleiner stellen (z. B. 500 oder 1000).
Haken „Nur vor Odyssey aktualisiert“: nur Bodies, die seit Odyssey (Mai 2021) niemand
aktualisiert hat.

Alternativ Quelle „Spansh-Export (CSV)“: auf https://spansh.co.uk eine Body-Suche mit den
Spalten X, Y, Z exportieren; die Datei kann im Downloads-Ordner bleiben.

Fehler stehen rot oben im Reiter Route, alle Meldungen im Reiter „Meldungen“.

## 3. Fliegen

Haken „Live“ und „Nach Sprung automatisch kopieren“ an (Standard). Einmal „Nächstes System
kopieren“, dann Galaxy Map → **Strg+V** → plotten → springen. Nach jedem Sprung auf ein
Routensystem liegt das nächste Ziel automatisch in der Zwischenablage, auch nach einem
Tankstopp daneben. Aufhören geht jederzeit, der Fortschritt bleibt gespeichert.

Der Reiter „Karte“ zeigt die Route von oben mit deinem Fortschritt (Mausrad = Zoom).
Die Reiter „Proben an Bord“ und „Statistik“ zeigen, was du dabei hast und wie es läuft.

## Ziel-Route (Galaxy Plotter)

Reiter „Einstellungen“ → oben **„Ziel-Route (Galaxy Plotter)“** → Ziel eintragen (Name oder
Koordinaten `X / Y / Z`) →
**„Route berechnen“**. Das Schiff kommt aus dem Journal (Sprungweite steht daneben), Start ist
deine Position; kennt Spansh Start oder Ziel nicht, beginnt bzw. endet die Route beim nächsten
bekannten System.
Geflogen wird wie oben; die Spalte „Hinweis“ zeigt Tankstopps und Neutronensterne.
„Schon aufgeladen“ setzt das Tool selbst, wenn du gerade im Neutronenstrahl warst.

## Carrier-Route

Reiter „Einstellungen“ → oben **„Carrier-Route“** → Ziel eintragen (mehrere mit `;`) →
**„Route berechnen“**. Standort, Tritium und belegter Platz kommen aus dem Journal (vorher im
Spiel einmal die Carrier-Verwaltung öffnen, dann stimmen sie). Die Spalte „Hinweis“ zählt den
Tank Sprung für Sprung herunter und sagt, wo du nachtanken musst; oben steht, wie viel Tritium die
ganze Route braucht und ob Tank und Markt reichen.

## Punkt auf einem Planeten anfliegen

Reiter „Koordinaten“: „Breite, Länge“ eingeben und „Setzen“ (oder einen Punkt aus der Liste
doppelklicken), dann „Overlay über dem Spiel“ anhaken. Der Pfeil zeigt, wohin du drehen musst
(oben = geradeaus), darunter Entfernung, Kurs und geschätzte Ankunftszeit.

## Ohne Oberfläche (Terminal)

```powershell
python optimizer.py --spansh             # Route online, ohne Export
python optimizer.py                      # neuester Export + Position aus dem Journal
python optimizer.py --ohne-besuchte 30   # Systeme der letzten 30 Tage auslassen
python onhand.py                         # Proben dabei
python stats.py --days 30                # Statistik
```

Die `route.csv` lässt sich weiterhin in das EDMC-Plugin SpanshRouter laden (nicht gleichzeitig
mit der Oberfläche nutzen, sonst kopieren beide).
