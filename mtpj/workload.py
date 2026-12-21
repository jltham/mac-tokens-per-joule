"""One load point = (input length, output length, concurrency) (D9).

Keeps `concurrency` requests in flight until both `min_seconds` have passed
(plugs sample at ~1 Hz) and `min_requests` have been sent, then lets in-flight
requests finish. Energy window = first send -> last completion.
Output length is forced with max_tokens + min_tokens + ignore_eos (or a
logit_bias on EOS where an engine lacks those); short outputs are counted.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from .client import RequestResult, complete
from .synth import PromptPool


@dataclass
class PointResult:
    isl: int
    osl: int
    concurrency: int
    start: float
    end: float
    requests: list[RequestResult]
    inline_prompts: int = 0

    @property
    def ok(self) -> list[RequestResult]:
        return [r for r in self.requests if r.error is None]

    @property
    def prompt_tokens(self) -> int:
        return sum(r.prompt_tokens or 0 for r in self.ok)

    @property
    def completion_tokens(self) -> int:
        return sum(r.completion_tokens or 0 for r in self.ok)

    @property
    def short_outputs(self) -> int:
        return sum(1 for r in self.ok if (r.completion_tokens or 0) < self.osl)


def length_controls(osl: int, extra_body: dict | None) -> dict:
    body = {"min_tokens": osl, "ignore_eos": True}
    body.update(extra_body or {})
    return body


def run_point(base_url, model, pool: PromptPool, isl, osl, concurrency, min_seconds, min_requests,
              extra_body=None) -> PointResult:
    results: list[RequestResult] = []
    lock = threading.Lock()
    sent = [0]
    start = time.monotonic()
    deadline = start + min_seconds
    body = length_controls(osl, extra_body)

    def worker():
        while True:
            with lock:
                if time.monotonic() >= deadline and sent[0] >= min_requests:
                    return
                sent[0] += 1
                text, n = pool.next()
            r = complete(base_url, model, text, osl, extra_body=body)
            r.extra["isl_local"] = n
            with lock:
                results.append(r)
            if r.error:
                time.sleep(1)

    threads = [threading.Thread(target=worker) for _ in range(concurrency)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    end = max((r.t_done for r in results), default=time.monotonic())
    return PointResult(isl, osl, concurrency, start, end, results, pool.inline_generated)


def warm_up(base_url, model, pool: PromptPool, osl, *, cv_target=0.03, window=3, max_requests=12,
            extra_body=None):
    """Single requests until the last `window` decode rates have CV < cv_target."""
    rates: list[float] = []
    reqs = []
    body = length_controls(osl, extra_body)
    for _ in range(max_requests):
        text, _ = pool.next()
        r = complete(base_url, model, text, osl, extra_body=body)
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
