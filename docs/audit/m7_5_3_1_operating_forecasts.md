# Milestone 7.5.3.1 WP4/WP5 — Independent operating forecasts and guidance reconciliation

Mode: **RECOMPUTE** on frozen evidence + cached public documents; 0 AI / €0. Machine-readable: `m7_5_3_1_operating_forecasts.json`.

The independent path accepts only point-in-time historical operating observations and reported financial history; it has no management-guidance, analyst, market-implied or guidance-influenced assumption inputs and is frozen before guidance reconciliation.

| Company | Available | Basis / mechanism | Base year | Base revenue | Forecast years | Growth history (3) | Operating margin y1 | Explained share | Residual | Observations | Confidence | Reconciliation outcomes |
|---|---|---|---:|---:|---|---:|---:|---:|---:|---:|---|---|
| NFLX | True | memberships_x_derived_arpu | 2026 | 49,734.6 | [2027, 2028, 2029, 2030, 2031, 2032] | 15.0%, 11.0%, 8.7% | 28.1% | 1.0 | 0.0 | 9 | high | incompatible_basis, insufficient_evidence |
| ADBE | True | component_revenue_trend | 2026 | 26,642.0 | [2027, 2028, 2029, 2030, 2031, 2032] | 11.3%, 8.9%, 7.5% | 35.1% | 1.0 | 0.0 | 16 | high | incompatible_basis, independent_forecast_more_credible |
| ASML | True | units_x_realized_price | 2026 | 39,473.5 | [2027, 2028, 2029, 2030, 2031, 2032, 2033] | 22.2%, 14.9%, 10.9% | 33.3% | 1.0 | 0.0 | 12 | medium | incompatible_basis, insufficient_evidence |
| DAL | True | capacity_load_yield | 2026 | 71,800.0 | [2027, 2028, 2029, 2030, 2031] | 2.1%, 1.8%, 1.6% | 9.3% | 0.8209 | 0.1791 | 2 | low | incompatible_basis, insufficient_evidence |
| MSFT | True | component_revenue_trend | 2026 | 346,445.0 | [2027, 2028, 2029, 2030, 2031] | 19.9%, 13.6%, 10.0% | 44.4% | 1.0 | 0.0 | 8 | medium | insufficient_evidence |

Basis distinction: NFLX memberships x derived ARPU; ADBE/MSFT product-line component revenue trends with explicit residual; ASML new-system units x realized price; DAL capacity x load factor x yield with explicit 18% non-passenger residual; TSM refused. Guidance never automatically replaces the independent forecast; material disagreement is retained with wider scenario uncertainty, and incompatible/stale/current-year guidance is marked `incompatible_basis`.

## Historical point-in-time diagnostic

| Company | Cutoff | Base year | Base revenue | Realized next year | Flat error | Trend error | Independent error | Guidance@cutoff error |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| ADBE | 2024-12-31 | 2024 | 21,505 | 23,769 | -9.53% | n/a | +0.57% | -1.45% |
| ASML | 2024-12-31 | 2024 | 28,263 | 32,667 | -13.48% | -0.08% | n/a | -0.51% |
| NFLX | 2024-12-31 | 2024 | 39,001 | 45,183 | -13.68% | -5.40% | -0.81% | n/a |

Small-sample diagnostic only; not a claim of predictive accuracy; comprehensive calibration/backtesting deferred to Milestone 9. Historical vintages are restricted by point-in-time publication cutoff.

Limitations: many issuers lack multi-period comparable KPI histories; segment coverage is weak; ASML lacks enough comparable vintage observations at 2024-12-31 (refused there but available at current cutoff); DAL is low-confidence two-annual-period identity; NFLX memberships disclosure stops at 2024-12-31 and is preserved/marked stale.
