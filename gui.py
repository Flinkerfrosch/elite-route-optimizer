#!/usr/bin/env python3
"""
Oberflaeche fuer die Exobiologie-Tools (tkinter, nur Standardbibliothek).

Reiter: Route + Karte + Einstellungen (optimizer), Proben (onhand), Statistik (stats),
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
import subprocess
import sys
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
PASSTHROUGH_MS = 300  # pruefen, ob Elite vorne ist (Maus durchs Fenster lassen)
ELITE_EXE = "elitedangerous64.exe"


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


class _ForegroundCheck:
    """Ist Elite das Fenster im Vordergrund? (Windows, per ctypes; Ergebnis je Fenster gemerkt)"""

    def __init__(self):
        self.hwnd, self.result = None, False
        self.ok = os.name == "nt"
        if not self.ok:
            return
        try:
            import ctypes
            from ctypes import wintypes
            self.ct, self.wt = ctypes, wintypes
            self.user32 = ctypes.WinDLL("user32")
            self.kernel32 = ctypes.WinDLL("kernel32")
            self.user32.GetForegroundWindow.restype = wintypes.HWND
            self.user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                                             ctypes.POINTER(wintypes.DWORD)]
            self.kernel32.OpenProcess.restype = wintypes.HANDLE
            self.kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            self.kernel32.QueryFullProcessImageNameW.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
            self.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        except (OSError, AttributeError, ImportError):
            self.ok = False

    def elite(self):
        if not self.ok:
            return False
        hwnd = self.user32.GetForegroundWindow()
        if not hwnd:
            return False
        if hwnd == self.hwnd:
            return self.result
        pid = self.wt.DWORD()
        self.user32.GetWindowThreadProcessId(hwnd, self.ct.byref(pid))
        result = False
        handle = self.kernel32.OpenProcess(0x1000, False, pid.value)  # nur Abfrage
        if handle:
            try:
                buf = self.ct.create_unicode_buffer(520)
                size = self.wt.DWORD(520)
                if self.kernel32.QueryFullProcessImageNameW(handle, 0, buf, self.ct.byref(size)):
                    result = os.path.basename(buf.value).lower() == ELITE_EXE
            finally:
                self.kernel32.CloseHandle(handle)
        self.hwnd, self.result = hwnd, result
        return result


def set_click_through(win, on):
    """Mausklicks gehen durch das Fenster hindurch (Windows; WS_EX_LAYERED + WS_EX_TRANSPARENT).
    Rueckgabe False, wenn es nicht geht."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = int(win.wm_frame(), 16)
        GWL_EXSTYLE, LWA_ALPHA = -20, 0x2
        WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x80000, 0x20
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if on:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT)
            user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)  # voll sichtbar
        else:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                                  style & ~(WS_EX_LAYERED | WS_EX_TRANSPARENT))
        return True
    except (OSError, AttributeError, ValueError):
        return False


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
# Farben: hell (Windows-Standard) / dunkel (angelehnt an das Elite-HUD)
# ----------------------------
DARK = {
    "bg": "#1e1e1e", "field": "#2a2a2a", "button": "#333333", "hover": "#404040",
    "border": "#4a4a4a", "fg": "#e6e6e6", "muted": "#8f8f8f", "accent": "#ff8c00",
    "sel": "#a85a00", "selfg": "#ffffff", "error": "#ff6b6b",
}
LIGHT_TEXT = {"bg": "#ffffff", "fg": "#000000", "sel": "#0078d7", "selfg": "#ffffff",
              "error": ERROR_COLOR, "muted": "#666666"}
MAP_PALETTES = {
    "hell": {
        "bg": "#ffffff", "frame": "#c0c0c0", "line": "#9aa5b1", "line_done": "#cfcfcf",
        "point": "#1f5fa8", "done": "#b0b0b0", "start": "#2e7d32", "here": "#ff8c00",
        "next": "#c62828", "sel": "#000000", "target": "#7b1fa2", "text": "#333333",
        "tip": "#fffbe6",
    },
    "dunkel": {
        "bg": "#161616", "frame": "#4a4a4a", "line": "#5c6670", "line_done": "#3a3a3a",
        "point": "#4fa3ff", "done": "#5a5a5a", "start": "#4caf50", "here": "#ff8c00",
        "next": "#ff5252", "sel": "#ffffff", "target": "#ce93d8", "text": "#e6e6e6",
        "tip": "#333333",
    },
}
MAP_COLORS = dict(MAP_PALETTES["hell"])  # aktuelle Kartenfarben, apply_theme tauscht sie aus


