"""Resumable benchmark campaign.

Unit of randomisation is a *block*: one (engine, model, repeat) load. Blocks run
in a seeded random order so drift (thermal, ambient, time of day, sitting) does
not line up with any engine. Within a block the concurrency levels are also
shuffled. Each finished block writes results/<block_id>.json; rerunning skips
finished blocks, so a 15 h campaign can span many sittings (D6).
"""
from __future__ import annotations

import json
import platform
import random
import subprocess
import time
import tomllib
from dataclasses import asdict
from pathlib import Path

from . import energy
from .engines import EngineServer, EngineSpec, engine_version
from .samplers.battery import BatterySampler
from .samplers.powermetrics import PowermetricsSampler
from .samplers.shelly import ShellySampler
from .workload import BlockResult, run_block, warm_up

PM_KEYS = ["cpu_mw", "gpu_mw", "ane_mw", "combined_mw"]


def load_config(path: Path) -> dict:
    return tomllib.loads(path.read_text())


def make_plan(cfg: dict) -> list[dict]:
    blocks = []
    for eng_name, eng in cfg["engines"].items():
        for m in eng["models"]:
            for rep in range(cfg["run"]["repeats"]):
                blocks.append({
                    "id": f"{eng_name}__{m['label']}__r{rep}",
                    "engine": eng_name, "model": m["id"], "label": m["label"],
                    "size_b": m.get("size_b"), "quant": m.get("quant"), "repeat": rep,
                })
    rng = random.Random(cfg["run"]["seed"])
    rng.shuffle(blocks)
    for b in blocks:
        conc = list(cfg["run"]["concurrency"])
        rng.shuffle(conc)
        b["concurrency_order"] = conc
    return blocks


def _git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    except Exception:
        return None


def _sw_vers() -> str | None:
    try:
        return subprocess.run(["sw_vers"], capture_output=True, text=True).stdout.strip()
    except Exception:
        return None


def window_stats(traces: dict[str, list[dict]], start: float, end: float) -> dict:
    out: dict = {"seconds": end - start}
    try:
        w = energy.integrate_instantaneous(traces["wall"], "watts", start, end)
        out.update(wall_j=w.joules, wall_mean_w=w.mean_watts, wall_samples=w.n_samples)
    except (ValueError, KeyError) as e:
        out["wall_error"] = str(e)
    for k in PM_KEYS:
        try:
            out[f"pm_{k[:-3]}_j"] = energy.integrate_interval_avg(traces.get("pm", []), k, start, end).joules
        except ValueError as e:
            out.setdefault("pm_error", str(e))
    out["battery_moved"] = energy.battery_moved(traces.get("battery", []), start, end)
    out["thermal_pressure"] = sorted({s.get("thermal_pressure") for s in traces.get("pm", [])
                                      if start <= s["t"] <= end and s.get("thermal_pressure")})
    return out


