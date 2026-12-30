"""``invest ai`` CLI group: usage, budget, cache stats, cost estimate, benchmark, diagnostics (Milestone 7.3.5).

Reads the persisted usage ledger (``<root>/ai/usage/ledger.jsonl``) and HTTP metrics to expose AI expenditure
and efficiency without any billable inference. ``estimate`` performs a dry-run cost projection and never calls
the provider.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..ai.benchmark import reconstruct as _reconstruct
from ..ai.pricing import MODEL_PRICING, compute_cost_usd, usd_to_eur
from ..ai.provider import (
    SUPPORTED_AI_PROVIDERS,
    argparse_default_ai_model,
    configured_ai_api_key,
    global_ai_reasoning_effort,
    parse_ai_task_routes,
    resolve_ai_config,
    resolve_ai_provider,
)
from ..ai.usage_ledger import UsageLedger, aggregate
from ..config import env

# Conservative default per-ticker AI profile used by ``estimate`` when no history exists. Derived from the
# 7.2G baseline reconstruction (NFLX/ADBE-like operating companies): typical input/output/role mix per depth.
_DEFAULT_DEPTH_PROFILE = {
    "quick": {"calls": 9, "input_tokens": 52_000, "cached_input_tokens": 0, "output_tokens": 9_000},
    "standard": {"calls": 13, "input_tokens": 68_000, "cached_input_tokens": 0, "output_tokens": 15_000},
    "deep": {"calls": 18, "input_tokens": 92_000, "cached_input_tokens": 0, "output_tokens": 22_000},
}


def default_usage_root() -> Path:
    """Resolve the AI usage base root (env INVEST_AI_USAGE_ROOT or .cache/invest).

    ``UsageLedger(root)`` appends ``ai/usage`` so ``root`` is the cache base, not ``.../ai``.
    """
    return Path(env("INVEST_AI_USAGE_ROOT") or env("INVEST_CACHE_DIR") or ".cache/invest")


def _emit(payload, *, output: str | None, output_format: str) -> None:
    if output:
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return
    if output_format == "json":
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    print(_render_text(payload))


def _render_text(payload) -> str:
    command = payload.get("command") if isinstance(payload, dict) else None
    if command == "usage":
        return _render_usage(payload)
    if command == "budget":
        return _render_budget(payload)
    if command == "cache-stats":
        return _render_cache_stats(payload)
    if command == "estimate":
        return _render_estimate(payload)
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _money(value: float) -> str:
    return f"€{value:,.4f}"


def _render_usage(payload: dict) -> str:
    totals = payload["totals"]
    period = payload["period"]
    call_line = f"AI usage ({period}): {totals['calls']} calls, {totals['billed_calls']} billed, {totals['local_cache_calls']} local-cache, {totals['provider_prompt_cache_calls']} prompt-cache"
    token_line = f"  input={totals['input_tokens']:,} (cached {totals['cached_input_share'] * 100:.1f}%) output={totals['output_tokens']:,} reasoning={totals['reasoning_tokens']:,}"
    lines = [
        call_line,
        token_line,
        f"  estimated cost={_money(totals['cost_eur'])}  retries={totals['retry_calls']}  avg latency={totals['avg_latency_ms']:.0f}ms",
    ]
    group_by = payload.get("group_by")
    if group_by and payload.get("groups"):
        lines.append(f"  by {group_by}:")
        for key, bucket in payload["groups"].items():
            lines.append(f"    {key:32s} calls={bucket['calls']:4d} cost={_money(bucket['cost_eur'])} cached={bucket['cached_input_share'] * 100:.0f}%")
    return "\n".join(lines)


def _render_budget(payload: dict) -> str:
    return f"AI budget: cap {_money(payload['budget_eur'])} · spent (ledger) {_money(payload['spent_eur'])} · remaining {_money(payload['remaining_eur'])}"


def _render_cache_stats(payload: dict) -> str:
    lines = [f"AI cache stats (requests={payload['requests']}, cache_hits={payload['cache_hits']}, hit_rate={payload['hit_rate'] * 100:.1f}%)"]
    for source, count in payload.get("by_source", {}).items():
        lines.append(f"  {source:24s} {count}")
    return "\n".join(lines)


def _render_estimate(payload: dict) -> str:
    lines = [f"AI cost estimate for {payload['ticker']} ({payload['research_depth']}):"]
    lines.append(f"  expected {_money(payload['expected_eur'])} · conservative upper bound {_money(payload['upper_bound_eur'])}")
    lines.append(f"  ~{payload['calls']} calls · input {payload['input_tokens']:,} · output {payload['output_tokens']:,} · basis={payload['basis']}")
    return "\n".join(lines)


def handle_ai_usage(args) -> None:
    """Print AI usage/expenditure from the ledger, optionally grouped."""
    root = Path(args.usage_root) if getattr(args, "usage_root", None) else default_usage_root()
    records = UsageLedger(root).read()
    result = aggregate(records, group_by=getattr(args, "by", None), period=getattr(args, "period", "all"))
    payload = {"command": "usage", "usage_root": str(root), **result}
    _emit(payload, output=getattr(args, "output", None), output_format=getattr(args, "output_format", "text"))


def handle_ai_budget(args) -> None:
    """Print the budget cap vs ledger spend and remaining."""
    root = Path(args.usage_root) if getattr(args, "usage_root", None) else default_usage_root()
    records = UsageLedger(root).read()
    agg = aggregate(records, period=getattr(args, "period", "month"))
    budget = float(getattr(args, "budget", None) or env("INVEST_AI_ALLOWANCE_EUR", "15"))
    spent = float(agg["totals"]["cost_eur"])
    payload = {
        "command": "budget",
        "budget_eur": round(budget, 6),
        "spent_eur": round(spent, 6),
        "remaining_eur": round(budget - spent, 6),
    }
    _emit(payload, output=getattr(args, "output", None), output_format=getattr(args, "output_format", "text"))


def _cache_stats_from_metrics(metrics_path: Path, provider: str | None = None) -> dict:
    try:
        data = json.loads(metrics_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    selected = resolve_ai_provider(provider)
    bucket = (data.get("providers") or {}).get(selected) or {}
    return {
        "requests": int(bucket.get("requests", 0)),
        "cache_hits": int(bucket.get("cache_hits", 0)),
    }


def handle_ai_cache_stats(args) -> None:
    """Print local HTTP cache hit rate and AI cache-source counts."""
    cache_dir = Path(args.cache_dir) if getattr(args, "cache_dir", None) else Path(env("INVEST_CACHE_DIR") or ".cache/invest")
    metrics = {}
    for candidate in (cache_dir / "http" / "metrics.json", cache_dir / "metrics.json", cache_dir / "_ai_cache" / "metrics.json"):
        metrics = _cache_stats_from_metrics(candidate)
        if metrics:
            break
    requests = metrics.get("requests", 0)
    hits = metrics.get("cache_hits", 0)
    root = Path(args.usage_root) if getattr(args, "usage_root", None) else default_usage_root()
    records = UsageLedger(root).read()
    by_source: dict[str, int] = {}
    for record in records:
        by_source[record.cache_source] = by_source.get(record.cache_source, 0) + 1
    payload = {
        "command": "cache-stats",
        "cache_dir": str(cache_dir),
        "requests": requests,
        "cache_hits": hits,
        "hit_rate": round(hits / requests, 4) if requests else 0.0,
        "by_source": by_source,
    }
    _emit(payload, output=getattr(args, "output", None), output_format=getattr(args, "output_format", "text"))


def estimate_ticker(ticker: str, depth: str, *, usage_root: Path | None = None, model: str | None = None, provider: str | None = None, margin: float = 1.6) -> dict:
    """Project the cost of analysing ``ticker`` at ``depth`` without calling the provider.

    Uses the per-ticker history from the usage ledger when available (for the requested ticker, nearest depth
    by call count); otherwise a conservative depth default. The upper bound applies ``margin`` to expected.
    The model defaults to the selected provider's default (``INVEST_AI_PROVIDER``/``INVEST_AI_MODEL``);
    an explicit model determines the provider when no provider is configured, and a mismatched or
    unpriced model fails closed instead of silently repricing at another provider's rates.
    """
    _config = resolve_ai_config(provider, model=model)
    model = _config.model
    profile = dict(_DEFAULT_DEPTH_PROFILE.get(depth, _DEFAULT_DEPTH_PROFILE["standard"]))
    basis = "depth_default"
    root = usage_root or default_usage_root()
    records = [r for r in UsageLedger(root).read() if (r.ticker or "").upper() == ticker.upper() and r.cache_source not in {"local_cache", "ai_result_cache"} and (r.input_tokens or r.output_tokens)]
    if records:
        profile = {
            "calls": profile["calls"],
            "input_tokens": round(sum(r.input_tokens for r in records) / len(records) * profile["calls"]),
            "cached_input_tokens": round(sum(r.cached_input_tokens for r in records) / len(records) * profile["calls"]),
            "output_tokens": round(sum(r.output_tokens for r in records) / len(records) * profile["calls"]),
        }
        basis = "ledger_history"
    expected_usd = compute_cost_usd(
        model,
        input_tokens=profile["input_tokens"],
        cached_input_tokens=profile["cached_input_tokens"],
        output_tokens=profile["output_tokens"],
    )
    expected_eur = usd_to_eur(expected_usd)
    return {
        "command": "estimate",
        "ticker": ticker.upper(),
        "research_depth": depth,
        "provider": _config.provider,
        "model": model,
        "calls": profile["calls"],
        "input_tokens": profile["input_tokens"],
        "output_tokens": profile["output_tokens"],
        "expected_eur": round(expected_eur, 6),
        "upper_bound_eur": round(expected_eur * margin, 6),
        "basis": basis,
        "note": "--estimate-only performs no billable inference. Task routes (INVEST_AI_TASK_ROUTES) can alter actual per-role provider/model costs.",
    }


def handle_ai_estimate(args) -> None:
    """Print a dry-run cost estimate for a ticker (no billable inference)."""
    root = Path(args.usage_root) if getattr(args, "usage_root", None) else default_usage_root()
    payload = estimate_ticker(args.ticker, getattr(args, "research_depth", "standard"), usage_root=root, model=getattr(args, "model", None))
    _emit(payload, output=getattr(args, "output", None), output_format=getattr(args, "output_format", "text"))


def handle_ai_diagnostics(args) -> None:
    """Print AI configuration and ledger diagnostics (privacy-safe)."""
    root = Path(args.usage_root) if getattr(args, "usage_root", None) else default_usage_root()
    ledger_path = UsageLedger(root).path
    records = UsageLedger(root).read()
    agg = aggregate(records)
    _config = resolve_ai_config()
    payload = {
        "command": "diagnostics",
        "usage_root": str(root),
        "ledger_path": str(ledger_path),
        "ledger_exists": ledger_path.exists(),
        "ledger_records": len(records),
        "provider": _config.provider,
        "model": _config.model,
        "reasoning_effort": global_ai_reasoning_effort(),
        "task_routes": {key: route.to_dict() for key, route in sorted(parse_ai_task_routes().items())},
        "api_key_env_var": _config.api_key_env_var,
        "api_key_configured": bool((env(_config.api_key_env_var) or "").strip()),
        "provider_keys": {provider_id: bool(configured_ai_api_key(provider_id)) for provider_id in SUPPORTED_AI_PROVIDERS},
        "configured_models": sorted(MODEL_PRICING),
        "budget_eur": float(env("INVEST_AI_ALLOWANCE_EUR", "15")),
        "spent_eur": round(agg["totals"]["cost_eur"], 6),
        "privacy": "ledger stores role/model/public ticker/tokens/cost only; no prompts, evidence, holdings or credentials.",
    }
    _emit(payload, output=getattr(args, "output", None), output_format=getattr(args, "output_format", "text"))


def handle_ai_benchmark(args) -> None:
    """Reconstruct cost from a stored response cache (offline, no inference)."""
    # Offline: reconstruct from a stored response cache if given; never billable.
    cache_root = Path(args.cache_root) if getattr(args, "cache_root", None) else None
    if cache_root is None:
        payload = {"command": "benchmark", "status": "no_cache_root", "note": "Pass --cache-root to reconstruct from stored responses."}
    else:
        report = _reconstruct(cache_root, getattr(args, "model", None), simulate=bool(getattr(args, "simulate", False)))
        payload = {"command": "benchmark", **report}
    _emit(payload, output=getattr(args, "output", None), output_format=getattr(args, "output_format", "text"))


def add_ai_parser(subparsers) -> None:
    """Register the ``invest ai`` command group."""
    ai_parser = subparsers.add_parser("ai", help="AI usage, budget, cache stats, cost estimate and diagnostics (7.3.5)")
    ai_sub = ai_parser.add_subparsers(dest="ai_command", required=True)

    def _common(parser, *, with_period=True):
        parser.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
        parser.add_argument("--output", default=None)
        parser.add_argument("--usage-root", dest="usage_root", default=None, help="AI usage ledger root (default INVEST_AI_USAGE_ROOT or .cache/invest/ai)")
        if with_period:
            parser.add_argument("--period", default="all", choices=("day", "week", "month", "all"))

    usage = ai_sub.add_parser("usage", help="AI expenditure and token usage from the ledger")
    _common(usage)
    usage.add_argument("--by", default=None, choices=("role", "model", "provider", "ticker", "stage", "cache_source", "period"), help="Group the breakdown")
    usage.set_defaults(ai_handler=handle_ai_usage)

    budget = ai_sub.add_parser("budget", help="Budget cap vs ledger spend and remaining")
    _common(budget)
    budget.add_argument("--budget", type=float, default=None, help="Override the configured monthly cap (EUR)")
    budget.set_defaults(ai_handler=handle_ai_budget)

    cache = ai_sub.add_parser("cache-stats", help="Local HTTP cache hit rate and AI cache-source counts")
    _common(cache, with_period=False)
    cache.add_argument("--cache-dir", default=None, help="Cache dir containing metrics.json (default INVEST_CACHE_DIR)")
    cache.set_defaults(ai_handler=handle_ai_cache_stats)

    estimate = ai_sub.add_parser("estimate", help="Dry-run cost estimate for a ticker (no billable inference)")
    estimate.add_argument("ticker")
    estimate.add_argument("--research-depth", dest="research_depth", choices=("quick", "standard", "deep"), default="standard")
    estimate.add_argument("--model", default=argparse_default_ai_model())
    _common(estimate, with_period=False)
    estimate.set_defaults(ai_handler=handle_ai_estimate)

    benchmark = ai_sub.add_parser("benchmark", help="Reconstruct cost from a stored response cache (offline)")
    benchmark.add_argument("--cache-root", dest="cache_root", default=None, help="Response cache dir to reconstruct")
    benchmark.add_argument("--model", default=None, help="Expected stored model (default: price by stored provenance)")
    benchmark.add_argument("--simulate", action="store_true", help="Deliberately reprice every stored body at --model")
    _common(benchmark, with_period=False)
    benchmark.set_defaults(ai_handler=handle_ai_benchmark)

    diagnostics = ai_sub.add_parser("diagnostics", help="AI configuration and ledger diagnostics")
    _common(diagnostics, with_period=False)
    diagnostics.set_defaults(ai_handler=handle_ai_diagnostics)


def handle_ai(args) -> None:
    """Dispatch an ``invest ai`` subcommand to its handler."""
    args.ai_handler(args)
