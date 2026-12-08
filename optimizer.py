#!/usr/bin/env python3
"""
Exobiology route optimizer for Spansh body search exports.

- Aggregiert Bodies pro System und filtert Systeme mit >= --min-bodies Kandidaten
- Nutzt X/Y/Z-Spalten aus der CSV, falls vorhanden (kein EDSM noetig)
- EDSM nur als Fallback, mit echter Fehlerausgabe und Caching auch von Fehlschlaegen
- Route: Nearest Neighbor ab definiertem Startsystem + 2-opt Verbesserung

Die Logik steckt in exobio_core.py; diese Datei ist nur die Kommandozeile.

Usage:
    python optimizer.py                     # Vollautomatik: neuester Export + Position aus Journal
    python optimizer.py spansh.csv --start "Dein Startsystem" [--min-bodies 2]
    python optimizer.py --ziel "Sagittarius A*" --korridor 300 --out route_korridor.csv
    python optimizer.py --spansh            # Bodies online bei Spansh suchen (ohne CSV)
    python optimizer.py --spansh --vor-odyssey   # nur Bodies, zuletzt vor Odyssey aktualisiert
"""

import argparse
import os
import sys

from exobio_core import (KNOWN_TARGETS, ExobioError, coords_path_for, dist,
                         fetch_spansh_systems, find_current_position, find_spansh_csv,
                         plan_route,
                         resolve_target, save_route, spansh_search_id, visited_systems,
                         write_route_coords)


def print_route(route):
    print("\n--- ROUTE ---")
    for i in range(len(route)):
        n = route[i]
        jump = f"  (+{dist(route[i - 1], n):.1f} ly)" if i > 0 else "  (Start)"
        bodies = f"  [{n['bodies']} Bodies]" if n["bodies"] else ""
        names = ", ".join(n.get("body_names", []))
        names = f"  -> {names}" if names else ""
        print(f"{i:3d}. {n['name']}{bodies}{jump}{names}")


def run(args):
    target = resolve_target(args.ziel, args.ziel_coords)
    online = args.spansh is not None

    if online:
        if args.csvfile is not None:
            raise ExobioError("Entweder eine CSV-Datei oder --spansh angeben, nicht beides.")
        if args.spansh:
            spansh_search_id(args.spansh)  # Link frueh pruefen, vor Journal und Abruf
    elif args.vor_odyssey:
        raise ExobioError("--vor-odyssey geht nur zusammen mit --spansh.")
    elif args.csvfile is None:
        found, skipped = find_spansh_csv()
        if found is None:
            msg = ("Kein Spansh-Bodysuche-Export gefunden.\n"
                   "  Die CSV aus der Spansh-Body-Suche muss im Downloads-Ordner oder "
                   "im Projektordner liegen\n"
                   "  (Kopfzeile mit 'System Name' und 'Name'). "
                   "Alternativ die Datei als Argument angeben.")
            if skipped:
                msg += (f"\n  {len(skipped)} andere Spansh-Export(e) ohne Body-Spalte "
                        f"uebersprungen (z. B. Routenplaner).")
            raise ExobioError(msg)
        args.csvfile = str(found)
    if args.csvfile is not None:
        print(f"Verwende CSV: {os.path.basename(args.csvfile)}")

    auto_start = None
    if args.start is None and args.start_coords is None:
        auto_start = find_current_position()
        if auto_start is None:
            raise ExobioError("Position nicht aus Journal lesbar (Elite mindestens "
                              "einmal gestartet?). Alternative: --start \"Systemname\".")
        args.start = auto_start["name"]
        print(f"Aktuelle Position (aus Journal): {args.start}")

    exclude = None
    if args.ohne_besuchte is not None:
        exclude = visited_systems(days=args.ohne_besuchte)

    systems = None
    if online:
        # Referenz bevorzugt als Koordinaten: klappt auch in Systemen, die Spansh nicht kennt
        coords = auto_start
        if args.start_coords is not None:
            coords = dict(zip("xyz", args.start_coords))
        systems = fetch_spansh_systems(args.spansh, coords=coords, system=args.start,
                                       max_bodies=args.max_bodies,
                                       pre_odyssey=args.vor_odyssey)

    result = plan_route(args.csvfile, start=args.start, start_coords=args.start_coords,
                        auto_start=auto_start, min_bodies=args.min_bodies,
                        target=target, korridor=args.korridor, exclude_visited=exclude,
                        systems=systems)
    route = result["route"]
    if route is None:
        return

    print_route(route)

    if args.out:
        out = save_route(args.out, route)
        print(f"\nRoute geschrieben nach: {out}")
        # Koordinaten fuer die Karte der GUI; route.csv selbst bleibt unveraendert
        try:
            write_route_coords(coords_path_for(out), route, target)
        except OSError as e:
            print(f"HINWEIS: Koordinatendatei nicht geschrieben ({e.strerror}).",
                  file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csvfile", nargs="?",
                    help="Spansh body search export (leer = automatisch den "
                         "neuesten Export in Downloads/aktuellem Ordner nehmen)")
    ap.add_argument("--start", help="Aktuelles System (leer = automatisch aus "
                                    "den Elite-Journal-Dateien lesen)")
    ap.add_argument("--start-coords", nargs=3, type=float, metavar=("X", "Y", "Z"),
                    help="Startkoordinaten direkt angeben (aus der Galaxy Map), "
                         "umgeht EDSM komplett")
    ap.add_argument("--min-bodies", type=int, default=2,
                    help="Minimale Anzahl Kandidaten-Bodies pro System (default 2)")
    ap.add_argument("--out", metavar="DATEI", default="route.csv",
                    help="Ausgabedatei (default: route.csv). Endung .txt = "
                         "ein Systemname pro Zeile, .csv = Format fuer das "
                         "EDMC-Plugin 'Spansh Router'")
    ap.add_argument("--ziel", metavar="NAME",
                    help="Korridor-Modus: Route entlang der Linie zu diesem Ziel "
                         f"(bekannt: {', '.join(t.title() for t in KNOWN_TARGETS)})")
    ap.add_argument("--ziel-coords", nargs=3, type=float, metavar=("X", "Y", "Z"),
                    help="Korridor-Modus mit eigenen Zielkoordinaten (Galaxy Map)")
    ap.add_argument("--korridor", type=float, metavar="LY",
                    help="Korridor-Modus: max. seitlicher Abstand zur Linie in ly "
                         "(leer = alles aus dem Export behalten)")
    ap.add_argument("--ohne-besuchte", type=int, metavar="TAGE",
                    help="Systeme auslassen, in denen du in den letzten TAGE Tagen "
                         "warst (aus den Elite-Journal-Dateien)")
    ap.add_argument("--spansh", nargs="?", const="", metavar="URL",
                    help="Bodies online bei Spansh suchen statt einer CSV. Ohne URL: "
                         "eingebaute Filter (High metal content, duenne Atmosphaere, "
                         "<= 0,27 g); mit URL einer gespeicherten Spansh-Suche deren Filter. "
                         "Referenz ist immer die Startposition.")
    ap.add_argument("--max-bodies", type=int, default=2000, metavar="N",
                    help="--spansh: hoechstens N Bodies holen, naechste zuerst "
                         "(default 2000, max 10000)")
    ap.add_argument("--vor-odyssey", action="store_true",
                    help="--spansh: nur Bodies, die Spansh zuletzt vor dem Odyssey-Release "
                         "(19.05.2021) aktualisiert hat")
    args = ap.parse_args()

    try:
        run(args)
    except ExobioError as e:
        print(f"FEHLER: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
