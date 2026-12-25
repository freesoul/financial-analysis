# Milestone 7.4 — Independent integration review (WP17)

An independent read-only `code-reviewer` pass examined the merged 7.3.1 + 7.4 code, tests and
generated artifacts, then the orchestrator implemented and regression-tested every critical and
major finding. Findings and resolutions are recorded below with the verification evidence. No
orders or broker mutations were performed.

## Critical findings — resolved

| # | Finding | Resolution | Verification |
|---|---|---|---|
| C1 | `_apply_tax_estimate` passed signed negative sell quantities to `lot_gains`, collapsing realized gains/tax to zero; missing lots were not marked unknown, and snapshot dates could masquerade as true holding periods | Passed absolute disposal quantity and base unit price; lot lookup by account/listing/symbol with symbol fallback; missing lots, missing cost basis, uncovered quantities, and snapshot-only dates now produce explicit unknown/conditional tax; `_plan_costs` sees material unknown-tax exposure; post-trade reconstruction deducts known tax/cost in base currency | New `tests/portfolio/test_m7_4_review_fixes.py::TaxEstimateTests` (signed sell yields gain 2500/tax > 0; missing lot/basis unknown; snapshot date not fabricated); 7.3.1/7.4 tax checks and scenario 15 pass |
| C2 | `_load_issuer_analysis` fallback bypassed point-in-time/offline/refresh research outcomes by reloading a cached analysis when orchestration returned none/future/stale | Fallback disabled whenever a `research_execution` outcome is supplied; direct fallback refuses future-dated documents | `CacheFallbackTests` (future document refused at earlier as-of, accepted at later as-of); point-in-time acceptance and research-plan tests pass |

## Major findings — resolved

| # | Finding | Resolution | Verification |
|---|---|---|---|
| M1 | Integrated `transactions` block took `rebalance` instead of its nested `trades` dict; offers/costs were missing/wrong shape | Transactions block now uses the trade payload: `trades`/`sells`/`funded_buys`/`unfunded_buys`/`rejected`/`restricted_or_unsellable` are lists; `costs` includes `total_base`, trade count and per-trade base costs; tax/warnings/cash merged coherently | `test_m7_4_integrated` schema/render checks; `test_m7_4_review_fixes::test_integrated_transactions_block_is_lists_and_costs`; scenario 1/27 no-action reports |
| M2 | `high_confidence` executed full target; `cash_only`/`contributions_only` returned current weights and never deployed | `_effective_plan` executes stored selected targets for high-confidence/cash-only/contributions-only/risk/strategic; `_target_for` deploys available cash (2% cost buffer) or contributions into target proportions without sales; trade sizing uses post-contribution NAV; post-trade weights use effective NAV | `test_high_confidence_uses_selected_target`, cash/contrib deployment tests; scenario 18 real target shift + controlled permitted execution (1 trade each, no sales/unfunded); no active real recommendation because permissions correctly block purchases |
| M3 | Missing-FX lots excluded from NAV/weights/risk with insufficient disclosure and silent base-currency treatment of one cash row | CLI handlers now inject market FX into the raw consolidated portfolio before `compute_portfolio`; disclosures include `fx_conversion`; limitations/platform output surface incomplete FX; missing-currency cash row emits `missing_cash_currency` warning; FX injection is load-bearing (26.72% of invested value would be excluded without it) | Independent reconstruction F2: 122/122 lots included, 0 missing-FX errors, NAV matches to <1e-9; residual warning documented in `m7_4_risk_reconciliation.md` |
| M4 | Generic baseline fallback was marked `available` and counted as valuation-driven availability in the optimizer | Optimizer propagates `company_specific`/`basis`; generic baseline rows are `available=false`, `company_specific=false`, `basis=market_baseline_fallback`; `economic_eligibility` excludes them | `test_generic_baseline_is_not_valuation_driven_available`; scenario 13 and 28; WP7 provenance tests |
| M5 | Cross-listing ticker aliasing merged distinct issuers and listing valuation comparisons ignored currency/ADR conversion | Bare base-symbol aliases removed from issuer grouping and cache lookup keys; listing valuation comparison withheld when valuation/listing currencies differ without verified conversion (`listing_currency_differs_from_valuation_currency`) | `test_dotted_listing_symbol_does_not_merge_distinct_issuers`; currency comparison unit tests; coverage/identity tests |
| M6 | Multi-currency trade costs were mixed with base notional and FX conversion cost omitted | `transaction_cost` converts local costs to `total_base` via implied base/local rate, adds FX conversion cost when trade currency differs from base, and funding/net-proceeds/post-trade reconstruction use `total_base` | `test_multicurrency_trade_cost_uses_base_notional_and_fx_cost`; controlled multi-account funding test; post-trade reconstruction checks |
| M7 | WP3 publishable gate was absent from assessment eligibility and cache schema validation missed newer schema versions | `build_security_assessment` surfaces `eligibility.point_estimate_publishable`/`conditional_valuation`; schema version classification rejects unknown/newer and legacy/superseded versions in the production library | `test_unknown_future_schema_version_is_incompatible`; diagnostic-only valuation scenario 13; red-flag gate tests |

