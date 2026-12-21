"""Turn sampled power traces into energy over a time window.

Wall plug: instantaneous watts at ~1 Hz -> trapezoidal integral, clipped to the
window. powermetrics: each sample is average power over the `elapsed_ns` interval
ending at its timestamp -> sum of power x overlap with the window.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


@dataclass
class WindowEnergy:
    joules: float
    seconds: float
    n_samples: int

    @property
    def mean_watts(self) -> float:
        return self.joules / self.seconds if self.seconds else float("nan")


def _interp(t: float, t0: float, v0: float, t1: float, v1: float) -> float:
    return v0 if t1 == t0 else v0 + (v1 - v0) * (t - t0) / (t1 - t0)


def integrate_instantaneous(samples: list[dict], key: str, start: float, end: float) -> WindowEnergy:
    """Trapezoid integral of samples[key] (W) over [start, end]. Needs a sample at or
    before `start` and at or after `end`, otherwise raises (window not covered)."""
    pts = sorted((s["t"], float(s[key])) for s in samples if s.get(key) is not None)
    if not pts or pts[0][0] > start or pts[-1][0] < end:
        raise ValueError(f"power trace does not cover window [{start:.2f}, {end:.2f}]")
    inside = [(t, v) for t, v in pts if start < t < end]
    before = max((p for p in pts if p[0] <= start), key=lambda p: p[0])
    after = min((p for p in pts if p[0] >= end), key=lambda p: p[0])
    nxt = inside[0] if inside else after
    prv = inside[-1] if inside else before
    edge = [(start, _interp(start, *before, *nxt)), *inside, (end, _interp(end, *prv, *after))]
    j = sum((t1 - t0) * (v0 + v1) / 2 for (t0, v0), (t1, v1) in zip(edge, edge[1:]))
    return WindowEnergy(j, end - start, len(inside))


def integrate_interval_avg(samples: list[dict], key_mw: str, start: float, end: float) -> WindowEnergy:
    """For powermetrics: each sample = mean mW over (t - elapsed, t]."""
    j = 0.0
    covered = 0.0
    n = 0
    for s in samples:
        if s.get(key_mw) is None or not s.get("elapsed_ns"):
            continue
        t1 = s["t"]
        t0 = t1 - s["elapsed_ns"] / 1e9
        ov = min(t1, end) - max(t0, start)
        if ov > 0:
            j += s[key_mw] / 1000.0 * ov
            covered += ov
            n += 1
    if covered < 0.95 * (end - start):
        raise ValueError(f"powermetrics covers only {covered:.1f}s of {end - start:.1f}s window")
    return WindowEnergy(j, end - start, n)


def battery_moved(samples: list[dict], start: float, end: float, max_abs_ma: int = 50) -> bool:
    """True if the battery charged/discharged during the window (D1 exclusion rule)."""
    for s in samples:
        if start <= s["t"] <= end and "error" not in s:
            if s.get("is_charging") or not s.get("external_connected", True):
                return True
            ma = s.get("instant_ma", s.get("amperage_ma", 0)) or 0
            if abs(ma) > max_abs_ma:
                return True
    return False
