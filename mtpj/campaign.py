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
from .synth import HFTok, PromptPool
from .workload import PointResult, run_point, warm_up

PM_KEYS = ["cpu_mw", "gpu_mw", "ane_mw", "combined_mw"]


def load_config(path: Path) -> dict:
    return tomllib.loads(path.read_text())


def load_points(run: dict) -> list[dict]:
    """Input-length sweep at fixed output, output-length sweep at fixed input,
    concurrency sweep at the anchor point (D9). Deduplicated."""
    sw = run["sweep"]
    pts = []
    for isl in sw["isl"]:
        pts.append({"isl": isl, "osl": sw["osl_fixed"], "concurrency": 1, "sweep": "isl"})
    for osl in sw["osl"]:
        pts.append({"isl": sw["isl_fixed"], "osl": osl, "concurrency": 1, "sweep": "osl"})
    for c in sw["concurrency"]:
        pts.append({"isl": sw["isl_fixed"], "osl": sw["osl_fixed"], "concurrency": c, "sweep": "conc"})
    seen, out = set(), []
    for p in pts:
        k = (p["isl"], p["osl"], p["concurrency"])
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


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
    points = load_points(cfg["run"])
    for i, b in enumerate(blocks):
        order = [dict(p) for p in points]
        rng.shuffle(order)
        b["points"] = order
        b["seed_base"] = (i + 1) * 10_000_000  # disjoint prompt seeds per block
    return blocks


FORBIDDEN_FLAGS = ("--draft", "-md ", "--model-draft", "--speculative", "--num-draft-tokens", "-draft")


def check_no_speculative(cmd: str) -> None:
    low = f" {cmd} "
    for f in FORBIDDEN_FLAGS:
        if f in low:
            raise ValueError(f"speculative decoding flag {f.strip()!r} found in engine cmd: {cmd}")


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


def summarise_point(p: PointResult, traces) -> dict:
    s = window_stats(traces, p.start, p.end)
    ok = p.ok
    s.update(isl=p.isl, osl=p.osl, concurrency=p.concurrency, n_requests=len(p.requests),
             n_errors=len(p.requests) - len(ok), prompt_tokens=p.prompt_tokens,
             completion_tokens=p.completion_tokens, short_outputs=p.short_outputs,
             inline_prompts=p.inline_prompts,
             isl_mismatch=sum(1 for r in ok if r.prompt_tokens is not None and r.prompt_tokens != p.isl))
    if s.get("wall_j") and ok:
        s["j_per_request_wall"] = s["wall_j"] / len(ok)
        s["total_tokens_per_j_wall"] = (p.prompt_tokens + p.completion_tokens) / s["wall_j"]
        s["output_tokens_per_j_wall"] = p.completion_tokens / s["wall_j"]
    if s.get("pm_combined_j") and ok:
        s["j_per_request_pm"] = s["pm_combined_j"] / len(ok)
        s["output_tokens_per_j_pm"] = p.completion_tokens / s["pm_combined_j"]
    secs = s["seconds"]
    s["output_tokens_per_s"] = p.completion_tokens / secs if secs else None
    ttfts = sorted(r.ttft_s for r in ok if r.ttft_s is not None)
    s["median_ttft_s"] = ttfts[len(ttfts) // 2] if ttfts else None
    return s


class Campaign:
    def __init__(self, cfg_path: Path, out_dir: Path, *, wall=True, powermetrics=True, battery=True,
                 tokenizer=None):
        self.cfg = load_config(cfg_path)
        self.cfg_text = cfg_path.read_text()
        self.out = out_dir
        self.res_dir = out_dir / "results"
        self.trace_dir = out_dir / "traces"
        self.use = {"wall": wall, "pm": powermetrics, "battery": battery}
        self.engines = {n: EngineSpec(name=n, **{k: v for k, v in e.items() if k != "models"})
                        for n, e in self.cfg["engines"].items()}
        for e in self.cfg["engines"].values():
            check_no_speculative(e["cmd"])
        self.tok = tokenizer if tokenizer is not None else HFTok(self.cfg["run"]["tokenizer"])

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
        max_c = max(r["sweep"]["concurrency"])
        server = EngineServer(spec, b["model"], r["ctx"], max_c, self.out / "logs" / f"{b['id']}.log")
        sw = r["sweep"]
        # all warm-up prompts generated before anything is measured
        warm_pool = PromptPool(self.tok, sw["isl_fixed"], b["seed_base"], r.get("warmup_max_requests", 12))
        windows: dict = {"idle_before": self._idle(idle_s, session)}
        rec = {**b, "session": session, "unix_start": time.time(), "forced_length": spec.forced_length}
        points: list[PointResult] = []
        try:
            t_load0 = time.monotonic()
            rec["server_ready_s"] = server.start()
            model = server.request_model
            _, steady = warm_up(server.base_url, model, warm_pool, sw["osl_fixed"],
                                max_requests=r.get("warmup_max_requests", 12), extra_body=spec.extra_body)
            windows["load_and_warmup"] = {"start": t_load0, "end": time.monotonic()}
            rec["steady_state"] = steady
            for k, pt in enumerate(b["points"], 1):
                # generate this point's prompts between windows, never inside one
                pool = PromptPool(self.tok, pt["isl"], b["seed_base"] + k * 100_000,
                                  r.get("prompt_pool_size", 48) * pt["concurrency"])
                points.append(run_point(server.base_url, model, pool, pt["isl"], pt["osl"], pt["concurrency"],
                                        r["point_seconds"], r.get("min_requests", 3), spec.extra_body))
        except Exception as e:
            rec["error"] = repr(e)
        finally:
            server.stop()
        windows["idle_after"] = self._idle(idle_s, session)
        time.sleep(1.5)
        traces = self._traces(session)
        rec["windows"] = {k: {**v, **window_stats(traces, v["start"], v["end"])} for k, v in windows.items()}
        rec["points"] = [summarise_point(x, traces) for x in points]
        rec["raw_requests"] = [{"isl": x.isl, "osl": x.osl, "concurrency": x.concurrency,
                                "requests": [asdict(q) for q in x.requests]} for x in points]
        rec["manifest"] = {"engine_version": engine_version(spec), "argv": server.argv,
                           "extra_body": spec.extra_body, "git_sha": _git_sha(), "macos": _sw_vers(),
                           "python": platform.python_version()}
        self.res_dir.mkdir(parents=True, exist_ok=True)
        name = f"{b['id']}.failed.json" if "error" in rec else f"{b['id']}.json"
        (self.res_dir / name).write_text(json.dumps(rec, indent=1))
        if "error" in rec:
            print(f"  FAILED: {rec['error']}", flush=True)
