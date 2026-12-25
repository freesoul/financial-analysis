"""Milestone 7.5.2 WP12 — execute mandatory independent component demonstrations and record results."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(name: str, command: str, *, parse: str = "json", timeout: int = 120) -> dict:
    started = time.perf_counter()
    proc = subprocess.run(
        command,
        shell=True,
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": "src"},
        timeout=timeout,
        check=False,
    )
    wall = round(time.perf_counter() - started, 3)
    raw = proc.stdout.strip()
    parsed = None
    if parse == "json" and raw:
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
    return {
        "name": name,
        "command": command,
        "returncode": proc.returncode,
        "wall_seconds": wall,
        "stdout": parsed if parsed is not None else raw[-2000:],
        "stderr_tail": proc.stderr.strip()[-800:] if proc.stderr.strip() else None,
    }


def _acq_summary(obj: dict) -> dict:
    return {
        "status": obj.get("status"),
        "route": obj.get("route"),
        "canonical_ticker": obj.get("canonical_ticker"),
        "canonical_cik": obj.get("canonical_cik"),
        "runtime_seconds": obj.get("runtime_seconds"),
        "provider_requests": obj.get("provider_requests"),
        "cache_hits": obj.get("cache_hits"),
        "ai_calls": obj.get("ai_calls", 0),
        "ai_eur": obj.get("ai_eur", obj.get("ai_cost_eur", 0.0)),
        "completeness": {
            k: (obj.get("completeness") or {}).get(k) for k in ("status", "usable_for_fundamental_analysis", "reconciled", "reconciliation_basis", "missing_observations", "shares_basis")
        },
    }


def _stage_summary(obj: dict, stage: str) -> dict:
    outputs = obj.get("outputs") or {}
    base = {
        "stage": obj.get("stage"),
        "execution_mode": obj.get("execution_mode"),
        "elapsed_seconds": obj.get("elapsed_seconds"),
        "api_calls": obj.get("api_calls"),
        "external_calls": obj.get("api_calls"),
        "ai_calls": obj.get("ai_calls"),
        "ai_eur": obj.get("ai_eur"),
        "validation_status": (obj.get("validation") or {}).get("status"),
    }
    if stage == "debt":
        comps = outputs.get("debt_components") or {}
        base["outputs"] = {
            "business_model": comps.get("business_model"),
            "reported_total_debt": comps.get("reported_total_debt"),
            "component_total_m": comps.get("component_total_m"),
            "reported_reconciliation": comps.get("reported_reconciliation"),
            "recomputation": outputs.get("recomputation"),
        }
    elif stage in {"cash_flow", "cash-flow"}:
        base["outputs"] = {
            "cash": outputs.get("cash"),
            "free_cash_flow_m": outputs.get("free_cash_flow_m"),
            "recomputation": outputs.get("recomputation"),
        }
    elif stage == "financials":
        base["outputs"] = {
            "completeness_status": outputs.get("completeness_status"),
            "recomputation": outputs.get("recomputation"),
            "missing_priority_claims": (outputs.get("statement_components") or {}).get("missing_priority_claims"),
        }
    elif stage == "valuation_eligibility":
        base["outputs"] = {
            "point_estimate_publishable": (outputs.get("eligibility") or {}).get("point_estimate_publishable"),
            "publication_blockers": (outputs.get("publication_decision") or {}).get("blockers"),
            "translation_treatment": (outputs.get("provenance") or {}).get("translation_treatment"),
            "translation_reason": (outputs.get("provenance") or {}).get("translation_reason"),
            "stale_metric_count": (outputs.get("provenance") or {}).get("stale_metric_count"),
            "stale_metrics_used": (outputs.get("provenance") or {}).get("stale_metrics_used"),
        }
    return base


def main() -> int:
    results: list[dict] = []

    for name, ticker, _extra in (
        ("sec_20f_extraction_recorded_filing", "ASML", ""),
        ("non_sec_bank_esef_extraction", "BNP", ""),
        ("non_sec_uk_esef_extraction", "Rolls-Royce", ""),
    ):
        raw = run(name, f"INVEST_OFFLINE=1 uv run python scripts/dev.py acquire-financials --ticker '{ticker}' --offline")
        obj = raw["stdout"] if isinstance(raw["stdout"], dict) else {}
        raw["measured"] = _acq_summary(obj) if obj else raw["stdout"]
        raw["stdout"] = None
        results.append(raw)

    for name, stage, ticker, extra in (
        ("debt_reconstruction_industrial", "debt", "ASML", ""),
        ("debt_reconstruction_bank", "debt", "BNP", ""),
        ("cash_and_investment_reconciliation", "cash-flow", "ASML", ""),
        ("financial_completeness_bank", "financials", "BNP", ""),
        ("financial_completeness_reit", "financials", "WP Carey Inc", "--evidence .cache/invest/analyze/wpc/analysis.json"),
        (
            "claim_bound_revalidation_nflx",
            "valuation_eligibility",
            "NFLX",
            "--evidence .cache/reports/research/NFLX_72g2.json",
        ),
    ):
        raw = run(
            name,
            f"INVEST_OFFLINE=1 uv run python scripts/dev.py run-stage --stage {stage} --ticker '{ticker}' {extra} --offline --mode recompute",
        )
        obj = raw["stdout"] if isinstance(raw["stdout"], dict) else {}
        raw["measured"] = _stage_summary(obj, stage) if obj else raw["stdout"]
        raw["stdout"] = None
        results.append(raw)

    # Currency / ADS identity treatment through the focused regression test suite.
    raw = run(
        "currency_ads_identity_treatment",
        "scripts/run-tests.sh uv run python -m unittest tests.analysis.test_m7_5_2_translation",
        parse="text",
    )
    raw["expected"] = {
        "ADBE/AMZN/NFLX": "ordinary share; low-confidence ADS fallback not applicable; verified identity conversion",
        "ASML/RACE (cover evidence)": "cross-listed ordinary share; FX required and verified; no share-ratio adjustment",
        "TSM/NVO (cover evidence)": "depositary receipt; verified disclosed ratio 5.0 / 1.0; FX verified",
        "unresolved/ambiguous fixture": "blocked: ambiguous_security_identity / unverified_share_class_relationship / required_but_unavailable",
    }
    results.append(raw)

    # Annual-to-TTM reconciliation + independent accuracy verification.
    raw = run("annual_to_ttm_reconciliation_and_independent_accuracy", "uv run python docs/audit/m7_5_2_financial_accuracy.py")
    raw["expected"] = "5 independent primary-document cases match production; WP Carey TTM revenue/net income/OCF match FY2025 + YTD2026Q3 - YTD2025Q3"
    results.append(raw)

    # Offline component isolation (no research, valuation or portfolio optimization invoked).
    raw = run(
        "component_isolation_no_unrelated_stages",
        "scripts/run-tests.sh uv run python -m unittest tests.statements.test_m7_5_2_component_isolation",
        parse="text",
    )
    results.append(raw)

    # Stale-metric claim-bound regression test.
    raw = run(
        "stale_metric_revalidation_regression",
        "scripts/run-tests.sh uv run python -m unittest tests.analysis.test_m7_5_2_translation tests.dev.test_stages",
        parse="text",
    )
    results.append(raw)

    payload = {
        "schema": "m7_5_2_component_testing_results_v1",
        "generated_at": __import__("datetime").datetime.now(__import__("datetime").UTC).isoformat(),
        "results": results,
        "all_commands_succeeded": all(row.get("returncode") == 0 for row in results),
        "ai_calls": 0,
        "ai_eur": 0.0,
        "offline_external_calls": 0,
    }
    out = ROOT / "docs" / "audit" / "m7_5_2_component_testing_results.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {"all_ok": payload["all_commands_succeeded"], "results": [{k: r.get(k) for k in ("name", "returncode", "wall_seconds", "measured") if r.get(k) is not None} for r in results]}, indent=2
        )[:6000]
    )
    return 0 if payload["all_commands_succeeded"] else 1


if __name__ == "__main__":
    sys.exit(main())
