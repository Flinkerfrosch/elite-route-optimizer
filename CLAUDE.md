# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Projekt

Werkzeuge für Exobiologie in Elite Dangerous (Windows, Python 3). Drei unabhängige Skripte,
kein Paket, kein Build, keine Tests, kein Linter. Einzige optionale Abhängigkeit: `requests`
(nur für den EDSM-Fallback in `optimizer.py`). Eine GUI ist geplant; README wird dann überarbeitet.

- `optimizer.py`: Spansh-Bodysuche (CSV) → gefilterte, optimierte Route → `route.csv` für das EDMC-Plugin SpanshRouter
- `onhand.py`: aktuell mitgeführte, unverkaufte Proben (Bestand über alle Journals)
- `stats.py`: Session-Statistik (Proben/h, Sprünge, Verkäufe, Credits/h)
- `*.bat`: Doppelklick-Starter mit festen Argumenten und `pause`; reichen `%*` durch

## Regeln

- Antworte auf Deutsch.
- Jedes Skript muss weiterhin per `.bat`-Datei per Doppelklick startbar sein.
- Eine GUI ist geplant: Halte neue Logik in Funktionen, getrennt von `print`-Ausgaben,
  damit eine Oberfläche sie später aufrufen kann.
- Keine persönlichen Pfade, Windows-Benutzernamen, CMDR-Namen oder API-Keys ins Repository
  (Pfade über `Path.home()`, in Doku Platzhalter). Der Hook `.claude/hooks/check_private_data.py`
  prüft das bei `git commit`/`git push` automatisch und blockiert bei Treffern; eigene Begriffe
  stehen nur in der ignorierten `.claude/settings.local.json` unter `env.PRIVATE_DATA_TERMS`.
- Vor jedem Commit kurz zeigen, was committet wird. Nie ohne Nachfrage pushen.
- Nach Änderungen testen: `python optimizer.py --help`, `python onhand.py --no-pause`,
  `python stats.py --days 7`

## Prüfen / Ausführen

```powershell
python optimizer.py --help
python onhand.py --no-pause      # ohne --no-pause wartet es auf Enter (Doppelklick-Modus)
python stats.py --days 7
```

`optimizer.py` ohne Argumente läuft vollautomatisch und braucht einen echten Spansh-Export
(Downloads oder Projektordner) sowie Elite-Journals. Für Tests mit anderen Journals:
Umgebungsvariable `ED_JOURNAL_DIR` setzen (alle drei Skripte beachten sie).

## Architektur `optimizer.py`

Ablauf in `main()`:
1. CSV finden (`find_spansh_csv`: neueste `*.csv`, deren Header laut `is_body_search_header`
   eine System- UND eine Body-Spalte hat; andere Spansh-Exporte wie der Routenplaner werden
   übersprungen und gezählt; Dateien `route*` werden ignoriert, damit eigene Ausgaben nie als
   Input erkannt werden; ausgegeben wird nur der Dateiname, nie der Pfad) und
   Startposition finden (`find_current_position`: letztes Location/FSDJump/CarrierJump mit `StarPos`).
2. `load_spansh`: Header-Varianten über `pick_col` + Kandidatenlisten (`SYSTEM_COLS`, `BODY_COLS`,
   `COORD_COLS`); `unwrap_double_encoded` repariert CSVs, die Excel/Copy-Paste doppelt gequotet hat.
   Ergebnis: System → Body-Set + Koordinaten. Ohne Body-Spalte werden `row_N`-Platzhalter gezählt.
3. Filter `--min-bodies` (Anzahl Zeilen/Bodies pro System).
4. Koordinaten: CSV bevorzugt; EDSM nur für Lücken. `edsm_cache.json` speichert auch
   Fehlschläge als `null` (werden nicht erneut abgefragt); transiente Fehler werden nicht gecacht.
5. Routing: Standard = `nearest_neighbor` + `two_opt` (Index 0 = Start bleibt fix, offener Pfad).
   Korridor-Modus (`--ziel`/`--ziel-coords`, optional `--korridor`) = `corridor_order`
   (Projektion auf die Linie Start→Ziel, Sortierung nach Fortschritt `t`) + `two_opt`.
   Bekannte Ziele in `KNOWN_TARGETS` (Schlüssel kleingeschrieben).
6. `write_route`: `.csv` mit Spalten `System Name`, `Bodies`, `Jump Distance (LY)`, `Body Names`
   (SpanshRouter braucht mindestens `System Name`); `.txt` = nur Namen. Bei `PermissionError`
   Ausweichdatei `route_HHMMSS.csv`.

Knoten sind dicts mit `name`, `bodies`, `body_names`, `x/y/z`; `dist()` arbeitet direkt darauf.

## Journal-Auswertung (`onhand.py`, `stats.py`)

Beide lesen die JSON-Lines-Journals selbst (`journal_dir()` ist bewusst in jeder Datei dupliziert,
die Skripte sollen einzeln lauffähig bleiben). Glob `Journal.*.log`; Dateiname enthält den
Startzeitpunkt, alphabetisch = chronologisch.
- `onhand.py`: `ScanOrganic` mit `ScanType == "Analyse"` → Probe dazu; `SellOrganicData` entfernt
  die älteste passende Probe (Variante, sonst Spezies); `Died` leert alles. Getrennt pro Commander.
- `stats.py`: eine Journal-Datei = eine Session; aktive Zeit = Summe der Event-Abstände,
  gekappt auf `AFK_CAP_S` (600 s).

## Konventionen

- Sprache Deutsch. In `.py`-Dateien Kommentare und Ausgaben ohne Umlaute (`ae`, `ue`, `ss`);
  in `.md` mit Umlauten. Fehlermeldungen beginnen mit `FEHLER:`, Hinweise mit `HINWEIS:`, nach stderr.
- Zeilenenden per `.gitattributes`: `.bat` CRLF, `.py`/`.md` LF.
- Daten bleiben lokal und sind ignoriert: `*.csv`, `route*.txt`, `edsm_cache.json`.
- Commit-Nachrichten kurz und auf Deutsch. Neue Nutzerfunktionen kurz in README (Dateitabelle)
  und QUICKSTART nachziehen.
