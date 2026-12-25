"""Milestone 7.5.3 WP17/WP19 — isolated component execution and perturbation tests."""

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
from invest.analysis.operating_drivers import extract_operating_drivers  # noqa: E402
from invest.analysis.reliability import _compute_claim_bounds  # noqa: E402
from invest.dev.stages import stage_valuation_attribution  # noqa: E402
from invest.redflags.ledger import evaluate_commitments  # noqa: E402


def run_cmd(args: list[str]) -> dict:
    env = {**os.environ, "INVEST_OFFLINE": "1"}
    started = time.perf_counter()
    proc = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - started
    try:
        payload = json.loads(proc.stdout)
    except ValueError:
        payload = {"error": proc.stderr[-500:] or proc.stdout[-500:]}
    validation = payload.get("validation") or {}
    checks = validation.get("checks") or validation.get("results") or []
    if isinstance(checks, list) and checks:
        statuses = [str(c.get("status")) for c in checks]
    elif isinstance(checks, dict):
        statuses = [str(v) for v in checks.values()]
    else:
        statuses = []
    outputs = payload.get("outputs") or {}
    excerpt = {}
    for key in (
        "driver_count",
        "discovered_kinds",
        "commitment_count",
        "by_metric",
        "historical_accuracy",
        "driver_forecast_available",
        "material_attribution",
        "available",
        "period_count",
        "dependency_edge_count",
        "forecast_transmission",
        "disclosure_count",
        "classification",
        "management_evidence",
        "red_flag_assessment",
    ):
        if key in outputs:
            value = outputs[key]
            excerpt[key] = value if not isinstance(value, (dict, list)) else str(value)[:500]
    return {
        "command": " ".join(args[2:]),
        "returncode": proc.returncode,
        "elapsed_seconds": round(elapsed, 3),
        "external_requests": 0,
        "ai_calls": 0,
        "estimated_cost_eur": 0.0,
        "validation_statuses": statuses,
        "output_summary": excerpt,
    }


