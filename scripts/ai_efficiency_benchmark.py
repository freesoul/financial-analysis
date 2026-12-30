#!/usr/bin/env python
"""AI efficiency benchmark harness (Milestone 7.3.5, Work Package N).

Two modes:

* ``reconstruct`` — scan stored OpenAI response bodies (the local HTTP cache) and recompute token/cost
  totals with the *current* pricing and cached-token awareness. This is a €0 offline reconstruction of past
  expenditure and the primary before/after baseline (no live inference).
* ``run`` — execute the real ``analyze`` pipeline against a cache dir and read the resulting usage ledger
  (per-role/stage attribution). Use ``--cache-dir`` pointed at a warm cache for €0 runs; point at a fresh
  dir for cold runs (billable — respect the budget).

Examples::

    python scripts/ai_efficiency_benchmark.py reconstruct \\
        --cache-root ~/projects/financial-analysis/.cache/invest/analyze/_ai_cache \\
        --out-json .cache/invest/dev/baseline_reconstruction.json

The script never logs prompts, evidence text, holdings or credentials.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from invest.ai.benchmark import reconstruct as _reconstruct  # noqa: E402
from invest.ai.usage_ledger import UsageLedger, aggregate  # noqa: E402


def reconstruct(cache_root: Path, model: str | None = None, *, simulate: bool = False) -> dict:
    """Reconstruct cost totals for stored responses (delegates to invest.ai.benchmark)."""
    return _reconstruct(cache_root, model, simulate=simulate)


def ledger_report(usage_root: Path, period: str, group_by: str | None) -> dict:
    records = UsageLedger(usage_root).read()
    return aggregate(records, group_by=group_by, period=period)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AI efficiency benchmark harness (7.3.5).")
    sub = parser.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("reconstruct", help="Recompute cost from stored responses (offline).")
    rec.add_argument("--cache-root", required=True, type=Path)
    rec.add_argument("--model", default=None, help="Expected stored model (default: price by stored provenance)")
    rec.add_argument("--simulate", action="store_true", help="Deliberately reprice every stored body at --model")
    rec.add_argument("--out-json", type=Path, default=None)
    led = sub.add_parser("ledger", help="Report the persisted usage ledger.")
    led.add_argument("--usage-root", required=True, type=Path)
    led.add_argument("--period", default="all", choices=("day", "week", "month", "all"))
    led.add_argument("--by", default=None, choices=("role", "model", "provider", "ticker", "stage", "cache_source", "period"))
    led.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args(argv)

    report = reconstruct(args.cache_root, args.model, simulate=bool(getattr(args, "simulate", False))) if args.command == "reconstruct" else ledger_report(args.usage_root, args.period, args.by)
    return _emit(report, getattr(args, "out_json", None))


def _emit(report: dict, out_json: Path | None) -> int:
    text = json.dumps(report, indent=2)
    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {out_json}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