def apply_theme(app, dark):
    """Schaltet alle Reiter hell/dunkel. ttk ueber Stile (dunkel auf Basis 'clam'),
    tk-Widgets (Text, Canvas, Combobox-Liste) direkt."""
    s = app.style
    if dark:
        p = DARK
        s.theme_use("clam")
        s.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["field"],
                    bordercolor=p["border"], darkcolor=p["bg"], lightcolor=p["border"],
                    troughcolor=p["field"], focuscolor=p["accent"], insertcolor=p["fg"],
                    selectbackground=p["sel"], selectforeground=p["selfg"],
                    arrowcolor=p["fg"])
        s.map(".", background=[("disabled", p["bg"])], foreground=[("disabled", p["muted"])])
        s.configure("TButton", background=p["button"], padding=(8, 2))
        s.map("TButton", background=[("disabled", p["bg"]), ("pressed", p["sel"]),
                                     ("active", p["hover"])])
        for w in ("TEntry", "TCombobox", "TSpinbox"):
            s.configure(w, fieldbackground=p["field"], foreground=p["fg"],
                        background=p["button"], arrowcolor=p["fg"])
            s.map(w, fieldbackground=[("disabled", p["bg"]), ("readonly", p["field"])],
                  foreground=[("disabled", p["muted"])],
                  background=[("active", p["hover"])])
        for w in ("TCheckbutton", "TRadiobutton"):
            s.configure(w, indicatorbackground=p["field"], indicatorforeground=p["accent"],
                        background=p["bg"])
            s.map(w, background=[("active", p["bg"])],
                  indicatorbackground=[("disabled", p["bg"]), ("pressed", p["hover"])],
                  indicatorforeground=[("disabled", p["muted"])])
        s.configure("TNotebook", background=p["bg"], bordercolor=p["border"])
        # schmale Reiter wie im hellen Theme, sonst schneidet 'clam' bei 500 px die Namen ab
        s.configure("TNotebook.Tab", background=p["button"], foreground=p["fg"],
                    padding=(3, 1))
        s.map("TNotebook.Tab", background=[("selected", p["bg"]), ("active", p["hover"])],
              foreground=[("selected", p["accent"])], expand=[("selected", (0, 0, 0, 0))])
        s.configure("Treeview", background=p["field"], fieldbackground=p["field"],
                    foreground=p["fg"], bordercolor=p["border"])
        s.map("Treeview", background=[("selected", p["sel"])],
              foreground=[("selected", p["selfg"])])
        s.configure("Treeview.Heading", background=p["button"], foreground=p["fg"],
                    bordercolor=p["border"])
        s.map("Treeview.Heading", background=[("active", p["hover"])])
        s.configure("TScrollbar", background=p["button"], troughcolor=p["bg"],
                    arrowcolor=p["fg"], bordercolor=p["border"])
        s.map("TScrollbar", background=[("active", p["hover"])])
        s.configure("TLabelframe", background=p["bg"], bordercolor=p["border"])
        s.configure("TLabelframe.Label", background=p["bg"], foreground=p["fg"])
        s.configure("TProgressbar", background=p["accent"], troughcolor=p["field"])
        s.configure("Sash", background=p["border"])
        text = {"bg": p["field"], "fg": p["fg"], "sel": p["sel"], "selfg": p["selfg"],
                "error": p["error"], "muted": p["muted"]}
        root_bg = p["bg"]
    else:
        s.theme_use(app.base_theme)
        text = LIGHT_TEXT
        root_bg = s.lookup(".", "background") or "SystemButtonFace"
    s.configure("Error.TLabel", foreground=text["error"])
    s.configure("Hint.TLabel", foreground=text["muted"])
    app.configure(bg=root_bg)

    MAP_COLORS.clear()
    MAP_COLORS.update(MAP_PALETTES["dunkel" if dark else "hell"])

    # Auswahlliste der Combobox (tk.Listbox) fuer neue und schon erzeugte Listen
    for key, val in (("background", text["bg"]), ("foreground", text["fg"]),
                     ("selectBackground", text["sel"]), ("selectForeground", text["selfg"])):
        app.option_add(f"*TCombobox*Listbox.{key}", val)
    for cb in app.comboboxes():
        try:
            popdown = app.tk.call("ttk::combobox::PopdownWindow", cb)
            app.tk.call(f"{popdown}.f.l", "configure", "-background", text["bg"],
                        "-foreground", text["fg"], "-selectbackground", text["sel"],
                        "-selectforeground", text["selfg"])
        except tk.TclError:
            pass

    app.messages.set_colors(text)
    app.map.set_colors()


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
        self.v_pre_odyssey = tk.BooleanVar(value=s.get("pre_odyssey", False))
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
        # Routenart und Galaxy Plotter
        self.v_kind = tk.StringVar(value=s.get("kind", "exo"))
        self.v_plot_target = tk.StringVar(value=s.get("plot_target", "Colonia"))
        self.v_plot_neutron = tk.BooleanVar(value=s.get("plot_neutron", True))
        self.v_plot_refuel = tk.BooleanVar(value=s.get("plot_refuel", True))
        self.v_plot_inject = tk.BooleanVar(value=s.get("plot_inject", False))
        self.v_plot_secondary = tk.BooleanVar(value=s.get("plot_secondary", False))
        self.v_plot_inject_req = tk.BooleanVar(value=s.get("plot_inject_required", False))
        algo = s.get("plot_algorithm", core.GALAXY_OPTIONS["algorithm"])
        self.v_plot_algo = tk.StringVar(value=core.GALAXY_ALGORITHMS.get(
            algo, core.GALAXY_ALGORITHMS[core.GALAXY_OPTIONS["algorithm"]]))
        self.v_ship = tk.StringVar(value="(wird gelesen ...)")
        self.v_plot_charged = tk.BooleanVar(value=False)  # aus dem Journal, nicht gespeichert
        # Carrier-Route
        self.v_carrier_target = tk.StringVar(value=s.get("carrier_target", ""))
        kind = s.get("carrier_kind", "fleet")
        self.v_carrier_kind = tk.StringVar(value=core.CARRIER_TYPES.get(
            kind, core.CARRIER_TYPES["fleet"])["label"])
        self.v_carrier_fuel = tk.StringVar(value=s.get("carrier_fuel", ""))
        self.v_carrier_market = tk.StringVar(value=s.get("carrier_market", "0"))
        self.v_carrier_used = tk.StringVar(value=s.get("carrier_used", ""))
        self.v_carrier_calc = tk.BooleanVar(value=s.get("carrier_calc", False))
        self.carrier_stats_time = s.get("carrier_stats_time")  # Stand der eingetragenen Werte
        self.v_carrier_pos = tk.StringVar(value="(wird gelesen ...)")
        self.v_carrier_info = tk.StringVar(value="")
        self.route_file = s.get("route_file")  # zuletzt angezeigte Routendatei

        self._build(targets, parent)
        self._update_states()
        self.find_csv()
        self.read_position()
        self.load_existing_route()
        self.after(600, self.refresh_ship)
        self.after(650, self.refresh_charged)
        self.after(700, self.refresh_carrier)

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
        # Zeilen nur fuer bestimmte Routenarten; _update_states blendet die anderen aus
        self._kind_rows = []  # (Widget, Routenarten)
        group = None

        def head(text):
            nonlocal r
            w = ttk.Label(form, text=text, font=("TkDefaultFont", 9, "bold"))
            w.grid(row=r, column=0, columnspan=2, sticky="w", pady=(10 if r else 0, 2))
            if group is not None:
                self._kind_rows.append((w, group))
            r += 1

        def line(widget, pady: "int | tuple[int, int]" = 1, **kw):
            nonlocal r
            widget.grid(row=r, column=0, columnspan=2, sticky="w", pady=pady, **kw)
            if group is not None:
                self._kind_rows.append((widget, group))
            r += 1
            return widget

        f = line(ttk.Frame(form))  # Routenart (ohne Ueberschrift, spart Hoehe)
        for i, (text, value) in enumerate((("Exo-Route", "exo"),
                                           ("Ziel-Route (Plotter)", "plotter"),
                                           ("Carrier-Route", "carrier"))):
            ttk.Radiobutton(f, text=text, value=value, variable=self.v_kind,
                            command=self._update_states).pack(side="left",
                                                              padx=(12 if i else 0, 0))

        head("Start")
        group = ("exo", "plotter")
        f = line(ttk.Frame(form))
        ttk.Radiobutton(f, text="Aktuelle Position:", value="auto", variable=self.v_start_mode,
                        command=self._update_states).pack(side="left")
        ttk.Label(f, textvariable=self.v_auto_pos).pack(side="left", padx=(4, 0))
        group = ("carrier",)
        f = line(ttk.Frame(form))
        ttk.Radiobutton(f, text="Standort des Carriers:", value="auto",
                        variable=self.v_start_mode, command=self._update_states).pack(side="left")
        ttk.Label(f, textvariable=self.v_carrier_pos).pack(side="left", padx=(4, 0))
        group = None
        f = line(ttk.Frame(form))
        ttk.Radiobutton(f, text="System:", value="name", variable=self.v_start_mode,
                        command=self._update_states).pack(side="left")
        self.e_start_name = ttk.Entry(f, textvariable=self.v_start_name, width=34)
        self.e_start_name.pack(side="left", padx=(4, 0))
        group = ("exo",)  # Galaxy Plotter und Carrier brauchen einen Systemnamen
        line(ttk.Radiobutton(form, text="Koordinaten X / Y / Z:", value="coords",
                             variable=self.v_start_mode, command=self._update_states))
        f = line(ttk.Frame(form), padx=IND)
        self.e_start_xyz = []
        for v in self.v_start_xyz:
            e = ttk.Entry(f, textvariable=v, width=11)
            e.pack(side="left", padx=(0, 4))
            self.e_start_xyz.append(e)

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
        self.c_pre_odyssey = ttk.Checkbutton(
            form, variable=self.v_pre_odyssey,
            text=f"Nur vor Odyssey aktualisiert (bis {core.de_date(core.PRE_ODYSSEY_UNTIL)})")
        line(self.c_pre_odyssey, pady=(4, 1), padx=IND)
        line(ttk.Radiobutton(form, text="Spansh-Export (CSV)", value="csv",
                             variable=self.v_source, command=self._update_states),
             pady=(6, 1))
        f = line(ttk.Frame(form), padx=IND)
        self.b_find_csv = ttk.Button(f, text="Neuesten suchen", command=self.find_csv)
        self.b_find_csv.pack(side="left")
        self.b_choose_csv = ttk.Button(f, text="Datei waehlen ...", command=self.choose_csv)
        self.b_choose_csv.pack(side="left", padx=(4, 0))
        line(ttk.Label(form, textvariable=self.v_csv_label), padx=IND)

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

        f = line(ttk.Frame(form), pady=(8, 1))
        ttk.Label(f, text="Ausgabedatei:").pack(side="left")
        ttk.Entry(f, textvariable=self.v_out, width=30).pack(side="left", padx=(4, 0))

        group = ("plotter",)
        head("Ziel")
        f = line(ttk.Frame(form))
        ttk.Label(f, text="System:").pack(side="left")
        self.c_plot_target = ttk.Combobox(f, textvariable=self.v_plot_target, width=32,
                                          values=[t.title() for t in core.KNOWN_TARGETS])
        self.c_plot_target.pack(side="left", padx=(4, 0))
        line(ttk.Label(form, text="oder Koordinaten X / Y / Z; kennt Spansh das Ziel nicht, "
                                  "endet die Route beim naechsten bekannten System.",
                       style="Hint.TLabel", wraplength=440, justify="left"))
        head("Schiff (aus dem Journal)")
        f = line(ttk.Frame(form))
        ttk.Button(f, text="Neu lesen", command=self.refresh_ship).pack(side="left")
        ttk.Label(f, textvariable=self.v_ship).pack(side="left", padx=(8, 0))
        head("Optionen")
        line(ttk.Checkbutton(form, text="Neutronensterne nutzen (Supercharge)",
                             variable=self.v_plot_neutron))
        line(ttk.Checkbutton(form, text="Schon aufgeladen (folgt dem Journal)",
                             variable=self.v_plot_charged), padx=IND)
        for text, var in (("FSD-Injektionen immer nutzen", self.v_plot_inject),
                          ("FSD-Injektionen nur wenn noetig", self.v_plot_inject_req),
                          ("Sekundaersterne meiden", self.v_plot_secondary),
                          ("An jedem Scoop-Stern tanken", self.v_plot_refuel)):
            line(ttk.Checkbutton(form, text=text, variable=var))
        f = line(ttk.Frame(form), pady=(4, 1))
        ttk.Label(f, text="Algorithmus:").pack(side="left")
        self.c_plot_algo = ttk.Combobox(f, textvariable=self.v_plot_algo, state="readonly",
                                        width=14, values=list(core.GALAXY_ALGORITHMS.values()))
        self.c_plot_algo.pack(side="left", padx=(4, 0))

        group = ("carrier",)
        head("Ziel")
        f = line(ttk.Frame(form))
        ttk.Label(f, text="System:").pack(side="left")
        self.c_carrier_target = ttk.Combobox(f, textvariable=self.v_carrier_target, width=32,
                                             values=[t.title() for t in core.KNOWN_TARGETS])
        self.c_carrier_target.pack(side="left", padx=(4, 0))
        line(ttk.Label(form, text="Mehrere Ziele mit ; trennen, sie werden der Reihe nach "
                                  "angeflogen.", style="Hint.TLabel", wraplength=440,
                       justify="left"))
        head("Carrier (aus dem Journal)")
        f = line(ttk.Frame(form))
        self.c_carrier_kind = ttk.Combobox(
            f, textvariable=self.v_carrier_kind, state="readonly", width=16,
            values=[t["label"] for t in core.CARRIER_TYPES.values()])
        self.c_carrier_kind.pack(side="left")
        self.c_carrier_kind.bind("<<ComboboxSelected>>",
                                 lambda e: self.refresh_carrier(fill=True))
        ttk.Button(f, text="Neu lesen", command=lambda: self.refresh_carrier(fill=True)).pack(
            side="left", padx=(6, 0))
        f = line(ttk.Frame(form), pady=(4, 1))
        ttk.Label(f, text="Tritium im Tank:").pack(side="left")
        self.e_carrier_fuel = ttk.Entry(f, textvariable=self.v_carrier_fuel, width=6)
        self.e_carrier_fuel.pack(side="left", padx=(4, 0))
        ttk.Label(f, text="t   im Markt:").pack(side="left", padx=(2, 0))
        self.e_carrier_market = ttk.Entry(f, textvariable=self.v_carrier_market, width=6)
        self.e_carrier_market.pack(side="left", padx=(4, 0))
        ttk.Label(f, text="t").pack(side="left", padx=(2, 0))
        f = line(ttk.Frame(form))
        ttk.Label(f, text="Belegter Platz:").pack(side="left")
        ttk.Entry(f, textvariable=self.v_carrier_used, width=7).pack(side="left", padx=(4, 0))
        ttk.Label(f, text="t (Ladung, Crew, Module)").pack(side="left", padx=(2, 0))
        line(ttk.Checkbutton(form, text="Tritiumbedarf berechnen (Markt egal)",
                             variable=self.v_carrier_calc, command=self._update_states))
        line(ttk.Label(form, textvariable=self.v_carrier_info, style="Hint.TLabel",
                       wraplength=440, justify="left"))

        group = ("plotter", "carrier")
        line(ttk.Label(form, text="Spansh rechnet die Route; das dauert Sekunden bis Minuten.",
                       style="Hint.TLabel"), pady=(6, 1))

        group = None
        line(ttk.Button(form, text="Route berechnen", command=self.compute_from_settings),
             pady=(14, 0))
        head("Fenster")
        line(ttk.Checkbutton(form, text="Maus geht durchs Fenster, solange Elite vorne ist",
                             variable=self.app.v_passthrough))
        line(ttk.Label(form, text="Gegen das Hineinrutschen der Maus beim Fliegen. Zum Bedienen "
                                  "Alt+Tab oder das Fenster in der Taskleiste anklicken.",
                       style="Hint.TLabel", wraplength=440, justify="left"))
        head("Programm")
        line(ttk.Checkbutton(form, text="Beim Start nach Updates suchen",
                             variable=self.app.v_update_check))
        f = line(ttk.Frame(form))
        self.app.b_update = ttk.Button(f, text="Jetzt nach Updates suchen",
                                       command=lambda: self.app.check_update(manual=True))
        self.app.b_update.pack(side="left")
        line(ttk.Label(form, textvariable=self.app.v_update_info, style="Hint.TLabel",
                       wraplength=440, justify="left"))

    def _build_flight(self):
        """Reiter Route: Knoepfe oben, der Rest gehoert der Tabelle."""
        # Fehlerzeile ganz oben, nur sichtbar, wenn es einen Fehler gibt (Details: Reiter Meldungen)
        self.l_error = ttk.Label(self, textvariable=self.v_error, style="Error.TLabel",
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
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.app.map.redraw())

    def compute_from_settings(self):
        """Knopf im Reiter Einstellungen: zur Route wechseln und berechnen."""
        self.app.nb.select(self)
        self.compute()

    def _update_states(self):
        kind = self.v_kind.get()
        for w, kinds in self._kind_rows:
            if kind in kinds:
                w.grid()
            else:
                w.grid_remove()
        if kind != "exo" and self.v_start_mode.get() == "coords":
            self.v_start_mode.set("auto")  # Plotter und Carrier brauchen einen Systemnamen
        # Bedarf berechnen: Markt egal, der Tank bleibt zum Vergleich mit dem Bedarf
        self.e_carrier_market.configure(state="disabled" if self.v_carrier_calc.get()
                                        else "normal")
        online = self.v_source.get() == "spansh"
        for w in (self.s_max_bodies, self.e_spansh_url, self.c_pre_odyssey):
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
        self.app.map.redraw()

    # --- Berechnen ---
    def collect_params(self):
        """Eingaben pruefen. Rueckgabe: dict fuer _compute_job."""
        online = self.v_source.get() == "spansh"
        if not online and not self.csv_path:
            raise core.ExobioError("Kein Spansh-Export gewaehlt.")
        p = {"csv": None if online else self.csv_path, "online": online,
             "spansh_url": self.v_spansh_url.get().strip(), "max_bodies": None,
             "pre_odyssey": online and self.v_pre_odyssey.get(),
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
                                                max_bodies=p["max_bodies"], log=log,
                                                pre_odyssey=p["pre_odyssey"])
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
        """Berechnet die Route der gewaehlten Routenart (Exo oder Galaxy Plotter)."""
        if self.busy:
            return
        self.clear_log()
        kind = self.v_kind.get()
        collect, job = {"plotter": (self.collect_plot_params, self._plot_job),
                        "carrier": (self.collect_carrier_params, self._carrier_job)}.get(
            kind, (self.collect_params, self._compute_job))
        try:
            params = collect()
        except core.ExobioError as e:
            self.log(f"FEHLER: {e}", err=True)
            return
        self.app.save()
        self._set_busy(True)
        BackgroundTask(self, lambda log: job(params, log),
                       self._on_computed, self._on_compute_error, self.log)

    # --- Galaxy Plotter ---
    def collect_plot_params(self):
        dest = self.v_plot_target.get().strip()
        if not dest:
            raise core.ExobioError("Galaxy Plotter: bitte ein Ziel eingeben (System oder "
                                   "Koordinaten X / Y / Z).")
        start = None
        if self.v_start_mode.get() == "name":
            start = self.v_start_name.get().strip()
            if not start:
                raise core.ExobioError("Startsystem: bitte einen Namen eingeben.")
        return {"start": start, "destination": dest,
                "options": {"use_supercharge": self.v_plot_neutron.get(),
                            "refuel_every_scoopable": self.v_plot_refuel.get(),
                            "use_injections": self.v_plot_inject.get(),
                            "use_injections_when_required": self.v_plot_inject_req.get(),
                            "exclude_secondary": self.v_plot_secondary.get(),
                            "is_supercharged": (self.v_plot_neutron.get()
                                                and self.v_plot_charged.get()),
                            "algorithm": self._plot_algorithm()}}

    def _plot_algorithm(self):
        """Gewaehlter Algorithmus als Spansh-Wert (Anzeige = Name wie auf der Website)."""
        label = self.v_plot_algo.get()
        for key, name in core.GALAXY_ALGORITHMS.items():
            if name == label:
                return key
        return core.GALAXY_OPTIONS["algorithm"]

    @staticmethod
    def _plot_job(p, log):
        """Laeuft im Hintergrund-Thread: keine tkinter-Aufrufe!"""
        start, pos = p["start"], None
        if start is None:
            pos = core.find_current_position()
            if pos is None:
                raise core.ExobioError("Position nicht aus Journal lesbar. Alternative: "
                                       "Start als System angeben.")
            start = pos["name"]
        ship = core.ship_from_loadout(core.latest_loadout())
        log(f"Schiff aus dem Journal: {ship['ship']}, Sprungweite "
            f"{core.max_jump_range(ship):.1f} ly")
        # kennt Spansh Start/Ziel nicht (neu entdeckt): ab/bis zum naechsten bekannten System
        dest_coords = core.parse_coords(p["destination"])
        route = core.plot_galaxy_route(start, None if dest_coords else p["destination"], ship,
                                       p["options"], log=log, source_coords=pos,
                                       dest_coords=dest_coords)
        out = core.save_route(str(APP_DIR / core.PLOTTER_FILE), route, log)
        log(f"Route geschrieben nach: {os.path.basename(out)}")
        try:
            core.write_route_coords(core.coords_path_for(out), route)
        except OSError as e:
            log(f"Koordinatendatei nicht geschrieben ({e.strerror}).", err=True)
        return {"route": route, "out": out, "kind": "plotter",
                "stats": {"length": core.total_length(route)}}

    def refresh_ship(self, loadout=None):
        """Schiffsanzeige aus dem letzten Loadout (oder einem Live-Event) aktualisieren."""
        try:
            ship = core.ship_from_loadout(loadout or core.latest_loadout())
        except core.ExobioError as e:
            self.v_ship.set(str(e))
            return
        self.v_ship.set(f"{ship['ship']}, Sprungweite {core.max_jump_range(ship):.1f} ly")

    def refresh_charged(self):
        """Haken "Schon aufgeladen" aus dem neuesten Journal (live: on_events)."""
        BackgroundTask(self, lambda log: core.is_supercharged(), self.v_plot_charged.set,
                       lambda msg: None)

    def on_events(self, events):
        """Live-Events: Aufgeladen-Zustand nachfuehren, Carrier-Stand neu lesen."""
        charged = self.v_plot_charged.get()
        for ev in events:
            charged = core.supercharged_after(ev, charged)
        if charged != self.v_plot_charged.get():
            self.v_plot_charged.set(charged)
        if any(ev.get("event") in core.CARRIER_EVENTS for ev in events):
            self.refresh_carrier()

    # --- Carrier-Route ---
    def _carrier_kind(self):
        label = self.v_carrier_kind.get()
        for key, t in core.CARRIER_TYPES.items():
            if t["label"] == label:
                return key
        return "fleet"

    def refresh_carrier(self, fill=False):
        """Standort und Werte des Carriers aus dem Journal. Die Eingabefelder werden nur bei
        fill (Knopf "Neu lesen", Art gewechselt) oder neueren Werten im Journal ueberschrieben."""
        kind = self._carrier_kind()
        BackgroundTask(self, lambda log: core.carrier_from_journal(kind),
                       lambda info: self._on_carrier(info, fill),
                       lambda msg: self.v_carrier_pos.set("nicht lesbar"))

    def _on_carrier(self, info, fill):
        pos = info["system"] or "nicht im Journal"
        if info["pending"]:
            pos += f" (Sprung nach {info['pending']} angemeldet)"
        self.v_carrier_pos.set(pos)
        if info["stats_time"] is None:
            self.v_carrier_info.set("Keine Carrier-Werte im Journal: im Spiel einmal die "
                                    "Carrier-Verwaltung oeffnen oder die Werte eintragen.")
            return
        when = f"{core.local_time(info['stats_time']):%d.%m.%Y %H:%M}"
        self.v_carrier_info.set(f"Werte aus dem Journal vom {when} (Carrier-Verwaltung). "
                                f"Nach Spruengen ist weniger Tritium im Tank.")
        if fill or info["stats_time"] != self.carrier_stats_time:
            self.carrier_stats_time = info["stats_time"]
            if info["fuel"] is not None:
                self.v_carrier_fuel.set(str(info["fuel"]))
            if info["used"] is not None:
                self.v_carrier_used.set(str(info["used"]))

    def collect_carrier_params(self):
        dests = [d.strip() for d in self.v_carrier_target.get().split(";") if d.strip()]
        if not dests:
            raise core.ExobioError("Carrier-Route: bitte ein Ziel eingeben (mehrere mit ; "
                                   "trennen).")
        start = None
        if self.v_start_mode.get() == "name":
            start = self.v_start_name.get().strip()
            if not start:
                raise core.ExobioError("Startsystem: bitte einen Namen eingeben.")
        carrier = {"kind": self._carrier_kind(), "fuel": None, "market": 0,
                   "used": parse_int(self.v_carrier_used.get(), "Belegter Platz", 0)}
        if self.v_carrier_calc.get():
            have = self.v_carrier_fuel.get().strip()
            carrier["have"] = int(have) if have.isdigit() else None  # nur zum Vergleich
        else:
            carrier["fuel"] = parse_int(self.v_carrier_fuel.get(), "Tritium im Tank", 0)
            market = self.v_carrier_market.get().strip()
            carrier["market"] = parse_int(market, "Tritium im Markt", 0) if market else 0
        return {"start": start, "destinations": dests, "carrier": carrier}

    @staticmethod
    def _carrier_job(p, log):
        """Laeuft im Hintergrund-Thread: keine tkinter-Aufrufe!"""
        start = p["start"]
        if start is None:
            info = core.carrier_from_journal(p["carrier"]["kind"])
            if not info["system"]:
                raise core.ExobioError("Standort des Carriers nicht im Journal (Elite einmal "
                                       "starten). Alternative: Start als System angeben.")
            start = info["system"]
            log(f"Standort des Carriers (aus Journal): {start}")
            if info["pending"]:
                log(f"HINWEIS: Sprung nach {info['pending']} ist angemeldet; die Route beginnt "
                    f"am jetzigen Standort.", err=True)
        route = core.spansh_carrier_route(start, p["destinations"], p["carrier"], log=log)
        out = core.save_route(str(APP_DIR / core.CARRIER_FILE), route, log)
        log(f"Route geschrieben nach: {os.path.basename(out)}")
        try:
            core.write_route_coords(core.coords_path_for(out), route)
        except OSError as e:
            log(f"Koordinatendatei nicht geschrieben ({e.strerror}).", err=True)
        car = p["carrier"]
        tank = car["fuel"] if car["fuel"] is not None else car.get("have")
        market = car["market"] if car["fuel"] is not None else None
        fuel = core.carrier_fuel_summary(sum(n.get("tritium", 0) for n in route), tank, market)
        return {"route": route, "out": out, "kind": "carrier",
                "stats": {"length": core.total_length(route),
                          "fuel": fuel.replace("Tritium fuer die Route: ", "Tritium ")}}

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
            self.app.map.set_route([], None)
            self.v_summary.set("Keine Route berechnet (siehe Reiter Meldungen), "
                               "Ausgabedatei unveraendert.")
            return
        st = result["stats"]
        self.route_file = result["out"]
        self.show_rows(core.route_rows(route))
        self.progress_name = None
        self.app.map.set_route(self.rows, core.coords_path_for(result["out"]))
        self._after_rows()
        if result.get("kind") in ("plotter", "carrier"):
            what = "Galaxy Plotter" if result["kind"] == "plotter" else "Carrier"
            fuel = f"\n{st['fuel']}" if "fuel" in st else ""
            self.v_summary.set(f"{what}: {len(route) - 1} Spruenge, {st['length']:.0f} ly "
                               f"-> {os.path.basename(result['out'])}{fuel}")
        else:
            self.v_summary.set(f"{len(route) - 1} Ziele, {st['length']:.0f} ly gesamt "
                               f"-> {os.path.basename(result['out'])}")
        self.app.status("Route berechnet.")  # alten FEHLER in der Statusleiste ersetzen

    def _on_compute_error(self, msg):
        self._set_busy(False)
        self.log(f"FEHLER: {msg}", err=True)

    # --- Tabelle ---
    def show_rows(self, rows):
        self.rows = rows
        plot = os.path.basename(self.route_file or "") in (core.PLOTTER_FILE,
                                                            core.CARRIER_FILE)
        self.tree.heading("names", text="Hinweis" if plot else "Body-Namen")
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
        """Beim Start: zuletzt angezeigte Route (auch Galaxy Plotter), sonst die Ausgabedatei."""
        if self.route_file and os.path.isfile(self.route_file):
            self.load_route(self.route_file, quiet=True)
            return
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
        self.route_file = path
        self.show_rows(rows)
        self.app.map.set_route(rows, core.coords_path_for(path))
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
            "spansh_url": self.v_spansh_url.get(), "pre_odyssey": self.v_pre_odyssey.get(),
            "start_mode": self.v_start_mode.get(), "start_name": self.v_start_name.get(),
            "start_xyz": [v.get() for v in self.v_start_xyz],
            "min_bodies": self.v_min_bodies.get(), "mode": self.v_mode.get(),
            "target": self.v_target.get(), "target_xyz": [v.get() for v in self.v_target_xyz],
            "korridor": self.v_korridor.get(), "exclude": self.v_exclude.get(),
            "exclude_days": self.v_exclude_days.get(), "out": self.v_out.get(),
            "selected": self._selected_name(), "progress": self.progress_name,
            "autocopy": self.v_autocopy.get(),
            "kind": self.v_kind.get(), "plot_target": self.v_plot_target.get(),
            "plot_neutron": self.v_plot_neutron.get(), "plot_refuel": self.v_plot_refuel.get(),
            "plot_inject": self.v_plot_inject.get(),
            "plot_secondary": self.v_plot_secondary.get(),
            "plot_inject_required": self.v_plot_inject_req.get(),
            "plot_algorithm": self._plot_algorithm(),
            "carrier_target": self.v_carrier_target.get(), "carrier_kind": self._carrier_kind(),
            "carrier_fuel": self.v_carrier_fuel.get(),
            "carrier_market": self.v_carrier_market.get(),
            "carrier_used": self.v_carrier_used.get(), "carrier_calc": self.v_carrier_calc.get(),
            "carrier_stats_time": self.carrier_stats_time,
            "route_file": self.route_file,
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
        self.set_colors(LIGHT_TEXT)

    def set_colors(self, c):
        self.text.configure(background=c["bg"], foreground=c["fg"], insertbackground=c["fg"],
                            selectbackground=c["sel"], selectforeground=c["selfg"])
        self.text.tag_configure("err", foreground=c["error"])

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
# Reiter: Karte (Draufsicht der Route)
# ----------------------------

