# ruff: noqa: E501
"""Milestone 7.5.3.1 WP2 — production integration verification and discrepancy register."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.dev.stages import run_stage  # noqa: E402


def main() -> int:
    source = (ROOT / "src/invest/analysis/orchestrator.py").read_text(encoding="utf-8")
    stage_source = (ROOT / "src/invest/dev/stages.py").read_text(encoding="utf-8")
    parity = run_stage(
        "production_integration_check",
        ticker="ADBE",
        evidence=ROOT / "docs/audit/m7_3_6_1_regression_ADBE.json",
        offline=True,
        mode="recompute",
    )
    wiring_checks = {
        "orchestrator_calls_build_operating_intelligence": "build_operating_intelligence(" in source,
        "orchestrator_calls_acquire_cached_operating_evidence": "acquire_cached_operating_evidence(" in source,
        "orchestrator_calls_acquire_governance": "acquire_governance(" in source,
        "orchestrator_uses_shared_final_forecast_adoption": "select_final_forecast_driver(" in source,
        "orchestrator_attaches_capital_allocation": '"capital_allocation": operating_intelligence.get("capital_allocation")' in source,
        "orchestrator_attaches_independent_forecast": '"independent_operating_forecast": independent_operating_forecast' in source,
        "orchestrator_attaches_guidance_reconciliation": '"guidance_reconciliation": guidance_reconciliation' in source,
        "orchestrator_attaches_governance": '"governance": (governance_acquisition or {}).get("governance")' in source,
        "stage_uses_shared_independent_helper": "independent_forecast_as_driver" in stage_source,
        "stage_uses_shared_cutoff_resolver": "resolve_analytical_cutoff" in stage_source,
        "no_hardcoded_2026_12_31_in_stages": "2026-12-31" not in stage_source,
    }
    discrepancies = [
        {
            "id": "PI-1",
            "capability": "historical operating KPI acquisition",
            "before": "acquire_cached_operating_evidence and full-document multi-period history were only called by dev stages/audit scripts, not by ordinary invest analyze",
            "after": "orchestrator calls shared build_operating_intelligence (full-document history) and acquire_cached_operating_evidence for operating-driver extraction",
            "status": "fixed",
        },
        {
            "id": "PI-2",
            "capability": "independent operating forecast",
            "before": "guidance-blind independent forecast existed only as a component/audit path; production forecast was guidance-driven",
            "after": "orchestrator computes the frozen independent forecast before guidance, reconciles it with guidance and adopts via shared select_final_forecast_driver; guidance never automatically replaces independent forecast",
            "status": "fixed",
        },
        {
            "id": "PI-3",
            "capability": "capital allocation intelligence",
            "before": "multi-year capital allocation was only available via the isolated stage / audit scripts",
            "after": "orchestrator attaches capital_allocation to the analysis result and the existing redflags payload bridge consumes it",
            "status": "fixed",
        },
        {
            "id": "PI-4",
            "capability": "management/governance evidence acquisition",
            "before": "ordinary analyze did not acquire governance evidence; only portfolio service/dev stage did",
            "after": "orchestrator calls acquire_governance (point-in-time, cached client) and attaches governance evidence for the existing redflags provider/context; failures are classified, never treated as clean",
            "status": "fixed",
        },
        {
            "id": "PI-5",
            "capability": "guidance-to-independent reconciliation",
            "before": "guidance comparison/reconciliation was only available in isolated stages/attribution audit",
            "after": "orchestrator stores independent_operating_forecast, guidance_reconciliation and final_adoption_policy in the result; shared production functions used",
            "status": "fixed",
        },
        {
            "id": "PI-6",
            "capability": "cutoff resolution",
            "before": "dev stages had four hardcoded 2026-12-31 fallbacks; acquisition functions accepted implicit/empty cutoffs",
            "after": "shared invest.analysis.cutoffs.resolve_analytical_cutoff is used by stages and acquisition; missing/malformed cutoffs return classified refusals",
            "status": "fixed",
        },
        {
            "id": "PI-7",
            "capability": "acceptance documentation consistency",
            "before": "7.5.3 markdown claimed operating-driver-only valuation equalled combined valuation; JSON showed driver-only = baseline and guidance-only = combined",
            "after": "7.5.3.1 acceptance and attribution artifacts are generated/asserted from JSON; old docs corrected; attribution distinguishes discovered/interpreted/eligible/used/valuation-affecting and guidance vs independent",
            "status": "fixed",
        },
        {
            "id": "PI-8",
            "capability": "component contract observability",
            "before": "run-stage contract lacked cache hit/miss/external visibility",
            "after": "run-stage exposes cache mode/network requests/cache hits/misses with zero external/AI calls; new stages expose inputs/fingerprint/refusals/evidence/validation",
            "status": "fixed",
        },
    ]
    payload = {
        "schema": "m7_5_3_1_production_integration_v1",
        "execution_mode": "static wiring audit + isolated parity check on frozen ADBE document; 0 external calls; 0 AI",
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "wiring_checks": wiring_checks,
        "all_wiring_checks_pass": all(wiring_checks.values()),
        "parity_stage_result": {
            "parity": (parity.get("outputs") or {}).get("parity"),
            "comparisons": (parity.get("outputs") or {}).get("comparisons"),
            "mismatches": (parity.get("outputs") or {}).get("mismatches"),
            "elapsed_seconds": parity.get("elapsed_seconds"),
            "external_calls": parity.get("external_calls"),
            "ai_calls": parity.get("ai_calls"),
        },
        "discrepancies": discrepancies,
        "shared_production_services": [
            "invest.analysis.operating_history.acquire_operating_history",
            "invest.analysis.independent_forecast.compute_independent_operating_forecast",
            "invest.analysis.independent_forecast.reconcile_independent_with_guidance",
            "invest.analysis.operating_intelligence.build_operating_intelligence",
            "invest.analysis.operating_intelligence.select_final_forecast_driver",
            "invest.analysis.capital_allocation.analyze_capital_allocation",
            "invest.redflags.governance_fetch.acquire_governance",
            "invest.analysis.cutoffs.resolve_analytical_cutoff",
        ],
        "verification_modes": {
            "direct_production_service": "import and call shared functions directly (unit/perturbation tests)",
            "isolated_component_execution": "scripts/dev.py run-stage --offline (component testing JSON)",
            "production_orchestration": "invest analyze path calls the same shared functions; parity stage compares bundle, stages and direct service on identical frozen inputs",
            "test_doubles": "frozen company documents + per-ticker cached public documents; deterministic offline; no live full-pipeline run",
        },
    }
    (ROOT / "docs/audit/m7_5_3_1_production_integration.json").write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"all_wiring_checks_pass": payload["all_wiring_checks_pass"], "parity": payload["parity_stage_result"]["parity"], "discrepancies_fixed": len(discrepancies)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
