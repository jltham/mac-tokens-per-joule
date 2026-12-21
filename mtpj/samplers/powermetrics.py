"""On-die power from macOS `powermetrics` (needs sudo).

powermetrics with `-f plist` emits one plist document per sample, separated by
NUL bytes. On Apple Silicon the `processor` dict carries cpu/gpu/ane power in
mW. These are model-based estimates for the SoC, not a meter: the gap to the
wall reading is one of this project's results.
"""
from __future__ import annotations

import json
import plistlib
import subprocess
import threading
import time
from pathlib import Path


def parse_sample(doc: bytes) -> dict:
    p = plistlib.loads(doc)
    proc = p.get("processor", {})
    gpu = p.get("gpu", {})
    rec = {
        "cpu_mw": proc.get("cpu_power"),
        "gpu_mw": proc.get("gpu_power", gpu.get("gpu_power")),
        "ane_mw": proc.get("ane_power"),
        "combined_mw": proc.get("combined_power"),
        "elapsed_ns": p.get("elapsed_ns"),
        "thermal_pressure": p.get("thermal_pressure"),
    }
    return rec


def split_stream(buf: bytes) -> tuple[list[bytes], bytes]:
    """Split a NUL-separated plist stream into complete docs + remainder."""
    parts = buf.split(b"\0")
    docs = [d.strip() for d in parts[:-1] if d.strip()]
    return docs, parts[-1]


class PowermetricsSampler:
    name = "powermetrics"

    def __init__(self, out: Path, interval_ms: int = 200, sudo: bool = True):
        self.out = out
        self.cmd = [
            "powermetrics",
            "--samplers", "cpu_power,gpu_power,ane_power,thermal",
            "-i", str(interval_ms),
            "-f", "plist",
        ]
        if sudo:
            self.cmd = ["sudo", "-n", *self.cmd]
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self._proc = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self._thread = threading.Thread(target=self._loop, name=self.name, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        assert self._proc and self._proc.stdout
        buf = b""
        with self.out.open("a") as f:
            while True:
                chunk = self._proc.stdout.read1(65536)
                if not chunk:
                    break
                buf += chunk
                docs, buf = split_stream(buf)
                now = time.monotonic()
                for d in docs:
                    try:
                        rec = parse_sample(d)
                    except Exception as e:
                        rec = {"error": repr(e)}
                    # timestamp = arrival; the sample covers the preceding interval
                    f.write(json.dumps({"t": now, "unix": time.time(), **rec}) + "\n")
                f.flush()

    def stop(self) -> None:
        if self._proc:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        if self._thread:
            self._thread.join(timeout=5)
