# Milestone 7.1 — Portfolio Risk Analysis and Stress Testing

> **M7.1.1 correction notice (2026-12-22):** numerical correctness (XIRR signs, TWR flow handling, local/base FX attribution, off-by-one indexing, coverage gates, CVaR tail reliability, PSD validation, stress attribution/precedence/methodology separation) and allocation readiness are audited and corrected in `docs/10_portfolio_correctness_and_allocation_readiness.md`. Pre-7.1.1 artifacts are preserved as `docs/audit/m7_1_pre_7_1_1_*`; corrected synthetic and real-market-data reports supersede the earlier demonstration numbers below.

Date: 2026-12-22. Status: completed; read-only risk analysis only. No portfolio optimization, allocation recommendation or trade execution was implemented. Milestone 7.1 stops here.

## Preliminary corrections completed

1. **Scenario semantics (factor direction vs company outcome).**
   - Shared macro scenarios (`bear` → `GLOBAL_CONTRACTION`, `bull` → `GLOBAL_STRONGER_GROWTH`, inflation, supply, tariff) are explicitly labeled as **factor-direction scenarios**, not company-level bear/bull cases. Each valuation scenario now records `scenario_label`, `shared_scenario_id`, `factor_direction`, `scenario_semantics`, `company_outcome_class`, `company_outcome_label` and `is_comprehensive_company_level_bear_bull=false`.
   - Scenario results are not reordered: consistent shared factor realizations are preserved across companies while the resulting company-level economic outcome is classified from each company's own value (`favorable_company_outcome`, `adverse_company_outcome`, `neutral_company_outcome`).
   - Delta report before repair showed Bear $77.30 / Base $75.17 / Bull $74.31, which was economically misleading because Delta benefits when the global-contraction oil shock lowers fuel costs. Corrected report shows:
     - **Global contraction (shared macro scenario)** [`bear`], factor direction `adverse_global_demand_activity`: value **$77.87**, company outcome **favorable** (+$2.14 vs base $75.73).
     - **Global stronger growth (shared macro scenario)** [`bull`], factor direction `favorable_global_demand_activity`: value **$74.88**, company outcome **adverse** (−$0.86 vs base).
   - Isolated factor sensitivities remain separate in `isolated_factor_valuations` (for example DAL Brent +25% → −$2.14/share dependency-only) and are not conflated with full company scenarios.

2. **Historical FX and price integrity.**
   - Portfolio FX now preserves dated `fx_rate_history` (and active latest `fx_rates`) from direct/dated/CLI payloads.
   - At any `as_of` cutoff, `_fx_rate` selects only the latest rate dated on or before the cutoff; rates dated after the cutoff are rejected and cannot contaminate historical values. Missing cutoff-available FX creates `missing_fx_rate` and excludes unconvertible values from base-currency totals (no future-rate fallback).
   - Point-in-time `market_price_history` is selected on or before the requested cutoff; stale observations are flagged; analysis price fallback is blocked when the analysis date is after the cutoff (`analysis_price_after_cutoff_blocked`).
   - Historical reconstruction without snapshot history is explicitly labeled as a hypothetical current-holdings view rather than actual historical performance.

3. **Cross-listing price integrity.**
   - Issuer-level research is reusable across listings for factor/fundamental context, but fallback prices require exact listing identity (ticker/exchange) and matching currency, or an explicit `listing_prices` entry keyed by listing/currency. Different currencies, share classes, ordinary shares/ADRs and unverified conversion ratios are blocked (`cross_listing_price_transfer_blocked`, `research_reused_price_not_transferred`).
   - No fallback price is transferred across SAP ordinary (EUR) and SAP ADR (USD) or similar cross-listings; statement/point-in-time listing prices remain authoritative.