class RouteMap(ttk.Frame):
    """Draufsicht X/Z (Norden = Richtung Sagittarius A*). Koordinaten aus <Route>_coords.json.
    Mausrad zoomt, Ziehen verschiebt, Klick markiert die Zeile in der Tabelle."""

    PICK_PX = 9

    def __init__(self, parent, app):
        super().__init__(parent, padding=4)
        self.app = app
        self.pts = []          # (Zeilenindex, x, z) - nur Zeilen mit Koordinaten
        self.target = None     # (x, z) des Korridor-Ziels
        self.empty_text = "Keine Route geladen."
        self.s, self.ox, self.oy = 1.0, 0.0, 0.0  # Bildschirm = (x*s + ox, -z*s + oy)
        self.user_view = False  # nach Zoom/Verschieben nicht mehr automatisch einpassen
        self._drag = None
        self._hover = None
        self._fit_size = None   # Canvas-Groesse beim letzten Einpassen

        self.v_info = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.v_info, anchor="w").pack(fill="x")
        c = self.canvas = tk.Canvas(self, bg=MAP_COLORS["bg"], highlightthickness=1,
                                    highlightbackground=MAP_COLORS["frame"])
        c.pack(fill="both", expand=True, pady=(4, 0))
        ttk.Label(self, text="Mausrad: Zoom | Ziehen: verschieben | Klick: Zeile markieren | "
                  "Doppelklick: alles zeigen", style="Hint.TLabel",
                  wraplength=460, justify="left").pack(anchor="w", pady=(4, 0))
        c.bind("<Configure>", lambda e: self.redraw())
        c.bind("<MouseWheel>", self._wheel)
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._motion)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Double-1>", lambda e: self.fit())
        c.bind("<Motion>", self._hover_at)
        c.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<Map>", lambda e: self.redraw())  # Reiter wird sichtbar

    def set_colors(self):
        """Nach Theme-Wechsel: Canvas-Farben aus MAP_COLORS uebernehmen und neu zeichnen."""
        self.canvas.configure(bg=MAP_COLORS["bg"], highlightbackground=MAP_COLORS["frame"])
        self.redraw()

    # --- Daten ---
    def set_route(self, rows, coords_path):
        """Neue Route: Koordinaten zu den Tabellenzeilen suchen und alles einpassen."""
        self.pts, self.target = [], None
        if not rows:
            self.empty_text = "Keine Route geladen."
            self.v_info.set("")
        else:
            data = None
            try:
                data = core.load_route_coords(coords_path) if coords_path else None
            except core.ExobioError as e:
                self.empty_text = f"FEHLER: {e}"
            else:
                self.empty_text = ("Keine Koordinaten zu dieser Route: Route neu berechnen, "
                                   "dann erscheint die Karte.")
            xyz = core.match_route_coords(rows, data)
            self.pts = [(i, p[0], p[2]) for i, p in enumerate(xyz) if p is not None]
            if data and isinstance(data.get("target"), dict):
                try:
                    self.target = (float(data["target"]["x"]), float(data["target"]["z"]))
                except (KeyError, TypeError, ValueError):
                    self.target = None
            missing = len(rows) - len(self.pts)
            self.v_info.set(f"{len(rows)} Systeme" + (f", {missing} ohne Koordinaten"
                                                      if missing and self.pts else ""))
        self.user_view = False
        self._hover = None
        self._fit_size = None
        self.fit()

    # --- Ansicht ---
    def fit(self):
        """Route einpassen. Ein fernes Korridor-Ziel zaehlt nicht mit (sonst wird die Route
        zum Klumpen); die gestrichelte Linie zeigt die Richtung."""
        self.user_view = False
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        pts = [(x, z) for _, x, z in self.pts]
        if pts and w > 20 and h > 20:
            xs, zs = [p[0] for p in pts], [p[1] for p in pts]
            m = 24
            dx, dz = max(max(xs) - min(xs), 1.0), max(max(zs) - min(zs), 1.0)
            self.s = min((w - 2 * m) / dx, (h - 2 * m) / dz)
            cx, cz = (max(xs) + min(xs)) / 2, (max(zs) + min(zs)) / 2
            self.ox, self.oy = w / 2 - cx * self.s, h / 2 + cz * self.s
            self._fit_size = (w, h)
        self.redraw()

    def _xy(self, x, z):
        return x * self.s + self.ox, -z * self.s + self.oy

    def _wheel(self, event):
        if not self.pts:
            return
        f = 1.25 if event.delta > 0 else 0.8
        self.s *= f
        self.ox = event.x - (event.x - self.ox) * f
        self.oy = event.y - (event.y - self.oy) * f
        self.user_view = True
        self.redraw()

    def _press(self, event):
        self._drag = (event.x, event.y, False)

    def _motion(self, event):
        if not self._drag:
            return
        x0, y0, moved = self._drag
        if not moved and abs(event.x - x0) + abs(event.y - y0) < 4:
            return
        self.ox += event.x - x0
        self.oy += event.y - y0
        self._drag = (event.x, event.y, True)
        self.user_view = True
        self.redraw()

    def _release(self, event):
        drag, self._drag = self._drag, None
        if drag and not drag[2]:  # Klick ohne Ziehen
            idx = self._nearest(event.x, event.y)
            if idx is not None:
                route = self.app.route
                route._select(idx)
                self.app.status(f"Markiert: {route.rows[idx]['name']} "
                                f"(Doppelklick in der Tabelle kopiert)")

    def _nearest(self, mx, my):
        best, best_d = None, self.PICK_PX ** 2
        for i, x, z in self.pts:
            sx, sy = self._xy(x, z)
            d = (sx - mx) ** 2 + (sy - my) ** 2
            if d <= best_d:
                best, best_d = i, d
        return best

    def _hover_at(self, event):
        if not self._drag:
            self._set_hover(self._nearest(event.x, event.y))

    def _set_hover(self, idx):
        if idx != self._hover:
            self._hover = idx
            self._draw_hover()

    # --- Zeichnen ---
    def redraw(self):
        c = self.canvas
        if not self.winfo_ismapped():
            return  # unsichtbarer Reiter: beim Anzeigen (<Map>) wird gezeichnet
        w, h = c.winfo_width(), c.winfo_height()
        if (not self.user_view and self.pts and w > 20 and h > 20
                and (w, h) != self._fit_size):
            self.fit()  # neue Route oder andere Fenstergroesse: neu einpassen
            return
        c.delete("all")
        if not self.pts:
            c.create_text(w / 2, h / 2, text=self.empty_text, fill=MAP_COLORS["text"],
                          width=max(w - 40, 100), justify="center")
            return
        route = self.app.route
        p = route._row_of(route.progress_name)
        sel = route._selected_index()
        col = MAP_COLORS
        screen = {i: self._xy(x, z) for i, x, z in self.pts}

        if self.target and 0 in screen:
            tx, ty = self._xy(*self.target)
            c.create_line(*screen[0], tx, ty, fill=col["target"], dash=(5, 4))
            c.create_line(tx - 6, ty - 6, tx + 6, ty + 6, fill=col["target"], width=2)
            c.create_line(tx - 6, ty + 6, tx + 6, ty - 6, fill=col["target"], width=2)
            c.create_text(tx + 9, ty, text="Ziel", anchor="w", fill=col["target"])

        order = [screen[i] for i, _, _ in self.pts]
        if len(order) >= 2:
            if p is not None and p > 0:
                done = [screen[i] for i, _, _ in self.pts if i <= p]
                rest = [screen[i] for i, _, _ in self.pts if i >= p]
                if len(done) >= 2:
                    c.create_line(*[v for xy in done for v in xy], fill=col["line_done"])
                if len(rest) >= 2:
                    c.create_line(*[v for xy in rest for v in xy], fill=col["line"])
            else:
                c.create_line(*[v for xy in order for v in xy], fill=col["line"])

        for i, _, _ in self.pts:
            sx, sy = screen[i]
            if i == 0:
                color, r = col["start"], 5
            elif p is not None and i < p:
                color, r = col["done"], 3
            elif p is not None and i == p:
                color, r = col["here"], 6
            elif p is not None and i == p + 1:
                color, r = col["next"], 5
            else:
                color, r = col["point"], 3
            c.create_oval(sx - r, sy - r, sx + r, sy + r, fill=color, outline=color)
        if sel is not None and sel in screen:
            sx, sy = screen[sel]
            c.create_oval(sx - 9, sy - 9, sx + 9, sy + 9, outline=col["sel"], width=2)

        # Massstab unten links
        ly = core.nice_length(110 / self.s)
        if ly:
            px = ly * self.s
            c.create_line(12, h - 14, 12 + px, h - 14, fill=col["text"], width=2)
            c.create_text(12 + px + 6, h - 14, text=f"{ly:g} ly", anchor="w", fill=col["text"])
        self._draw_hover()

    def _draw_hover(self):
        c = self.canvas
        c.delete("hover")
        idx = self._hover
        route = self.app.route
        if idx is None or idx >= len(route.rows):
            return
        pos = next(((x, z) for i, x, z in self.pts if i == idx), None)
        if pos is None:
            return
        sx, sy = self._xy(*pos)
        r = route.rows[idx]
        text = f"{idx}: {r['name']}" + (f" ({r['bodies']} Bodies)" if r["bodies"] else "")
        w = c.winfo_width()
        anchor = "e" if sx > w * 0.6 else "w"
        dx = -12 if anchor == "e" else 12
        t = c.create_text(sx + dx, sy - 12, text=text, anchor=anchor, fill=MAP_COLORS["text"],
                          tags="hover")
        x0, y0, x1, y1 = c.bbox(t)
        bg = c.create_rectangle(x0 - 3, y0 - 1, x1 + 3, y1 + 1, fill=MAP_COLORS["tip"],
                                outline=MAP_COLORS["frame"], tags="hover")
        c.tag_lower(bg, t)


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
    TABS = ("route", "karte", "einstellungen", "proben", "statistik", "koordinaten",
            "meldungen")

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
        self.v_dark = tk.BooleanVar(value=self.settings.get("dark", False))
        self.v_passthrough = tk.BooleanVar(value=self.settings.get("passthrough", True))
        self.v_update_check = tk.BooleanVar(value=self.settings.get("update_check", True))
        self.v_update_info = tk.StringVar(value="")
        self.updating = False
        self._fg = _ForegroundCheck()
        self._through = False  # Fenster gerade klick-durchlaessig?
        self.style = ttk.Style(self)
        self.base_theme = self.style.theme_use()  # Windows-Standard fuer "hell"
        self.watcher = None
        bar = ttk.Frame(self)
        bar.pack(fill="x", side="bottom", padx=6, pady=6)
        # Haken zuerst packen: bei schmalem Fenster schrumpft der Statustext, nicht die Haken
        ttk.Checkbutton(bar, text="Live", variable=self.v_live,
                        command=self._on_live_toggle).pack(side="right", padx=(8, 0))
        ttk.Checkbutton(bar, text="Vordergrund", variable=self.v_topmost,
                        command=self._apply_topmost).pack(side="right", padx=(8, 0))
        ttk.Checkbutton(bar, text="Dunkel", variable=self.v_dark,
                        command=lambda: apply_theme(self, self.v_dark.get())).pack(
            side="right", padx=(8, 0))
        ttk.Label(bar, textvariable=self.v_status, relief="sunken", anchor="w",
                  padding=(6, 2)).pack(fill="x", side="left", expand=True)
        self._apply_topmost()

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        self.messages = MessagesPanel(self.nb, self)  # zuerst: RoutePanel meldet hierhin
        self.map = RouteMap(self.nb, self)  # vor RoutePanel: das zeichnet beim Laden hinein
        self.route = RoutePanel(self.nb, self)
        self.onhand = OnhandPanel(self.nb, self)
        self.stats = StatsPanel(self.nb, self)
        self.nav = NavPanel(self.nb, self)
        self.nb.add(self.route, text="Route")
        self.nb.add(self.map, text="Karte")
        self.nb.add(self.route.settings_page, text="Einstellungen")
        self.nb.add(self.onhand, text="Proben an Bord")
        self.nb.add(self.stats, text="Statistik")
        self.nb.add(self.nav, text="Koordinaten")
        self.nb.add(self.messages, text="Meldungen")
        tab = self.settings.get("tab", "route")
        if tab in self.TABS:
            self.nb.select(self.TABS.index(tab))
        apply_theme(self, self.v_dark.get())

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        # Journals im Hintergrund lesen, sobald das Fenster steht
        self.after(200, self.onhand.reload)
        self.after(300, self.stats.reload)
        self.after(LIVE_INTERVAL_MS, self._live_tick)
        self.after(PASSTHROUGH_MS, self._passthrough_tick)
        if self.v_update_check.get():
            self.after(1500, self.check_update)

    def status(self, text):
        self.v_status.set(f"{datetime.now():%H:%M:%S}  {text}")

    def comboboxes(self):
        """Alle Comboboxen (deren Auswahlliste ist ein tk-Widget und braucht eigene Farben)."""
        return [self.route.c_target, self.route.c_plot_target, self.route.c_plot_algo,
                self.route.c_carrier_target, self.route.c_carrier_kind]

    # --- Live-Modus ---
    def set_watcher(self, watcher, current_system):
        """Proben-Reiter hat alle Journals gelesen; ab hier liest der Watcher nur Neues."""
        self.watcher = watcher
        if current_system:
            self.route.on_position(current_system)

    def _apply_topmost(self):
        """Fenster ueber dem Spiel halten (Elite im rahmenlosen Fenstermodus)."""
        self.attributes("-topmost", self.v_topmost.get())

    def _passthrough_tick(self):
        """Solange Elite vorne ist, gehen Mausklicks durch das Fenster (die unsichtbare Maus
        rutscht beim Fliegen sonst ins Fenster). Sichtbar und im Vordergrund bleibt es."""
        try:
            want = bool(self.v_passthrough.get() and self.v_topmost.get() and self._fg.elite())
            if want != self._through and set_click_through(self, want):
                self._through = want
        finally:
            self.after(PASSTHROUGH_MS, self._passthrough_tick)

    # --- Update ---
    def check_update(self, manual=False):
        """Auf GitHub nach einer neueren Version suchen (im Hintergrund). Beim Start wird fuer
        dieselbe Version nur einmal gefragt; ueber den Knopf immer."""
        if self.updating:
            return
        self.updating = True
        self.b_update.configure(state="disabled")
        self.v_update_info.set("Suche nach Updates ...")
        BackgroundTask(self, lambda log: core.check_update(APP_DIR),
                       lambda info: self._on_update_info(info, manual),
                       lambda msg: self._on_update_error(msg, manual))

    def _update_done(self):
        self.updating = False
        self.b_update.configure(state="normal")

    def _on_update_error(self, msg, manual):
        self._update_done()
        self.v_update_info.set(f"FEHLER: {msg}")
        if manual:
            self.status(f"FEHLER: {msg}")

    def _on_update_info(self, info, manual):
        self._update_done()
        if info["status"] == "dev":
            self.v_update_info.set("Git-Arbeitskopie: aktualisieren mit git pull.")
            return
        when = core.de_date(info["date"][:10])
        if info["status"] == "current":
            self.v_update_info.set(f"Aktuell (neueste Version vom {when}).")
            if manual:
                self.status("Keine neue Version.")
            return
        n = len(info["files"])
        self.v_update_info.set(f"Neue Version vom {when}: {info['message']} ({n} Datei(en)).")
        self.status("Neue Version verfuegbar (Einstellungen -> Programm).")
        if not manual and self.settings.get("update_skip") == info["sha"]:
            return  # diese Version wurde schon einmal abgelehnt
        ok = messagebox.askyesno(
            "Neue Version", f"Neue Version vom {when}:\n\n{info['message']}\n\n"
            f"Jetzt aktualisieren? Das Fenster startet danach neu. Deine Einstellungen und "
            f"Routen bleiben erhalten.", parent=self)
        if not ok:
            self.settings["update_skip"] = info["sha"]
            return
        self.updating = True
        self.b_update.configure(state="disabled")
        self.v_update_info.set("Update wird geladen ...")
        BackgroundTask(self, lambda log: core.apply_update(APP_DIR, info, log=log),
                       lambda files: self._restart(), lambda msg: self._on_update_error(msg, True),
                       self.messages.log)

    def _restart(self):
        """Nach dem Update: Einstellungen sichern und das Fenster neu starten."""
        self.save()
        try:
            subprocess.Popen([sys.executable, str(APP_DIR / "gui.py")], cwd=str(APP_DIR))
        except OSError as e:
            self._update_done()
            self.v_update_info.set(f"Update eingespielt. Bitte gui.bat neu starten "
                                   f"({e.strerror}).")
            return
        self.destroy()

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
        self.route.on_events(events)
        loadouts = [ev for ev in events if ev.get("event") == "Loadout"]
        if loadouts:
            self.route.refresh_ship(loadouts[-1])  # Schiff gewechselt oder umgebaut
        jumps =[ev["StarSystem"] for ev in events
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
        self.settings["dark"] = self.v_dark.get()
        self.settings["passthrough"] = self.v_passthrough.get()
        self.settings["update_check"] = self.v_update_check.get()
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
