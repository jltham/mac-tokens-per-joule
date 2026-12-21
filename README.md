# mac-tokens-per-joule

How many tokens per joule does local LLM inference get on an Apple M4 MacBook
(32 GB), across inference engines, model sizes and quantisations? Measured at
the wall with a smart plug and on-die with `powermetrics`, side by side.

Status: design settled (see [DESIGN.md](DESIGN.md), incl. Limitations, and [DECISIONS.md](DECISIONS.md)),
harness in progress. AI-use notes: [AI_LOG.md](AI_LOG.md).

## Harness so far

- `mtpj/samplers/` — wall plug (Shelly local RPC), `powermetrics`, battery state
- `mtpj/energy.py` — window energy integration and the battery exclusion rule
- `mtpj/client.py` — one streaming client for all OpenAI-compatible engine servers
- `mtpj/engines.py`, `mtpj/workload.py`, `mtpj/campaign.py` — resumable, randomised campaign
- `mtpj/report.py` — tidy CSV + median/IQR summary with explicit exclusions
- `mtpj/synth.py` — token-exact, unique random prompts (D9)
- `configs/m4.example.toml` — Qwen3 matrix and per-engine flags
- [RUNBOOK.md](RUNBOOK.md) — how to run it on the Mac

```
pip install -e '.[dev]' && pytest
```
