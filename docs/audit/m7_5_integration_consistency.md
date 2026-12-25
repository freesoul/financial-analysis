# Milestone 7.5 Phase A — Integration correctness, denominators and risk/decision auditability

Offline, zero-AI validation against the authoritative stored portfolio snapshot and the recorded
research cache. All figures below are aggregate counts, NAV percentages or share counts; no
account identifiers, absolute holding values, quantities or private artifacts are reproduced here.

## WP1 — Reconcile research eligibility and expected returns

### Finding (pre-fix)
- 8 cached company analyses with conditional, unresolved-claim valuations were promoted to
  company-specific expected returns even though **0** valuations were publishable and every one had
  `eligible_for_valuation_driven_allocation=False`.
- Root cause: the legacy analyses lacked `eligibility.point_estimate_publishable` and
  `publication.*` fields, and the portfolio gate treated absent legacy fields as "not withheld".
  `_is_valuation_withheld` therefore returned `False` for conditional valuations, allowing a
  diagnostic calculation to flow into `expected_return_bounded`, the optimizer input and
  decisions.

### Implemented correction
- Added `expected_returns.valuation_publication(...)` with **affirmative** publication evidence:
  a company-specific valuation-derived return requires explicit positive publication evidence and
  no conditional/unresolved-claim or withholding flag. Missing legacy publication fields are now
  classified `missing_publication_evidence` and are never publishable.
- Made `extract_valuation_inputs` / `investment_return_scenarios` accept an explicit
  `allow_diagnostic=True` path used only for research diagnostics. Withheld/conditional
  valuations remain computable under a separate labelled `diagnostic_expected_return` block
  (`diagnostic_only=True`, publication evidence, note) and are excluded from authoritative
  coverage, expected-return provenance, optimizer input and allocation.
- Propagated explicit return lifecycle states on every assessment
  (`research_observations_available`, `diagnostic_valuation_available`,
  `publishable_valuation_available`, `company_specific_return_computable`,
  `company_specific_return_financially_supported`,
  `return_eligible_for_authoritative_optimization`) and normalised
  `eligibility.point_estimate_publishable` to the affirmative result.
- Defence in depth: `_expected_map`, optimizer `_expected_returns` and
  `action_permissions("valuation_driven_optimization")` all require affirmative publication and
  allocation eligibility. A publishable but allocation-ineligible return is exposed as an
  observation (`company_specific_observation=True`, `observed_expected_return`) while the
  optimizer receives the labelled market baseline.
- Revalidated synthetic fixtures to state publication evidence explicitly; added regression tests
  for legacy missing fields, conditional diagnostics and allocation-ineligible observations.

### Post-fix result
- Publishable valuations: **0**; company-specific expected returns: **0 issuers / 0.00% NAV**
  (previously 8 issuers / 13.91% NAV).
- Diagnostic-only expected returns retained for research: **8** analyses, clearly labelled and
  excluded from all authoritative metrics.
- Distinct states are no longer conflated: research availability, diagnostic availability,
  finitely supported return and allocation eligibility are separate fields.

## WP2 — Reconcile accounting and coverage denominators

### Finding 1 — Missing eToro cash currency
- One cash row representing ~1.52% of NAV (broker account base currency USD) had no `currency`
  field. The eToro normalizer omitted the field when constructing the cash row; accounting then
  defaulted it to the portfolio base currency (EUR) with only a warning.
- Fixed `etoro_normalize._cash_position` to emit the currency explicitly.
- Added `accounting._recover_cash_currency`: explicit currency wins; otherwise recover from a
  corroborated cash-id suffix and/or account base currency (single-currency eToro metadata). The
  row is converted with the point-in-time FX rate and recorded as recovered (`info` issue).
- Unknown/unrecoverable currency is never silently assumed to be base currency: it is given
  explicit conditional base-currency accounting (`conditional_base_currency_treatment=True`,
  `currency_verified=False`, nominal inclusion in NAV flagged, `available_base=0`, excluded from
  deployable cash) with a `missing_cash_currency` warning.
- Effect on NAV: USD cash is now FX-converted rather than counted at nominal EUR; total NAV
  changed by ≈0.10% and deployable cash share moved from 5.79% to 5.69% of NAV.

### Finding 2 — Coincidental identical denominators and misclassified investable base
- Pre-fix `investable_nav`, `operating_company_equity_nav` and `security_optimization_universe`
  were all 71.95% for the wrong reason: `build_investable_base` used the broker's coarse
  `asset_class`.
  - It admitted 8 non-operating instruments (money-market, bond, gold and equity ETFs/ETCs) that
    brokers tagged `asset_class="equity"` (≈29.3% of NAV).
  - It excluded 23 operating companies (including REIT/ADR holdings) that eToro reports as
    `asset_class="other", instrument_type="real_asset"` (≈19.4% of NAV).
- Fixed `build_investable_base` to classify operating-company securities with the authoritative
  research-eligibility classifier (assessment `research_eligible` when present), canonicalising
  asset classes: eToro operating companies become equity/REIT; funds/ETFs/ETCs become
  fund/commodity/cash/crypto and stay out of security-level optimisation.
