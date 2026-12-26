# Milestone 7.3.6.1 — Financial Correctness, Research Reliability and Analytical Acceptance

**Branch:** `feat/financial-correctness` (isolated worktree from `main` at `78f4f90`)
**Status:** active
**Budget:** maximum €5 additional live AI / paid search, with at least 40% reserved for final acceptance and unseen companies.

## Mission

Milestone 7.3.6 delivered valuable engineering infrastructure, but its independent
financial review and real-world holdouts exposed material analytical defects:
REIT valuation crashes, economic misclassification, segment/SOTP name-reconciliation
failures, guidance parsing and horizon/base-period defects, stale or scope-mismatched
financial observations, international currency/geography/scale defects, economically
implausible reinvestment assumptions, depth-dependent research regressions, and
publication/eligibility semantics that collapse execution success into analytical
validity.

This milestone repairs those defects generically and demonstrates before/after
analytical acceptance. It does not restart the analysis engine, does not begin
Milestone 7.4 or 8, does not modify `feat/milestone-7.3.1`, and does not merge the
portfolio optimization branch.

## Guiding principles

1. Repairs must generalize; no ticker-specific logic, hardcoded valuations, fabricated
   observations or company-specific overrides.
2. Deterministic logic for accounting, identities, units, dates, bounds and eligibility;
   AI for semantic interpretation, document understanding and economic reasoning.
3. Research before refusal: distinguish genuinely undisclosed information from
   acquisition, extraction, interpretation and integration failures.
4. No forced numerical conclusions and no price-fitting; preserve the
   freeze-before-external protocol.
5. Preserve existing safeguards, frozen artifacts and recorded provider/AI evidence.

## Work packages

- **WP1 — Specialized valuation execution and crashes:** REIT AFFO/NAV execution,
  named-input refusals (no `KeyError`), dispatch audit (selected vs executed method,
  required/available/missing inputs, status), all specialized schemas including
  scenarios/sensitivities/reverse DCF.
- **WP2 — Economic classification and segment understanding:** primary-activity
  classification (managed care vs bank, commodity producer, airline, semiconductor
  foundry), mixed models, stable canonical identity, generic segment identity
  reconciliation and deterministic SOTP guards, optional-SOTP non-blocking.
- **WP3 — Financial observation integrity and international data:** freshness/supersession
  controls, claim-bound direction evidence, issuer scope (consolidated vs industrial vs
  financing subsidiary), currency/ADS/domicile validation chain, ISO geography and
  reconciliation, foreign issuer 20-F/6-K/ESEF acquisition.
- **WP4 — Guidance semantics and management credibility:** actual vs forecast vs target,
  shared-unit ranges, one-sided ranges, period/fiscal baseline alignment, no multi-year
  broadcast, promise-ledger comparability, auditable credibility numerator/denominator.
- **WP5 — Reinvestment consistency and defensible valuation:** historical capex/D&A
  integrity, reinvestment plausibility controls (growth vs reinvestment vs ROIC),
  specialized accounting treatments, independent valuation reconstruction.
- **WP6 — Research-depth consistency and evidence recovery:** preserve validated
  lower-depth evidence, traceable supersession, why standard/deep regress (ADBE),
  controlled comparisons.
- **WP7 — Operating drivers, management, peers, material developments:** KPI recovery,
  governance coverage, material event detection (e.g. termination fees) with normalization
  analysis, economic peers and dependency transmission.
- **WP8 — Publication and downstream eligibility:** separate execution completion,
  reconciliation, research sufficiency, forecast support, mathematical computation and
  financial defensibility; downstream restrictions for material blockers.
- **WP9 — Complete 153-item benchmark evaluation:** item-level results (JSON + MD from the
  same authoritative data), recall and precision, all required metrics and denominators.
- **WP10 — Independent generalization and acceptance:** re-evaluate the eight benchmark
  companies and holdouts at 2026-12-20 where supported; at least four genuinely unseen
  blind holdouts with frozen fingerprint.
- **WP11 — Independent review and final acceptance:** bounded reviewer agents, defect
  register, independent reconstruction, cost/runtime/cache audit, acceptance report,
  README/PROGRESS updates, full verification (tests, Ruff, Pylint, clean checkout).

## Acceptance artifacts

- `docs/audit/m7_3_6_1_defect_register.md`
- `docs/audit/m7_3_6_1_benchmark_item_results.json`
- `docs/audit/m7_3_6_1_benchmark_evaluation.md`
- `docs/audit/m7_3_6_1_depth_evaluation.md`
- `docs/audit/m7_3_6_1_regression_results.md`
- `docs/audit/m7_3_6_1_holdout_results.md`
- `docs/audit/m7_3_6_1_independent_reconstruction.py`
- `docs/audit/m7_3_6_1_independent_reconstruction_results.json`
- `docs/audit/m7_3_6_1_independent_review.md`
- `docs/audit/m7_3_6_1_cost_runtime_cache_audit.md`
- `docs/audit/m7_3_6_1_acceptance.md`

## Development workflow

Apply the 7.3.5 offline-first tiered workflow (L1 targeted tests, L2 frozen-stage
replay, L3 offline pipeline replay, L4 full regression; L5 live only for genuine
acceptance questions). Never delete shared caches. Record cumulative costs including
failed calls and repairs. Commit coherent work packages independently. Push the branch
without merging into `main` until reviewed.
