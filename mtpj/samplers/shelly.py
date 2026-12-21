"""Wall power from a Shelly Gen2+ plug over its local RPC API (no cloud).

Switch.GetStatus returns instantaneous `apower` (W) and a cumulative
`aenergy.total` (Wh). We log both: integrated `apower` gives sub-minute
resolution, the counter is an independent check on the integral.
"""
from __future__ import annotations

from pathlib import Path

import httpx

from .base import PollingSampler


def parse_status(js: dict) -> dict:
    return {
        "watts": float(js["apower"]),
        "volts": js.get("voltage"),
        "amps": js.get("current"),
        "energy_wh_total": (js.get("aenergy") or {}).get("total"),
    }


class ShellySampler(PollingSampler):
    name = "wall"

    def __init__(self, out: Path, host: str, interval_s: float = 1.0, switch_id: int = 0):
        client = httpx.Client(timeout=min(interval_s, 2.0))
        url = f"http://{host}/rpc/Switch.GetStatus?id={switch_id}"

        def read() -> dict:
            r = client.get(url)
            r.raise_for_status()
            return parse_status(r.json())

        super().__init__(out, interval_s, read)
