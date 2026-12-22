# Milestone 7.1.1 — Portfolio numerical correctness, historical validation and allocation readiness

Date: 2026-12-22. Status: completed; corrections and validation only. No Milestone 7.2 work, portfolio optimization, allocation recommendation or trade execution was implemented.

## 1. Performance and cash-flow correctness

### XIRR sign defect and correction

The independent review identified reversed investor cash-flow signs in `performance_analysis`: contributions were treated as positive investor flows and withdrawals as negative investor flows. The diversified demonstration's corrected dated investor cash flows are:

| Date | Investor cash flow (EUR) | Meaning |
|---|---:|---|
| 2024-02-28 | −75,621.458010 | Opening NAV (investor investment) |
| 2025-06-10 | −5,000.00 | Contribution (investor outflow) |
| 2026-03-15 | +2,000.00 | Withdrawal (investor inflow) |
| 2026-11-28 | +91,293.204908 | Closing NAV (investor terminal inflow) |

Independent bisection and the production solver both return **5.645170%** (previously **8.570604%**). The solver reports cash-flow sign changes, unique-root/no-root/multiple-root status, and does not publish a single XIRR when multiple real roots are possible. Tests cover regular/irregular dates, multiple deposits/withdrawals, negative returns, no valid root, and the classic multiple-root case `[-100, +230, -132]` (roots near 10% and 20%; production returns `multiple_roots_possible` and no single rate).

### TWR flow handling and period restrictions

- External cash flows are now period-restricted to `start < transaction_date <= period_end/as_of`; contributions and withdrawals retain separate positive magnitude fields and signed investor cash-flow records.
- Internal transfers between brokers/accounts are detected and excluded from external flows (recorded in `internal_transfers_excluded`); investment buys/sells are not external investor flows.
- If valuations immediately before external flows are available in imported `valuation_history` (or pre-flow NAV is provided), exact subperiod TWR is used (`twr_method=exact_pre_flow_valuations`).
- Otherwise Modified Dietz weights each external flow by the remaining fraction of the interval between available valuations (`twr_method=modified_dietz_between_valuations`), and the timing/approximation limitation is reported in `flow_timing_assumption` and the Markdown report. For the synthetic diversified demonstration TWR changed from **15.74%** to **16.07%** under Modified Dietz.
- Income, fees, financing, taxes, realized gains, contributions and withdrawals are restricted to the requested period and as-of cutoff (tested with out-of-period and post-cutoff transactions).
- Fixed the hypothetical current-holdings off-by-one return index (returns were indexed one observation ahead and could align with the wrong period); benchmark and risk-free series are explicitly length/date-aligned with portfolio returns and alignment status is reported. Synthetic existing-portfolio hypothetical TWR changed from **1.17%** to **8.91%** after fixing indexing/alignment; hypothetical current holdings now report no investor MWR/XIRR (`None`, not applicable) and a separate holding-period IRR.

## 2. Currency and performance attribution

`_asset_return_panel` now maintains separate local-currency price series, FX series and base-currency returns per asset, plus base-currency nominal cash and foreign-currency cash as distinct assets (foreign cash retains FX risk). Attribution uses actual start-of-period historical holdings/weights for reconstructed portfolios (fixed current weights only for explicitly labelled hypothetical current-holdings performance).

Performance reconciliation components:
- local asset performance,
- currency translation,
- asset/FX interaction,
- dividends and distributions,
- interest,
- fees/financing/taxes,
- residual unexplained effects.

Exact numerical tests confirm:
- unchanged local price + USD −10% vs EUR → local 0, currency translation −10%, interaction 0, base return −10%, residual 0;
- local +10% with unchanged FX → local +10%, FX 0, residual 0;
- simultaneous local +10% and FX −10% → local +10%, FX −10%, interaction −1%, base −1%, residual 0;
- foreign-currency cash produces FX return and is not given zero volatility.

Adjusted-close total-return series include distributions in price returns; the engine does not add dividend/interest cash transactions again for those assets (`distribution_double_count_control` and `distribution_double_count_detail` report cash amounts, components added, and whether adjusted prices were used). Mixed/unadjusted bases are explicitly labelled.

