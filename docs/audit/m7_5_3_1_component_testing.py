"""Milestone 7.5.3.1 WP8/WP9 — isolated component execution and perturbation checks."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.guidance import build_structured_guidance  # noqa: E402
from invest.analysis.independent_forecast import compute_independent_operating_forecast  # noqa: E402
from invest.analysis.operating_drivers import apply_driver_forecast  # noqa: E402
from invest.analysis.operating_history import acquire_operating_history  # noqa: E402
from invest.analysis.operating_intelligence import independent_forecast_as_driver  # noqa: E402
from invest.cases.stock_valuation import GENERIC_SCENARIOS  # noqa: E402
from invest.dev.stages import _pre_driver_baseline_assumptions  # noqa: E402
from invest.valuation.engine import value_company  # noqa: E402


def _load(rel: str) -> dict:
    raw = json.loads((ROOT / rel).read_text(encoding="utf-8"))
    return raw["results"][0] if isinstance(raw.get("results"), list) and raw["results"] else raw


def run_cmd(ticker: str, stage: str, evidence: str) -> dict:
    args = [
        sys.executable,
        "scripts/dev.py",
        "run-stage",
        "--ticker",
        ticker,
        "--stage",
        stage,
        "--evidence",
        evidence,
        "--mode",
        "recompute",
        "--offline",
    ]
    env = {**os.environ, "INVEST_OFFLINE": "1"}
    started = time.perf_counter()
    proc = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - started
    try:
        payload = json.loads(proc.stdout)
    except ValueError:
        payload = {"error": (proc.stderr or proc.stdout)[-400:]}
    outputs = payload.get("outputs") or {}
    excerpt = {}
    for key in (
        "available",
        "driver_count",
        "discovered_kinds",
        "commitment_count",
        "document_count",
        "observation_count",
        "comparable_series_count",
        "period_count",
        "basis_kind",
        "forecast_years",
        "revenue_growth",
        "operating_margin",
        "confidence",
        "outcomes",
        "parity",
        "class_family",
    ):
        if key in outputs:
            value = outputs[key]
            excerpt[key] = value if isinstance(value, (str, int, float, bool)) or value is None else str(value)[:300]
    validation = payload.get("validation") or {}
    return {
        "command": f"run-stage --ticker {ticker} --stage {stage} --evidence {evidence} --mode recompute --offline",
        "returncode": proc.returncode,
        "elapsed_seconds": round(elapsed, 3),
        "external_calls": payload.get("external_calls", 0),
        "ai_calls": payload.get("ai_calls", 0),
        "ai_cost_eur": payload.get("ai_cost_eur", 0.0),
        "cache": payload.get("cache"),
        "validation_status": validation.get("status"),
        "validation_checks": len(validation.get("checks") or []),
        "validation_failures": validation.get("failures") or [],
        "output_excerpt": excerpt,
    }


def main() -> int:
    commands = [
        ("ADBE", "operating_document_acquisition", "docs/audit/m7_3_6_1_regression_ADBE.json"),
        ("ADBE", "historical_operating_kpis", "docs/audit/m7_3_6_1_regression_ADBE.json"),
        ("ADBE", "kpi_definition_continuity", "docs/audit/m7_3_6_1_regression_ADBE.json"),
        ("ADBE", "business_model", "docs/audit/m7_3_6_1_regression_ADBE.json"),
        ("ADBE", "independent_operating_forecast", "docs/audit/m7_3_6_1_regression_ADBE.json"),
        ("ASML", "independent_operating_forecast", "docs/audit/m7_3_6_1_regression_ASML.json"),
        ("ADBE", "guidance", "docs/audit/m7_3_6_1_regression_ADBE.json"),
        ("NFLX", "management_credibility", "docs/audit/m7_2g1_nflx_deep.json"),
        ("NFLX", "management_evidence", "docs/audit/m7_2g1_nflx_deep.json"),
        ("NFLX", "management_redflags", "docs/audit/m7_2g1_nflx_deep.json"),
        ("MSFT", "capital_allocation", ".cache/reports/research/msft.json"),
        ("TSM", "guidance_document_acquisition", "docs/audit/m7_3_6_1_regression_TSM.json"),
        ("ASML", "guidance_reconciliation", "docs/audit/m7_3_6_1_regression_ASML.json"),
        ("TSM", "operating_forecast", "docs/audit/m7_3_6_1_regression_TSM.json"),
        ("ADBE", "forecast_comparison", "docs/audit/m7_3_6_1_regression_ADBE.json"),
        ("ADBE", "valuation_attribution", "docs/audit/m7_3_6_1_regression_ADBE.json"),
        ("ASML", "valuation_attribution", "docs/audit/m7_3_6_1_regression_ASML.json"),
        ("ADBE", "dependency_transmission", "docs/audit/m7_3_6_1_regression_ADBE.json"),
        ("ADBE", "production_integration_check", "docs/audit/m7_3_6_1_regression_ADBE.json"),
    ]
    results = [run_cmd(*item) for item in commands]

    # Perturbation 1: changing management guidance changes guidance commitments but not the frozen
    # guidance-blind independent forecast.
    adbe = _load("docs/audit/m7_3_6_1_regression_ADBE.json")
    adbe_fp = adbe.get("financial_package") or {}
    base_guidance = build_structured_guidance(
        {"evidence": adbe.get("evidence") or [], "financial_package": adbe_fp},
        as_of=adbe.get("as_of"),
        currency="USD",
        subject_id="adbe",
    )
    mutated_doc = copy.deepcopy(adbe)
    mutated_doc.setdefault("evidence", []).append(
        {
            "evidence_id": "PERTURB_GUIDE_FY2028",
            "kind": "earnings_release_excerpt",
            "text": "For fiscal 2028, we expect total revenue of $30 billion to $31 billion.",
            "published_at": "2026-12-09",
            "available_at": "2026-12-09",
            "company_id": "adbe",
        }
    )
    changed_guidance = build_structured_guidance(
        {"evidence": mutated_doc.get("evidence") or [], "financial_package": adbe_fp},
        as_of="2026-12-25",
        currency="USD",
        subject_id="adbe",
    )
    history = acquire_operating_history(adbe, cache_dir=ROOT / ".cache/invest/analyze/adbe", as_of=str(adbe.get("as_of"))[:10], ticker="adbe")
    independent_base = compute_independent_operating_forecast(adbe, history_data=history, horizon=6)
    independent_after_guidance = compute_independent_operating_forecast(mutated_doc, history_data=history, horizon=6)
    guidance_mutation = {
        "before_commitments": len(base_guidance.get("commitments") or []),
        "after_commitments": len(changed_guidance.get("commitments") or []),
        "new_fy2028_revenue": [{"low": c.get("low"), "high": c.get("high")} for c in changed_guidance.get("commitments") or [] if c.get("metric") == "revenue" and c.get("period") == "FY2028"],
        "independent_forecast_unchanged": independent_base.get("input_fingerprint") == independent_after_guidance.get("input_fingerprint")
        and independent_base.get("revenue_growth") == independent_after_guidance.get("revenue_growth")
        and independent_base.get("operating_margin") == independent_after_guidance.get("operating_margin"),
        "changed_commitments": len(changed_guidance.get("commitments") or []) > len(base_guidance.get("commitments") or []),
    }

    # Perturbation 2: changing an eligible operating KPI changes the independent forecast; an
    # unrelated KPI does not.
    perturbed_history = copy.deepcopy(history)
    changed_series = 0
    for series in perturbed_history.get("series") or []:
        if series.get("canonical_metric") == "subscription_revenue" and series.get("period_kind") == "quarter" and len(series.get("values") or []) >= 8:
            series["values"] = [float(v) * (1.0 + 0.01 * index) for index, v in enumerate(series["values"])]
            for obs, value in zip(series.get("observations") or [], series["values"], strict=False):
                obs["value"] = value
            changed_series += 1
    independent_kpi = compute_independent_operating_forecast(adbe, history_data=perturbed_history, horizon=6)
    unrelated_history = copy.deepcopy(history)
    for series in unrelated_history.get("series") or []:
        if series.get("canonical_metric") == "inventory":
            series["values"] = [float(v) * 2.0 for v in series.get("values") or []]
            for obs, value in zip(series.get("observations") or [], series["values"], strict=False):
                obs["value"] = value
    independent_unrelated = compute_independent_operating_forecast(adbe, history_data=unrelated_history, horizon=6)
    kpi_mutation = {
        "eligible_kpi_series_changed": changed_series,
        "revenue_growth_before": independent_base.get("revenue_growth"),
        "revenue_growth_after": independent_kpi.get("revenue_growth"),
        "eligible_kpi_changes_forecast": independent_base.get("revenue_growth") != independent_kpi.get("revenue_growth"),
        "unrelated_kpi_changes_forecast": independent_base.get("revenue_growth") != independent_unrelated.get("revenue_growth"),
    }

    # Perturbation 3: upstream operating observation -> independent forecast -> production valuation.
    assumptions = _pre_driver_baseline_assumptions((adbe.get("forecast") or {}).get("assumptions") or [])
    profile = copy.deepcopy(adbe.get("profile") or {})
    cost_cap = copy.deepcopy(adbe.get("cost_of_capital") or {})
    forecast = adbe.get("forecast") or {}
    evidence_by_id = {str(row["evidence_id"]): row for row in adbe.get("evidence") or [] if isinstance(row, dict) and row.get("evidence_id")}
    peer_metrics = adbe.get("peer_metrics_for_engine") or (adbe.get("peers") or {}).get("peer_metrics") or {}
    horizon = len((assumptions[0].get("values") if assumptions else []) or []) or 6

    def value_with(forecast_obj: dict) -> float | None:
        applied, _meta = apply_driver_forecast(
            assumptions=_pre_driver_baseline_assumptions((adbe.get("forecast") or {}).get("assumptions") or []), driver_forecast=independent_forecast_as_driver(forecast_obj)
        )
        result = value_company(
            copy.deepcopy(profile),
            copy.deepcopy(cost_cap),
            base_assumptions=applied,
            assumptions_fixture=forecast.get("assumptions_fixture") or {},
            valuation_assumptions_all={"scenarios": GENERIC_SCENARIOS},
            evidence_by_id=evidence_by_id,
            peer_metrics=peer_metrics,
            ai_validation=forecast.get("ai_validation") or {},
            horizon=horizon,
        )
        return result.get("base_value_per_share")

    valuation_mutation = {
        "baseline_forecast_value_per_share": value_with(independent_base),
        "eligible_kpi_perturbed_forecast_value_per_share": value_with(independent_kpi),
        "changed": value_with(independent_base) != value_with(independent_kpi),
    }

    payload = {
        "schema": "m7_5_3_1_component_testing_v1",
        "execution_mode": "INSPECT/VALIDATE/RECOMPUTE offline; 0 AI calls; 0 external calls; €0",
        "commands": results,
        "timing_summary": {
            "max_stage_seconds": max((r["elapsed_seconds"] for r in results), default=0),
            "under_five_seconds_all": all(r["elapsed_seconds"] < 5.0 for r in results),
            "total_wall_seconds": round(sum(r["elapsed_seconds"] for r in results), 3),
            "all_returncodes_zero": all(r["returncode"] == 0 for r in results),
            "all_zero_external_calls": all(r["external_calls"] == 0 for r in results),
            "all_zero_ai_calls": all(r["ai_calls"] == 0 for r in results),
        },
        "perturbations": {
            "management_guidance_to_commitments_and_independent_isolation": guidance_mutation,
            "operating_kpi_to_independent_forecast": kpi_mutation,
            "upstream_operating_kpi_to_intrinsic_value": valuation_mutation,
        },
        "required_stage_map": {
            "operating_document_acquisition": "run-stage --stage operating_document_acquisition",
            "historical_operating_kpis": "run-stage --stage historical_operating_kpis",
            "kpi_definition_continuity": "run-stage --stage kpi_definition_continuity",
            "segment_economics": "run-stage --stage segments",
            "independent_operating_forecast": "run-stage --stage independent_operating_forecast",
            "guidance_document_acquisition": "run-stage --stage guidance_document_acquisition",
            "guidance_reconciliation": "run-stage --stage guidance_reconciliation / forecast_comparison",
            "management_credibility": "run-stage --stage management_credibility",
            "valuation_attribution": "run-stage --stage valuation_attribution",
            "forecast_comparison": "run-stage --stage forecast_comparison",
            "production_integration_check": "run-stage --stage production_integration_check",
        },
    }
    (ROOT / "docs/audit/m7_5_3_1_component_testing.json").write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "timing": payload["timing_summary"],
                "failed_commands": [r["command"] for r in results if r["returncode"] != 0],
                "slow_commands": [(r["command"], r["elapsed_seconds"]) for r in results if r["elapsed_seconds"] >= 5.0],
                "mutations": {k: {kk: vv for kk, vv in v.items() if kk not in ("revenue_growth_before", "revenue_growth_after")} for k, v in payload["perturbations"].items()},
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
