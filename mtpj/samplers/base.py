"""Background sampler that writes timestamped readings to JSONL.

All samplers share one clock (time.monotonic) so wall-meter, powermetrics and
battery traces can be aligned with request timestamps from the client.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable


class PollingSampler:
    """Calls `read()` every `interval_s` and appends {"t": monotonic, ...} to a file."""

    name = "base"

    def __init__(self, out: Path, interval_s: float, read: Callable[[], dict[str, Any]]):
        self.out = out
        self.interval_s = interval_s
        self._read = read
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.errors = 0

    def start(self) -> None:
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self._thread = threading.Thread(target=self._loop, name=self.name, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=self.interval_s * 3 + 5)

    def _loop(self) -> None:
        next_t = time.monotonic()
        with self.out.open("a") as f:
            while not self._stop.is_set():
                t0 = time.monotonic()
                try:
                    reading = self._read()
                    rec = {"t": (t0 + time.monotonic()) / 2, "unix": time.time(), **reading}
                except Exception as e:  # keep sampling; a gap is visible in the trace
                    self.errors += 1
                    rec = {"t": t0, "unix": time.time(), "error": repr(e)}
                f.write(json.dumps(rec) + "\n")
                f.flush()
                next_t += self.interval_s
                self._stop.wait(max(0.0, next_t - time.monotonic()))
