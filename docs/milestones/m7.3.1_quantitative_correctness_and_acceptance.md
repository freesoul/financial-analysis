# Milestone 7.3.1 — Quantitative Correctness, Integration and Real-Portfolio Acceptance Audit

Status: **implemented** (see `docs/audit/m7_3_1_implementation_audit.md` for the final verdict and
root-cause record). This document is the authoritative assignment and acceptance-criteria record for
7.3.1, persisted from the task brief. It reviews and corrects Milestone 7.3 (commit `0955ebb`).

## Objective

Establish that the optimizer, expected-return model, security assessments, portfolio accounting,
counterfactual comparisons and final recommendations are economically and mathematically correct.
Passing tests alone do not constitute acceptance.

## Ground rules

- Preserve and improve the existing implementation; do not rewrite for its own sake.
- Independently verify every finding below; a proposed diagnosis may be wrong.
- Investigate defects beyond those listed.
- Do not tune thresholds to obtain more attractive recommendations; do not force any allocation or
  number of trades. A correct "do nothing" is a successful outcome.
- No Milestone 8 work; no trading/order placement/broker mutation; no new subscriptions.
- Additional live OpenAI budget: **€2 maximum** (recorded exactly in the audit).
- Privacy: no absolute balances, quantities, account identifiers or private reports in tracked files.
- Coordinate with concurrent 7.2G / hardcoded-data-refactor work; use an isolated worktree.
- Commit coherent work packages separately; do not push unless explicitly requested.
- Stop after 7.3.1.

## Findings to verify and correct

1. **Expected-return convergence double-count** (`expected_returns.py`): `_per_share_fcf()` /
   `scenario_return()`. Reproduce the price 100 / value 120 case. Separate economic return
   components (price, intrinsic now/future, growth, reinvestment, profitability, shares, dividends,
   buybacks, multiple changes, convergence, FX, transaction costs, tax). FCFF ≠ FCFE. Support
   archetypes (banks, REITs). Refuse/downgrade where indefensible. Symmetric convergence. Mandatory
   hand-solvable numerical tests (list in brief).
2. **Current portfolio must have zero turnover**: reproduce 24.17%; fix budget/weights; excluded
   assets preserve exact weight; accounting vs investable vs statutory NAV distinction; mandatory
   mixed-portfolio fixture and property tests.
3. **Reconcile contradictory artifacts** (`m7_3_implementation_audit.md` vs
   `m7_3_acceptance_summary.json`): single immutable run with run id, input/portfolio/market/research
   /policy/model fingerprints, timestamps, commit; regenerate all outputs; never hand-copy results.
4. **Eligibility must constrain optimization directly** (admissible weight ranges pre-solve), incl.
   `permitted_with_conditions`; post-trade reconstruction and revalidation; refuse infeasible.
5. **Research coverage regression**: reconcile 90.4% vs 7.5%; per-capability reporting by issuer
   count/NAV/eligible NAV; distinguish company-specific vs baseline expected returns; instrument-level
   private reconciliation.
6. **Counterfactual return propagation**: reproduce optimizer 4.61% vs alternatives 0%; issuer-keyed
   vs asset-keyed lookups; missing ≠ 0%; each alternative from its own implementable plan with costs
   and taxes in the actual wealth comparison.
7. **Covariance integrity**: explain 13/40 vs prior pairwise fix; one shared covariance model;
   FX-safe; PSD; pairwise counts; conservative proxies not zero correlation; replace zero-correlation
   counterfactual volatility; mandatory tests.
8. **Optimizer math correctness**: separate numerical convergence vs feasibility vs eligibility;
   analytic reference tests; do not silently relax hard constraints.
9. **Strategic allocation integration**: confirm consumption of 7.2 outputs or documented alternative
   mode; distinguish the three modes; preserve investor preferences (no leverage, per-broker cash,
   ~35% drawdown tolerance, avoid realized losses, geographic diversification, liquidity).
10. **Funding/tax-lot/multi-broker**: account/broker/currency/settlement-level conservation; withdrawal
    underfunding; whole vs fractional; no accidental shorting/duplicates; acquisition-date semantics;
    Luxembourg tax review; tax uncertainty in net-benefit.
11. **Decision consistency / recommendation hierarchy**: coherent story across all outputs; distinguish
    attractive-but-insufficient/funding/restricted/concentration vs theoretical/implementable/no-improvement
    ; no-trade consistency.
12. **Independent numerical reconstruction** script under `docs/audit/` (not importing production
    financial functions for verified quantities); regression tests per correction.
13. **Real-portfolio acceptance experiments** (18 scenarios), sanitized report (percentages,
    normalized wealth per €100,000, counts).

## Acceptance criteria

Accepted only when all of: convergence model passes independent numerical tests; FCFF not misused;
current turnover exactly zero; cash/excluded not double-counted; permissions constrain optimization;
coverage reconciled; missing returns never zero; counterfactual and optimizer returns reconcile;
consistent covariance; numerical convergence independent of feasibility; strategic integration
demonstrated; account/currency cash conservation; honest tax uncertainty; post-trade revalidation;
artifacts agree; independent reconstruction passes; experiments done; limitations documented.

If research is insufficient for valuation-driven optimization, preserve the restriction; do not
fabricate eligibility — demonstrate with separately labelled controlled fixtures.

## Deliverables

Root-cause analysis per defect + additional findings; before/after numbers; corrected code;
regression tests; independent reconstruction; sanitized acceptance report; private decision report;
updated README/PROGRESS/milestone docs; reproduction commands; AI expenditure; remaining limitations;
explicit Milestone 8 readiness verdict.
