#!/usr/bin/env python
"""Fast, economical development commands (Milestone 7.3.5 workflow addendum).

Examples
--------
    python scripts/dev.py test tests.ai.test_ai_accounting        # L1 targeted module (no network/AI)
    python scripts/dev.py report <frozen-report.json> --out r.md   # regenerate report, zero external calls
    python scripts/dev.py revalue <report.json> --ticker NFLX --set revenue_growth=0.04
    python scripts/dev.py redflags <report.json> --ticker NFLX     # rerun red-flag engine offline
    python scripts/dev.py offline-replay NFLX --cache-dir .cache/invest/dev/analyze --depth deep
    python scripts/dev.py timings                                  # measure L1-L3 tier timings
    python scripts/dev.py ai-cache-check                           # deterministic AI cache hit/miss demo

All commands run offline (INVEST_OFFLINE=1) unless a live experiment is explicitly requested; any unexpected
external request raises rather than silently going live. NEVER delete real caches to simulate cold starts —
use a dedicated experimental cache directory.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("INVEST_OFFLINE", "1")


def _parse_override(values: list[str]) -> dict[str, list[float]]:
    overrides: dict[str, list[float]] = {}
    for item in values or []:
        metric, _, raw = item.partition("=")
        if not metric or not raw:
            raise SystemExit(f"--set expects metric=v1,v2,... (got {item!r})")
        overrides[metric] = [float(part) for part in raw.split(",") if part.strip()]
    return overrides


def cmd_report(args) -> int:
    from invest.dev.replay import load_analysis_report, regenerate_report

    report = load_analysis_report(args.report)
    markdown = regenerate_report(report)
    if args.out:
        Path(args.out).write_text(markdown, encoding="utf-8")
        print(f"wrote {args.out} ({len(markdown)} chars)")
    else:
        print(markdown)
    return 0


def cmd_redflags(args) -> int:
    from invest.dev.replay import load_analysis_report, rerun_redflags

    report = load_analysis_report(args.report)
    result = rerun_redflags(report, ticker=args.ticker)
    findings = result.get("findings") or []
    summary = result.get("summary") or {}
    payload = {"ticker": args.ticker, "findings": len(findings), "summary": summary}
    print(json.dumps(payload, indent=2)[:4000])
    return 0


def cmd_revalue(args) -> int:
    from invest.dev.replay import load_analysis_report, recompute_valuation

    report = load_analysis_report(args.report)
    out = recompute_valuation(report, ticker=args.ticker, assumption_overrides=_parse_override(args.set))
    summary = {
        "ticker": out["ticker"],
        "base_value_per_share_before": out["base_value_per_share_before"],
        "base_value_per_share_after": out["base_value_per_share_after"],
        "overrides": out["overrides"],
    }
    print(json.dumps(summary, indent=2))
    return 0


def cmd_test(args) -> int:
    modules = args.modules or ["tests.ai.test_ai_accounting"]
    env = dict(os.environ, INVEST_OFFLINE="1")
    cmd = [str(ROOT / "scripts" / "run-tests.sh"), "uv", "run", "python", "-m", "unittest", *modules]
    return subprocess.call(cmd, cwd=str(ROOT), env=env)


def cmd_offline_replay(args) -> int:
    """Run the real production analyze pipeline offline against a recorded cache (zero external calls)."""
    out = Path(args.out) if args.out else Path(args.cache_dir) / f"{args.ticker.lower()}_offline.json"
    env = dict(os.environ, INVEST_OFFLINE="1")
    cmd = [
        str(ROOT / "scripts" / "run-tests.sh"),
        "uv",
        "run",
        "python",
        "-m",
        "invest",
        "analyze",
        args.ticker,
        "--offline",
        "--cache-dir",
        str(args.cache_dir),
        "--research-depth",
        args.depth,
        "--budget",
        "0.0",
        "--format",
        "json",
        "--output",
        str(out),
    ]
    if args.as_of:
        cmd += ["--as-of", args.as_of]
    started = time.perf_counter()
    rc = subprocess.call(cmd, cwd=str(ROOT), env=env)
    elapsed = round(time.perf_counter() - started, 3)
    payload = {"ticker": args.ticker, "depth": args.depth, "exit_code": rc, "elapsed_seconds": elapsed, "output": str(out)}
    if out.exists():
        report = json.loads(out.read_text(encoding="utf-8"))
        result = (report.get("results") or [{}])[0]
        payload["base_value_per_share"] = (result.get("valuation") or {}).get("base_value_per_share")
        payload["analysis_status"] = (result.get("analysis_status") or {}).get("status")
        payload["ai_efficiency"] = report.get("ai_efficiency")
    print(json.dumps(payload, indent=2))
    return rc


def cmd_timings(_args) -> int:
    """Measure tier timings (L1 targeted, L2 component, L3 offline replay when a cache is given)."""
    import unittest

    results: dict[str, float] = {}
    # L1: one affected unit-test module (no network/AI)
    started = time.perf_counter()
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName("tests.ai.test_ai_accounting")
    with Path(os.devnull).open("w", encoding="utf-8") as sink:
        unittest.TextTestRunner(verbosity=0, stream=sink).run(suite)
    results["L1_targeted_module_seconds"] = round(time.perf_counter() - started, 3)
    # L2: isolated component stages on a frozen report (valuation, report, red flags)
    frozen = ROOT / "docs" / "audit" / "m7_2g1_nflx_deep.json"
    if frozen.exists():
        from invest.dev.replay import load_analysis_report, recompute_valuation, regenerate_report, rerun_redflags

        report = load_analysis_report(frozen)
        for label, fn in (
            ("L2_report_regen_seconds", regenerate_report),
            ("L2_isolation_valuation_seconds", lambda rep: recompute_valuation(rep, assumption_overrides={"revenue_growth": [0.04]})),
            ("L2_redflags_seconds", rerun_redflags),
        ):
            t = time.perf_counter()
            fn(report)
            results[label] = round(time.perf_counter() - t, 3)
    print(json.dumps(results, indent=2))
    return 0


def cmd_ai_cache_check(_args) -> int:
    import tempfile

    from invest.ai.result_cache import AIConclusionCache
    from invest.dev.ai_substitutes import ScriptedAI

    # Deterministic demonstration: identical request -> cache hit; changed prompt -> miss.

    with tempfile.TemporaryDirectory() as tmp:
        cache = AIConclusionCache(tmp)
        ai = ScriptedAI({"forecast": {"ok": True}})
        base = dict(model="gpt-6.1-terra", role="forecast", prompt_version="v1", system="sys", user="evidence-A", max_output_tokens=500)
        key = cache.key(**base)
        first = ai.chat_json(**{"role": "forecast", "system": "sys", "user": "evidence-A"})
        cache.put(key, role="forecast", model="gpt-6.1-terra", prompt_version="v1", payload=first)
        hit = cache.get(key)
        changed_key = cache.key(**{**base, "user": "evidence-B"})
        print(
            json.dumps(
                {
                    "identical_request_hit": hit == first,
                    "changed_prompt_miss": cache.get(changed_key) is None,
                    "key_covers_output_limit": cache.key(**{**base, "max_output_tokens": 501}) != key,
                },
                indent=2,
            )
        )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fast development commands (offline by default).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_test = sub.add_parser("test", help="Run targeted test modules via the locked runner.")
    p_test.add_argument("modules", nargs="*")
    p_test.set_defaults(func=cmd_test)

    p_report = sub.add_parser("report", help="Regenerate Markdown from a frozen report (zero external calls).")
    p_report.add_argument("report")
    p_report.add_argument("--out", default=None)
    p_report.set_defaults(func=cmd_report)

    p_red = sub.add_parser("redflags", help="Rerun the red-flag engine on a frozen report.")
    p_red.add_argument("report")
    p_red.add_argument("--ticker", default=None)
    p_red.set_defaults(func=cmd_redflags)

    p_rev = sub.add_parser("revalue", help="Recompute valuation from a frozen report with optional assumption overrides.")
    p_rev.add_argument("report")
    p_rev.add_argument("--ticker", default=None)
    p_rev.add_argument("--set", action="append", default=[], help="metric=v1,v2,...")
    p_rev.set_defaults(func=cmd_revalue)

    p_rep = sub.add_parser("offline-replay", help="Run the production analyze pipeline offline against a recorded cache.")
    p_rep.add_argument("ticker")
    p_rep.add_argument("--cache-dir", required=True)
    p_rep.add_argument("--depth", default="standard", choices=("quick", "standard", "deep"))
    p_rep.add_argument("--as-of", default=None)
    p_rep.add_argument("--out", default=None)
    p_rep.set_defaults(func=cmd_offline_replay)

    p_tim = sub.add_parser("timings", help="Measure tier timings (L1-L2, plus L3 if applicable).")
    p_tim.set_defaults(func=cmd_timings)

    p_ai = sub.add_parser("ai-cache-check", help="Deterministic AI cache hit/miss/invalidation demo.")
    p_ai.set_defaults(func=cmd_ai_cache_check)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
