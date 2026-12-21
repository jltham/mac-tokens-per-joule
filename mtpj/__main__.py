"""CLI: python -m mtpj {plan,run,status} --config configs/m4.toml --out runs/<name>"""
from __future__ import annotations

import argparse
from pathlib import Path

from .campaign import Campaign


def main() -> None:
    ap = argparse.ArgumentParser(prog="mtpj")
    ap.add_argument("cmd", choices=["plan", "run", "status"])
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--max-blocks", type=int, default=None, help="stop after N blocks (for sittings)")
    ap.add_argument("--no-wall", action="store_true")
    ap.add_argument("--no-powermetrics", action="store_true")
    ap.add_argument("--no-battery", action="store_true")
    a = ap.parse_args()
    c = Campaign(a.config, a.out, wall=not a.no_wall, powermetrics=not a.no_powermetrics,
                 battery=not a.no_battery)
    if a.cmd == "plan":
        p = c.plan()
        print(f"{len(p)} blocks planned -> {a.out / 'plan.json'}")
    elif a.cmd == "status":
        total, todo = len(c.plan()), len(c.pending())
        print(f"{total - todo}/{total} blocks done, {todo} pending")
    else:
        c.run(a.max_blocks)


if __name__ == "__main__":
    main()
