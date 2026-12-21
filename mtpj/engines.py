"""Start, health-check and stop each engine's OpenAI-compatible server.

Command templates live in the config so the exact launch flags are part of the
recorded manifest, not hidden in code.
"""
from __future__ import annotations

import os
import shlex
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx


@dataclass
class EngineSpec:
    name: str
    cmd: str                      # format string: {model} {port} {ctx} {parallel}
    port: int
    version_cmd: str | None = None
    env: dict[str, str] = field(default_factory=dict)
    served_model: str = "{model}"  # name to put in the request's "model" field
    extra_body: dict = field(default_factory=dict)
    forced_length: bool = True    # False: engine can't force output length (e.g. Ollama)


class EngineServer:
    def __init__(self, spec: EngineSpec, model: str, ctx: int, parallel: int, log: Path):
        self.spec = spec
        self.model = model
        self.base_url = f"http://127.0.0.1:{spec.port}"
        self.argv = shlex.split(spec.cmd.format(model=model, port=spec.port, ctx=ctx, parallel=parallel))
        self.request_model = spec.served_model.format(model=model)
        self.log = log
        self.proc: subprocess.Popen | None = None

    def start(self, timeout_s: float = 900) -> float:
        """Launch and wait until /v1/models answers. Returns seconds taken."""
        self.log.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        self._fh = self.log.open("ab")
        self.proc = subprocess.Popen(
            self.argv, stdout=self._fh, stderr=subprocess.STDOUT,
            env={**os.environ, **self.spec.env}, start_new_session=True,
        )
        while time.monotonic() - t0 < timeout_s:
            if self.proc.poll() is not None:
                raise RuntimeError(f"{self.spec.name} exited with {self.proc.returncode}; see {self.log}")
            try:
                if httpx.get(f"{self.base_url}/v1/models", timeout=2).status_code == 200:
                    return time.monotonic() - t0
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        self.stop()
        raise TimeoutError(f"{self.spec.name} not ready after {timeout_s}s")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait()
        if getattr(self, "_fh", None):
            self._fh.close()


def engine_version(spec: EngineSpec) -> str | None:
    if not spec.version_cmd:
        return None
    try:
        r = subprocess.run(shlex.split(spec.version_cmd), capture_output=True, text=True, timeout=30)
        return (r.stdout or r.stderr).strip()[:500]
    except Exception as e:
        return f"unavailable: {e!r}"
