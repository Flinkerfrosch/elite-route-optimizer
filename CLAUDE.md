# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Projekt

Werkzeuge für Exobiologie in Elite Dangerous (Windows, Python 3). Kein Paket, kein Build,
kein Linter, keine Abhängigkeiten außer der Standardbibliothek (EDSM wird nicht genutzt: Cloudflare
blockt die API, Koordinaten kommen aus Spansh und dem Journal).
Hauptweg ist die tkinter-Oberfläche `gui.py`.

- `exobio_core.py`: die gesamte Logik (Route, Proben, Statistik, Journal-Lesen)
- `optimizer.py`: Spansh-Bodysuche (CSV) → gefilterte, optimierte Route → `route.csv` für das EDMC-Plugin SpanshRouter
- `onhand.py`: aktuell mitgeführte, unverkaufte Proben (Bestand über alle Journals)
- `stats.py`: Session-Statistik (Proben/h, Sprünge, Verkäufe, Credits/h)
- Die drei Skripte sind nur Kommandozeilen-Hüllen (argparse + Ausgabe) um `exobio_core`.
- `gui.py` / `gui.bat`: tkinter-Oberfläche mit Reitern Route / Einstellungen / Proben an Bord /
  Statistik / Meldungen (`RoutePanel`, `OnhandPanel`, `StatsPanel`, `MessagesPanel` bekommen
  beliebige Eltern-Frames). `RoutePanel` baut zwei Seiten: `_build_flight` = Reiter Route
  (Flugansicht: Knöpfe oben, Rest Tabelle, schmal ziehbar bis ~480 px) und `_build_settings` =
  `settings_page` für den Reiter Einstellungen (einspaltig, oben Routenart Exo / Ziel / Carrier). Reiter Karte (`RouteMap`, Canvas,
  wird vor `RoutePanel` erzeugt): `set_route(rows, coords_path)` liest `_coords.json` über
  `core.match_route_coords`, zeichnet X/Z (Norden = +Z), Fortschritt/Markierung kommen aus
  `RoutePanel` (`_show_progress` und Tabellenauswahl rufen `map.redraw()`, das nur im sichtbaren
  Reiter zeichnet). Einpassen nur auf die Route, nicht aufs Korridor-Ziel. Reiter Koordinaten (`NavPanel`):
  liest alle 250 ms `Status.json` (nur bei offenem Reiter oder Overlay), Ziel per Eingabe oder
  Liste (`core.BUILTIN_SPOTS` + eigene Punkte in den Einstellungen unter `nav`). `NavOverlay` =
  randloses `Toplevel` mit `-transparentcolor`, per ctypes klick-durchlässig (WS_EX_TRANSPARENT),
  außer im Modus „verschieben“. Kern: `surface_position`, `nav_info`, `bearing_deg`,
  `surface_distance`, `ApproachTracker` (Ankunftszeit aus Abnahme der Entfernung, Elite liefert
  keine Geschwindigkeit), `parse_latlon`, `norm_body` (Body-Vergleich ohne Leerzeichen). `RoutePanel.log` schreibt in `MessagesPanel`; FEHLER zusätzlich als rote Zeile
  oben im Reiter Route (`l_error`, verschwindet bei der nächsten Berechnung) und in der
  Statusleiste. „Immer im Vordergrund“ (`-topmost`, Standard an). „Maus geht durchs Fenster“
  (`App.v_passthrough`, Einstellungen „Fenster“, Standard an): `App._passthrough_tick` prüft alle
  300 ms per `_ForegroundCheck` (ctypes, Prozessname `EliteDangerous64.exe`), ob Elite vorne ist,
  und schaltet `set_click_through` (WS_EX_LAYERED + WS_EX_TRANSPARENT, alpha 255). Haken „Dunkel“ → `apply_theme(app, dark)`:
  dunkel = ttk-Theme `clam` mit Farben aus `DARK`, hell = Windows-Standard (`app.base_theme`);
  tk-Widgets bekommen Farben direkt (`MessagesPanel.set_colors`, `RouteMap.set_colors` mit
  `MAP_COLORS`/`MAP_PALETTES`, Combobox-Listen über `app.comboboxes()`). Keine festen Farben in
  Widgets, sondern Stile (`Error.TLabel`, `Hint.TLabel`). Layout schlank halten, keine
  Platz-Tricks beim Verkleinern (Nutzerwunsch). Langsames
  (Route berechnen, alle Journals lesen, ~8 s) läuft über `BackgroundTask` im Thread; im
  Thread keine tkinter-Aufrufe, Ergebnisse per Queue + `after()`. Letzte Eingaben in
  `gui_settings.json` (ignoriert). Anzeige von Dateien nur als Dateiname (+ Ordnername), nie voller Pfad.
  Live-Modus: `load_onhand()` liefert Tracker + `JournalWatcher`; `App._live_tick` ruft alle 2 s
  `poll()` im GUI-Thread (nur neue Bytes, schnell) → `OnhandPanel.feed`, Positions-Events →
  `RoutePanel.on_position` (Markierung + Statusspalte besucht/hier/nächstes; nicht auf der Route →
  bleibt stehen). Markiertes System und Fortschritt stehen in den Einstellungen.
  `RoutePanel.on_jump` (nur live): mit Haken „automatisch kopieren“ landet das nächste Ziel in
  der Zwischenablage (Routensystem → Zeile danach; Tankstopp daneben → geplantes Ziel erneut;
  letztes System → Statusmeldung). Beim Start des Fensters wird nie kopiert. Ersetzt für Exo
  das EDMC-Plugin SpanshRouter.
