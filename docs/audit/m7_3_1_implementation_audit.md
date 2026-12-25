# Milestone 7.3.1 — Quantitative Correctness, Integration and Acceptance Audit

Status: **preliminary implementation complete on an isolated branch** (`feat/milestone-7.3.1`,
worktree-based), pending final integrated acceptance after 7.2G merges. Reviews/corrects Milestone
7.3 (commit `0955ebb`). Assignment and acceptance criteria: `docs/02_development_plan/milestone_7.3.1.md`.

Read-only throughout: no orders, no broker mutation, no subscriptions. Live OpenAI spend: **€0**
(all acceptance runs offline). Not merged, not pushed except this feature branch.

## Work packages (independently reviewable commits)

| WP | Commit | Critical | Summary |
|---|---|---|---|
| WP1 | `992cf56` | #1 | Expected returns rebuilt as a **DCF roll-forward** (NOI anchor, exact `value_fcff`-equivalent intrinsic growth, symmetric price-to-value convergence, no double count). |
| WP2 | `5e00e60` | #2 | Current portfolio **turnover exactly 0** (was 24.17%); true NAV weights; `nav_decomposition` reconciles to 1.0; excluded/cash preserved. |
| WP3 | `33e904e` | #6,#7 | Security covariance via the **shared 7.1.3 pairwise engine** (120 obs, PSD, FX-aware, corporate-action integrity filter); counterfactual vol `wᵀΣw`; expected-return map covers every asset (no silent 0%). |
| WP4 | `8cd6643` | #8 | Solver **convergence ≠ feasibility ≠ eligibility**; real diagnostics; analytic KKT/min-variance reference tests. |
| WP5 | `3209886` | #4 | Security **permissions constrain the solve** via admissible weight bounds (blocked cannot add; restricted/locked fixed). |
| WP6 | `f8f7ef6` | #5,#A,#B | Coverage reconciliation + per-capability accounting; robust acquisition preserving successes; **identifier-mapping fix**; DCF cross-capital-structure validation. |
| WP9 | `bc5597a` | #9 | **Strategic-allocation modes** with an explicit equity sleeve; preferences vs hard constraints. |
| WP10 | `1242a48` | #10 | **Account-level cash conservation**; withdrawal underfunding not clipped; tax-lot provenance (snapshot ≠ acquisition). |
| WP11 | `ab8c97f` | #11 | Proposed **transactions match the counterfactual-selected** alternative (do-nothing → no trades). |
| WP12 | `286ab5f` | #12 | **Independent numerical reconstruction** (12/12 checks) enforced as a regression test. |
| WP13 | this commit | #13,#3 | Preliminary acceptance experiments (18) + sanitized artifacts. |

## Root-cause analysis of the identified defects

