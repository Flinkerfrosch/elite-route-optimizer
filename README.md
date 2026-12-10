# Elite Dangerous Exobiologie-Routenplaner — Anleitung

Stand: Dezember 2026. Workflow: Oberfläche `gui.bat` (Spansh-Suche online → Route → Live
fliegen mit automatischem Kopieren). Alternativ: Spansh-Export → `optimizer.py` → EDMC
SpanshRouter-Plugin.

**Was das Tool macht:** Holt passende Planeten aus der Spansh-Bodysuche (online oder als
CSV-Export), filtert Systeme mit mindestens 2 Kandidaten-Planeten, berechnet eine kurze Route
ab deiner Position (Nearest Neighbor + 2-opt) und zeigt sie an bzw. schreibt sie als
Wegpunktliste (`route.csv`, auch für das EDMC-Plugin SpanshRouter).

---

## Voraussetzungen (einmalig eingerichtet)

- Python 3 (keine Zusatzpakete nötig)
- EDMC (Elite Dangerous Market Connector), Installer x64 von
  https://github.com/EDCD/EDMarketConnector/releases
- SpanshRouter-Plugin, **norohind-Fork** (die alten Releases des Original-Repos sind
  mit aktuellem EDMC inkompatibel): https://github.com/norohind/EDMC_SpanshRouter
  - Installation: EDMC → Einstellungen → Plugins → „Öffnen" → Ordner `SpanshRouter`
    anlegen → ZIP-Inhalt so hineinkopieren, dass `load.py` direkt darin liegt
    (kein verschachtelter Unterordner!) → EDMC neu starten

---

## Schritt 1: Spansh-Suche und Export

**Ohne Export (empfohlen):** Die Oberfläche (Quelle „Spansh-Suche online“) bzw.
`python optimizer.py --spansh` fragen die Spansh-Body-Suche direkt ab. Referenz ist immer
deine Position aus dem Journal (als Koordinaten, klappt also auch in Systemen, die Spansh nicht
kennt); X/Y/Z-Spalten auswählen entfällt. Eingebaute Filter: High metal content world, dünne
Atmosphäre (11 Arten), Gravitation ≤ 0,27 g. Andere Filter: Suche auf spansh.co.uk speichern
und den Link angeben (`--spansh "<Link>"` bzw. Feld „eigener Link“); deren Referenzsystem wird
ersetzt. `--max-bodies N` (Standard 2000, höchstens 10.000) begrenzt die Treffer, die nächsten
zuerst; 2000 Bodies reichen in dünnen Gegenden gut 1.400 ly weit. Haken „Nur vor Odyssey
aktualisiert“ bzw. `--vor-odyssey` (Standard aus): nur Bodies, die Spansh zuletzt bis 18.05.2021
aktualisiert hat, einen Tag vor dem PC-Release von Odyssey (19.05.2021); ein Datumsfilter einer
gespeicherten Suche wird dann ersetzt. Spansh hat keine offizielle
API: Ändert Spansh etwas, kommt eine FEHLER-Meldung, und der Export-Weg unten bleibt.
Für Korridor-Routen zu fernen Zielen ist der Export besser (online kommen nur die nächsten Treffer).

**Mit Export:**