- `gui.bat` ist der einzige Doppelklick-Starter (sucht `pythonw`, dann `pyw -3`, dann `python`;
  ohne Python ein Hinweis mit Download-Link). README ist für Einsteiger geschrieben
  (Installation, Reiter, Fehlerbilder; Terminal/SpanshRouter/Dateien unter „Für Fortgeschrittene“).
  Die früheren `route*.bat`, `onhand.bat`, `stats.bat` sind entfernt (Nutzerwunsch).
- `tests/test_core.py`: `unittest`-Tests für den Kern

## Regeln

- Antworte auf Deutsch.
- Gestartet wird per Doppelklick auf `gui.bat`; neue Nutzerfunktionen gehören in die Oberfläche.
  Die Skripte bleiben als Terminal-Werkzeuge (`python optimizer.py …`), ohne eigene `.bat`.
- Neue Logik gehört nach `exobio_core.py`: kein `print`, kein `sys.exit`. Fehler als
  `ExobioError` (Oberfläche zeigt `FEHLER: <Text>`), Meldungen über den Callback `log(msg, err=False)`.
  Skripte und GUI kümmern sich nur um Ein-/Ausgabe.
- `exobio_core.py` nur stdlib und kompatibel zu **Python 3.13**
  (die Version, die EDMC mitbringt: `python313.dll` in der EDMC-Installation), damit die Logik
  später auch in EDMC laufen kann. `pyrightconfig.json` prüft gegen 3.13; lokal läuft evtl. ein neueres Python.
- Tests nur mit erfundenen Daten (temporäre Ordner, CMDR `TESTCMDR`, Systeme `Testsystem …`),
  nie echte Journals oder Namen.
- Keine persönlichen Pfade, Windows-Benutzernamen, CMDR-Namen oder API-Keys ins Repository
  (Pfade über `Path.home()`, in Doku Platzhalter). Der Hook `.claude/hooks/check_private_data.py`
  prüft das bei `git commit`/`git push` automatisch und blockiert bei Treffern; eigene Begriffe
  stehen nur in der ignorierten `.claude/settings.local.json` unter `env.PRIVATE_DATA_TERMS`.
- Vor jedem Commit kurz zeigen, was committet wird. Nie ohne Nachfrage pushen.
- Nach Änderungen testen: `python -m unittest discover tests`, `python optimizer.py --help`,
  `python onhand.py --no-pause`, `python stats.py --days 7`

## Prüfen / Ausführen

```powershell
python -m unittest discover tests
python optimizer.py --help
python onhand.py --no-pause      # ohne --no-pause wartet es auf Enter (Doppelklick-Modus)
python stats.py --days 7
```