4. **Direct disclosed economic sensitivities (XOM Brent).**
   - Added generic filing extractor `src/invest/analysis/disclosed_sensitivities.py` for quantified price-to-earnings disclosures. The XOM FY2025 10-K discloses approximately **$700 million annual after-tax effect per $1/bbl Brent move on Upstream consolidated plus equity company earnings, excluding derivatives** for the year 2026.
   - Extracted as a **method-A direct disclosed sensitivity** with explicit metric (`after_tax_earnings`), tax basis (`after_tax`), scope (`Upstream consolidated plus equity company`), period (annual 2026), currency/units, exclusions and filing citation. Quarterly conversion uses the explicit `quarters_per_year` physical constant (annual amount / 4), not an unsupported numeric literal.
   - The direct disclosure is prioritized over AI qualitative/method-E routes for the same factor; superseded routes remain in validation lifecycle with evidence preserved and excluded from compiled calculation to avoid double counting. Scope is partial (upstream/equity company), approximate, forward-year and excludes derivatives; consolidated/downstream bridge and hedge offsets remain explicit limitations. This optional research improvement did not block portfolio development.
   - XOM repaired result: method-A edge `upstream_earnings_after_tax` compiled and affects valuation; isolated Brent +25% (+$20.83/bbl) → after-tax net income **+$14,582.75m** → year-1 FCFF increase → intrinsic value **$115.04 → $119.82 (+$4.77, +4.15%)**. Model summary: `docs/audit/m7_1_preliminary_corrections.json`.

## M7.1 implementation

New read-only modules:
- `src/invest/portfolio/risk_market.py`: point-in-time market panel, multi-currency returns, performance, risk metrics, correlations/covariance and asset-class risk models.
- `src/invest/portfolio/factors.py`: look-through economic factor exposure using the shared dependency graph.
- `src/invest/portfolio/stress.py`: historical/hypothetical/custom/combined stress engine, methodology reconciliation and liquidity/survivability.
- `src/invest/portfolio/risk_reporting.py`: consolidated report, JSON/Markdown, XLSX export (openpyxl if available, standard-library valid XLSX fallback) and SVG visualizations.

### Historical portfolio performance
Implemented TWR, MWR/XIRR, realized/unrealized gains, dividends/distributions, fees/financing costs, FX contribution, local vs base currency returns, capital contributions/withdrawals and benchmark-relative performance. Actual historical performance is reconstructed from imported statement snapshots/transactions and point-in-time prices/FX; where snapshot history is insufficient, performance is explicitly labeled **hypothetical historical performance of today's holdings** with limitation text. Flow timing assumptions are disclosed.

### Portfolio risk metrics
Annualized volatility, downside volatility, maximum drawdown, drawdown duration/recovery, historical VaR and CVaR/Expected Shortfall at configurable confidence, beta to benchmark, Sharpe, Sortino, Calmar, tracking error, information ratio and rolling metrics. Outputs include observation count, minimum required sample, volatility standard error approximation, VaR tail observation count, missing/stale observations and insufficient-coverage status. Benchmark/risk-free series are currency-matched to base currency (configured EUR benchmark and EUR risk-free series; fallback annual rate is configurable).

### Correlation and diversification
Pairwise, rolling, downside and stress-period correlations; noise-scaled constant-correlation stabilized covariance (preserving perfect ±1 correlation structures while shrinking noisy matrices); marginal and component risk contributions reconciling to portfolio volatility; diversification ratio, effective number of bets, risk-contribution HHI, issuer/economic-factor concentration and stress correlation breakdown. Minimum observations are enforced; insufficient history refuses covariance rather than fabricating values. Varying calendars/stale prices are aligned with forward-fill limits and missing flags; crypto continuous-trading/custody flags are carried in asset profiles.

### Look-through economic exposure
Shared dependency graph plus fund look-through allocated to underlyings with fund-value residual kept as indirect-fund exposure, preventing double counting. Taxonomy covers interest rates, inflation, credit spreads, oil/energy, semiconductor demand/capacity, AI capex, consumer demand, FX, tariffs/trade, supply-chain disruption, geopolitics, regulation and dynamically discovered factors. Exposures distinguish direct balance-sheet, revenue, manufacturing, supplier, customer, financing and indirect fund channels; separate verified quantitative, assumption-based and qualitative/unresolved exposures; report unmapped exposure explicitly (never zero-impact) and reject unreliable/refused intrinsic valuations as authoritative risk inputs.

