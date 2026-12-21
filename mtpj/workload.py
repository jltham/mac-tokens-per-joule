"""Prefill and decode blocks at a given concurrency, for a fixed minimum duration.

Each block keeps `concurrency` requests in flight until `min_seconds` have
passed (plugs sample at ~1 Hz, so short blocks are noise), then lets in-flight
requests finish. The energy window is first send -> last completion.
"""
from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass

from .client import RequestResult, complete


@dataclass
class BlockResult:
    phase: str
    concurrency: int
    start: float
    end: float
    requests: list[RequestResult]

    @property
    def ok(self) -> list[RequestResult]:
        return [r for r in self.requests if r.error is None]

    @property
    def prompt_tokens(self) -> int:
        return sum(r.prompt_tokens or 0 for r in self.ok)

    @property
    def completion_tokens(self) -> int:
        return sum(r.completion_tokens or 0 for r in self.ok)


def run_block(base_url, model, phase, prompt, max_tokens, concurrency, min_seconds, extra_body=None):
    results: list[RequestResult] = []
    lock = threading.Lock()
    counter = itertools.count()
    start = time.monotonic()
    deadline = start + min_seconds

    def worker():
        while time.monotonic() < deadline:
            # unique first line defeats prefix caching, so every prefill is real work
            r = complete(base_url, model, f"[req {phase}-{next(counter)}-{time.time_ns()}]\n{prompt}",
                         max_tokens, extra_body=extra_body)
            with lock:
                results.append(r)
            if r.error:
                time.sleep(1)  # don't spin on a dead server

    threads = [threading.Thread(target=worker) for _ in range(concurrency)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    end = max((r.t_done for r in results), default=time.monotonic())
    return BlockResult(phase, concurrency, start, end, results)


def warm_up(base_url, model, prompt, max_tokens, *, cv_target=0.03, window=3, max_requests=12, extra_body=None):
    """Repeat single decode requests until the last `window` tok/s values have
    coefficient of variation < cv_target. Returns (requests, reached_steady_state)."""
    rates: list[float] = []
    reqs = []
    for _ in range(max_requests):
        r = complete(base_url, model, prompt, max_tokens, extra_body=extra_body)
        reqs.append(r)
        if r.error or not r.completion_tokens or r.t_first_token is None:
            continue
        rates.append(r.completion_tokens / max(r.t_done - r.t_first_token, 1e-9))
        if len(rates) >= window:
            last = rates[-window:]
            mean = sum(last) / window
            sd = (sum((x - mean) ** 2 for x in last) / (window - 1)) ** 0.5
            if mean > 0 and sd / mean < cv_target:
                return reqs, True
    return reqs, False