`optimizer.py` ohne Argumente läuft vollautomatisch und braucht einen echten Spansh-Export
(Downloads oder Projektordner) sowie Elite-Journals. Für Tests mit anderen Journals:
Umgebungsvariable `ED_JOURNAL_DIR` setzen (alle drei Skripte beachten sie).

## Spansh-Suche online (`exobio_core.py`, `optimizer.py --spansh`, GUI-Quelle „Spansh-Suche online“)

Inoffizielle API der Spansh-Website, nur `urllib` (stdlib): `POST /api/bodies/search` mit
`filters`, `sort`, `size` (500), `page` (ab 0) und `reference_coords` `{x,y,z}` (Dict! Liste wird
ignoriert) bzw. `reference_system` (unbekannter Name → HTTP 400). `GET /api/bodies/search/recall/<ID>`
liefert eine gespeicherte Suche. `count` ist bei 10.000 gekappt. Treffer haben immer
`system_name`, `name`, `system_x/y/z`.
- `SPANSH_DEFAULT_SEARCH`: eingebaute Filter des Nutzers (HMC, 11 dünne Atmosphären, ≤ 0,27 g).
- `fetch_spansh_systems(search_url, coords, system, max_bodies, log, call=spansh_call,
  pre_odyssey=False)` → `plan_route(systems=...)`; Log „Systeme in der Spansh-Suche: N“ statt
  „Systeme in CSV“.
- „Vor Odyssey“ (`--vor-odyssey`, GUI-Haken, Standard aus): `with_pre_odyssey` setzt den Filter
  `updated_at` = `{"comparison": "<=>", "value": ["2014-01-01", "2021-05-18"]}` (Datum nur
  `JJJJ-MM-TT`, mit Uhrzeit → HTTP 400; Odyssey-PC-Release 19.05.2021).
- `KNOWN_TARGETS` enthält auch Sol (0, 0, 0).
- `spansh_call` wandelt HTTP-/Netz-/Formatfehler in `ExobioError`; Tests übergeben `call=`
  (erfundene Antworten, kein Netz) und `pause=0`. 1 s Pause zwischen Seiten.

## Galaxy Plotter (`exobio_core.py`, nur GUI: Routenart „Ziel-Route“)

- Schiff: `latest_loadout(base)` (letztes `Loadout` im neuesten Journal) → `ship_from_loadout(ev)`
  wie Spanshs `readLoadout`: FSD aus Slot `FrameShiftDrive` per Item-Symbol in `FSD_DATA`
  (Standard + SCO inkl. MkII), Engineering-Modifier `FSDOptimalMass`/`MaxFuelPerJump`
  überschreiben, Tank `FuelCapacity.Main`/`Reserve`, `base_mass` = `UnladenMass` + Reserve,
  `range_boost` aus `GFSB_BOOST`. `max_jump_range(ship)` muss zu `MaxJumpRange` passen.
  `ShipName`/`ShipIdent` nie übernehmen, senden oder speichern.
- `spansh_galaxy_route(source, destination, ship, options, log, call=spansh_call, pause, timeout_s,
  clock)`: **Formular**-POST `/api/generic/route` (`spansh_call(..., form=...)`) → `{"job"}`, dann
  `GET /api/results/<job>` bis `status` `ok`/`error`. Unbekanntes System → HTTP 400 mit Text,
  übersetzt über `SPANSH_ERRORS`. Knoten wie bei `plan_route`, `body_names` = Hinweise
  (Neutronenstern, FSD-Injektion, tanken), `bodies` = 0. Standard `GALAXY_OPTIONS` = Einstellungen
  des Nutzers auf der Website (Supercharge, jede Scoop-Gelegenheit, Algorithmus `optimistic`;
  Liste `GALAXY_ALGORITHMS`).
