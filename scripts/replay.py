"""Replay a daily AquaWiz CSV without assigning daily values to hourly intervals."""
import argparse
import csv
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components/riffwaechter"))
from core import evaluate, sample_time


def replay(path):
    state = {}
    counts = Counter()
    groups = {}
    with path.open(encoding="utf-8-sig") as source:
        for record in csv.DictReader(source):
            stamp = record["Date"]
            when = sample_time(stamp, "Europe/Berlin", hourly=False)
            point = dict(t=when, history=True, kh=float(record["KH"]),
                         ph=float(record["pH"]), flags=["Tagesexport"])
            if not evaluate(state, point, {}):
                raise ValueError(f"Ungeordnete oder doppelte Probe {stamp}")
            counts[state["bio"]] += 1
            groups.setdefault(datetime.fromisoformat(stamp).strftime("%Y-%m"), []).append(
                (point["kh"], point["ph"], float(record["Dosing(ml)"])))
    print("Monat, Anzahl, Median KH, Median Original-pH, Median Dosierwert (ml)")
    for month, rows in groups.items():
        print(month, len(rows), *(round(median(col), 4) for col in zip(*rows)))
    print("Stufen:", dict(counts))
    if any(r["learn_rate"] or r["learn_ph"] or r["rate"] is not None
           for r in state["hours"]) or set(counts) != {"Lernphase"}:
        raise AssertionError("Tagesexport führte zu unzulässiger Stundenbewertung")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("csv", type=Path)
    replay(parser.parse_args().csv)