1. https://spansh.co.uk → Bodies (Body-Suche)
2. Suchkriterien setzen (Atmosphäre, Landbarkeit, ggf. „nicht entdeckt" für First Footfall),
   Referenzsystem = aktuelle Position
3. **Vor dem Download die Spaltenauswahl prüfen: X, Y, Z (Koordinaten) müssen dabei sein.**
   Ohne Koordinaten bricht das Tool mit einer Meldung ab (mit „Spansh-Suche online“ kommen
   die Koordinaten automatisch).
4. CSV herunterladen und **unverändert** ins Projektverzeichnis legen.
   **Nicht** in Excel öffnen und neu speichern, **nicht** über die Zwischenablage in eine
   Datei einfügen — beides erzeugt kaputte, doppelt kodierte CSVs. Das Skript erkennt
   und entpackt Doppel-Kodierung zwar automatisch (Meldung: „HINWEIS: Doppelt kodiertes
   CSV erkannt"), aber beschädigte Zahlenwerte kann es nicht reparieren.

## Schritt 2: Route berechnen

**Mit Oberfläche: Doppelklick auf `gui.bat`.** Reiter „Einstellungen“: Quelle „Spansh-Suche
online“ (Standard) oder „Spansh-Export (CSV)“; Export und Position werden automatisch gefunden,
Start, Ziele und Ausgabe wie unten per Klick. „Route berechnen“ (in den Einstellungen oder oben
im Reiter „Route“) schreibt `route.csv` und zeigt die Route im Reiter „Route“ als Tabelle; der
Reiter ist die schlanke Flugansicht und lässt sich schmal ziehen. „Nächstes System kopieren“
legt bei jedem Klick das nächste Ziel in die Zwischenablage, Doppelklick auf eine Zeile kopiert genau dieses System.
„Route laden …“ zeigt eine vorhandene `route.csv` an. Die Reiter „Proben an Bord“ und
„Statistik“ entsprechen `onhand.py` und `stats.py`.

**Live** (Haken unten rechts, Standard an): Das Fenster liest das Journal mit. Nach jedem Sprung
wird das aktuelle System in der Route markiert (✓ besucht, ● hier, ► nächstes Ziel), und
„Nächstes System kopieren“ liefert das Ziel danach. Ein Sprung neben die Route (z. B. zum Tanken)
ändert nichts. Proben an Bord und die angefangene Probe aktualisieren sich bei jedem Scan und
Verkauf von selbst; die Statistik bleibt beim Knopf „Aktualisieren“.

Fehler erscheinen rot oben im Reiter „Route“; alle Meldungen der letzten Berechnung
(Spansh-Fortschritt, Hinweise, Fehler) stehen im Reiter „Meldungen“. „Immer im Vordergrund“
(unten rechts, Standard an) hält das Fenster über Elite im rahmenlosen Fenstermodus. Solange
Elite vorne ist, geht die Maus durch das Fenster hindurch (Einstellungen → „Fenster“, Standard
an): Die unsichtbare Maus rutscht beim Fliegen sonst ins Fenster. Zum Bedienen Alt+Tab oder das
Fenster in der Taskleiste anklicken. Der Haken „Dunkel“ schaltet auf ein dunkles Farbschema
(bleibt gespeichert).

Ohne Oberfläche (Terminal): `python optimizer.py` ohne Argumente.
Dann wird der neueste Spansh-Export gesucht (Downloads + Projektordner) und die aktuelle
Position aus den Elite-Journals gelesen. Manuell geht weiterhin:

```powershell
cd <Projektverzeichnis>
python optimizer.py body1.csv --start "Prooe Flyi HO-W c3-116" --out route.csv
```

- `body1.csv` — Dateiname des Spansh-Exports (optional, leer = automatisch)
- `--start` — Name des aktuellen Systems, **in Anführungszeichen** (Leerzeichen!);
  optional, leer = Position aus dem Journal
- `--out route.csv` — Endung `.csv` = Format für das EDMC-Plugin.
  Endung `.txt` = nur eine Namensliste zum manuellen Kopieren (vom Plugin NICHT lesbar)
- Optional `--min-bodies 3` — nur Systeme mit ≥ 3 Kandidaten (Standard: 2)
- Optional `--start-coords X Y Z` — falls Spansh das Startsystem nicht kennt
  (Koordinaten stehen im Spiel in der Galaxy Map)
- Optional `--ohne-besuchte TAGE` — Systeme auslassen, in denen du in den letzten TAGE Tagen
  warst (laut Elite-Journals, alle Commander des Rechners). Die Ausgabe meldet
  „Davon kuerzlich besucht und ausgeschlossen: N“.

Neben `route.csv` entsteht `route_coords.json` (Koordinaten für die Routenkarte der
geplanten GUI). `route.csv` selbst bleibt im gewohnten Format.

**Ausgabe kontrollieren, bevor du weitermachst:**

- Erste Zeile muss „Koordinaten in CSV: **ja**" melden. Bei „nein" → zurück zu Schritt 1,
  Export war ohne X/Y/Z.
- „Systeme mit >= 2 Bodies: N" — merk dir N. Das Plugin muss später N+1 Wegpunkte zeigen.
- Route beginnt mit deinem Startsystem an Position 0.
- Hinter jedem System stehen die Körper-Kurznamen (z. B. `-> A 2, B 1`); dieselben
  stehen in `route.csv` in der Spalte **`Body Names`**.
- Ist `route.csv` gesperrt (z. B. noch in Excel offen), schreibt das Skript nach
  `route_HHMMSS.csv` und meldet das — dann diese Datei importieren.

### Varianten

- `--min-bodies 1` — auch Systeme mit nur 1 Kandidaten
- `--spansh` — ohne Export, Bodies online bei Spansh suchen (siehe Schritt 1)
- `--spansh --vor-odyssey` — dabei nur Bodies, zuletzt vor Odyssey aktualisiert (bis 18.05.2021)

**Korridor-Modus:** Statt einer Rundroute werden nur Ziele entlang der Linie
Start → Ziel genommen und in Flugrichtung sortiert (danach 2-opt).
- `--ziel NAME` — bekanntes Ziel: `Sagittarius A*`, `Colonia`, `Beagle Point`, `Sol`
- `--ziel-coords X Y Z` — beliebiges Ziel mit Koordinaten aus der Galaxy Map
- `--korridor LY` — max. seitlicher Abstand zur Linie (ohne Angabe: alles zwischen Start und Ziel)

```powershell
python optimizer.py --ziel Colonia --korridor 300 --out route_korridor.csv
```

## Schritt 3: Fliegen mit der Oberfläche (SpanshRouter nicht nötig)

Das Fenster (`gui.bat`) offen lassen, Haken „Live“ und „Nach Sprung automatisch kopieren“
an (beides Standard). Vor dem ersten Sprung einmal „Nächstes System kopieren“, dann in der
Galaxy Map Strg+V → plotten → springen. Nach jedem Sprung auf ein System der Route liegt das
nächste Ziel automatisch in der Zwischenablage. Nach einem Sprung neben die Route (Tankstopp)
wird das geplante Ziel noch einmal kopiert; am letzten System meldet die Statusleiste
„Ende der Route erreicht“. EDMC wird dafür nicht gebraucht (das Fenster liest die
Journal-Dateien selbst), stört aber auch nicht.

**Alternative: Route in SpanshRouter (EDMC-Plugin) laden** — falls du ohne die Oberfläche
fliegen willst. Nicht beides gleichzeitig nutzen, sonst kopieren beide.

1. EDMC starten (muss während der gesamten Spielsession laufen)
2. Im SpanshRouter-Bereich: CSV-Import → **`route.csv`** auswählen
   - **NICHT `body1.csv`** — das ist der rohe Spansh-Export. Woran du die Verwechslung
     erkennst: Das Plugin zeigt dann die volle Systemanzahl (z. B. 370) statt der
     gefilterten Route (z. B. 106), und die Reihenfolge ist nach Entfernung sortiert
     statt als Route.
3. Kontrolle: Wegpunktanzahl = gefilterte Systeme + 1, erster Wegpunkt = Ziel Nr. 1
   aus der Skriptausgabe (nicht dein Startsystem).
4. **Bekannte Falle:** Stehst du beim Import noch im Startsystem der Route, aktualisiert
   sich der „next waypoint" nicht. Lösung: einmal ins Hauptmenü ausloggen und wieder
   einloggen, EDMC dabei laufen lassen.

## Schritt 4: Fliegen mit SpanshRouter (nur bei der Alternative aus Schritt 3)

1. Galaxy Map → Suchfeld → **Strg+V** → Enter → Route plotten → springen
2. Bei Erreichen eines Wegpunkts legt das Plugin automatisch den nächsten ins Clipboard
   → nur noch Schritt 1 wiederholen
3. Clipboard leer/überschrieben? → Button „Next waypoint" im Plugin kopiert erneut
4. Session beenden ist jederzeit ok: Das Plugin speichert den Fortschritt und macht
   beim nächsten EDMC-Start am richtigen Wegpunkt weiter. Die Route ist ein offener
   Pfad — Abbrechen kostet keinen „Rückweg".

---

## Fehlerbilder und Ursachen (alle schon passiert)

| Symptom | Ursache | Lösung |
|---|---|---|
| Falsches Startsystem / Position nicht gefunden | Journal veraltet oder nicht lesbar | Systemname mit `--start "..."` angeben (sonst optional) |
| `FEHLER: CSV-Datei nicht gefunden: …` | Dateiname/Pfad beim Aufruf vertippt | Namen prüfen oder ohne Dateinamen starten (automatische Suche) |
| `FEHLER: Kein Spansh-Bodysuche-Export gefunden` | Keine Bodysuche-CSV in Downloads/Projektordner (Routenplaner-Exporte werden übersprungen) | Export der Spansh-**Body**-Suche herunterladen oder Datei als Argument angeben |
| `HINWEIS: 'route.csv' ist gesperrt` | Datei noch in Excel o. ä. offen | Route steht in `route_HHMMSS.csv` — die importieren oder Excel schließen |
| `--start` schluckt den CSV-Namen | Argumentreihenfolge: `--start body1.csv` geschrieben | CSV ist Positionsargument, `--start` bekommt den Systemnamen |
| `FEHLER: Keine System-Spalte gefunden` + Header als ein einziger String | CSV doppelt kodiert (Excel/Copy-Paste) | Aktuelle Skriptversion entpackt automatisch; besser: Original-Download verwenden |
| `FEHLER: … hat keine Spalten X, Y, Z` | Export ohne Koordinaten-Spalten | In Spansh X, Y, Z mit auswählen und neu exportieren, oder „Spansh-Suche online“ |
| `Startsystem '…' ist Spansh nicht bekannt` | Eingetipptes Startsystem frisch entdeckt oder vertippt | Start „Aktuelle Position“ oder `--start-coords X Y Z` aus der Galaxy Map |
| Plugin zeigt unsortierte Riesenliste | Falsche Datei importiert (`body1.csv` statt `route.csv`) | `route.csv` importieren, Wegpunktanzahl kontrollieren |
| Plugin zeigt Wegpunkt nicht an nach Import | Import im Startsystem der Route | Relog (Hauptmenü und zurück) bei laufendem EDMC |
| Plugin lädt gar nicht | `load.py` liegt in verschachteltem Unterordner | Dateien direkt in den `SpanshRouter`-Ordner |

## Dateien im Projekt

| Datei | Zweck |
|---|---|
| `gui.py` / `gui.bat` | Oberfläche: Exo-Route, Ziel-Route (Galaxy Plotter) und Carrier-Route berechnen/laden, Karte, Systeme kopieren, Proben, Statistik, Koordinaten-Navigation mit Overlay (Doppelklick auf `gui.bat`) |
| `gui_settings.json` | Letzte Eingaben, Fenstergröße und eigene gemerkte Punkte der Oberfläche; Löschen entfernt auch die gemerkten Punkte |
| `optimizer.py` | Das Skript (Filter + Routing + Export) |
| `exobio_core.py` | Gemeinsame Logik aller Skripte (und der geplanten GUI); muss neben den Skripten liegen |
| `tests/` | Automatische Tests mit erfundenen Daten: `python -m unittest discover tests` |
| `pyrightconfig.json` | Prüft den Code gegen Python 3.13 (die Version, die EDMC mitbringt) |
| `QUICKSTART.md` | Kurzanleitung |
| `body1.csv` (o. ä.) | Roher Spansh-Export — Input, niemals ins Plugin laden |
| `route.csv` | Berechnete Route — DAS ist die Plugin-Importdatei |
| `route_plotter.csv` | Ziel-Route aus dem Galaxy Plotter (nur in der Oberfläche) |
| `route_carrier.csv` | Carrier-Route (nur in der Oberfläche) |
| `route_HHMMSS.csv` | Ausweichdatei, wenn `route.csv` gesperrt ist |
| `route.txt` | Namensliste für manuelles Kopieren (optional) |
| `route_coords.json` (bzw. `<Routendatei>_coords.json`) | Koordinaten der Route für die Kartenansicht; nicht ins Plugin laden |
| `edsm_cache.json` | Überbleibsel älterer Versionen (EDSM wird nicht mehr genutzt); kann gelöscht werden |
| `onhand.py` | Proben dabei im Terminal (in der Oberfläche: Reiter „Proben an Bord“) |
| `stats.py` | Session-Statistik im Terminal (in der Oberfläche: Reiter „Statistik“) |

Ohne Oberfläche laufen die Skripte nur noch im Terminal (`python …`); die früheren
Doppelklick-Starter `route*.bat`, `onhand.bat`, `stats.bat` gibt es nicht mehr.

## Proben-Übersicht: `onhand.py`

In der Oberfläche: Reiter „Proben an Bord“. Im Terminal: `python onhand.py --no-pause`
(Doppelklick auf `onhand.py` geht auch; das Fenster bleibt offen, bis du Enter drückst).

Zeigt die fertig analysierten, noch nicht verkauften Proben: Anzahl pro Art/Variante,
Liste mit Uhrzeit (Ortszeit) und Körper, plus eine angefangene Probe (1/3, 2/3).
Liest alle Journals: Analyse = dazu, Verkauf bei Vista Genomics = weg, Tod = alles weg.

## Karte (Reiter „Karte“)

Draufsicht der Route (X/Z, oben = Richtung Sagittarius A*): grün der Start, grau besucht,
orange das aktuelle System, rot das nächste Ziel; der Ring zeigt die markierte Tabellenzeile.
Mausrad zoomt, Ziehen verschiebt, Doppelklick zeigt wieder alles. Mausover zeigt den
Systemnamen, ein Klick auf einen Punkt markiert die Zeile in der Tabelle. Bei einer
Korridor-Route zeigt die gestrichelte Linie die Richtung zum Ziel.
Die Koordinaten kommen aus `<Routendatei>_coords.json`, die beim Berechnen geschrieben wird;
fehlt sie (ältere Route), sagt die Karte das, und „Route berechnen“ legt sie an.

## Ziel-Route mit dem Galaxy Plotter (Reiter „Einstellungen“ → „Ziel-Route“)

Der Spansh Galaxy Plotter ohne Website: oben auf „Ziel-Route (Galaxy Plotter)“ umschalten,
Ziel eintragen (Systemname, ein bekanntes Ziel aus der Liste oder Koordinaten `X / Y / Z`),
„Route berechnen“.
Start ist die aktuelle Position aus dem Journal oder ein eingetragenes System.

Das Schiff muss nicht eingegeben werden: Elite schreibt beim Einsteigen und Ausrüsten ein
`Loadout` ins Journal (FSD mit Engineering, Tank, Leergewicht, Guardian-Booster). Daraus
entsteht die Sprungweite; sie steht unter „Schiff (aus dem Journal)“ und sollte zur
Sprungweite im Spiel passen. „Neu lesen“ nach einem Schiffswechsel (im Live-Modus geschieht das
von selbst). Schiffsname und Kennung werden nicht an Spansh geschickt.

Optionen wie auf der Website, Standard wie dort üblich: Neutronensterne nutzen (Supercharge) und
an jedem Scoop-Stern tanken an, FSD-Injektionen (immer / nur wenn nötig) und Sekundärsterne
meiden aus, Algorithmus „Optimistic“; Fracht und Reservetank 0. „Schon aufgeladen“ folgt dem
Journal: Nach dem Auftanken im Strahl eines Neutronensterns (Ereignis `JetConeBoost`) ist der Haken
an, der nächste Sprung nimmt ihn wieder weg. Der Haken lässt sich auch von Hand setzen. Spansh rechnet im Hintergrund,
das dauert Sekunden bis Minuten; der Fortschritt steht im Reiter „Meldungen“.

Kennt Spansh das Startsystem nicht (z. B. gerade erst entdeckt), plottet das Tool ab dem
nächstgelegenen System, das Spansh kennt (ohne Filter, über die Koordinaten aus dem Journal), und
setzt dein System als Zeile 0 davor (Hinweis „nicht bei Spansh“). Beim Ziel genauso: Die Route
endet beim nächsten bekannten System, das echte Ziel steht als letzte Zeile dahinter. Dafür
braucht das Tool die Koordinaten des Ziels: als Eingabe `X / Y / Z` (für exotische Ziele), aus
deinen Journals (falls du schon dort warst) oder aus der Liste der bekannten Ziele. Ohne
Koordinaten bleibt es bei der Meldung „Zielsystem ist Spansh nicht bekannt“ (meist ein Tippfehler).

Die Route landet in `route_plotter.csv` (eigene Datei, die Exo-`route.csv` bleibt erhalten) und
erscheint im Reiter Route; die Spalte „Hinweis“ zeigt Neutronenstern, FSD-Injektion und
Tankstopps. Live-Fortschritt und automatisches Kopieren funktionieren wie bei der Exo-Route.
Ein Terminal-Befehl dafür fehlt (noch).

## Carrier-Route (Reiter „Einstellungen“ → „Carrier-Route“)

Der Spansh Fleet Carrier Router ohne Website. Start ist der Standort deines Carriers aus dem
Journal (oder ein eingetragenes System), Ziel ein System; mehrere Ziele mit `;` trennen, sie
werden der Reihe nach angeflogen.

Tritium im Tank und belegter Platz (Ladung, Crew, Module) kommen aus dem Journal: Elite schreibt
sie, wenn du im Spiel die Carrier-Verwaltung öffnest. Darunter steht, von wann die Werte sind;
nach Sprüngen ist weniger im Tank, dann die Verwaltung kurz öffnen oder die Zahl eintragen.
Tritium im Markt (Laderaum) bitte selbst eintragen: Wie viel davon im Carrier liegt, steht nicht im
Journal (Handelsaufträge anderer Spieler tauchen dort nicht auf). „Tritiumbedarf berechnen“ lässt
Spansh ausrechnen, wie viel Tritium du im Tank brauchst.
Auswahl Fleet Carrier oder Squadron Carrier (Geschwader-Carrier).

Die Route landet in `route_carrier.csv`. Die Spalte „Hinweis“ zählt den Tank ab deinem Stand
Sprung für Sprung herunter (mit Verbrauch). Elite füllt den Tank nicht von selbst aus dem Markt:
Reicht der Tank für den nächsten Sprung nicht mehr, steht dort „auf 1000 t nachtanken“, danach
geht es ab 1000 t weiter. Oben steht das Tritium für die ganze Route, verglichen mit Tank und
Markt („reicht“ oder „fehlen … t“). Bist du an Bord, folgen Fortschritt und automatisches Kopieren
den Carrier-Sprüngen wie bei den anderen Routen.

## Koordinaten auf einem Planeten anfliegen (Reiter „Koordinaten“)

Für exakte Punkte auf einem Planeten, z. B. Materialfundorte. Ziel als „Breite, Länge“
eingeben (oder „Einfügen“ aus der Zwischenablage, Komma oder Punkt als Dezimalzeichen) oder
in der Liste doppelklicken. Die Liste enthält eingebaute Materialfundorte und eigene Punkte
(„Position merken …“ speichert die aktuelle Stelle); Punkte auf dem aktuellen Planeten stehen
fett oben.

Das Fenster liest dafür `Status.json` im Journal-Ordner (Breite, Länge, Höhe, Kurs,
Planetenradius) und zeigt Entfernung, Kurs (wie der Kompass im Spiel), wie weit nach
links/rechts zu drehen ist, den Sinkwinkel und eine geschätzte Ankunftszeit. Elite schreibt keine
Geschwindigkeit; die Ankunftszeit kommt daraus, wie schnell die Entfernung in den letzten
Sekunden geschrumpft ist, und verschwindet, wenn du dich nicht näherst.

„Overlay über dem Spiel“ öffnet ein durchsichtiges Fenster mit Pfeil (zeigt in Flugrichtung
= geradeaus), Entfernung, Kurs und Ankunftszeit. Mausklicks gehen hindurch. Zum Verschieben
„Overlay verschieben“ anhaken, ziehen, Haken wieder raus; die Position bleibt gespeichert.
Funktioniert im rahmenlosen Fenstermodus, nicht im exklusiven Vollbild.

## Session-Statistik: `stats.py`

In der Oberfläche: Reiter „Statistik“. Im Terminal: `python stats.py`. Wertet die Journals
der letzten 7 Tage aus, pro Session: aktive Zeit (Lücken > 10 min zählen als AFK),
Sprünge, Distanz, abgeschlossene Proben pro Art, Proben/h, Verkäufe mit Basis/Bonus;
am Ende eine Summe mit Credits/h. Anderer Zeitraum: `--days 30`.

## Grenzen des Tools

- Nearest Neighbor + 2-opt liefert gute, aber nicht optimale Routen. Bei > ~1500
  Systemen nach Filter wird 2-opt spürbar langsam (O(n²) pro Durchlauf).
- Der „min. 2 Bodies"-Filter zählt Zeilen pro System im Spansh-Export — er ist also
  nur so gut wie die Suchkriterien in Spansh.
- Sprungreichweite wird nicht geprüft: Einzelne Wegpunktabstände können über der
  FSD-Reichweite liegen; das Spiel plottet dann Zwischensprünge (normal), oder die
  Strecke ist ohne Neutron-Boost/Jumponium nicht machbar (bei Distanzen > ~300 ly
  zwischen Wegpunkten in der Skriptausgabe vorab prüfen).