1. **Convergence double count (#1).** `end_price = future_intrinsic + convergence*(intrinsic-price)`
   added the whole gap on top of already-grown intrinsic value, and FCFF/price was misused as a
   growth yield. Reproduced the 20/30/40% (spec 100/110/120). Fixed by an exact DCF roll-forward:
   enterprise value grows by NOI (`value_fcff`-equivalent), equity = EV − constant net claim,
   convergence closes a fraction of the price-to-value ratio symmetrically. All five hand cases
   exact; validated across debt, net cash, buybacks/dilution.
2. **24.17% self-turnover (#2).** `current_investable_weights` was renormalised to sum 1.0 while
   the comparison used full-NAV weights (incl. 69 holdings), charging non-tradable holdings as
   trades. Fixed to true NAV weights and optimizable-only turnover; `nav_decomposition` reconciles.
3. **Contradictory artifacts (#3).** Old Markdown vs JSON were hand-generated at different times
   with different runs/flags. Now a single experiment script produces one fingerprintable summary
   from one snapshot; no numbers are hand-copied.
4. **Post-hoc eligibility rejection (#4).** Permissions were applied after solving. Now translated
   into weight bounds inside the solve.
5. **Coverage regression 90.4%→7.5% (#5).** Two independent acquisition passes with different
   success, plus issuer_id loss; capability coverage is now reported independently by issuer count
   and NAV and clearly separates company-specific from baseline research.
6. **Alternatives all at 0% / identical (#6, finding B).** Root cause was **identifier loss**
   (`issuer_id=None` on computed positions) plus excessive baseline substitution, not the
   convergence model. After issuer mapping + investability aggregation + `company_specific`, the
   optimiser inputs show genuine dispersion and the alternatives differ.
7. **13/40 covariance observations (#7).** A common-window estimator replaced the prior pairwise
   fix. Now delegated to the shared pairwise engine (120 obs) with a corporate-action integrity
   filter; counterfactual volatility is covariance-aware.
8. **Solver "convergence" (#8).** Was constraint feasibility. Now separate solver diagnostics.
9. **Strategic integration (#9).** None previously; now three explicit modes with an equity sleeve.
10. **Withdrawals/funding (#10).** Withdrawal clipped at zero (silent underfunding); single
    aggregate conservation. Now per-account reservation + per-broker reconciliation; snapshot
    dates never used as acquisition dates for tax.
11. **Incoherent recommendation (#11).** Trades always from the full target. Now the reported
    transactions correspond to the selected alternative.
12. **No independent check (#12).** Now `docs/audit/m7_3_1_reconstruction.py` (stdlib only).

### Additional independently discovered defects
- A non-equity/CFD listing of an assessed issuer flipped the whole holding non-investable (ASML),
  removing it from optimisation. Fixed by aggregating investability across listings.
- `expected_return_bounded` lacked a `company_specific` flag, so coverage could not distinguish
  researched from baseline names. Added.

## Findings A and B (explicit)

**A — acquisition `except Exception` discarding the portfolio.** The whole stage was wrapped so one
failure emptied `outcomes`. Now acquisitions run per issuer; failures are classified
(transient/io/provider/data/unexpected, with retryability), affected issuer/NAV/provider recorded,
and successes preserved (issuer-keyed). `acquisition_diagnostics` is published. On the real book
(offline): 55 attempted, 10 succeeded, 45 unavailable-or-refused (offline cache depth), affected NAV
reported — successes are never discarded.

**B — why alternatives reconciled at 3.45%.** Cross-sectional distribution on the real book:
company-specific fundamental returns (5 issuers, median ≈ 7.6%, range −10%…+13%); convergence
contribution (median ≈ −4%); baseline assumption (57 names, single 5.0% point); refused (5). The
optimiser inputs now carry real dispersion; alternatives differ (do-nothing 3.27%, apply 3.48%,
cash-only ~3.56%, lower-turnover 3.39%). The earlier uniformity was identifier loss + baseline
substitution, now fixed. Different allocations with different expected returns do produce different
portfolio expected returns (covered by test).

## DCF validation beyond the five cases

- Substantial debt, net cash: priced at intrinsic, zero-growth companies return exactly zero.
- Growth + debt at intrinsic returns the levered intrinsic-growth CAGR (~4%).
- Buyback increases / dilution decreases per-share return.
- Non-DCF (relative-multiple-only) templates are refused, not forced through industrial FCFF.
- Cash distributions are disclosed as excluded (never assumed zero).

## Preliminary acceptance experiments (18) — see `docs/audit/m7_3_1_experiments_table.md`

All 18 ran offline; cash conservation holds where trades exist; no unfunded buys on the standard
plan; strategic-integration and alt-covariance/alt-convergence variants differ as expected. The
high-cost variant raises cost to ~0.52% of NAV yet the standard 5-year benefit still exceeds cost.
Because the offline cache yields mostly baseline inputs (10/55 acquisitions), several experiments
produce similar numbers — this is the genuine data limitation, not a model artefact, and is the
reason final numeric acceptance is reserved for the integrated 7.2G pipeline.

## Remaining limitations

- Company-analysis coverage is a research-depth limitation (offline cache), not a decision-engine
  bug; capability coverage is honest (≈9% NAV with a company-specific expected return).
- Security covariance uses the shared engine; thin-history names receive a conservative proxy.
- Luxembourg tax remains conditional; snapshot acquisition dates are treated as unknown.
- Final integrated acceptance against the merged 7.2G pipeline is still required (next checkpoint).

## Readiness verdict for Milestone 8

**Not yet ready.** The Milestone 7.3.1 correctness defects are fixed and independently validated on
this branch, but acceptance is explicitly reserved for the integrated run after 7.2G merges. Milestone
8 must not start until that final acceptance passes.