**Demonstrated correction:** local-currency total return changed from **34.48% → 22.95%**, FX contribution from **−13.94% → −2.59%** (now translation + interaction arithmetic sum), and the additive decomposition reconciles to arithmetic period returns (`reconciliation_check ≈ 0`); compounded TWR differs only by the separately reported compounding/timing effect.

## 3. Market data and risk coverage

- Base-currency cash is the **only** instrument given an explicit nominal zero-volatility treatment (`zero_volatility_justification=base_currency_nominal_principal`). Foreign cash uses FX returns. Money-market funds, short-duration bonds and other cash equivalents with missing history are `missing_price_history`, have no zero-volatility assignment, are excluded from covariance, and their excluded weight is reported **before renormalization** (`excluded_weight_before_renormalization`, `weights_renormalized`, `excluded_assets`).
- Configurable minimum coverage (`min_coverage_fraction`, default 0.80) gates portfolio risk/covariance publication. Below the minimum, status becomes `insufficient_coverage`, covariance/risk publication is blocked (`publishable=false`), rather than silently representing the full portfolio with covered assets.
- Stabilized covariance uses noise-scaled constant-correlation shrinkage, bounds the target correlation to the feasible PSD range, validates eigenvalues with Jacobi iteration (`covariance_positive_semidefinite`, `min_eigenvalue`, `psd_enforced`), and falls back to diagonal variances only if needed.
- Annualization uses the configured `periods_per_year` (12 monthly, 252 daily). Daily and monthly risk are both supported: real-data reports include monthly historical-NAV risk plus a separate daily current-holdings risk/correlation calculation where daily benchmark/price/FX/risk-free data exist.
- Historical VaR is an empirical order-statistic calculation with effective tail observation count; CVaR/Expected Shortfall is flagged unreliable when the tail count is below `min_tail_observations` (default 10). With 33 monthly returns at 95%, the tail contains only **2 observations**, so `cvar_reliable=false`, `cvar_publishable=false`; the report labels it **NOT RELIABLE** instead of presenting it as authoritative. With 130 monthly observations the tail has **7 observations**, still below 10 and flagged unreliable.
- Confidence levels outside (0,1) are rejected; benchmark/risk-free misalignment is reported and does not silently pad beta/tracking-error calculations with compressed return series.
- Drawdown metrics now report the correct peak/trough indices, duration to trough, trough-to-recovery duration, total drawdown duration, and `recovered` state.

## 4. Stress engine correctness

- Removed the factor-attribution no-op (`loss_by_factor` previously added `0.0`). Every stress result now has reconciled attribution by position, asset class, economic factor, currency, account, methodology, and unresolved exposure; geometric/total reconciliation differences are tested to numerical tolerance.
- Sensitivity precedence is explicit. Verified company-specific disclosed/validated sensitivity (priority 100, e.g. XOM method-A filing disclosure) is not overridden by instrument metadata (80/40) or weaker company assumptions (50). The candidate list, chosen priority/source, and lower-priority candidates are reported. Immediate instrument metadata is not allowed to masquerade as fundamental intrinsic-value sensitivity.
- Units are explicit in `shock_unit_interpretation`: asset shocks are fractional market-value returns; factor shocks for rates/spreads/inflation are absolute percentage-point changes as decimals (0.01 = 100bp/1pp); price/demand factors are fractional percent moves (0.25 = +25%), sensitivities per 1 percentage point; FX shocks are base-currency appreciation/depreciation with foreign translation `1/(1+base_shock)−1`; B conversion uses factor shock × sensitivity and reports the assumption; C uses distribution cut/years/discount rate.
- Methodologies are separated:
  - **A immediate market-price loss** (historical returns or asset/rate/credit/FX/immediate-factor shocks);
  - **B fundamental intrinsic-value change** from validated company sensitivities;
  - **C multi-period cash-flow** distribution PV effect.
  - B intrinsic-value percentage change is **not** applied to quoted market value unless `fundamental_transmission.explicit_assumption=true` (built-in B oil scenarios explicitly declare proportional 1:1 repricing assumption without assuming valuation-gap convergence). A custom B scenario without this assumption returns headline loss `null` and reports intrinsic reference change separately.
  - Combined scenarios default to `separate_methodologies_not_combined`, `loss_base=null`, with independent A/B/C sections; headline summation requires explicit `combination_reconciliation.allow_sum_non_overlapping`. Duplicate shocks in combined scenarios are deduplicated (keeping the larger magnitude) and recorded in `overlapping_shock_keys`, never blindly summed.
