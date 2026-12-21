"""MacBook battery state, so runs where the battery charged or discharged can be
excluded (decision D1: on a laptop the wall meter also sees battery charging)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .base import PollingSampler

_KEYS = {
    "IsCharging": "is_charging",
    "ExternalConnected": "external_connected",
    "InstantAmperage": "instant_ma",
    "Amperage": "amperage_ma",
    "Voltage": "voltage_mv",
    "CurrentCapacity": "charge_pct",
    "Temperature": "temp_centi_c",
}


def _to_signed(v: int) -> int:
    # ioreg prints negative amperage as an unsigned 64-bit integer
    return v - (1 << 64) if v >= (1 << 63) else v


def parse_ioreg(text: str) -> dict:
    out: dict = {}
    for key, name in _KEYS.items():
        m = re.search(rf'^\s*"{key}" = (\S+)\s*$', text, re.MULTILINE)
        if not m:
            continue
        raw = m.group(1)
        if raw in ("Yes", "No"):
            out[name] = raw == "Yes"
        else:
            try:
                out[name] = _to_signed(int(raw))
            except ValueError:
                pass
    return out


def read_battery() -> dict:
    txt = subprocess.run(
        ["ioreg", "-rn", "AppleSmartBattery"], capture_output=True, text=True, timeout=5
    ).stdout
    return parse_ioreg(txt)


class BatterySampler(PollingSampler):
    name = "battery"

    def __init__(self, out: Path, interval_s: float = 2.0):
        super().__init__(out, interval_s, read_battery)