- Ausweichen: `plot_galaxy_route(..., source_coords, dest_coords, locate)` fängt
  `SpanshUnknownSystem` (`which` = source/destination, aus `_spansh_error`), sucht per
  `GET /api/nearest?x=&y=&z=` (`spansh_nearest_system`, ohne Filter) das nächste bekannte System,
  plottet neu und setzt das echte System als erste/letzte Zeile (`NOT_IN_SPANSH`). Koordinaten:
  Start aus dem Journal; Ziel aus der Eingabe (`parse_coords`, dann `destination=None`, ohne
  ersten Plot-Versuch) oder `locate_target` (`KNOWN_TARGETS`, `system_coords_from_journal`).
  Ohne Koordinaten bleibt der Spansh-Fehler stehen.
- `spansh_system_coords(name)`: `GET /api/search/systems?q=` (unscharfe Suche, exakter Name
  wird herausgesucht) → Koordinaten oder None.
- „Schon aufgeladen“ (`is_supercharged` im Formular): `supercharged_after(ev, charged)` –
  `JetConeBoost` lädt auf, `FSDJump`/`Died`/`Resurrect` entladen; `is_supercharged(base)` liest
  nur das neueste Journal. GUI-Haken `v_plot_charged` (nicht gespeichert), live über
  `RoutePanel.on_events`.
- GUI: `RoutePanel.v_kind` „exo“/„plotter“/„carrier“; `_kind_rows` = (Widget, Routenarten),
  `_update_states` blendet um. Plotter-Ergebnis nach
  `APP_DIR/PLOTTER_FILE` (`route_plotter.csv`) + Koordinatendatei, `route_file` merkt die zuletzt
  gezeigte Route. Spalte „Body-Namen“ heißt bei der Plotter-Datei „Hinweis“.
- Tests: `make_loadout()` (erfundenes Loadout) und `FakePlotter` statt Netz.
- Polling für alle Spansh-Routenaufträge: `_spansh_job(path, form, log, call, pause, timeout_s,
  clock)`. `spansh_call` kodiert Listen im Formular als mehrfaches Feld (`doseq`).

## Update über GitHub (`exobio_core.py`, GUI: Einstellungen → „Programm“)

- `check_update(app_dir, get=http_get)`: `GET api.github.com/repos/<UPDATE_REPO>/commits/HEAD`
  + `git/trees/<tree>?recursive=1`, vergleicht jede Datei per Git-Blob-SHA-1 (`git_blob_sha`,
  roh oder mit LF, `_matching_bytes`) → status `update`/`current`; mit `.git` im Ordner `dev`
  (kein Netz, Update per git pull). Keine Versionsnummer nötig. `.claude/`, `.github/`, Pfade
  mit `..` werden übersprungen.
- `apply_update(app_dir, info, get, log)`: ZIP des Commits von codeload.github.com, jede Datei
  gegen die SHA geprüft, erst alles als `*.update` schreiben, dann `os.replace`; `.bat` mit CRLF.
  Gelöschte Dateien bleiben liegen. Eigene Daten (Einstellungen, Routen) werden nie angefasst.
- GUI: `App.check_update(manual)` 1,5 s nach dem Start (Haken `update_check`, Standard an),
  fragt pro Version nur einmal (`update_skip` = abgelehnte SHA), nach dem Einspielen
  `App._restart` (speichern, `sys.executable gui.py` neu starten). Ohne Anmeldung: Repo muss
  öffentlich sein, sonst HTTP 404 → Meldung „privat?“; GitHub erlaubt 60 Anfragen/h je IP.
- Tests: `FakeGitHub` (erfundener Commit, Baum, ZIP).

## Carrier-Route (`exobio_core.py`, nur GUI: Routenart „Carrier-Route“)

- `carrier_from_journal(kind, base, now)` → `{system, pending, fuel, used, stats_time}`: sammelt
  `CARRIER_EVENTS` (Zeilenfilter `"Carrier`) vom neuesten Journal rückwärts, bis Werte und
  Standort des eigenen Carriers da sind. ID aus `CarrierStats`/`CarrierLocation` der passenden
  `CarrierType` (alt ohne Typ = FleetCarrier). Standort: `CarrierLocation`, `CarrierJump` mit
  `MarketID` = ID, oder `CarrierJumpRequest` nach `DepartureTime` (ohne `CarrierJumpCancelled`).
  `used` = `TotalCapacity - FreeSpace`, `fuel` aus `CarrierStats`/`CarrierDepositFuel`.
