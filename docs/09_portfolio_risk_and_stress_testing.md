# Milestone 7.1 — Portfolio Risk Analysis and Stress Testing

> **M7.1.1 correction notice:** numerical correctness (XIRR signs, TWR flow handling, local/base FX attribution, off-by-one indexing, coverage gates, CVaR tail reliability, PSD validation, stress attribution/precedence/methodology separation) and allocation readiness were audited and corrected in `docs/10_portfolio_correctness_and_allocation_readiness.md`. Corrected synthetic and real-market-data reports supersede the earlier demonstration numbers below.

**Date:** 2026-12-22. Completed read-only risk analysis; no optimization, allocation recommendation or trade execution.

## Preliminary corrections completed

1. Shared macro scenarios relabeled as factor-direction scenarios with per-company economic outcome classification; no mechanical monotonic ordering.
2. Dated FX history and point-in-time prices/FX prevent future-rate contamination; cross-currency/ADR price fallback requires exact listing identity/currency.
3. Generic disclosed-sensitivity extractor; XOM 10-K Brent $700m per $1/bbl annual after-tax upstream sensitivity became method A with scope/tax/period/exclusions and superseded the qualitative route. Preliminary XOM value $115.04 → $119.82 on an isolated Brent +25% shock (summary in `docs/audit/m7_1_preliminary_corrections.json`).

## Implementation

- **Performance:** TWR, MWR/XIRR, realized/unrealized gains, dividends/distributions, fees/financing, FX contribution, local vs base returns, contributions/withdrawals, benchmark-relative performance; explicit hypothetical-current-holdings label when snapshot history is insufficient.
- **Risk:** annualized/downside volatility, drawdown duration/recovery, historical VaR/CVaR, beta, Sharpe, Sortino, Calmar, tracking error, information ratio, rolling metrics and sample/uncertainty/missing-coverage diagnostics.
- **Correlation/diversification:** pairwise/rolling/downside/stress correlations, stabilized covariance, marginal/component risk contributions reconciling to volatility, diversification ratio/effective bets/concentration.
- **Look-through factors:** shared dependency graph economic exposure with verified/assumption/qualitative separation and explicit unmapped risk.
- **Multi-asset models:** fixed income duration/convexity/credit/maturity, physical/listed/miner gold, crypto custody/liquidity, cash nominal/counterparty/inflation/currency.
- **Stress:** historical/hypothetical/custom/combined scenarios with A/B/C methodology reconciliation and unresolved-exposure preservation.
- **Liquidity/survivability:** configurable horizons, costs, locked positions, forced sales, withdrawals, liquidity requirement and max tolerable drawdown (35% test config).
- **CLI/reporting:** `invest portfolio risk|correlations|stress|factors|liquidity|performance|risk-report`; JSON/Markdown/XLSX and SVG correlation/drawdown/risk-contribution/scenario charts.

## Fixtures and demonstration artifacts

- `fixtures/synthetic/portfolio/risk_market_data.json` (1999–2026 monthly multi-asset prices, FX, benchmark, risk-free, stress windows), `diversified_portfolio.json` (monthly snapshots 2024–2026; 16 positions across equities/ETFs/bonds/money-market/gold/crypto/REIT/private equity; transactions, dividends, fees, financing, contributions/withdrawals), `synthetic_portfolio.json`; generator `scripts/generate_risk_fixtures.py`.
- Corrected reports: `docs/audit/m7_1_risk_report_existing_synthetic.{json,md,xlsx}` (hypothetical current-holdings basis; NAV €241,086.91) and `docs/audit/m7_1_risk_report_diversified.{json,md,xlsx}` with `docs/audit/m7_1_visuals_existing/` and `m7_1_visuals_diversified/`.
- Preliminary correction artifact: `docs/audit/m7_1_preliminary_corrections.json`.

## Validation and limitations

Tests cover OLS beta, volatility, VaR/CVaR, drawdown, constant-price cash, correlation extremes, insufficient history, missing prices, multi-currency, ADR/cross-listing, ETF look-through, overlapping shocks, locked holdings, incomplete coverage, corporate actions/distributions, disclosed sensitivity parsing and scenario semantics. Quality at the time: 317 tests, Ruff/Pylint clean.

Synthetic histories are deterministic fixtures, not observed market data; real coverage depends on imported provider data and statement snapshots. Synthetic prices/FX are not evidence of real performance. Factor exposures include qualitative/assumption sensitivities; scenario probabilities are unweighted; no live market feed is used for inventory prices.
