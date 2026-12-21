"""Aggregate block results into a tidy CSV and a median/IQR summary.

Exclusions are reported, never silent: a phase is excluded if the battery moved
(D1), the wall trace has a gap, or any request errored. Thermal pressure other
than Nominal is flagged but kept.
"""
from __future__ import annotations

import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path

COLS = ["block", "engine", "label", "size_b", "quant", "repeat", "session", "phase", "concurrency",
        "tokens", "seconds", "tokens_per_s", "wall_j", "tokens_per_j_wall", "pm_combined_j",
        "tokens_per_j_pm", "wall_minus_pm_w", "idle_before_w", "idle_after_w", "median_ttft_s",
        "thermal_pressure", "excluded"]


def rows(run_dir: Path):
    for p in sorted((run_dir / "results").glob("*.json")):
        if p.name.endswith(".failed.json"):
            continue
        r = json.loads(p.read_text())
        w = r.get("windows", {})
        for ph in r.get("phases", []):
            why = []
            if ph.get("battery_moved"):
                why.append("battery")
            if "wall_error" in ph:
                why.append("wall_gap")
            if ph.get("n_errors"):
                why.append("request_errors")
            gap = None
            if ph.get("wall_mean_w") is not None and ph.get("pm_combined_j") is not None:
                gap = ph["wall_mean_w"] - ph["pm_combined_j"] / ph["seconds"]
            yield {
                "block": r["id"], "engine": r["engine"], "label": r["label"], "size_b": r.get("size_b"),
                "quant": r.get("quant"), "repeat": r["repeat"], "session": r["session"],
                "phase": ph["phase"], "concurrency": ph["concurrency"], "tokens": ph["tokens"],
                "seconds": ph["seconds"], "tokens_per_s": ph.get("tokens_per_s"),
                "wall_j": ph.get("wall_j"), "tokens_per_j_wall": ph.get("tokens_per_j_wall"),
                "pm_combined_j": ph.get("pm_combined_j"), "tokens_per_j_pm": ph.get("tokens_per_j_pm"),
                "wall_minus_pm_w": gap,
                "idle_before_w": w.get("idle_before", {}).get("wall_mean_w"),
                "idle_after_w": w.get("idle_after", {}).get("wall_mean_w"),
                "median_ttft_s": ph.get("median_ttft_s"),
                "thermal_pressure": "|".join(ph.get("thermal_pressure", [])),
                "excluded": "|".join(why),
            }


def _q(xs, q):
    xs = sorted(xs)
    if len(xs) == 1:
        return xs[0]
    return statistics.quantiles(xs, n=4, method="inclusive")[q]


def main(run_dir: Path) -> None:
    all_rows = list(rows(run_dir))
    with (run_dir / "phases.csv").open("w", newline="") as f:
        wtr = csv.DictWriter(f, COLS)
        wtr.writeheader()
        wtr.writerows(all_rows)
    groups = defaultdict(list)
    for r in all_rows:
        groups[(r["engine"], r["label"], r["phase"], r["concurrency"])].append(r)
    print("engine,label,phase,conc,n_kept,n_excluded,tok_per_J_wall_median,q1,q3,tok_per_J_pm_median,wall_minus_pm_W_median")
    for k, rs in sorted(groups.items()):
        kept = [r for r in rs if not r["excluded"] and r["tokens_per_j_wall"]]
        tw = [r["tokens_per_j_wall"] for r in kept]
        tp = [r["tokens_per_j_pm"] for r in kept if r["tokens_per_j_pm"]]
        gp = [r["wall_minus_pm_w"] for r in kept if r["wall_minus_pm_w"] is not None]
        fmt = lambda v: f"{v:.3f}" if v is not None else ""
        print(",".join(map(str, [*k, len(kept), len(rs) - len(kept),
                                 fmt(statistics.median(tw)) if tw else "", fmt(_q(tw, 0)) if tw else "",
                                 fmt(_q(tw, 2)) if tw else "", fmt(statistics.median(tp)) if tp else "",
                                 fmt(statistics.median(gp)) if gp else ""])))


if __name__ == "__main__":
    import sys
    main(Path(sys.argv[1]))
