# Milestone 7.3.3 — Corrected acceptance experiments (sanitized)

Mode: offline cached research. Sanitized: percentages, wealth per €100,000 NAV, counts. No balances.
Snapshot as-of: 2026-12-24

Invariant failures: []

| # | rec | ret(covered)% | net wealth/€100k | vol % | trades | cost % NAV | eligible |
|---|---|---|---|---|---|---|---|
| 1_current_vs_itself | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 2_no_trading | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 3_purchases_blocked | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 4_sales_blocked | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 5_contributions_only | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 6_high_confidence_only | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 7_lower_turnover | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 8_standard_policy | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 9_impossible_mandate | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 10_high_costs | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 11_reduced_confidence | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 12_alt_covariance | do_nothing | 4.226 | 116157.63 | 2.168 | 0 | 0.0 | True |
| 13_higher_correlation_stress | do_nothing | 4.226 | 116157.63 | 4.729 | 0 | 0.0 | True |
| 14_alt_convergence | do_nothing | 3.315 | 112508.98 | 2.261 | 0 | 0.0 | True |
| 15_exclude_unreliable_valuation | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 16_strategic_integration | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 17_missing_or_stale_research | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 18_pending_and_withdrawal | do_nothing | 4.226 | 116157.63 | 2.261 | 0 | 0.0 | True |
| 19_controlled_actionable_low_cost | apply | 16.429 | 172281.05 | 9.426 | 1 | 0.0315 | True |
| 20_controlled_actionable_high_cost | do_nothing | 10.0 | 161051.0 | 11.759 | 0 | 0.0 | True |
| 21_controlled_multiaccount_partial | apply | 45.0 | 235991.62 | 11.393 | 2 | 0.0625 | True |
| 22_controlled_unknown_tax | do_nothing | 22.5 | 143562.93 | 4.74 | 0 | 0.0 | True |
| 23_controlled_conflicting_cost | do_nothing | 22.5 | 143562.93 | 4.74 | 0 | 0.0 | True |
