"""Milestone 7.5.6 controlled real-company experiment runner.

Runs the ordinary production ``invest analyze`` CLI for the frozen statements-only cohort,
enforces the milestone AI budget ledger delta, records timings/costs and persists the
resulting full company-analysis documents for offline portfolio replay.

This is an audit/runner utility only; all research, evidence acquisition, forecasting,
valuation and eligibility logic executes inside the production pipeline.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
EXP = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_6"
COHORT_PATH = EXP / "cohort.json"
LEDGER = ROOT / ".cache" / "invest" / "ai" / "usage" / "ledger.jsonl"
RUNS_PATH = EXP / "cohort_runs.json"
LOCK_PATH = EXP / "cohort_runs.lock"
BUDGET_PATH = EXP / "ai_budget.json"
PER_RUN_CAP_EUR = 0.50
RESEARCH_DIR = ROOT / ".cache" / "reports" / "research"
ANALYZE_DIR = ROOT / ".cache" / "invest" / "analyze"
COMPANY_REPORTS = ROOT / ".cache" / "reports" / "portfolio" / "7_5_6" / "company_reports"
DEFAULT_AS_OF = "2026-12-26T19:20:00Z"
MILESTONE_BUDGET_EUR = 5.00


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _ledger_total() -> float:
    total = 0.0
    if not LEDGER.exists():
        return total
    with LEDGER.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            try:
                total += float(row.get("cost_eur") or 0.0)
            except (TypeError, ValueError):
                continue
    return total


def _load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _ensure_budget_marker() -> dict:
    marker = _load_json(BUDGET_PATH, None)
    if marker is None:
        marker = {
            "schema": "m7_5_6_ai_budget_v1",
            "milestone_budget_eur": MILESTONE_BUDGET_EUR,
            "ledger_total_at_milestone_start_eur": round(_ledger_total(), 6),
            "created_at_utc": _now(),
        }
        _write_json(BUDGET_PATH, marker)
    return marker


def _cohort() -> dict[str, dict]:
    payload = _load_json(COHORT_PATH, {})
    return {str(item["ticker"]).upper(): item for item in payload.get("items", [])}


def _ledger_pending_eur() -> float:
    marker = _ensure_budget_marker()
    already = sum(float(run.get("ledger_cost_eur") or 0.0) for run in _load_json(RUNS_PATH, {"runs": []}).get("runs", []))
    current_delta = _ledger_total() - float(marker["ledger_total_at_milestone_start_eur"])
    return max(0.0, current_delta - already)


def _summarize_result(result: dict) -> dict:
    valuation = result.get("valuation") or {}
    eligibility = result.get("eligibility") or {}
    research = result.get("research") or {}
    forecast = result.get("forecast") or {}
    dependencies = result.get("dependencies") or {}
    guidance = research.get("management_guidance_and_accuracy") or {}
    business = research.get("business_model") or {}
    adversarial = forecast.get("adversarial_review") or {}
    validated = adversarial.get("validation") or {}
    return {
        "mode": result.get("mode"),
        "analysis_status": (result.get("analysis_status") or {}).get("status"),
        "business_model_classification": business.get("classification"),
        "canonical_archetype": business.get("canonical_archetype") or (result.get("profile") or {}).get("archetype"),
        "guidance_evidence_count": guidance.get("guidance_evidence_count"),
        "structured_commitment_count": guidance.get("structured_commitment_count"),
        "independent_forecast_available": bool((forecast.get("independent_forecast") or {}).get("available")),
        "valuation_status": valuation.get("valuation_status") or result.get("valuation_status"),
        "point_estimate_justified": result.get("point_estimate_justified"),
        "base_value_per_share_conditional": result.get("base_value_per_share_conditional"),
        "publishable": bool(eligibility.get("point_estimate_publishable") or (eligibility.get("publication_evidence") or {}).get("publishable")),
        "allocation_eligible": bool(eligibility.get("eligible_for_valuation_driven_allocation")),
        "flags": eligibility.get("flags"),
        "quantified_dependency_edges": sum(1 for item in (dependencies.get("dependencies") or []) if isinstance(item, dict) and item.get("quantified"))
        or len(dependencies.get("quantified_edges") or []),
        "dependency_count": len(dependencies.get("dependencies") or dependencies.get("factors") or []),
        "adversarial_raw_high": sum(1 for c in adversarial.get("material_challenges") or [] if c.get("severity") == "high"),
        "adversarial_validated_high": validated.get("validated_high_count"),
        "adversarial_blocking_high": validated.get("blocking_high_count"),
        "adversarial_verdict": validated.get("verdict", adversarial.get("verdict")),
        "research_sections_present": sorted(k for k, v in research.items() if v),
    }


def run_ticker(
    ticker: str,
    *,
    depth: str,
    as_of: str,
    stage_cap_eur: float | None,
    max_ai_calls: int | None,
    offline: bool,
) -> dict:
    ticker = ticker.upper()
    cohort = _cohort()
    if ticker not in cohort:
        raise SystemExit(f"{ticker} is not in the frozen cohort {sorted(cohort)}")
    marker = _ensure_budget_marker()
    runs = _load_json(RUNS_PATH, {"schema": "m7_5_6_cohort_runs_v1", "milestone_start_ledger_eur": marker["ledger_total_at_milestone_start_eur"], "runs": []})
    delta_now = max(0.0, _ledger_total() - float(marker["ledger_total_at_milestone_start_eur"]))
    remaining_milestone = max(0.0, MILESTONE_BUDGET_EUR - delta_now)
    remaining_stage = remaining_milestone if stage_cap_eur is None else max(0.0, float(stage_cap_eur) - delta_now)
    cap = min(remaining_milestone, remaining_stage, PER_RUN_CAP_EUR)
    if cap <= 0:
        raise SystemExit(f"AI budget exhausted: milestone delta €{delta_now:.4f}, remaining cap €{cap:.4f}")
    run_id = f"{ticker}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    raw_dir = EXP / "raw_runs"
    raw_dir.mkdir(parents=True, exist_ok=True)
    wrapper_path = raw_dir / f"{run_id}.json"
    report_path = COMPANY_REPORTS / f"{ticker}.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "invest",
        "analyze",
        ticker,
        "--as-of",
        as_of,
        "--research-depth",
        depth,
        "--budget",
        f"{cap:.4f}",
        "--format",
        "json",
        "--output",
        str(wrapper_path),
        "--report",
        str(report_path),
    ]
    if max_ai_calls is not None:
        command += ["--max-ai-calls", str(max_ai_calls)]
    if offline:
        command.append("--offline")
    env = dict(os.environ)
    if offline:
        env["INVEST_OFFLINE"] = "1"
    started = time.monotonic()
    before = _ledger_total()
    proc = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, check=False)
    elapsed = round(time.monotonic() - started, 2)
    after = _ledger_total()
    delta = max(0.0, after - before)
    record = {
        "run_id": run_id,
        "ticker": ticker,
        "cache_slug": cohort[ticker]["cache_slug"],
        "started_at_utc": _now(),
        "depth": depth,
        "as_of": as_of,
        "command": " ".join(command),
        "returncode": proc.returncode,
        "elapsed_seconds": elapsed,
        "budget_cap_eur": round(cap, 4),
        "ledger_cost_eur": round(delta, 6),
        "stdout_tail": proc.stdout[-2000:],
        "stderr_tail": proc.stderr[-2000:],
        "wrapper_path": str(wrapper_path.relative_to(ROOT)) if wrapper_path.exists() else None,
        "report_path": str(report_path.relative_to(ROOT)) if report_path.exists() else None,
    }
    wrapper_payload = None
    if wrapper_path.exists():
        wrapper_payload = json.loads(wrapper_path.read_text(encoding="utf-8"))
        results = wrapper_payload.get("results") if isinstance(wrapper_payload, dict) else None
        if proc.returncode != 0:
            record["cli_status"] = str(wrapper_payload.get("run_status") or "non_zero_exit")
        if not results:
            record["error"] = "no analysis results in CLI output"
            proc_ok = False
        else:
            result = results[0]
            record["usage"] = wrapper_payload.get("usage") or result.get("ai_usage")
            try:
                wrapper_cost = float((record["usage"] or {}).get("estimated_cost_eur"))
                if wrapper_cost >= 0:
                    record["ledger_cost_eur"] = round(wrapper_cost, 6)
                    record["cost_source"] = "wrapper_usage"
            except (TypeError, ValueError):
                pass
            record["summary"] = _summarize_result(result)
            research_path = RESEARCH_DIR / f"{ticker}.json"
            research_path.parent.mkdir(parents=True, exist_ok=True)
            research_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            # Also replace the cache-root statements-only artifact with the full document so cache-indexed
            # decision paths and portfolio research reuse the upgraded analysis.
            cache_doc = ANALYZE_DIR / cohort[ticker]["cache_slug"] / "analysis.json"
            cache_doc.parent.mkdir(parents=True, exist_ok=True)
            cache_doc.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            record["persisted_research_path"] = str(research_path.relative_to(ROOT))
            record["persisted_cache_path"] = str(cache_doc.relative_to(ROOT))
            record["result_sha256"] = hashlib.sha256(research_path.read_bytes()).hexdigest()
            record["usable_result"] = True
            proc_ok = True
    else:
        record["error"] = f"analyze exited {proc.returncode} without output"
        proc_ok = False
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_PATH.open("w", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        runs = _load_json(RUNS_PATH, {"schema": "m7_5_6_cohort_runs_v1", "milestone_start_ledger_eur": marker["ledger_total_at_milestone_start_eur"], "runs": []})
        runs["runs"].append(record)
        runs["updated_at_utc"] = _now()
        runs["milestone_ledger_delta_eur"] = round(after - float(marker["ledger_total_at_milestone_start_eur"]), 6)
        _write_json(RUNS_PATH, runs)
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
    print(json.dumps(record, indent=1)[:4000])
    return {"ok": proc_ok, "record": record}


def preflight_ticker(ticker: str, *, depth: str = "standard", as_of: str = DEFAULT_AS_OF) -> dict:
    """Run the production analysis pipeline with a deterministic AI substitute (zero paid AI).

    Warms the shared, scoped free-evidence cache (SEC filings/releases, companyfacts, FRED/FX
    and market history) before paid inference, records cache deltas and summarizes deterministic
    stage coverage/failures. No document is persisted over the statements-only cache in this mode.
    """
    from invest.analysis.orchestrator import analyze_ticker  # pylint: disable=import-outside-toplevel
    from invest.dev.ai_substitutes import ScriptedAI  # pylint: disable=import-outside-toplevel

    ticker = ticker.upper()
    cohort = _cohort()
    if ticker not in cohort:
        raise SystemExit(f"{ticker} is not in the frozen cohort {sorted(cohort)}")
    slug = cohort[ticker]["cache_slug"]
    cache_dir = ANALYZE_DIR / slug
    before_files = {path.name for path in cache_dir.glob("*") if path.is_file()}
    before_bodies = len(list(cache_dir.glob("*.body")))
    ai = ScriptedAI()
    started = time.monotonic()
    error = None
    result = None
    try:
        result = analyze_ticker(
            ticker,
            as_of=datetime.fromisoformat(as_of),
            research_depth=depth,
            budget_eur=0.0,
            cache_dir=cache_dir,
            ai_client=ai,
        )
    except Exception as exc:
        error = f"{type(exc).__name__}: {str(exc)[:500]}"
    elapsed = round(time.monotonic() - started, 2)
    after_files = {path.name for path in cache_dir.glob("*") if path.is_file()}
    after_bodies = len(list(cache_dir.glob("*.body")))
    record = {
        "ticker": ticker,
        "cache_slug": slug,
        "as_of": as_of,
        "depth": depth,
        "elapsed_seconds": elapsed,
        "error": error,
        "ai_roles_requested": sorted({str(call.get("role")) for call in getattr(ai, "calls", [])}),
        "cache_files_added": len(after_files - before_files),
        "cache_bodies_before": before_bodies,
        "cache_bodies_after": after_bodies,
        "summary": _summarize_result(result) if isinstance(result, dict) else None,
    }
    if isinstance(result, dict):
        research = result.get("research") or {}
        record["stage_presence"] = {
            key: bool(research.get(key))
            for key in (
                "business_model",
                "financial_position",
                "sector_and_cycle",
                "management_and_governance",
                "management_guidance_and_accuracy",
                "news_and_material_developments",
                "competitive_position",
            )
        }
        record["operating_drivers"] = {
            "available": bool((result.get("operating_drivers") or {}).get("available")),
            "counts": (result.get("operating_drivers") or {}).get("counts"),
            "refusals": (result.get("operating_drivers") or {}).get("refusals"),
        }
        record["independent_operating_forecast"] = {
            "available": bool((result.get("independent_operating_forecast") or {}).get("available")),
            "classification": (result.get("independent_operating_forecast") or {}).get("forecast_classification"),
            "refusal": (result.get("independent_operating_forecast") or {}).get("refusal"),
            "limitations": ((result.get("independent_operating_forecast") or {}).get("limitations") or [])[:5],
        }
        record["claims_unresolved"] = ((result.get("profile") or {}).get("claims") or {}).get("unresolved_claims")
        peers = result.get("peers") or {}
        record["peers"] = {
            "keys": sorted(peers.keys())[:20] if isinstance(peers, dict) else None,
            "count": len(peers.get("peers") or peers.get("comparable_peers") or peers.get("basket") or []),
            "adequate": (peers.get("basket_adequacy") or {}).get("adequate"),
            "refusal": peers.get("refusal") or peers.get("reason"),
        }
        valuation = result.get("valuation") or {}
        record["valuation_diagnosis"] = {
            "keys": sorted(valuation.keys())[:30] if isinstance(valuation, dict) else None,
            "valuation_status": valuation.get("valuation_status") or result.get("valuation_status"),
            "point_estimate_justified": result.get("point_estimate_justified"),
            "refusal_reasons": result.get("point_estimate_refusal_reasons") or valuation.get("point_estimate_refusal_reasons"),
            "methods": sorted((valuation.get("methods") or {}).keys()) if isinstance(valuation.get("methods"), dict) else valuation.get("methods"),
            "cost_of_capital_status": ((result.get("cost_of_capital") or {}).get("status") if isinstance(result.get("cost_of_capital"), dict) else None),
            "assumptions_count": len((result.get("forecast") or {}).get("assumptions") or []),
        }
        eligibility = result.get("eligibility") or {}
        record["publication_diagnosis"] = {
            "point_estimate_publishable": eligibility.get("point_estimate_publishable"),
            "publication_blockers": (result.get("revalidation") or {}).get("publication_blockers"),
            "allocation_blockers": (result.get("revalidation") or {}).get("allocation_blockers"),
            "flags": eligibility.get("flags"),
        }
        record["dependencies"] = {
            "keys": sorted((result.get("dependencies") or {}).keys())[:25],
            "edges": len((result.get("dependencies") or {}).get("edges") or []),
            "quantified_edges": len((result.get("dependencies") or {}).get("quantified_edges") or []),
            "disclosed_sensitivities": len((result.get("disclosed_sensitivities") or {}).get("sensitivities") or []),
        }
    out_path = EXP / "preflight" / f"{ticker}.json"
    _write_json(out_path, record)
    print(json.dumps(record, indent=1)[:4000])
    return record


def preflight(tickers: list[str], *, depth: str = "standard", as_of: str = DEFAULT_AS_OF) -> dict:
    records = [preflight_ticker(ticker, depth=depth, as_of=as_of) for ticker in tickers]
    summary = {
        "schema": "m7_5_6_preflight_summary_v1",
        "updated_at_utc": _now(),
        "records": records,
        "success_count": sum(1 for record in records if not record.get("error")),
        "failure_count": sum(1 for record in records if record.get("error")),
        "cache_files_added_total": sum(int(record.get("cache_files_added") or 0) for record in records),
        "cache_bodies_added_total": sum(int(record.get("cache_bodies_after") or 0) - int(record.get("cache_bodies_before") or 0) for record in records),
        "paid_ai_cost_eur": 0.0,
    }
    _write_json(EXP / "preflight" / "summary.json", summary)
    return summary


def summarize_runs() -> dict:
    marker = _ensure_budget_marker()
    runs = _load_json(RUNS_PATH, {"runs": []})
    records = runs.get("runs", [])
    successful = [run for run in records if run.get("summary")]
    return {
        "milestone_start_ledger_eur": marker["ledger_total_at_milestone_start_eur"],
        "current_ledger_eur": round(_ledger_total(), 6),
        "incremental_ledger_eur": round(_ledger_total() - float(marker["ledger_total_at_milestone_start_eur"]), 6),
        "runs_attempted": len(records),
        "runs_succeeded": len(successful),
        "tickers_converted": sorted({run["ticker"] for run in successful}),
        "total_elapsed_seconds": round(sum(float(run.get("elapsed_seconds") or 0.0) for run in records), 2),
        "total_run_cost_eur": round(sum(float(run.get("ledger_cost_eur") or 0.0) for run in records), 6),
        "runs": [
            {
                "ticker": run.get("ticker"),
                "returncode": run.get("returncode"),
                "elapsed_seconds": run.get("elapsed_seconds"),
                "ledger_cost_eur": run.get("ledger_cost_eur"),
                "summary": run.get("summary"),
                "error": run.get("error"),
            }
            for run in records
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="Run production analyze for one or more frozen-cohort tickers")
    run_parser.add_argument("tickers", nargs="+")
    run_parser.add_argument("--depth", choices=("quick", "standard", "deep"), default="standard")
    run_parser.add_argument("--as-of", default=DEFAULT_AS_OF)
    run_parser.add_argument("--stage-cap-eur", type=float, default=None, help="Cumulative milestone delta cap for this checkpoint (e.g. 0.75, 3.0, 5.0)")
    run_parser.add_argument("--max-ai-calls", type=int, default=None)
    run_parser.add_argument("--offline", action="store_true")
    sub.add_parser("summary", help="Summarize cohort runs and incremental AI spend")
    pre_parser = sub.add_parser("preflight", help="Run deterministic AI-substitute production pipeline to warm free caches (zero paid AI)")
    pre_parser.add_argument("tickers", nargs="*", help="Defaults to every frozen-cohort ticker")
    pre_parser.add_argument("--depth", choices=("quick", "standard", "deep"), default="standard")
    pre_parser.add_argument("--as-of", default=DEFAULT_AS_OF)
    args = parser.parse_args(argv)
    if args.command == "summary":
        print(json.dumps(summarize_runs(), indent=2))
        return 0
    if args.command == "preflight":
        tickers = [ticker.upper() for ticker in args.tickers] or sorted(_cohort())
        summary = preflight(tickers, depth=args.depth, as_of=args.as_of)
        print(json.dumps({k: summary[k] for k in ("success_count", "failure_count", "cache_files_added_total", "cache_bodies_added_total", "paid_ai_cost_eur")}, indent=2))
        return 0
    ok = True
    for ticker in args.tickers:
        outcome = run_ticker(
            ticker,
            depth=args.depth,
            as_of=args.as_of,
            stage_cap_eur=args.stage_cap_eur,
            max_ai_calls=args.max_ai_calls,
            offline=args.offline,
        )
        ok = ok and bool(outcome["ok"])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
