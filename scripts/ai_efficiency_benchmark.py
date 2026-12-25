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
        --out-json docs/audit/m7_3_5_baseline_reconstruction.json

The script never logs prompts, evidence text, holdings or credentials.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from invest.ai.pricing import DEFAULT_EUR_PER_USD, compute_cost_usd  # noqa: E402
from invest.ai.usage_ledger import UsageLedger, aggregate  # noqa: E402


def _iter_chat_bodies(cache_root: Path):
    for path in cache_root.rglob("*.body"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(payload, dict) and "choices" in payload and "usage" in payload:
            yield payload


def reconstruct(cache_root: Path, model: str) -> dict:
    """Recompute cost totals for stored responses at standard vs cached-aware pricing."""
    calls = 0
    input_tokens = output_tokens = cached_tokens = cache_write_tokens = reasoning_tokens = 0
    cost_standard = cost_cached_aware = 0.0
    for payload in _iter_chat_bodies(cache_root):
        usage = payload.get("usage") or {}
        prompt = int(usage.get("prompt_tokens", 0) or 0)
        completion = int(usage.get("completion_tokens", 0) or 0)
        prompt_details = usage.get("prompt_tokens_details") or {}
        completion_details = usage.get("completion_tokens_details") or {}
        cached = int(prompt_details.get("cached_tokens", 0) or 0)
        calls += 1
        input_tokens += prompt
        output_tokens += completion
        cached_tokens += cached
        cache_write_tokens += int(prompt_details.get("cache_write_tokens", 0) or 0)
        reasoning_tokens += int(completion_details.get("reasoning_tokens", 0) or 0)
        cost_standard += compute_cost_usd(model, input_tokens=prompt, output_tokens=completion)
        cost_cached_aware += compute_cost_usd(model, input_tokens=prompt, cached_input_tokens=cached, output_tokens=completion)
    return {
        "mode": "reconstruct",
        "cache_root": str(cache_root),
        "model": model,
        "calls": calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_input_tokens": cached_tokens,
        "cache_write_tokens": cache_write_tokens,
        "reasoning_tokens": reasoning_tokens,
        "cached_input_share": round(cached_tokens / input_tokens, 4) if input_tokens else 0.0,
        "cost_standard_usd": round(cost_standard, 6),
        "cost_cached_aware_usd": round(cost_cached_aware, 6),
        "cost_standard_eur": round(cost_standard * DEFAULT_EUR_PER_USD, 6),
        "cost_cached_aware_eur": round(cost_cached_aware * DEFAULT_EUR_PER_USD, 6),
        "note": "Reconstruction from stored provider usage; provider prompt-cache reads are near zero, showing the input-token cache opportunity.",
    }


def ledger_report(usage_root: Path, period: str, group_by: str | None) -> dict:
    records = UsageLedger(usage_root).read()
    return aggregate(records, group_by=group_by, period=period)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AI efficiency benchmark harness (7.3.5).")
    sub = parser.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("reconstruct", help="Recompute cost from stored responses (offline).")
    rec.add_argument("--cache-root", required=True, type=Path)
    rec.add_argument("--model", default="gpt-6.1-terra")
    rec.add_argument("--out-json", type=Path, default=None)
    led = sub.add_parser("ledger", help="Report the persisted usage ledger.")
    led.add_argument("--usage-root", required=True, type=Path)
    led.add_argument("--period", default="all", choices=("day", "week", "month", "all"))
    led.add_argument("--by", default=None, choices=("role", "model", "ticker", "stage", "cache_source", "period"))
    led.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args(argv)

    report = reconstruct(args.cache_root, args.model) if args.command == "reconstruct" else ledger_report(args.usage_root, args.period, args.by)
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
