"""Summarise the latency CSV(s) exported by the web client ("Export latency CSV").

Usage:  python bench/summarize_latency.py person-c-latency.csv [more.csv ...]
Prints, per condition (NEAR AP / FAR AP): n, mean, median, p95, max in ms,
as a Markdown table that can be pasted into the report.
"""
import csv
import statistics
import sys
from collections import defaultdict


def p95(xs):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))]


def main(paths):
    by = defaultdict(list)
    for path in paths:
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                try:
                    by[row["condition"].strip()].append(float(row["latency_ms"]))
                except (KeyError, ValueError):
                    continue
    if not by:
        print("no data rows found")
        return 1
    print("| Condition | n | Mean (ms) | Median (ms) | p95 (ms) | Max (ms) |")
    print("|---|---|---|---|---|---|")
    for cond in sorted(by):
        xs = by[cond]
        print(f"| {cond} | {len(xs)} | {statistics.mean(xs):.1f} | "
              f"{statistics.median(xs):.1f} | {p95(xs):.1f} | {max(xs):.1f} |")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1:]))
