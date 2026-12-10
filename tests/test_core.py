"""Tests fuer exobio_core. Start: python -m unittest discover tests

Alle Daten sind erfunden und entstehen in temporaeren Ordnern
(keine echten Journals, Commander- oder Systemnamen)."""

import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import exobio_core as core  # noqa: E402


def write_csv(path, rows, header=("System Name", "Name", "X", "Y", "Z")):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def ev(ts, event, **fields):
    return {"timestamp": ts, "event": event, **fields}


def write_journal(folder, name, events, mtime=None):
    path = Path(folder) / name
    with open(path, "w", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")
    if mtime is not None:
        ts = mtime.timestamp()
        os.utime(path, (ts, ts))
    return path


class Log:
    """Sammelt log-Meldungen statt sie auszugeben."""

    def __init__(self):
        self.out, self.err = [], []

    def __call__(self, msg, err=False):
        (self.err if err else self.out).append(msg)


class PlanRouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.csv = self.dir / "export.csv"
        # Testsystem A: 2 Bodies, B: 1 Body, C: 3 Bodies, D: 2 Bodies
        write_csv(self.csv, [
            ["Testsystem A", "Testsystem A 1", 10, 0, 0],
            ["Testsystem A", "Testsystem A 2", 10, 0, 0],
            ["Testsystem B", "Testsystem B 1", 20, 0, 0],
            ["Testsystem C", "Testsystem C 1", 30, 0, 5],
            ["Testsystem C", "Testsystem C 2", 30, 0, 5],
            ["Testsystem C", "Testsystem C 3 a", 30, 0, 5],
            ["Testsystem D", "Testsystem D 1", 5, 0, 40],
            ["Testsystem D", "Testsystem D 2", 5, 0, 40],
        ])

    def tearDown(self):
        self.tmp.cleanup()

    def plan(self, path=None, **kw):
        kw.setdefault("start_coords", (0, 0, 0))
        kw.setdefault("locate", lambda _n: None)  # kein Netz
        log = Log()
        return core.plan_route(path or self.csv, log=log, **kw), log

    def names(self, route):
        return [n["name"] for n in route]

    def test_min_bodies_filter_und_start_fix(self):
        res, _ = self.plan(min_bodies=2)
        route = res["route"]
        self.assertEqual(route[0]["name"], "Startkoordinaten")
        self.assertEqual(sorted(self.names(route[1:])),
                         ["Testsystem A", "Testsystem C", "Testsystem D"])
        self.assertEqual(res["stats"]["systems_csv"], 4)
        self.assertEqual(res["stats"]["systems_filtered"], 3)

    def test_min_bodies_1_nimmt_alle(self):
        res, _ = self.plan(min_bodies=1)
        self.assertEqual(len(res["route"]), 5)

    def test_two_opt_nicht_laenger_als_nearest_neighbor(self):
        res, _ = self.plan(min_bodies=1)
        st = res["stats"]
        self.assertLessEqual(st["length"], st["initial_length"] + 1e-9)
        self.assertAlmostEqual(st["length"], core.total_length(res["route"]))

    def test_body_namen_gekuerzt(self):
        res, _ = self.plan(min_bodies=3)
        c = res["route"][1]
        self.assertEqual(c["name"], "Testsystem C")
        self.assertEqual(c["bodies"], 3)
        self.assertEqual(c["body_names"], ["1", "2", "3 a"])

    def test_start_per_name_aus_csv(self):
        res, _ = self.plan(min_bodies=1, start="testsystem b", start_coords=None)
        route = res["route"]
        self.assertEqual(route[0]["name"], "Testsystem B")
        self.assertEqual(self.names(route).count("Testsystem B"), 1)

    def test_auto_start(self):
        auto = {"name": "Testsystem Start", "bodies": 0, "x": 0, "y": 0, "z": 100}
        res, _ = self.plan(start="Testsystem Start", start_coords=None, auto_start=auto)
        self.assertIs(res["route"][0], auto)

    def test_korridor(self):
        write_csv(self.csv, [
            ["Testsystem Weit", "Testsystem Weit 1", 0, 0, 900],
            ["Testsystem Nah", "Testsystem Nah 1", 10, 0, 100],
            ["Testsystem Hinten", "Testsystem Hinten 1", 0, 0, -100],
            ["Testsystem Dahinter", "Testsystem Dahinter 1", 0, 0, 1200],
            ["Testsystem Seitlich", "Testsystem Seitlich 1", 400, 0, 500],
        ])
        target = {"x": 0, "y": 0, "z": 1000}
        res, _ = self.plan(min_bodies=1, target=target, korridor=300)
        self.assertEqual(self.names(res["route"]),
                         ["Startkoordinaten", "Testsystem Nah", "Testsystem Weit"])
        self.assertEqual(res["stats"]["kept"], 2)
        self.assertEqual(res["stats"]["dropped"], 3)

        res, _ = self.plan(min_bodies=1, target=target)  # ohne seitliche Grenze
        self.assertIn("Testsystem Seitlich", self.names(res["route"]))
        self.assertNotIn("Testsystem Hinten", self.names(res["route"]))

    def test_doppelt_kodiertes_csv(self):
        double = self.dir / "double.csv"
        lines = self.csv.read_text(encoding="utf-8").splitlines()
        with open(double, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for ln in lines:
                w.writerow([ln])
        res_d, log = self.plan(double, min_bodies=1)
        res_n, _ = self.plan(min_bodies=1)
        self.assertTrue(any("Doppelt kodiertes CSV" in m for m in log.err))
        self.assertEqual(self.names(res_d["route"]), self.names(res_n["route"]))

    def test_ohne_system_spalte(self):
        bad = self.dir / "bad.csv"
        write_csv(bad, [[1, 2]], header=("Foo", "Bar"))
        with self.assertRaises(core.ExobioError):
            self.plan(bad)

    def test_nichts_uebrig(self):
        res, log = self.plan(min_bodies=99)
        self.assertIsNone(res["route"])
        self.assertTrue(any("Nichts uebrig" in m for m in log.out))

    def test_csv_ohne_koordinaten(self):
        nocoord = self.dir / "nocoord.csv"
        write_csv(nocoord, [["Testsystem A", "Testsystem A 1"]], header=("System Name", "Name"))
        with self.assertRaises(core.ExobioError) as cm:
            self.plan(nocoord, min_bodies=1)
        self.assertIn("X, Y, Z", str(cm.exception))
        self.assertIn("nocoord.csv", str(cm.exception))

    def test_startname_ueber_spansh(self):
        seen = []
        res, _ = self.plan(start="Testsystem Weit", start_coords=None,
                           locate=lambda n: seen.append(n) or {"x": 1, "y": 0, "z": 0})
        self.assertEqual(seen, ["Testsystem Weit"])
        self.assertEqual(self.names(res["route"])[0], "Testsystem Weit")
        with self.assertRaises(core.ExobioError) as cm:
            self.plan(start="Testsystem Nirgends", start_coords=None)
        self.assertIn("Spansh nicht bekannt", str(cm.exception))

    def test_spansh_system_coords(self):
        answer = {"results": [{"name": "Testsystem Ab", "x": 9, "y": 9, "z": 9},
                              {"name": "Testsystem A", "x": 1, "y": 2, "z": 3}]}
        calls = []

        def call(method, path, body=None, form=None):
            calls.append(path)
            return answer
        self.assertEqual(core.spansh_system_coords(" testsystem a ", call=call), (1.0, 2.0, 3.0))
        self.assertIn("q=testsystem+a", calls[0])
        self.assertIsNone(core.spansh_system_coords("Testsystem Z", call=call))

    def test_resolve_target(self):
        self.assertEqual(core.resolve_target("COLONIA"),
                         dict(zip("xyz", core.KNOWN_TARGETS["colonia"])))
        self.assertEqual(core.resolve_target(None, [1, 2, 3]), {"x": 1, "y": 2, "z": 3})
        self.assertIsNone(core.resolve_target())
        with self.assertRaises(core.ExobioError):
            core.resolve_target("Nirgendwo")

    def test_besuchte_ausschliessen(self):
        visited = {"testsystem a", "testsystem c"}
        res, log = self.plan(min_bodies=1, exclude_visited=visited)
        self.assertEqual(sorted(self.names(res["route"][1:])),
                         ["Testsystem B", "Testsystem D"])
        self.assertEqual(res["stats"]["excluded_visited"], 2)
        self.assertTrue(any("kuerzlich besucht" in m for m in log.out))

    def test_besuchtes_startsystem_bleibt_start(self):
        res, _ = self.plan(min_bodies=1, start="Testsystem B", start_coords=None,
                           exclude_visited={"testsystem b", "testsystem a"})
        self.assertEqual(self.names(res["route"])[0], "Testsystem B")
        self.assertNotIn("Testsystem A", self.names(res["route"]))
        self.assertEqual(res["stats"]["excluded_visited"], 1)

    def test_ohne_ausschluss_keine_meldung(self):
        res, log = self.plan(min_bodies=1)
        self.assertNotIn("excluded_visited", res["stats"])
        self.assertFalse(any("besucht" in m for m in log.out))

    def test_alles_besucht(self):
        res, _ = self.plan(min_bodies=1, exclude_visited={
            "testsystem a", "testsystem b", "testsystem c", "testsystem d"})
        self.assertIsNone(res["route"])

    def test_csv_fehlt(self):
        with self.assertRaises(core.ExobioError) as cm:
            self.plan(self.dir / "gibtsnicht.csv")
        # nur Dateiname, kein Pfad
        self.assertEqual(str(cm.exception), "CSV-Datei nicht gefunden: gibtsnicht.csv")

    def test_route_coords_round_trip(self):
        target = {"x": 0, "y": 0, "z": 1000}
        res, _ = self.plan(min_bodies=1)
        route_path = str(self.dir / "route.csv")
        path = core.coords_path_for(route_path)
        self.assertEqual(Path(path).name, "route_coords.json")
        core.write_route_coords(path, res["route"], target)
        data = core.load_route_coords(path)
        assert data is not None
        self.assertEqual(data["target"], target)
        self.assertEqual([s["name"] for s in data["systems"]], self.names(res["route"]))
        self.assertEqual(data["systems"][1]["x"], res["route"][1]["x"])

    def test_route_coords_fehlt_oder_kaputt(self):
        self.assertIsNone(core.load_route_coords(self.dir / "fehlt.json"))
        bad = self.dir / "bad.json"
        bad.write_text("{kaputt", encoding="utf-8")
        with self.assertRaises(core.ExobioError):
            core.load_route_coords(bad)
        bad.write_text("[1, 2]", encoding="utf-8")
        with self.assertRaises(core.ExobioError):
            core.load_route_coords(bad)

    def test_write_route_csv(self):
        res, _ = self.plan(min_bodies=1)
        out = self.dir / "route.csv"
        core.write_route(str(out), res["route"])
        with open(out, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["System Name"] for r in rows], self.names(res["route"]))
        self.assertEqual(rows[0]["Jump Distance (LY)"], "0")

    def test_read_route_round_trip(self):
        res, _ = self.plan(min_bodies=1)
        out = str(self.dir / "route.csv")
        core.write_route(out, res["route"])
        self.assertEqual(core.read_route(out), core.route_rows(res["route"]))
        txt = str(self.dir / "route.txt")
        core.write_route(txt, res["route"])
        self.assertEqual([r["name"] for r in core.read_route(txt)], self.names(res["route"]))

    def test_read_route_fehler(self):
        with self.assertRaises(core.ExobioError):
            core.read_route(str(self.dir / "fehlt.csv"))
        # Spansh-Export statt Route (hat ebenfalls 'System Name')
        with self.assertRaises(core.ExobioError) as cm:
            core.read_route(str(self.csv))
        self.assertIn("Spansh-Export", str(cm.exception))
        bad = self.dir / "noroute.csv"
        write_csv(bad, [[1, 2]], header=("Foo", "Bar"))
        with self.assertRaises(core.ExobioError):
            core.read_route(str(bad))


class VisitedSystemsTest(unittest.TestCase):
    NOW = datetime(2026, 1, 10, 12, 0, 0, tzinfo=timezone.utc)

    def test_zeitfenster(self):
        with tempfile.TemporaryDirectory() as d:
            write_journal(d, "Journal.2025-12-01T100000.01.log", [
                ev("2025-12-01T10:00:00Z", "FSDJump", StarSystem="Testsystem Alt"),
            ], mtime=datetime(2025, 12, 1, 11, 0, tzinfo=timezone.utc))
            write_journal(d, "Journal.2026-01-02T100000.01.log", [
                ev("2026-01-02T10:00:00Z", "Location", StarSystem="Testsystem Grenze"),
                ev("2026-01-08T10:00:00Z", "FSDJump", StarSystem="Testsystem Neu"),
                ev("2026-01-08T10:05:00Z", "CarrierJump", StarSystem="Testsystem Carrier"),
                ev("2026-01-08T10:06:00Z", "Scan", StarSystem="Testsystem Gescannt"),
            ], mtime=datetime(2026, 1, 8, 11, 0, tzinfo=timezone.utc))
            self.assertEqual(core.visited_systems(d, days=7, now=self.NOW),
                             {"testsystem neu", "testsystem carrier"})
            self.assertEqual(core.visited_systems(d, days=60, now=self.NOW),
                             {"testsystem alt", "testsystem grenze",
                              "testsystem neu", "testsystem carrier"})

    def test_ohne_ordner(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(core.ExobioError):
                core.visited_systems(Path(d) / "fehlt")


class OptimizerCliTest(unittest.TestCase):
    """Startet optimizer.py als eigenen Prozess (wie per .bat)."""

    def run_cli(self, *args):
        script = Path(__file__).resolve().parent.parent / "optimizer.py"
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        with tempfile.TemporaryDirectory() as d:
            env["ED_JOURNAL_DIR"] = d
            return subprocess.run([sys.executable, str(script), *args], cwd=d, env=env,
                                  capture_output=True, text=True, encoding="utf-8")

    def test_csv_fehlt_ohne_traceback(self):
        p = self.run_cli("gibtsnicht.csv", "--start-coords", "0", "0", "0")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stderr, "FEHLER: CSV-Datei nicht gefunden: gibtsnicht.csv\n")
        self.assertNotIn("Traceback", p.stderr)

    def test_route_mit_koordinatendatei(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "export.csv"
            write_csv(src, [["Testsystem A", "Testsystem A 1", 1, 0, 0],
                            ["Testsystem B", "Testsystem B 1", 2, 0, 0]])
            out = Path(d) / "route.csv"
            p = self.run_cli(str(src), "--start-coords", "0", "0", "0", "--min-bodies", "1",
                             "--out", str(out))
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(out, encoding="utf-8", newline="") as f:
                header = next(csv.reader(f))
            self.assertEqual(header, ["System Name", "Bodies", "Jump Distance (LY)",
                                      "Body Names"])
            data = core.load_route_coords(Path(d) / "route_coords.json")
            assert data is not None
            self.assertEqual([s["name"] for s in data["systems"]],
                             ["Startkoordinaten", "Testsystem A", "Testsystem B"])


class OnhandTrackerTest(unittest.TestCase):
    def setUp(self):
        self.t = core.OnhandTracker()
        self.t.feed(ev("2026-01-01T10:00:00Z", "Commander", Name="TESTCMDR"))
        self.t.feed(ev("2026-01-01T10:00:01Z", "FSDJump", StarSystem="Testsystem A",
                       SystemAddress=1))

    def scan(self, ts, step, species="$Spec_A;", variant="$Var_A1;", name="Testart A",
             vname="Testart A - Gruen", body=3):
        self.t.feed(ev(ts, "ScanOrganic", ScanType=step, Species=species,
                       Species_Localised=name, Variant=variant, Variant_Localised=vname,
                       SystemAddress=1, Body=body))

    def test_analyse_und_angefangen(self):
        self.scan("2026-01-01T10:01:00Z", "Log")
        p = self.t.partial_sample()
        assert p is not None
        self.assertEqual(p["step"], "Log")
        self.assertEqual(self.t.samples(), [])
        self.scan("2026-01-01T10:02:00Z", "Sample")
        self.scan("2026-01-01T10:03:00Z", "Analyse")
        self.assertIsNone(self.t.partial_sample())
        s = self.t.samples()
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0]["variant_name"], "Gruen")
        self.assertEqual(self.t.where(s[0]), "Testsystem A (Body 3)")
        self.assertEqual(self.t.last_ts, "2026-01-01T10:03:00Z")

    def test_koerpername(self):
        self.t.feed(ev("2026-01-01T10:00:30Z", "Touchdown", Body="Testsystem A 3",
                       BodyID=3, SystemAddress=1))
        self.scan("2026-01-01T10:03:00Z", "Analyse")
        self.assertEqual(self.t.where(self.t.samples()[0]), "Testsystem A 3")

    def test_verkauf_entfernt_aelteste_passende(self):
        self.scan("2026-01-01T10:01:00Z", "Analyse")
        self.scan("2026-01-01T10:02:00Z", "Analyse", variant="$Var_A2;",
                  vname="Testart A - Blau")
        self.scan("2026-01-01T10:03:00Z", "Analyse")
        self.t.feed(ev("2026-01-01T11:00:00Z", "SellOrganicData",
                       BioData=[{"Species": "$Spec_A;", "Variant": "$Var_A1;",
                                 "Value": 1000, "Bonus": 0}]))
        rest = self.t.samples()
        self.assertEqual([s["ts"] for s in rest],
                         ["2026-01-01T10:02:00Z", "2026-01-01T10:03:00Z"])

    def test_verkauf_ohne_variante_per_spezies(self):
        self.scan("2026-01-01T10:01:00Z", "Analyse")
        self.scan("2026-01-01T10:02:00Z", "Analyse", species="$Spec_B;",
                  variant="$Var_B1;", name="Testart B", vname="Testart B - Rot")
        self.t.feed(ev("2026-01-01T11:00:00Z", "SellOrganicData",
                       BioData=[{"Species": "$Spec_B;", "Value": 1, "Bonus": 0}]))
        self.assertEqual([s["species"] for s in self.t.samples()], ["$Spec_A;"])

    def test_tod_leert_alles(self):
        self.scan("2026-01-01T10:01:00Z", "Analyse")
        self.scan("2026-01-01T10:02:00Z", "Log")
        self.t.feed(ev("2026-01-01T10:05:00Z", "Died"))
        self.assertEqual(self.t.samples(), [])
        self.assertIsNone(self.t.partial_sample())

    def test_commander_getrennt(self):
        self.scan("2026-01-01T10:01:00Z", "Analyse")
        self.t.feed(ev("2026-01-02T10:00:00Z", "Commander", Name="TESTCMDR2"))
        self.assertEqual(self.t.cmdr, "TESTCMDR2")
        self.assertEqual(self.t.samples(), [])
        self.t.feed(ev("2026-01-02T10:05:00Z", "Died"))
        self.assertEqual(len(self.t.samples("TESTCMDR")), 1)

    def test_counts_sortierung(self):
        self.scan("2026-01-01T10:01:00Z", "Analyse", name="Testart Z")
        self.scan("2026-01-01T10:02:00Z", "Analyse", name="Testart B")
        self.scan("2026-01-01T10:03:00Z", "Analyse", name="Testart B")
        self.scan("2026-01-01T10:04:00Z", "Analyse", name="Testart A")
        self.assertEqual(self.t.counts(), [(("Testart B", "Gruen"), 2),
                                           (("Testart A", "Gruen"), 1),
                                           (("Testart Z", "Gruen"), 1)])

    def test_compute_onhand_aus_dateien(self):
        with tempfile.TemporaryDirectory() as d:
            write_journal(d, "Journal.2026-01-01T100000.01.log", [
                ev("2026-01-01T10:00:00Z", "Commander", Name="TESTCMDR"),
                ev("2026-01-01T10:01:00Z", "ScanOrganic", ScanType="Analyse",
                   Species="$Spec_A;", Variant="$Var_A1;", SystemAddress=1, Body=2),
            ])
            with open(Path(d) / "Journal.2026-01-02T100000.01.log", "w",
                      encoding="utf-8") as f:
                f.write("kein json\n")
                f.write(json.dumps(ev("2026-01-02T10:00:00Z", "ScanOrganic",
                                      ScanType="Analyse", Species="$Spec_B;",
                                      SystemAddress=1, Body=2)) + "\n")
            t = core.compute_onhand(d)
            self.assertEqual([s["species"] for s in t.samples()], ["$Spec_A;", "$Spec_B;"])

    def test_compute_onhand_ohne_ordner(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(core.ExobioError):
                core.compute_onhand(Path(d) / "fehlt")



def append(path, text):
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(text)


def line(e):
    return json.dumps(e) + "\r\n"  # Elite schreibt CRLF


class JournalWatcherTest(unittest.TestCase):
    J1 = "Journal.2026-01-01T100000.01.log"
    J2 = "Journal.2026-01-01T120000.01.log"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def jump(self, n):
        return ev(f"2026-01-01T10:{n:02d}:00Z", "FSDJump", StarSystem=f"Testsystem {n}",
                  SystemAddress=n)

    def systems(self, events):
        return [e["StarSystem"] for e in events]

    def test_start_am_ende_nur_neues(self):
        path = write_journal(self.d, self.J1, [self.jump(1)])
        w = core.JournalWatcher(self.d)
        self.assertEqual(w.poll(), [])
        append(path, line(self.jump(2)))
        self.assertEqual(self.systems(w.poll()), ["Testsystem 2"])
        self.assertEqual(w.poll(), [])

    def test_halbe_zeile_erst_wenn_vollstaendig(self):
        path = write_journal(self.d, self.J1, [])
        w = core.JournalWatcher(self.d)
        text = line(self.jump(1))
        append(path, text[:15])
        self.assertEqual(w.poll(), [])
        append(path, text[15:-2])
        self.assertEqual(w.poll(), [])
        append(path, text[-2:] + line(self.jump(2)))
        self.assertEqual(self.systems(w.poll()), ["Testsystem 1", "Testsystem 2"])

    def test_start_mit_halber_zeile_am_ende(self):
        path = write_journal(self.d, self.J1, [self.jump(1)])
        text = line(self.jump(2))
        append(path, text[:20])
        w = core.JournalWatcher(self.d)  # steht hinter der letzten vollstaendigen Zeile
        append(path, text[20:])
        self.assertEqual(self.systems(w.poll()), ["Testsystem 2"])

    def test_wechsel_auf_neues_journal(self):
        p1 = write_journal(self.d, self.J1, [self.jump(1)])
        w = core.JournalWatcher(self.d)
        append(p1, line(self.jump(2)))
        write_journal(self.d, self.J2, [self.jump(3)])
        self.assertEqual(self.systems(w.poll()), ["Testsystem 2", "Testsystem 3"])
        assert w.path is not None
        self.assertEqual(w.path.name, self.J2)
        append(self.d / self.J2, line(self.jump(4)))
        self.assertEqual(self.systems(w.poll()), ["Testsystem 4"])

    def test_noch_kein_journal(self):
        w = core.JournalWatcher(self.d)
        self.assertEqual(w.poll(), [])
        write_journal(self.d, self.J1, [self.jump(1)])
        self.assertEqual(self.systems(w.poll()), ["Testsystem 1"])

    def test_kaputte_zeile_wird_uebersprungen(self):
        path = write_journal(self.d, self.J1, [])
        w = core.JournalWatcher(self.d)
        append(path, "kein json\r\n" + line(self.jump(1)))
        self.assertEqual(self.systems(w.poll()), ["Testsystem 1"])

    def test_load_onhand_nahtlos_live(self):
        write_journal(self.d, self.J1, [ev("2026-01-01T10:00:00Z", "Commander", Name="TESTCMDR")])
        p2 = write_journal(self.d, self.J2, [
            self.jump(5),
            ev("2026-01-01T12:01:00Z", "ScanOrganic", ScanType="Analyse",
               Species="$Spec_A;", SystemAddress=5, Body=1)])
        append(p2, line(ev("2026-01-01T12:02:00Z", "ScanOrganic", ScanType="Log",
                           Species="$Spec_B;", SystemAddress=5, Body=1))[:30])
        t, w = core.load_onhand(self.d)
        self.assertEqual(t.cmdr, "TESTCMDR")
        self.assertEqual(len(t.samples()), 1)
        self.assertIsNone(t.partial_sample())
        self.assertEqual(t.current_system, "Testsystem 5")
        # Rest der halben Zeile kommt live dazu
        rest = line(ev("2026-01-01T12:02:00Z", "ScanOrganic", ScanType="Log",
                       Species="$Spec_B;", SystemAddress=5, Body=1))[30:]
        append(p2, rest)
        for e in w.poll():
            t.feed(e)
        partial = t.partial_sample()
        assert partial is not None
        self.assertEqual(partial["species"], "$Spec_B;")
        self.assertEqual(w.poll(), [])

class CollectStatsTest(unittest.TestCase):
    NOW = datetime(2026, 1, 10, 12, 0, 0, tzinfo=timezone.utc)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        # Session 1 (2 Tage alt): 3 Events, eine Luecke von 30 min -> auf 10 min gekappt
        write_journal(d, "Journal.2026-01-08T100000.01.log", [
            ev("2026-01-08T10:00:00Z", "FSDJump", JumpDist=10.5, SystemAddress=1),
            ev("2026-01-08T10:05:00Z", "ScanOrganic", ScanType="Analyse",
               Species_Localised="Testart A", SystemAddress=1),
            ev("2026-01-08T10:35:00Z", "ScanOrganic", ScanType="Analyse",
               Species_Localised="Testart A", SystemAddress=2),
            ev("2026-01-08T10:40:00Z", "SellOrganicData", BioData=[]),
        ], mtime=datetime(2026, 1, 8, 11, 0, tzinfo=timezone.utc))
        # Session 2 (1 Tag alt): Verkauf
        write_journal(d, "Journal.2026-01-09T100000.01.log", [
            ev("2026-01-09T10:00:00Z", "FSDJump", JumpDist=20.0),
            ev("2026-01-09T10:06:00Z", "SellOrganicData", BioData=[
                {"Species": "$Spec_A;", "Value": 1000, "Bonus": 4000},
                {"Species": "$Spec_A;", "Value": 500, "Bonus": 0}]),
        ], mtime=datetime(2026, 1, 9, 11, 0, tzinfo=timezone.utc))
        # Session ohne Aktivitaet (wird ausgeblendet)
        write_journal(d, "Journal.2026-01-09T200000.01.log", [
            ev("2026-01-09T20:00:00Z", "Music"),
        ], mtime=datetime(2026, 1, 9, 21, 0, tzinfo=timezone.utc))
        # Session 20 Tage alt
        write_journal(d, "Journal.2025-12-21T100000.01.log", [
            ev("2025-12-21T10:00:00Z", "FSDJump", JumpDist=50.0),
        ], mtime=datetime(2025, 12, 21, 11, 0, tzinfo=timezone.utc))

    def tearDown(self):
        self.tmp.cleanup()

    def test_sessions_und_summen(self):
        r = core.collect_stats(self.tmp.name, days=7, now=self.NOW)
        s1, s2 = r["sessions"]
        self.assertEqual(s1["jumps"], 1)
        self.assertAlmostEqual(s1["distance"], 10.5)
        self.assertEqual(s1["n_samples"], 2)
        self.assertEqual(s1["systems"], 2)
        # 5 min + 10 min (gekappt) + 5 min = 20 min
        self.assertAlmostEqual(s1["hours"], 20 / 60)
        self.assertAlmostEqual(s1["span_h"], 40 / 60)
        self.assertEqual(s1["sales"], [])  # leeres Verkaufs-Event ignoriert
        self.assertEqual(s2["sales"], [("2026-01-09T10:06:00Z", 2, 1500, 4000)])

        t = r["totals"]
        self.assertEqual(t["jumps"], 2)
        self.assertAlmostEqual(t["distance"], 30.5)
        self.assertEqual(t["n_samples"], 2)
        self.assertEqual((t["entries"], t["base"], t["bonus"]), (2, 1500, 4000))
        self.assertAlmostEqual(t["active_h"], 20 / 60 + 6 / 60)

    def test_zeitraum(self):
        r = core.collect_stats(self.tmp.name, days=30, now=self.NOW)
        self.assertEqual(len(r["sessions"]), 3)
        # Grenze 08.01. 12:00: Session 1 (Datei bis 08.01. 11:00) faellt raus
        r = core.collect_stats(self.tmp.name, days=2, now=self.NOW)
        self.assertEqual([s["jumps"] for s in r["sessions"]], [1])
        self.assertAlmostEqual(r["sessions"][0]["distance"], 20.0)

    def test_ohne_ordner(self):
        with self.assertRaises(core.ExobioError):
            core.collect_stats(Path(self.tmp.name) / "fehlt", now=self.NOW)


class FakeSpansh:
    """Erfundene Spansh-API: liefert `total` Bodies seitenweise, 2 Bodies je System."""

    def __init__(self, total=1200, count=None, recall=None):
        self.total, self.count = total, total if count is None else count
        self.recall, self.calls = recall, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET":
            if self.recall is None:
                raise core.ExobioError("Spansh: Suche nicht gefunden (Link pruefen).")
            return {"search": self.recall}
        assert body is not None
        start = body["page"] * body["size"]
        results = [{"system_name": f"Testsystem {i // 2}", "name": f"Testsystem {i // 2} {i % 2 + 1}",
                    "system_x": float(i // 2), "system_y": 0.0, "system_z": 0.0}
                   for i in range(start, min(start + body["size"], self.total))]
        return {"count": self.count, "from": start, "size": body["size"], "results": results}


class SpanshTest(unittest.TestCase):
    POS = {"x": -1.0, "y": 0.0, "z": 0.0}

    def fetch(self, fake, **kw):
        log = Log()
        bodies = core.spansh_fetch_bodies(coords=self.POS, call=fake, pause=0, log=log, **kw)
        return bodies, log

    def test_such_id_aus_link(self):
        uid = "5a63cf42-f26d-11f1-be8e-b2eeb0be7239"
        self.assertEqual(core.spansh_search_id(f"https://www.spansh.co.uk/bodies/search/{uid}/1"),
                         uid.upper())
        self.assertEqual(core.spansh_search_id(uid), uid.upper())
        with self.assertRaises(core.ExobioError):
            core.spansh_search_id("https://www.spansh.co.uk/bodies")

    def test_seitenweise_bis_max(self):
        fake = FakeSpansh(total=1200)
        bodies, _ = self.fetch(fake, max_bodies=800)
        self.assertEqual(len(bodies), 800)
        self.assertEqual([c[2]["page"] for c in fake.calls], [0, 1])
        # eingebaute Filter + Koordinaten als Referenz
        q = fake.calls[0][2]
        self.assertEqual(q["filters"], core.SPANSH_DEFAULT_SEARCH["filters"])
        self.assertEqual(q["reference_coords"], self.POS)
        self.assertNotIn("reference_system", q)

    def test_weniger_treffer_als_max(self):
        fake = FakeSpansh(total=700)
        bodies, log = self.fetch(fake, max_bodies=2000)
        self.assertEqual(len(bodies), 700)
        self.assertEqual(len(fake.calls), 2)
        self.assertIn("Spansh: 700 von 700 Bodies geholt", log.out)

    def test_stopp_bei_count(self):
        fake = FakeSpansh(total=1000, count=500)  # Spansh nennt weniger, als es liefern wuerde
        bodies, _ = self.fetch(fake, max_bodies=2000)
        self.assertEqual(len(bodies), 500)
        self.assertEqual(len(fake.calls), 1)

    def test_systemname_als_referenz(self):
        fake = FakeSpansh(total=10)
        core.spansh_fetch_bodies(system="Testsystem Start", call=fake, pause=0, log=Log())
        self.assertEqual(fake.calls[0][2]["reference_system"], "Testsystem Start")
        with self.assertRaises(core.ExobioError):
            core.spansh_fetch_bodies(call=fake, pause=0, log=Log())

    def test_gespeicherte_suche(self):
        recall = {"filters": {"subtype": {"value": ["Testtyp"]}}, "sort": [],
                  "reference_system": "Testsystem Alt", "page": 3}
        fake = FakeSpansh(total=10, recall=recall)
        search = core.spansh_load_search("ID", call=fake)
        self.assertEqual(search, {"filters": recall["filters"], "sort": []})
        core.spansh_fetch_bodies(search, coords=self.POS, call=fake, pause=0, log=Log())
        q = fake.calls[-1][2]
        self.assertEqual(q["filters"], recall["filters"])
        self.assertEqual(q["page"], 0)
        self.assertNotIn("reference_system", q)  # altes Referenzsystem wird ersetzt
        with self.assertRaises(core.ExobioError):
            core.spansh_load_search("ID", call=lambda *a: {"search": None})

    def test_vor_odyssey(self):
        fake = FakeSpansh(total=10)
        log = Log()
        core.fetch_spansh_systems(coords=self.POS, call=fake, pause=0, log=log, pre_odyssey=True)
        q = fake.calls[-1][2]
        self.assertEqual(q["filters"]["updated_at"],
                         {"comparison": "<=>", "value": ["2014-01-01", "2021-05-18"]})
        self.assertEqual(q["filters"]["subtype"], core.SPANSH_DEFAULT_SEARCH["filters"]["subtype"])
        self.assertNotIn("updated_at", core.SPANSH_DEFAULT_SEARCH["filters"])  # Original bleibt
        self.assertTrue(any("vor Odyssey" in m for m in log.out), log.out)
        # ohne Option kein Datumsfilter
        fake = FakeSpansh(total=10)
        core.fetch_spansh_systems(coords=self.POS, call=fake, pause=0, log=Log())
        self.assertNotIn("updated_at", fake.calls[-1][2]["filters"])
        # gespeicherte Suche mit eigenem Datum: wird ersetzt, mit Hinweis
        recall = {"filters": {"updated_at": {"comparison": "<=>",
                                             "value": ["2020-01-01", "2020-02-01"]}}, "sort": []}
        fake = FakeSpansh(total=10, recall=recall)
        log = Log()
        core.fetch_spansh_systems("5a63cf42-f26d-11f1-be8e-b2eeb0be7239", coords=self.POS,
                                  call=fake, pause=0, log=log, pre_odyssey=True)
        self.assertEqual(fake.calls[-1][2]["filters"]["updated_at"]["value"][1], "2021-05-18")
        self.assertTrue(any("ersetzt" in m for m in log.err), log.err)

    def test_sol_als_ziel(self):
        self.assertEqual(core.resolve_target("Sol"), {"x": 0.0, "y": 0.0, "z": 0.0})

    def test_kaputte_antwort(self):
        with self.assertRaises(core.ExobioError):
            self.fetch(lambda *a: {"count": 1})
        with self.assertRaises(core.ExobioError):
            self.fetch(lambda *a: {"count": 1, "results": [{"name": "Testsystem 1 a"}]})

    def test_route_aus_spansh(self):
        bodies, _ = self.fetch(FakeSpansh(total=9))  # Systeme 0-3 mit 2 Bodies, 4 mit 1
        systems = core.spansh_systems(bodies)
        self.assertEqual(len(systems), 5)
        log = Log()
        r = core.plan_route(systems=systems, start="Testsystem Start", start_coords=(-1, 0, 0),
                            min_bodies=2, locate=lambda _n: None, log=log)
        route = r["route"]
        assert route is not None
        self.assertEqual([n["name"] for n in route],
                         ["Testsystem Start"] + [f"Testsystem {i}" for i in range(4)])
        self.assertIn("Systeme in der Spansh-Suche: 5", log.out)


def make_loadout(fsd="int_hyperdrive_size5_class5", modifiers=None, booster=True):
    """Erfundenes Loadout-Event (Schiffsname/Kennung erfunden)."""
    modules = [{"Slot": "FrameShiftDrive", "Item": fsd,
                "Engineering": {"BlueprintName": "FSD_LongRange", "Level": 5,
                                "Modifiers": modifiers or []}},
               {"Slot": "PowerPlant", "Item": "int_powerplant_size5_class5"}]
    if booster:
        modules.append({"Slot": "Slot07_Size5", "Item": "int_guardianfsdbooster_size5"})
    return {"timestamp": "2026-12-08T20:00:00Z", "event": "Loadout", "Ship": "testship",
            "ShipName": "TESTNAME", "ShipIdent": "TE-01", "UnladenMass": 400.0,
            "FuelCapacity": {"Main": 32.0, "Reserve": 0.5}, "MaxJumpRange": 62.64,
            "Modules": modules}


class FakePlotter:
    """Erfundener Galaxy Plotter: Auftrag -> zweimal 'queued' -> Ergebnis."""

    def __init__(self, queued=2, error=None):
        self.queued, self.error, self.calls = queued, error, []

    def __call__(self, method, path, body=None, form=None):
        self.calls.append((method, path, form))
        if method == "POST":
            return {"job": "TEST-JOB", "status": "queued"}
        if self.queued:
            self.queued -= 1
            return {"job": "TEST-JOB", "status": "queued"}
        if self.error:
            return {"status": "error", "error": self.error}
        jumps = [{"name": "Testsystem Start", "x": 0, "y": 0, "z": 0, "distance": 0},
                 {"name": "Testsystem N", "x": 60, "y": 0, "z": 0, "has_neutron": True},
                 {"name": "Testsystem T", "x": 60, "y": 0, "z": 50, "must_refuel": True},
                 {"name": "Testsystem Ziel", "x": 60, "y": 0, "z": 90}]
        return {"status": "ok", "result": {"jumps": jumps}}


class GalaxyPlotterTest(unittest.TestCase):
    def test_ship_from_loadout(self):
        ship = core.ship_from_loadout(make_loadout(modifiers=[
            {"Label": "FSDOptimalMass", "Value": 1800.0, "OriginalValue": 1050.0}]))
        self.assertEqual(ship["optimal_mass"], 1800.0)
        self.assertEqual(ship["max_fuel_per_jump"], 5.0)
        self.assertEqual((ship["fuel_multiplier"], ship["fuel_power"]), (0.012, 2.45))
        self.assertEqual(ship["base_mass"], 400.5)
        self.assertEqual(ship["range_boost"], 10.5)
        self.assertEqual(ship["supercharge_multiplier"], 4)
        self.assertNotIn("TESTNAME", json.dumps(ship))  # Schiffsname bleibt im Journal
        self.assertAlmostEqual(core.max_jump_range(ship), 62.64, places=1)

    def test_sco_mk2_und_ohne_engineering(self):
        ship = core.ship_from_loadout(make_loadout(
            "int_hyperdrive_overcharge_size8_class5_overchargebooster_mkii", booster=False))
        self.assertEqual(ship["supercharge_multiplier"], 6)
        self.assertEqual((ship["optimal_mass"], ship["max_fuel_per_jump"]), (4670.0, 6.8))
        self.assertEqual(ship["range_boost"], 0.0)

    def test_loadout_fehler(self):
        with self.assertRaises(core.ExobioError):
            core.ship_from_loadout(None)
        with self.assertRaises(core.ExobioError):
            core.ship_from_loadout(make_loadout("int_hyperdrive_size9_class9"))
        bad = make_loadout()
        del bad["UnladenMass"]
        with self.assertRaises(core.ExobioError):
            core.ship_from_loadout(bad)

    def test_latest_loadout(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(core.latest_loadout(d))
            old = dict(make_loadout(), Ship="altschiff")
            write_journal(d, "Journal.2026-12-01T100000.01.log", [old])
            write_journal(d, "Journal.2026-12-02T100000.01.log",
                          [ev("2026-12-02T10:00:00Z", "Commander", Name="TESTCMDR")])
            found = core.latest_loadout(d)
            assert found is not None
            self.assertEqual(found["Ship"], "altschiff")
            write_journal(d, "Journal.2026-12-03T100000.01.log",
                          [old, dict(make_loadout(), Ship="neuschiff")])
            found = core.latest_loadout(d)
            assert found is not None
            self.assertEqual(found["Ship"], "neuschiff")

    def test_route(self):
        fake = FakePlotter()
        ship = core.ship_from_loadout(make_loadout())
        log = Log()
        route = core.spansh_galaxy_route("Testsystem Start", "Testsystem Ziel", ship,
                                         {"use_injections": True}, log=log, call=fake, pause=0)
        self.assertEqual([n["name"] for n in route],
                         ["Testsystem Start", "Testsystem N", "Testsystem T", "Testsystem Ziel"])
        self.assertEqual(route[1]["body_names"], ["Neutronenstern"])
        self.assertEqual(route[2]["body_names"], ["tanken"])
        form = fake.calls[0][2]
        self.assertEqual((fake.calls[0][0], fake.calls[0][1]), ("POST", "/generic/route"))
        self.assertEqual((form["use_injections"], form["use_supercharge"],
                          form["refuel_every_scoopable"]), (1, 1, 1))
        self.assertEqual(form["optimal_mass"], ship["optimal_mass"])
        self.assertEqual([c[1] for c in fake.calls[1:]], ["/results/TEST-JOB"] * 3)
        self.assertTrue(any("3 Spruenge, 150 ly, 1 Neutronensterne, 1 Tankstopps" in m
                            for m in log.out), log.out)
        # Route laesst sich wie eine Exo-Route speichern und wieder lesen
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, core.PLOTTER_FILE)
            core.write_route(out, route)
            rows = core.read_route(out)
            self.assertEqual(rows[2]["body_names"], "tanken")
            self.assertEqual(rows[1]["jump"], 60.0)

    def test_route_fehler_und_timeout(self):
        ship = core.ship_from_loadout(make_loadout())
        with self.assertRaises(core.ExobioError) as cm:
            core.spansh_galaxy_route("A", "B", ship, call=FakePlotter(error="Could not find "
                                     "finishing system"), pause=0, log=Log())
        self.assertIn("Zielsystem", str(cm.exception))
        t = iter(range(0, 10000, 100))
        with self.assertRaises(core.ExobioError) as cm:
            core.spansh_galaxy_route("A", "B", ship, call=FakePlotter(queued=99), pause=0,
                                     log=Log(), timeout_s=250, clock=lambda: next(t))
        self.assertIn("laenger", str(cm.exception))

    def test_standard_optionen_wie_website(self):
        fake = FakePlotter(queued=0)
        ship = core.ship_from_loadout(make_loadout())
        core.spansh_galaxy_route("A", "B", ship, call=fake, pause=0, log=Log())
        form = fake.calls[0][2]
        self.assertEqual(form["algorithm"], "optimistic")
        self.assertEqual((form["use_supercharge"], form["refuel_every_scoopable"],
                          form["use_injections"], form["use_injections_when_required"],
                          form["exclude_secondary"], form["is_supercharged"],
                          form["cargo"], form["reserve_size"]), (1, 1, 0, 0, 0, 0, 0, 0))
        fake = FakePlotter(queued=0)
        core.spansh_galaxy_route("A", "B", ship, {"algorithm": "beam",
                                 "use_injections_when_required": True},
                                 call=fake, pause=0, log=Log())
        self.assertEqual((fake.calls[0][2]["algorithm"],
                          fake.calls[0][2]["use_injections_when_required"]), ("beam", 1))
        with self.assertRaises(core.ExobioError):
            core.spansh_galaxy_route("A", "B", ship, {"algorithm": "zufall"}, call=fake,
                                     pause=0, log=Log())

    def test_fehlertext_unbekanntes_system(self):
        e = core._spansh_error("Could not find starting system", "X: ")
        assert isinstance(e, core.SpanshUnknownSystem)
        self.assertEqual(e.which, "source")
        self.assertIn("Startsystem", str(e))
        e = core._spansh_error("Could not find finishing system", "")
        assert isinstance(e, core.SpanshUnknownSystem)
        self.assertEqual(e.which, "destination")
        e = core._spansh_error("Something else", "X: ")
        self.assertNotIsInstance(e, core.SpanshUnknownSystem)
        self.assertEqual(str(e), "X: Something else")


class FakeUnknownPlotter(FakePlotter):
    """Wie FakePlotter, kennt aber manche Systeme nicht und hat /nearest."""

    def __init__(self, unknown, nearest):
        super().__init__(queued=0)
        self.unknown, self.nearest = unknown, nearest

    def __call__(self, method, path, body=None, form=None):
        if method == "POST" and form is not None:
            if form["source"] in self.unknown:
                self.calls.append((method, path, form))
                raise core._spansh_error("Could not find starting system", "")
            if form["destination"] in self.unknown:
                self.calls.append((method, path, form))
                raise core._spansh_error("Could not find finishing system", "")
        if path.startswith("/nearest?"):
            self.calls.append((method, path, form))
            name, x, y, z, d = self.nearest.pop(0)
            return {"system": {"name": name, "x": x, "y": y, "z": z, "distance": d}}
        return super().__call__(method, path, body, form)


class GalaxyFallbackTest(unittest.TestCase):
    def setUp(self):
        self.ship = core.ship_from_loadout(make_loadout())

    def test_start_unbekannt(self):
        fake = FakeUnknownPlotter({"Testsystem Neu"},
                                  [("Testsystem Start", 0, 0, 0, 3.0)])
        log = Log()
        route = core.plot_galaxy_route("Testsystem Neu", "Testsystem Ziel", self.ship,
                                       log=log, call=fake, source_coords=(-3, 0, 0),
                                       pause=0)
        self.assertEqual([n["name"] for n in route],
                         ["Testsystem Neu", "Testsystem Start", "Testsystem N",
                          "Testsystem T", "Testsystem Ziel"])
        self.assertEqual(route[0]["body_names"], [core.NOT_IN_SPANSH])
        self.assertEqual((route[0]["x"], route[0]["z"]), (-3.0, 0.0))
        posts = [c for c in fake.calls if c[0] == "POST"]
        self.assertEqual([p[2]["source"] for p in posts], ["Testsystem Neu", "Testsystem Start"])
        near = [c[1] for c in fake.calls if c[1].startswith("/nearest")][0]
        self.assertIn("x=-3.0", near)
        self.assertTrue(any("HINWEIS" in m and "Testsystem Start" in m and "3.0 ly" in m
                            for m in log.err), log.err)

    def test_ziel_ohne_koordinaten_bleibt_fehler(self):
        fake = FakeUnknownPlotter({"Testsystem Tippfehler"}, [])
        seen = []
        with self.assertRaises(core.SpanshUnknownSystem) as cm:
            core.plot_galaxy_route("Testsystem Start", "Testsystem Tippfehler", self.ship,
                                   log=Log(), call=fake, source_coords=(0, 0, 0),
                                   locate=lambda n: seen.append(n), pause=0)
        self.assertEqual(seen, ["Testsystem Tippfehler"])
        self.assertIn("Zielsystem", str(cm.exception))
        self.assertFalse(any(c[1].startswith("/nearest") for c in fake.calls))

    def test_start_unbekannt_ohne_koordinaten(self):
        fake = FakeUnknownPlotter({"Testsystem Neu"}, [])
        with self.assertRaises(core.SpanshUnknownSystem) as cm:
            core.plot_galaxy_route("Testsystem Neu", "Testsystem Ziel", self.ship,
                                   log=Log(), call=fake, pause=0)
        self.assertIn("Startsystem", str(cm.exception))

    def test_ziel_unbekannt_aus_journal(self):
        fake = FakeUnknownPlotter({"Testsystem Fern"}, [("Testsystem Ziel", 60, 0, 90, 5.0)])
        log = Log()
        route = core.plot_galaxy_route("Testsystem Start", "Testsystem Fern", self.ship,
                                       log=log, call=fake,
                                       locate=lambda n: {"x": 60, "y": 0, "z": 95}, pause=0)
        self.assertEqual([n["name"] for n in route][-2:], ["Testsystem Ziel", "Testsystem Fern"])
        self.assertEqual(route[-1]["body_names"], [core.NOT_IN_SPANSH])
        self.assertEqual(route[-1]["z"], 95.0)
        self.assertTrue(any("endet" in m and "Testsystem Ziel" in m for m in log.err), log.err)

    def test_start_und_ziel_unbekannt(self):
        fake = FakeUnknownPlotter({"Testsystem Neu", "Testsystem Fern"},
                                  [("Testsystem Start", 0, 0, 0, 3.0),
                                   ("Testsystem Ziel", 60, 0, 90, 5.0)])
        route = core.plot_galaxy_route("Testsystem Neu", "Testsystem Fern", self.ship,
                                       log=Log(), call=fake, source_coords=(-3, 0, 0),
                                       locate=lambda n: (60, 0, 95), pause=0)
        names = [n["name"] for n in route]
        self.assertEqual((names[0], names[1], names[-2], names[-1]),
                         ("Testsystem Neu", "Testsystem Start", "Testsystem Ziel",
                          "Testsystem Fern"))

    def test_ziel_als_koordinaten(self):
        fake = FakeUnknownPlotter(set(), [("Testsystem Ziel", 60, 0, 90, 12.0)])
        route = core.plot_galaxy_route("Testsystem Start", None, self.ship, log=Log(),
                                       call=fake, dest_coords=(60, 0, 102), pause=0)
        self.assertTrue(fake.calls[0][1].startswith("/nearest"))  # erst suchen, dann plotten
        self.assertEqual(fake.calls[1][2]["destination"], "Testsystem Ziel")
        self.assertEqual(route[-1]["name"], "60 / 0 / 102")
        self.assertEqual(route[-1]["body_names"], [core.NOT_IN_SPANSH])
        # Koordinaten treffen ein bekanntes System: keine extra Zeile
        fake = FakeUnknownPlotter(set(), [("Testsystem Ziel", 60, 0, 90, 0.2)])
        route = core.plot_galaxy_route("Testsystem Start", None, self.ship, log=Log(),
                                       call=fake, dest_coords=(60, 0, 90.2), pause=0)
        self.assertEqual(route[-1]["name"], "Testsystem Ziel")
        with self.assertRaises(core.ExobioError):
            core.plot_galaxy_route("Testsystem Start", None, self.ship, log=Log(), call=fake,
                                   pause=0)

    def test_parse_coords(self):
        self.assertEqual(core.parse_coords("67.5 / -119.47 / 24.84"), (67.5, -119.47, 24.84))
        self.assertEqual(core.parse_coords("1 2 3"), (1.0, 2.0, 3.0))
        self.assertEqual(core.parse_coords("1;2;3"), (1.0, 2.0, 3.0))
        self.assertEqual(core.parse_coords("1,5 / 2 / -3,25"), (1.5, 2.0, -3.25))
        self.assertEqual(core.parse_coords("1,2,3"), (1.0, 2.0, 3.0))
        for bad in ("Colonia", "Col 285 Sector AB-C d1", "1 2", "", None, "a / b / c"):
            self.assertIsNone(core.parse_coords(bad), bad)
        self.assertEqual(core.fmt_coords((60, 0.5, -102.126)), "60 / 0.5 / -102.13")

    def test_system_coords_from_journal(self):
        with tempfile.TemporaryDirectory() as d:
            write_journal(d, "Journal.2026-12-01T100000.01.log", [
                ev("2026-12-01T10:00:00Z", "FSDJump", StarSystem="Testsystem Fern",
                   StarPos=[1, 2, 3]),
                ev("2026-12-01T10:05:00Z", "FSDJump", StarSystem="Testsystem Nah",
                   StarPos=[4, 5, 6])])
            write_journal(d, "Journal.2026-12-02T100000.01.log", [
                ev("2026-12-02T10:00:00Z", "Location", StarSystem="Testsystem Nah",
                   StarPos=[7, 8, 9])])
            self.assertEqual(core.system_coords_from_journal("testsystem fern", d),
                             (1.0, 2.0, 3.0))
            self.assertEqual(core.system_coords_from_journal("Testsystem Nah", d),
                             (7.0, 8.0, 9.0))  # neuestes zuerst
            self.assertIsNone(core.system_coords_from_journal("Testsystem Nie", d))
            self.assertEqual(core.locate_target(" SOL", d), (0.0, 0.0, 0.0))

    def test_naechstes_ist_dasselbe_system(self):
        fake = FakeUnknownPlotter({"Testsystem Neu"}, [("Testsystem Neu", 0, 0, 0, 0.0)])
        with self.assertRaises(core.ExobioError):
            core.plot_galaxy_route("Testsystem Neu", "Testsystem Ziel", self.ship, log=Log(),
                                   call=fake, source_coords={"x": 0, "y": 0, "z": 0}, pause=0)


class SuperchargeTest(unittest.TestCase):
    def test_aufgeladen_bis_zum_naechsten_sprung(self):
        charged = False
        for e, want in ((ev("t", "FSDJump", StarSystem="Testsystem A"), False),
                        (ev("t", "JetConeBoost", BoostValue=4.0), True),
                        (ev("t", "Scan"), True),
                        (ev("t", "FSDJump", StarSystem="Testsystem B"), False),
                        (ev("t", "JetConeBoost", BoostValue=4.0), True),
                        (ev("t", "Died"), False)):
            charged = core.supercharged_after(e, charged)
            self.assertEqual(charged, want, e["event"])

    def test_nur_neuestes_journal(self):
        with tempfile.TemporaryDirectory() as d:
            write_journal(d, "Journal.2030-01-01T100000.01.log", [
                ev("2030-01-01T10:00:00Z", "JetConeBoost", BoostValue=4.0)])
            self.assertTrue(core.is_supercharged(d))
            write_journal(d, "Journal.2030-01-02T100000.01.log", [
                ev("2030-01-02T10:00:00Z", "Commander", Name="TESTCMDR")])
            self.assertFalse(core.is_supercharged(d))  # neue Sitzung
            self.assertFalse(core.is_supercharged(Path(d) / "leer"))

    def test_formular_is_supercharged(self):
        fake = FakePlotter(queued=0)
        ship = core.ship_from_loadout(make_loadout())
        log = Log()
        core.spansh_galaxy_route("A", "B", ship, {"is_supercharged": True}, call=fake, pause=0,
                                 log=log)
        self.assertEqual(fake.calls[0][2]["is_supercharged"], 1)
        self.assertTrue(any("aufgeladen" in m for m in log.out))


FC_ID, SQ_ID = 111111, 222222


def carrier_stats(ts, cid=FC_ID, kind="FleetCarrier", fuel=700, free=15000):
    return ev(ts, "CarrierStats", CarrierID=cid, CarrierType=kind, FuelLevel=fuel,
              SpaceUsage={"TotalCapacity": 25000, "FreeSpace": free})


class CarrierJournalTest(unittest.TestCase):
    NOW = datetime(2030, 1, 3, 12, 0, tzinfo=timezone.utc)

    def read(self, d, kind="fleet"):
        return core.carrier_from_journal(kind, base=d, now=self.NOW)

    def test_standort_und_werte(self):
        with tempfile.TemporaryDirectory() as d:
            write_journal(d, "Journal.2030-01-01T100000.01.log", [
                carrier_stats("2030-01-01T10:00:00Z"),
                ev("2030-01-01T10:01:00Z", "CarrierLocation", CarrierType="FleetCarrier",
                   CarrierID=FC_ID, StarSystem="Testsystem Alt"),
                ev("2030-01-01T10:02:00Z", "CarrierDepositFuel", CarrierID=FC_ID, Amount=100,
                   Total=800)])
            write_journal(d, "Journal.2030-01-02T100000.01.log", [
                ev("2030-01-02T10:00:00Z", "CarrierLocation", CarrierType="SquadronCarrier",
                   CarrierID=SQ_ID, StarSystem="Testsystem Geschwader"),
                ev("2030-01-02T10:00:01Z", "CarrierLocation", CarrierType="FleetCarrier",
                   CarrierID=FC_ID, StarSystem="Testsystem Heim")])
            info = self.read(d)
            self.assertEqual(info["system"], "Testsystem Heim")
            self.assertEqual((info["fuel"], info["used"]), (800, 10000))
            self.assertEqual(info["stats_time"], "2030-01-01T10:02:00Z")
            self.assertIsNone(info["pending"])
            sq = self.read(d, "squadron")
            self.assertEqual(sq["system"], "Testsystem Geschwader")
            self.assertIsNone(sq["fuel"])

    def test_angemeldeter_sprung(self):
        with tempfile.TemporaryDirectory() as d:
            base = [carrier_stats("2030-01-03T10:00:00Z"),
                    ev("2030-01-03T10:00:01Z", "CarrierLocation", CarrierType="FleetCarrier",
                       CarrierID=FC_ID, StarSystem="Testsystem A")]
            write_journal(d, "Journal.2030-01-03T100000.01.log", base + [
                ev("2030-01-03T11:00:00Z", "CarrierJumpRequest", CarrierType="FleetCarrier",
                   CarrierID=FC_ID, SystemName="Testsystem B",
                   DepartureTime="2030-01-03T11:15:00Z")])
            self.assertEqual(self.read(d)["system"], "Testsystem B")  # Abflug vorbei
            write_journal(d, "Journal.2030-01-03T100000.01.log", base + [
                ev("2030-01-03T11:50:00Z", "CarrierJumpRequest", CarrierType="FleetCarrier",
                   CarrierID=FC_ID, SystemName="Testsystem C",
                   DepartureTime="2030-01-03T12:05:00Z")])
            info = self.read(d)
            self.assertEqual((info["system"], info["pending"]), ("Testsystem A", "Testsystem C"))
            write_journal(d, "Journal.2030-01-03T100000.01.log", base + [
                ev("2030-01-03T11:00:00Z", "CarrierJumpRequest", CarrierType="FleetCarrier",
                   CarrierID=FC_ID, SystemName="Testsystem B",
                   DepartureTime="2030-01-03T11:15:00Z"),
                ev("2030-01-03T11:01:00Z", "CarrierJumpCancelled", CarrierType="FleetCarrier",
                   CarrierID=FC_ID)])
            self.assertEqual(self.read(d)["system"], "Testsystem A")

    def test_sprung_an_bord_und_aelteres_journal(self):
        with tempfile.TemporaryDirectory() as d:
            # altes Format ohne CarrierType = Fleet Carrier
            write_journal(d, "Journal.2030-01-01T100000.01.log", [
                ev("2030-01-01T10:00:00Z", "CarrierStats", CarrierID=FC_ID, FuelLevel=500,
                   SpaceUsage={"TotalCapacity": 25000, "FreeSpace": 25000})])
            write_journal(d, "Journal.2030-01-02T100000.01.log", [
                ev("2030-01-02T10:00:00Z", "CarrierJump", MarketID=FC_ID,
                   StarSystem="Testsystem Bord"),
                ev("2030-01-02T10:05:00Z", "CarrierJump", MarketID=999,
                   StarSystem="Testsystem Fremd")])
            info = self.read(d)
            self.assertEqual((info["system"], info["fuel"], info["used"]),
                             ("Testsystem Bord", 500, 0))

    def test_ohne_carrier(self):
        with tempfile.TemporaryDirectory() as d:
            write_journal(d, "Journal.2030-01-01T100000.01.log", [
                ev("2030-01-01T10:00:00Z", "Commander", Name="TESTCMDR")])
            self.assertEqual(self.read(d), {"system": None, "pending": None, "fuel": None,
                                            "used": None, "stats_time": None})
            with self.assertRaises(core.ExobioError):
                self.read(d, "zeppelin")


class FakeCarrier:
    """Erfundener Fleet Carrier Router: Auftrag -> Ergebnis (Zwischenziel doppelt wie Spansh)."""

    def __init__(self, error=None):
        self.calls, self.error = [], error

    def __call__(self, method, path, body=None, form=None):
        self.calls.append((method, path, form))
        if method == "POST":
            if self.error:
                raise core._spansh_error(self.error, "Spansh hat die Anfrage abgelehnt: ")
            return {"job": "TEST-JOB", "status": "queued"}

        def j(name, x, tank, used=0, restock=0, desired=0, market=0):
            return {"name": name, "x": x, "y": 0, "z": 0, "fuel_in_tank": tank,
                    "fuel_used": used, "must_restock": int(bool(restock)),
                    "restock_amount": restock, "is_desired_destination": desired,
                    "tritium_in_market": market}
        jumps = [j("Testsystem Start", 0, 600, desired=1, market=200),
                 j("Testsystem Mitte", 500, 500, used=200, desired=1),
                 j("Testsystem Mitte", 500, 500, desired=1),
                 j("Testsystem Leer", 1000, 1000, used=300, restock=600),
                 j("Testsystem Ziel", 1400, 920, used=150, desired=1)]
        return {"status": "ok", "result": {"jumps": jumps}}


class CarrierRouteTest(unittest.TestCase):
    def test_formular_und_route(self):
        fake, log = FakeCarrier(), Log()
        route = core.spansh_carrier_route(
            "Testsystem Start", ["Testsystem Mitte", " ", "Testsystem Ziel"],
            {"kind": "fleet", "used": 16000, "fuel": 600, "market": 200},
            call=fake, pause=0, log=log)
        method, path, form = fake.calls[0]
        self.assertEqual((method, path), ("POST", "/fleetcarrier/route"))
        self.assertEqual(form["destinations"], ["Testsystem Mitte", "Testsystem Ziel"])
        self.assertEqual((form["capacity"], form["mass"], form["capacity_used"]),
                         (25000, 25000, 16000))
        self.assertEqual((form["calculate_starting_fuel"], form["fuel_loaded"],
                          form["tritium_stored"]), (0, 600, 200))
        self.assertEqual([n["name"] for n in route], ["Testsystem Start", "Testsystem Mitte",
                                                      "Testsystem Leer", "Testsystem Ziel"])
        # eigener Tank 600 t: -200 -> 400, -300 -> 100 (reicht nicht fuer 150) -> nachtanken
        self.assertEqual(route[0]["body_names"], ["Tank 600 t"])
        self.assertEqual(route[1]["body_names"], ["Tank 400 t (-200 t)", "Zwischenziel"])
        self.assertEqual(route[2]["body_names"],
                         ["Tank 100 t (-300 t)", "auf 1000 t nachtanken"])
        self.assertEqual(route[3]["body_names"], ["Tank 850 t (-150 t)"])
        self.assertEqual([n.get("tritium") for n in route], [None, 200, 300, 150])
        self.assertIn("Carrier-Route: 3 Spruenge, 1400 ly, 650 t Tritium", log.out)
        self.assertIn("Tritium fuer die Route: 650 t (Tank 600 t + Markt 200 t: reicht)",
                      log.out)

    def test_tritium_zusammenfassung(self):
        self.assertEqual(core.carrier_fuel_summary(4708, 819, 1000),
                         "Tritium fuer die Route: 4708 t (Tank 819 t + Markt 1000 t: "
                         "fehlen 2889 t)")
        self.assertEqual(core.carrier_fuel_summary(300, 819),
                         "Tritium fuer die Route: 300 t (Tank 819 t: reicht)")
        self.assertEqual(core.carrier_fuel_summary(300), "Tritium fuer die Route: 300 t")

    def test_bedarf_berechnen_und_geschwader(self):
        fake, log = FakeCarrier(), Log()
        route = core.spansh_carrier_route("Testsystem Start", ["Testsystem Ziel"],
                                          {"kind": "squadron", "used": 0, "fuel": None,
                                           "have": 500}, call=fake, pause=0, log=log)
        form = fake.calls[0][2]
        self.assertEqual(form["calculate_starting_fuel"], 1)
        self.assertNotIn("fuel_loaded", form)
        self.assertEqual((form["capacity"], form["mass"]), (60000, 15000))
        self.assertEqual(route[0]["body_names"], ["Bedarf 600 t Tritium", "Tank 500 t"])
        # eigener Tank 500 t: 300 t nach Mitte reichen genau, in Leer nachtanken
        self.assertEqual(route[1]["body_names"], ["Tank 300 t (-200 t)", "Zwischenziel"])
        self.assertEqual(route[2]["body_names"], ["Tank 0 t (-300 t)", "auf 1000 t nachtanken"])
        self.assertIn("Tritium fuer die Route: 650 t (Tank 500 t: fehlen 150 t)", log.out)
        self.assertTrue(any("Benoetigtes Tritium" in m and "600 t" in m for m in log.out))

    def test_eingaben_pruefen(self):
        for dests, carrier in ((["  "], {"used": 0, "fuel": 100}),
                               (["B"], {"used": 30000, "fuel": 100}),
                               (["B"], {"used": 0, "fuel": 1500}),
                               (["B"], {"kind": "zeppelin", "used": 0, "fuel": 1})):
            with self.assertRaises(core.ExobioError):
                core.spansh_carrier_route("A", dests, carrier, call=FakeCarrier(), pause=0,
                                          log=Log())

    def test_unbekanntes_ziel(self):
        fake = FakeCarrier(error="Could not find destination system")
        with self.assertRaises(core.SpanshUnknownSystem) as cm:
            core.spansh_carrier_route("A", ["Testsystem Gibtsnicht"], {"used": 0, "fuel": 1},
                                      call=fake, pause=0, log=Log())
        self.assertEqual(cm.exception.which, "destination")
        self.assertIn("Zielsystem ist Spansh nicht bekannt", str(cm.exception))


class RouteMapDataTest(unittest.TestCase):
    def test_match_route_coords(self):
        rows = [{"name": "Testsystem A"}, {"name": "Testsystem B"}, {"name": "Testsystem C"}]
        data = {"systems": [{"name": "testsystem b", "x": 1, "y": 2, "z": 3},
                            {"name": "Testsystem A", "x": "0.5", "y": 0, "z": -1},
                            {"name": "Testsystem C", "x": None, "y": 0, "z": 0}]}
        self.assertEqual(core.match_route_coords(rows, data),
                         [(0.5, 0.0, -1.0), (1.0, 2.0, 3.0), None])
        self.assertEqual(core.match_route_coords(rows, None), [None, None, None])

    def test_round_trip_with_route_file(self):
        route = [{"name": "Testsystem A", "bodies": 0, "body_names": [], "x": 0, "y": 0, "z": 0},
                 {"name": "Testsystem B", "bodies": 2, "body_names": ["1", "2"],
                  "x": 10, "y": 0, "z": 5}]
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "route.csv")
            core.write_route(out, route)
            core.write_route_coords(core.coords_path_for(out), route)
            rows = core.read_route(out)
            xyz = core.match_route_coords(rows, core.load_route_coords(core.coords_path_for(out)))
            self.assertEqual(xyz, [(0.0, 0.0, 0.0), (10.0, 0.0, 5.0)])

    def test_nice_length(self):
        self.assertEqual(core.nice_length(0), 0)
        self.assertEqual(core.nice_length(7.3), 5)
        self.assertEqual(core.nice_length(180), 100)
        self.assertEqual(core.nice_length(260), 200)
        self.assertEqual(core.nice_length(1), 1)
        self.assertAlmostEqual(core.nice_length(0.03), 0.02)


class SurfaceNavTest(unittest.TestCase):
    R = 1_000_000.0  # erfundener Planetenradius in m

    def test_bearing_cardinal(self):
        self.assertAlmostEqual(core.bearing_deg(0, 0, 1, 0), 0.0)
        self.assertAlmostEqual(core.bearing_deg(0, 0, 0, 1), 90.0)
        self.assertAlmostEqual(core.bearing_deg(0, 0, -1, 0), 180.0)
        self.assertAlmostEqual(core.bearing_deg(0, 0, 0, -1), 270.0)

    def test_distance(self):
        quarter = core.surface_distance(0, 0, 0, 90, self.R)
        self.assertAlmostEqual(quarter, self.R * 3.141592653589793 / 2, places=3)
        self.assertAlmostEqual(core.surface_distance(10, 20, 10, 20, self.R), 0.0)
        # ueber die Datumsgrenze: 179 -> -179 sind 2 Grad, nicht 358
        self.assertAlmostEqual(core.surface_distance(0, 179, 0, -179, self.R),
                               core.surface_distance(0, 0, 0, 2, self.R), places=3)

    def test_turn_angle(self):
        self.assertEqual(core.turn_angle(90, 0), 90)
        self.assertEqual(core.turn_angle(0, 90), -90)
        self.assertEqual(core.turn_angle(10, 350), 20)
        self.assertEqual(core.turn_angle(350, 10), -20)

    def test_parse_latlon(self):
        self.assertEqual(core.parse_latlon("-12.3456, 45.6789"), (-12.3456, 45.6789))
        self.assertEqual(core.parse_latlon("-12,3456 45,6789"), (-12.3456, 45.6789))
        self.assertEqual(core.parse_latlon("  3.746   78.68 "), (3.746, 78.68))
        self.assertEqual(core.parse_latlon("-1.9216 / -145.70"), (-1.9216, -145.7))
        for bad in ("", "12", "1 2 3", "95, 10", "10, 181"):
            with self.assertRaises(core.ExobioError):
                core.parse_latlon(bad)

    def test_norm_body(self):
        self.assertEqual(core.norm_body("Testsystem AB-C d1-2 C1A"),
                         core.norm_body("Testsystem AB-C d1-2 C 1 a"))
        self.assertTrue(all(s["body"] and s["name"] for s in core.BUILTIN_SPOTS))

    def test_surface_position_and_status_file(self):
        self.assertIsNone(core.surface_position({"Flags": 0}))  # im All, keine Breite/Laenge
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(core.read_status(d))  # Datei fehlt
            status = {"timestamp": "2026-12-08T20:00:00Z", "event": "Status",
                      "Latitude": 1.5, "Longitude": -2.5, "Heading": 45, "Altitude": 1200,
                      "BodyName": "Testsystem A 1 a", "PlanetRadius": self.R}
            Path(d, "Status.json").write_text(json.dumps(status), encoding="utf-8")
            pos = core.surface_position(core.read_status(d))
            assert pos is not None
            self.assertEqual((pos["lat"], pos["lon"], pos["heading"], pos["alt"]),
                             (1.5, -2.5, 45.0, 1200.0))
            Path(d, "Status.json").write_text("{halb geschrie", encoding="utf-8")
            self.assertIsNone(core.read_status(d))

    def test_nav_info(self):
        pos = {"body": "Testsystem A 1 a", "lat": 0.0, "lon": 0.0, "alt": 1000.0,
               "heading": 0.0, "radius": self.R}
        info = core.nav_info(pos, {"lat": 0.0, "lon": 0.1, "body": "Testsystem A 1A"})
        self.assertAlmostEqual(info["bearing"], 90.0)
        self.assertAlmostEqual(info["turn"], 90.0)
        self.assertFalse(info["other_body"])
        self.assertGreater(info["distance"], 1000)
        self.assertGreater(info["sink"], 0)
        info = core.nav_info({**pos, "heading": None, "radius": None},
                             {"lat": 1.0, "lon": 0.0, "body": "Testsystem B 2"})
        self.assertIsNone(info["turn"])
        self.assertIsNone(info["distance"])
        self.assertTrue(info["other_body"])

    def test_approach_eta(self):
        tr = core.ApproachTracker(window_s=5.0)
        self.assertIsNone(tr.eta())
        for i in range(11):  # 100 m/s aufs Ziel zu, alle 0,5 s
            tr.feed(i * 0.5, 10000 - i * 50)
        speed, eta = tr.speed(), tr.eta()
        assert speed is not None and eta is not None
        self.assertAlmostEqual(speed, 100.0)
        self.assertAlmostEqual(eta, 95.0)
        tr.reset()
        for i in range(5):  # entfernt sich -> keine Ankunftszeit
            tr.feed(i, 1000 + i * 10)
        self.assertIsNone(tr.eta())
        tr.reset()
        tr.feed(0, 500)
        tr.feed(0.5, 400)  # zu kurz gemessen
        self.assertIsNone(tr.eta())

    def test_formats(self):
        self.assertEqual(core.fmt_distance(850), "850 m")
        self.assertEqual(core.fmt_distance(1234), "1.23 km")
        self.assertEqual(core.fmt_distance(123456), "123.5 km")
        self.assertEqual(core.fmt_duration(83), "1:23")
        self.assertEqual(core.fmt_duration(3725), "1:02:05")


if __name__ == "__main__":
    unittest.main()


class FakeGitHub:
    """Erfundenes Repository auf GitHub: Commit, Dateibaum und ZIP."""

    def __init__(self, files, corrupt=None):
        self.files, self.corrupt, self.urls = files, corrupt, []

    def __call__(self, url, timeout=30):
        self.urls.append(url)
        if url.endswith("/commits/HEAD"):
            return json.dumps({"sha": "abc123", "commit": {
                "committer": {"date": "2030-01-02T10:00:00Z"},
                "message": "Neue Funktion\n\nDetails", "tree": {"sha": "tree1"}}}).encode()
        if "/git/trees/tree1" in url:
            return json.dumps({"tree": [
                {"path": p, "type": "blob", "sha": core.git_blob_sha(d)}
                for p, d in self.files.items()] + [{"path": "tests", "type": "tree"}]}).encode()
        if url.endswith("/zip/abc123"):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for p, d in self.files.items():
                    z.writestr("repo-abc123/" + p, self.corrupt if p == "gui.py" and
                               self.corrupt else d)
            return buf.getvalue()
        raise AssertionError(url)


class UpdateTest(unittest.TestCase):
    FILES = {"gui.py": b"print('neu')\n", "exobio_core.py": b"x = 1\n",
             "gui.bat": b"@echo off\nstart gui\n", "tests/test_neu.py": b"pass\n",
             ".claude/hooks/x.py": b"dev\n", "../boese.py": b"nein\n"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "gui.py").write_bytes(b"print('alt')\r\n")
        (self.dir / "exobio_core.py").write_bytes(b"x = 1\r\n")  # gleich, nur CRLF
        (self.dir / "gui.bat").write_bytes(b"@echo off\r\nstart gui\r\n")
        (self.dir / "gui_settings.json").write_text("{}", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_suchen_und_einspielen(self):
        gh = FakeGitHub(self.FILES)
        info = core.check_update(self.dir, get=gh)
        self.assertEqual((info["status"], info["sha"], info["message"]),
                         ("update", "abc123", "Neue Funktion"))
        self.assertEqual(sorted(f["path"] for f in info["files"]),
                         ["gui.py", "tests/test_neu.py"])  # CRLF zaehlt nicht als Aenderung
        log = Log()
        done = core.apply_update(self.dir, info, get=gh, log=log)
        self.assertEqual(done, ["gui.py", "tests/test_neu.py"])
        self.assertEqual((self.dir / "gui.py").read_bytes(), b"print('neu')\n")
        self.assertTrue((self.dir / "tests" / "test_neu.py").is_file())
        self.assertFalse((self.dir / ".claude").exists())
        self.assertFalse((self.dir.parent / "boese.py").exists())
        self.assertEqual((self.dir / "gui_settings.json").read_text(encoding="utf-8"), "{}")
        self.assertEqual(list(self.dir.glob("*.update")), [])
        self.assertIn("02.01.2030", log.out[0])
        self.assertEqual(core.check_update(self.dir, get=gh)["status"], "current")

    def test_bat_mit_crlf(self):
        files = dict(self.FILES, **{"gui.bat": b"@echo off\nstart neu\n"})
        gh = FakeGitHub(files)
        core.apply_update(self.dir, core.check_update(self.dir, get=gh), get=gh, log=Log())
        self.assertEqual((self.dir / "gui.bat").read_bytes(), b"@echo off\r\nstart neu\r\n")

    def test_falsche_pruefsumme_aendert_nichts(self):
        gh = FakeGitHub(self.FILES, corrupt=b"print('manipuliert')\n")
        info = core.check_update(self.dir, get=gh)
        with self.assertRaises(core.ExobioError) as cm:
            core.apply_update(self.dir, info, get=gh, log=Log())
        self.assertIn("Pruefsumme", str(cm.exception))
        self.assertEqual((self.dir / "gui.py").read_bytes(), b"print('alt')\r\n")
        self.assertFalse((self.dir / "tests").exists())

    def test_git_arbeitskopie(self):
        (self.dir / ".git").mkdir()
        gh = FakeGitHub(self.FILES)
        self.assertEqual(core.check_update(self.dir, get=gh)["status"], "dev")
        self.assertEqual(gh.urls, [])  # fragt GitHub gar nicht erst
        with self.assertRaises(core.ExobioError):
            core.apply_update(self.dir, {"sha": "abc123", "files": [{"path": "gui.py"}]},
                              get=gh, log=Log())

    def test_git_pruefsumme(self):
        # wie "git hash-object": leere Datei
        self.assertEqual(core.git_blob_sha(b""), "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391")
