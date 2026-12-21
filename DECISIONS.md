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
