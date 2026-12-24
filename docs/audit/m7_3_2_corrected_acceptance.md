# Milestone 7.3.2 — Corrected acceptance (sanitized)

Follow-up correctness pass on branch `feat/milestone-7.3.1` (pushes only; not merged). Read-only; live
AI spend €0. Sanitized: percentages, wealth per €100,000 NAV, counts — never balances/quantities/tax lots.

## Root causes corrected

1. **Counterfactuals used theoretical weights, not implementable post-trade portfolios (CRITICAL).**
   `compare_alternatives` evaluated target weights before generating the selected plan, and terminal
   wealth ignored transaction costs. All alternatives reported 3.479% / €118,646.08 regardless of
   0 vs 14 trades. Fixed: every alternative now builds its own plan (target → permission-bounded →
   trades → rounded quantities → broker/account/currency funding → costs → tax-lot → **post-trade
   reconstruction** → constraint revalidation → risk/return → **net wealth**). Identical plans give
   identical outcomes; unchanged portfolio = 0 trades/0 turnover/0 cost.
2. **Costs and taxes did not affect net wealth (CRITICAL).** Terminal wealth was `(1+r)^5`; cost was
   shown but never subtracted. Now net wealth = (1 − cost/tax fraction) × gross, with gross and net
   both reported; tax is estimated before selection and conditional tax makes net wealth conditional
   (not assumed zero). Lower-turnover builds and costs its own plan (no blind halving).
3. **DCF roll-forward was an NOI-ratio approximation (CRITICAL).** EV(t)/EV(0)=NOI(t)/NOI(0) overstates
   growth (terminal value doesn't compound at NOI growth). Reproduced: 28% implied vs 13% true 5y
   growth. Now EV(t) is rebuilt from the actual remaining FCFFs + terminal value (reproduces reported
   EV exactly). A fairly-priced zero-growth, cash-generating firm returns ~its cost of capital
   (price return 0, distribution yield ~8%), not 0 — verified cases A–G.
4. **Selection only considered apply/lower_turnover/do_nothing (CRITICAL).** `_recommend` now evaluates
   ALL feasible candidates on net wealth vs a cost/uncertainty buffer and explains each.
5. **Silent zero expected returns (CRITICAL).** `_portfolio_moments` set missing `rate=0.0`; now each
   asset is classified company_specific/baseline/cash/missing with `missing_weight` reported.
6. **Covariance stress did not reach risk (CRITICAL).** The stress experiment was a no-op; standard and
   stressed volatility were identical. Added `stress_covariance` (raise positive correlations to a
   floor, preserve vols, PSD-enforce, fingerprint) wired via `--stress-correlation`; real book vol
   2.26% → 4.73% at floor 0.85.
7. **Acceptance experiments were not executable assertions (CRITICAL).** The harness now fails on the
   spec's invariants (unchanged→no trades, prohibited→no actionable, identical→identical, higher
   cost→lower net, recommended actionable must have net, etc.).

## Before / after (real book unless labelled controlled)

| Aspect | Before | After |
|---|---|---|
| current_vs_itself | apply, 14 trades, cost ignored | do_nothing, 0 trades, 0 cost |
| no_trading | apply, 0 trades | do_nothing, 0 trades |
| terminal wealth vs cost | identical (cost omitted) | net reduces with cost (controlled: net drops when cost 0.03%→5.7%) |
| alternatives | identical 3.479% | distinct where actionable; do-nothing correct for real book |
| higher-correlation stress vol | 2.864% (no-op) | 4.73% (floor 0.85, 774 pairs) |
| zero-growth fair-value firm | 0% total return | ≈ cost of capital (8%) |
| recommended actionable with no net | possible | impossible (invariant + test) |

Real book: do_nothing everywhere with 0 trades — the optimiser target equals current under permission
bounds (mostly baseline inputs), so no alternative can beat do-nothing by the cost/uncertainty buffer.
This is the correct outcome (identical plans → identical outcomes), not masked coverage: the
controlled experiments (19 low cost → apply net €172,281/100k; 20 high cost → do_nothing) demonstrate
the machinery and cost sensitivity on synthetic but realistic data.

Invariant failures: none (harness exit 0). Table: `docs/audit/m7_3_2_experiments_table.md`.
Summary: `docs/audit/m7_3_1_acceptance_summary.json` (milestone 7.3.2).

## Remaining limitations

- Real-book distinctness is limited by research coverage (baseline inputs) — a data limitation, not a
  counterfactual defect; the machinery is demonstrated on controlled fixtures.
- Tax remains conditional; snapshot acquisition dates are treated as unknown.
- Final integrated acceptance still pending 7.2G; Milestone 8 not started.
