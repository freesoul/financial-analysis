# Milestone 7.3.6.1 — Acceptance report (current state at stop/merge)

**Status:** implementation and offline/live validation substantially advanced but **incomplete**;
merged into `main` at the user's explicit stop request.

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

- **Research and supervised analysis:** partially ready for repaired areas; must be treated as
  diagnostic with explicit limitations, not authoritative.
- **Technical portfolio integration:** not ready — full benchmark/depth acceptance not complete.
- **Valuation-driven portfolio recommendations:** not ready — publication gate intentionally
  withholds authoritative point estimates where forecasts/claims/geography remain unresolved; Milestone
  7.4 not started.
