#!/usr/bin/env python3
"""
Oberflaeche fuer die Exobiologie-Tools (tkinter, nur Standardbibliothek).

Drei Reiter: Route (optimizer), Proben (onhand), Statistik (stats).
Die Logik steckt in exobio_core.py; hier nur Eingaben und Anzeige.
Langsame Arbeit (Route berechnen, alle Journals lesen) laeuft in einem
Hintergrund-Thread, damit das Fenster bedienbar bleibt.

Start: Doppelklick auf gui.bat (ohne Konsolenfenster) oder python gui.py
"""

import json
import os
import queue
import threading
import traceback
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import exobio_core as core

APP_DIR = Path(__file__).resolve().parent
SETTINGS_FILE = APP_DIR / "gui_settings.json"
OWN_COORDS = "Eigene Koordinaten"
ERROR_COLOR = "#b00020"
MARK_DONE, MARK_HERE, MARK_NEXT = "\u2713", "\u25cf", "\u25ba"  # Haken, Punkt, Pfeil
LIVE_INTERVAL_MS = 2000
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

        self._build(targets)
        self._update_states()
        self.find_csv()
        self.read_position()
        self.load_existing_route()

    # --- Aufbau ---
    def _build(self, targets):
        form = self.form = ttk.LabelFrame(self, text="Einstellungen", padding=8)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        r = 0

        ttk.Label(form, text="Quelle:").grid(row=r, column=0, sticky="nw")
        src = ttk.Frame(form)
        src.grid(row=r, column=1, columnspan=2, sticky="ew")
        src.columnconfigure(2, weight=1)
        ttk.Radiobutton(src, text="Spansh-Suche online", value="spansh",
                        variable=self.v_source, command=self._update_states
                        ).grid(row=0, column=0, sticky="w")
        online = ttk.Frame(src)
        online.grid(row=0, column=1, columnspan=2, sticky="w")
        ttk.Label(online, text="max. Bodies (naechste zuerst):").pack(side="left",
                                                                       padx=(8, 4))
        self.s_max_bodies = ttk.Spinbox(online, from_=500, to=core.SPANSH_MAX_BODIES,
                                        increment=500, width=7,
                                        textvariable=self.v_max_bodies)
        self.s_max_bodies.pack(side="left")
        ttk.Label(src, text="    eigener Link (leer = eingebaut):").grid(
            row=1, column=0, sticky="w")
        self.e_spansh_url = ttk.Entry(src, textvariable=self.v_spansh_url, width=40)
        self.e_spansh_url.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(8, 0))
        ttk.Radiobutton(src, text="Spansh-Export (CSV):", value="csv",
                        variable=self.v_source, command=self._update_states
                        ).grid(row=2, column=0, sticky="w", pady=(4, 0))
        # Knoepfe vor dem Dateinamen: bei schmalem Fenster wird nur der Name abgeschnitten
        ttk.Label(src, textvariable=self.v_csv_label).grid(row=2, column=2, sticky="w",
                                                           padx=(8, 0), pady=(4, 0))
        btns = ttk.Frame(src)
        btns.grid(row=2, column=1, sticky="w", padx=(8, 0), pady=(4, 0))
        self.b_find_csv = ttk.Button(btns, text="Neuesten suchen", command=self.find_csv)
        self.b_find_csv.pack(side="left")
        self.b_choose_csv = ttk.Button(btns, text="Datei waehlen ...", command=self.choose_csv)
        self.b_choose_csv.pack(side="left", padx=(4, 0))
        r += 1

        ttk.Label(form, text="Start:").grid(row=r, column=0, sticky="nw", pady=(6, 0))
        start = ttk.Frame(form)
        start.grid(row=r, column=1, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Radiobutton(start, text="Aktuelle Position aus Journal:", value="auto",
                        variable=self.v_start_mode, command=self._update_states
                        ).grid(row=0, column=0, sticky="w")
        ttk.Label(start, textvariable=self.v_auto_pos).grid(row=0, column=1, columnspan=4,
                                                            sticky="w")
        ttk.Radiobutton(start, text="System:", value="name", variable=self.v_start_mode,
                        command=self._update_states).grid(row=1, column=0, sticky="w")
        self.e_start_name = ttk.Entry(start, textvariable=self.v_start_name, width=40)
        self.e_start_name.grid(row=1, column=1, columnspan=4, sticky="w")
        ttk.Radiobutton(start, text="Koordinaten X / Y / Z:", value="coords",
                        variable=self.v_start_mode, command=self._update_states
                        ).grid(row=2, column=0, sticky="w")
        self.e_start_xyz = []
        for i, v in enumerate(self.v_start_xyz):
            e = ttk.Entry(start, textvariable=v, width=12)
            e.grid(row=2, column=1 + i, sticky="w", padx=(0, 4))
            self.e_start_xyz.append(e)
        r += 1

        ttk.Label(form, text="Min. Bodies pro System:").grid(row=r, column=0, sticky="w",
                                                              pady=(6, 0))
        ttk.Spinbox(form, from_=1, to=50, width=5, textvariable=self.v_min_bodies
                    ).grid(row=r, column=1, sticky="w", pady=(6, 0))
        r += 1

        ttk.Label(form, text="Modus:").grid(row=r, column=0, sticky="nw", pady=(6, 0))
        mode = ttk.Frame(form)
        mode.grid(row=r, column=1, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Radiobutton(mode, text="Alle Ziele (kuerzeste Rundroute)", value="alle",
                        variable=self.v_mode, command=self._update_states
                        ).grid(row=0, column=0, columnspan=5, sticky="w")
        ttk.Radiobutton(mode, text="Korridor Richtung:", value="korridor",
                        variable=self.v_mode, command=self._update_states
                        ).grid(row=1, column=0, sticky="w")
        self.c_target = ttk.Combobox(mode, textvariable=self.v_target, values=targets,
                                     state="readonly", width=20)
        self.c_target.grid(row=1, column=1, columnspan=2, sticky="w")
        self.c_target.bind("<<ComboboxSelected>>", lambda e: self._update_states())
        ttk.Label(mode, text="max. seitlich (ly, leer = egal):").grid(row=1, column=3,
                                                                    sticky="e", padx=(12, 4))
        self.e_korridor = ttk.Entry(mode, textvariable=self.v_korridor, width=8)
        self.e_korridor.grid(row=1, column=4, sticky="w")
        ttk.Label(mode, text="Ziel X / Y / Z:").grid(row=2, column=0, sticky="e", padx=(0, 4))
        self.e_target_xyz = []
        for i, v in enumerate(self.v_target_xyz):
            e = ttk.Entry(mode, textvariable=v, width=12)
            e.grid(row=2, column=1 + i, sticky="w", padx=(0, 4))
            self.e_target_xyz.append(e)
        r += 1

        excl = ttk.Frame(form)
        excl.grid(row=r, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Checkbutton(excl, text="Systeme auslassen, in denen ich in den letzten",
                        variable=self.v_exclude, command=self._update_states
                        ).pack(side="left")
        self.s_exclude_days = ttk.Spinbox(excl, from_=1, to=3650, width=6,
                                          textvariable=self.v_exclude_days)
        self.s_exclude_days.pack(side="left", padx=4)
        ttk.Label(excl, text="Tagen war").pack(side="left")
        r += 1

        ttk.Label(form, text="Ausgabedatei:").grid(row=r, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(form, textvariable=self.v_out, width=40).grid(row=r, column=1, sticky="w",
                                                                 pady=(6, 0))
        r += 1

        act = ttk.Frame(form)
        act.grid(row=r, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        self.b_compute = ttk.Button(act, text="Route berechnen", command=self.compute)
        self.b_compute.pack(side="left")
        ttk.Button(act, text="Route laden ...", command=self.choose_route).pack(
            side="left", padx=(6, 0))
        self.progress = ttk.Progressbar(act, mode="indeterminate", length=160)

        # Ergebnis
        res = ttk.LabelFrame(self, text="Route", padding=8)
        res.pack(fill="both", expand=True, pady=(8, 0))
        top = ttk.Frame(res)
        top.pack(fill="x")
        ttk.Label(top, textvariable=self.v_summary).pack(side="left")
        ttk.Button(top, text="Naechstes System kopieren", command=self.copy_next).pack(
            side="right")
        ttk.Checkbutton(top, text="Nach Sprung automatisch kopieren (bei Live)",
                        variable=self.v_autocopy).pack(side="right", padx=(0, 12))
        ttk.Label(res, text="Doppelklick auf eine Zeile kopiert den Systemnamen.",
                  foreground="gray").pack(anchor="w")
        frame, self.tree = make_tree(res, [
            ("st", "", 30, "center", False),
            ("nr", "Nr", 45, "e", False),
            ("system", "System", 260, "w", True),
            ("bodies", "Bodies", 60, "e", False),
            ("jump", "Sprung (ly)", 85, "e", False),
            ("names", "Body-Namen", 300, "w", True),
        ])
        frame.pack(fill="both", expand=True, pady=(4, 0))
        self.tree.bind("<Double-1>", self._on_double_click)

        # Fehlerzeile ganz oben, nur sichtbar, wenn es einen Fehler gibt (Details: Reiter Meldungen)
        self.l_error = ttk.Label(self, textvariable=self.v_error, foreground=ERROR_COLOR,
                                 wraplength=760, justify="left")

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
                self.l_error.pack(fill="x", pady=(0, 6), before=self.form)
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
                         f" | Bonus {core.fmt_cr(t['bonus'])} | Gesamt {core.fmt_cr(total)}"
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
# Hauptfenster
# ----------------------------
class App(tk.Tk):
    TABS = ("route", "proben", "statistik", "meldungen")

    def __init__(self):
        super().__init__()
        self.title("Exobiologie-Werkzeuge")
        self.settings = load_settings()
        self.geometry(self.settings.get("geometry", "1100x800"))
        self.minsize(800, 600)
        self.report_callback_exception = self._on_exception

        # Statusleiste zuerst packen, damit sie beim Verkleinern sichtbar bleibt
        self.v_status = tk.StringVar(value="Bereit.")
        self.v_live = tk.BooleanVar(value=self.settings.get("live", True))
        self.v_topmost = tk.BooleanVar(value=self.settings.get("topmost", True))
        self.watcher = None
        bar = ttk.Frame(self)
        bar.pack(fill="x", side="bottom", padx=6, pady=6)
        ttk.Checkbutton(bar, text="Live (Journal beobachten)", variable=self.v_live,
                        command=self._on_live_toggle).pack(side="right", padx=(8, 0))
        ttk.Checkbutton(bar, text="Immer im Vordergrund", variable=self.v_topmost,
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
        self.nb.add(self.route, text="Route")
        self.nb.add(self.onhand, text="Proben an Bord")
        self.nb.add(self.stats, text="Statistik")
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
