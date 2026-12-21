"""Minimal streaming client for OpenAI-compatible /v1/completions endpoints.

Every engine (mlx_lm.server, llama-server, vllm-metal, Ollama) is driven the same
way, so harness overhead is identical across engines (see DESIGN.md).
Token counts come from the server's `usage`; timings from our own clock.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import httpx


@dataclass
class RequestResult:
    t_send: float
    t_first_token: float | None
    t_done: float
    prompt_tokens: int | None
    completion_tokens: int | None
    error: str | None = None
    extra: dict = field(default_factory=dict)

    @property
    def ttft_s(self) -> float | None:
        return None if self.t_first_token is None else self.t_first_token - self.t_send


def complete(
    base_url: str,
    model: str,
    prompt: str,
    max_tokens: int,
    *,
    ignore_eos: bool = True,
    timeout_s: float = 600,
    extra_body: dict | None = None,
) -> RequestResult:
    body = {
        "model": model,
        "prompt": prompt,
        "max_tokens": max_tokens,
        "temperature": 0,
        "seed": 0,
        "stream": True,
        "stream_options": {"include_usage": True},
        # Fixed output length so decode work is identical across engines.
        # Engines spell this differently; unknown keys are ignored by most.
        "ignore_eos": ignore_eos,
        **(extra_body or {}),
    }
    t_send = time.monotonic()
    t_first = None
    usage = None
    err = None
    try:
        with httpx.stream("POST", f"{base_url.rstrip('/')}/v1/completions", json=body, timeout=timeout_s) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                if t_first is None and any(c.get("text") for c in chunk.get("choices", [])):
                    t_first = time.monotonic()
                if chunk.get("usage"):
                    usage = chunk["usage"]
    except Exception as e:
        err = repr(e)
    return RequestResult(
        t_send=t_send,
        t_first_token=t_first,
        t_done=time.monotonic(),
        prompt_tokens=(usage or {}).get("prompt_tokens"),
        completion_tokens=(usage or {}).get("completion_tokens"),
        error=err,
    )
