# Milestone 7.3.6.1 — Acceptance report (final targeted correctness pass)

**Status:** narrow final correctness pass complete on current `main` from commit `4e5b3f7`
(no live AI spend, €0.00). Merged technical integration readiness assessed below.

## Final targeted pass (Items 1–4)

- **Publication consistency (fixed).** `_apply_publication_gate` now withholds all authoritative
  headline valuation-derived fields whenever `point_estimate_publishable` is false: base value,
  upside/downside, investment attractiveness, valuation range/scenario comparisons, and
  internal-vs-external comparison. Full calculations remain under explicit
  `diagnostic_valuation` with reasons/limitations. Markdown report, consolidated comparison table,
  JSON result and downstream `security_assessment` are consistent (withheld/diagnostic labels).
  Regression tests cover a synthetic withheld result and existing ASML/ADBE/TSM artifacts.
- **Eligibility invariant (fixed).** `eligible_for_valuation_driven_allocation` now explicitly
  requires `point_estimate_publishable` and excludes refused valuations, material economic
  failures and unsupported forecasts; independent risk-analysis eligibility is preserved where
  the valuation is financially defensible (e.g. conditional valuation). Invariants and scenarios
  are tested.
- **ADBE share count / guidance freshness (fixed in production code; next run will apply).**
  Earnings-release parsing now extracts diluted share rows (`Q4 388m`, `FY2026 399m` vs prior
  weighted average `427m`), updates the current diluted share-count basis and records a dated
  share-count bridge. Profile denominator uses the current reported diluted count (399m) rather
  than stale FY2025 weighted average (427m); evidence-backed forward targets (e.g. FY2027 365m,
  Q1 FY2027 380m) are recorded but not applied without modeled buyback cash outflow, avoiding
  duplicate buyback benefits. Fiscal-quarter calendar and actual supersession remove expired
  Q4 FY2026 guidance from forward anchors and mark compatible FY2026/Q4 commitments met/missed
  against reported actuals (399m shares, $26.642bn revenue, $6.866bn Q4 revenue).
- **REIT production-path verification (verified with recorded inputs).** Using recorded O
  submission actuals and the existing VICI fixture: O missing AFFO/recurring-capex inputs and
  missing assumptions produce named structured refusals (no KeyError/unhandled exception) through
  `_value_company_with_refusal`; report generation renders refusal/diagnostic output. VICI
  production valuation executes AFFO/NAV methods with scenario, AFFO-multiple and NAV-cap-rate
  sensitivities and renders successfully. No live acquisition was initiated.

## Final validation

- New/affected regression tests: `tests/analysis/test_m7_3_6_1_final_correctness.py` (12 tests)
  plus existing correctness/guidance/reporting/eligibility suites — all passing.
- Full offline suite: see final run output recorded during this pass (**1875 tests, OK**;
  targeted run re-confirmed after lint-only edits).
- Ruff check on changed Python files: all checks passed. Pylint changed files: 9.94/10
  (pre-existing complexity/duplicate-code findings; new test/reconstruction 10/10 at previous pass).
- No new live application AI expenditure; no new holdout companies; no subagents; Feat
  `feat/milestone-7.3.1` and Milestone 7.4 untouched.

## Remaining research coverage gaps (not correctness blockers for technical integration)

- Full live benchmark/depth reruns and commitment-level guidance precision audit were not
  repeated (out of scope for this narrow pass).
- TSM/DE residual geography/claims coverage and RTO statement reconciliation remain research gaps.
- Netflix/WBD termination-fee primary evidence remains absent from the offline cache; no
  unsupported adjustment was made.
- Existing committed ADBE live artifact is preserved (frozen); the share-count and supersession
  fixes apply on the next production run and are covered by offline parser/guidance tests.
- Live O/VICI report completion remains unrun; their production valuation/scenario/sensitivity/
  report paths are verified with recorded inputs.


