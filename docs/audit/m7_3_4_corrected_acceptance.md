# Milestone 7.3.4 — Final targeted corrections (sanitized)

Final narrow correctness pass on `feat/milestone-7.3.1` (pushed only; branch FROZEN for 7.2G
integration; not merged). Read-only; live AI spend €0. Sanitized — no balances/quantities/tax lots.

## Corrections

1. **Inverted tax-uncertainty bounds (#1, CRITICAL).** `_wealth_layers` had `conditional_low =
   after_known_taxes` and `conditional_high` deducting the extra tax — i.e. low > high. Corrected:
   - **LOW** (conservative) deducts the MAXIMUM defensible additional tax;
   - **HIGH** (optimistic) deducts the MINIMUM additional tax (zero);
   - known transaction costs and known taxes deducted in **both**.
   Invariants hold: `conditional_net_wealth_low <= conditional_net_wealth_high`; increasing potential
   tax cannot raise conservative wealth; zero unknown tax → identical endpoints; material unknown tax
   stays ineligible (`recommendation_eligible=False`); selection uses the LOW bound for ineligible
   candidates (never the optimistic one). Hand-solvable regression tests added.

2. **Downside: economic risk vs tax uncertainty (#2, CRITICAL).** `_recommend` compared
   `conditional_net_wealth_low` (a tax-uncertainty bound) as if it were downside. Now separated:
   - `gross`, `wealth_after_costs`, `wealth_after_known_taxes` (central expected wealth);
   - `downside_wealth_after_known_taxes` (economic downside from the downside-return scenario, costs/
     known taxes applied consistently);
   - `conditional_net_wealth_low/high` (tax uncertainty bounds).
   The `max_downside_deterioration` policy now compares **economic downside** vs the unchanged
   portfolio. Regression test: a candidate with higher expected wealth but materially worse economic
   downside (no tax uncertainty) is rejected; a control with good downside is selected.

3. **Expected-return basis propagation (#3, CRITICAL).** `bounded_expected_return`, `_expected_map`
   and reporting now carry `return_basis`, `total_return_conditional`, `distribution_available`, so
   price-only estimates are never presented as complete shareholder total return. Bases distinguished:
   reported distribution / conditional implied payout / price-only (distributions unavailable) /
   generic market baseline. Share-count reduction is funded: `_cumulative_buyback` now deducts the
   repurchase cash at the buyback price/value ratio (default fair value = value-neutral; below value
   accretive; above value dilutive) — a fair-value repurchase no longer creates free shareholder wealth.
   Dividend timing is additive: (P_h + cumulative dividends)/P_0 − 1 (100→105 + 3 = 8.00%). REIT/bank
   coverage uses the same equity-based DCF path; distributions are evidence-first (never manufactured).

4. **Acceptance status (#4).** Experiment 9 (impossible mandate) now reports `status="infeasible"`
   (do-nothing itself violates hard constraints) rather than `feasible_do_nothing`. The sanitized
   table exposes `feasibility_status` separately from the selected action. The executable harness now
   verifies #1 (bound ordering on the unknown-tax experiment), #3 (price-only never recommended
   unconditionally), and #4 (impossible mandate infeasible) in addition to the earlier invariants.

## Verification

- Full suite 102 modules OK; ruff clean; unfiltered pylint 10.00 on the changed modules.
- Independent reconstruction 17/17 (added tax-bound-ordering and downside-separation checks).
- Acceptance harness: 23 experiments, **0 invariant failures** (exit 0); exp9 `infeasible`, exp8
  `feasible_do_nothing`.
- Table: `docs/audit/m7_3_4_experiments_table.md`.

## Freeze

Branch `feat/milestone-7.3.1` is frozen pending integrated acceptance after 7.2G merges. Milestone 8
not started; not merged into main; no new features.
