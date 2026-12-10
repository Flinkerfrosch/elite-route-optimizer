#!/usr/bin/env python3
"""
Gemeinsame Logik fuer die Exobiologie-Tools (optimizer.py, onhand.py, stats.py, spaeter die GUI).

Regeln:
- Kein print, kein sys.exit. Fehler als ExobioError, Meldungen ueber einen log-Callback
  log(msg, err=False). Ohne Callback gehen Meldungen nach stdout bzw. stderr.
- Nur stdlib, kompatibel zu Python 3.13 (die Version, die EDMC mitbringt).
"""

import csv
import hashlib
import io
import json
import math
import os
import sys
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
import zipfile


class ExobioError(Exception):
    """Fehler, den die Oberflaeche als 'FEHLER: <Text>' anzeigt."""


def default_log(msg, err=False):
    print(msg, file=sys.stderr if err else sys.stdout)


# ----------------------------
# JOURNAL
# ----------------------------
def journal_dir():
    override = os.environ.get("ED_JOURNAL_DIR")
    if override:
        return Path(override)
    return Path.home() / "Saved Games" / "Frontier Developments" / "Elite Dangerous"


def journal_files(base):
    """Alle Journal-Dateien. Dateiname enthaelt den Startzeitpunkt -> alphabetisch = chronologisch."""
    return sorted(base.glob("Journal.*.log"))


def read_file_events(path):
    """Alle Events einer Journal-Datei."""
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def read_events(base):
    """Alle Events aller Journal-Dateien in zeitlicher Reihenfolge."""
    for path in journal_files(base):
        yield from read_file_events(path)


def parse_lines(data):
    """Bytes mit JSON-Zeilen -> Liste von Events (kaputte Zeilen werden uebersprungen)."""
    events = []
    for line in data.split(b"\n"):
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line.decode("utf-8", errors="ignore")))
        except json.JSONDecodeError:
            continue
    return events


def complete_end(path):
    """Byte-Position hinter dem letzten Zeilenumbruch (Ende der vollstaendigen Zeilen)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return 0
    return data.rfind(b"\n") + 1


class JournalWatcher:
    """Liest neue Events aus dem neuesten Journal, ab einer gemerkten Byte-Position.
    poll() liefert nur vollstaendige Zeilen (mit Zeilenumbruch); eine halb geschriebene
    Zeile bleibt liegen und kommt beim naechsten poll(). Legt Elite ein neues Journal an,
    wird das alte zu Ende gelesen und dann gewechselt. Ohne path/offset: Start am Ende
    des neuesten Journals (nur Neues)."""

    def __init__(self, base=None, path=None, offset=None):
        self.base = Path(base) if base is not None else journal_dir()
        self.path = Path(path) if path is not None else None
        if self.path is None:
            files = journal_files(self.base) if self.base.is_dir() else []
            if files:
                self.path = files[-1]
                if offset is None:
                    offset = complete_end(self.path)
        self.offset = offset or 0

    def _read_new(self, final=False):
        """Neue vollstaendige Zeilen der aktuellen Datei. final: Datei ist abgeschlossen,
        auch eine letzte Zeile ohne Zeilenumbruch gilt."""
        if self.path is None:
            return []
        try:
            with open(self.path, "rb") as f:
                f.seek(0, 2)
                if f.tell() < self.offset:
                    self.offset = 0  # Datei wurde ersetzt/gekuerzt
                f.seek(self.offset)
                data = f.read()
        except OSError:
            return []
        end = len(data) if final else data.rfind(b"\n") + 1
        self.offset += end
        return parse_lines(data[:end])

    def poll(self):
        files = journal_files(self.base) if self.base.is_dir() else []
        newer = [f for f in files if self.path is None or f.name > self.path.name]
        events = []
        if self.path is not None:
            events += self._read_new(final=bool(newer))
        for i, f in enumerate(newer):
            self.path, self.offset = f, 0
            events += self._read_new(final=i < len(newer) - 1)
        return events


def parse_ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def local_time(ts):
    """Journal-Zeitstempel (UTC) -> Ortszeit des Rechners."""
    return parse_ts(ts).astimezone()


def find_current_position(base=None):
    """Liest aktuelles System + Koordinaten aus den Elite-Journal-Dateien.
    Location/FSDJump/CarrierJump-Events enthalten StarSystem und StarPos [x,y,z].
    Rueckgabe: Knoten-dict oder None."""
    base = Path(base) if base is not None else journal_dir()
    if not base.is_dir():
        return None
    journals = sorted(base.glob("Journal.*.log"),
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


POSITION_EVENTS = ("FSDJump", "Location", "CarrierJump")


def visited_systems(base=None, days=7, now=None):
    """Namen (kleingeschrieben) aller Systeme, in denen man in den letzten `days` Tagen war
    (FSDJump/Location/CarrierJump). Gilt fuer alle Commander des Rechners.
    now = Bezugszeitpunkt (UTC), Default jetzt."""
    base = Path(base) if base is not None else journal_dir()
    if not base.is_dir():
        raise ExobioError(f"Journal-Ordner nicht gefunden: {base}")
    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    visited = set()
    for path in journal_files(base):
        # Datei zuletzt vor dem Zeitfenster geschrieben -> kann nichts Passendes enthalten
        if datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc) < cutoff:
            continue
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if '"StarSystem"' not in line:
                    continue
                try:
                    ev = json.loads(line)
                    if ev.get("event") not in POSITION_EVENTS or not ev.get("StarSystem"):
                        continue
                    if parse_ts(ev["timestamp"]) >= cutoff:
                        visited.add(ev["StarSystem"].lower())
                except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                    continue
    return visited


# ----------------------------
# ROUTE: CSV
# ----------------------------
# Moegliche Header-Varianten in Spansh-Exporten
SYSTEM_COLS = ["System Name", "System", "system", "system_name"]
BODY_COLS = ["Body Name", "Body", "Name", "body_name"]
COORD_COLS = {
    "x": ["X", "x", "System X", "Coord X"],
    "y": ["Y", "y", "System Y", "Coord Y"],
    "z": ["Z", "z", "System Z", "Coord Z"],
}


def pick_col(fieldnames, candidates):
    for c in candidates:
        if c in fieldnames:
            return c
    return None


def unwrap_double_encoded(path, log=default_log):
    """Erkennt CSVs, bei denen jede Zeile als Ganzes gequotet wurde
    ("System Name,""Name"",...) und packt sie aus. Gibt Zeilenliste zurueck."""
    name = os.path.basename(path)  # nur Dateiname ausgeben, nie den Pfad
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        raise ExobioError(f"CSV-Datei nicht gefunden: {name}") from None
    except UnicodeDecodeError:
        raise ExobioError(f"CSV-Datei ist keine UTF-8-Textdatei: {name}") from None
    except OSError as e:
        raise ExobioError(f"CSV-Datei nicht lesbar: {name} ({e.strerror})") from None

    if not lines:
        return lines

    probe = next(csv.reader([lines[0]]))
    if len(probe) == 1 and "," in probe[0]:
        # Ganze Zeile ist ein einziges Feld -> auspacken
        log("HINWEIS: Doppelt kodiertes CSV erkannt, wird automatisch entpackt.", err=True)
        return [next(csv.reader([ln]))[0] if ln else ln for ln in lines]

    return lines


def load_spansh(path, log=default_log):
    """Liest Spansh-Export. Gibt dict system -> {"bodies": set, "coords": dict|None} zurueck."""
    systems = defaultdict(lambda: {"bodies": set(), "coords": None})

    lines = unwrap_double_encoded(path, log)
    reader = csv.DictReader(lines)
    fields = reader.fieldnames or []

    sys_col = pick_col(fields, SYSTEM_COLS)
    if not sys_col:
        raise ExobioError(f"Keine System-Spalte gefunden. Header: {fields}")

    body_col = pick_col(fields, BODY_COLS)
    xcol = pick_col(fields, COORD_COLS["x"])
    ycol = pick_col(fields, COORD_COLS["y"])
    zcol = pick_col(fields, COORD_COLS["z"])
    has_coords = all((xcol, ycol, zcol))
    if not has_coords:
        raise ExobioError(f"{Path(path).name} hat keine Spalten X, Y, Z. In Spansh beim Export "
                          f"die Koordinaten mit auswaehlen oder die Spansh-Suche online nutzen.")

    log(f"System-Spalte: '{sys_col}' | Body-Spalte: '{body_col}' | Koordinaten in CSV: ja")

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


def header_fields(line):
    """Spaltennamen aus einer CSV-Kopfzeile, auch bei doppelt kodiertem Header."""
    fields = next(csv.reader([line.strip()]), [])
    if len(fields) == 1 and "," in fields[0]:
        fields = next(csv.reader([fields[0]]), [])
    return fields


def is_body_search_header(line):
    """Spansh-Bodysuche: System-Spalte UND Body-Spalte. Andere Spansh-Exporte
    (z. B. Routenplaner/exact-plotter) haben 'System Name', aber keine Body-Spalte."""
    fields = header_fields(line)
    return bool(pick_col(fields, SYSTEM_COLS) and pick_col(fields, BODY_COLS))


def find_spansh_csv():
    """Sucht den neuesten Spansh-Bodysuche-Export im aktuellen Ordner und in Downloads.
    Eigene route*.csv werden ignoriert.
    Rueckgabe: (Pfad oder None, Liste uebersprungener Spansh-Exporte ohne Body-Spalte)."""
    candidates, skipped = [], []
    for folder in (Path.cwd(), Path.home() / "Downloads"):
        if not folder.is_dir():
            continue
        for p in folder.glob("*.csv"):
            if p.name.lower().startswith("route"):
                continue
            try:
                with open(p, encoding="utf-8-sig", errors="ignore") as f:
                    first = f.readline()
            except OSError:
                continue
            if is_body_search_header(first):
                candidates.append(p)
            elif "System Name" in first:
                skipped.append(p)
    if not candidates:
        return None, skipped
    return max(candidates, key=lambda p: p.stat().st_mtime), skipped


# ----------------------------
# ROUTE: Routing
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


def short_body_names(system, bodies):
    """Kuerzt Body-Namen fuers FSS: 'Sys AB-C d1-2 A 2' -> 'A 2'.
    Platzhalter (row_N, wenn die CSV keine Body-Spalte hat) werden ignoriert."""
    out = []
    for b in bodies:
        if b.startswith("row_"):
            continue
        if b.lower().startswith(system.lower()):
            b = b[len(system):].strip() or b
        out.append(b)
    return sorted(out)


# Bekannte Ziele fuer den Korridor-Modus (Koordinaten wie in der Galaxy Map)
KNOWN_TARGETS = {
    "sagittarius a*": (25.21875, -20.90625, 25899.96875),
    "colonia": (-9530.5, -910.28125, 19808.125),
    "beagle point": (-1111.5625, -134.21875, 65269.75),
    "sol": (0.0, 0.0, 0.0),
}


def resolve_target(name=None, coords=None):
    """Korridor-Ziel als {x,y,z} oder None. Unbekannter Name -> ExobioError."""
    if coords:
        return dict(zip("xyz", coords))
    if name:
        key = name.strip().lower()
        if key not in KNOWN_TARGETS:
            raise ExobioError(f"Ziel '{name}' unbekannt. Bekannt: "
                              f"{', '.join(t.title() for t in KNOWN_TARGETS)}. "
                              f"Alternative: --ziel-coords X Y Z")
        return dict(zip("xyz", KNOWN_TARGETS[key]))
    return None


def corridor_order(start, target, nodes, max_offset=None):
    """Sortiert Ziele entlang der Linie Start -> Ziel.
    t = wie weit ein System auf der Linie vorankommt (ly ab Start),
    offset = seitlicher Abstand zur Linie (ly).
    Systeme hinter dem Start oder hinter dem Ziel fliegen raus,
    mit max_offset zusaetzlich alles, was zu weit seitlich liegt."""
    d = [target[k] - start[k] for k in "xyz"]
    length = math.sqrt(sum(c * c for c in d))
    if length < 1:
        return nodes, []
    u = [c / length for c in d]
    kept, dropped = [], []
    for n in nodes:
        v = [n[k] - start[k] for k in "xyz"]
        t = sum(a * b for a, b in zip(v, u))
        proj = [start[k] + t * uk for k, uk in zip("xyz", u)]
        offset = math.sqrt(sum((n[k] - pk) ** 2 for k, pk in zip("xyz", proj)))
        n["t"], n["offset"] = t, offset
        if t < 0 or t > length or (max_offset is not None and offset > max_offset):
            dropped.append(n)
        else:
            kept.append(n)
    kept.sort(key=lambda n: n["t"])
    return kept, dropped


def total_length(route):
    return sum(dist(route[k], route[k + 1]) for k in range(len(route) - 1))


# ----------------------------
# SPANSH-SUCHE (online statt CSV-Export)
# ----------------------------
# Spansh hat keine offiziell dokumentierte API; das sind die Aufrufe, die die Website selbst
# nutzt. Aendert Spansh etwas, kommt eine FEHLER-Meldung; der CSV-Weg bleibt unberuehrt.
SPANSH_API = "https://spansh.co.uk/api"
SPANSH_USER_AGENT = "exobio-route-tool (python urllib)"
SPANSH_PAGE_SIZE = 500        # Treffer pro Abruf (so viel liefert auch die Website)
SPANSH_MAX_BODIES = 10000     # mehr nennt Spansh nicht
SPANSH_PAUSE_S = 1.0          # Pause zwischen zwei Abrufen, Spansh nicht ueberlasten

# Eingebaute Suche: High metal content worlds mit duenner Atmosphaere, max. 0,27 g
SPANSH_DEFAULT_SEARCH = {
    "filters": {
        "subtype": {"value": ["High metal content world"]},
        "gravity": {"comparison": "<=>", "value": [0, 0.27]},
        "atmosphere": {"value": [
            "Hot thin Carbon dioxide", "Hot thin Sulphur dioxide", "Thin Carbon dioxide",
            "Thin Carbon dioxide-rich", "Thin Sulphur dioxide", "Thin Water", "Thin Water-rich",
            "Thin Oxygen", "Thin Ammonia", "Thin Ammonia and Oxygen", "Thin Ammonia-rich",
        ]},
    },
    "sort": [{"distance": {"direction": "asc"}}],
}

_UUID_RE = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
                      r"[0-9A-Fa-f]{12}")


