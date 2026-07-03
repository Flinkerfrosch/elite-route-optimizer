#!/usr/bin/env python3
"""
Exobiology route optimizer for Spansh body search exports.

- Aggregiert Bodies pro System und filtert Systeme mit >= --min-bodies Kandidaten
- Nutzt X/Y/Z-Spalten aus der CSV, falls vorhanden (kein EDSM noetig)
- EDSM nur als Fallback, mit echter Fehlerausgabe und Caching auch von Fehlschlaegen
- Route: Nearest Neighbor ab definiertem Startsystem + 2-opt Verbesserung

Usage:
    python optimizer.py spansh.csv --start "Dein Startsystem" [--min-bodies 2]
"""

import argparse
import csv
import json
import math
import os
import sys
import time
import urllib.parse
from collections import defaultdict

try:
    import requests
except ImportError:
    requests = None  # nur noetig, wenn CSV keine Koordinaten hat

CACHE_FILE = "edsm_cache.json"
CACHE_SAVE_INTERVAL = 25

# Moegliche Header-Varianten in Spansh-Exporten
SYSTEM_COLS = ["System Name", "System", "system", "system_name"]
BODY_COLS = ["Body Name", "Body", "Name", "body_name"]
COORD_COLS = {
    "x": ["X", "x", "System X", "Coord X"],
    "y": ["Y", "y", "System Y", "Coord Y"],
    "z": ["Z", "z", "System Z", "Coord Z"],
}


# ----------------------------
# CSV
# ----------------------------
def pick_col(fieldnames, candidates):
    for c in candidates:
        if c in fieldnames:
            return c
    return None