def summarise_block(b: BlockResult, traces) -> dict:
    s = window_stats(traces, b.start, b.end)
    s.update(phase=b.phase, concurrency=b.concurrency, n_requests=len(b.requests),
             n_errors=len(b.requests) - len(b.ok), prompt_tokens=b.prompt_tokens,
             completion_tokens=b.completion_tokens)
    tokens = b.prompt_tokens if b.phase == "prefill" else b.completion_tokens
    s["tokens"] = tokens
    if s.get("wall_j"):
        s["tokens_per_j_wall"] = tokens / s["wall_j"]
    if s.get("pm_combined_j"):
        s["tokens_per_j_pm"] = tokens / s["pm_combined_j"]
    s["tokens_per_s"] = tokens / s["seconds"] if s["seconds"] else None
    ttfts = [r.ttft_s for r in b.ok if r.ttft_s is not None]
    s["median_ttft_s"] = sorted(ttfts)[len(ttfts) // 2] if ttfts else None
    return s


class Campaign:
    def __init__(self, cfg_path: Path, out_dir: Path, *, wall=True, powermetrics=True, battery=True):
        self.cfg = load_config(cfg_path)
        self.cfg_text = cfg_path.read_text()
        self.out = out_dir
        self.res_dir = out_dir / "results"
        self.trace_dir = out_dir / "traces"
        self.use = {"wall": wall, "pm": powermetrics, "battery": battery}
        self.engines = {n: EngineSpec(name=n, **{k: v for k, v in e.items() if k != "models"})
                        for n, e in self.cfg["engines"].items()}
        prompts = self.cfg["prompts"]
        root = cfg_path.parent
        self.prefill_prompt = (root / prompts["prefill_file"]).read_text()
        self.decode_prompt = (root / prompts["decode_file"]).read_text()

    def plan(self) -> list[dict]:
        p = self.out / "plan.json"
        if p.exists():
            return json.loads(p.read_text())
        plan = make_plan(self.cfg)
        self.out.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(plan, indent=1))
        (self.out / "config.toml").write_text(self.cfg_text)
        return plan

    def pending(self) -> list[dict]:
        return [b for b in self.plan() if not (self.res_dir / f"{b['id']}.json").exists()]

    def _traces(self, session: str) -> dict[str, list[dict]]:
        return {k: energy.load_jsonl(self.trace_dir / f"{session}_{k}.jsonl") for k in ("wall", "pm", "battery")}

    def run(self, max_blocks: int | None = None) -> None:
        todo = self.pending()[:max_blocks]
        session = time.strftime("%Y%m%dT%H%M%S")
        samplers = []
        if self.use["wall"]:
            samplers.append(ShellySampler(self.trace_dir / f"{session}_wall.jsonl", self.cfg["wall"]["host"],
                                          self.cfg["wall"].get("interval_s", 1.0)))
        if self.use["pm"]:
            samplers.append(PowermetricsSampler(self.trace_dir / f"{session}_pm.jsonl",
                                                self.cfg["run"].get("powermetrics_interval_ms", 200)))
        if self.use["battery"]:
            samplers.append(BatterySampler(self.trace_dir / f"{session}_battery.jsonl"))
        for s in samplers:
            s.start()
        try:
            time.sleep(2)
            for i, b in enumerate(todo, 1):
                print(f"[{i}/{len(todo)}] {b['id']}", flush=True)
                self._run_block(b, session)
        finally:
            for s in samplers:
                s.stop()

    def _idle(self, seconds: float, session: str) -> dict:
        t0 = time.monotonic()
        time.sleep(seconds)
        t1 = time.monotonic()
        time.sleep(1.5)  # let the 1 Hz plug produce a sample past the window
        return {"start": t0, "end": t1}

    def _run_block(self, b: dict, session: str) -> None:
        r = self.cfg["run"]
        spec = self.engines[b["engine"]]
        idle_s = r.get("idle_seconds", 60)
        windows: dict = {"idle_before": self._idle(idle_s, session)}
        server = EngineServer(spec, b["model"], r["ctx"], max(r["concurrency"]),
                              self.out / "logs" / f"{b['id']}.log")
        rec = {**b, "session": session, "unix_start": time.time(), "phases": []}
        try:
            t_load0 = time.monotonic()
            rec["server_ready_s"] = server.start()
            model = server.request_model
            # first request forces lazy loaders (e.g. Ollama) to load weights
            _, steady = warm_up(server.base_url, model, self.decode_prompt, r["decode_max_tokens"],
                                extra_body=spec.extra_body)
            windows["load_and_warmup"] = {"start": t_load0, "end": time.monotonic()}
            rec["steady_state"] = steady
            blocks: list[BlockResult] = []
            for c in b["concurrency_order"]:
                blocks.append(run_block(server.base_url, model, "prefill", self.prefill_prompt, 1, c,
                                        r["prefill_seconds"], spec.extra_body))
                blocks.append(run_block(server.base_url, model, "decode", self.decode_prompt,
                                        r["decode_max_tokens"], c, r["decode_seconds"], spec.extra_body))
        except Exception as e:
            rec["error"] = repr(e)
            blocks = []
        finally:
            server.stop()
        windows["idle_after"] = self._idle(idle_s, session)
        time.sleep(1.5)
        traces = self._traces(session)
        rec["windows"] = {k: {**v, **window_stats(traces, v["start"], v["end"])} for k, v in windows.items()}
        rec["phases"] = [summarise_block(x, traces) for x in blocks]
        rec["raw_requests"] = [{"phase": x.phase, "concurrency": x.concurrency,
                                "requests": [asdict(q) for q in x.requests]} for x in blocks]
        rec["manifest"] = {"engine_version": engine_version(spec), "argv": server.argv,
                           "git_sha": _git_sha(), "macos": _sw_vers(), "python": platform.python_version()}
        self.res_dir.mkdir(parents=True, exist_ok=True)
        if "error" in rec:
            (self.res_dir / f"{b['id']}.failed.json").write_text(json.dumps(rec, indent=1))
            print(f"  FAILED: {rec['error']}", flush=True)
        else:
            (self.res_dir / f"{b['id']}.json").write_text(json.dumps(rec, indent=1))