- Hardcoded gain/loss clipping to ±market value was removed. If a shock would exceed market value, the row is flagged (`exceeds_market_value`) for nonlinearity/leverage review rather than silently clipped.
- Hedges, pass-through/offset, affected share, lag and shock-duration adjustments are applied once (not twice when already embedded in company valuation sensitivities); contract/price locks zero immediate repricing with an explicit note; bond convexity is applied; multi-factor interaction caveats are reported.
- **XOM/DAL same Brent shock chain (diversified demo, +25% oil):** XOM disclosed method-A upstream earnings-after-tax sensitivity (verified) gives intrinsic value +4.15%, market-value gain €122.17; DAL method-E assumption gives intrinsic value −2.82%, market-value loss €66.44. Net B loss = **−€55.73** (net gain), gross losses **€66.44**, gross gains **€122.17**, offsetting contributions explicitly reported, factor attribution `oil_energy = −€55.73`. Dependency chains retain edge IDs, methods, financial lines, directions, sensitivities, financial-statement adjustments and forecast FCFF deltas.

## 5. Real historical validation

A separate reconstructed reference portfolio uses **real observed public market data** (Yahoo Finance public chart API, adjusted closes, daily observations 2007-01-01 to 2026-12-22, retrieval timestamp recorded) cached in `fixtures/real/portfolio/real_market_data.json`; the reconstructed portfolio is `fixtures/real/portfolio/real_reference_portfolio.json` (monthly month-end snapshots 2016-01-29 to 2026-11-30, initial EUR 100,000, target weights, EUR 10,000 withdrawal 2021, EUR 5,000 contribution 2023, annual fees). It is explicitly classified **`reconstructed_reference_portfolio_real_market_data`**, not actual investor statement history.

Coverage: US equities (XOM, DAL, AAPL), European equities (SAP.DE, ASML.AS), Asian semiconductor (TSM US ADR), broad equity ETF (SPY), US government bonds (IEF), US corporate bonds (LQD), short-duration T-bills (BIL), listed gold trust (GLD), Bitcoin (BTC-USD), EUR and USD cash. 12 assets, ~4,400–5,100 daily observations each (BTC starts 2014-09-17; BIL 2007-05-30; others 2007); XOM/DAL/TSM included for research/dependency integration. Documented proxies/limitations: TSM ADR is not a direct Taiwan-listed share; SPY is a US equity proxy; IEF/LQD/BIL are US-listed ETFs (not EUR government/corporate bonds); GLD is listed financial gold, not physical vaulted gold; no direct Japanese/China-listed equity; BTC/BIL respect inception dates; dot-com crisis is outside the fetched 2007+ window and is explicitly reported `historical_window_unavailable_in_dataset` rather than fabricated.

Real observed validation windows (daily total-return adjusted prices converted to EUR with daily FX):
- **COVID 2020** (2020-02-19 to 2020-03-23): A immediate loss **−27.93%** of NAV; all positions have real history; row/factor/asset/currency/account reconciliations zero difference.
- **2022 inflation/rate shock** (2022-01-03 to 2022-10-14): A immediate loss **−31.94%** of NAV; reconciled.
- GFC 2007-10-09 to 2009-03-09 and European sovereign 2010-04-01 to 2012-06-30 are available for assets existing then; BTC (inception 2014) is explicitly unresolved rather than assigned a synthetic return. Dot-com is unavailable in the dataset and reported as such.

