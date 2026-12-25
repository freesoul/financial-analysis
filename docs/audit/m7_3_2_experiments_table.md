# Milestone 7.3.2 — Corrected acceptance experiments (sanitized)

Mode: offline cached research. Sanitized: percentages, wealth per €100,000 NAV, counts. No balances.
Snapshot as-of: 2026-12-24

Invariant failures: []

| # | rec | exp ret % | net wealth/€100k | vol % | trades | cost % NAV |
|---|---|---|---|---|---|---|
| 1_current_vs_itself | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 2_no_trading | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 3_purchases_blocked | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 4_sales_blocked | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 5_contributions_only | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 6_high_confidence_only | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 7_lower_turnover | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 8_standard_policy | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 9_impossible_mandate | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 10_high_costs | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 11_reduced_confidence | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 12_alt_covariance | do_nothing | 3.488 | 118699.46 | 2.185 | 0 | 0.0 |
| 13_higher_correlation_stress | do_nothing | 3.488 | 118699.46 | 4.729 | 0 | 0.0 |
| 14_alt_convergence | do_nothing | 2.769 | 114635.9 | 2.261 | 0 | 0.0 |
| 15_exclude_unreliable_valuation | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 16_strategic_integration | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 17_missing_or_stale_research | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 18_pending_and_withdrawal | do_nothing | 3.488 | 118699.46 | 2.261 | 0 | 0.0 |
| 19_controlled_actionable_low_cost | apply | 11.5 | 172281.05 | 9.426 | 1 | 0.0315 |
| 20_controlled_actionable_high_cost | do_nothing | 10.0 | 161051.0 | 11.759 | 0 | 0.0 |
