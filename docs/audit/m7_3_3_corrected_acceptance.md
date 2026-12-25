# Milestone 7.3.3 — Final targeted correctness corrections (sanitized)

Third correctness pass on `feat/milestone-7.3.1` (pushed only; not merged). Read-only; live AI spend €0.
Sanitized: percentages, wealth per €100,000 NAV, counts — never balances/quantities/tax lots.

## Corrections

1. **Gross-wealth fallback bypassing unknown taxes (CRITICAL).** `compare_alternatives` substituted
   `gross_wealth_multiplier` for missing `net_wealth_multiplier`, removing both transaction costs and
   unknown taxes from selection. Fixed: wealth is now explicit layers — `gross_wealth_multiplier`,
   `wealth_after_costs` (costs always applied), `wealth_after_known_taxes`, and, when tax is unknown,
   `conditional_net_wealth_low/high` bounds with `unknown_tax_exposure_base`. Gross is NEVER used as
   net. When unknown tax is material (≥ 0.2% NAV) the candidate is `recommendation_eligible=False`
   and is not eligible for an unconditional recommendation (manual review). Regression tests prove a
   gross improvement unattractive after costs and unknown tax blocking an unconditional recommendation.

2. **Manufactured shareholder distributions (CRITICAL).** The Gordon `max(0, WACC − growth)` fallback
   is not defensible for a leveraged business and forced a fair-value firm to earn WACC. Fixed:
   evidence-first — reported `dividend_yield` only; buybacks are captured by the share-count factor on
   price and NOT added again (no double count); no implied payout is manufactured unless explicitly
   opted in (`allow_implied_payout`) using **cost of equity** (not WACC), labelled conditional. When
   no dividend is reported, total return is withheld (price-return only, flagged conditional). Timing
   is exact and additive: (P_h + cumulative dividends)/P_0 − 1 (100→105, +3 dividend = 8.00%, not
   8.15%). Buyback-at-fair-value creates no free wealth. Stale `distributions_available`/note reconciled.

3. **Missing expected-return coverage (CRITICAL).** `_portfolio_moments` exposed only `missing_weight`.
   Now exposes `expected_annual_return_on_covered`, `covered_weight`, `unresolved_weight`,
   `total_expected_return_available`; a full-portfolio expected return is None when material exposure
   is missing (never a 0% imputation). Downstream selection uses the covered figure with the
   unresolved fraction disclosed.

4. **Recommendation selection (CRITICAL).** `_recommend` now evaluates ALL feasible alternatives
   together (incl. cash_only) on net wealth vs an explicit, configurable policy (`DEFAULT_POLICY`):
   improvement margin tied to uncertainty, downside deterioration limit, concentration limit, turnover
   tie-break, unknown-tax materiality. Fixed 2%/0.5% thresholds replaced. Distinguishes
   `status="infeasible"` from a feasible `do_nothing` (`status="feasible_do_nothing"`). Never forces a
   trade. Controlled tests: cash-only superior, lower-turnover, high-confidence, high-return-rejected-
   for-risk, unknown-tax changes eligibility, no-feasible-solution.

5. **Controlled acceptance expansion.** Kept the 18 real-portfolio experiments; added labelled
   controlled portfolios 19–23: actionable low/high cost, multi-account partial funding, unknown-tax,
   conflicting high cost. All 23 pass executable invariants (exit 0). Independent reconstruction
   13/13.

## Before / after (highlights)

| Aspect | Before | After |
|---|---|---|
| missing net wealth | gross substituted as net (costs/taxes dropped) | explicit layers + conditional bounds; gross never net |
| fair-value zero-growth firm | forced to WACC via Gordon WACC fallback | price-return only (conditional) unless dividends reported |
| dividend timing (100→105,+3) | 8.15% (compounded) | 8.00% (additive) |
| missing expected return | reported weight but imputed 0 in return | resolved/covered exposed; total None when material |
| selection thresholds | fixed 2% / 0.5% | configurable policy tied to uncertainty/risk |
| cash_only | only a fallback | evaluated in the same pool as all alternatives |
| unknown tax | could still recommend | ineligible→manual review; low bound used for ranking |

Real book still `do_nothing` (feasible) — correct: optimiser target equals current under permission
bounds; controlled experiments demonstrate every alternative type and cost/tax sensitivity.

Invariant failures: none. Table: `docs/audit/m7_3_3_experiments_table.md`.

## Remaining limitations

- Real-book distinctness limited by research coverage (baseline inputs) — a data limitation.
- Tax remains conditional; implied payout is opt-in and conditional.
- Final integrated acceptance still pending 7.2G; Milestone 8 not started.
