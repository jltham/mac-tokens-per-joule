# mac-tokens-per-joule

How many tokens per joule does local LLM inference get on an Apple M4 MacBook
(32 GB), across inference engines, model sizes and quantisations? Measured at
the wall with a smart plug and on-die with `powermetrics`, side by side.

Status: design settled (see [DESIGN.md](DESIGN.md), [DECISIONS.md](DECISIONS.md)),
harness in progress. AI-use notes: [AI_LOG.md](AI_LOG.md).

## Harness so far

- `mtpj/samplers/` — wall plug (Shelly local RPC), `powermetrics`, battery state
- `mtpj/energy.py` — window energy integration and the battery exclusion rule
- `mtpj/client.py` — one streaming client for all OpenAI-compatible engine servers

```
pip install -e '.[dev]' && pytest
```
