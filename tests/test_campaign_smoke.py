"""End-to-end: plan -> run (fake engine + fake plug) -> resumable results."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mtpj.campaign import Campaign, check_no_speculative
from tests.fake_tok import FakeTok

HERE = Path(__file__).parent


def test_campaign_end_to_end(tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text(f"""
[run]
seed = 1
repeats = 2
tokenizer = "fake"
ctx = 512
idle_seconds = 1.5
point_seconds = 0.6
min_requests = 2
prompt_pool_size = 4
warmup_max_requests = 3
[run.sweep]
isl = [16, 64, 128]
osl_fixed = 8
osl = [4, 8]
isl_fixed = 16
concurrency = [1, 2]
[wall]
host = "127.0.0.1:18999"
interval_s = 0.2
[engines.fake]
cmd = "{sys.executable} {HERE / 'fake_server.py'} {{port}}"
port = 18998
models = [{{ label = "tiny", id = "fake", size_b = 0.1, quant = "none" }}]
""")
    plug = subprocess.Popen([sys.executable, str(HERE / "fake_server.py"), "18999"])
    try:
        time.sleep(0.5)
        c = Campaign(cfg, tmp_path / "out", powermetrics=False, battery=False, tokenizer=FakeTok())
        assert len(c.plan()) == 2
        c.run(max_blocks=1)
        assert len(c.pending()) == 1  # resumable: one block left
        c.run()
        assert c.pending() == []
    finally:
        plug.terminate()
    res = [json.loads(p.read_text()) for p in (tmp_path / "out" / "results").glob("*.json")]
    assert len(res) == 2
    for r in res:
        assert "error" not in r
        # (16,8,1) (64,8,1) (16,4,1) (16,8,2): anchor deduplicated
        assert sorted((p["isl"], p["osl"], p["concurrency"]) for p in r["points"]) == \
            [(16, 4, 1), (16, 8, 1), (16, 8, 2), (64, 8, 1), (128, 8, 1)]
        for p in r["points"]:
            assert p["n_errors"] == 0 and p["isl_mismatch"] == 0 and p["short_outputs"] == 0
            assert p["prompt_tokens"] == p["isl"] * p["n_requests"]
            assert p["completion_tokens"] == p["osl"] * p["n_requests"]
            # constant 20 W fake plug -> mean wall power must come back as 20 W
            assert abs(p["wall_mean_w"] - 20.0) < 1e-6
            assert p["output_tokens_per_j_wall"] > 0
        assert abs(r["windows"]["idle_before"]["wall_mean_w"] - 20.0) < 1e-6


def test_report_runs_on_smoke_output(tmp_path, capsys):
    test_campaign_end_to_end(tmp_path)
    from mtpj.report import main
    capsys.readouterr()  # drop campaign progress output
    main(tmp_path / "out")
    out = capsys.readouterr().out.strip().splitlines()
    assert out[0].startswith("## per point")
    assert len([l for l in out if l.startswith("fake,")]) == 5 + 1  # 5 points + 1 split row (wall)
    assert (tmp_path / "out" / "points.csv").exists()


def test_speculative_flags_refused():
    for cmd in ["llama-server -m x -md draft.gguf", "mlx_lm.server --draft-model y", "vllm serve m --speculative-config {}"]:
        with pytest.raises(ValueError):
            check_no_speculative(cmd)
    check_no_speculative("llama-server -m x -ngl 99")
