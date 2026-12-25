# Milestone 7.4 — Expected-return and shareholder-return validation (WP7, WP13)

All figures are sanitized NAV fractions/percentages, counts and per-100k normalised wealth from
the offline run as of 2026-12-25 (recorded market data, market FX injected before accounting;
no live calls). Private absolute balances are omitted.

## 1. Return-basis contract

Canonical bases implemented in `portfolio/expected_returns.py` and consumed by
`counterfactuals.py` / `decision_engine.py` / `optimizer.py`:

- `verified_total_return` — reported/verified shareholder distributions available;
- `conditional_total_return` — total return conditional on an implied or partial distribution
  basis (e.g. implied payout without a reported dividend; top-level conditional flag now aligned
  with the canonical conditional basis);
- `price_only_return` — price/convergence return only;
- `strategic_asset_class_baseline`, `generic_market_baseline` — explicitly labelled fallback
  assumptions, never company-specific research;
- `missing` — unresolved; never zero, never ranked as a company-specific opportunity.

The real book's company-specific returns are price-only (`price_only_return`); horizon rows retain
annualized and cumulative values plus downside/central/upside, confidence and share-count audit.
A price-only company return is not compared as equivalent to a verified/conditional total return:
`compare_alternatives` reports basis compatibility and withholds authoritative selection with
`withheld_incompatible_return_bases` when material weights mix incompatible bases. A controlled
two-asset acceptance case (price-only vs conditional total return, both company-specific) produced
do_nothing / `withheld_incompatible_return_bases` while still showing numerical alternatives.

## 2. Provenance and fallback behavior in the real book

| Metric | Value |
|---|---:|
| Company-specific financial research weight fraction (of covered expected-return weight) | 6.91% |
| Generic market baseline / fallback weight fraction | 93.09% |
| Asset-class assumption weight fraction | 0.00% |
| Cash assumption weight fraction | 0.00% |
| Unresolved exposure weight fraction | 0.00% |
| Company-specific expected-return issuers | 8 / 55 research-eligible (13.91% of research-eligible NAV) |
| Baseline/missing expected-return issuers | 59 / 67 (86.09% of accounting NAV) |
| Recommendation | do_nothing — `withheld_insufficient_research` / `insufficient_company_specific_research` |
| Company-specific threshold for active recommendation claims | 50% of weighted expected return (not met) |

The generic baseline no longer counts as valuation-driven availability in the optimizer:
`economic_eligibility.assets_with_available_expected_return = 0` and
`valuation_driven_eligible = false` for an all-baseline controlled portfolio; optimizer rows keep
`available=false`, `company_specific=false`, `basis="market_baseline_fallback"`. Generic fallback
therefore cannot create artificial company-specific attractiveness or a false optimality claim.

## 3. Do-nothing semantics (WP13)

The counterfactual engine evaluates at minimum: `do_nothing`, `apply`, `lower_turnover`,
`cash_only`, `contributions_only`, `risk_reduction_only`, `strategic_adjustment`,
`deferred_pending_research` (plus legacy diagnostic alternatives `wait`, `high_confidence`).
Unavailable alternatives state why (no positive contributions, no strategic target, no deployable
cash, etc.). `cash_only` and `contributions_only` now construct real deployment target weights
(leaving a small cost buffer for cash-only), deploy in a permitted controlled fixture
(1 executed trade each, no sells, no unfunded buys), and remain blocked from execution in the real
book by purchase permissions while still showing target-weight deployment intent. `high_confidence`
now executes its stored selected target rather than falling back to full targets.

Do-nothing reasons distinguish: current portfolio preferable; improvements economically
insignificant; costs exceed expected benefits; insufficient research; restrictions prevent
improvements; infeasible mandate. In the real book the explicit reason is insufficient
company-specific research, not "optimal". For the scenario with a concentration limit that the
current portfolio violates, feasible rebalancing solutions are recognised while the current
portfolio's constraint violations are disclosed; an impossible mandate returns `infeasible` with
zero trades and `authoritative_recommendation_eligible = false`.

## 4. Share-count integrity

`expected_returns` records a `share_count_audit` on all 24 issuers with a publishable valuation
source in the real cached set, distinguishing current shares outstanding, weighted-average diluted
shares, forecast/diluted DCF shares, ADR/ADS ratio and buyback/dilution evidence. Extraction does
not silently substitute historical weighted-average diluted shares for current shares outstanding
where the analysis distinguishes them; tests cover the distinction and missing-share refusals.
Horizons supported: 1, 3, 5, 10 years, with annualized and cumulative returns reported separately
(not conflated).

## 5. Real-book expected-return outputs (sanitized)

- Do-nothing expected annual return on covered assets: **4.2264%** (3.0409% of total NAV).
- Economic downside annual return: **−7.0849%**.
- Annualized volatility: **7.8328%** (see `m7_4_risk_reconciliation.md`; earlier 2.26% was the
  monthly-units figure).
- 5-year gross wealth multiplier: **1.16158**; net after known costs/tax: **1.16158** (no trades,
  zero cost); downside wealth multiplier: **0.69252**.
- Independent reconstruction: single-company DCF roll-forward (5y CAGR and fundamental/convergence
  decomposition), turnover, costs, funding, FIFO/unknown-tax bounds, post-trade cash, economic
  downside and net-wealth checks all passed within documented tolerances (69/69 checks).

## 6. Acceptance evidence

- Scenario 14 (price-only vs total-return incompatibility): withheld incompatible bases.
- Scenario 13 (diagnostic-only valuation): expected return unavailable,
  `company_specific=false`, valuation-driven optimization blocked.
- Scenario 12/28 (missing and deliberately incomplete research): no company-specific returns
  fabricated; generic baseline labelled; insufficient-research withholding; 0 company-specific
  issuers with empty cache.
- Scenario 15 (unknown material tax): `material_unknown_tax_requires_review`; conditional wealth
  bounds low < high; apply not recommendation-eligible.
- Scenario 16 (high transaction costs): higher cost strictly lowers net wealth and rejects the
  active alternative.
- Scenario 18 (cash-only/contributions-only): controlled permitted fixture deploys without sales
  and without unfunded buys.
- Unit tests: `tests/portfolio/test_m7_4_returns.py`, `test_m7_4_eligibility.py`,
  `test_m7_4_review_fixes.py`, `test_security_optimization.py`.

No material expected-return discrepancy remains after the repairs.
