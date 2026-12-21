# Decision log

Design decisions for this benchmark, who made them, and why. Decisions are
Jin Lin's; Claude proposes options and pushback.

## D1. Hardware: MacBook (M4, 32 GB), work around the battery — 2026-12-21

- **Problem:** on a laptop, wall power = inference + battery charging. A wall
  meter can't tell them apart.
- **Decision:** keep the MacBook; control the battery rather than switch machines.
- **Mitigation (proposed):** hold the battery at a fixed charge with charging
  inhibited while on adapter (e.g. `batt`), and log battery state
  (`ioreg -rn AppleSmartBattery`: charging flag, amperage, charge %) every
  sample. Any run where the battery charges or discharges is flagged/excluded.
- **Reasoning (Jin Lin):** _to fill in_

## D2. Wall meter: buy a smart plug — 2026-12-21

- **Decision:** will buy one. Model TBD.
- **Requirements:** local API (no cloud polling), ~1 Hz power readings, a
  cumulative energy counter, Singapore Type G plug.
- **Open risk:** consumer plugs are least accurate at low loads; a MacBook
  idles at single-digit watts. Needs a sanity check against a known load.

## D3. Compare engines, treat Ollama as a wrapper — 2026-12-21

- **Context:** Ollama runs on an MLX engine on Apple Silicon (preview since
  March 2026), so "MLX vs Ollama" partly compares MLX to itself.
- **Decision:** frame the main comparison as inference engines; report Ollama
  separately as "cost of the convenience layer", with its backend pinned and
  recorded in the manifest.
- **Reasoning (Jin Lin):** _to fill in_

## D4. Quantisation: each engine's default 4-bit — 2026-12-21

- **Decision:** use the 4-bit format each engine ships by default (e.g. MLX
  4-bit group 64, GGUF Q4_K_M), not a bits-per-weight match.
- **Consequence:** engines do slightly different amounts of work. Report
  effective bits per weight and model file size per cell so readers can see it.
- **Reasoning (Jin Lin):** _to fill in_

## D5. Headline metric: gross energy, split prefill / decode — 2026-12-21

- **Decision:** lead with gross wall energy (what the bill sees), reported
  separately as prefill tokens/J and decode tokens/J.
- **Still recorded:** idle baseline before/after each cell, so a net figure can
  be derived later, but it is not the headline.
- **Reasoning (Jin Lin):** _to fill in_

## D6. Full matrix, ~15 h of runs — 2026-12-21

- **Decision:** keep the full matrix (engines × ~5 model sizes × quants ×
  concurrency 1/2/4/8 × ≥5 repeats).
- **Implication:** cannot run in one sitting. Harness must be resumable, run
  cells in randomised order across sessions, and log ambient/thermal state
  so between-session drift is visible.
- **Reasoning (Jin Lin):** _to fill in_

## D7. Engines: mlx-lm, llama.cpp, vllm-metal; Ollama as wrapper — 2026-12-21

- **Decision:** three engines plus Ollama for the wrapper-cost result. Anemll
  (Neural Engine) left as an optional stretch.
- **Reasoning (Jin Lin):** "Apple's own engine is important, together with
  llama.cpp. vLLM is commonplace with NVIDIA GPUs, so it will be worthy to see
  how they fare on Mac."
- **Note:** vllm-metal is the only engine built for continuous batching, so the
  concurrency sweep is where it should differ most from the other two.

## D8. Model family: Qwen3 — 2026-12-21

- **Decision:** Qwen3 1.7B, 4B, 8B, 14B and 30B-A3B (MoE), each engine's
  default 4-bit (D4). One family keeps the architecture and tokenizer fixed
  while size varies, and it ships in MLX, GGUF and Ollama formats.
- **Reasoning (Jin Lin):** _to fill in_

## D9. Load design: synthetic, unique, length-controlled — 2026-12-21

- **Decision (Jin Lin):** "In hardware token measurement, the semantics of the
  load doesn't really matter." No prompt caching, no speculative decoding.
  Every request is unique, so even an unnoticed cache gets a low hit rate.
  Input and output lengths scale independently, controlled with
  min_tokens / max_tokens / ignore_eos.
- **Implementation:**
  - Prompts are random token sequences of an exact length under the Qwen3
    tokenizer, freshly seeded per request (no shared first token).
    Generated before each measured window, never inside it.
  - Input sweep 128 / 512 / 2048 / 8192 at output 256; output sweep
    64 / 256 / 1024 at input 512; concurrency 1 / 2 / 4 / 8 at (512, 256).
  - Caching off by flag in every engine; the harness refuses to launch an
    engine command that contains a draft/speculative flag.
  - Prefill/decode split (D5) comes from fitting energy per request
    E = a + b·ISL + c·OSL across the two sweeps; 1/b and 1/c are input and
    output tokens per joule. Residuals reported, since attention cost makes
    this only approximately linear.
- **Engine gaps found:** mlx_lm.server has no ignore_eos/min_tokens, so EOS ids
  are banned with logit_bias instead. Ollama's API has none of the three, so
  its output length cannot be forced: short outputs are counted and
  reported rather than excluded, and this is stated as a limitation.

## D10. Keep Ollama, state unforced output length as a limitation — 2026-12-21

- **Decision (Jin Lin):** keep Ollama and write its lack of output-length
  control up as a limitation, rather than dropping it. See DESIGN.md › Limitations.
