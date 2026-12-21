"""Aggregate block results into tidy CSVs and summaries.

1. points.csv: one row per (block, load point), with explicit exclusions.
2. Per-point summary: median and IQR across repeats.
3. Prefill/decode split (D5): per block, fit energy per request at
   concurrency 1 as  E = a + b*ISL + c*OSL  over the input and output sweeps.
   b = J per input token, c = J per output token -> tokens/J = 1/b, 1/c.
   This is a linear approximation: attention cost grows with context, so the
   residuals are reported as well.

Exclusions are reported, never silent: battery moved (D1), wall-trace gap,
request errors, or outputs shorter than requested.
"""
from __future__ import annotations

import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path

COLS = ["block", "engine", "label", "size_b", "quant", "repeat", "session", "isl", "osl", "concurrency",
        "n_requests", "prompt_tokens", "completion_tokens", "seconds", "output_tokens_per_s",
        "wall_j", "j_per_request_wall", "output_tokens_per_j_wall", "total_tokens_per_j_wall",
        "pm_combined_j", "j_per_request_pm", "output_tokens_per_j_pm", "wall_minus_pm_w",
        "idle_before_w", "idle_after_w", "median_ttft_s", "thermal_pressure", "excluded"]


def load_blocks(run_dir: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((run_dir / "results").glob("*.json"))
            if not p.name.endswith(".failed.json")]


def rows(blocks: list[dict]):
    for r in blocks:
        w = r.get("windows", {})
        for ph in r.get("points", []):
            why = []
            if ph.get("battery_moved"):
                why.append("battery")
            if "wall_error" in ph:
                why.append("wall_gap")
            if ph.get("n_errors"):
                why.append("request_errors")
            if ph.get("short_outputs") and r.get("forced_length", True):
                why.append("short_outputs")
            gap = None
            if ph.get("wall_mean_w") is not None and ph.get("pm_combined_j") is not None:
                gap = ph["wall_mean_w"] - ph["pm_combined_j"] / ph["seconds"]
            row = {k: ph.get(k) for k in COLS}
            row.update({
                "block": r["id"], "engine": r["engine"], "label": r["label"], "size_b": r.get("size_b"),
                "quant": r.get("quant"), "repeat": r["repeat"], "session": r["session"],
                "wall_minus_pm_w": gap,
                "idle_before_w": w.get("idle_before", {}).get("wall_mean_w"),
                "idle_after_w": w.get("idle_after", {}).get("wall_mean_w"),
                "thermal_pressure": "|".join(ph.get("thermal_pressure", [])),
                "excluded": "|".join(why),
            })
            yield row


def _solve3(A, y):
    """Least squares for 3 params via normal equations (no numpy dependency)."""
    n = 3
    M = [[sum(a[i] * a[j] for a in A) for j in range(n)] for i in range(n)]
    v = [sum(a[i] * yy for a, yy in zip(A, y)) for i in range(n)]
    for c in range(n):  # Gauss-Jordan
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p], v[c], v[p] = M[p], M[c], v[p], v[c]
        if abs(M[c][c]) < 1e-12:
            raise ValueError("singular design: need >=2 distinct ISL and OSL values")
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                M[r] = [a - f * b for a, b in zip(M[r], M[c])]
                v[r] -= f * v[c]
    return [v[i] / M[i][i] for i in range(n)]


def split_prefill_decode(block_rows: list[dict], key: str = "j_per_request_wall") -> dict | None:
    pts = [r for r in block_rows if r["concurrency"] == 1 and not r["excluded"] and r.get(key)]
    if len(pts) < 4:
        return None
    A = [(1.0, float(r["isl"]), float(r["osl"])) for r in pts]
    y = [float(r[key]) for r in pts]
    try:
        a, b, c = _solve3(A, y)
    except ValueError:
        return None
    resid = [yy - (a + b * x[1] + c * x[2]) for x, yy in zip(A, y)]
    return {"fixed_j": a, "j_per_input_token": b, "j_per_output_token": c,
            "input_tokens_per_j": 1 / b if b > 0 else None,
            "output_tokens_per_j": 1 / c if c > 0 else None,
            "max_abs_resid_pct": max(abs(e) / yy for e, yy in zip(resid, y)) * 100}


def _iqr(xs):
    xs = sorted(xs)
    if len(xs) < 2:
        return xs[0], xs[0]
    q = statistics.quantiles(xs, n=4, method="inclusive")
    return q[0], q[2]


def main(run_dir: Path) -> None:
    blocks = load_blocks(run_dir)
    all_rows = list(rows(blocks))
    with (run_dir / "points.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, COLS)
        w.writeheader()
        w.writerows(all_rows)

    fmt = lambda v: "" if v is None else f"{v:.4g}"
    groups = defaultdict(list)
    for r in all_rows:
        groups[(r["engine"], r["label"], r["isl"], r["osl"], r["concurrency"])].append(r)
    print("## per point: engine,label,isl,osl,conc,n_kept,n_excluded,out_tok_per_J_wall_median,q1,q3,"
          "out_tok_per_J_pm_median,wall_minus_pm_W_median")
    for k, rs in sorted(groups.items()):
        kept = [r for r in rs if not r["excluded"] and r["output_tokens_per_j_wall"]]
        tw = [r["output_tokens_per_j_wall"] for r in kept]
        tp = [r["output_tokens_per_j_pm"] for r in kept if r["output_tokens_per_j_pm"]]
        gp = [r["wall_minus_pm_w"] for r in kept if r["wall_minus_pm_w"] is not None]
        q1, q3 = _iqr(tw) if tw else (None, None)
        print(",".join(map(str, [*k, len(kept), len(rs) - len(kept), fmt(statistics.median(tw) if tw else None),
                                 fmt(q1), fmt(q3), fmt(statistics.median(tp) if tp else None),
                                 fmt(statistics.median(gp) if gp else None)])))

    split_rows = []
    by_block = defaultdict(list)
    for r in all_rows:
        by_block[r["block"]].append(r)
    for bid, rs in by_block.items():
        for src, key in (("wall", "j_per_request_wall"), ("pm", "j_per_request_pm")):
            s = split_prefill_decode(rs, key)
            if s:
                split_rows.append({"block": bid, "engine": rs[0]["engine"], "label": rs[0]["label"],
                                   "source": src, **s})
    if split_rows:
        with (run_dir / "prefill_decode_split.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, list(split_rows[0].keys()))
            w.writeheader()
            w.writerows(split_rows)
        print("\n## prefill/decode split (median over repeats): engine,label,source,input_tok_per_J,"
              "output_tok_per_J,n_blocks")
        sg = defaultdict(list)
        for s in split_rows:
            sg[(s["engine"], s["label"], s["source"])].append(s)
        for k, ss in sorted(sg.items()):
            it = [s["input_tokens_per_j"] for s in ss if s["input_tokens_per_j"]]
            ot = [s["output_tokens_per_j"] for s in ss if s["output_tokens_per_j"]]
            print(",".join(map(str, [*k, fmt(statistics.median(it) if it else None),
                                     fmt(statistics.median(ot) if ot else None), len(ss)])))


if __name__ == "__main__":
    import sys
    main(Path(sys.argv[1]))
