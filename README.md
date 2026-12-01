# Elite Dangerous Exobiologie-Routenplaner — Anleitung

Stand: Juli 2026. Workflow: Spansh-Bodysuche → `optimizer.py` → EDMC SpanshRouter-Plugin.

**Was das Tool macht:** Nimmt einen CSV-Export der Spansh-Bodysuche, filtert Systeme mit
mindestens 2 Kandidaten-Planeten, berechnet eine kurze Route ab deiner Position
(Nearest Neighbor + 2-opt) und exportiert sie als Wegpunktliste für das EDMC-Plugin.

---

## Voraussetzungen (einmalig eingerichtet)

- Python 3 mit `requests` (`pip install requests`) — nur für den EDSM-Fallback nötig
- EDMC (Elite Dangerous Market Connector), Installer x64 von
  https://github.com/EDCD/EDMarketConnector/releases
- SpanshRouter-Plugin, **norohind-Fork** (die alten Releases des Original-Repos sind
  mit aktuellem EDMC inkompatibel): https://github.com/norohind/EDMC_SpanshRouter
  - Installation: EDMC → Einstellungen → Plugins → „Öffnen" → Ordner `SpanshRouter`
    anlegen → ZIP-Inhalt so hineinkopieren, dass `load.py` direkt darin liegt
    (kein verschachtelter Unterordner!) → EDMC neu starten

---

## Schritt 1: Spansh-Suche und Export

