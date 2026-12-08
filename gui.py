#!/usr/bin/env python3
"""
Oberflaeche fuer die Exobiologie-Tools (tkinter, nur Standardbibliothek).

Reiter: Route + Einstellungen (optimizer), Proben (onhand), Statistik (stats),
Koordinaten (Ziel auf einem Planeten anfliegen, Overlay), Meldungen.
Die Logik steckt in exobio_core.py; hier nur Eingaben und Anzeige.
Langsame Arbeit (Route berechnen, alle Journals lesen) laeuft in einem
Hintergrund-Thread, damit das Fenster bedienbar bleibt.

Start: Doppelklick auf gui.bat (ohne Konsolenfenster) oder python gui.py
"""

import json
import math
import os
import queue
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import exobio_core as core

APP_DIR = Path(__file__).resolve().parent
SETTINGS_FILE = APP_DIR / "gui_settings.json"
OWN_COORDS = "Eigene Koordinaten"
ERROR_COLOR = "#b00020"
MARK_DONE, MARK_HERE, MARK_NEXT = "\u2713", "\u25cf", "\u25ba"  # Haken, Punkt, Pfeil
LIVE_INTERVAL_MS = 2000
NAV_INTERVAL_MS = 250  # Status.json lesen (nur bei Overlay an oder Reiter Koordinaten offen)
LIVE_REFRESH_EVENTS = {"Commander", "ScanOrganic", "SellOrganicData", "Died"}


# ----------------------------
# Hilfen
# ----------------------------
def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    except OSError:
        pass  # Einstellungen sind nur Komfort


def parse_float(text, what):
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        raise core.ExobioError(f"{what}: '{text}' ist keine Zahl.") from None


def parse_int(text, what, minimum=0):
    try:
        value = int(str(text).strip())
    except ValueError:
        raise core.ExobioError(f"{what}: '{text}' ist keine ganze Zahl.") from None
    if value < minimum:
        raise core.ExobioError(f"{what}: mindestens {minimum}.")
    return value


def short_place(path):
    """'export.csv (Downloads)' - Dateiname und Ordnername, nie der volle Pfad."""
    p = Path(path)
    return f"{p.name} ({p.parent.name})" if p.parent.name else p.name


def fmt_num(value, digits=1):
    return "" if value is None else f"{value:.{digits}f}"


class BackgroundTask:
    """Fuehrt func() in einem Thread aus und ruft on_done/on_error im GUI-Thread auf.
    func bekommt eine log-Funktion, deren Meldungen on_log im GUI-Thread erreichen."""

    def __init__(self, widget, func, on_done, on_error, on_log=None):
        self.widget = widget
        self.queue = queue.Queue()
        self.on_done, self.on_error, self.on_log = on_done, on_error, on_log
        threading.Thread(target=self._run, args=(func,), daemon=True).start()
        self.widget.after(100, self._poll)

    def _run(self, func):
        def log(msg, err=False):
            self.queue.put(("log", msg, err))
        try:
            self.queue.put(("done", func(log)))
        except core.ExobioError as e:
            self.queue.put(("error", str(e)))
        except Exception:  # unerwartet: Text anzeigen statt still abbrechen
            self.queue.put(("error", "Unerwarteter Fehler:\n" + traceback.format_exc()))

    def _poll(self):
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == "log":
                    if self.on_log:
                        self.on_log(item[1], item[2])
                elif item[0] == "done":
                    self.on_done(item[1])
                    return
                else:
                    self.on_error(item[1])
                    return
        except queue.Empty:
            pass
        except tk.TclError:
            return  # Fenster wurde geschlossen
        self.widget.after(100, self._poll)


def make_tree(parent, columns):
    """Treeview mit Scrollbalken. columns: [(id, Ueberschrift, Breite, Ausrichtung, dehnbar)]."""
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings",
                        selectmode="browse")
    for cid, title, width, anchor, stretch in columns:
        tree.heading(cid, text=title, anchor=anchor)
        tree.column(cid, width=width, minwidth=40, anchor=anchor, stretch=stretch)
    ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    xs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
    tree.grid(row=0, column=0, sticky="nsew")
    ys.grid(row=0, column=1, sticky="ns")
    xs.grid(row=1, column=0, sticky="ew")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    return frame, tree


