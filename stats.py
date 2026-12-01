#!/usr/bin/env python3
"""
Elite Dangerous Exobiologie-Statistik aus den Journal-Dateien.

Liest pro Spielsession (= Journal-Datei):
- Dauer, Spruenge, geflogene Distanz
- abgeschlossene Proben (ScanOrganic/Analyse) pro Spezies
- Proben pro Stunde
- Verkaeufe (SellOrganicData) mit exakter Basis/Bonus-Aufschluesselung
Die Logik steckt in exobio_core.py (collect_stats); diese Datei ist nur die Ausgabe.

Usage:
    python stats.py            # letzte 7 Tage
    python stats.py --days 30  # laengerer Zeitraum
"""

import argparse
import sys

from exobio_core import ExobioError, collect_stats, fmt_cr, parse_ts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7,
                    help="Zeitraum in Tagen rueckwirkend (default 7)")
    args = ap.parse_args()

    try:
        result = collect_stats(days=args.days)
    except ExobioError as e:
        print(f"FEHLER: {e}", file=sys.stderr)
        sys.exit(1)

    for s in result["sessions"]:
        hours = s["hours"]
        n_samples = s["n_samples"]
        print(f"\n=== Session {s['start'].strftime('%d.%m.%Y %H:%M')} UTC "
              f"(aktiv {hours:.1f} h von {s['span_h']:.1f} h) ===")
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

    sessions = result["sessions"]
    t = result["totals"]
    if not sessions:
        print(f"Keine Sessions mit Aktivitaet in den letzten {args.days} Tagen.")
        return

    n = t["n_samples"]
    print(f"\n===== SUMME ({args.days} Tage, {len(sessions)} Sessions, "
          f"{t['active_h']:.1f} h) =====")
    print(f"Spruenge: {t['jumps']} | Distanz: {t['distance']:.0f} ly")
    if n:
        print(f"Proben: {n}  ->  {n / t['active_h']:.1f} Proben/h ueber alles")
    if t["entries"]:
        print(f"Verkauft: {t['entries']} Eintraege | Basis {fmt_cr(t['base'])} | "
              f"Bonus {fmt_cr(t['bonus'])} | Gesamt {fmt_cr(t['base'] + t['bonus'])}")
        print(f"Credits/h (Sammelzeit): "
              f"{fmt_cr(int((t['base'] + t['bonus']) / t['active_h']))}")


if __name__ == "__main__":
    main()
