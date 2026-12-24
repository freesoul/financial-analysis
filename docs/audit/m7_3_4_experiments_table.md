# Milestone 7.3.4 — Final corrections acceptance (sanitized)

Mode: offline cached research. Sanitized: percentages, wealth per €100,000 NAV, counts. No balances.
Snapshot as-of: 2026-12-24

Invariant failures: []

| # | rec | feasibility status | effective ret(covered)% | net wealth/€100k | trades | eligible |
|---|---|---|---|---|---|---|
| 1_current_vs_itself | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 2_no_trading | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 3_purchases_blocked | do_nothing | infeasible | 4.226 | 116157.63 | 0 | True |
| 4_sales_blocked | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 5_contributions_only | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 6_high_confidence_only | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 7_lower_turnover | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 8_standard_policy | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 9_impossible_mandate | do_nothing | infeasible | 4.226 | 116157.63 | 0 | True |
| 10_high_costs | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 11_reduced_confidence | do_nothing | infeasible | 4.226 | 116157.63 | 0 | True |
| 12_alt_covariance | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 13_higher_correlation_stress | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 14_alt_convergence | do_nothing | feasible_do_nothing | 3.315 | 112508.98 | 0 | True |
| 15_exclude_unreliable_valuation | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 16_strategic_integration | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 17_missing_or_stale_research | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 18_pending_and_withdrawal | do_nothing | feasible_do_nothing | 4.226 | 116157.63 | 0 | True |
| 19_controlled_actionable_low_cost | apply | recommended | 16.429 | 172281.05 | 1 | True |
| 20_controlled_actionable_high_cost | do_nothing | feasible_do_nothing | 10.0 | 161051.0 | 0 | True |
| 21_controlled_multiaccount_partial | apply | recommended | 45.0 | 235991.62 | 2 | True |
| 22_controlled_unknown_tax | do_nothing | feasible_do_nothing | 22.5 | 143562.93 | 0 | True |
| 23_controlled_conflicting_cost | do_nothing | feasible_do_nothing | 22.5 | 143562.93 | 0 | True |