Real reconstructed portfolio results (`docs/audit/m7_1_1_risk_report_real_market.{json,md,xlsx}`):
- NAV **€778,065.13**; period 2016-01-29 to 2026-11-30; TWR **689.12% cumulative** (Modified Dietz); XIRR **21.09%** (unique root); benchmark EUR SPY proxy return included.
- Monthly risk: 130 observations, annualized volatility **28.09%**, max drawdown **−45.43%**, 95% historical VaR 8.02%, 95% CVaR 11.70% flagged unreliable (7 tail observations < 10).
- Daily risk (current-holdings model portfolio, 252-day window, 252 periods/year): separately reported; covariance 3,068 daily observations.
- Allocation-critical readiness differs by capability: historical performance/risk/covariance/strategic asset-class analysis are `eligible_with_conditions` for this reconstructed real-data reference portfolio; fundamental scenario analysis and valuation-driven optimization are **ineligible** (validated company-analysis NAV share 29.1% < 80%; unresolved factor exposure > threshold; reconstructed rather than actual investor history; no optimization).

Synthetic fixtures remain explicitly classified `synthetic_mathematical_demo` and are not presented as observed historical performance.

## 6. Independent numerical reconstruction

`docs/audit/m7_1_1_independent_reconstruction.py` does not import production calculation modules. It independently reconstructs from raw JSON:
NAV, monthly NAV series, Modified Dietz TWR, dated cash-flow XIRR (independent bisection), period-restricted realized gains, local/FX attribution components, annualized volatility, max drawdown, historical VaR/CVaR, covariance/portfolio volatility/component risk contributions, equity-decline A, COVID historical A, and oil +25% B loss.

Results:
- Synthetic diversified demonstration: **35 comparisons, all passed** (`docs/audit/m7_1_1_independent_comparison_synthetic.json`), tolerances 1e-8 for returns/risk, 1e-4–2e-4 for NAV/attribution/volatility/covariance, 2e-3 for stress losses; maximum differences are rounding-level.
- Real reconstructed reference portfolio: **31 comparisons, all passed** (`docs/audit/m7_1_1_independent_comparison_real.json`), including NAV, TWR, XIRR, FX attribution, volatility, max drawdown, VaR/CVaR, covariance risk contributions, COVID and oil stress losses.

## 7. Allocation readiness

Machine-readable statuses implemented in `src/invest/portfolio/readiness.py` and attached to every risk report (`allocation_readiness.statuses`):
`historical_performance_analysis`, `portfolio_risk_analysis`, `covariance_based_allocation`, `fundamental_scenario_analysis`, `strategic_asset_allocation`, `valuation_driven_optimization`.

Each status contains `status` (`eligible` / `eligible_with_conditions` / `ineligible`), `eligible`, `eligible_for_decision_use`, `blocking_reasons`, `conditions`, and evidence (sample size, coverage, PSD, excluded weight, data classification, currency integrity, unresolved factor share, validated analysis NAV share, CVaR reliability, liquidity shortfall, etc.).

Statuses for demonstrations:
| Capability | Synthetic diversified | Existing synthetic | Real reconstructed reference |
|---|---|---|---|
| Historical performance analysis | eligible_with_conditions | eligible_with_conditions | eligible_with_conditions |
| Portfolio risk analysis | eligible_with_conditions | eligible_with_conditions | eligible_with_conditions |
| Covariance-based allocation | **ineligible** (synthetic data) | **ineligible** (synthetic/hypothetical) | eligible_with_conditions |
| Fundamental scenario analysis | **ineligible** | **ineligible** | **ineligible** (validated coverage 29.1% < 80%) |
| Strategic asset allocation | **ineligible** | **ineligible** | eligible_with_conditions |
| Valuation-driven optimization | **ineligible** | **ineligible** | **ineligible** |

This demonstrates the required separation: the real reconstructed portfolio is conditionally eligible for strategic asset-class risk analysis while remaining ineligible for valuation-driven stock selection/optimization. Synthetic demonstration data are explicitly ineligible for allocation use. No gate was weakened to make a demonstration pass.

## 8. Before/after material numerical corrections

Full machine-readable comparison: `docs/audit/m7_1_1_before_after_corrections.json`. Pre-7.1.1 demonstrations preserved as `docs/audit/m7_1_pre_7_1_1_risk_report_*`.