1. https://spansh.co.uk → Bodies (Body-Suche)
2. Suchkriterien setzen (Atmosphäre, Landbarkeit, ggf. „nicht entdeckt" für First Footfall),
   Referenzsystem = aktuelle Position
3. **Vor dem Download die Spaltenauswahl prüfen: X, Y, Z (Koordinaten) müssen dabei sein.**
   Ohne Koordinaten fällt das Skript auf die EDSM-API zurück — und die kennt unbesuchte
   Systeme nicht und blockt Python-Anfragen häufig mit HTTP 403. Der Offline-Weg über
   die CSV-Koordinaten ist der einzig zuverlässige.
4. CSV herunterladen und **unverändert** ins Projektverzeichnis legen.
   **Nicht** in Excel öffnen und neu speichern, **nicht** über die Zwischenablage in eine
   Datei einfügen — beides erzeugt kaputte, doppelt kodierte CSVs. Das Skript erkennt
   und entpackt Doppel-Kodierung zwar automatisch (Meldung: „HINWEIS: Doppelt kodiertes
   CSV erkannt"), aber beschädigte Zahlenwerte kann es nicht reparieren.

## Schritt 2: Route berechnen

```powershell
cd <Projektverzeichnis>
python optimizer.py body1.csv --start "Prooe Flyi HO-W c3-116" --out route.csv
```

- `body1.csv` — Dateiname des Spansh-Exports
- `--start` — Name des aktuellen Systems, **in Anführungszeichen** (Leerzeichen!)
- `--out route.csv` — Endung `.csv` = Format für das EDMC-Plugin.
  Endung `.txt` = nur eine Namensliste zum manuellen Kopieren (vom Plugin NICHT lesbar)
- Optional `--min-bodies 3` — nur Systeme mit ≥ 3 Kandidaten (Standard: 2)
- Optional `--start-coords X Y Z` — falls das Startsystem nicht in der CSV vorkommt
  und EDSM es nicht auflösen kann (Koordinaten stehen im Spiel in der Galaxy Map)

**Ausgabe kontrollieren, bevor du weitermachst:**

- Erste Zeile muss „Koordinaten in CSV: **ja**" melden. Bei „nein" → zurück zu Schritt 1,
  Export war ohne X/Y/Z.
- „Systeme mit >= 2 Bodies: N" — merk dir N. Das Plugin muss später N+1 Wegpunkte zeigen.
- Route beginnt mit deinem Startsystem an Position 0.

## Schritt 3: Route ins Plugin laden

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

## Schritt 4: Fliegen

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
| `error: the following arguments are required: --start` | `--start` vergessen | Systemname mit `--start "..."` angeben |
| `--start` schluckt den CSV-Namen | Argumentreihenfolge: `--start body1.csv` geschrieben | CSV ist Positionsargument, `--start` bekommt den Systemnamen |
| `FEHLER: Keine System-Spalte gefunden` + Header als ein einziger String | CSV doppelt kodiert (Excel/Copy-Paste) | Aktuelle Skriptversion entpackt automatisch; besser: Original-Download verwenden |
| Massenhaft `HTTP 403` | EDSM/Cloudflare blockt Python-requests | Nicht fixen — CSV mit X/Y/Z-Spalten neu exportieren, dann ist EDSM unnötig |
| `EDSM kennt '...' nicht` | System unbesucht (First-Footfall-Ziel!) | Gleiche Lösung: Koordinaten aus Spansh-CSV |
| `Startsystem nicht aufloesbar` | Startsystem weder in CSV noch in EDSM | `--start-coords X Y Z` aus der Galaxy Map |
| Plugin zeigt unsortierte Riesenliste | Falsche Datei importiert (`body1.csv` statt `route.csv`) | `route.csv` importieren, Wegpunktanzahl kontrollieren |
| Plugin zeigt Wegpunkt nicht an nach Import | Import im Startsystem der Route | Relog (Hauptmenü und zurück) bei laufendem EDMC |
| Plugin lädt gar nicht | `load.py` liegt in verschachteltem Unterordner | Dateien direkt in den `SpanshRouter`-Ordner |

## Dateien im Projekt

| Datei | Zweck |
|---|---|
| `optimizer.py` | Das Skript (Filter + Routing + Export) |
| `body1.csv` (o. ä.) | Roher Spansh-Export — Input, niemals ins Plugin laden |
| `route.csv` | Berechnete Route — DAS ist die Plugin-Importdatei |
| `route.txt` | Namensliste für manuelles Kopieren (optional) |
| `edsm_cache.json` | Cache für EDSM-Abfragen; kann gelöscht werden, wird neu aufgebaut |
| `onhand.py` / `onhand.bat` | Zeigt, welche Exobiologie-Proben du gerade dabei hast (siehe unten) |
| `stats.py` | Session-Statistik: Proben/h, Sprünge, Verkäufe mit Basis/Bonus |

## Proben-Übersicht: `onhand.py`

**Doppelklick auf `onhand.py` oder `onhand.bat`** — beides geht. Das Fenster bleibt
offen, bis du Enter drückst (auch bei Fehlern, damit die Meldung lesbar bleibt).
Im Terminal ohne Warten: `python onhand.py --no-pause`.

Zeigt die fertig analysierten, noch nicht verkauften Proben: Anzahl pro Art/Variante,
Liste mit Uhrzeit (Ortszeit) und Körper, plus eine angefangene Probe (1/3, 2/3).
Liest alle Journals: Analyse = dazu, Verkauf bei Vista Genomics = weg, Tod = alles weg.

Hinweis: Andere `.py`-Dateien (z. B. `stats.py`) schließen sich bei Doppelklick sofort
wieder — die im Terminal starten oder per `.bat`.

## Grenzen des Tools

- Nearest Neighbor + 2-opt liefert gute, aber nicht optimale Routen. Bei > ~1500
  Systemen nach Filter wird 2-opt spürbar langsam (O(n²) pro Durchlauf).
- Der „min. 2 Bodies"-Filter zählt Zeilen pro System im Spansh-Export — er ist also
  nur so gut wie die Suchkriterien in Spansh.
- Sprungreichweite wird nicht geprüft: Einzelne Wegpunktabstände können über der
  FSD-Reichweite liegen; das Spiel plottet dann Zwischensprünge (normal), oder die
  Strecke ist ohne Neutron-Boost/Jumponium nicht machbar (bei Distanzen > ~300 ly
  zwischen Wegpunkten in der Skriptausgabe vorab prüfen).