# ----------------------------
# Reiter: Route
# ----------------------------
class RoutePanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=8)
        self.app = app
        s = app.settings.get("route", {})
        self.csv_path = None
        self.rows = []
        self.busy = False

        self.v_source = tk.StringVar(value=s.get("source", "spansh"))
        self.v_max_bodies = tk.StringVar(value=str(s.get("max_bodies", 2000)))
        self.v_spansh_url = tk.StringVar(value=s.get("spansh_url", ""))
        self.v_start_mode = tk.StringVar(value=s.get("start_mode", "auto"))
        self.v_start_name = tk.StringVar(value=s.get("start_name", ""))
        self.v_start_xyz = [tk.StringVar(value=v) for v in s.get("start_xyz", ["", "", ""])]
        self.v_min_bodies = tk.StringVar(value=str(s.get("min_bodies", 2)))
        self.v_mode = tk.StringVar(value=s.get("mode", "alle"))
        targets = [t.title() for t in core.KNOWN_TARGETS] + [OWN_COORDS]
        self.v_target = tk.StringVar(value=s.get("target", targets[0]))
        self.v_target_xyz = [tk.StringVar(value=v) for v in s.get("target_xyz", ["", "", ""])]
        self.v_korridor = tk.StringVar(value=s.get("korridor", ""))
        self.v_exclude = tk.BooleanVar(value=s.get("exclude", False))
        self.v_exclude_days = tk.StringVar(value=str(s.get("exclude_days", 30)))
        self.v_out = tk.StringVar(value=s.get("out", "route.csv"))
        self.v_csv_label = tk.StringVar(value="(wird gesucht ...)")
        self.v_auto_pos = tk.StringVar(value="(wird gelesen ...)")
        self.v_summary = tk.StringVar(value="")
        self.v_error = tk.StringVar(value="")
        self.current_system = None  # aktuelle Position aus dem Journal (Name)
        self.last_selected = s.get("selected")  # zuletzt markiertes System (Name)
        self.progress_name = s.get("progress")  # letztes erreichtes System der Route (Name)
        self.v_autocopy = tk.BooleanVar(value=s.get("autocopy", True))

        self._build(targets, parent)
        self._update_states()
        self.find_csv()
        self.read_position()
        self.load_existing_route()

    # --- Aufbau ---
    def _build(self, targets, notebook):
        self._build_settings(targets, notebook)
        self._build_flight()

    def _build_settings(self, targets, notebook):
        """Reiter Einstellungen: einspaltig, damit das Fenster schmal sein darf (~480 px)."""
        page = self.settings_page = ttk.Frame(notebook, padding=8)
        form = self.form = ttk.Frame(page)
        form.pack(fill="x", anchor="n")
        form.columnconfigure(1, weight=1)
        IND = (22, 0)  # Einrueckung unter einem Auswahlknopf
        r = 0

        def head(text):
            nonlocal r
            ttk.Label(form, text=text, font=("TkDefaultFont", 9, "bold")).grid(
                row=r, column=0, columnspan=2, sticky="w", pady=(10 if r else 0, 2))
            r += 1

        def line(widget, pady: "int | tuple[int, int]" = 1, **kw):
            nonlocal r
            widget.grid(row=r, column=0, columnspan=2, sticky="w", pady=pady, **kw)
            r += 1
            return widget

        head("Quelle")
        line(ttk.Radiobutton(form, text="Spansh-Suche online", value="spansh",
                             variable=self.v_source, command=self._update_states))
        f = line(ttk.Frame(form), padx=IND)
        ttk.Label(f, text="max. Bodies (naechste zuerst):").pack(side="left")
        self.s_max_bodies = ttk.Spinbox(f, from_=500, to=core.SPANSH_MAX_BODIES,
                                        increment=500, width=7,
                                        textvariable=self.v_max_bodies)
        self.s_max_bodies.pack(side="left", padx=(4, 0))
        line(ttk.Label(form, text="eigener Link (leer = eingebaute Filter):"), padx=IND)
        self.e_spansh_url = ttk.Entry(form, textvariable=self.v_spansh_url, width=44)
        line(self.e_spansh_url, padx=IND)
        line(ttk.Radiobutton(form, text="Spansh-Export (CSV)", value="csv",
                             variable=self.v_source, command=self._update_states),
             pady=(6, 1))
        f = line(ttk.Frame(form), padx=IND)
        self.b_find_csv = ttk.Button(f, text="Neuesten suchen", command=self.find_csv)
        self.b_find_csv.pack(side="left")
        self.b_choose_csv = ttk.Button(f, text="Datei waehlen ...", command=self.choose_csv)
        self.b_choose_csv.pack(side="left", padx=(4, 0))
        line(ttk.Label(form, textvariable=self.v_csv_label), padx=IND)

        head("Start")
        f = line(ttk.Frame(form))
        ttk.Radiobutton(f, text="Aktuelle Position:", value="auto", variable=self.v_start_mode,
                        command=self._update_states).pack(side="left")
        ttk.Label(f, textvariable=self.v_auto_pos).pack(side="left", padx=(4, 0))
        f = line(ttk.Frame(form))
        ttk.Radiobutton(f, text="System:", value="name", variable=self.v_start_mode,
                        command=self._update_states).pack(side="left")
        self.e_start_name = ttk.Entry(f, textvariable=self.v_start_name, width=34)
        self.e_start_name.pack(side="left", padx=(4, 0))
        line(ttk.Radiobutton(form, text="Koordinaten X / Y / Z:", value="coords",
                             variable=self.v_start_mode, command=self._update_states))
        f = line(ttk.Frame(form), padx=IND)
        self.e_start_xyz = []
        for v in self.v_start_xyz:
            e = ttk.Entry(f, textvariable=v, width=11)
            e.pack(side="left", padx=(0, 4))
            self.e_start_xyz.append(e)

        head("Ziele")
        f = line(ttk.Frame(form))
        ttk.Label(f, text="Min. Bodies pro System:").pack(side="left")
        ttk.Spinbox(f, from_=1, to=50, width=5, textvariable=self.v_min_bodies
                    ).pack(side="left", padx=(4, 0))
        line(ttk.Radiobutton(form, text="Alle Ziele (kuerzeste Route)", value="alle",
                             variable=self.v_mode, command=self._update_states),
             pady=(4, 1))
        f = line(ttk.Frame(form))
        ttk.Radiobutton(f, text="Korridor Richtung:", value="korridor", variable=self.v_mode,
                        command=self._update_states).pack(side="left")
        self.c_target = ttk.Combobox(f, textvariable=self.v_target, values=targets,
                                     state="readonly", width=18)
        self.c_target.pack(side="left", padx=(4, 0))
        self.c_target.bind("<<ComboboxSelected>>", lambda e: self._update_states())
        f = line(ttk.Frame(form), padx=IND)
        ttk.Label(f, text="max. seitlich (ly, leer = egal):").pack(side="left")
        self.e_korridor = ttk.Entry(f, textvariable=self.v_korridor, width=8)
        self.e_korridor.pack(side="left", padx=(4, 0))
        f = line(ttk.Frame(form), padx=IND)
        ttk.Label(f, text="Ziel X / Y / Z:").pack(side="left", padx=(0, 4))
        self.e_target_xyz = []
        for v in self.v_target_xyz:
            e = ttk.Entry(f, textvariable=v, width=11)
            e.pack(side="left", padx=(0, 4))
            self.e_target_xyz.append(e)
        f = line(ttk.Frame(form), pady=(6, 1))
        ttk.Checkbutton(f, text="Besuchte Systeme auslassen: letzte", variable=self.v_exclude,
                        command=self._update_states).pack(side="left")
        self.s_exclude_days = ttk.Spinbox(f, from_=1, to=3650, width=6,
                                          textvariable=self.v_exclude_days)
        self.s_exclude_days.pack(side="left", padx=4)
        ttk.Label(f, text="Tage").pack(side="left")

        head("Ausgabe")
        f = line(ttk.Frame(form))
        ttk.Label(f, text="Datei:").pack(side="left")
        ttk.Entry(f, textvariable=self.v_out, width=30).pack(side="left", padx=(4, 0))

        line(ttk.Button(form, text="Route berechnen", command=self.compute_from_settings),
             pady=(14, 0))

    def _build_flight(self):
        """Reiter Route: Knoepfe oben, der Rest gehoert der Tabelle."""
        # Fehlerzeile ganz oben, nur sichtbar, wenn es einen Fehler gibt (Details: Reiter Meldungen)
        self.l_error = ttk.Label(self, textvariable=self.v_error, foreground=ERROR_COLOR,
                                 wraplength=460, justify="left")
        act = self.act = ttk.Frame(self)
        act.pack(fill="x")
        self.b_compute = ttk.Button(act, text="Route berechnen", command=self.compute)
        self.b_compute.pack(side="left")
        ttk.Button(act, text="Route laden ...", command=self.choose_route).pack(
            side="left", padx=(6, 0))
        self.progress = ttk.Progressbar(act, mode="indeterminate", length=120)
        f = ttk.Frame(self)
        f.pack(fill="x", pady=(6, 0))
        ttk.Button(f, text="Naechstes System kopieren", command=self.copy_next).pack(
            side="left")
        ttk.Checkbutton(f, text="Nach Sprung automatisch kopieren",
                        variable=self.v_autocopy).pack(side="left", padx=(10, 0))
        ttk.Label(self, textvariable=self.v_summary, wraplength=460, justify="left").pack(
            fill="x", pady=(6, 0))
        frame, self.tree = make_tree(self, [
            ("st", "", 26, "center", False),
            ("nr", "Nr", 36, "e", False),
            ("system", "System", 200, "w", True),
            ("bodies", "Bodies", 50, "e", False),
            ("jump", "Sprung", 60, "e", False),
            ("names", "Body-Namen", 220, "w", True),
        ])
        frame.pack(fill="both", expand=True, pady=(4, 0))
        self.tree.bind("<Double-1>", self._on_double_click)

    def compute_from_settings(self):
        """Knopf im Reiter Einstellungen: zur Route wechseln und berechnen."""
        self.app.nb.select(self)
        self.compute()

    def _update_states(self):
        online = self.v_source.get() == "spansh"
        for w in (self.s_max_bodies, self.e_spansh_url):
            w.configure(state="normal" if online else "disabled")
        for w in (self.b_find_csv, self.b_choose_csv):
            w.configure(state="disabled" if online else "normal")
        sm = self.v_start_mode.get()
        self.e_start_name.configure(state="normal" if sm == "name" else "disabled")
        for e in self.e_start_xyz:
            e.configure(state="normal" if sm == "coords" else "disabled")
        korr = self.v_mode.get() == "korridor"
        self.c_target.configure(state="readonly" if korr else "disabled")
        self.e_korridor.configure(state="normal" if korr else "disabled")
        own = korr and self.v_target.get() == OWN_COORDS
        for e in self.e_target_xyz:
            e.configure(state="normal" if own else "disabled")
        self.s_exclude_days.configure(state="normal" if self.v_exclude.get() else "disabled")

    # --- Meldungen ---
    def log(self, msg, err=False):
        """Meldung in den Reiter Meldungen; FEHLER zusaetzlich oben im Reiter Route."""
        msg = self.app.messages.log(msg, err)
        if msg.startswith("FEHLER"):
            first = msg.splitlines()[0]
            self.v_error.set(f"{first}   (Details im Reiter Meldungen)")
            if not self.l_error.winfo_manager():
                self.l_error.pack(fill="x", pady=(0, 6), before=self.act)
            self.app.status(first)

    def clear_log(self):
        self.app.messages.clear()
        self.v_error.set("")
        self.l_error.pack_forget()

    # --- CSV und Position ---
    def find_csv(self):
        found, skipped = core.find_spansh_csv()
        if found is None:
            self.csv_path = None
            self.v_csv_label.set("keiner gefunden (Downloads/Projektordner)")
            if skipped:
                self.log(f"{len(skipped)} andere Spansh-Export(e) ohne Body-Spalte "
                         f"uebersprungen (z. B. Routenplaner).", err=True)
        else:
            self.csv_path = str(found)
            self.v_csv_label.set(short_place(found))

    def choose_csv(self):
        path = filedialog.askopenfilename(
            title="Spansh-Export waehlen", filetypes=[("CSV", "*.csv"), ("Alle", "*.*")],
            initialdir=str(Path.home() / "Downloads"))
        if path:
            self.csv_path = path
            self.v_csv_label.set(short_place(path))

    def read_position(self):
        self.v_auto_pos.set("(wird gelesen ...)")
        BackgroundTask(self, lambda log: core.find_current_position(),
                       self._on_position, lambda msg: self.v_auto_pos.set("nicht lesbar"))

    def _on_position(self, pos):
        if pos:
            self.on_position(pos["name"])
        else:
            self.v_auto_pos.set("nicht gefunden (Elite schon gestartet?)")

    def _row_of(self, name):
        key = (name or "").lower()
        for i, r in enumerate(self.rows):
            if key and r["name"].lower() == key:
                return i
        return None

    def _select(self, idx):
        self.tree.selection_set(str(idx))
        self.tree.see(str(idx))

    def on_position(self, name):
        """Aktuelles System (beim Start oder live nach einem Sprung). Liegt es auf der Route,
        wird es markiert und zum Fortschritt; "Naechstes System kopieren" liefert dann das
        System danach. Liegt es nicht auf der Route (z. B. Tankstopp nebenan), bleiben
        Markierung und Fortschritt, wie sie sind."""
        self.current_system = name
        self.v_auto_pos.set(name)
        idx = self._row_of(name)
        if idx is not None:
            self.progress_name = self.rows[idx]["name"]
            self._select(idx)
        self._show_progress()

    def on_jump(self, name):
        """Live-Sprung. Mit "automatisch kopieren" landet das naechste Ziel in der
        Zwischenablage: nach einem Routensystem das System danach, nach einem Sprung neben
        die Route (Tankstopp) noch einmal das geplante Ziel. Rueckgabe: Text fuer die Statusleiste."""
        self.on_position(name)
        msg = f"Live: angekommen in {name}"
        if not self.v_autocopy.get() or len(self.rows) < 2:
            return msg
        here = self._row_of(name)
        if here is not None:
            target = here + 1
        else:
            p, sel = self._row_of(self.progress_name), self._selected_index()
            if p is None:
                return msg  # noch nie auf der Route gewesen: nichts Sinnvolles zu kopieren
            target = sel if sel is not None and sel > p else p + 1
        if target >= len(self.rows):
            return msg + " | Ende der Route erreicht."
        self.copy_row(target)
        return msg + f" | kopiert: {self.rows[target]['name']}"

    def _show_progress(self):
        """Spalte Status: besucht / hier / naechstes Ziel."""
        p = self._row_of(self.progress_name)
        for i in range(len(self.rows)):
            mark = ""
            if p is not None:
                mark = MARK_DONE if i < p else MARK_HERE if i == p else \
                    MARK_NEXT if i == p + 1 else ""
            self.tree.set(str(i), "st", mark)

    # --- Berechnen ---
    def collect_params(self):
        """Eingaben pruefen. Rueckgabe: dict fuer _compute_job."""
        online = self.v_source.get() == "spansh"
        if not online and not self.csv_path:
            raise core.ExobioError("Kein Spansh-Export gewaehlt.")
        p = {"csv": None if online else self.csv_path, "online": online,
             "spansh_url": self.v_spansh_url.get().strip(), "max_bodies": None,
             "min_bodies": parse_int(self.v_min_bodies.get(), "Min. Bodies", 1),
             "start_mode": self.v_start_mode.get(), "start": None, "start_coords": None,
             "target_name": None, "target_coords": None, "korridor": None,
             "exclude_days": None}
        if p["start_mode"] == "name":
            if not self.v_start_name.get().strip():
                raise core.ExobioError("Startsystem: bitte einen Namen eingeben.")
            p["start"] = self.v_start_name.get().strip()
        elif p["start_mode"] == "coords":
            p["start_coords"] = [parse_float(v.get(), f"Start {k.upper()}")
                                 for k, v in zip("xyz", self.v_start_xyz)]
        if self.v_mode.get() == "korridor":
            if self.v_target.get() == OWN_COORDS:
                p["target_coords"] = [parse_float(v.get(), f"Ziel {k.upper()}")
                                      for k, v in zip("xyz", self.v_target_xyz)]
            else:
                p["target_name"] = self.v_target.get()
            if self.v_korridor.get().strip():
                p["korridor"] = parse_float(self.v_korridor.get(), "Korridor")
        if self.v_exclude.get():
            p["exclude_days"] = parse_int(self.v_exclude_days.get(), "Tage", 1)
        if online:
            p["max_bodies"] = parse_int(self.v_max_bodies.get(), "max. Bodies", 1)
            if p["max_bodies"] > core.SPANSH_MAX_BODIES:
                raise core.ExobioError(f"max. Bodies: hoechstens {core.SPANSH_MAX_BODIES}.")
            if p["spansh_url"]:
                core.spansh_search_id(p["spansh_url"])  # Link vor dem Abruf pruefen
        out = self.v_out.get().strip()
        if not out:
            raise core.ExobioError("Ausgabedatei: bitte einen Namen eingeben.")
        if not out.lower().endswith((".csv", ".txt")):
            out += ".csv"
        p["out"] = str(APP_DIR / out) if not os.path.isabs(out) else out
        return p

    @staticmethod
    def _compute_job(p, log):
        """Laeuft im Hintergrund-Thread: keine tkinter-Aufrufe!"""
        target = core.resolve_target(p["target_name"], p["target_coords"])
        if p["csv"]:
            log(f"Verwende CSV: {os.path.basename(p['csv'])}")
        start, auto_start = p["start"], None
        if p["start_mode"] == "auto":
            auto_start = core.find_current_position()
            if auto_start is None:
                raise core.ExobioError("Position nicht aus Journal lesbar (Elite mindestens "
                                       "einmal gestartet?). Alternative: Start als System "
                                       "oder Koordinaten angeben.")
            start = auto_start["name"]
            log(f"Aktuelle Position (aus Journal): {start}")
        exclude = None
        if p["exclude_days"] is not None:
            exclude = core.visited_systems(days=p["exclude_days"])
        systems = None
        if p["online"]:
            # Referenz bevorzugt als Koordinaten: klappt auch in Systemen, die Spansh nicht kennt
            coords = auto_start
            if p["start_coords"] is not None:
                coords = dict(zip("xyz", p["start_coords"]))
            systems = core.fetch_spansh_systems(p["spansh_url"], coords=coords, system=start,
                                                max_bodies=p["max_bodies"], log=log)
        result = core.plan_route(p["csv"], start=start, start_coords=p["start_coords"],
                                 auto_start=auto_start, min_bodies=p["min_bodies"],
                                 target=target, korridor=p["korridor"],
                                 exclude_visited=exclude, log=log, systems=systems)
        route = result["route"]
        if route is not None:
            out = core.save_route(p["out"], route, log)
            result["out"] = out
            log(f"Route geschrieben nach: {os.path.basename(out)}")
            try:
                core.write_route_coords(core.coords_path_for(out), route, target)
            except OSError as e:
                log(f"Koordinatendatei nicht geschrieben ({e.strerror}).", err=True)
        return result

    def compute(self):
        if self.busy:
            return
        self.clear_log()
        try:
            params = self.collect_params()
        except core.ExobioError as e:
            self.log(f"FEHLER: {e}", err=True)
            return
        self.app.save()
        self._set_busy(True)
        BackgroundTask(self, lambda log: self._compute_job(params, log),
                       self._on_computed, self._on_compute_error, self.log)

    def _set_busy(self, busy):
        self.busy = busy
        self.b_compute.configure(state="disabled" if busy else "normal")
        # Balken nur waehrend der Berechnung zeigen (gestoppt bleibt sonst ein Rest stehen)
        if busy:
            self.progress.pack(side="left", padx=(12, 0))
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.pack_forget()

    def _on_computed(self, result):
        self._set_busy(False)
        route = result["route"]
        if route is None:
            # Alte Route nicht stehen lassen, sonst sieht es aus, als waere sie neu
            self.show_rows([])
            self.v_summary.set("Keine Route berechnet (siehe Reiter Meldungen), "
                               "Ausgabedatei unveraendert.")
            return
        st = result["stats"]
        self.show_rows(core.route_rows(route))
        self.progress_name = None
        self._after_rows()
        self.v_summary.set(f"{len(route) - 1} Ziele, {st['length']:.0f} ly gesamt "
                           f"-> {os.path.basename(result['out'])}")

    def _on_compute_error(self, msg):
        self._set_busy(False)
        self.log(f"FEHLER: {msg}", err=True)

    # --- Tabelle ---
    def show_rows(self, rows):
        self.rows = rows
        self.tree.delete(*self.tree.get_children())
        for i, r in enumerate(rows):
            jump = "Start" if i == 0 and r["jump"] in (0, None) else fmt_num(r["jump"], 1)
            bodies = "" if not r["bodies"] else r["bodies"]
            self.tree.insert("", "end", iid=str(i),
                             values=("", i, r["name"], bodies, jump, r["body_names"]))

    def _after_rows(self):
        """Nach neuer Tabelle: aktuelles System markieren bzw. Fortschritt anzeigen."""
        if self._row_of(self.current_system) is not None:
            self.on_position(self.current_system)
        else:
            self._show_progress()

    def load_existing_route(self):
        out = self.v_out.get().strip() or "route.csv"
        path = APP_DIR / out if not os.path.isabs(out) else Path(out)
        if path.is_file():
            self.load_route(str(path), quiet=True)

    def choose_route(self):
        path = filedialog.askopenfilename(
            title="Route laden", initialdir=str(APP_DIR),
            filetypes=[("Route", "*.csv *.txt"), ("Alle", "*.*")])
        if path:
            self.load_route(path)

    def load_route(self, path, quiet=False):
        try:
            rows = core.read_route(path)
        except core.ExobioError as e:
            if not quiet:
                self.log(f"FEHLER: {e}", err=True)
            return
        self.show_rows(rows)
        idx = self._row_of(self.last_selected)  # zuletzt markiertes System wiederherstellen
        if idx is not None:
            self._select(idx)
        self._after_rows()
        self.v_summary.set(f"Geladen: {os.path.basename(path)} ({max(len(rows) - 1, 0)} Ziele)")

    def _selected_index(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def copy_next(self):
        """Kopiert die Zeile nach der markierten (ohne Markierung: erstes Ziel).
        Da copy_row die kopierte Zeile markiert, rueckt jeder Klick eine Zeile weiter."""
        if len(self.rows) < 2:
            self.app.status("Keine Route geladen.")
            return
        sel = self._selected_index()
        idx = 1 if sel is None else sel + 1
        if idx >= len(self.rows):
            self.app.status("Ende der Route erreicht.")
            return
        self.copy_row(idx)

    def _on_double_click(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            self.copy_row(int(item))

    def copy_row(self, idx):
        name = self.rows[idx]["name"]
        self.clipboard_clear()
        self.clipboard_append(name)
        self.tree.selection_set(str(idx))
        self.tree.see(str(idx))
        self.last_selected = name
        self.app.status(f"In die Zwischenablage kopiert: {name}")

    def settings(self):
        return {
            "source": self.v_source.get(), "max_bodies": self.v_max_bodies.get(),
            "spansh_url": self.v_spansh_url.get(),
            "start_mode": self.v_start_mode.get(), "start_name": self.v_start_name.get(),
            "start_xyz": [v.get() for v in self.v_start_xyz],
            "min_bodies": self.v_min_bodies.get(), "mode": self.v_mode.get(),
            "target": self.v_target.get(), "target_xyz": [v.get() for v in self.v_target_xyz],
            "korridor": self.v_korridor.get(), "exclude": self.v_exclude.get(),
            "exclude_days": self.v_exclude_days.get(), "out": self.v_out.get(),
            "selected": self._selected_name(), "progress": self.progress_name,
            "autocopy": self.v_autocopy.get(),
        }

    def _selected_name(self):
        idx = self._selected_index()
        return self.rows[idx]["name"] if idx is not None else None


# ----------------------------
# Reiter: Proben an Bord
# ----------------------------
class OnhandPanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=8)
        self.app = app
        self.loading = False
        self.tracker = None
        self.v_head = tk.StringVar(value="")
        self.v_partial = tk.StringVar(value="")

        top = ttk.Frame(self)
        top.pack(fill="x")
        self.b_reload = ttk.Button(top, text="Aktualisieren", command=self.reload)
        self.b_reload.pack(side="right")
        ttk.Label(top, textvariable=self.v_head, justify="left").pack(side="left")

        pw = ttk.PanedWindow(self, orient="vertical")
        pw.pack(fill="both", expand=True, pady=(8, 0))
        f1 = ttk.LabelFrame(pw, text="Nach Art", padding=4)
        frame, self.t_species = make_tree(f1, [
            ("n", "Anzahl", 60, "e", False),
            ("species", "Art", 260, "w", True),
            ("variant", "Variante", 160, "w", True),
        ])
        frame.pack(fill="both", expand=True)
        f2 = ttk.LabelFrame(pw, text="Nach Uhrzeit", padding=4)
        frame, self.t_time = make_tree(f2, [
            ("time", "Zeit", 100, "w", False),
            ("species", "Art", 220, "w", True),
            ("variant", "Variante", 130, "w", False),
            ("where", "Ort", 300, "w", True),
        ])
        frame.pack(fill="both", expand=True)
        pw.add(f1, weight=1)
        pw.add(f2, weight=2)
        ttk.Label(self, textvariable=self.v_partial).pack(anchor="w", pady=(8, 0))

    def reload(self):
        if self.loading:
            return
        self.loading = True
        self.b_reload.configure(state="disabled")
        self.v_head.set("Lese alle Journals ...")
        BackgroundTask(self, lambda log: core.load_onhand(), self._on_loaded,
                       self._on_error)

    def _on_error(self, msg):
        self.loading = False
        self.b_reload.configure(state="normal")
        self.v_head.set(f"FEHLER: {msg}")

    def _on_loaded(self, result):
        """Alle Journals gelesen: Tracker uebernehmen, Watcher an das Fenster fuer Live."""
        self.tracker, watcher = result
        self.loading = False
        self.b_reload.configure(state="normal")
        self.refresh()
        self.app.set_watcher(watcher, self.tracker.current_system)

    def feed(self, events):
        """Live-Events einspielen; Anzeige nur neu aufbauen, wenn sich Proben aendern."""
        if self.tracker is None or self.loading:
            return
        for ev in events:
            self.tracker.feed(ev)
        if any(ev.get("event") in LIVE_REFRESH_EVENTS for ev in events):
            self.refresh()

    def refresh(self):
        tracker = self.tracker
        if tracker is None:
            return
        samples = tracker.samples()
        last = (f" | letzter Journal-Eintrag {core.local_time(tracker.last_ts):%d.%m.%Y %H:%M}"
                if tracker.last_ts else "")
        self.v_head.set(f"Commander: {tracker.cmdr}{last}\n"
                        f"Proben dabei (fertig analysiert, nicht verkauft): {len(samples)}")

        self.t_species.delete(*self.t_species.get_children())
        for (sp, var), n in tracker.counts():
            self.t_species.insert("", "end", values=(n, sp, var))
        self.t_time.delete(*self.t_time.get_children())
        for s in samples:
            self.t_time.insert("", "end", values=(
                f"{core.local_time(s['ts']):%d.%m. %H:%M}", s["species_name"],
                s["variant_name"], tracker.where(s)))

        p = tracker.partial_sample()
        if p:
            stage = core.SCAN_STAGE.get(p["step"], p["step"])
            self.v_partial.set(f"Angefangen: {p['species_name']} ({p['variant_name']}) "
                               f"{stage}, {tracker.where(p)}, seit "
                               f"{core.local_time(p['ts']):%H:%M}")
        else:
            self.v_partial.set("Angefangen: keine")


# ----------------------------
# Reiter: Statistik
# ----------------------------
class StatsPanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=8)
        self.app = app
        self.loading = False
        self.v_days = tk.StringVar(value=str(app.settings.get("stats_days", 7)))
        self.v_total = tk.StringVar(value="")

        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Zeitraum: letzte").pack(side="left")
        sp = ttk.Spinbox(top, from_=1, to=3650, width=6, textvariable=self.v_days)
        sp.pack(side="left", padx=4)
        sp.bind("<Return>", lambda e: self.reload())
        ttk.Label(top, text="Tage").pack(side="left")
        self.b_reload = ttk.Button(top, text="Aktualisieren", command=self.reload)
        self.b_reload.pack(side="left", padx=(12, 0))

        pw = ttk.PanedWindow(self, orient="vertical")
        pw.pack(fill="both", expand=True, pady=(8, 0))
        f1 = ttk.LabelFrame(pw, text="Sessions (eine Journal-Datei = eine Session)", padding=4)
        frame, self.t_sessions = make_tree(f1, [
            ("start", "Start (Ortszeit)", 120, "w", False),
            ("active", "aktiv h", 65, "e", False),
            ("jumps", "Spruenge", 70, "e", False),
            ("dist", "Distanz ly", 80, "e", False),
            ("samples", "Proben", 60, "e", False),
            ("rate", "Proben/h", 70, "e", False),
            ("sold", "Verkauf (Basis + Bonus)", 170, "e", True),
        ])
        frame.pack(fill="both", expand=True)
        f2 = ttk.LabelFrame(pw, text="Proben nach Art (ganzer Zeitraum)", padding=4)
        frame, self.t_species = make_tree(f2, [
            ("n", "Anzahl", 60, "e", False),
            ("species", "Art", 300, "w", True),
        ])
        frame.pack(fill="both", expand=True)
        pw.add(f1, weight=2)
        pw.add(f2, weight=1)
        ttk.Label(self, textvariable=self.v_total, justify="left").pack(anchor="w",
                                                                         pady=(8, 0))

    def reload(self):
        if self.loading:
            return
        try:
            days = parse_int(self.v_days.get(), "Zeitraum", 1)
        except core.ExobioError as e:
            self.v_total.set(f"FEHLER: {e}")
            return
        self.app.settings["stats_days"] = days
        self.loading = True
        self.b_reload.configure(state="disabled")
        self.v_total.set("Lese Journals ...")
        BackgroundTask(self, lambda log: (days, core.collect_stats(days=days)),
                       self._on_loaded, self._on_error)

    def _on_error(self, msg):
        self.loading = False
        self.b_reload.configure(state="normal")
        self.v_total.set(f"FEHLER: {msg}")

    def _on_loaded(self, data):
        days, result = data
        self.loading = False
        self.b_reload.configure(state="normal")
        sessions, t = result["sessions"], result["totals"]

        self.t_sessions.delete(*self.t_sessions.get_children())
        for s in reversed(sessions):  # neueste oben
            sold = sum(b + bo for _, _, b, bo in s["sales"])
            rate = s["n_samples"] / s["hours"] if s["n_samples"] else None
            self.t_sessions.insert("", "end", values=(
                f"{s['start'].astimezone():%d.%m.%Y %H:%M}", f"{s['hours']:.1f}",
                s["jumps"], f"{s['distance']:.0f}", s["n_samples"] or "",
                fmt_num(rate), core.fmt_cr(sold) if s["sales"] else ""))
        self.t_species.delete(*self.t_species.get_children())
        for sp, n in t["samples"].most_common():
            self.t_species.insert("", "end", values=(n, sp))

        if not sessions:
            self.v_total.set(f"Keine Sessions mit Aktivitaet in den letzten {days} Tagen.")
            return
        lines = [f"Summe {days} Tage: {len(sessions)} Sessions, {t['active_h']:.1f} h aktiv | "
                 f"Spruenge {t['jumps']} | Distanz {t['distance']:.0f} ly"]
        if t["n_samples"]:
            lines.append(f"Proben: {t['n_samples']} -> "
                         f"{t['n_samples'] / t['active_h']:.1f} Proben/h")
        if t["entries"]:
            total = t["base"] + t["bonus"]
            lines.append(f"Verkauft: {t['entries']} Eintraege | Basis {core.fmt_cr(t['base'])}"
                         f" | Bonus {core.fmt_cr(t['bonus'])}")
            lines.append(f"Gesamt {core.fmt_cr(total)}"
                         f" | Credits/h {core.fmt_cr(int(total / t['active_h']))}")
        self.v_total.set("\n".join(lines))