- `spansh_carrier_route(source, destinations, carrier, ...)`: Formular-POST
  `/api/fleetcarrier/route` mit `source`, `destinations` (Liste), `capacity`/`mass` aus
  `CARRIER_TYPES` (fleet 25000/25000, squadron 60000/15000), `capacity_used`,
  `calculate_starting_fuel` (1 = Bedarf berechnen) bzw. `fuel_loaded` + `tritium_stored`.
  Ergebnis wie beim Plotter; Zwischenziele liefert Spansh doppelt (werden zusammengelegt).
  Spansh füllt den Tank vor jedem Sprung aus dem Markt auf (stimmt nicht mit dem Spiel überein),
  daher rechnet `carrier_fuel_notes(route, burns, tank, need)` selbst: nur `fuel_used` von
  Spansh, Tank ab dem eigenen Stand herunter; reicht er für den nächsten Sprung nicht, „auf 1000 t
  nachtanken“ (keine Kaufempfehlung, Nutzerwunsch). Hinweise „Tank N t (-V t)“, „Zwischenziel“,
  Startzeile im Bedarfsmodus „Bedarf N t Tritium“ (Tank dann ab `carrier["have"]`).
  `node["tritium"]` = Verbrauch; `carrier_fuel_summary(total, tank, market)` = Gesamtmenge gegen
  Tank + Markt (Meldung und zweite Zeile der Zusammenfassung). Tritium-Bestand im Carrier steht
  nicht im Journal (Bilanz aus CargoTransfer/Markt/Tanken geht wegen fremder Handelsaufträge nicht
  auf), bleibt Eingabe. Unbekanntes Ziel:
  „Could not find destination system“ (in `SPANSH_UNKNOWN`), kein Ausweichen.
- GUI: Ergebnis nach `APP_DIR/CARRIER_FILE` (`route_carrier.csv`); Eingabefelder Tank/Platz werden
  nur bei „Neu lesen“, Artwechsel oder neuerem `stats_time` (gespeichert als
  `carrier_stats_time`) aus dem Journal überschrieben. Live: Carrier-Events → `refresh_carrier`.
- Tests: `FakeCarrier`, `carrier_stats()` mit erfundenen IDs.

## Architektur Route (`exobio_core.py`, aufgerufen von `optimizer.py`)

`optimizer.py` erledigt Schritt 1 und die Ausgabe (`print_route`, `save_route`);
Schritte 2–5 stecken in `plan_route()`, das `{"route": [...] oder None, "stats": {...}}` liefert.
`plan_route(locate=...)` löst einen eingetippten Startnamen auf, der nicht in der Liste steht
(Standard `spansh_system_coords`; Tests übergeben `lambda _n: None`, kein Netz).
1. CSV finden (`find_spansh_csv`: neueste `*.csv`, deren Header laut `is_body_search_header`
   eine System- UND eine Body-Spalte hat; andere Spansh-Exporte wie der Routenplaner werden
   übersprungen und gezählt; Dateien `route*` werden ignoriert, damit eigene Ausgaben nie als
   Input erkannt werden; ausgegeben wird nur der Dateiname, nie der Pfad) und
   Startposition finden (`find_current_position`: letztes Location/FSDJump/CarrierJump mit `StarPos`).
2. `load_spansh`: Header-Varianten über `pick_col` + Kandidatenlisten (`SYSTEM_COLS`, `BODY_COLS`,
   `COORD_COLS`); `unwrap_double_encoded` repariert CSVs, die Excel/Copy-Paste doppelt gequotet hat.
   Ergebnis: System → Body-Set + Koordinaten. Ohne Body-Spalte werden `row_N`-Platzhalter gezählt.
3. Filter `--min-bodies` (Anzahl Zeilen/Bodies pro System), optional `exclude_visited`
   (`--ohne-besuchte TAGE` → `visited_systems()`: Systemnamen kleingeschrieben aus
   FSDJump/Location/CarrierJump im Zeitfenster; das Startsystem wird nie ausgeschlossen).
   Meldung nur, wenn die Option gesetzt ist.