- Redefined the invariants and exposed a reconciled decomposition:
  - total accounting NAV (100%),
  - accessible NAV (total minus restricted/locked/nontradable/unresolved capital and
    non-deployable reserved/locked/unsettled cash),
  - investable securities NAV (non-cash accessible securities, excluding deployable cash),
  - deployable cash,
  - operating-company equity NAV,
  - company-research-eligible NAV,
  - asset-class-analysis-eligible NAV (non-company instruments),
  - security-optimization universe,
  - valuation-driven allocation universe (affirmative publishable valuation **and** allocation
    eligibility),
  - restricted and unresolved capital,
  - legacy relevant-asset-class NAV retained for compatibility.

### Post-fix denominators (share of total accounting NAV)
| Denominator | NAV %
|---|---|
| Total accounting NAV | 100.00% |
| Accessible NAV | 100.00% |
| Investable securities NAV | 94.31% |
| Deployable cash | 5.69% |
| Operating-company equity NAV | 62.08% |
| Company-research-eligible NAV | 62.08% |
| Asset-class-analysis-eligible NAV | 32.23% |
| Security-optimization universe | 62.08% |
| Valuation-driven allocation universe | 0.00% |
| Restricted and unresolved capital | 0.00% |

All four reconciliation checks pass: investable + deployable cash + restricted = total;
operating-company equity + asset-class analysis eligible = investable; security-optimization
universe ≤ operating-company equity; accessible + restricted = total.
The remaining equality (operating-company equity = research-eligible = security-optimization
universe) is now an evidenced invariant of this book (all operating companies are researchable and
admitted to the security optimizer), not an accidental artefact: the non-company 32.23% is
reported separately as asset-class-analysis-eligible NAV.

### Finding 3 — Non-research assets counted as missing company research
- Pre-fix all 12 non-company instruments (funds/ETFs/ETCs, crypto, money-market) carried
  `research_eligible=None` in coverage because issuer research eligibility was not propagated to
  the assessment/base, so they were counted in `missing_company_research` (64.37% NAV; 42 issuers).
- Propagated issuer `research_eligible` onto assessments and marked research-dependent funnel
  stages `not_applicable` for non-company assets (`research_inapplicable`), excluded them from the
  company-research denominator and root-cause attribution.
- Post-fix: **31** issuers / 34.16% NAV in `missing_company_research` (only operating companies
  lacking research); **12** instruments (32.23% NAV) are `not_applicable` for company research;
  ownership/accounting/classification stages remain applicable and available.

## WP3 — Risk and decision auditability

Added `integrated.risk_decision_audit` (`schema: m7_5_risk_decision_audit_v1`) to the canonical
report and rendered a concise summary in Markdown section 13.1. The block contains:
- per security: current, optimizer-target, selected-alternative and implementable NAV weights,
  optimizer-vs-implementable gap, marginal and component risk contributions, % of volatility,
  covariance status, exclusion reasons, and expected-return provenance/publication/diagnostic
  state and return lifecycle;
- covariance coverage: covered/estimated/substituted/excluded NAV weights, excluded-by-asset-class
  breakdown, cash, non-deployable cash, total accounted weight and reconciliation status;
- risk contribution reconciliation against portfolio volatility (max absolute error);
- optimizer target vs implementable target differences and summaries;
- expected-return provenance by holding;
- explicit reconciliation flags.

Observed on the authoritative report:
- Weight decomposition reconciles to 100.00%: covered by security covariance 62.08%, excluded
  from security covariance 32.23% (fund 22.66%, commodity 8.62%, crypto 0.96%), deployable cash
  5.69%. Excluded holdings remain visible with reasons rather than disappearing from risk
  disclosure. (Reserved/locked/unsettled cash is separately visible as non-deployable cash on
  books that have it.)
- Component risk contributions sum exactly to reported portfolio volatility (error < 1e-8).
- Optimizer-vs-implementable: selected alternative `do_nothing` with 62.08% implementable target
  NAV; the recommended `risk_budget` optimizer method deploys only 38.86% of NAV, surfacing a
  23.2pp under-deployment gap (66 assets with material gap, max single-asset gap 13.74pp). This
  is now explicit decision evidence rather than a hidden discrepancy; it was not silently
  "fixed" because the selection is `do_nothing` under insufficient company-specific research.
- Expected-return provenance by holding shows 0 authoritative company-specific returns and
  market-baseline returns for the remainder; diagnostic-only valuations are flagged separately.

## Verification
- `PYTHONPATH=src python -m unittest tests.portfolio.test_m7_5_integration` (11 tests) — OK.
- Full offline regression `scripts/run-tests.sh -j 8` — 154 modules OK.
- Offline integrated replay (`as_of=2026-12-25`, frozen snapshot + recorded research cache, zero
  network/AI calls): built in ~1.3s; denominators reconcile; 0 publishable/company-specific
  returns; 8 diagnostic-only; risk audit reconciles.

## Remaining limitations / non-goals
- No live acquisition or AI calls were made in this phase.
- Issuer identity duplication across brokers (name-only broker rows vs ticker rows) is surfaced
  by coverage but not merged in this phase; it is tracked for the research-acquisition phase.
- The `risk_budget` under-deployment observation is disclosed, not changed, pending a domain
  decision on whether risk parity should be fully invested within the equity budget.