def spansh_search_id(text):
    """Such-ID aus einer Spansh-URL (.../bodies/search/<ID>/1) oder der ID selbst."""
    m = _UUID_RE.search(text or "")
    if not m:
        raise ExobioError("Keine Spansh-Such-ID erkannt. Erwartet wird ein Link wie "
                          "https://www.spansh.co.uk/bodies/search/<ID>/1")
    return m.group(0).upper()


# Bekannte Fehlertexte der Spansh-API, auf Deutsch
SPANSH_ERRORS = {
    "could not find starting system": "Startsystem ist Spansh nicht bekannt (unerforscht?). "
                                      "Ein System weiterspringen oder einen Start eingeben.",
    "could not find finishing system": "Zielsystem ist Spansh nicht bekannt (Schreibweise "
                                       "pruefen).",
    "could not find destination system": "Zielsystem ist Spansh nicht bekannt (Schreibweise "
                                         "pruefen).",
}


# Fehlertexte, bei denen Spansh ein System nicht kennt -> welches Ende der Route
SPANSH_UNKNOWN = {"could not find starting system": "source",
                  "could not find finishing system": "destination",
                  "could not find destination system": "destination"}


class SpanshUnknownSystem(ExobioError):
    """Spansh kennt Start- oder Zielsystem nicht; which = 'source' oder 'destination'."""

    def __init__(self, msg, which):
        super().__init__(msg)
        self.which = which


def _spansh_error(text, prefix):
    """Fehler aus einem Spansh-Fehlertext, auf Deutsch, mit passender Klasse."""
    key = text.strip().lower()
    msg = prefix + SPANSH_ERRORS.get(key, text.strip())
    if key in SPANSH_UNKNOWN:
        return SpanshUnknownSystem(msg, SPANSH_UNKNOWN[key])
    return ExobioError(msg)


