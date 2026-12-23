# Milestone 7.1.1 — Portfolio Numerical Correctness, Historical Validation and Allocation Readiness

**Date:** 2026-12-22. Completed corrections and validation only; no Milestone 7.2, optimization, allocation recommendation or trade execution.

## Corrected numerics

- **XIRR/performance:** investor signs fixed (contributions negative, withdrawals positive, opening NAV negative, closing NAV positive), with unique/no-root/multiple-root diagnostics. Diversified demonstration XIRR corrected **8.5706% → 5.64517%**. Period-restricted flows/income/fees/gains, internal-transfer exclusion, exact pre-flow valuation TWR (or Modified Dietz with documented limitation), hypothetical return indexing and benchmark/risk-free alignment fixed.
- **Currency attribution:** separate local-price/FX/base return series, historical start-of-period weights, foreign-currency cash FX risk retained, base cash as nominal-zero-vol instrument, explicit currency translation + asset/FX interaction + income/fees/residual reconciliation. Demonstrated local return **34.48% → 22.95%**, FX contribution **−13.94% → −2.59%**.
- **Risk coverage:** missing money-market/short-duration history no longer zero-vol; exclusions reported before renormalization with configurable minimum-coverage gates; constant-correlation shrinkage bounded to PSD with Jacobi eigenvalue validation; drawdown peak/trough/recovery corrected; CVaR tail-sample reliability diagnostics added (95% CVaR unreliable at 2/33 monthly and 7/130 observations).
- **Stress:** factor-loss accumulation no longer a no-op; attribution reconciled by position/asset class/factor/currency/account/methodology/unresolved; sensitivity precedence verified company-specific > metadata > weaker assumption; explicit units, A/B/C separation, fundamental market-transmission assumption, duplicate-shock dedup, hedges/pass-through/lag/contract locks, no hardcoded clipping. Same Brent shock: XOM verified disclosed +4.15% intrinsic (market gain €122.17), DAL assumption −2.82% (market loss €66.44), net factor attribution −€55.73.
- **Real historical validation:** real public daily market data (`fixtures/real/portfolio/real_market_data.json`, Yahoo adjusted closes 2007–2026; 12 assets incl. XOM/DAL/TSM, European equities, bond/short-duration ETFs, GLD, BTC, EUR/USD cash) and reconstructed reference portfolio (`real_reference_portfolio.json`, 2016–2026, initial EUR 100k) clearly labeled reconstructed, not actual investor history. COVID 2020 immediate loss **−27.93%**; 2022 inflation/rate shock **−31.94%**; unavailable windows reported explicitly.
- **Independent reconstruction:** `docs/audit/m7_1_1_independent_reconstruction.py` reproduces NAV/TWR/XIRR/FX attribution/vol/drawdown/VaR/CVaR/covariance/risk contributions/stress without production calculation imports; **35/35 synthetic and 31/31 real comparisons passed** (`m7_1_1_independent_comparison_*.json`).

## Allocation readiness

Machine-readable statuses cover historical performance, portfolio risk, covariance-based allocation, fundamental scenario analysis, strategic asset allocation and valuation-driven optimization. Real reconstructed reference: strategic/covariance/risk/performance `eligible_with_conditions`; fundamental and valuation-driven optimization `ineligible` (validated analysis NAV share 29.1% < 80%, unresolved factor exposure, reconstructed not actual history). Synthetic demonstrations are ineligible for allocation. Gates were not weakened.

## Deliverables and validation

- Corrected synthetic reports: `docs/audit/m7_1_risk_report_diversified.*`, `m7_1_risk_report_existing_synthetic.*`, SVG visuals.
- Real report: `docs/audit/m7_1_1_risk_report_real_market.{json,md,xlsx}` and `docs/audit/m7_1_1_visuals_real/`.
- Supporting fixtures/scripts: `fixtures/real/portfolio/*`, `scripts/fetch_real_portfolio_data.py`, `build_real_reference_portfolio.py`.
- Comparison/readiness data: `docs/audit/m7_1_1_before_after_corrections.json`, independent comparison JSONs, report `docs/10_portfolio_correctness_and_allocation_readiness.md`.
- At the time: 329 tests passed, Ruff check/format clean, Pylint 10.00/10; live AI spend €0.

## Readiness verdict

Not yet fully ready for allocation optimization. Numerically corrected and independently validated for supervised portfolio risk and strategic asset-class analysis using reconstructed real-market data, with explicit conditions (reconstructed history, short CVaR tails, qualitative/assumption factors, correlation/liquidity breakdown and proxy/inception limits). Production allocation and valuation-driven optimization remain blocked until actual investor-statement validation, broader validated company/factor coverage and resolution of material unresolved exposures.