| Metric | Before 7.1.1 | After 7.1.1 |
|---|---:|---:|
| Diversified XIRR | 8.5706% | **5.64517%** (matches independent) |
| Diversified TWR | 15.74% | **16.07%** (Modified Dietz) |
| Local-currency total return | 34.48% | **22.95%** |
| FX contribution (arithmetic decomposition) | −13.94% (wrong construction) | **−2.59%** |
| Hypothetical current-holdings TWR (existing synthetic) | 1.17% | **8.91%** (off-by-one fixed) |
| Existing synthetic hypothetical XIRR | 0.24% (not applicable) | **None** (clearly not applicable) |
| 95% CVaR tail reliability | not reported | **2 tail obs at 33 monthly returns → unreliable**; 7 at 130 → still unreliable |
| Covariance PSD | not checked | **validated PSD, min eigenvalue reported** |
| Missing MMF/short-duration history | silently constant zero vol | **missing/excluded; coverage gate can block publication** |
| Combined A/B/C scenario headline | implicit combination | **separate methodology results; headline null unless explicitly reconciled** |
| Stress factor attribution | added 0.0 | **reconciles to methodology loss** |
| B intrinsic % to market loss | directly applied | **requires explicit transmission assumption** |

## 9. Deliverables, validation and commits

- Preserved original demonstrations: `docs/audit/m7_1_pre_7_1_1_*`.
- Corrected synthetic demonstrations: `docs/audit/m7_1_risk_report_diversified.*`, `m7_1_risk_report_existing_synthetic.*`, SVG visuals.
- Real-data validation: `fixtures/real/portfolio/real_market_data.json`, `real_reference_portfolio.json`, `real_risk_config.json`, `scripts/fetch_real_portfolio_data.py`, `scripts/build_real_reference_portfolio.py`, `docs/audit/m7_1_1_risk_report_real_market.*`, `docs/audit/m7_1_1_visuals_real/`.
- Independent reconstruction: `docs/audit/m7_1_1_independent_reconstruction.py`, comparison JSONs for synthetic (35 passed) and real (31 passed).
- Before/after: `docs/audit/m7_1_1_before_after_corrections.json`.
- Tests: **329 tests passed** across full suite, including new M7.1.1 numerical cases and real-market checks; Ruff check/format clean; Pylint **10.00/10 exit 0**.
- Live AI testing: none required for M7.1.1 (deterministic real data fetch and cached existing analysis/evidence); additional live-AI spend **€0**. No paid subscriptions purchased.
- Commits: corrections committed separately from validation/deliverable work.

## 10. Readiness verdict for Milestone 7.2

**Not yet fully ready for allocation optimization.** The numerical correctness defects identified in review are fixed and independently validated for NAV, TWR, XIRR, FX attribution, risk metrics, covariance/risk contributions and stress scenarios.

**Ready now (conditionally):** supervised portfolio risk analysis and strategic asset-class analysis using the reconstructed real-market-data reference portfolio, with explicit conditions: reconstructed rather than actual investor history, short historical CVaR tail, qualitative/assumption factor exposures, correlation/liquidity stress breakdown, and proxy/inception limitations.

**Not ready / genuinely blocking for valuation-driven optimization or production allocation:**
1. No actual anonymized IBKR/eToro statement history with verified holdings/cash/FX reconciliation has yet been validated as actual investor performance (only reconstructed real-market reference and synthetic demonstrations exist).
2. Validated company-analysis coverage on the real reference portfolio is only 29.1% of NAV and unresolved economic-factor exposure exceeds threshold; XOM/DAL/TSM fundamental chains are validated/labelled, but most other holdings lack validated issuer sensitivities.
3. Monthly CVaR tail samples remain insufficient for reliable extreme-loss estimation; daily history helps risk coverage but daily current-holdings risk is a model-portfolio calculation, not historical actual-portfolio daily NAV.
4. Real-data proxies (TSM ADR, SPY/US bond ETFs, GLD financial gold, no physical gold/EUR government bonds, no dot-com history) must be accepted or replaced with target real instruments/history.
5. Stress scenarios still contain unresolved exposures and B scenario market transmission relies on an explicit proportional-repricing assumption; these must remain disclosed and cannot be treated as complete loss estimates.

Milestone 7.1.1 stops here. Milestone 7.2 was not started.