def _spansh_error_text(err):
    """Roher Fehlertext aus einer Spansh-Fehlerantwort ({"error": "..."}), sonst ''."""
    try:
        data = json.loads(err.read().decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return ""
    text = data.get("error") if isinstance(data, dict) else None
    if not isinstance(text, str):
        return ""
    return text.strip()


def spansh_call(method, path, body=None, form=None):
    """Ein Aufruf der Spansh-API: body als JSON oder form als Formular (Galaxy Plotter).
    Rueckgabe: JSON (dict). Fehler als ExobioError."""
    headers = {"User-Agent": SPANSH_USER_AGENT, "Accept": "application/json"}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form, doseq=True).encode("utf-8")  # Listen: Feld mehrfach
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(SPANSH_API + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        detail = _spansh_error_text(e)
        if e.code == 404:
            raise ExobioError("Spansh: Suche nicht gefunden (Link pruefen).") from None
        if e.code == 400:
            if detail:
                raise _spansh_error(detail, "Spansh hat die Anfrage abgelehnt: ") from None
            raise ExobioError("Spansh hat die Suche abgelehnt (HTTP 400). Filter der "
                              "Suche oder Startposition pruefen.") from None
        raise ExobioError(f"Spansh antwortet mit HTTP {e.code}. Spaeter erneut "
                          f"versuchen.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise ExobioError(f"Spansh nicht erreichbar ({reason}). Internet pruefen oder "
                          f"den CSV-Export nutzen.") from None
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        result = None
    if not isinstance(result, dict):
        raise ExobioError("Spansh: unerwartete Antwort (Format geaendert?). "
                          "Den CSV-Export nutzen.")
    return result


def spansh_load_search(search_id, call=spansh_call):
    """Filter und Sortierung einer gespeicherten Spansh-Suche (ohne Referenzsystem)."""
    data = call("GET", f"/bodies/search/recall/{search_id}")
    search = data.get("search")
    if not isinstance(search, dict) or not isinstance(search.get("filters"), dict):
        raise ExobioError("Spansh: gespeicherte Suche hat kein bekanntes Format.")
    return {"filters": search["filters"], "sort": search.get("sort") or []}


def spansh_fetch_bodies(search=None, coords=None, system=None, max_bodies=2000,
                        log=default_log, call=spansh_call, pause=SPANSH_PAUSE_S):
    """Holt die Treffer einer Body-Suche, nach Entfernung von coords {x,y,z} (bevorzugt,
    klappt auch in Systemen, die Spansh nicht kennt) bzw. vom Systemnamen system.
    Rueckgabe: Liste von {"system", "body", "x", "y", "z"}."""
    search = search or SPANSH_DEFAULT_SEARCH
    max_bodies = max(1, min(int(max_bodies), SPANSH_MAX_BODIES))
    query = {"filters": search["filters"], "sort": search.get("sort") or [],
             "size": SPANSH_PAGE_SIZE}
    if coords is not None:
        query["reference_coords"] = {k: coords[k] for k in ("x", "y", "z")}
    elif system:
        query["reference_system"] = system
    else:
        raise ExobioError("Spansh-Suche braucht eine Startposition (System oder Koordinaten).")

    bodies, page = [], 0
    while len(bodies) < max_bodies:
        if page and pause:
            time.sleep(pause)
        data = call("POST", "/bodies/search", dict(query, page=page))
        results, count = data.get("results"), data.get("count")
        if not isinstance(results, list):
            raise ExobioError("Spansh: Antwort ohne Trefferliste (Format geaendert?).")
        for r in results:
            try:
                bodies.append({"system": r["system_name"], "body": r["name"],
                               "x": float(r["system_x"]), "y": float(r["system_y"]),
                               "z": float(r["system_z"])})
            except (KeyError, TypeError, ValueError):
                raise ExobioError("Spansh: Treffer ohne Systemname oder Koordinaten "
                                  "(Format geaendert?).") from None
        total = min(count, SPANSH_MAX_BODIES) if isinstance(count, int) else None
        log(f"Spansh: {len(bodies)} von {total if total is not None else '?'} Bodies geholt")
        page += 1
        if len(results) < SPANSH_PAGE_SIZE or (total is not None and len(bodies) >= total):
            break
    return bodies[:max_bodies]


def spansh_systems(bodies):
    """Treffer -> dict system -> {"bodies": set, "coords": dict} (wie load_spansh)."""
    systems = {}
    for b in bodies:
        e = systems.setdefault(b["system"], {"bodies": set(), "coords": None})
        e["bodies"].add(b["body"])
        e["coords"] = {"x": b["x"], "y": b["y"], "z": b["z"]}
    return systems


# Odyssey kam am 19.05.2021 auf den PC. "Vor Odyssey" = Body zuletzt aktualisiert bis einen
# Tag davor (Spansh-Feld updated_at, Datum als JJJJ-MM-TT).
ODYSSEY_RELEASE = "2021-05-19"
PRE_ODYSSEY_UNTIL = "2021-05-18"
PRE_ODYSSEY_FILTER = {"comparison": "<=>", "value": ["2014-01-01", PRE_ODYSSEY_UNTIL]}


def de_date(iso):
    """'2021-05-18' -> '18.05.2021'."""
    return ".".join(reversed(iso.split("-")))


def with_pre_odyssey(search):
    """Kopie der Suche mit Filter 'zuletzt aktualisiert vor Odyssey' (ersetzt einen
    vorhandenen updated_at-Filter)."""
    filters = dict(search["filters"])
    filters["updated_at"] = dict(PRE_ODYSSEY_FILTER, value=list(PRE_ODYSSEY_FILTER["value"]))
    return dict(search, filters=filters)


def fetch_spansh_systems(search_url=None, coords=None, system=None, max_bodies=2000,
                         log=default_log, call=spansh_call, pause=SPANSH_PAUSE_S,
                         pre_odyssey=False):
    """Online-Suche fuer plan_route(systems=...). search_url leer = eingebaute Filter,
    sonst Filter der gespeicherten Spansh-Suche (deren Referenzsystem wird ersetzt).
    pre_odyssey: nur Bodies, die Spansh zuletzt vor dem Odyssey-Release aktualisiert hat."""
    if search_url:
        search_id = spansh_search_id(search_url)
        log(f"Spansh-Suche: gespeicherte Suche {search_id}")
        search = spansh_load_search(search_id, call)
    else:
        log("Spansh-Suche: eingebaute Filter (High metal content, duenne Atmosphaere, "
            "<= 0,27 g)")
        search = SPANSH_DEFAULT_SEARCH
    if pre_odyssey:
        if "updated_at" in search["filters"]:
            log("HINWEIS: Datumsfilter der gespeicherten Suche wird durch 'vor Odyssey' ersetzt.",
                err=True)
        search = with_pre_odyssey(search)
        log(f"Spansh-Suche: nur Bodies, zuletzt aktualisiert bis {de_date(PRE_ODYSSEY_UNTIL)} "
            f"(vor Odyssey)")
    bodies = spansh_fetch_bodies(search, coords=coords, system=system,
                                 max_bodies=max_bodies, log=log, call=call, pause=pause)
    return spansh_systems(bodies)


# ----------------------------
# GALAXY PLOTTER (Spansh, Schiff aus dem Journal)
# ----------------------------
# FSD-Werte wie auf spansh.co.uk (Quelle dort: coriolis-data). class1 = E ... class5 = A.
# Je Groesse (optimale Masse t, max. Treibstoff pro Sprung t) fuer class1..class5.
_FSD_STD = {
    2: [(48, 0.6), (54, 0.6), (60, 0.6), (75, 0.8), (90, 0.9)],
    3: [(80, 1.2), (90, 1.2), (100, 1.2), (125, 1.5), (150, 1.8)],
    4: [(280, 2.0), (315, 2.0), (350, 2.0), (437.5, 2.5), (525, 3.0)],
    5: [(560, 3.3), (630, 3.3), (700, 3.3), (875, 4.1), (1050, 5.0)],
    6: [(960, 5.3), (1080, 5.3), (1200, 5.3), (1500, 6.6), (1800, 8.0)],
    7: [(1440, 8.5), (1620, 8.5), (1800, 8.5), (2250, 10.6), (2700, 12.8)],
}
_FSD_SCO = {  # Supercruise-Overcharge-Antriebe
    2: [(60, 0.6), (90, 0.9), (90, 0.9), (90, 0.9), (100, 1.0)],
    3: [(100, 1.2), (150, 1.8), (150, 1.8), (150, 1.8), (167, 1.9)],
    4: [(350, 2.0), (525, 3.0), (525, 3.0), (525, 3.0), (585, 3.2)],
    5: [(700, 3.3), (1050, 5.0), (1050, 5.0), (1050, 5.0), (1175, 5.2)],
    6: [(1200, 5.3), (1800, 8.0), (1800, 8.0), (1800, 8.0), (2000, 8.3)],
    7: [(1800, 8.5), (2700, 12.8), (2700, 12.8), (2700, 12.8), (3000, 13.1)],
    8: [(2800, 13.6), (4200, 20.4), (4200, 20.4), (4200, 20.4), (4670, 20.7)],
}
_FUELMUL_STD = (0.011, 0.01, 0.008, 0.01, 0.012)
_FUELMUL_SCO = (0.008, 0.012, 0.012, 0.012, 0.013)
_FUELPOWER = {2: 2.0, 3: 2.15, 4: 2.3, 5: 2.45, 6: 2.6, 7: 2.75, 8: 2.9}
GFSB_BOOST = {f"int_guardianfsdbooster_size{s}": b
              for s, b in ((1, 4.0), (2, 6.0), (3, 7.75), (4, 9.25), (5, 10.5))}


def _fsd_table():
    table = {}
    for prefix, sizes, fuelmul in (("int_hyperdrive", _FSD_STD, _FUELMUL_STD),
                                   ("int_hyperdrive_overcharge", _FSD_SCO, _FUELMUL_SCO)):
        for size, rows in sizes.items():
            for cls, (optmass, maxfuel) in enumerate(rows, 1):
                table[f"{prefix}_size{size}_class{cls}"] = {
                    "optmass": optmass, "maxfuel": maxfuel, "fuelmul": fuelmul[cls - 1],
                    "fuelpower": _FUELPOWER[size]}
    table["int_hyperdrive_overcharge_size8_class5_overchargebooster_mkii"] = {
        "optmass": 4670, "maxfuel": 6.8, "fuelmul": 0.011, "fuelpower": 2.5025,
        "supercharge": 6}
    return table


FSD_DATA = _fsd_table()

# Standard wie vom Nutzer auf der Website genutzt (Supercharge, jede Scoop-Gelegenheit, Optimistic)
GALAXY_OPTIONS = {"use_supercharge": True, "refuel_every_scoopable": True,
                  "use_injections": False, "use_injections_when_required": False,
                  "exclude_secondary": False, "algorithm": "optimistic",
                  "is_supercharged": False}
# Routing-Algorithmen des Plotters: Wert fuer Spansh -> Name auf der Website
GALAXY_ALGORITHMS = {"beam": "Beam", "fuel": "Fuel", "fuel_jumps": "Fuel Jumps",
                     "guided": "Guided", "optimistic": "Optimistic",
                     "pessimistic": "Pessimistic"}
GALAXY_POLL_S = 2.0
GALAXY_TIMEOUT_S = 600
PLOTTER_FILE = "route_plotter.csv"


def latest_loadout(base=None):
    """Letztes Loadout-Event (aktuelles Schiff), vom neuesten Journal rueckwaerts gesucht."""
    base = Path(base) if base else journal_dir()
    for path in reversed(journal_files(base)):
        found = None
        for ev in read_file_events(path):
            if ev.get("event") == "Loadout":
                found = ev
        if found:
            return found
    return None


def ship_from_loadout(ev):
    """Sprungwerte fuer den Galaxy Plotter aus einem Loadout-Event (wie Spansh aus SLEF).
    Schiffsname und Kennung werden nicht uebernommen."""
    if not ev:
        raise ExobioError("Kein Schiff im Journal gefunden (Elite einmal mit dem Schiff "
                          "starten).")
    modules = ev.get("Modules") or []
    fsd = next((m for m in modules if str(m.get("Slot", "")).lower() == "frameshiftdrive"),
               None)
    if fsd is None:
        raise ExobioError("Schiff ohne Frameshift-Antrieb im Journal.")
    item = str(fsd.get("Item", "")).lower()
    data = FSD_DATA.get(item)
    if data is None:
        raise ExobioError(f"Frameshift-Antrieb '{item}' ist unbekannt (neues Modul?).")
    optmass, maxfuel = float(data["optmass"]), float(data["maxfuel"])
    for mod in (fsd.get("Engineering") or {}).get("Modifiers") or []:
        label = str(mod.get("Label", "")).lower()
        try:
            if label == "fsdoptimalmass":
                optmass = float(mod["Value"])
            elif label == "maxfuelperjump":
                maxfuel = float(mod["Value"])
        except (KeyError, TypeError, ValueError):
            continue
    try:
        fuel = ev["FuelCapacity"]
        tank, reserve = float(fuel["Main"]), float(fuel.get("Reserve") or 0)
        unladen = float(ev["UnladenMass"])
    except (KeyError, TypeError, ValueError):
        raise ExobioError("Schiffsdaten im Journal unvollstaendig (Masse/Tank fehlen).") from None
    boost = 0.0
    for m in modules:
        boost = max(boost, GFSB_BOOST.get(str(m.get("Item", "")).lower(), 0.0))
    return {
        "ship": str(ev.get("Ship") or ""),
        "optimal_mass": optmass, "max_fuel_per_jump": maxfuel,
        "fuel_multiplier": data["fuelmul"], "fuel_power": data["fuelpower"],
        "tank_size": tank, "internal_tank_size": reserve, "base_mass": unladen + reserve,
        "range_boost": boost, "supercharge_multiplier": data.get("supercharge", 4),
        "injection_multiplier": 2,
        "journal_range": ev.get("MaxJumpRange"),
    }


def max_jump_range(ship):
    """Sprungweite mit leerem Frachtraum und Treibstoff fuer genau einen Sprung
    (so rechnet Elite MaxJumpRange im Loadout)."""
    mass = ship["base_mass"] - ship["internal_tank_size"] + ship["max_fuel_per_jump"]
    reach = (ship["max_fuel_per_jump"] / ship["fuel_multiplier"]) ** (1 / ship["fuel_power"])
    return ship["optimal_mass"] / mass * reach + ship["range_boost"]


def _spansh_job(path, form, log, call, pause, timeout_s, clock):
    """Routen-Auftrag an Spansh (Formular-POST -> Job) und Ergebnis abholen, bis fertig.
    Rueckgabe: Antwort von /results/<job> mit status 'ok'."""
    data = call("POST", path, form=form)
    job = data.get("job")
    if not job:
        raise ExobioError(f"Spansh: Routen-Auftrag abgelehnt ({data.get('error') or data}).")
    started, next_log = clock(), 10
    while True:
        if pause:
            time.sleep(pause)
        data = call("GET", f"/results/{job}")
        status = data.get("status")
        if status == "ok":
            return data
        if status == "error":
            err = str(data.get("error") or "unbekannter Fehler")
            raise _spansh_error(err, "Spansh konnte keine Route berechnen: ")
        if status != "queued":
            raise ExobioError(f"Spansh: unerwarteter Status '{status}' (Format geaendert?).")
        waited = clock() - started
        if waited > timeout_s:
            raise ExobioError(f"Spansh rechnet laenger als {timeout_s // 60} min. "
                              f"Spaeter erneut versuchen.")
        if waited >= next_log:
            log(f"Spansh rechnet noch ... ({waited:.0f} s)")
            next_log += 10


def supercharged_after(ev, charged):
    """Aufgeladen-Zustand nach einem Journal-Event: JetConeBoost (Strahl eines Neutronensterns
    oder Weissen Zwergs) laedt auf, der naechste Hyperraumsprung verbraucht die Ladung."""
    name = ev.get("event")
    if name == "JetConeBoost":
        return True
    if name in ("FSDJump", "Died", "Resurrect"):
        return False
    return charged


def is_supercharged(base=None):
    """Ist das Schiff gerade aufgeladen? Nur das neueste Journal (neue Sitzung = nicht
    aufgeladen, bis wieder ein JetConeBoost kommt)."""
    base = Path(base) if base else journal_dir()
    files = journal_files(base)
    charged = False
    if files:
        for ev in read_file_events(files[-1]):
            charged = supercharged_after(ev, charged)
    return charged


def spansh_galaxy_route(source, destination, ship, options=None, log=default_log,
                        call=spansh_call, pause=GALAXY_POLL_S, timeout_s=GALAXY_TIMEOUT_S,
                        clock=time.monotonic):
    """Route per Spansh Galaxy Plotter. Rueckgabe: Knoten wie bei plan_route
    (name, bodies=0, body_names = Hinweise wie 'tanken', x/y/z), Start zuerst."""
    opts = dict(GALAXY_OPTIONS, **(options or {}))
    if opts["algorithm"] not in GALAXY_ALGORITHMS:
        raise ExobioError(f"Galaxy Plotter: unbekannter Algorithmus '{opts['algorithm']}'.")
    form = {
        "source": source, "destination": destination,
        "is_supercharged": int(bool(opts["is_supercharged"])),
        "use_supercharge": int(bool(opts["use_supercharge"])),
        "use_injections": int(bool(opts["use_injections"])),
        "use_injections_when_required": int(bool(opts["use_injections_when_required"])),
        "exclude_secondary": int(bool(opts["exclude_secondary"])),
        "refuel_every_scoopable": int(bool(opts["refuel_every_scoopable"])),
        "fuel_power": ship["fuel_power"], "fuel_multiplier": ship["fuel_multiplier"],
        "optimal_mass": ship["optimal_mass"], "base_mass": ship["base_mass"],
        "tank_size": ship["tank_size"], "internal_tank_size": ship["internal_tank_size"],
        "reserve_size": 0, "max_fuel_per_jump": ship["max_fuel_per_jump"],
        "range_boost": ship["range_boost"], "max_time": 60, "cargo": 0, "algorithm": opts["algorithm"],
        "supercharge_multiplier": ship["supercharge_multiplier"],
        "injection_multiplier": ship["injection_multiplier"],
    }
    if opts["is_supercharged"]:
        log("Schiff ist bereits aufgeladen (Neutronenstern): erster Sprung mit Supercharge.")
    log(f"Galaxy Plotter: {source} -> {destination}")
    data = _spansh_job("/generic/route", form, log, call, pause, timeout_s, clock)
    jumps = (data.get("result") or {}).get("jumps")
    if not isinstance(jumps, list) or not jumps:
        raise ExobioError("Spansh: Route ohne Spruenge (Format geaendert?).")
    route = []
    for j in jumps:
        try:
            node = {"name": str(j["name"]), "bodies": 0, "x": float(j["x"]),
                    "y": float(j["y"]), "z": float(j["z"])}
        except (KeyError, TypeError, ValueError):
            raise ExobioError("Spansh: Sprung ohne Name oder Koordinaten "
                              "(Format geaendert?).") from None
        notes = []
        if j.get("has_neutron"):
            notes.append("Neutronenstern")
        if j.get("must_inject"):
            notes.append("FSD-Injektion")
        if j.get("must_refuel"):
            notes.append("tanken")
        node["body_names"] = notes
        route.append(node)
    total = sum(dist(a, b) for a, b in zip(route, route[1:]))
    n_refuel = sum("tanken" in n["body_names"] for n in route)
    n_neutron = sum("Neutronenstern" in n["body_names"] for n in route)
    log(f"Galaxy Plotter: {len(route) - 1} Spruenge, {total:.0f} ly, "
        f"{n_neutron} Neutronensterne, {n_refuel} Tankstopps")
    return route


NOT_IN_SPANSH = "nicht bei Spansh"


def _xyz(coords):
    """(x, y, z) aus einem Tupel/einer Liste oder einem dict mit x/y/z."""
    if isinstance(coords, dict):
        return float(coords["x"]), float(coords["y"]), float(coords["z"])
    x, y, z = coords
    return float(x), float(y), float(z)


def spansh_nearest_system(coords, call=spansh_call):
    """Naechstes System, das Spansh kennt (ohne Filter): {name, x, y, z, distance}."""
    x, y, z = _xyz(coords)
    data = call("GET", "/nearest?" + urllib.parse.urlencode({"x": x, "y": y, "z": z}))
    s = data.get("system")
    try:
        return {"name": str(s["name"]), "x": float(s["x"]), "y": float(s["y"]),
                "z": float(s["z"]), "distance": float(s.get("distance") or 0.0)}
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ExobioError("Spansh: kein System in der Naehe gefunden "
                          "(Format geaendert?).") from None


def spansh_system_coords(name, call=spansh_call):
    """Koordinaten (x, y, z) eines Systems laut Spansh (exakter Name), sonst None."""
    data = call("GET", "/search/systems?" + urllib.parse.urlencode({"q": name.strip()}))
    for s in data.get("results") or []:
        if isinstance(s, dict) and str(s.get("name", "")).lower() == name.strip().lower():
            try:
                return _xyz(s)
            except (KeyError, TypeError, ValueError):
                return None
    return None


def parse_coords(text):
    """Galaxie-Koordinaten aus einer Eingabe wie '67.5 / -119.5 / 24.8', '1 2 3', '1;2;3'
    oder '1,5 / 2 / 3' (Komma als Dezimalzeichen). Rueckgabe (x, y, z) oder None."""
    parts = [t for t in re.split(r"[\s/;]+", (text or "").strip()) if t]
    if len(parts) == 1:
        parts = parts[0].split(",")
    if len(parts) != 3:
        return None
    try:
        return tuple(float(t.replace(",", ".")) for t in parts)
    except ValueError:
        return None


def fmt_coords(coords):
    """(x, y, z) als Text wie im Zielfeld: '67.5 / -119.47 / 24.84'."""
    return " / ".join(f"{v:.2f}".rstrip("0").rstrip(".") for v in _xyz(coords))


def system_coords_from_journal(name, base=None):
    """Koordinaten (StarPos) eines Systems, in dem man schon war, aus den Journals
    (neuestes zuerst). None = dort nie gewesen."""
    base = Path(base) if base else journal_dir()
    want = name.strip().lower()
    for path in reversed(journal_files(base)):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if want not in text.lower():  # schnell: Datei ohne den Namen ueberspringen
            continue
        for line in reversed(text.splitlines()):
            if want not in line.lower():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if (ev.get("event") in ("FSDJump", "Location", "CarrierJump")
                    and str(ev.get("StarSystem", "")).strip().lower() == want):
                try:
                    return _xyz(ev["StarPos"])
                except (KeyError, TypeError, ValueError):
                    pass
    return None


def locate_target(name, base=None):
    """Koordinaten eines Ziels, das Spansh nicht kennt: bekannte Ziele, sonst Journal."""
    key = name.strip().lower()
    if key in KNOWN_TARGETS:
        return KNOWN_TARGETS[key]
    return system_coords_from_journal(name, base)


def plot_galaxy_route(source, destination, ship, options=None, log=default_log,
                      call=spansh_call, source_coords=None, dest_coords=None, locate=None,
                      **wait):
    """spansh_galaxy_route mit Ausweichen: Kennt Spansh Start oder Ziel nicht (gerade erst
    entdeckt, exotisch), wird ab/bis zum naechstgelegenen bekannten System geplottet (Spansh
    /nearest, ohne Filter) und das echte System als Zeile davor/dahinter gesetzt
    (Hinweis NOT_IN_SPANSH).

    source_coords: Koordinaten des Starts (aus dem Journal)
    destination:   Zielname; None, wenn das Ziel nur als dest_coords angegeben ist
    dest_coords:   Koordinaten des Ziels (Eingabe 'X / Y / Z')
    locate:        name -> (x, y, z) oder None fuer ein unbekanntes Ziel; Standard
                   locate_target (bekannte Ziele, eigene Journals)
    wait:          pause / timeout_s / clock fuer spansh_galaxy_route"""
    find = locate or locate_target
    coords = {"source": source_coords, "destination": dest_coords}
    names = {"source": source, "destination": destination}
    real: dict[str, dict | None] = {"source": None, "destination": None}

    def detour(which, name):
        """Ausweichen auf das naechste bekannte System; False = keine Koordinaten."""
        xyz = coords[which] or (find(name) if which == "destination" and name else None)
        if not xyz:
            return False
        near = spansh_nearest_system(xyz, call=call)
        if name and near["name"].strip().lower() == name.strip().lower():
            raise ExobioError(f"Spansh kennt {name} in der Umgebungssuche, plottet aber nicht "
                              f"dorthin. Spaeter erneut versuchen.")
        names[which] = near["name"]
        if name is None and near["distance"] < 1:  # Koordinaten treffen ein bekanntes System
            return True
        x, y, z = _xyz(xyz)
        real[which] = {"name": name or fmt_coords(xyz), "bodies": 0, "x": x, "y": y, "z": z,
                       "body_names": [NOT_IN_SPANSH]}
        what, way = (("Startsystem", "beginnt") if which == "source"
                     else ("Zielsystem", "endet"))
        why = (f"{what} {name} ist Spansh nicht bekannt." if name
               else f"Ziel sind Koordinaten ({fmt_coords(xyz)}).")
        log(f"HINWEIS: {why} Die Route {way} beim naechsten bekannten System {near['name']} "
            f"({near['distance']:.1f} ly entfernt).", err=True)
        return True

    tried = set()  # Enden, fuer die schon ausgewichen wurde
    if destination is None:
        if not dest_coords:
            raise ExobioError("Galaxy Plotter: kein Ziel angegeben.")
        detour("destination", None)
        tried.add("destination")
    while True:
        try:
            route = spansh_galaxy_route(names["source"], names["destination"], ship, options,
                                        log=log, call=call, **wait)
            break
        except SpanshUnknownSystem as e:
            if e.which in tried:
                raise  # schon ausgewichen und trotzdem unbekannt
            tried.add(e.which)
            if not detour(e.which, names[e.which]):
                raise  # keine Koordinaten (Tippfehler?): Meldung von Spansh passt
    if real["source"]:
        route.insert(0, real["source"])
    if real["destination"]:
        route.append(real["destination"])
    return route


# --- Carrier-Route (Spansh Fleet Carrier Router) ---
# Gesamtplatz und Leermasse je Carrier-Art wie auf der Spansh-Website
CARRIER_TYPES = {
    "fleet": {"label": "Fleet Carrier", "journal": "FleetCarrier",
              "capacity": 25000, "mass": 25000},
    "squadron": {"label": "Squadron Carrier", "journal": "SquadronCarrier",
                 "capacity": 60000, "mass": 15000},
}
CARRIER_TANK = 1000  # Tritium im Tank, hoechstens
CARRIER_FILE = "route_carrier.csv"
CARRIER_EVENTS = ("CarrierStats", "CarrierLocation", "CarrierJump", "CarrierJumpRequest",
                   "CarrierJumpCancelled", "CarrierDepositFuel")


def _carrier_kind_of(ev):
    """Carrier-Art eines Events; aeltere Journals kennen nur den Fleet Carrier."""
    return ev.get("CarrierType") or "FleetCarrier"


def carrier_from_journal(kind="fleet", base=None, now=None):
    """Stand des eigenen Carriers aus den Journals. Rueckgabe dict (fehlende Werte None):
    system      Standort: CarrierLocation (beim Spielstart), CarrierJump (an Bord) oder ein
                angemeldeter Sprung, dessen Abflugzeit vorbei ist
    pending     angemeldeter Sprung, der noch nicht los ist (Zielname)
    fuel, used  Tritium im Tank und belegter Platz (t) aus CarrierStats (beim Oeffnen der
                Carrier-Verwaltung) bzw. CarrierDepositFuel
    stats_time  Zeitstempel dieser Werte (aeltere Werte stimmen nach Spruengen nicht mehr)"""
    if kind not in CARRIER_TYPES:
        raise ExobioError(f"Unbekannte Carrier-Art '{kind}'.")
    want = CARRIER_TYPES[kind]["journal"]
    base = Path(base) if base else journal_dir()
    now = now or datetime.now(timezone.utc)
    events = []  # neueste Datei zuerst gesammelt, danach chronologisch verarbeitet

    def newest_id():
        for ev in reversed(events):
            if (ev.get("event") in ("CarrierStats", "CarrierLocation", "CarrierJumpRequest")
                    and _carrier_kind_of(ev) == want and ev.get("CarrierID") is not None):
                return ev["CarrierID"]
        return None

    def complete():
        """Genug gelesen: Werte und Standort des eigenen Carriers gefunden."""
        cid = newest_id()
        return cid is not None and any(
            e.get("event") == "CarrierStats" and e.get("CarrierID") == cid
            for e in events) and any(
            (e.get("event") == "CarrierLocation" and e.get("CarrierID") == cid)
            or (e.get("event") == "CarrierJump" and e.get("MarketID") == cid) for e in events)

    for path in reversed(journal_files(base)):
        chunk = []
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if '"Carrier' not in line:  # schnell: nur Carrier-Events parsen
                        continue
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("event") in CARRIER_EVENTS:
                        chunk.append(ev)
        except OSError:
            continue
        events[:0] = chunk
        if complete():
            break
    cid = newest_id()
    info = {"system": None, "pending": None, "fuel": None, "used": None, "stats_time": None}
    if cid is None:
        return info
    pending = None
    for ev in events:
        name = ev.get("event")
        if name == "CarrierJump":
            if ev.get("MarketID") == cid and ev.get("StarSystem"):
                info["system"], pending = str(ev["StarSystem"]), None
            continue
        if ev.get("CarrierID") != cid:
            continue
        if name == "CarrierLocation" and ev.get("StarSystem"):
            info["system"], pending = str(ev["StarSystem"]), None
        elif name == "CarrierJumpRequest" and ev.get("SystemName"):
            try:
                departure = parse_ts(str(ev.get("DepartureTime", "")))
            except ValueError:
                departure = None
            pending = (str(ev["SystemName"]), departure)
        elif name == "CarrierJumpCancelled":
            pending = None
        elif name == "CarrierStats":
            try:
                space = ev["SpaceUsage"]
                info["used"] = int(space["TotalCapacity"]) - int(space["FreeSpace"])
                info["fuel"] = int(ev["FuelLevel"])
                info["stats_time"] = ev.get("timestamp")
            except (KeyError, TypeError, ValueError):
                pass
        elif name == "CarrierDepositFuel":
            try:
                info["fuel"], info["stats_time"] = int(ev["Total"]), ev.get("timestamp")
            except (KeyError, TypeError, ValueError):
                pass
    if pending:
        target, departure = pending
        if departure is not None and departure <= now:
            info["system"] = target  # Sprung ist erfolgt (man war nicht an Bord)
        else:
            info["pending"] = target
    return info


def spansh_carrier_route(source, destinations, carrier, log=default_log, call=spansh_call,
                         pause=GALAXY_POLL_S, timeout_s=GALAXY_TIMEOUT_S, clock=time.monotonic):
    """Carrier-Route per Spansh Fleet Carrier Router.
    destinations: Liste der Ziele (werden der Reihe nach angeflogen)
    carrier:      {"kind": "fleet"/"squadron", "used": belegter Platz t,
                   "fuel": Tritium im Tank (None = Bedarf berechnen lassen),
                   "market": Tritium im Markt/Laderaum}
    Rueckgabe: Knoten wie bei plan_route, body_names = Hinweise (Tank, nachfuellen)."""
    kind = carrier.get("kind") or "fleet"
    if kind not in CARRIER_TYPES:
        raise ExobioError(f"Unbekannte Carrier-Art '{kind}'.")
    ctype = CARRIER_TYPES[kind]
    destinations = [d.strip() for d in destinations if d and d.strip()]
    if not destinations:
        raise ExobioError("Carrier-Route: bitte ein Ziel eingeben.")
    used = int(carrier.get("used") or 0)
    if not 0 <= used <= ctype["capacity"]:
        raise ExobioError(f"Belegter Platz: 0 bis {ctype['capacity']} t.")
    form = {"source": source, "destinations": destinations, "capacity": ctype["capacity"],
            "mass": ctype["mass"], "capacity_used": used}
    fuel = carrier.get("fuel")
    if fuel is None:
        form["calculate_starting_fuel"] = 1
    else:
        if not 0 <= int(fuel) <= CARRIER_TANK:
            raise ExobioError(f"Tritium im Tank: 0 bis {CARRIER_TANK} t.")
        form.update(calculate_starting_fuel=0, fuel_loaded=int(fuel),
                    tritium_stored=max(int(carrier.get("market") or 0), 0))
    log(f"Carrier-Route ({ctype['label']}, {used} t belegt): {source} -> "
        + " -> ".join(destinations))
    data = _spansh_job("/fleetcarrier/route", form, log, call, pause, timeout_s, clock)
    jumps = (data.get("result") or {}).get("jumps")
    if not isinstance(jumps, list) or not jumps:
        raise ExobioError("Spansh: Carrier-Route ohne Spruenge (Format geaendert?).")
    route, burns = [], []
    for i, j in enumerate(jumps):
        try:
            node = {"name": str(j["name"]), "bodies": 0, "x": float(j["x"]),
                    "y": float(j["y"]), "z": float(j["z"])}
            burn = int(j.get("fuel_used") or 0)
        except (KeyError, TypeError, ValueError):
            raise ExobioError("Spansh: Sprung ohne Name oder Koordinaten "
                              "(Format geaendert?).") from None
        if route and route[-1]["name"].lower() == node["name"].lower():
            continue  # Zwischenziel: Spansh fuehrt es als Ankunft und als Abflug
        node["waypoint"] = bool(0 < i < len(jumps) - 1 and j.get("is_desired_destination"))
        route.append(node)
        burns.append(burn if len(route) > 1 else 0)
    if fuel is None:
        # Spansh rechnet mit leerem Tank: Bedarf = Tank beim Start laut Spansh
        need = int(jumps[0].get("fuel_in_tank") or 0)
        have = carrier.get("have")
        tank, market = (int(have) if have is not None else need), None
    else:
        need, tank, market = None, int(fuel), max(int(carrier.get("market") or 0), 0)
    carrier_fuel_notes(route, burns, tank, need)
    total = sum(dist(a, b) for a, b in zip(route, route[1:]))
    log(f"Carrier-Route: {len(route) - 1} Spruenge, {total:.0f} ly, {sum(burns)} t Tritium")
    if need is not None:
        log(f"Benoetigtes Tritium im Tank beim Start: {need} t")
    log(carrier_fuel_summary(sum(burns), tank if fuel is not None or have is not None else None,
                             market))
    return route


def carrier_fuel_summary(total, tank=None, market=None):
    """Tritium fuer die ganze Route gegen Tank (+ Markt), als Text fuer Meldung/Anzeige."""
    if tank is None:
        return f"Tritium fuer die Route: {total} t"
    have = tank + (market or 0)
    what = f"Tank {tank} t" + (f" + Markt {market} t" if market is not None else "")
    rest = "reicht" if have >= total else f"fehlen {total - have} t"
    return f"Tritium fuer die Route: {total} t ({what}: {rest})"


def carrier_fuel_notes(route, burns, tank, need=None):
    """Tank Sprung fuer Sprung herunterrechnen und Hinweise setzen (body_names). Elite fuellt den
    Tank nicht von selbst: Reicht er fuer den naechsten Sprung nicht mehr, wird dort auf
    CARRIER_TANK nachgetankt (Herkunft egal: Markt, Schiff, Kauf). burns[i] = Verbrauch des
    Sprungs zu route[i]; need = Bedarf laut Spansh (Startzeile im Bedarfsmodus)."""
    for i, node in enumerate(route):
        notes = []
        if i:
            tank -= burns[i]
            node["tritium"] = burns[i]
        if i == 0 and need is not None:
            notes.append(f"Bedarf {need} t Tritium")
        notes.append(f"Tank {tank} t" + (f" (-{burns[i]} t)" if i else ""))
        if i + 1 < len(route) and tank < burns[i + 1]:
            notes.append(f"auf {CARRIER_TANK} t nachtanken")
            tank = CARRIER_TANK
        if node.pop("waypoint", False):
            notes.append("Zwischenziel")
        node["body_names"] = notes


def plan_route(csv_path=None, start=None, start_coords=None, auto_start=None, min_bodies=2,
               target=None, korridor=None, exclude_visited=None, locate=None,
               log=default_log, systems=None):
    """Liest den Export, filtert und berechnet die Route.

    csv_path:        Spansh-Export; alternativ systems (spansh_systems() der Online-Suche)
    start:           Name des Startsystems (bei auto_start dessen Name)
    start_coords:    (x, y, z) direkt angegeben
    auto_start:      Knoten aus find_current_position()
    target:          {x,y,z} fuer den Korridor-Modus (resolve_target), sonst None
    exclude_visited: Menge kleingeschriebener Systemnamen (visited_systems), die nicht
                     angeflogen werden sollen; das Startsystem bleibt davon unberuehrt
    locate:          name -> (x, y, z) oder None fuer ein Startsystem, das nicht in der Liste
                     steht; Standard spansh_system_coords (Tests: ohne Netz)

    Rueckgabe: dict mit "route" (Knotenliste, Index 0 = Start; None, wenn nichts uebrig
    bleibt) und "stats". Fortschrittsmeldungen gehen an log."""
    stats = {}
    result = {"route": None, "stats": stats}

    if systems is None:
        systems = load_spansh(csv_path, log)
        log(f"Systeme in CSV: {len(systems)}")
    else:
        log(f"Systeme in der Spansh-Suche: {len(systems)}")
    stats["systems_csv"] = len(systems)

    filtered = {n: e for n, e in systems.items() if len(e["bodies"]) >= min_bodies}
    stats["systems_filtered"] = len(filtered)
    log(f"Systeme mit >= {min_bodies} Bodies: {len(filtered)}")

    if exclude_visited is not None:
        # Startsystem behalten: es wird unten als Startpunkt aus der Liste genommen
        start_key = (start or "").strip().lower()
        excluded = [n for n in filtered
                    if n.lower() in exclude_visited and n.lower() != start_key]
        for n in excluded:
            del filtered[n]
        stats["excluded_visited"] = len(excluded)
        log(f"Davon kuerzlich besucht und ausgeschlossen: {len(excluded)} "
            f"-> uebrig: {len(filtered)}")

    if not filtered:
        log("Nichts uebrig nach Filter. --min-bodies senken oder Suche in Spansh anpassen.")
        return result

    # Koordinaten kommen aus der CSV bzw. der Spansh-Suche; Zeilen ohne Werte fallen raus
    nodes = []
    skipped = []
    for name, e in filtered.items():
        coords = e["coords"]
        if coords is None:
            log(f"UEBERSPRUNGEN (keine Koordinaten): {name}", err=True)
            skipped.append(name)
            continue
        nodes.append({"name": name, "bodies": len(e["bodies"]),
                      "body_names": short_body_names(name, e["bodies"]), **coords})
    stats["skipped"] = skipped

    start_node = None
    # Nur --start-coords ohne --start: Startpunkt hat keinen Systemnamen
    start_name = (start or "Startkoordinaten").strip()
    for n in nodes:
        if n["name"].lower() == start_name.lower():
            start_node = n
            nodes.remove(n)
            break
    if start_node is None and start_coords:
        x, y, z = start_coords
        start_node = {"name": start_name, "bodies": 0, "x": x, "y": y, "z": z}
    if start_node is None and auto_start is not None:
        start_node = auto_start
    if start_node is None:
        c = (locate or spansh_system_coords)(start_name)
        if c is None:
            raise ExobioError(f"Startsystem '{start_name}' ist Spansh nicht bekannt. "
                              f"Alternative: --start-coords X Y Z (Werte aus der Galaxy Map).")
        x, y, z = _xyz(c)
        start_node = {"name": start_name, "bodies": 0, "x": x, "y": y, "z": z}

    if len(nodes) < 1:
        log("Keine Zielsysteme mit Koordinaten.")
        return result

    if target is not None:
        kept, dropped = corridor_order(start_node, target, nodes, korridor)
        line = dist(start_node, target)
        stats.update(corridor_length=line, kept=len(kept), dropped=len(dropped))
        log(f"\nKorridor-Modus: Linie {line:.0f} ly lang | "
            f"{len(kept)} Ziele auf dem Weg, {len(dropped)} aussortiert "
            f"(hinter Start/Ziel" + (f" oder > {korridor:.0f} ly seitlich)"
                                      if korridor is not None else ")"))
        if not kept:
            log("Keine Ziele entlang der Linie. Export oder --korridor pruefen.")
            return result
        route = [start_node] + kept
        nn_len = total_length(route)
        route = two_opt(route)
        opt_len = total_length(route)
        log(f"Sortiert entlang der Linie: {nn_len:.1f} ly | nach 2-opt: "
            f"{opt_len:.1f} ly ({(1 - opt_len / nn_len) * 100:.1f}% gespart)")
    else:
        log(f"\nRoute wird berechnet ({len(nodes)} Ziele)...")
        route = nearest_neighbor(start_node, nodes)
        nn_len = total_length(route)
        route = two_opt(route)
        opt_len = total_length(route)
        log(f"\nNearest Neighbor: {nn_len:.1f} ly | nach 2-opt: {opt_len:.1f} ly "
            f"({(1 - opt_len / nn_len) * 100:.1f}% gespart)")

    stats.update(initial_length=nn_len, length=opt_len)
    result["route"] = route
    return result


ROUTE_COLUMNS = ["System Name", "Bodies", "Jump Distance (LY)", "Body Names"]


def route_rows(route):
    """Tabellenzeilen einer berechneten Route, wie sie in route.csv stehen:
    [{"name", "bodies", "jump", "body_names"}], jump in ly (Start = 0)."""
    rows = []
    for i, n in enumerate(route):
        jump = round(dist(route[i - 1], n), 2) if i > 0 else 0
        rows.append({"name": n["name"], "bodies": n["bodies"], "jump": jump,
                     "body_names": ", ".join(n.get("body_names", []))})
    return rows


def write_route(path, route):
    if path.lower().endswith(".csv"):
        # Format kompatibel zum EDMC-Plugin 'Spansh Router':
        # erwartet mindestens eine Spalte 'System Name'
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(ROUTE_COLUMNS)
            for r in route_rows(route):
                w.writerow([r["name"], r["bodies"], r["jump"], r["body_names"]])
    else:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(n["name"] for n in route) + "\n")


