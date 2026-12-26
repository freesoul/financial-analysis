# Milestone 7.5.3.1 WP2 — Production integration audit

Mode: static wiring audit + isolated parity check on frozen ADBE inputs; 0 external / 0 AI. Machine-readable: `m7_5_3_1_production_integration.json`.

## Wiring checks

- PASS — `orchestrator_calls_build_operating_intelligence`
- PASS — `orchestrator_calls_acquire_cached_operating_evidence`
- PASS — `orchestrator_calls_acquire_governance`
- PASS — `orchestrator_uses_shared_final_forecast_adoption`
- PASS — `orchestrator_attaches_capital_allocation`
- PASS — `orchestrator_attaches_independent_forecast`
- PASS — `orchestrator_attaches_guidance_reconciliation`
- PASS — `orchestrator_attaches_governance`
- PASS — `stage_uses_shared_independent_helper`
- PASS — `stage_uses_shared_cutoff_resolver`
- PASS — `no_hardcoded_2026_12_31_in_stages`

All wiring checks pass **True**; parity **True**; mismatches []; parity stage elapsed 1.7292s.

## Discrepancies discovered and fixed

| ID | Capability | Before | After |
|---|---|---|---|
| PI-1 | historical operating KPI acquisition | acquire_cached_operating_evidence and full-document multi-period history were only called by dev stages/audit scripts, not by ordinary invest analyze | orchestrator calls shared build_operating_intelligence (full-document history) and acquire_cached_operating_evidence for operating-driver extraction |
| PI-2 | independent operating forecast | guidance-blind independent forecast existed only as a component/audit path; production forecast was guidance-driven | orchestrator computes the frozen independent forecast before guidance, reconciles it with guidance and adopts via shared select_final_forecast_driver; guidance never automatically replaces independent forecast |
| PI-3 | capital allocation intelligence | multi-year capital allocation was only available via the isolated stage / audit scripts | orchestrator attaches capital_allocation to the analysis result and the existing redflags payload bridge consumes it |
| PI-4 | management/governance evidence acquisition | ordinary analyze did not acquire governance evidence; only portfolio service/dev stage did | orchestrator calls acquire_governance (point-in-time, cached client) and attaches governance evidence for the existing redflags provider/context; failures are classified, never treated as clean |
| PI-5 | guidance-to-independent reconciliation | guidance comparison/reconciliation was only available in isolated stages/attribution audit | orchestrator stores independent_operating_forecast, guidance_reconciliation and final_adoption_policy in the result; shared production functions used |
| PI-6 | cutoff resolution | dev stages had four hardcoded 2026-12-31 fallbacks; acquisition functions accepted implicit/empty cutoffs | shared invest.analysis.cutoffs.resolve_analytical_cutoff is used by stages and acquisition; missing/malformed cutoffs return classified refusals |
| PI-7 | acceptance documentation consistency | 7.5.3 markdown claimed operating-driver-only valuation equalled combined valuation; JSON showed driver-only = baseline and guidance-only = combined | 7.5.3.1 acceptance and attribution artifacts are generated/asserted from JSON; old docs corrected; attribution distinguishes discovered/interpreted/eligible/used/valuation-affecting and guidance vs independent |
| PI-8 | component contract observability | run-stage contract lacked cache hit/miss/external visibility | run-stage exposes cache mode/network requests/cache hits/misses with zero external/AI calls; new stages expose inputs/fingerprint/refusals/evidence/validation |

Shared production services:

- `invest.analysis.operating_history.acquire_operating_history`
- `invest.analysis.independent_forecast.compute_independent_operating_forecast`
- `invest.analysis.independent_forecast.reconcile_independent_with_guidance`
- `invest.analysis.operating_intelligence.build_operating_intelligence`
- `invest.analysis.operating_intelligence.select_final_forecast_driver`
- `invest.analysis.capital_allocation.analyze_capital_allocation`
- `invest.redflags.governance_fetch.acquire_governance`
- `invest.analysis.cutoffs.resolve_analytical_cutoff`

Verification: direct production service execution, isolated component execution, production orchestration calling shared functions with parity check on frozen inputs, deterministic offline test doubles; no live full-pipeline run required.