## What was delivered

Generic repairs across WP1–WP8: REIT named-input refusals + methodology audit; annual 10-K/20-F
size and predecessor-CIK acquisition; guidance form diversification and coverage-gap semantics;
currency-shared range parsing, actual-vs-guidance separation, net-income metric, decimal-comma and
forward-to-exceed handling; forecast baseline reconciliation in reporting/forecast currency and
no single-period broadcast; managed-care/airline/railroad/semiconductor-foundry/bank-holding
classification with risk/exposure guards; segment identity reconciliation and business-segment
axis guard; inline-XBRL debt synthesis with 20-F text fallback precedence (DE $61,217m verified);
stale observations no longer bounds; ISO/regional geography (ASML 98.4%); ADBE FY2026 full-year
release bridge; historical-ratio reinvestment anchoring and evidence-backed reinvestment blockers;
separated publication/eligibility states with wired publication gate; exceptional-item news
categories; regression tests (36 new tests, full suite green at last run).

## Live post-repair evidence (recorded, budget ≤€1.15/€5)

- **ASML**: review-fixed live run: guidance €44–45bn; growth 12.73% year-one on EUR base 39,473.5
  then independent 7/6/5/4%; diagnostic value $417.65; point publication withheld; risk eligibility
  false on unsubstantiated NWC departure; geography 98.4%.
- **ADBE**: live run: FY2026 actual 26,642; FY2027 guidance year-one 5.1%; 45 commitments; baseline
  bridge incorporated; point publication gated.
- **TSM**: live run: foundry classification, Taiwan country exposure, capex 34–27%, D&A ~23%; debt
  fallback repair added after review (final live rerun was aborted).
- **DE**: live run: total debt 61,217 verified; no crash; partial with point-estimate refusal;
  geography 81.8% mapping gap remaining.
- **Fresh holdouts**: STLA refused (loss-making turnaround); FICO complete with economic blocker;
  RTO partial with claim/reconciliation refusals; UNP first-run misclassification preserved and
  post-repair rerun corrected to railroad.
- **REIT O/VICI**: crash converted to named-input refusal (unit-verified); live O run timed out;
  live VICI report not completed.

## Remaining analytical weaknesses / incomplete acceptance

- Full live standard/deep reruns for NFLX/ADBE/ASML/fourth diverse business not performed;
  guidance precision not measured commitment-by-commitment.
- Full 12-company post-repair live regeneration not completed; several results are offline
  deterministic verifications only.
- TSM/DE residual geography and claim coverage; RTO statement reconciliation; Netflix/WBD
  termination-fee primary evidence not integrated.
- ADBE share count/buyback bridge not updated; independent reconstruction uses current share count.
- Benchmark after-metrics are partial offline-verified indicators, not a complete live 153-item
  acceptance; many targets remain unmet or unmeasured.
- Independent reviewer open findings listed in `m7_3_6_1_independent_review.md`.
- `m7_3_6_1_acceptance` artifact generated at stop; repository state: branch
  `feat/financial-correctness` merged into `main` per user instruction.

## Readiness verdict

- **Technical integration during Milestone 7.4 (supervised):** **ready** at the machine-readable
  output/eligibility boundary for this scope — publication fields are consistently withheld and
  diagnostic-only values are clearly separated; allocation eligibility implies a publishable
  defensible point estimate; REIT missing-input paths are structured refusals; *remain
  supervised* because research coverage gaps and conditional-exposure flags remain explicit.
- **Valuation-driven portfolio recommendations:** **not ready** — several analyses remain
  diagnostic-only with withheld point estimates (claim/economic/forecast conditions and
  incomplete coverage); do not use diagnostic values for valuation-driven allocation.
- **Research and supervised analysis:** ready for the repaired correctness paths with explicit
  limitations; remaining coverage gaps are documented above. Milestone 7.4 and
  `feat/milestone-7.3.1` were left untouched.