## Minor findings — resolved

| # | Finding | Resolution |
|---|---|---|
| N1 | Stress covariance left negative correlations unchanged while contract said raise all off-diagonal correlations | `stress_covariance` now raises every off-diagonal correlation to the floor; independent reconstruction and `test_stress_raises_negative_correlations_to_floor` verify |
| N2 | Implied-payout conditional total return had contradictory top-level flags | `total_is_conditional` aligns with canonical conditional basis (`not available or not explicit`); tests cover |
| N3 | `_row_is_raw_position` used tuple membership and missed raw rows with `lot_id`/`account_id` only | Fixed to `any(field in row ...)`; research orchestration tests pass |
| N4 | Annualization units and optimizer placeholder covariance (raised by WP16 before review) | Covariance annualized once at the security boundary; optimizer consumes decision-engine covariance block (supports `covariance` key/reorder); report exposes `annualized`, `periods_per_year`, units, stress floor; current-method volatility matches counterfactual volatility 7.8328% |

## Confirmed good invariants (reviewer + verification)

- Withheld/diagnostic valuations are refused in `extract_valuation_inputs`; price-only vs
  total-return basis classification and incompatible-basis withholding are enforced.
- Blocked/manual-review/insufficient-evidence issuers cannot be increased/opened; restricted and
  non-tradable holdings are preserved; current holdings remain an alternative; infeasible/unsupported
  mandates block authoritative publication.
- Research execution isolates issuers, preserves successes, respects budget caps and makes no paid
  calls in estimate-only/offline modes.
- Cache library rejects legacy/superseded markers and future-dated entries at lookup; fallback
  bypass removed.
- 7.4 tracked artifacts contain no private balances/quantities/account ids/tax lots; the private
  integrated report is gitignored.
- Pre-existing tracked leakage predating 7.4 was flagged (historical `m7_1_1_risk_report_real_market.json`,
  absolute paths in historical `m7_3_5`/`m7_3_6` artifacts); it is not introduced by this milestone
  and was not modified in an unrelated cleanup per repository guidance.

## Residual limitations (documented, non-blocking)

1. One snapshot cash row has no currency field (≈1.52% of NAV), treated as base EUR with a
   `missing_cash_currency` warning; its FX risk is omitted.
2. One broker reconciliation data-quality error and 3 warnings are disclosed; decisions are not
   presented as executable while unreconciled.
3. The shared risk engine is periodic monthly internally; annualization happens once at the
   security-covariance boundary (documented to avoid double annualization).
4. Per-asset risk contributions and optimizer target weights (for non-selected optimizer methods)
   are not fully serialized in the integrated JSON; Euler risk identity and current/optimizer
   volatility were verified independently instead.
5. 31 research-eligible issuers remain uncached; this is the primary usefulness limitation and is
   quantified in `m7_4_research_coverage.md` / `m7_4_recommended_next_priorities.md`.

No critical or major review finding remains unresolved.