def read_route(path):
    """Liest eine gespeicherte Route (route.csv oder Namensliste .txt) wieder ein.
    Rueckgabe: Zeilen wie route_rows(); fehlende Werte sind None bzw. ''."""
    name = os.path.basename(path)
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError:
        raise ExobioError(f"Routendatei nicht gefunden: {name}") from None
    except (OSError, UnicodeDecodeError) as e:
        raise ExobioError(f"Routendatei nicht lesbar: {name} ({e})") from None

    if not str(path).lower().endswith(".csv"):
        return [{"name": ln.strip(), "bodies": None, "jump": None, "body_names": ""}
                for ln in text.splitlines() if ln.strip()]

    reader = csv.DictReader(text.splitlines())
    if pick_col(reader.fieldnames or [], BODY_COLS):
        # Eine Route hat 'Body Names', der Spansh-Export eine Spalte pro Body
        raise ExobioError(f"{name} ist ein Spansh-Export (Rohdaten), keine berechnete Route.")
    if "System Name" not in (reader.fieldnames or []):
        raise ExobioError(f"Keine Spalte 'System Name' in {name} - ist das eine Route "
                          f"(und nicht der Spansh-Export)?")

    def num(value, conv):
        try:
            return conv(value)
        except (TypeError, ValueError):
            return None

    rows = []
    for r in reader:
        sysname = (r.get("System Name") or "").strip()
        if not sysname:
            continue
        rows.append({"name": sysname,
                     "bodies": num(r.get("Bodies"), int),
                     "jump": num(r.get("Jump Distance (LY)"), float),
                     "body_names": r.get("Body Names") or ""})
    return rows


