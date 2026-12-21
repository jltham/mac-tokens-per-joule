# Running on the MacBook

## One-off setup

1. **Battery (D1).** `brew install batt`, then `sudo batt limit <current %>` so
   the battery neither charges nor discharges on the adapter. Check with
   `ioreg -rn AppleSmartBattery | grep -E 'IsCharging|InstantAmperage'`:
   `IsCharging = No` and amperage near 0. The harness logs this every 2 s and
   excludes any phase where it moved.
2. **Plug.** Shelly on the same Wi-Fi. Plug *only the MacBook adapter* into it.
   Check: `curl http://<ip>/rpc/Switch.GetStatus?id=0` returns `apower`.
   Sanity-check plug accuracy against a known resistive load (e.g. a kettle's
   rated wattage is too high; an incandescent bulb is better) before trusting it.
3. **powermetrics without a password prompt.** Add to sudoers via `sudo visudo -f /etc/sudoers.d/powermetrics`:
   `<you> ALL=(root) NOPASSWD: /usr/bin/powermetrics`
4. **Engines.** `pip install mlx-lm vllm-metal`, `brew install llama.cpp ollama`.
   Record versions; the harness also records them per block.
5. **Models.** `cp configs/m4.example.toml configs/m4.toml`, then download every
   model before the campaign so downloads never land in a measured window
   (`huggingface-cli download <id>`, `ollama pull qwen3:8b`, and one
   `llama-server -hf <id>` start each). Check token-exact prompts work:
   `python -c "from mtpj.synth import HFTok, make_prompt; t=HFTok('Qwen/Qwen3-8B'); print(make_prompt(t, 8192, 1)[1])"` prints 8192.
6. `pip install -e '.[dev]' && pytest` (≈1 min).

## Before every sitting

- Lid open, display brightness fixed (or lid closed with external display off: pick one and keep it).
- Quit everything else; turn off Spotlight indexing and Time Machine for the session.
- Low Power Mode off; same power adapter every time.
- Note room temperature in `runs/<name>/sittings.md`.
- Ollama: quit the menu-bar app (the harness starts its own `ollama serve` on port 8084).

## Run

```
python -m mtpj plan   --config configs/m4.toml --out runs/main
python -m mtpj run    --config configs/m4.toml --out runs/main --max-blocks 10
python -m mtpj status --config configs/m4.toml --out runs/main
python -m mtpj.report runs/main
```

`run` resumes where it stopped; each block is ~6-8 min. Don't touch the Mac while it runs.