### Multi-asset risk models
Distinct treatment metadata/profile for equities, equity ETFs, funds, government bonds, corporate bonds, short-duration, money-market funds, overnight-rate ETFs, cash/deposits, physical precious metals, listed precious-metal products, crypto, REITs and unclassified assets. Fixed income captures duration/convexity, credit spread, maturity, coupon, issuer/rating, refinancing/reinvestment and currency; precious metals distinguish physical vs listed financial vs miners; crypto captures continuous trading, extreme drawdown, custody and liquidity; cash captures nominal preservation, counterparty, inflation erosion and currency.

### Stress engine and scenario consistency
- Historical scenarios: dot-com collapse, 2008 GFC, European sovereign debt crisis, 2020 COVID crash and 2022 inflation/rate shock, sourced from configured historical market windows where reliable data exists (missing history is reported as unresolved, not zero impact).
- Hypothetical scenarios: global equity −10/−20/−35/−50%, semiconductor −40%, AI capex contraction, Taiwan supply-chain disruption, oil +25/+50/+100%, oil collapse, rates ±100bp, credit spreads +200bp, global recession, stagflation, EUR ±10%, gold correction, crypto collapse −60%, simultaneous equity/bond decline, correlation/liquidity breakdown and distribution cash-flow cut; configurable custom and combined scenarios (`A+B`, comma/plus lists).
- Distinguishes **A immediate mark-to-market**, **B fundamental intrinsic-value changes** (validated company sensitivities), and **C multi-period cash-flow effects**. B replaces A for eligible positions; C applies only to explicit non-overlapping distribution streams; row-level and portfolio-level losses reconcile, with methodology/interaction notes. Shared factor realizations apply across all holdings; hedges, pass-through, affected share and time lags are honored; unquantified exposures remain explicit unresolved stress risks (`does_not_imply_zero_impact=true`).
- Scenario losses are reported in base currency and % NAV, by asset class, by methodology and by position.

### Liquidity and survivability
Immediately available cash, settled/unsettled/reserved/locked cash, cash by broker and currency, configurable liquidation horizons (default 1/5/30 days), asset-class liquidation costs/haircuts, locked/restricted/private positions, forced-sale exposure and penalty, planned withdrawal and liquidity requirement shortfall, cash remaining after requirements, and liquidity under a stress scenario. `max_tolerable_drawdown` defaults to **35%** as a configurable test preference only, not a hardcoded universal preference.

### Reporting, CLI and exports
CLI commands implemented under `invest portfolio`:
- `risk`, `correlations`, `stress [--scenario NAME]`, `factors`, `liquidity`, `performance`, `risk-report`
- Common options: `--portfolio`, `--as-of`, `--analysis-results`, `--market-data`, `--config`, `--scenario`, `--window`, `--confidence`, `--rolling-window`, `--format text|json`, `--output`; `risk-report` adds `--report` (Markdown), `--xlsx` and `--visualizations-dir`.
- Scenario aliases include `recession`, `taiwan`, `covid`, `gfc`, `dotcom`, `rates_up`, `oil_up`, `crypto`, `gold`, `equity_bond`, `liquidity`, `semiconductor`.

## Demonstration artifacts

Fixtures:
- Deterministic risk market panel: `fixtures/synthetic/portfolio/risk_market_data.json` (1999–2026 monthly prices for equities/ETFs/bonds/gold/crypto/REIT/cash-like assets, FX histories, benchmark, risk-free and historical stress windows).
- Realistic diversified multi-asset portfolio: `fixtures/synthetic/portfolio/diversified_portfolio.json` (monthly snapshots 2024-01–2026-12, 16 positions across equities, ETF with look-through, government/corporate bonds, short-duration/money market, physical and listed gold, crypto, REIT, locked private equity; EUR/USD/CHF; transactions, dividends, fees, financing, contributions/withdrawals).
- Existing synthetic portfolio canonical import: `fixtures/synthetic/portfolio/synthetic_portfolio.json`.
- Generator: `scripts/generate_risk_fixtures.py`.