# ----------------------------
# Reiter: Meldungen
# ----------------------------
class MessagesPanel(ttk.Frame):
    """Meldungen der letzten Routenberechnung (Fortschritt, Hinweise, Fehler)."""

    def __init__(self, parent, app):
        super().__init__(parent, padding=8)
        self.app = app
        self.text = tk.Text(self, wrap="word", state="disabled", font="TkDefaultFont",
                            relief="flat")
        ys = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=ys.set)
        self.text.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        self.text.tag_configure("err", foreground=ERROR_COLOR)

    def log(self, msg, err=False):
        """Haengt eine Meldung an. Rueckgabe: der angezeigte Text."""
        msg = msg.strip("\n")
        if err and not msg.startswith(("FEHLER", "HINWEIS")):
            msg = "HINWEIS: " + msg
        self.text.configure(state="normal")
        self.text.insert("end", msg + "\n", "err" if err else ())
        self.text.see("end")
        self.text.configure(state="disabled")
        return msg

    def clear(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")


# ----------------------------
# Reiter: Koordinaten (Ziel auf einem Planeten anfliegen)
# ----------------------------
def turn_text(turn):
    if turn is None:
        return ""
    if abs(turn) < 3:
        return "geradeaus"
    return f"{abs(turn):.0f}° {'rechts' if turn > 0 else 'links'}"


class NavPanel(ttk.Frame):
    """Ziel eingeben oder aus der Liste waehlen; liest Status.json und zeigt Kurs/Entfernung,
    auf Wunsch im durchsichtigen Overlay ueber dem Spiel."""

    def __init__(self, parent, app):
        super().__init__(parent, padding=8)
        self.app = app
        s = app.settings.get("nav", {})
        self.target = s.get("target")  # {"lat", "lon", "body", "name"} oder None
        self.spots = [p for p in s.get("spots", []) if isinstance(p, dict)]
        self.overlay_pos = s.get("overlay_pos")
        self.overlay = None
        self.pos = None
        self.tracker = core.ApproachTracker()
        self._last_body = None
        self._row_spots = {}

        self.v_here = tk.StringVar(value="Position: noch nicht gelesen")
        self.v_entry = tk.StringVar(value=s.get("entry", ""))
        self.v_target = tk.StringVar()
        self.v_nav = tk.StringVar()
        self.v_overlay = tk.BooleanVar(value=False)
        self.v_move = tk.BooleanVar(value=False)

        ttk.Label(self, textvariable=self.v_here, wraplength=460, justify="left").pack(
            anchor="w")

        ttk.Label(self, text="Ziel", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(10, 2))
        row = ttk.Frame(self)
        row.pack(fill="x")
        ttk.Label(row, text="Breite, Laenge:").pack(side="left")
        self.e_entry = ttk.Entry(row, textvariable=self.v_entry, width=22)
        self.e_entry.pack(side="left", padx=4)
        self.e_entry.bind("<Return>", lambda e: self.set_from_entry())
        ttk.Button(row, text="Einfuegen", command=self.paste_entry).pack(side="left")
        ttk.Button(row, text="Setzen", command=self.set_from_entry).pack(side="left", padx=(4, 0))
        ttk.Label(self, textvariable=self.v_target, wraplength=460, justify="left").pack(
            anchor="w", pady=(4, 0))
        ttk.Label(self, textvariable=self.v_nav, font=("Segoe UI", 10, "bold"),
                  wraplength=460, justify="left").pack(anchor="w", pady=(2, 0))

        row = ttk.Frame(self)
        row.pack(fill="x", pady=(8, 0))
        ttk.Checkbutton(row, text="Overlay ueber dem Spiel", variable=self.v_overlay,
                        command=self._toggle_overlay).pack(side="left")
        ttk.Checkbutton(row, text="Overlay verschieben", variable=self.v_move,
                        command=self._toggle_move).pack(side="left", padx=(12, 0))

        ttk.Label(self, text="Gespeicherte Punkte (aktueller Planet oben)",
                  font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(12, 2))
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(0, 4))
        ttk.Button(row, text="Als Ziel", command=self.target_from_list).pack(side="left")
        ttk.Button(row, text="Position merken ...", command=self.remember).pack(
            side="left", padx=4)
        ttk.Button(row, text="Loeschen", command=self.delete_spot).pack(side="left")
        frame, self.tree = make_tree(self, [
            ("name", "Name", 110, "w", False),
            ("body", "Body", 170, "w", True),
            ("lat", "Breite", 70, "e", False),
            ("lon", "Laenge", 70, "e", False),
        ])
        frame.pack(fill="both", expand=True)
        self.tree.tag_configure("here", font=("Segoe UI", 9, "bold"))
        self.tree.bind("<Double-1>", lambda e: self.target_from_list())

        self._show_target()
        self._fill_tree()
        self.after(NAV_INTERVAL_MS, self._tick)

    # --- Ziel ---
    def paste_entry(self):
        try:
            self.v_entry.set(self.clipboard_get().strip())
        except tk.TclError:
            self.app.status("Zwischenablage ist leer.")
            return
        self.set_from_entry()

    def set_from_entry(self):
        try:
            lat, lon = core.parse_latlon(self.v_entry.get())
        except core.ExobioError as e:
            self.app.status(f"FEHLER: {e}")
            self._show_target()
            self.v_target.set(f"FEHLER: {e}\n{self.v_target.get()} (unveraendert)")
            return
        body = self.pos["body"] if self.pos else ""
        self.set_target({"lat": lat, "lon": lon, "body": body, "name": "Eingabe"})

    def set_target(self, target):
        self.target = target
        self.tracker.reset()
        self._show_target()
        self._update_nav()
        self.app.status(f"Ziel gesetzt: {self.v_target.get()}")

    def _show_target(self):
        t = self.target
        if not t:
            self.v_target.set("Kein Ziel gesetzt.")
            return
        where = f", {t['body']}" if t.get("body") else ""
        self.v_target.set(f"Ziel: {t.get('name') or 'Punkt'}{where} "
                          f"({t['lat']:.4f}, {t['lon']:.4f})")

    # --- Liste ---
    def _all_spots(self):
        return ([dict(p, builtin=True) for p in core.BUILTIN_SPOTS]
                + [dict(p, builtin=False) for p in self.spots])

    def _fill_tree(self):
        here = core.norm_body(self.pos["body"]) if self.pos else None
        spots = self._all_spots()
        spots.sort(key=lambda p: core.norm_body(p["body"]) != here)  # stabil: Reihenfolge bleibt
        self.tree.delete(*self.tree.get_children())
        self._row_spots = {}
        for p in spots:
            tags = ("here",) if core.norm_body(p["body"]) == here else ()
            iid = self.tree.insert("", "end", tags=tags, values=(
                p["name"], p["body"], f"{p['lat']:.4f}", f"{p['lon']:.4f}"))
            self._row_spots[iid] = p

    def _selected_spot(self):
        sel = self.tree.selection()
        return self._row_spots.get(sel[0]) if sel else None

    def target_from_list(self):
        p = self._selected_spot()
        if p is None:
            self.app.status("Erst einen Punkt in der Liste waehlen.")
            return
        self.set_target({k: p[k] for k in ("lat", "lon", "body", "name")})

    def remember(self):
        pos = self.pos
        if pos is None:
            self.app.status("Keine Planetenposition: erst auf/ueber einem Planeten sein.")
            return
        name = simpledialog.askstring("Position merken", f"Name fuer den Punkt auf {pos['body']}:",
                                      initialvalue=f"Punkt {len(self.spots) + 1}", parent=self)
        if not name:
            return
        self.spots.append({"body": pos["body"], "lat": round(pos["lat"], 4),
                           "lon": round(pos["lon"], 4), "name": name.strip()})
        self._fill_tree()
        self.app.status(f"Gemerkt: {name.strip()} auf {pos['body']}")

    def delete_spot(self):
        p = self._selected_spot()
        if p is None:
            self.app.status("Erst einen Punkt in der Liste waehlen.")
            return
        if p["builtin"]:
            self.app.status("Eingebaute Punkte lassen sich nicht loeschen.")
            return
        self.spots = [s for s in self.spots
                      if (s["body"], s["lat"], s["lon"], s["name"])
                      != (p["body"], p["lat"], p["lon"], p["name"])]
        self._fill_tree()

    # --- Live ---
    def _active(self):
        return self.v_overlay.get() or self.app.nb.select() == str(self)

    def _tick(self):
        try:
            if self._active():
                self.poll()
        finally:
            self.after(NAV_INTERVAL_MS, self._tick)

    def poll(self, status=None, now=None):
        """Status.json lesen (Tests uebergeben status/now) und Anzeige aktualisieren."""
        if status is None:
            status = core.read_status()
            if status is None:
                return  # Datei fehlt oder wird gerade geschrieben: alten Stand behalten
        self.pos = core.surface_position(status)
        body = self.pos["body"] if self.pos else None
        if body != self._last_body:
            self._last_body = body
            self.tracker.reset()
            self._fill_tree()
        if self.pos:
            p = self.pos
            alt = f" | Hoehe {core.fmt_distance(p['alt'])}" if p["alt"] else ""
            self.v_here.set(f"Hier: {p['body'] or '?'} ({p['lat']:.4f}, {p['lon']:.4f}){alt}")
        else:
            self.v_here.set("Hier: keine Planetenposition (nicht in der Naehe eines Planeten)")
        self._update_nav(time.monotonic() if now is None else now)

    def _update_nav(self, now=None):
        info, eta = None, None
        if self.target and self.pos:
            info = core.nav_info(self.pos, self.target)
            if info["distance"] is not None and now is not None:
                self.tracker.feed(now, info["distance"])
                eta = self.tracker.eta()
        self.v_nav.set(self._nav_text(info, eta))
        if self.overlay is not None:
            self.overlay.draw(info, eta, self._overlay_hint(info))

    def _overlay_hint(self, info):
        if not self.target:
            return "Kein Ziel"
        if not self.pos:
            return "Keine Planetenposition"
        if info and info["other_body"]:
            return f"Ziel liegt auf {self.target['body']}"
        return ""

    def _nav_text(self, info, eta):
        hint = self._overlay_hint(info)
        if info is None or (hint and not info["other_body"]):
            return hint
        parts = []
        if info["distance"] is not None:
            parts.append(core.fmt_distance(info["distance"]))
        parts.append(f"Kurs {info['bearing']:.0f}°")
        if info["turn"] is not None:
            parts.append(turn_text(info["turn"]))
        if eta is not None:
            parts.append(f"Ankunft in {core.fmt_duration(eta)}")
        if info["sink"] is not None:
            parts.append(f"Sinkwinkel {info['sink']:.0f}°")
        text = " | ".join(parts)
        return f"{hint}\n{text}" if hint else text

    # --- Overlay ---
    def _toggle_overlay(self):
        if self.v_overlay.get():
            self.overlay = NavOverlay(self.app, self.overlay_pos, self._overlay_moved)
            self.overlay.set_movable(self.v_move.get())
            self.poll()
            self._update_nav()
        elif self.overlay is not None:
            self.overlay.destroy()
            self.overlay = None

    def _toggle_move(self):
        if self.overlay is not None:
            self.overlay.set_movable(self.v_move.get())
        elif self.v_move.get():
            self.app.status("Erst das Overlay einschalten, dann verschieben.")

    def _overlay_moved(self, x, y):
        self.overlay_pos = [x, y]

    def settings(self):
        return {"target": self.target, "spots": self.spots, "entry": self.v_entry.get(),
                "overlay_pos": self.overlay_pos}


