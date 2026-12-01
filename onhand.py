#!/usr/bin/env python3
"""
Elite Dangerous: Welche Exobiologie-Proben habe ich gerade dabei?

Liest ALLE Journal-Dateien in zeitlicher Reihenfolge und fuehrt eine Liste:
- ScanOrganic mit ScanType "Analyse"  -> Probe fertig, kommt dazu
- SellOrganicData                     -> verkaufte Proben fallen raus
- Died                                -> alles weg (Proben gehen beim Tod verloren)
Getrennt pro Commander (Hauptaccount und Alt-Account mischen sich nicht).

Ausgabe: Anzahl pro Art/Variante, Liste mit Uhrzeit (Ortszeit) und Koerper,
plus eine evtl. angefangene Probe (1/3 oder 2/3).

Usage:
    Doppelklick auf onhand.py oder onhand.bat  -> Fenster bleibt offen bis Enter
    python onhand.py --no-pause                 -> ohne Warten (fuer Terminal/Skripte)

Journal-Ordner wird automatisch gefunden; abweichend per Umgebungsvariable
ED_JOURNAL_DIR.
"""

import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


def journal_dir():
    override = os.environ.get("ED_JOURNAL_DIR")
    if override:
        return Path(override)
    return Path.home() / "Saved Games" / "Frontier Developments" / "Elite Dangerous"


def local_time(ts):
    """Journal-Zeitstempel (UTC) -> Ortszeit des Rechners."""
    dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return dt.astimezone()


def short_variant(ev):
    """'Stratum Tectonicas - Green' -> 'Green'."""
    v = ev.get("Variant_Localised") or ""
    return v.rsplit(" - ", 1)[-1] if " - " in v else v


def read_events(base):
    # Dateiname enthaelt den Startzeitpunkt -> alphabetisch = chronologisch
    for path in sorted(base.glob("Journal.*.log")):
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue


def main():
    base = journal_dir()
    if not base.is_dir():
        print(f"FEHLER: Journal-Ordner nicht gefunden: {base}", file=sys.stderr)
        sys.exit(1)

    held = defaultdict(list)     # Commander -> Liste fertiger, unverkaufter Proben
    partial = {}                 # Commander -> angefangene Probe oder None
    system_names = {}            # SystemAddress -> Systemname
    body_names = {}              # (SystemAddress, BodyID) -> Koerpername
    cmdr = "?"
    last_ts = None

    for ev in read_events(base):
        etype = ev.get("event")
        last_ts = ev.get("timestamp", last_ts)

        if etype == "Commander":
            cmdr = ev.get("Name", "?")

        elif etype in ("FSDJump", "Location", "CarrierJump") and "SystemAddress" in ev:
            system_names[ev["SystemAddress"]] = ev.get("StarSystem")

        elif etype in ("ApproachBody", "Touchdown", "Scan") and "BodyID" in ev:
            name = ev.get("Body") or ev.get("BodyName")
            if name:
                body_names[(ev.get("SystemAddress"), ev["BodyID"])] = name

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
                held[cmdr].append(sample)
                partial[cmdr] = None
            else:
                partial[cmdr] = sample

        elif etype == "SellOrganicData":
            for sold in ev.get("BioData", []):
                lst = held[cmdr]
                # aelteste passende Probe entfernen (Variante, sonst Spezies)
                for i, s in enumerate(lst):
                    if (sold.get("Variant") and s["variant"] == sold["Variant"]) or \
                       (not sold.get("Variant") and s["species"] == sold.get("Species")):
                        del lst[i]
                        break

        elif etype == "Died":
            held[cmdr] = []
            partial[cmdr] = None

    samples = held[cmdr]

    def where(s):
        sysaddr, body_id = s["where"]
        return (body_names.get(s["where"])
                or f"{system_names.get(sysaddr, sysaddr)} (Body {body_id})")

    print(f"Commander: {cmdr}")
    if last_ts:
        print(f"Letzter Journal-Eintrag: {local_time(last_ts):%d.%m.%Y %H:%M}")
    print()
    print(f"PROBEN DABEI (fertig analysiert, nicht verkauft): {len(samples)}")

    if samples:
        print()
        print("Nach Art:")
        counts = Counter((s["species_name"], s["variant_name"]) for s in samples)
        for (sp, var), n in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
            print(f"  {n:>3}x  {sp} ({var})")

        print()
        print("Nach Uhrzeit:")
        for s in samples:
            t = local_time(s["ts"])
            print(f"  {t:%d.%m. %H:%M}  {s['species_name']:<26} "
                  f"{s['variant_name']:<12} {where(s)}")

    p = partial.get(cmdr)
    print()
    if p:
        stage = {"Log": "1/3", "Sample": "2/3"}.get(p["step"], p["step"])
        print(f"Angefangen: {p['species_name']} ({p['variant_name']}) {stage}, "
              f"{where(p)}, seit {local_time(p['ts']):%H:%M}")
    else:
        print("Angefangen: keine")


if __name__ == "__main__":
    try:
        main()
    finally:
        # Bei Doppelklick schliesst Windows das Fenster sonst sofort.
        # Steht auch bei Fehlern, damit die Fehlermeldung lesbar bleibt.
        if "--no-pause" not in sys.argv and sys.stdin and sys.stdin.isatty():
            input("\nEnter druecken zum Schliessen ...")
