#!/usr/bin/env python3
"""
Elite Dangerous: Welche Exobiologie-Proben habe ich gerade dabei?

Liest ALLE Journal-Dateien in zeitlicher Reihenfolge und fuehrt eine Liste:
- ScanOrganic mit ScanType "Analyse"  -> Probe fertig, kommt dazu
- SellOrganicData                     -> verkaufte Proben fallen raus
- Died                                -> alles weg (Proben gehen beim Tod verloren)
Getrennt pro Commander (Hauptaccount und Alt-Account mischen sich nicht).
Die Logik steckt in exobio_core.py (OnhandTracker); diese Datei ist nur die Ausgabe.

Ausgabe: Anzahl pro Art/Variante, Liste mit Uhrzeit (Ortszeit) und Koerper,
plus eine evtl. angefangene Probe (1/3 oder 2/3).

Usage:
    Doppelklick auf onhand.py oder onhand.bat  -> Fenster bleibt offen bis Enter
    python onhand.py --no-pause                 -> ohne Warten (fuer Terminal/Skripte)

Journal-Ordner wird automatisch gefunden; abweichend per Umgebungsvariable
ED_JOURNAL_DIR.
"""

import sys

from exobio_core import SCAN_STAGE, ExobioError, compute_onhand, local_time


def main():
    try:
        tracker = compute_onhand()
    except ExobioError as e:
        print(f"FEHLER: {e}", file=sys.stderr)
        sys.exit(1)

    samples = tracker.samples()

    print(f"Commander: {tracker.cmdr}")
    if tracker.last_ts:
        print(f"Letzter Journal-Eintrag: {local_time(tracker.last_ts):%d.%m.%Y %H:%M}")
    print()
    print(f"PROBEN DABEI (fertig analysiert, nicht verkauft): {len(samples)}")

    if samples:
        print()
        print("Nach Art:")
        for (sp, var), n in tracker.counts():
            print(f"  {n:>3}x  {sp} ({var})")

        print()
        print("Nach Uhrzeit:")
        for s in samples:
            t = local_time(s["ts"])
            print(f"  {t:%d.%m. %H:%M}  {s['species_name']:<26} "
                  f"{s['variant_name']:<12} {tracker.where(s)}")

    p = tracker.partial_sample()
    print()
    if p:
        stage = SCAN_STAGE.get(p["step"], p["step"])
        print(f"Angefangen: {p['species_name']} ({p['variant_name']}) {stage}, "
              f"{tracker.where(p)}, seit {local_time(p['ts']):%H:%M}")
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
