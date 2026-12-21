# mac-tokens-per-joule — design (DRAFT, decisions open)

Status: proposal. Items marked **DECISION** are Jin Lin's to make; the reasoning
goes in `DECISIONS.md` once made.

## Question

How many output tokens per joule does local LLM inference get on an Apple M4
(32 GB unified memory), and how much does the answer depend on (a) the runtime,
(b) model size and quantisation, and (c) *how you measure power*?

Headline metric (D5): **gross wall energy, as prefill tokens/J and decode tokens/J**.
Reported alongside: tokens/s, idle baseline, and the same metrics from `powermetrics`.

## What gets measured

| Signal | Source | Rate | Notes |
|---|---|---|---|
| Wall power (W) and cumulative energy (Wh) | Smart plug, local API | ~1 Hz (plug dependent) | Ground truth. Includes PSU loss, fans, SSD, idle SoC. |
| CPU / GPU / ANE power (mW) | `sudo powermetrics --samplers cpu_power,gpu_power -i 200` | 5 Hz | Package-level estimate, not a meter. Excludes DRAM-to-wall losses etc. |
| Thermal pressure | `powermetrics --samplers thermal` | 5 Hz | Gate for steady state; flag throttled runs. |
| Token timings | Runtime's own counters (prompt eval / eval counts and durations) | per request | Cross-checked against wall-clock timestamps from the harness. |

The two power traces are aligned on a shared monotonic clock. The gap between
them (wall − powermetrics) is reported per run, not hidden.

## Phases (per run)

1. **Idle baseline** — 60 s, model not loaded, display off, measure wall W.
2. **Load** — load the model; record load time and energy (reported separately).
3. **Warm-up** — N requests discarded until tok/s and SoC temperature are
   within a tolerance band (steady-state rule, see below).
4. **Prefill block** — long prompt, `max_tokens=1`, repeated for ≥ 30 s so the
   plug sees enough samples.
5. **Decode block** — short prompt, fixed long output (`ignore_eos`, fixed
   `max_tokens`), repeated for ≥ 60 s.
6. **Concurrency sweep** — 1, 2, 4, 8 parallel streams (server runtimes only).
7. **Cool-down** — back to idle, re-measure baseline to detect drift.

Energy for a block = ∫ wall power over the block − (idle W × block duration),
and both the gross and net numbers are kept.

## Held constant across runtimes

- Same model weights family and as-close-as-possible quant (see DECISION 3)
- Same prompt set (fixed, versioned, token counts recorded per tokenizer)
- Greedy decoding, temperature 0, fixed seed, fixed output length
- Same context length setting
- macOS power mode, display off, no other apps, Wi-Fi on (plug needs it), same ambient
- Each runtime driven through its HTTP server (OpenAI-compatible) so harness
  overhead is identical

## Rigour

- ≥ 5 repeats per cell, randomised cell order (so thermal drift and time of
  day do not line up with runtime), report median and IQR / 95% CI
- Steady-state rule: rolling tok/s CV < 3% and SoC temp change < 1 °C/min
- Idle baseline before and after every cell; discard cell if drift > X W
- Every run writes a manifest: versions, git SHA, model hash, macOS build,
  ambient temp (manual), plug model

## Matrix (proposed, to be cut down)

Models: ~1B, ~3-4B, ~7-8B, ~14B, maybe ~30B MoE at 4-bit.
Quants: 4-bit for all; 8-bit and bf16 where they fit.
Engines (D7): mlx-lm (`mlx_lm.server`), llama.cpp (`llama-server`), vllm-metal (`vllm serve`). Wrapper: Ollama (backend pinned).

## Known traps

- **MacBook battery**: if this is a laptop, the plug measures charging, not
  inference. Needs battery at 100% with charging held, or a Mac mini.
- **Plug resolution**: 1 Hz sampling and coarse energy counters mean short
  runs are noise. Blocks must be long.
- **Ollama now has an MLX engine (preview, March 2026)**: "Ollama vs MLX"
  may be comparing MLX to itself plus a server wrapper.
- **Quant formats are not equal**: MLX 4-bit (group 64) vs GGUF Q4_K_M differ
  in bits per weight and quality. Equal names ≠ equal work.
- **powermetrics needs sudo** and its own sampling costs a little power.

## Implementation notes (added while building)

- **Prefix caching would fake prefill.** Repeating one prompt lets engines reuse
  the cached prefix, so "prefill" would do almost nothing. Every request gets a
  unique first line, and caching is disabled in each engine's flags.
- **Fixed output length is not guaranteed everywhere.** `ignore_eos` is honoured
  by llama.cpp and vLLM; mlx-lm and Ollama may stop at EOS. Tokens/J uses
  actual generated tokens, so the metric stays valid, but per-request work can
  differ. The decode prompt asks for a long essay to make early stops rare.
- **Unit of randomisation = one model load** (engine × model × repeat), not a
  single cell, so a repeat includes load variance. With ~40 engine-model
  combinations × 5 repeats at ~7 min, the full matrix is closer to 20-25 h than
  15 h. Trim models or repeats in the config if needed.
