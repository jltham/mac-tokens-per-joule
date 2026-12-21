# mac-tokens-per-joule — design

Status: decided (D1-D9), harness built, not yet run. Items marked **DECISION** are Jin Lin's to make; the reasoning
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

## Phases (per model load)

1. **Idle baseline** — 60 s, engine not running.
2. **Load + warm-up** — start server, send requests until decode tok/s is
   steady (CV < 3% over 3 requests). Energy recorded, reported separately.
3. **Load points** (D9), in random order. Each point = (input length,
   output length, concurrency), run for ≥ 60 s and ≥ 3 requests:
   - input sweep 128 / 512 / 2048 / 8192 tokens at output 256
   - output sweep 64 / 256 / 1024 tokens at input 512
   - concurrency 1 / 2 / 4 / 8 at (512, 256)
4. **Idle after** — 60 s, engine stopped, to detect drift.

Prompts are random, token-exact and unique per request. Prefill vs decode
energy (D5) is fitted from the two sweeps: E/request = a + b·ISL + c·OSL.

## Held constant across runtimes

- Same model weights family and as-close-as-possible quant (see DECISION 3)
- Same synthetic load: token-exact random prompts (Qwen3 tokenizer), same seeds
- Greedy decoding, temperature 0, forced output length (except Ollama, see D9)
- No prompt caching, no speculative decoding
- Same context length setting
- macOS power mode, display off, no other apps, Wi-Fi on (plug needs it), same ambient
- Each engine driven through its HTTP server (OpenAI-compatible) so harness
  overhead is identical

## Rigour

- ≥ 5 repeats per cell, randomised cell order (so thermal drift and time of
  day do not line up with runtime), report median and IQR / 95% CI
- Steady-state rule: rolling tok/s CV < 3% and SoC temp change < 1 °C/min
- Idle baseline before and after every cell; discard cell if drift > X W
- Every run writes a manifest: versions, git SHA, model hash, macOS build,
  ambient temp (manual), plug model

## Matrix

Models (D8): Qwen3 1.7B, 4B, 8B, 14B, 30B-A3B. Quant (D4): each engine's default 4-bit.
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
  the cached prefix. Superseded by D9: unique random prompts + caching off.
- **Unit of randomisation = one model load** (engine × model × repeat), so a
  repeat includes load variance. 4 engines × 5 models × 5 repeats = 100 loads
  at ~15-20 min each (9 load points + idle + load) ≈ 25-30 h of runs.

## Limitations

- **Ollama output length cannot be forced.** Its API accepts none of
  `ignore_eos`, `min_tokens` or `logit_bias`, so a request can end at EOS
  before the requested output length. Ollama is kept in the comparison
  (decision D10); every short output is counted and reported per load point,
  tokens/J uses the tokens actually generated, and Ollama's output-sweep and
  prefill/decode-split results are marked as not strictly comparable with
  the three engines that do force length.
