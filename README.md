# Exobiologie-Werkzeuge für Elite Dangerous

Ein kleines Fenster, das neben Elite Dangerous läuft und beim Erkunden hilft, vor allem bei der
Exobiologie. Es liest die Journal-Dateien, die Elite ohnehin schreibt, und fragt
[Spansh](https://spansh.co.uk) nach Planeten und Routen. Du musst nichts abtippen:
Position, Schiff und Carrier kennt das Tool aus dem Journal.

**Was es kann**

- **Exo-Route:** sucht Planeten mit guten Chancen auf Exobiologie rund um deine Position und
  berechnet eine kurze Route durch die Systeme mit mindestens zwei Kandidaten.
- **Ziel-Route:** der Spansh Galaxy Plotter ohne Website, mit deinem Schiff aus dem Journal
  (Neutronensterne, Tanken, FSD-Injektionen).
- **Carrier-Route:** der Spansh Fleet Carrier Router, mit Standort und Tritium deines Carriers.
- **Beim Fliegen:** Nach jedem Sprung liegt das nächste Ziel in der Zwischenablage. In der
  Galaxy Map reicht **Strg+V**.
- **Proben an Bord:** welche Proben du dabei und noch nicht verkauft hast.
- **Statistik:** Proben pro Stunde, Sprünge, Verkäufe und Credits pro Stunde je Session.
- **Koordinaten:** ein Pfeil über dem Spiel führt dich zu einem Punkt auf einem Planeten
  (z. B. Materialfundorte).
- **Karte:** die Route von oben mit deinem Fortschritt.

Alles läuft auf deinem Rechner. Nur für Routen werden Anfragen an Spansh geschickt (siehe
[Was an Spansh geht](#was-an-spansh-geht)).

---

## Installation (einmalig)

1. **Python installieren:** https://www.python.org/downloads/ → „Download Python 3.x“.
   Im Installer unten **„Add python.exe to PATH“** anhaken, dann „Install Now“.
   Weitere Pakete braucht das Tool nicht.
2. **Tool herunterladen:** Auf der GitHub-Seite oben rechts **„Code“ → „Download ZIP“** und
   die ZIP in einen Ordner deiner Wahl entpacken (z. B. `Dokumente\Exobiologie`).
   Wer Git nutzt: `git clone` geht genauso.
3. **Elite auf „Rahmenloses Fenster“ stellen** (Optionen → Grafik → Anzeigemodus), damit das
   Fenster über dem Spiel sichtbar bleibt. Im exklusiven Vollbild verschwindet es.

Gestartet wird mit **Doppelklick auf `gui.bat`** im entpackten Ordner. Elite vorher einmal
gestartet haben, sonst gibt es noch kein Journal. EDMC oder andere Programme sind nicht nötig.

**Updates kommen von selbst:** Beim Start schaut das Tool auf GitHub nach einer neueren
Version. Gibt es eine, fragt es kurz nach, lädt die geänderten Dateien und startet neu. Deine
Einstellungen, gemerkten Punkte und Routen bleiben erhalten. Abschalten oder von Hand suchen:
Einstellungen → „Programm“.

Windows fragt beim ersten Start evtl. nach („Der Computer wurde durch Windows geschützt“):
„Weitere Informationen“ → „Trotzdem ausführen“. Das kommt bei jeder heruntergeladenen
`.bat`-Datei.

---

## Erste Exo-Route in 3 Schritten

1. `gui.bat` starten. Unten rechts sind „Live“ und „Vordergrund“ schon an.
2. Reiter **„Einstellungen“** → oben **„Exo-Route“** → **„Route berechnen“**. Die Planeten kommen
   direkt von Spansh, rund um deine aktuelle Position. Die Route erscheint im Reiter „Route“.
3. Im Reiter **„Route“** einmal **„Nächstes System kopieren“**, in der Galaxy Map **Strg+V**,
   plotten, springen. Ab jetzt liegt nach jedem Sprung das nächste Ziel von selbst in der
   Zwischenablage.

In der Spalte „Body-Namen“ steht, welche Planeten im System interessant sind. Aufhören geht
jederzeit, der Fortschritt bleibt gespeichert. Die Kurzfassung steht auch in
[QUICKSTART.md](QUICKSTART.md).

---

## Die Reiter im Überblick

| Reiter | Wofür |
|---|---|
| Route | Flugansicht: die aktuelle Route als Tabelle, „Nächstes System kopieren“. Lässt sich schmal ziehen. |
| Karte | Die Route von oben mit Fortschritt. |
| Einstellungen | Routenart (Exo / Ziel / Carrier), Start, Ziel, Optionen, „Route berechnen“. |
| Proben an Bord | Analysierte, noch nicht verkaufte Proben, dazu die angefangene Probe. |
| Statistik | Sessions der letzten Tage mit Proben/h und Credits/h. |
| Koordinaten | Punkt auf einem Planeten anfliegen, mit Overlay über dem Spiel. |
| Meldungen | Alles, was bei der letzten Berechnung passiert ist (Fortschritt, Hinweise, Fehler). |

Unten rechts:
- **Live** (Standard an): Das Fenster liest das Journal mit. Proben, Fortschritt und
  Kopieren folgen dem Spiel.
- **Vordergrund** (Standard an): Das Fenster bleibt über Elite.
- **Dunkel:** dunkles Farbschema.

Solange Elite das aktive Fenster ist, geht die Maus durch das Tool hindurch. Sonst rutscht die
unsichtbare Maus beim Fliegen hinein. Zum Bedienen **Alt+Tab** oder das Fenster in der
Taskleiste anklicken. Abschalten: Einstellungen → „Fenster“.

Fehler erscheinen rot oben im Reiter „Route“. Die Details stehen im Reiter „Meldungen“.

---

## Exo-Route

Reiter „Einstellungen“ → „Exo-Route“.

**Quelle „Spansh-Suche online“** (Standard): Das Tool fragt die Spansh-Body-Suche direkt ab.
Referenz ist deine Position aus dem Journal, das klappt auch in Systemen, die Spansh nicht
kennt.
- **Eingebaute Filter:** High metal content world, dünne Atmosphäre (11 Arten),
  Schwerkraft ≤ 0,27 g.
- **Eigene Filter:** die Suche auf spansh.co.uk speichern und den Link bei „eigener Link“
  eintragen. Deren Referenzsystem wird durch deine Position ersetzt.
- **„max. Bodies“** (Standard 2000, höchstens 10.000) begrenzt die Treffer, die nächsten
  zuerst. Ist die Route zu lang, kleiner stellen. 2000 Bodies reichen in dünnen Gegenden gut
  1.400 ly weit.
- **„Nur vor Odyssey aktualisiert“:** nur Planeten, die seit Odyssey (Mai 2021) niemand
  aktualisiert hat. Dort ist die Chance auf Erstfunde größer.

**Quelle „Spansh-Export (CSV)“**: eine Body-Suche auf spansh.co.uk als CSV herunterladen.
- Beim Export die Spalten **X, Y, Z** mit auswählen.
- Die Datei kann im Downloads-Ordner bleiben, das Tool findet den neuesten Export selbst.
- Die CSV nicht in Excel öffnen und neu speichern, das macht sie kaputt.
- Für Korridor-Routen zu fernen Zielen ist der Export besser, weil die Online-Suche nur die
  nächsten Treffer liefert.

**Weitere Einstellungen**
- **Start:** aktuelle Position (Standard), ein Systemname oder Koordinaten.
- **Min. Bodies pro System:** Standard 2.
- **Alle Ziele:** kürzeste Route durch alles.
- **Korridor Richtung …:** nur Systeme auf dem Weg zu einem Ziel (Colonia, Sagittarius A*,
  Beagle Point, Sol oder eigene Koordinaten), in Flugrichtung sortiert. „max. seitlich“
  begrenzt den Abstand zur Linie.
- **Besuchte Systeme auslassen:** Systeme, in denen du in den letzten N Tagen warst.
- **Ausgabedatei:** Standard `route.csv`.

Statusspalte der Tabelle: ✓ besucht, ● hier, ► nächstes Ziel. Springst du neben die Route
(z. B. zum Tanken), bleibt der Fortschritt stehen, und das geplante Ziel wird noch einmal
kopiert.

## Ziel-Route (Galaxy Plotter)

Reiter „Einstellungen“ → „Ziel-Route (Plotter)“. Ziel eintragen: Systemname, ein bekanntes
Ziel aus der Liste oder Koordinaten `X / Y / Z`. Dann „Route berechnen“.

- **Schiff:** kommt aus dem Journal, genauer aus dem `Loadout`, das Elite beim Einsteigen und
  Ausrüsten schreibt (FSD mit Engineering, Tank, Gewicht, Guardian-Booster). Die Sprungweite
  steht daneben und sollte zu der im Spiel passen. Nach einem Schiffswechsel „Neu lesen“; im
  Live-Modus passiert das von selbst.
- **Optionen wie auf der Website:** Standard sind Neutronensterne nutzen und an jedem
  Scoop-Stern tanken. FSD-Injektionen und Sekundärsterne meiden sind aus, Algorithmus
  „Optimistic“.
- **„Schon aufgeladen“** folgt dem Journal: Nach dem Strahl eines Neutronensterns ist der
  Haken an, der nächste Sprung nimmt ihn weg. Von Hand umschalten geht auch.
- **Unbekanntes System:** Kennt Spansh das Start- oder Zielsystem nicht (frisch entdeckt),
  beginnt bzw. endet die Route beim nächsten bekannten System. Dein System steht dann als
  eigene Zeile davor bzw. dahinter („nicht bei Spansh“).

Spansh rechnet einige Sekunden bis Minuten. Die Route landet in `route_plotter.csv`. Die
Spalte „Hinweis“ zeigt Neutronensterne, Injektionen und Tankstopps.

## Carrier-Route

Reiter „Einstellungen“ → „Carrier-Route“. Ziel eintragen, mehrere mit `;` trennen; sie werden
der Reihe nach angeflogen.

- **Start:** der Standort deines Carriers aus dem Journal (oder ein eingetragenes System).
- **Tritium im Tank und belegter Platz:** kommen aus dem Journal. Elite schreibt sie, wenn du
  im Spiel die **Carrier-Verwaltung öffnest**. Darunter steht, von wann die Werte sind.
- **Tritium im Markt:** selbst eintragen. Das steht nicht im Journal.
- **„Tritiumbedarf berechnen“:** Spansh rechnet aus, wie viel du im Tank brauchst.
- **Fleet Carrier oder Squadron Carrier** auswählbar.

Die Spalte „Hinweis“ zählt den Tank Sprung für Sprung herunter. Reicht er für den nächsten
Sprung nicht, steht dort „auf 1000 t nachtanken“. Elite füllt den Tank nicht von selbst aus
dem Markt. Oben steht, wie viel Tritium die ganze Route braucht und ob Tank und Markt reichen.
Bist du an Bord, folgt das Kopieren den Carrier-Sprüngen. Die Route landet in
`route_carrier.csv`.

## Proben an Bord und Statistik

**Proben an Bord** zählt alle Journals zusammen:
- Analyse = Probe dazu
- Verkauf bei Vista Genomics = weg
- Tod = alles weg

Angezeigt werden die Anzahl pro Art, eine Liste mit Uhrzeit und Planet und die angefangene
Probe (1/3, 2/3).

**Statistik** wertet jede Session aus (eine Journal-Datei = eine Session):
- aktive Zeit (Pausen über 10 Minuten zählen nicht)
- Sprünge und Distanz
- Proben pro Art und Proben pro Stunde
- Verkäufe mit Bonus
- am Ende eine Summe mit Credits pro Stunde

## Koordinaten auf einem Planeten anfliegen

Reiter „Koordinaten“: „Breite, Länge“ eingeben (oder „Einfügen“ aus der Zwischenablage) und
„Setzen“, oder einen Punkt aus der Liste doppelklicken. Die Liste enthält eingebaute
Materialfundorte und eigene Punkte („Position merken …“). Punkte auf deinem aktuellen Planeten
stehen fett oben.

**„Overlay über dem Spiel“** zeigt einen Pfeil (oben = geradeaus), Entfernung, Kurs,
Sinkwinkel und eine geschätzte Ankunftszeit.
- Mausklicks gehen durch das Overlay hindurch.
- Verschieben: „Overlay verschieben“ anhaken, ziehen, Haken wieder raus.
- Elite schreibt keine Geschwindigkeit. Die Ankunftszeit kommt daraus, wie schnell die
  Entfernung zuletzt geschrumpft ist. Beim Abbremsen dauert es also länger, als angezeigt.

## Karte

Draufsicht der Route (oben = Richtung Sagittarius A*):
- grün = Start, grau = besucht, orange = hier, rot = nächstes Ziel
- Mausrad zoomt, Ziehen verschiebt, Doppelklick zeigt wieder alles.
- Klick auf einen Punkt markiert die Zeile in der Tabelle.

---

## Was an Spansh und GitHub geht

Spansh hat keine offizielle Schnittstelle. Das Tool nutzt dieselben Anfragen wie die Website.
Gesendet wird nur, was die jeweilige Route braucht:

- **Exo-Route:** deine Position (Koordinaten) und die Filter
- **Ziel-Route:** Start, Ziel und die Sprungwerte des FSD. Schiffsname und Kennung werden
  nicht gesendet.
- **Carrier-Route:** Start, Ziel(e), belegter Platz und Tritium

Für Updates fragt das Tool beim Start GitHub nach der neuesten Version des Projekts und lädt sie
bei Bedarf herunter. Dabei wird nichts über dich gesendet. Jede Datei wird vor dem Ersetzen gegen
die Prüfsumme von GitHub geprüft.

Commander-Name, Proben, Statistik und gemerkte Punkte bleiben auf deinem Rechner. Ändert
Spansh etwas an der Website, kommt eine `FEHLER`-Meldung. Dann bitte melden.

## Fehlerbilder

| Meldung / Symptom | Ursache | Lösung |
|---|---|---|
| `gui.bat` meldet „Python wurde nicht gefunden“ | Python fehlt oder ist nicht im PATH | Python installieren, „Add python.exe to PATH“ anhaken |
| Fenster ist im Spiel nicht zu sehen | Elite läuft im exklusiven Vollbild | Anzeigemodus „Rahmenloses Fenster“ |
| „Position nicht aus Journal lesbar“ | Elite noch nie gestartet, oder Journals woanders | Elite einmal starten; sonst Start als System eingeben |
| „Startsystem … ist Spansh nicht bekannt“ | Eingetipptes System frisch entdeckt oder vertippt | Start „Aktuelle Position“ |
| „Zielsystem ist Spansh nicht bekannt“ | Tippfehler im Ziel | Schreibweise prüfen, oder Koordinaten `X / Y / Z` eingeben |
| Spansh nicht erreichbar / HTTP-Fehler | Internet weg oder Spansh überlastet | Später erneut versuchen |
| „… hat keine Spalten X, Y, Z“ | CSV-Export ohne Koordinaten | In Spansh X, Y, Z mit auswählen oder „Spansh-Suche online“ |
| „Kein Spansh-Bodysuche-Export gefunden“ | Keine Body-Suche-CSV in Downloads/Projektordner | Export herunterladen oder Quelle „Spansh-Suche online“ |
| Carrier-Werte fehlen oder sind alt | Carrier-Verwaltung seit Langem nicht geöffnet | Im Spiel kurz öffnen, dann „Neu lesen“ |
| „Update: Projekt auf GitHub nicht gefunden“ | Projekt ist auf GitHub (noch) privat | Nichts zu tun, das Tool läuft normal weiter; oder Updates in den Einstellungen abschalten |
| Maus lässt sich im Tool nicht bedienen | Elite ist das aktive Fenster | Alt+Tab, oder Einstellungen → „Fenster“ abschalten |

---

## Für Fortgeschrittene

### Terminal-Befehle

Die Exo-Route, die Proben und die Statistik gibt es auch ohne Oberfläche:

```powershell
python optimizer.py --spansh             # Exo-Route online
python optimizer.py                      # neuester CSV-Export + Position aus dem Journal
python optimizer.py --ohne-besuchte 30   # Systeme der letzten 30 Tage auslassen
python optimizer.py --ziel Colonia --korridor 300 --out route_korridor.csv
python onhand.py --no-pause              # Proben an Bord
python stats.py --days 30                # Statistik der letzten 30 Tage
```

Weitere Optionen von `optimizer.py` (alle mit `--help`):
- `body1.csv`: ein bestimmter Export (sonst der neueste aus Downloads/Projektordner)
- `--start "Systemname"`: in Anführungszeichen, wegen der Leerzeichen
- `--start-coords X Y Z`: wenn Spansh das Startsystem nicht kennt
- `--min-bodies 3`: Mindestzahl Planeten pro System (Standard 2)
- `--ziel NAME`: Korridor zu einem bekannten Ziel (`Sagittarius A*`, `Colonia`, `Beagle Point`, `Sol`)
- `--ziel-coords X Y Z`: Korridor zu eigenen Koordinaten
- `--korridor LY`: Breite des Korridors
- `--spansh "<Link>"`: eigene gespeicherte Spansh-Suche
- `--max-bodies N`: Anzahl der Treffer begrenzen
- `--vor-odyssey`: nur vor Odyssey aktualisierte Planeten
- `--out route.txt`: nur eine Namensliste statt CSV

Andere Journal-Ordner: Umgebungsvariable `ED_JOURNAL_DIR` setzen.

### Route im EDMC-Plugin SpanshRouter

`route.csv` hat das Format, das das EDMC-Plugin
[SpanshRouter (norohind-Fork)](https://github.com/norohind/EDMC_SpanshRouter) importiert. Wer lieber
damit fliegt: in EDMC beim Plugin „Import CSV“ → **`route.csv`**, nicht den rohen
Spansh-Export. Nicht gleichzeitig mit dem Live-Kopieren der Oberfläche nutzen, sonst kopieren
beide. Steht man beim Import noch im Startsystem, aktualisiert das Plugin den nächsten
Wegpunkt erst nach einem Relog.

### Dateien

| Datei | Zweck |
|---|---|
| `gui.bat` | Starter (Doppelklick), startet `gui.py` ohne Konsolenfenster |
| `gui.py` | Die Oberfläche |
| `exobio_core.py` | Die gesamte Logik (nur Python-Standardbibliothek) |
| `optimizer.py`, `onhand.py`, `stats.py` | Terminal-Befehle (siehe oben) |
| `tests/` | Automatische Tests mit erfundenen Daten: `python -m unittest discover tests` |
| `README.md`, `QUICKSTART.md` | Anleitungen |
| `LICENSE` | MIT-Lizenz |

Diese Dateien entstehen beim Benutzen im Ordner und bleiben auf deinem Rechner:

| Datei | Inhalt |
|---|---|
| `gui_settings.json` | Letzte Eingaben, Fenstergröße, gemerkte Punkte (Löschen setzt alles zurück) |
| `route.csv` | Exo-Route (auch für SpanshRouter) |
| `route_plotter.csv`, `route_carrier.csv` | Ziel-Route und Carrier-Route |
| `*_coords.json` | Koordinaten der Route für die Karte |
| `route_HHMMSS.csv` | Ausweichdatei, wenn `route.csv` gerade gesperrt ist (z. B. in Excel offen) |

### Grenzen

- Die Exo-Route (Nearest Neighbor + 2-opt) ist gut, aber nicht perfekt optimal. Ab rund
  1.500 Systemen wird die Berechnung spürbar langsam.
- „Min. Bodies“ zählt nur die Treffer der Spansh-Suche. Die Route ist also nur so gut wie die
  Filter.
- Die Exo-Route prüft die Sprungweite nicht. Weite Abstände zwischen zwei Systemen plottet das
  Spiel mit Zwischensprüngen.

## Lizenz

MIT-Lizenz, siehe [LICENSE](LICENSE). Kurz: Jeder darf das Tool nutzen, ändern und
weitergeben, solange der Lizenzhinweis erhalten bleibt. Keine Gewähr.

Elite Dangerous ist eine Marke von Frontier Developments. Dieses Tool ist ein Fan-Projekt und
steht in keiner Verbindung zu Frontier oder Spansh.