def save_route(path, route, log=default_log):
    """write_route mit Ausweichdatei, falls die Datei gesperrt ist.
    Rueckgabe: tatsaechlich geschriebener Pfad."""
    try:
        write_route(path, route)
    except PermissionError:
        # Datei ist gesperrt, meistens weil sie noch in Excel o.ae. offen ist
        stem, ext = os.path.splitext(path)
        out = f"{stem}_{time.strftime('%H%M%S')}{ext}"
        log(f"\nHINWEIS: '{path}' ist gesperrt (noch in Excel oder einem "
            f"anderen Programm offen?). Schreibe stattdessen nach '{out}'.", err=True)
        write_route(out, route)
        return out
    return path


# Koordinaten fuer die Routenkarte. route.csv bleibt unveraendert (SpanshRouter-Format),
# die Koordinaten stehen in einer eigenen Datei daneben: route.csv -> route_coords.json
COORDS_SUFFIX = "_coords.json"


def coords_path_for(route_path):
    return os.path.splitext(route_path)[0] + COORDS_SUFFIX


def write_route_coords(path, route, target=None):
    """Schreibt Start, optional Korridor-Ziel und x/y/z aller Routen-Systeme als JSON."""
    data = {
        "version": 1,
        "target": None if target is None else {k: target[k] for k in "xyz"},
        "systems": [{"name": n["name"], "bodies": n["bodies"],
                     "x": n["x"], "y": n["y"], "z": n["z"]} for n in route],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def load_route_coords(path):
    """Gegenstueck zu write_route_coords. None, wenn die Datei fehlt."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise ExobioError(f"Koordinatendatei nicht lesbar: "
                          f"{os.path.basename(path)} ({e})") from None
    if not isinstance(data, dict) or not isinstance(data.get("systems"), list):
        raise ExobioError(f"Koordinatendatei hat ein unbekanntes Format: "
                          f"{os.path.basename(path)}")
    return data


def match_route_coords(rows, data):
    """(x, y, z) je Routenzeile (Zuordnung ueber den Systemnamen), None ohne Koordinaten."""
    by_name = {}
    for s in data.get("systems", []) if data else []:
        try:
            by_name.setdefault(str(s["name"]).lower(),
                               (float(s["x"]), float(s["y"]), float(s["z"])))
        except (KeyError, TypeError, ValueError):
            continue
    return [by_name.get(r["name"].lower()) for r in rows]


def nice_length(max_value):
    """Groesste 'runde' Zahl (1, 2, 5 * 10^n) <= max_value, fuer den Kartenmassstab."""
    if max_value <= 0:
        return 0
    exp = math.floor(math.log10(max_value))
    for m in (5, 2, 1):
        if m * 10 ** exp <= max_value:
            return m * 10 ** exp
    return 10 ** exp


# ----------------------------
# PROBEN AN BORD
# ----------------------------
def short_variant(ev):
    """'Stratum Tectonicas - Green' -> 'Green'."""
    v = ev.get("Variant_Localised") or ""
    return v.rsplit(" - ", 1)[-1] if " - " in v else v


class OnhandTracker:
    """Fuehrt pro Commander die fertig analysierten, unverkauften Proben.
    Events werden einzeln mit feed() eingespielt (auch live moeglich).
    - ScanOrganic mit ScanType "Analyse" -> Probe fertig, kommt dazu
    - SellOrganicData                    -> aelteste passende Probe faellt raus
    - Died                               -> alles weg"""

    def __init__(self):
        self.held = defaultdict(list)     # Commander -> Liste fertiger, unverkaufter Proben
        self.partial = {}                 # Commander -> angefangene Probe oder None
        self.system_names = {}            # SystemAddress -> Systemname
        self.body_names = {}              # (SystemAddress, BodyID) -> Koerpername
        self.cmdr = "?"
        self.last_ts = None
        self.current_system = None        # letztes System aus FSDJump/Location/CarrierJump

    def feed(self, ev):
        etype = ev.get("event")
        self.last_ts = ev.get("timestamp", self.last_ts)

        if etype == "Commander":
            self.cmdr = ev.get("Name", "?")

        elif etype in ("FSDJump", "Location", "CarrierJump") and "SystemAddress" in ev:
            self.system_names[ev["SystemAddress"]] = ev.get("StarSystem")
            self.current_system = ev.get("StarSystem") or self.current_system

        elif etype in ("ApproachBody", "Touchdown", "Scan") and "BodyID" in ev:
            name = ev.get("Body") or ev.get("BodyName")
            if name:
                self.body_names[(ev.get("SystemAddress"), ev["BodyID"])] = name

        elif etype == "ScanOrganic":
            sample = {
                "ts": ev["timestamp"],
                "species": ev.get("Species", ""),
                "species_name": ev.get("Species_Localised") or ev.get("Species", "?"),
                "variant": ev.get("Variant", ""),
                "variant_name": short_variant(ev),
                "where": (ev.get("SystemAddress"), ev.get("Body")),
                "step": ev.get("ScanType"),
            }
            if ev.get("ScanType") == "Analyse":
                self.held[self.cmdr].append(sample)
                self.partial[self.cmdr] = None
            else:
                self.partial[self.cmdr] = sample

        elif etype == "SellOrganicData":
            for sold in ev.get("BioData", []):
                lst = self.held[self.cmdr]
                # aelteste passende Probe entfernen (Variante, sonst Spezies)
                for i, s in enumerate(lst):
                    if (sold.get("Variant") and s["variant"] == sold["Variant"]) or \
                       (not sold.get("Variant") and s["species"] == sold.get("Species")):
                        del lst[i]
                        break

        elif etype == "Died":
            self.held[self.cmdr] = []
            self.partial[self.cmdr] = None

    def where(self, s):
        """Lesbarer Ort einer Probe: Koerpername oder 'System (Body N)'."""
        sysaddr, body_id = s["where"]
        return (self.body_names.get(s["where"])
                or f"{self.system_names.get(sysaddr, sysaddr)} (Body {body_id})")

    def samples(self, cmdr=None):
        """Fertige Proben des (aktuellen) Commanders, aelteste zuerst."""
        return list(self.held.get(self.cmdr if cmdr is None else cmdr, []))

    def partial_sample(self, cmdr=None):
        """Angefangene Probe (Log/Sample) des (aktuellen) Commanders oder None."""
        return self.partial.get(self.cmdr if cmdr is None else cmdr)

    def counts(self, cmdr=None):
        """[((Spezies, Variante), Anzahl), ...] meiste zuerst, dann alphabetisch."""
        c = Counter((s["species_name"], s["variant_name"]) for s in self.samples(cmdr))
        return sorted(c.items(), key=lambda x: (-x[1], x[0]))


SCAN_STAGE = {"Log": "1/3", "Sample": "2/3"}


def load_onhand(base=None):
    """Spielt alle Journals ein. Rueckgabe: (OnhandTracker, JournalWatcher). Der Watcher
    steht genau hinter dem Eingelesenen; seine poll()-Events gehen danach in tracker.feed."""
    base = Path(base) if base is not None else journal_dir()
    if not base.is_dir():
        raise ExobioError(f"Journal-Ordner nicht gefunden: {base}")
    tracker = OnhandTracker()
    files = journal_files(base)
    for path in files[:-1]:
        for ev in read_file_events(path):
            tracker.feed(ev)
    watcher = JournalWatcher(base, path=files[-1] if files else None, offset=0)
    for ev in watcher.poll():
        tracker.feed(ev)
    return tracker, watcher


def compute_onhand(base=None):
    """Spielt alle Journals ein. Rueckgabe: OnhandTracker."""
    return load_onhand(base)[0]


# ----------------------------
# STATISTIK
# ----------------------------
AFK_CAP_S = 600  # Luecken ueber 10 min gelten als AFK und zaehlen nur 10 min


def fmt_cr(n):
    return f"{n:,}".replace(",", ".") + " Cr"


def analyze_file(path):
    """Wertet eine Journal-Datei (= eine Session) aus."""
    first_ts = last_ts = None
    timestamps = []
    jumps = 0
    distance = 0.0
    completed = Counter()   # Spezies -> Anzahl abgeschlossener Proben
    systems_scanned = set()
    sales = []              # Liste von (timestamp, entries, base, bonus)

    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            ts = ev.get("timestamp")
            if ts:
                if first_ts is None:
                    first_ts = ts
                last_ts = ts
                try:
                    timestamps.append(parse_ts(ts))
                except ValueError:
                    pass

            etype = ev.get("event")
            if etype == "FSDJump":
                jumps += 1
                distance += ev.get("JumpDist", 0.0)
            elif etype == "ScanOrganic" and ev.get("ScanType") == "Analyse":
                species = ev.get("Species_Localised") or ev.get("Species", "?")
                completed[species] += 1
                if "SystemAddress" in ev:
                    systems_scanned.add(ev["SystemAddress"])
            elif etype == "SellOrganicData":
                base = bonus = 0
                entries = 0
                for item in ev.get("BioData", []):
                    base += item.get("Value", 0)
                    bonus += item.get("Bonus", 0)
                    entries += 1
                # Das Spiel schreibt beim Verkauf teils zusaetzliche leere Events
                if entries:
                    sales.append((ts, entries, base, bonus))

    if first_ts is None:
        return None

    # Aktive Zeit: Event-Abstaende summieren, Luecken > afk_cap werden gekappt.
    # AFK-Phasen (kaum Events) fallen so weitgehend raus.
    active_s = 0.0
    for a, b in zip(timestamps, timestamps[1:]):
        gap = (b - a).total_seconds()
        if gap > 0:
            active_s += min(gap, AFK_CAP_S)

    return {
        "start": parse_ts(first_ts),
        "end": parse_ts(last_ts),
        "active_h": active_s / 3600,
        "jumps": jumps,
        "distance": distance,
        "completed": completed,
        "systems": len(systems_scanned),
        "sales": sales,
    }


def collect_stats(base=None, days=7, now=None):
    """Sessions (Journal-Dateien) der letzten `days` Tage mit Aktivitaet plus Summen.
    Jede Session ist ein analyze_file-dict mit zusaetzlich span_h, hours (aktive Zeit,
    mind. 0.01 h) und n_samples. now = Bezugszeitpunkt (UTC), Default jetzt."""
    base = Path(base) if base is not None else journal_dir()
    if not base.is_dir():
        raise ExobioError(f"Journal-Verzeichnis nicht gefunden: {base}")

    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    files = sorted(base.glob("Journal.*.log"), key=lambda p: p.stat().st_mtime)

    sessions = []
    totals = {"samples": Counter(), "active_h": 0.0, "jumps": 0, "distance": 0.0,
              "base": 0, "bonus": 0, "entries": 0}

    for jf in files:
        if datetime.fromtimestamp(jf.stat().st_mtime, tz=timezone.utc) < cutoff:
            continue
        s = analyze_file(jf)
        if s is None or (not s["completed"] and not s["sales"] and s["jumps"] == 0):
            continue

        s["span_h"] = max((s["end"] - s["start"]).total_seconds() / 3600, 0.01)
        s["hours"] = max(s["active_h"], 0.01)
        s["n_samples"] = sum(s["completed"].values())
        sessions.append(s)

        totals["samples"] += s["completed"]
        totals["active_h"] += s["hours"]
        totals["jumps"] += s["jumps"]
        totals["distance"] += s["distance"]
        for _, entries, b, bo in s["sales"]:
            totals["entries"] += entries
            totals["base"] += b
            totals["bonus"] += bo

    totals["n_samples"] = sum(totals["samples"].values())
    return {"sessions": sessions, "totals": totals}


# ----------------------------
# OBERFLAECHEN-NAVIGATION (Status.json)
# ----------------------------
STATUS_FILE = "Status.json"

# Eingebaute Ziele (Materialfundorte, vom Nutzer geprueft). Body-Namen im Spielformat.
BUILTIN_SPOTS = [
    {"body": "HIP 36601 C 1 a", "lat": -21.4863, "lon": 168.77, "name": "Polonium"},
    {"body": "HIP 36601 C 1 d", "lat": -24.6, "lon": 105.35, "name": "Ruthenium"},
    {"body": "HIP 36601 C 3 b", "lat": 67.00, "lon": 131.75, "name": "Tellurium"},
    {"body": "HIP 36601 C 5 a", "lat": 3.746, "lon": 78.68, "name": "Technetium"},
    {"body": "Outotz LS-K d8-3 B 5 a", "lat": -1.9216, "lon": -145.70, "name": "Yttrium"},
    {"body": "Outotz LS-K d8-3 B 5 c", "lat": -62.4905, "lon": 80.24, "name": "Antimony"},
    {"body": "HR 3230 3 a a", "lat": 45.66, "lon": -30.49, "name": "Selenium"},
]

_NUMBER_RE = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def norm_body(name):
    """Body-Namen vergleichbar machen: 'HIP 36601 C1A' == 'HIP 36601 C 1 a'."""
    return "".join((name or "").split()).lower()


def read_status(base=None):
    """Status.json als dict; None, wenn nicht lesbar (Elite schreibt sie evtl. gerade neu)."""
    try:
        with open(Path(base or journal_dir()) / STATUS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def surface_position(status):
    """Position auf einem Planeten aus Status.json, None wenn nicht am Planeten.
    Hoehe und Radius in Metern; heading/radius koennen None sein."""
    if not status or "Latitude" not in status or "Longitude" not in status:
        return None
    try:
        return {
            "body": status.get("BodyName") or "",
            "lat": float(status["Latitude"]),
            "lon": float(status["Longitude"]),
            "alt": float(status.get("Altitude") or 0),
            "heading": float(status["Heading"]) if status.get("Heading") is not None else None,
            "radius": float(status["PlanetRadius"]) if status.get("PlanetRadius") else None,
        }
    except (TypeError, ValueError):
        return None


def parse_latlon(text):
    """'-12.3456, 45.6789', '-12,3456 45,6789' oder '-12.3 / 45.6' -> (Breite, Laenge)."""
    nums = _NUMBER_RE.findall(text or "")
    if len(nums) != 2:
        raise ExobioError(f"Koordinaten: zwei Zahlen erwartet (Breite, Laenge), nicht '{text}'.")
    lat, lon = (float(n.replace(",", ".")) for n in nums)
    if not -90 <= lat <= 90:
        raise ExobioError(f"Koordinaten: Breite {lat} liegt nicht zwischen -90 und 90.")
    if not -180 <= lon <= 180:
        raise ExobioError(f"Koordinaten: Laenge {lon} liegt nicht zwischen -180 und 180.")
    return lat, lon


def bearing_deg(lat1, lon1, lat2, lon2):
    """Kurs von Punkt 1 nach Punkt 2 in Grad (0 = Norden, 90 = Osten), wie der Kompass im Spiel."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(x, y)) % 360


def surface_distance(lat1, lon1, lat2, lon2, radius):
    """Entfernung ueber die Oberflaeche (Grosskreis) in der Einheit von radius."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(min(1.0, a)))


def turn_angle(bearing, heading):
    """Wie weit drehen: positiv = rechts, negativ = links, -180 bis 180."""
    return (bearing - heading + 180) % 360 - 180


def nav_info(pos, target):
    """Richtung und Entfernung von pos (surface_position) zu target {lat, lon, body}."""
    brg = bearing_deg(pos["lat"], pos["lon"], target["lat"], target["lon"])
    dist_m = None
    if pos.get("radius"):
        dist_m = surface_distance(pos["lat"], pos["lon"], target["lat"], target["lon"],
                                  pos["radius"])
    turn = turn_angle(brg, pos["heading"]) if pos.get("heading") is not None else None
    sink = None
    if dist_m and pos["alt"] > 0:
        sink = math.degrees(math.atan2(pos["alt"], dist_m))
    other = bool(target.get("body")) and norm_body(target["body"]) != norm_body(pos["body"])
    return {"bearing": brg, "distance": dist_m, "turn": turn, "sink": sink,
            "other_body": other}


class ApproachTracker:
    """Ankunftszeit aus der Abnahme der Entfernung zum Ziel, gemittelt ueber window_s Sekunden.
    Elite schreibt keine Geschwindigkeit; so zaehlt nur, was tatsaechlich aufs Ziel zu geht."""

    def __init__(self, window_s=5.0, min_span_s=1.5, min_speed=1.0):
        self.window_s, self.min_span_s, self.min_speed = window_s, min_span_s, min_speed
        self.samples = deque()  # (Zeit s, Entfernung m)

    def reset(self):
        self.samples.clear()

    def feed(self, t, distance):
        self.samples.append((t, distance))
        while len(self.samples) > 2 and t - self.samples[1][0] >= self.window_s:
            self.samples.popleft()

    def speed(self):
        """Annaeherung in m/s (negativ = entfernt sich), None bei zu wenig Daten."""
        if len(self.samples) < 2:
            return None
        (t0, d0), (t1, d1) = self.samples[0], self.samples[-1]
        if t1 - t0 < self.min_span_s:
            return None
        return (d0 - d1) / (t1 - t0)

    def eta(self):
        """Sekunden bis zum Ziel, None wenn man sich nicht (schnell genug) naehert."""
        v = self.speed()
        if v is None or v < self.min_speed:
            return None
        return self.samples[-1][1] / v


def fmt_distance(m):
    if m < 1000:
        return f"{m:.0f} m"
    if m < 10000:
        return f"{m / 1000:.2f} km"
    return f"{m / 1000:.1f} km"


def fmt_duration(s):
    s = int(round(s))
    h, rest = divmod(s, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


# ----------------------------
# Update ueber GitHub
# ----------------------------
UPDATE_REPO = "Flinkerfrosch/elite-route-optimizer"
UPDATE_API = "https://api.github.com/repos/" + UPDATE_REPO
UPDATE_ZIP = "https://codeload.github.com/" + UPDATE_REPO + "/zip/"
UPDATE_SKIP = (".claude/", ".github/")  # Werkzeuge fuer die Entwicklung, nicht fuers Programm
CRLF_SUFFIXES = (".bat",)  # so stehen sie laut .gitattributes im Arbeitsordner


def http_get(url, timeout=30):
    """GET ohne Zusatzpakete. Rueckgabe: Bytes. Fehler als ExobioError."""
    req = urllib.request.Request(url, headers={"User-Agent": SPANSH_USER_AGENT,
                                               "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ExobioError("Update: Projekt auf GitHub nicht gefunden (privat?).") from None
        if e.code in (403, 429):
            raise ExobioError("Update: GitHub meldet zu viele Anfragen. Spaeter erneut "
                              "versuchen.") from None
        raise ExobioError(f"Update: GitHub antwortet mit HTTP {e.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ExobioError(f"Update: GitHub nicht erreichbar "
                          f"({getattr(e, 'reason', e)}).") from None


def _get_json(url, get):
    try:
        return json.loads(get(url).decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ExobioError("Update: unerwartete Antwort von GitHub.") from None


def git_blob_sha(data):
    """SHA-1, wie Git eine Datei speichert (damit lassen sich Dateien mit GitHub vergleichen)."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _repo_bytes(data):
    """Inhalt wie im Repository: Zeilenenden LF (Windows-Kopien haben evtl. CRLF)."""
    return data.replace(b"\r\n", b"\n")


def _matching_bytes(data, sha):
    """data so, wie es zur Git-Pruefsumme passt (roh oder mit LF), sonst None."""
    if git_blob_sha(data) == sha:
        return data
    lf = _repo_bytes(data)
    return lf if git_blob_sha(lf) == sha else None


def _update_path(path):
    """Pfad aus dem Repository, der ins Programmverzeichnis gehoert (sonst None)."""
    pp = PurePosixPath(path)
    if pp.is_absolute() or ".." in pp.parts or not path or path.startswith(UPDATE_SKIP):
        return None
    return pp


def check_update(app_dir, get=http_get):
    """Gibt es eine neuere Version auf GitHub? Vergleicht jede Programmdatei mit dem Stand auf
    GitHub (Git-Pruefsumme), eine Versionsnummer braucht es nicht.
    Rueckgabe dict: status = "dev" (Git-Arbeitskopie, Update per git pull), "current" oder
    "update"; dazu sha, date (ISO), message (erste Zeile) und files (geaenderte/neue Dateien)."""
    app_dir = Path(app_dir)
    if (app_dir / ".git").exists():
        return {"status": "dev", "files": []}
    head = _get_json(UPDATE_API + "/commits/HEAD", get)
    try:
        sha, commit = str(head["sha"]), head["commit"]
        info = {"sha": sha, "date": str(commit["committer"]["date"]),
                "message": str(commit["message"]).strip().splitlines()[0],
                "tree": str(commit["tree"]["sha"])}
    except (KeyError, TypeError, AttributeError, IndexError):
        raise ExobioError("Update: unerwartete Antwort von GitHub.") from None
    tree = _get_json(f"{UPDATE_API}/git/trees/{info['tree']}?recursive=1", get)
    files = []
    for item in tree.get("tree") or []:
        if not isinstance(item, dict) or item.get("type") != "blob":
            continue
        rel = _update_path(str(item.get("path", "")))
        if rel is None:
            continue
        local = app_dir.joinpath(*rel.parts)
        try:
            same = _matching_bytes(local.read_bytes(), item.get("sha")) is not None
        except OSError:
            same = False
        if not same:
            files.append({"path": str(rel), "sha": str(item.get("sha"))})
    info.update(status="update" if files else "current", files=files)
    return info


def apply_update(app_dir, info, get=http_get, log=default_log):
    """Laedt den Stand info["sha"] als ZIP von GitHub und ersetzt die geaenderten Dateien.
    Jede Datei wird vorher gegen die Pruefsumme von GitHub geprueft; eigene Daten (Einstellungen,
    Routen) bleiben unberuehrt. Rueckgabe: Liste der ersetzten Dateien."""
    app_dir = Path(app_dir)
    if (app_dir / ".git").exists():
        raise ExobioError("Update: Git-Arbeitskopie, bitte mit git pull aktualisieren.")
    want = {f["path"]: f["sha"] for f in info.get("files") or []}
    if not want:
        return []
    log(f"Update: lade Version vom {de_date(info['date'][:10])} ...")
    try:
        archive = zipfile.ZipFile(io.BytesIO(get(UPDATE_ZIP + info["sha"], timeout=120)))
    except zipfile.BadZipFile:
        raise ExobioError("Update: Download beschaedigt. Spaeter erneut versuchen.") from None
    found = {}
    for name in archive.namelist():
        parts = PurePosixPath(name).parts
        if len(parts) < 2 or name.endswith("/"):
            continue
        rel = "/".join(parts[1:])  # oberster Ordner im ZIP = <repo>-<sha>
        if rel in want:
            data = _matching_bytes(archive.read(name), want[rel])
            if data is None:
                raise ExobioError(f"Update: {rel} passt nicht zur Pruefsumme, abgebrochen.")
            found[rel] = data
    missing = sorted(set(want) - set(found))
    if missing:
        raise ExobioError(f"Update: {missing[0]} fehlt im Download, abgebrochen.")
    # erst alles pruefen und neben die Ziele schreiben, dann austauschen
    staged = []
    try:
        for rel, data in sorted(found.items()):
            target = app_dir.joinpath(*PurePosixPath(rel).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.suffix.lower() in CRLF_SUFFIXES and b"\r\n" not in data:
                data = data.replace(b"\n", b"\r\n")
            tmp = target.with_name(target.name + ".update")
            tmp.write_bytes(data)
            staged.append((tmp, target))
        for tmp, target in staged:
            os.replace(tmp, target)
    except OSError as e:
        for tmp, _target in staged:
            try:
                tmp.unlink()
            except OSError:
                pass
        raise ExobioError(f"Update: Datei nicht schreibbar ({e.strerror}).") from None
    log(f"Update: {len(found)} Datei(en) ersetzt.")
    return sorted(found)