def unwrap_double_encoded(path):
    """Erkennt CSVs, bei denen jede Zeile als Ganzes gequotet wurde
    ("System Name,""Name"",...) und packt sie aus. Gibt Zeilenliste zurueck."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        lines = f.read().splitlines()

    if not lines:
        return lines

    probe = next(csv.reader([lines[0]]))
    if len(probe) == 1 and "," in probe[0]:
        # Ganze Zeile ist ein einziges Feld -> auspacken
        print("HINWEIS: Doppelt kodiertes CSV erkannt, wird automatisch entpackt.",
              file=sys.stderr)
        return [next(csv.reader([ln]))[0] if ln else ln for ln in lines]

    return lines


def load_spansh(path):
    """Liest Spansh-Export. Gibt dict system -> {"bodies": set, "coords": dict|None} zurueck."""
    systems = defaultdict(lambda: {"bodies": set(), "coords": None})

    lines = unwrap_double_encoded(path)
    reader = csv.DictReader(lines)
    fields = reader.fieldnames or []

    sys_col = pick_col(fields, SYSTEM_COLS)
    if not sys_col:
        print(f"FEHLER: Keine System-Spalte gefunden. Header: {fields}", file=sys.stderr)
        sys.exit(1)

    body_col = pick_col(fields, BODY_COLS)
    xcol = pick_col(fields, COORD_COLS["x"])
    ycol = pick_col(fields, COORD_COLS["y"])
    zcol = pick_col(fields, COORD_COLS["z"])
    has_coords = all((xcol, ycol, zcol))

    print(f"System-Spalte: '{sys_col}' | Body-Spalte: '{body_col}' | "
          f"Koordinaten in CSV: {'ja' if has_coords else 'nein -> EDSM-Fallback'}")

    for row in reader:
        name = (row.get(sys_col) or "").strip()
        if not name:
            continue
        entry = systems[name]
        # Jede Zeile = ein Body. Falls keine Body-Spalte: Zeilen zaehlen.
        if body_col and row.get(body_col):
            entry["bodies"].add(row[body_col].strip())
        else:
            entry["bodies"].add(f"row_{len(entry['bodies'])}")
        if has_coords and entry["coords"] is None:
            try:
                entry["coords"] = {
                    "x": float(row[xcol]),
                    "y": float(row[ycol]),
                    "z": float(row[zcol]),
                }
            except (TypeError, ValueError):
                pass

    return systems


# ----------------------------
# EDSM Fallback
# ----------------------------
def load_cache():
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "r") as f:
            return json.load(f)
    return {}


def save_cache(cache):
    with open(CACHE_FILE, "w") as f:
        json.dump(cache, f, indent=2)


def fetch_coords_edsm(name, cache):
    """None-Eintraege im Cache = bekannter Fehlschlag, wird nicht erneut abgefragt."""
    if name in cache:
        return cache[name]

    if requests is None:
        print("FEHLER: 'requests' nicht installiert, aber CSV hat keine Koordinaten.",
              file=sys.stderr)
        sys.exit(1)

    url = ("https://www.edsm.net/api-v1/systems"
           f"?systemName={urllib.parse.quote(name)}&showCoordinates=1")
    try:
        r = requests.get(url, timeout=10)
        if r.status_code == 429:
            print(f"RATE LIMIT (429) bei '{name}' - warte 30s", file=sys.stderr)
            time.sleep(30)
            return fetch_coords_edsm(name, cache)
        if r.status_code != 200:
            print(f"HTTP {r.status_code} bei '{name}'", file=sys.stderr)
            cache[name] = None
            return None
        data = r.json()
        coords = data[0].get("coords") if isinstance(data, list) and data else None
        if coords is None:
            print(f"EDSM kennt '{name}' nicht (vermutlich unbesucht)", file=sys.stderr)
        cache[name] = coords
        time.sleep(0.2)
        return coords
    except Exception as e:
        print(f"FEHLER bei '{name}': {type(e).__name__}: {e}", file=sys.stderr)
        return None  # transiente Fehler nicht cachen


# ----------------------------
# ROUTING
# ----------------------------
def dist(a, b):
    return math.sqrt((a["x"] - b["x"]) ** 2 +
                     (a["y"] - b["y"]) ** 2 +
                     (a["z"] - b["z"]) ** 2)


def nearest_neighbor(start, nodes):
    unvisited = nodes.copy()
    route = [start]
    current = start
    while unvisited:
        nxt = min(unvisited, key=lambda n: dist(current, n))
        unvisited.remove(nxt)
        route.append(nxt)
        current = nxt
    return route


def two_opt(route, max_passes=10):
    """Verbessert die NN-Route durch Segment-Umkehrungen. Start (Index 0) bleibt fix."""
    improved = True
    passes = 0
    while improved and passes < max_passes:
        improved = False
        passes += 1
        for i in range(1, len(route) - 2):
            for j in range(i + 1, len(route) - 1):
                # Kantentausch: (i-1,i)+(j,j+1) vs. (i-1,j)+(i,j+1)
                old = dist(route[i - 1], route[i]) + dist(route[j], route[j + 1])
                new = dist(route[i - 1], route[j]) + dist(route[i], route[j + 1])
                if new < old - 1e-9:
                    route[i:j + 1] = reversed(route[i:j + 1])
                    improved = True
    return route


def total_length(route):
    return sum(dist(route[k], route[k + 1]) for k in range(len(route) - 1))


# ----------------------------
# AUTO-DETECTION
# ----------------------------
def find_spansh_csv():
    """Sucht den neuesten Spansh-Export im aktuellen Ordner und in Downloads.
    Erkennung: Header enthaelt 'System Name'. Eigene route*.csv werden ignoriert."""
    from pathlib import Path
    candidates = []
    for folder in (Path.cwd(), Path.home() / "Downloads"):
        if not folder.is_dir():
            continue
        for p in folder.glob("*.csv"):
            if p.name.lower().startswith("route"):
                continue
            try:
                with open(p, encoding="utf-8-sig", errors="ignore") as f:
                    if "System Name" in f.readline():
                        candidates.append(p)
            except OSError:
                continue
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def find_current_position():
    """Liest aktuelles System + Koordinaten aus den Elite-Journal-Dateien.
    Location/FSDJump/CarrierJump-Events enthalten StarSystem und StarPos [x,y,z]."""
    from pathlib import Path
    base = os.environ.get("ED_JOURNAL_DIR") or str(
        Path.home() / "Saved Games" / "Frontier Developments" / "Elite Dangerous")
    base = Path(base)
    if not base.is_dir():
        return None
    journals = sorted(base.glob("Journal*.log"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    for jf in journals[:3]:  # neueste Datei zuerst, max. 3 zurueckschauen
        try:
            with open(jf, encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("event") in ("Location", "FSDJump", "CarrierJump") \
                    and "StarPos" in ev and "StarSystem" in ev:
                x, y, z = ev["StarPos"]
                return {"name": ev["StarSystem"], "bodies": 0,
                        "x": x, "y": y, "z": z}
    return None


# ----------------------------
# MAIN
# ----------------------------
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
    args = ap.parse_args()

    if args.csvfile is None:
        found = find_spansh_csv()
        if found is None:
            print("FEHLER: Kein Spansh-Export gefunden (gesucht in Downloads und "
                  "aktuellem Ordner). Datei als Argument angeben.", file=sys.stderr)
            sys.exit(1)
        args.csvfile = str(found)
        print(f"Verwende Export: {args.csvfile}")

    auto_start = None
    if args.start is None and args.start_coords is None:
        auto_start = find_current_position()
        if auto_start is None:
            print("FEHLER: Position nicht aus Journal lesbar (Elite mindestens "
                  "einmal gestartet?). Alternative: --start \"Systemname\".",
                  file=sys.stderr)
            sys.exit(1)
        args.start = auto_start["name"]
        print(f"Aktuelle Position (aus Journal): {args.start}")

    systems = load_spansh(args.csvfile)
    print(f"Systeme in CSV: {len(systems)}")

    filtered = {n: e for n, e in systems.items() if len(e["bodies"]) >= args.min_bodies}
    print(f"Systeme mit >= {args.min_bodies} Bodies: {len(filtered)}")

    if not filtered:
        print("Nichts uebrig nach Filter. --min-bodies senken oder Suche in Spansh anpassen.")
        return

    # Koordinaten sicherstellen (CSV bevorzugt, EDSM nur fuer Luecken + Startsystem)
    cache = load_cache()
    dirty = 0
    nodes = []
    for name, e in filtered.items():
        coords = e["coords"]
        if coords is None:
            coords = fetch_coords_edsm(name, cache)
            dirty += 1
            if dirty % CACHE_SAVE_INTERVAL == 0:
                save_cache(cache)
        if coords is None:
            print(f"UEBERSPRUNGEN (keine Koordinaten): {name}", file=sys.stderr)
            continue
        nodes.append({"name": name, "bodies": len(e["bodies"]), **coords})

    start_coords = None
    start_name = args.start.strip()
    for n in nodes:
        if n["name"].lower() == start_name.lower():
            start_coords = n
            nodes.remove(n)
            break
    if start_coords is None and args.start_coords:
        x, y, z = args.start_coords
        start_coords = {"name": start_name, "bodies": 0, "x": x, "y": y, "z": z}
    if start_coords is None and auto_start is not None:
        start_coords = auto_start
    if start_coords is None:
        c = fetch_coords_edsm(start_name, cache)
        if c is None:
            print(f"FEHLER: Startsystem '{start_name}' nicht aufloesbar. "
                  f"Alternative: --start-coords X Y Z (Werte aus der Galaxy Map).",
                  file=sys.stderr)
            save_cache(cache)
            sys.exit(1)
        start_coords = {"name": start_name, "bodies": 0, **c}

    save_cache(cache)

    if len(nodes) < 1:
        print("Keine Zielsysteme mit Koordinaten.")
        return

    print(f"\nRoute wird berechnet ({len(nodes)} Ziele)...")
    route = nearest_neighbor(start_coords, nodes)
    nn_len = total_length(route)
    route = two_opt(route)
    opt_len = total_length(route)

    print(f"\nNearest Neighbor: {nn_len:.1f} ly | nach 2-opt: {opt_len:.1f} ly "
          f"({(1 - opt_len / nn_len) * 100:.1f}% gespart)")

    print("\n--- ROUTE ---")
    for i in range(len(route)):
        n = route[i]
        jump = f"  (+{dist(route[i - 1], n):.1f} ly)" if i > 0 else "  (Start)"
        bodies = f"  [{n['bodies']} Bodies]" if n["bodies"] else ""
        print(f"{i:3d}. {n['name']}{bodies}{jump}")

    if args.out:
        write_route(args.out, route)
        print(f"\nRoute geschrieben nach: {args.out}")


def write_route(path, route):
    if path.lower().endswith(".csv"):
        # Format kompatibel zum EDMC-Plugin 'Spansh Router':
        # erwartet mindestens eine Spalte 'System Name'
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["System Name", "Bodies", "Jump Distance (LY)"])
            for i, n in enumerate(route):
                jump = round(dist(route[i - 1], n), 2) if i > 0 else 0
                w.writerow([n["name"], n["bodies"], jump])
    else:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(n["name"] for n in route) + "\n")


if __name__ == "__main__":
    main()
