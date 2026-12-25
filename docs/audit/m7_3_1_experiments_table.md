# Milestone 7.3.1 — Preliminary real-portfolio acceptance (sanitized)

Mode: offline cached research. Sanitized: percentages, wealth per €100,000 NAV and counts only —
no balances, quantities, account identifiers or tax lots. Read-only (no orders, no broker mutation).
Snapshot as-of: 2026-12-24

| # | Experiment | Recommendation | Exp. return % | 5y wealth/€100k | Downside/€100k | Vol % | Cost % NAV | Trades | Unfunded | Cash ok |
|---|---|---|---|---|---|---|---|---|---|---|
| 1_current_vs_itself | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | 0.0501 | 14 | 0 | True |
| 2_no_trading | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | None | 0 | 0 | True |
| 3_purchases_blocked | `do_nothing` | 3.269 | 117449.44 | 77555.45 | 2.261 | 0.0 | 0 | 0 | None |
| 4_sales_blocked | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | None | 0 | 0 | True |
| 5_contributions_only | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | None | 0 | 0 | True |
| 6_high_confidence_only | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | None | 0 | 0 | True |
| 7_lower_turnover | `do_nothing` | 3.269 | 117449.44 | 77555.45 | 2.261 | 0.0 | 0 | 0 | None |
| 8_standard_policy | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | 0.0501 | 14 | 0 | True |
| 9_impossible_mandate | `do_nothing` | 3.269 | 117449.44 | 77555.45 | 2.261 | 0.0 | 0 | 0 | None |
| 10_high_costs | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | 0.5224 | 14 | 0 | True |
| 11_reduced_confidence | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | 0.0501 | 14 | 0 | True |
| 12_alt_covariance | `apply` | 3.479 | 118646.08 | 75750.16 | 1.388 | 0.0501 | 14 | 0 | True |
| 13_higher_correlation_stress | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | 0.0501 | 14 | 0 | True |
| 14_alt_convergence | `apply` | 3.23 | 117226.54 | 75213.97 | 2.864 | 0.0501 | 14 | 0 | True |
| 15_exclude_unreliable_valuation | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | None | 0 | 0 | True |
| 16_strategic_integration | `apply` | 3.384 | 118106.87 | 76337.97 | 2.786 | 0.0507 | 14 | 0 | True |
| 17_missing_or_stale_research | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | 0.0501 | 14 | 0 | True |
| 18_pending_and_withdrawal | `apply` | 3.479 | 118646.08 | 75750.16 | 2.864 | 0.0501 | 14 | 0 | True |
