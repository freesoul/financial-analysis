# Milestone 7.4 — Analytical contracts and invariants (WP2, WP3)

This document records the single research-to-portfolio contract, cache-compatibility policy and the
executable invariants that must hold across the portfolio analysis pipeline. Private portfolio
values are not reproduced here; only counts, fractions and statuses.

## 1. Identity and economic-data contract (WP2)

Implementation: `src/invest/portfolio/contracts.py` (`build_portfolio_identity_contract`,
`validate_analysis_contract`, `analyze_cache_compatibility`) and
`src/invest/redflags/portfolio_service.py` (acquisition library/identity grouping).

The contract keeps these concepts distinct and does not collapse them:

- issuer identity (the research and economic entity);
- instrument identity (share class / ADR / fund unit);
- listing identity (venue, exchange symbol, broker instrument id);
- share class and ADR/ADS ratio;
- reporting currency, trading currency, portfolio base currency and economic currency exposure;
- domicile, operating geography and listing venue.

Consequences enforced in the production path:

- Research is reused by **issuer**, not by position: duplicate holdings of the same economic issuer
  share one research result and are not researched or double-counted twice.
- Prices, tradability, broker restrictions, currency conversion and tax lots remain
  **instrument/listing-specific**. A valuation comparison is withheld when
  `valuation_currency != listing_currency` without a verified conversion (`valuation_comparison_reason =
  listing_currency_differs_from_valuation_currency`).
- A bare base listing symbol is no longer added as an issuer alias when the symbol carries an
  exchange suffix (`T.TO` does not create a bare `T` alias). This prevents distinct issuers that
  share a ticker stem (for example a US and a Canadian listing) from being merged.
- Cross-listing / multi-account / fund look-through exposures are reported as separate listings
  with explicit duplicate-exposure warnings rather than merged prices.
- Cached-analysis compatibility is explicit: full analysis schema blocks are required; explicit
  legacy/deprecated/superseded markers are rejected; unknown/newer schema versions are rejected as
  `incompatible_schema`; point-in-time rules refuse future-dated documents.
- Known cached formats (full `analysis.json` documents and exported wrapper documents
  `{results: [analysis]}`) are indexed from both the exported analyses directory and the analyze
  cache root, matched by verified identifiers in priority order: ticker(s), company id/CIK/ISIN,
  exact normalised name, then a conservative unique strong token-overlap fuzzy match. The match
  basis is recorded in acquisition diagnostics (`ticker`, `exact_name`, `fuzzy_name`, etc.).
- In the real portfolio run, 55 research-eligible issuers were attempted: 24 compatible cached
  analyses were found (match basis: 6 ticker, 15 exact name, 3 fuzzy name), 31 remained missing,
  0 were accepted as legacy/incompatible/superseded. 53/53 indexed files were compatible.

## 2. Calculation, publication and eligibility contract (WP3)

The pipeline keeps these states separate:

1. calculation / dataset availability (including conditional calculations);
2. publication (publishable vs withheld/diagnostic valuation);
3. valuation-driven allocation eligibility;
4. portfolio-risk eligibility;
5. purchase/trading permission;
6. recommendation eligibility and implementation feasibility.

Enforced invariants:

- **Withheld/diagnostic valuation cannot become a publishable point estimate.** A diagnostic-only
  valuation (eligibility `point_estimate_publishable = False`, publication withheld) yields no
  company-specific expected return and blocks valuation-driven optimization; the intrinsic
  comparison is withheld (`diagnostic_valuation_not_publishable`). `build_security_assessment`
  now surfaces `eligibility.point_estimate_publishable` and `conditional_valuation` so the gate is
  live in production, not only in hand-built tests.
- **`eligible_for_valuation_driven_allocation` implies a publishable point estimate** where the
  field is present; diagnostic/refused/conditional valuations are not promoted.
- **Missing valuation is not zero and is not a company-specific return.** Missing company returns
  stay unresolved or use an explicitly labelled generic market baseline. The generic baseline
  cannot masquerade as a company-specific return: the optimizer now marks generic-baseline rows
  `available = False`, `company_specific = False`, `basis = "market_baseline_fallback"`, and
  `economic_eligibility.assets_with_available_expected_return` / `valuation_driven_eligible`
  exclude them (an all-baseline portfolio reports zero valuation-driven available assets).