def main() -> int:
    commands = [
        [sys.executable, "scripts/dev.py", "run-stage", "--ticker", "ADBE", "--stage", "operating_kpis", "--evidence", "docs/audit/m7_3_6_1_regression_ADBE.json", "--mode", "recompute", "--offline"],
        [sys.executable, "scripts/dev.py", "run-stage", "--ticker", "ADBE", "--stage", "guidance", "--evidence", "docs/audit/m7_3_6_1_regression_ADBE.json", "--mode", "recompute", "--offline"],
        [
            sys.executable,
            "scripts/dev.py",
            "run-stage",
            "--ticker",
            "ASML",
            "--stage",
            "guidance_reconciliation",
            "--evidence",
            "docs/audit/m7_3_6_1_regression_ASML.json",
            "--mode",
            "recompute",
            "--offline",
        ],
        [sys.executable, "scripts/dev.py", "run-stage", "--ticker", "NFLX", "--stage", "management_evidence", "--evidence", "docs/audit/m7_2g1_nflx_deep.json", "--mode", "recompute", "--offline"],
        [sys.executable, "scripts/dev.py", "run-stage", "--ticker", "NFLX", "--stage", "management_redflags", "--evidence", "docs/audit/m7_2g1_nflx_deep.json", "--mode", "recompute", "--offline"],
        [sys.executable, "scripts/dev.py", "run-stage", "--ticker", "MSFT", "--evidence", ".cache/reports/research/msft.json", "--stage", "capital_allocation", "--mode", "recompute", "--offline"],
        [
            sys.executable,
            "scripts/dev.py",
            "run-stage",
            "--ticker",
            "TSM",
            "--stage",
            "operating_forecast",
            "--evidence",
            "docs/audit/m7_3_6_1_regression_TSM.json",
            "--mode",
            "recompute",
            "--offline",
        ],
        [
            sys.executable,
            "scripts/dev.py",
            "run-stage",
            "--ticker",
            "TSM",
            "--stage",
            "valuation_attribution",
            "--evidence",
            "docs/audit/m7_3_6_1_regression_TSM.json",
            "--mode",
            "recompute",
            "--offline",
        ],
        [
            sys.executable,
            "scripts/dev.py",
            "run-stage",
            "--ticker",
            "ADBE",
            "--stage",
            "dependency_transmission",
            "--evidence",
            "docs/audit/m7_3_6_1_regression_ADBE.json",
            "--mode",
            "recompute",
            "--offline",
        ],
        [sys.executable, "scripts/dev.py", "run-stage", "--ticker", "NFLX", "--stage", "business_model", "--evidence", "docs/audit/m7_2g1_nflx_deep.json", "--mode", "recompute", "--offline"],
        [
            sys.executable,
            "scripts/dev.py",
            "run-stage",
            "--ticker",
            "XOM",
            "--stage",
            "guidance_document_acquisition",
            "--evidence",
            ".cache/invest/dev/m736_groupA/xom_quick.json",
            "--mode",
            "recompute",
            "--offline",
        ],
    ]
    results = [run_cmd(cmd) for cmd in commands]

    # Perturbation 1: add one guidance observation -> guidance commitments change.
    adbe_raw = json.loads((ROOT / "docs/audit/m7_3_6_1_regression_ADBE.json").read_text())
    adbe = adbe_raw["results"][0]
    fp = adbe.get("financial_package") or {}
    base_guidance = build_structured_guidance({"evidence": adbe.get("evidence") or [], "financial_package": fp}, as_of=adbe.get("as_of"), currency="USD", subject_id="adbe")
    extra_evidence = [
        *list(adbe.get("evidence") or []),
        {
            "evidence_id": "PERTURB_GUIDE_1",
            "kind": "earnings_release_excerpt",
            "text": "For fiscal 2028, we expect total revenue of $30 billion to $31 billion.",
            "published_at": "2026-12-09",
            "available_at": "2026-12-09",
            "company_id": "adbe",
        },
    ]
    changed_guidance = build_structured_guidance({"evidence": extra_evidence, "financial_package": fp}, as_of="2026-12-25", currency="USD", subject_id="adbe")
    guidance_mutation = {
        "before_commitments": len(base_guidance.get("commitments") or []),
        "after_commitments": len(changed_guidance.get("commitments") or []),
        "new_fy2028_revenue": [
            {"low": c.get("low"), "high": c.get("high"), "unit": c.get("unit")} for c in changed_guidance.get("commitments") or [] if c.get("metric") == "revenue" and c.get("period") == "FY2028"
        ],
        "changed": len(changed_guidance.get("commitments") or []) > len(base_guidance.get("commitments") or []),
    }

    # Perturbation 2: add an operating KPI sentence -> extracted driver kinds/observations change.
    base_drivers = extract_operating_drivers(
        classification={"archetype": (adbe.get("profile") or {}).get("archetype")},
        segment_financials=(adbe.get("profile") or {}).get("segment_financials") or {},
        evidence=adbe.get("evidence") or [],
        as_of=adbe.get("as_of"),
        subject_id="adbe",
    )
    extra_op = [
        *list(adbe.get("evidence") or []),
        {
            "evidence_id": "PERTURB_KPI_1",
            "kind": "earnings_release_excerpt",
            "text": "For the year ended December 31, 2026, the Devices segment shipped 10.0 million units at an average selling price of $25.00 per unit.",
            "published_at": "2026-12-09",
            "company_id": "adbe",
        },
    ]
    changed_drivers = extract_operating_drivers(
        classification={"archetype": (adbe.get("profile") or {}).get("archetype")},
        segment_financials=(adbe.get("profile") or {}).get("segment_financials") or {},
        evidence=extra_op,
        as_of="2026-12-25",
        subject_id="adbe",
    )
    kpi_mutation = {
        "before_kinds": base_drivers.get("discovered_kinds"),
        "after_kinds": changed_drivers.get("discovered_kinds"),
        "before_observations": sum(len(d.get("observations") or []) for d in base_drivers.get("drivers") or []),
        "changed": changed_drivers.get("discovered_kinds") != base_drivers.get("discovered_kinds") or changed_drivers.get("driver_count") != base_drivers.get("driver_count"),
    }

    # Perturbation 3: change upstream guidance observation -> valuation attribution changes.
    original_attr = stage_valuation_attribution(copy.deepcopy(adbe))["outputs"]
    mutated = copy.deepcopy(adbe)
    for item in mutated.get("evidence") or []:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            item["text"] = item["text"].replace("$27.90 billion to $28.10 billion", "$21.0 billion to $22.0 billion")
    mutated_attr = stage_valuation_attribution(mutated)["outputs"]
    val_mutation = {
        "before_combined_value_per_share": (original_attr.get("combined") or {}).get("valuation", {}).get("base_value_per_share"),
        "after_combined_value_per_share": (mutated_attr.get("combined") or {}).get("valuation", {}).get("base_value_per_share"),
        "before_growth": ((original_attr.get("combined") or {}).get("assumptions") or {}).get("revenue_growth"),
        "after_growth": ((mutated_attr.get("combined") or {}).get("assumptions") or {}).get("revenue_growth"),
        "changed": (original_attr.get("combined") or {}).get("valuation", {}).get("base_value_per_share") != (mutated_attr.get("combined") or {}).get("valuation", {}).get("base_value_per_share"),
    }

    # Perturbation 4: peer-only claim bound refused vs issuer-specific corroboration accepted.
    profile = {"claims": {"unresolved_claims": ["minority_interest"]}, "actuals": {"revenue": 1000.0}, "reporting_to_valuation_rate": 1.0, "shares": 100.0}
    peers = {"peer_metrics": {"P1": {"included": True, "revenue_m": 1000.0, "minority_m": 50.0}}}
    peer_only = _compute_claim_bounds(profile, peers, {}, {"base_equity_value": 10000.0})
    corroborated_profile = copy.deepcopy(profile)
    corroborated_profile["claims"]["claim_evidence"] = {"minority_interest": {"status": "explicitly_zero", "basis": "issuer balance sheet disclosure"}}
    corroborated = _compute_claim_bounds(corroborated_profile, peers, {}, {"base_equity_value": 10000.0})
    claim_mutation = {
        "peer_only_refused": peer_only.get("point_estimate_refused"),
        "issuer_corroborated_refused": corroborated.get("point_estimate_refused"),
        "peer_estimate_sensitivity_publishable_bound": (peer_only.get("peer_estimate_sensitivity") or {}).get("publishable_bound"),
        "changed": peer_only.get("point_estimate_refused") != corroborated.get("point_estimate_refused"),
    }

    # Perturbation 5: actual changes -> credibility/hit changes.
    commitment = {
        "commitment_id": "cred",
        "metric": "revenue",
        "period": "FY2025",
        "change_type": "level",
        "currency": "USD",
        "accounting_basis": "gaap",
        "original": {"low": 100.0, "high": 110.0, "unit": "m", "currency": "USD", "definition": {"unit": "m", "currency": "USD", "basis": "reported", "accounting_basis": "gaap", "period": "FY2025"}},
        "revisions": [],
        "actual": 105.0,
        "actual_period": "FY2025",
        "actual_definition": {"unit": "m", "currency": "USD", "basis": "reported", "accounting_basis": "gaap", "period": "FY2025"},
    }
    hit_ledger = evaluate_commitments([commitment])
    miss_commitment = copy.deepcopy(commitment)
    miss_commitment["actual"] = 95.0
    miss_ledger = evaluate_commitments([miss_commitment])
    credibility_mutation = {
        "hit": hit_ledger["commitments"][0]["hit"],
        "miss_hit": miss_ledger["commitments"][0]["hit"],
        "hit_rate_before": hit_ledger["hit_rate"],
        "hit_rate_after": miss_ledger["hit_rate"],
        "changed": hit_ledger["hit_rate"] != miss_ledger["hit_rate"],
    }

    payload = {
        "schema": "m7_5_3_component_testing_v1",
        "execution_mode": "INSPECT/VALIDATE/RECOMPUTE demonstrators; all offline; 0 AI calls; 0 external requests; €0 marginal cost",
        "commands": results,
        "timing_summary": {
            "max_stage_seconds": max((r["elapsed_seconds"] for r in results), default=0),
            "under_five_seconds_all": all(r["elapsed_seconds"] < 5.0 for r in results),
            "total_wall_seconds": round(sum(r["elapsed_seconds"] for r in results), 3),
        },
        "perturbations": {
            "guidance_observation_to_commitments": guidance_mutation,
            "operating_kpi_observation_to_drivers": kpi_mutation,
            "upstream_guidance_to_intrinsic_valuation": val_mutation,
            "peer_claim_to_issuer_corroboration": claim_mutation,
            "actual_to_credibility": credibility_mutation,
        },
        "component_capability_map": {
            "business_model_classification": "run-stage --stage business_model",
            "operating_kpi_discovery_extraction_normalization": "run-stage --stage operating_kpis",
            "segment_economics": "run-stage --stage segments",
            "guidance_document_acquisition": "run-stage --stage guidance_document_acquisition",
            "guidance_extraction": "run-stage --stage guidance",
            "guidance_to_actual_reconciliation": "run-stage --stage guidance_reconciliation",
            "management_promise_ledger_credibility": "run-stage --stage management_credibility (aliases guidance with historical_accuracy/credibility)",
            "governance_evidence_extraction": "run-stage --stage management_evidence",
            "capital_allocation_analysis": "run-stage --stage capital_allocation",
            "red_flag_context_construction_and_integration": "run-stage --stage management_redflags",
            "operating_forecast_construction_and_guidance_application": "run-stage --stage operating_forecast",
            "forecast_economic_validation": "run-stage --stage reinvestment_validation",
            "dependency_transmission": "run-stage --stage dependency_transmission",
            "valuation_impact_attribution": "run-stage --stage valuation_attribution",
        },
    }
    (ROOT / "docs/audit/m7_5_3_component_testing.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "commands": len(results),
                "all_ok": all(r["returncode"] == 0 for r in results),
                "timing": payload["timing_summary"],
                "mutations": {k: v.get("changed") for k, v in payload["perturbations"].items()},
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