4. Koordinaten nur aus der CSV bzw. der Spansh-Suche. CSV ohne X/Y/Z-Spalten → `ExobioError`
   (in `load_spansh`); einzelne Zeilen ohne Werte werden übersprungen (`stats["skipped"]`).
5. Routing: Standard = `nearest_neighbor` + `two_opt` (Index 0 = Start bleibt fix, offener Pfad).
   Korridor-Modus (`--ziel`/`--ziel-coords`, optional `--korridor`) = `corridor_order`
   (Projektion auf die Linie Start→Ziel, Sortierung nach Fortschritt `t`) + `two_opt`.
   Bekannte Ziele in `KNOWN_TARGETS` (Schlüssel kleingeschrieben).
6. `write_route`: `.csv` mit Spalten `System Name`, `Bodies`, `Jump Distance (LY)`, `Body Names`
   (SpanshRouter braucht mindestens `System Name`); `.txt` = nur Namen. `save_route`: bei
   `PermissionError` Ausweichdatei `route_HHMMSS.csv`. `route.csv` nie im Format ändern
   (SpanshRouter); Koordinaten für die Karte schreibt `optimizer.py` per `write_route_coords`
   nach `coords_path_for(out)` = `<Routendatei>_coords.json` (`load_route_coords` liest sie).
   CSV-Lesefehler (fehlt, nicht lesbar) → `ExobioError` mit Dateiname, nie mit Pfad.
   `route_rows(route)` liefert die Tabellenzeilen (auch für `write_route`), `read_route(path)`
   liest eine gespeicherte Route wieder ein und lehnt den Spansh-Export ab (hat eine Body-Spalte).

Knoten sind dicts mit `name`, `bodies`, `body_names`, `x/y/z`; `dist()` arbeitet direkt darauf.

## Journal-Auswertung (`exobio_core.py`, aufgerufen von `onhand.py`, `stats.py`)

`journal_dir()` (beachtet `ED_JOURNAL_DIR`), `read_events()`: Glob `Journal.*.log`; Dateiname
enthält den Startzeitpunkt, alphabetisch = chronologisch.
- `OnhandTracker.feed(ev)` verarbeitet Events einzeln (auch live nutzbar), `compute_onhand()` spielt
  alle Journals ein: `ScanOrganic` mit `ScanType == "Analyse"` → Probe dazu; `SellOrganicData` entfernt
  die älteste passende Probe (Variante, sonst Spezies); `Died` leert alles. Getrennt pro Commander.
- `JournalWatcher(base, path=None, offset=None).poll()`: neue Events des neuesten Journals ab
  Byte-Offset; nur vollständige Zeilen (mit `\n`), der Rest kommt beim nächsten Aufruf. Neues
  Journal → altes zu Ende lesen, dann wechseln. Ohne Angaben Start am Ende (nur Neues).
  `load_onhand(base)` liest alle Journals und gibt `(tracker, watcher)` zurück, der Watcher steht
  genau hinter dem Gelesenen; `compute_onhand()` = nur der Tracker.
- `collect_stats(base, days, now=None)`: eine Journal-Datei = eine Session; aktive Zeit = Summe
  der Event-Abstände, gekappt auf `AFK_CAP_S` (600 s). `now` fixiert das Zeitfenster (Tests).

## Konventionen

- Sprache Deutsch. In `.py`-Dateien Kommentare und Ausgaben ohne Umlaute (`ae`, `ue`, `ss`);
  in `.md` mit Umlauten. Fehlermeldungen beginnen mit `FEHLER:`, Hinweise mit `HINWEIS:`, nach stderr.
- Zeilenenden per `.gitattributes`: `.bat` CRLF, `.py`/`.md` LF.
- Daten bleiben lokal und sind ignoriert: `*.csv`, `route*.txt`, `*_coords.json`, `edsm_cache.json`,
  `gui_settings.json`.
- Commit-Nachrichten kurz und auf Deutsch. Neue Nutzerfunktionen kurz in README (Dateitabelle)
  und QUICKSTART nachziehen.
