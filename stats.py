#!/usr/bin/env python3
"""
Elite Dangerous Exobiologie-Statistik aus den Journal-Dateien.

Liest pro Spielsession (= Journal-Datei):
- Dauer, Spruenge, geflogene Distanz
- abgeschlossene Proben (ScanOrganic/Analyse) pro Spezies
- Proben pro Stunde
- Verkaeufe (SellOrganicData) mit exakter Basis/Bonus-Aufschluesselung

Usage:
    python stats.py            # letzte 7 Tage
    python stats.py --days 30  # laengerer Zeitraum
"""

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

AFK_CAP_S = 600  # Luecken ueber 10 min gelten als AFK und zaehlen nur 10 min


def journal_dir():
    override = os.environ.get("ED_JOURNAL_DIR")
    if override:
        return Path(override)
    return Path.home() / "Saved Games" / "Frontier Developments" / "Elite Dangerous"


def parse_ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7,
                    help="Zeitraum in Tagen rueckwirkend (default 7)")
    args = ap.parse_args()

    base = journal_dir()
    if not base.is_dir():
        print(f"FEHLER: Journal-Verzeichnis nicht gefunden: {base}", file=sys.stderr)
        sys.exit(1)

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    files = sorted(base.glob("Journal.*.log"), key=lambda p: p.stat().st_mtime)

    total_samples = Counter()
    total_active_h = 0.0
    total_jumps = 0
    total_dist = 0.0
    total_base = total_bonus = total_entries = 0
    sessions_shown = 0

    for jf in files:
        if datetime.fromtimestamp(jf.stat().st_mtime, tz=timezone.utc) < cutoff:
            continue
        s = analyze_file(jf)
        if s is None or (not s["completed"] and not s["sales"] and s["jumps"] == 0):
            continue
        sessions_shown += 1

        span_h = max((s["end"] - s["start"]).total_seconds() / 3600, 0.01)
        hours = max(s["active_h"], 0.01)
        n_samples = sum(s["completed"].values())
        print(f"\n=== Session {s['start'].strftime('%d.%m.%Y %H:%M')} UTC "
              f"(aktiv {hours:.1f} h von {span_h:.1f} h) ===")
        print(f"Spruenge: {s['jumps']} | Distanz: {s['distance']:.0f} ly")
        if n_samples:
            print(f"Abgeschlossene Proben: {n_samples} "
                  f"in {s['systems']} Systemen  ->  {n_samples / hours:.1f} Proben/h")
            for sp, cnt in s["completed"].most_common():
                print(f"    {sp}: {cnt}")
        for ts, entries, b, bo in s["sales"]:
            print(f"VERKAUF {parse_ts(ts).strftime('%d.%m. %H:%M')} UTC: "
                  f"{entries} Eintraege | Basis {fmt_cr(b)} | "
                  f"Bonus {fmt_cr(bo)} | Gesamt {fmt_cr(b + bo)}")

        total_samples += s["completed"]
        total_active_h += hours
        total_jumps += s["jumps"]
        total_dist += s["distance"]
        for _, entries, b, bo in s["sales"]:
            total_entries += entries
            total_base += b
            total_bonus += bo

    if sessions_shown == 0:
        print(f"Keine Sessions mit Aktivitaet in den letzten {args.days} Tagen.")
        return

    n = sum(total_samples.values())
    print(f"\n===== SUMME ({args.days} Tage, {sessions_shown} Sessions, "
          f"{total_active_h:.1f} h) =====")
    print(f"Spruenge: {total_jumps} | Distanz: {total_dist:.0f} ly")
    if n:
        print(f"Proben: {n}  ->  {n / total_active_h:.1f} Proben/h ueber alles")
    if total_entries:
        print(f"Verkauft: {total_entries} Eintraege | Basis {fmt_cr(total_base)} | "
              f"Bonus {fmt_cr(total_bonus)} | Gesamt {fmt_cr(total_base + total_bonus)}")
        print(f"Credits/h (Sammelzeit): {fmt_cr(int((total_base + total_bonus) / total_active_h))}")


if __name__ == "__main__":
    main()
