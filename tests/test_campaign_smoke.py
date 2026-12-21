"""End-to-end: plan -> run (fake engine + fake plug) -> resumable results."""
import json
import subprocess
import sys
import time
from pathlib import Path

from mtpj.campaign import Campaign

HERE = Path(__file__).parent


def test_campaign_end_to_end(tmp_path):
    (tmp_path / "p.txt").write_text("hello " * 50)
    (tmp_path / "d.txt").write_text("go")
    cfg = tmp_path / "c.toml"
    cfg.write_text(f"""
[run]
seed = 1
repeats = 2
concurrency = [1, 2]
ctx = 512
idle_seconds = 1.5
prefill_seconds = 1.5
decode_seconds = 1.5
decode_max_tokens = 20
[prompts]
prefill_file = "p.txt"
decode_file = "d.txt"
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
        c = Campaign(cfg, tmp_path / "out", powermetrics=False, battery=False)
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
        assert [p["phase"] for p in r["phases"]].count("decode") == 2
        for p in r["phases"]:
            assert p["n_errors"] == 0 and p["tokens"] > 0
            # constant 20 W fake plug -> mean wall power must come back as 20 W
            assert abs(p["wall_mean_w"] - 20.0) < 1e-6
            assert p["tokens_per_j_wall"] > 0
        assert abs(r["windows"]["idle_before"]["wall_mean_w"] - 20.0) < 1e-6


def test_report_runs_on_smoke_output(tmp_path, capsys):
    test_campaign_end_to_end(tmp_path)
    from mtpj.report import main
    capsys.readouterr()  # drop campaign progress output
    main(tmp_path / "out")
    out = capsys.readouterr().out.strip().splitlines()
    assert out[0].startswith("engine,label")
    assert len(out) == 1 + 4  # prefill/decode x conc 1/2
    assert (tmp_path / "out" / "phases.csv").exists()