class NavOverlay(tk.Toplevel):
    """Randloses, durchsichtiges Fenster ueber dem Spiel: Pfeil zum Ziel + Text.
    Nur Pfeil und Schrift sind sichtbar; Mausklicks gehen durch (ausser beim Verschieben)."""

    W, H = 240, 260
    KEY = "#010101"      # diese Farbe wird durchsichtig
    HUD = "#ff8c00"      # Orange wie das Elite-HUD
    SHADOW = "#000000"
    MOVE_BG = "#303030"

    def __init__(self, master, pos, on_moved):
        super().__init__(master)
        self.on_moved = on_moved
        self.movable = False
        self._drag = None
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=self.KEY)
        self.attributes("-transparentcolor", self.KEY)
        self.canvas = tk.Canvas(self, width=self.W, height=self.H, bg=self.KEY,
                                highlightthickness=0)
        self.canvas.pack()
        if pos and len(pos) == 2:
            x, y = int(pos[0]), int(pos[1])
        else:
            x, y = (self.winfo_screenwidth() - self.W) // 2, 140
        self.geometry(f"{self.W}x{self.H}+{x}+{y}")
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.update_idletasks()
        self._last = (None, None, "Kein Ziel")
        self.draw(None, None, "Kein Ziel")

    # --- Klick-durchlaessig (nur Windows) ---
    def _set_click_through(self, on):
        if os.name != "nt":
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = int(self.wm_frame(), 16)
            GWL_EXSTYLE = -20
            WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x80000, 0x20
            WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80, 0x08000000
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            style = style | WS_EX_TRANSPARENT if on else style & ~WS_EX_TRANSPARENT
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        except (OSError, AttributeError, ValueError):
            pass  # dann eben nicht klick-durchlaessig

    def set_movable(self, movable):
        self.movable = movable
        self._set_click_through(not movable)
        self.draw(*self._last)

    def _press(self, event):
        if self.movable:
            self._drag = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def _motion(self, event):
        if self._drag:
            self.geometry(f"+{event.x_root - self._drag[0]}+{event.y_root - self._drag[1]}")

    def _release(self, event):
        if self._drag:
            self._drag = None
            self.on_moved(self.winfo_x(), self.winfo_y())

    # --- Zeichnen ---
    def _text(self, x, y, text, size, bold=False):
        font = ("Segoe UI", size, "bold" if bold else "normal")
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1), (2, 2)):  # dunkler Rand, lesbar auf hellem Grund
            self.canvas.create_text(x + dx, y + dy, text=text, fill=self.SHADOW, font=font)
        self.canvas.create_text(x, y, text=text, fill=self.HUD, font=font)

    def draw(self, info, eta, hint):
        self._last = (info, eta, hint)
        c = self.canvas
        c.delete("all")
        if self.movable:
            c.create_rectangle(1, 1, self.W - 2, self.H - 2, fill=self.MOVE_BG,
                               outline=self.HUD, dash=(4, 3))
            self._text(self.W // 2, self.H - 12, "ziehen zum Verschieben", 9)
        cx, cy, r = self.W // 2, 95, 58
        y = 172
        if info is not None and info["turn"] is not None:
            a = math.radians(info["turn"])
            pts = []
            for px, py in ((0, -r), (r * 0.55, r * 0.6), (0, r * 0.25), (-r * 0.55, r * 0.6)):
                pts += [cx + px * math.cos(a) - py * math.sin(a),
                        cy + px * math.sin(a) + py * math.cos(a)]
            c.create_polygon(pts, fill=self.HUD, outline=self.SHADOW, width=2)
        if info is not None:
            if info["distance"] is not None:
                self._text(cx, y, core.fmt_distance(info["distance"]), 18, bold=True)
            line = f"Kurs {info['bearing']:.0f}°"
            if eta is not None:
                line += f"   Ankunft {core.fmt_duration(eta)}"
            self._text(cx, y + 28, line, 11, bold=True)
            if info["sink"] is not None:
                self._text(cx, y + 50, f"Sinkwinkel {info['sink']:.0f}°", 10)
        if hint:
            self._text(cx, 20 if info is not None else cy, hint, 10, bold=True)


# ----------------------------
# Hauptfenster
# ----------------------------
class App(tk.Tk):
    TABS = ("route", "einstellungen", "proben", "statistik", "koordinaten", "meldungen")

    def __init__(self):
        super().__init__()
        self.title("Exobiologie-Werkzeuge")
        self.settings = load_settings()
        self.geometry(self.settings.get("geometry", "560x760"))
        self.minsize(480, 360)
        self.report_callback_exception = self._on_exception

        # Statusleiste zuerst packen, damit sie beim Verkleinern sichtbar bleibt
        self.v_status = tk.StringVar(value="Bereit.")
        self.v_live = tk.BooleanVar(value=self.settings.get("live", True))
        self.v_topmost = tk.BooleanVar(value=self.settings.get("topmost", True))
        self.watcher = None
        bar = ttk.Frame(self)
        bar.pack(fill="x", side="bottom", padx=6, pady=6)
        # Haken zuerst packen: bei schmalem Fenster schrumpft der Statustext, nicht die Haken
        ttk.Checkbutton(bar, text="Live", variable=self.v_live,
                        command=self._on_live_toggle).pack(side="right", padx=(8, 0))
        ttk.Checkbutton(bar, text="Vordergrund", variable=self.v_topmost,
                        command=self._apply_topmost).pack(side="right", padx=(8, 0))
        ttk.Label(bar, textvariable=self.v_status, relief="sunken", anchor="w",
                  padding=(6, 2)).pack(fill="x", side="left", expand=True)
        self._apply_topmost()

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        self.messages = MessagesPanel(self.nb, self)  # zuerst: RoutePanel meldet hierhin
        self.route = RoutePanel(self.nb, self)
        self.onhand = OnhandPanel(self.nb, self)
        self.stats = StatsPanel(self.nb, self)
        self.nav = NavPanel(self.nb, self)
        self.nb.add(self.route, text="Route")
        self.nb.add(self.route.settings_page, text="Einstellungen")
        self.nb.add(self.onhand, text="Proben an Bord")
        self.nb.add(self.stats, text="Statistik")
        self.nb.add(self.nav, text="Koordinaten")
        self.nb.add(self.messages, text="Meldungen")
        tab = self.settings.get("tab", "route")
        if tab in self.TABS:
            self.nb.select(self.TABS.index(tab))

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        # Journals im Hintergrund lesen, sobald das Fenster steht
        self.after(200, self.onhand.reload)
        self.after(300, self.stats.reload)
        self.after(LIVE_INTERVAL_MS, self._live_tick)

    def status(self, text):
        self.v_status.set(f"{datetime.now():%H:%M:%S}  {text}")

    # --- Live-Modus ---
    def set_watcher(self, watcher, current_system):
        """Proben-Reiter hat alle Journals gelesen; ab hier liest der Watcher nur Neues."""
        self.watcher = watcher
        if current_system:
            self.route.on_position(current_system)

    def _apply_topmost(self):
        """Fenster ueber dem Spiel halten (Elite im rahmenlosen Fenstermodus)."""
        self.attributes("-topmost", self.v_topmost.get())

    def _on_live_toggle(self):
        self.status("Live an: Proben und Routenfortschritt folgen dem Journal."
                    if self.v_live.get() else "Live aus.")

    def _live_tick(self):
        try:
            if self.v_live.get() and self.watcher is not None and not self.onhand.loading:
                self.live_events(self.watcher.poll())
        finally:
            self.after(LIVE_INTERVAL_MS, self._live_tick)

    def live_events(self, events):
        if not events:
            return
        self.onhand.feed(events)
        jumps = [ev["StarSystem"] for ev in events
                 if ev.get("event") in core.POSITION_EVENTS and ev.get("StarSystem")]
        if jumps:
            self.status(self.route.on_jump(jumps[-1]))

    def save(self):
        self.settings["route"] = self.route.settings()
        self.settings["nav"] = self.nav.settings()
        self.settings["tab"] = self.TABS[self.nb.index(self.nb.select())]
        self.settings["geometry"] = self.geometry()
        self.settings["live"] = self.v_live.get()
        self.settings["topmost"] = self.v_topmost.get()
        save_settings(self.settings)

    def on_close(self):
        self.save()
        self.destroy()

    def _on_exception(self, exc, val, tb):
        text = "".join(traceback.format_exception(exc, val, tb))
        messagebox.showerror("Unerwarteter Fehler", text[-2000:], parent=self)


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
