# AI-use log (curated, 3-5 entries)

Moments where AI help changed the project, including what was rejected.
Format: task · model · harness · prompt excerpt · kept / rejected · why.

## 1. Design review before code — 2026-12-21

- **Task:** turn "compare MLX / llama.cpp / Ollama on tokens per joule" into a
  testable design.
- **Model / harness:** Claude Opus 5.5 in Claude Code (project thread).
- **Prompt excerpt:** "Start by proposing the design and asking questions before coding."
- **Kept:** flag that Ollama now runs on MLX, so the runtime comparison was
  partly MLX vs itself → reframed as engines + wrapper cost (D3). Flag that a
  MacBook's wall reading includes battery charging → battery logging and
  exclusion rule (D1).
- **Rejected:** idle-subtracted headline metric (Claude's proposal) → Jin Lin
  chose gross wall energy (D5). Bits-per-weight quant matching → engine defaults (D4).
- **Jin Lin's side:** _what did you think when you saw these, and why reject the two?_

## 2. Prompt caching would have faked prefill — 2026-12-21

- **Task:** build the request loop for prefill/decode blocks.
- **Model / harness:** Claude Opus 5.5 in Claude Code.
- **What happened:** Claude's first harness reused one fixed prompt per block,
  then caught that engines cache prompt prefixes, so repeated "prefill" would
  measure almost no work. Its fix: a unique first line per request + caching
  flags off.
- **Jin Lin's correction (kept):** go further. Semantics don't matter for
  hardware measurement, so use fully random, token-exact, unique prompts, and
  sweep input and output length independently with min/max tokens and
  ignore_eos (D9). That also exposed that mlx-lm and Ollama can't force output
  length the standard way.
- **Rejected:** the natural-language prompt files (deleted).
- **Jin Lin's side:** _anything to add?_