Artifacts:
- Existing synthetic portfolio: `docs/audit/m7_1_risk_report_existing_synthetic.{json,md,xlsx}` and `docs/audit/m7_1_visuals_existing/{correlation_heatmap,drawdown_chart,risk_contributions,scenario_comparison}.svg`. Snapshot span is under one year, so performance is correctly labeled **hypothetical historical performance of today's holdings** with explicit limitation. Results: NAV €241,086.91; risk status ok (59 obs); max drawdown −28.75%; 28 stress scenarios; unmapped exposure 0% (all factor-mapped), with explicit unresolved risk items where sensitivities are qualitative/assumption-based.
- Realistic diversified portfolio: `docs/audit/m7_1_risk_report_diversified.{json,md,xlsx}` and `docs/audit/m7_1_visuals_diversified/*.svg`. Monthly snapshots support **actual historical portfolio reconstruction**: NAV €91,343.20; TWR 15.74% cumulative, MWR/XIRR 8.57%; annualized vol 8.57%, max drawdown −11.90%; 33 observations; component risk contributions reconcile to 1.000000; economic-factor exposures include oil/energy, semiconductors, AI capex, rates, FX, inflation, consumer demand and dynamic crypto; 28 stress scenarios with explicit unresolved exposure; liquidity stress tested with the configured 35% tolerance.
- Preliminary correction artifact: `docs/audit/m7_1_preliminary_corrections.json`.

## Validation

Regression tests added in `tests/test_portfolio_risk.py` (with existing suite total **317 tests passing**):
- preliminary corrections: scenario factor-direction vs company outcome fields; historical FX cutoff selection; future FX contamination rejection; analysis price cutoff rejection; cross-listing/ADR price transfer blocked; disclosed sensitivity parsing preserving metric/tax/scope/period.
- independently calculated numerical fixtures: OLS beta, volatility, historical VaR/CVaR, max drawdown, constant-price cash, perfectly correlated/independent/negatively correlated assets, insufficient-history covariance refusal, missing price history excluded and reported.
- integration: actual vs hypothetical performance labels, distribution/fee/financing/FX decomposition, risk contribution reconciliation, ETF look-through no double count, factor/unmapped exposure, stress monotonicity, producer/consumer opposite oil signs, methodology reconciliation A/B/C, unresolved exposure preservation, locked/restricted liquidity forced-sale behavior, fixed-income/gold/crypto/cash asset models, JSON/Markdown/XLSX/SVG exports.

Quality: full suite 317 passed; Ruff clean; Pylint 10.00/10 exit 0. Additional live AI testing for the preliminary XOM disclosed-sensitivity integration and regenerated XOM/DAL/TSM artifact ≈**€0.35**, within the €2 cap; no paid subscriptions purchased.

## Limitations and unresolved risks

- Synthetic price/FX/benchmark histories are deterministic test fixtures, not real market data; real historical coverage depends on imported provider data and statement snapshots.
- Existing synthetic portfolio has insufficient snapshot span for actual performance, so it is explicitly hypothetical current-holdings performance; realistic diversified portfolio demonstrates actual reconstruction.
- Unquantified sensitivities remain unresolved stress risks; their exclusion from quantified loss totals does not imply zero impact. Generic overlays are labeled and not counted as dependency transmission.
- Fundamental stress uses only analysis-gated validated valuations; refused/unreliable intrinsic valuations are excluded. Dependency sensitivities may be assumption-based (method E) and are labeled accordingly.
- Non-linearity beyond bond convexity and explicit influenced shares is not fully modeled; scenario interaction effects are reported for multi-factor hits.
- No portfolio optimization, investment/allocation recommendations or trade execution; Milestone 7.1 ends here.