- **Return bases stay comparable.** Canonical bases distinguish verified total return, conditional
  total return, price-only return, strategic asset-class baseline, generic market baseline and
  missing. Mixing material weights of price-only returns with verified/conditional total returns
  withholds active recommendations (`withheld_incompatible_return_bases`). When company-specific
  research covers less than the configured minimum (50%) of weighted expected return, active
  recommendations are withheld and the report does not claim the current portfolio is proven
  optimal (`withheld_insufficient_research`, reason `insufficient_company_specific_research`).
- **Red-flag purchase gates cannot be bypassed.** `red_flags.purchase_eligibility = blocked`
  (or critical/serious findings) blocks increases, new positions and valuation-driven optimization;
  unassessed/insufficient-evidence/partial-coverage/manual-review states cannot permit automatic
  purchases. Critical findings and blocked gates are propagated from the red-flag assessment into
  the assessment component.
- **Restrictions are respected.** Restricted/locked/non-tradable capital is excluded from
  investable NAV, never sold/deployed, and preserved in the portfolio; current holdings remain a
  genuine alternative even when they violate a new hard constraint.
- **Mandates and constraints are explicit.** Hard strategic/user mandates return explicit
  `infeasible_mandate` when no feasible portfolio exists; feasible rebalances are not mislabeled
  infeasible merely because the current portfolio violates a new constraint. Every relevant
  constraint has a status (`enforced`, `partially_enforced`, `unsupported`, `not_applicable`);
  unsupported mandatory constraints block authoritative recommendation publication.
- **Unknown tax is not zero.** Signed sell quantities are converted to positive disposal
  quantities for FIFO lot matching; missing lots, missing cost basis, uncovered quantities and
  snapshot-only acquisition dates produce explicit unknown/conditional tax status (`insufficient_lot_data`,
  `unknown`), which feeds the material-unknown-tax gate. Snapshot dates are not treated as proven
  acquisition history.
- **FX conversion is explicit and injected before accounting.** Market FX is applied to raw lots
  before `compute_portfolio`; when FX is absent, excluded values are disclosed in
  `disclosures.fx_conversion` and in report limitations rather than silently reducing NAV. A
  missing-currency cash row emits `missing_cash_currency` and is documented as a residual
  limitation.

## 3. Coverage contract (WP6)

Implementation: `src/invest/portfolio/coverage.py` (backward-compatible extension of 7.3 coverage).

- Funnel stages per instrument/issuer: accounting identification, economic classification,
  issuer identity, market price, historical market data, financial statements, research
  availability, guidance, management evidence, red-flag evidence, peer availability, dependency
  coverage, quantified dependencies, publishable valuation, expected-return availability,
  allocation eligibility, purchase eligibility, remaining limitations.
- Separate denominators (counts and NAV): total accounting NAV, investable NAV,
  research-eligible NAV, operating-company equity NAV, security-optimization universe and
  relevant asset-class NAV. A generic baseline is never counted as company-specific research;
  statement availability is distinct from publishable valuation and from allocation/purchase
  eligibility.
- Missing coverage is grouped by primary root cause per unresolved holding with NAV impact:
  missing company research, missing filing, missing financial observation, insufficient
  management evidence, unsupported specialized methodology, unavailable external provider,
  research budget, stale data, ambiguous economic classification, economic validation failure,
  material red flags, unresolved claims (plus explicit unspecified fallback only when no evidence).
- In the real run, primary root causes summed to 94.21% of accounting NAV; the remaining 5.79% is
  cash. See `m7_4_research_coverage.md`.

## 4. Executable coverage

New-focused tests: `tests/portfolio/test_m7_4_coverage.py`,
`test_m7_4_eligibility.py`, `test_m7_4_returns.py`, `test_m7_4_review_fixes.py`,
`test_m7_4_research_orchestration.py`, `test_m7_4_constraints.py`,
`test_m7_4_integrated.py`, `test_m7_4_risk_units.py`, `test_m7_4_selective_inputs.py`; existing
`tests/portfolio/test_security_optimization.py` and `test_portfolio.py` remain green.
