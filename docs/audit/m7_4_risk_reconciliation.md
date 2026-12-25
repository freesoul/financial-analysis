# Milestone 7.4 WP8 — Risk and covariance reconciliation (post-fix, sanitized)

Independent reconstruction: `docs/audit/m7_4_independent_reconstruction.py`
(stdlib only; no production calculation imports). Machine-readable results:
`docs/audit/m7_4_independent_reconstruction_results.json` (**69 checks:
69 passed, 0 failed**). This revision re-verifies the book after the
WP8/WP12/WP17 production fixes (covariance annualization, optimizer
covariance wiring, market-FX injection before accounting, stress-floor
semantics). The earlier pre-fix run found two material defects (F1
monthly-units volatility, F2 FX-excluded sleeve); both are confirmed
resolved below, with residual limitations listed explicitly.

Sanitization: percentages, NAV fractions, counts, tolerances, hashes and
per-100k normalized values only. No absolute balances, quantities,
account ids or tax lots. Private inputs are referenced by generic
`.cache/...` paths only.

Inputs (offline, frozen): consolidated raw portfolio snapshot frozen
under `.cache/rebuild/portfolio/`; recorded market data under
`.cache/reports/`; production integrated report refreshed offline under
`.cache/rebuild/portfolio/` (no live/network/AI calls). As-of date and
input hashes are in the results JSON provenance block.

## Headline results (sanitized)

| Quantity | Report | Independent reconstruction | Verdict |
|---|---:|---:|---|
| NAV (ratio to report, market-FX + point-in-time prices) | 100.0000% | 100.0000% (diff < 1e-9) | Pass |
| Investable share of NAV | 71.9489% | 71.9489% | Pass |
| Cash share of NAV | 5.7838% | 5.7838% | Pass |
| Lots excluded for missing FX | 0 | 0 of 122 | Pass |
| Portfolio volatility (annualized) | 7.8328% | 7.8328% | Pass |
| Volatility in monthly units (÷√12) | — | 2.2611% | Matches 7.3-era figure |
| Optimizer current-method volatility | 7.8328% | 7.8328% (shared covariance) | Pass |
| Covariance observations / shrinkage | 120 / 50.8333% | 120 / 50.8333% | Pass |
| Estimated / substituted / missing | 30 / 10 / 15 | 30 / 10 / 15 (identity match) | Pass |
| Covariance fingerprint (annualized) | matches | matches | Pass |
| Stress floor 0.85 volatility (PSD-clipped) | not run (null) | 16.5016% annualized (4.7636% monthly) | Informational |
| Expected return (do-nothing, NAV basis) | 3.0409% | 3.0409% | Pass |
| Economic downside return | −7.0849% | −7.0849% | Pass |

Tolerances: NAV fraction 1e-9; weights 1e-9; annualized variance 1e-12;
volatility 1e-9; expected returns 2e-6; counts exact.

## F1 resolution — annualization

The monthly engine still produces periodic covariance internally, but it
is now annualized exactly once at the security-covariance boundary
(× periods-per-year = 12). The report covariance block discloses
`annualized: true`, `periods_per_year: 12`, `units:
"annualized_return_variance"`, and the independent reconstruction —
monthly panel → shrinkage → ×12 → proxy completion — reproduces the
report fingerprint and the do-nothing volatility 7.8328% essentially
exactly (difference < 1e-9). Monthly equivalent: 2.2611%, which is
precisely the 7.3-era reported figure: that number was the same
complete-book volatility in monthly units, now correctly annualized to
7.8328%. The downside formula (`expected − 1.28 × volatility`) now also
consumes the annualized volatility consistently (binding term remains
the weighted downside rows on this snapshot).

## F2 resolution — FX injection before accounting

Market FX history is now injected into the raw consolidated portfolio
before `compute_portfolio`, and lot pricing uses point-in-time recorded
closes (119 of 122 lots point-in-time priced, 3 statement fallbacks).
Independent recomputation on that basis reproduces NAV and available
cash to <1e-9 as a NAV fraction (all 122 lots included, missing-FX error
count 0). For scale: on a document-FX-only basis 26.7167% of
point-in-time invested value would still be excluded, because the raw
snapshot FX table is empty — the injection is what closes the gap, and
the offline analyze path must continue to supply recorded market FX.

Denominators verified: holding weights are full-NAV weights over all
66 holdings (sum 94.2162% + cash 5.7838%); the investable order (40
issuers via independent grouping: any tradable equity/ADR/REIT position,
including one dual-listed issuer held on both sleeves) sums to 71.9489%
— no sleeve renormalization in the counterfactual variance; cash enters
at its own bucket variances (base-currency cash zero; foreign-currency
cash buckets now carry FX-return variance in the panel).

Residual (disclosed, not a failure): one snapshot cash row has no
currency field. It is treated as base currency and now emits a
`missing_cash_currency` warning (verified present). Its FX risk is
omitted (the row is ≈1.52% of NAV treated as EUR although the top-level
record is foreign-currency). One account-level broker-reconciliation
error is also disclosed in data quality (1 error, 3 warnings total);
counts only are tracked here.

## F3 resolution — optimizer covariance

The optimizer now accepts the decision-engine covariance block (key
`covariance`, reordered onto the optimizer asset order) instead of the
15% diagonal placeholder. Optimizer current-method volatility (7.8328%)
now matches the counterfactual covariance volatility at current weights
exactly (verified to 1e-9), and the placeholder note is gone
(`covariance_notes` empty). Other optimizer methods that sit at the
current holdings under the purchase bounds likewise report 7.8328%;
the risk-budget candidate reports 1.8981% at 29.3747% turnover in
optimizer weight units — it is **not executed**: the counterfactual
selection remains `do_nothing` / withheld (company-specific covered
fraction 6.9099% < 50% policy threshold), serialized rebalance trades
are `no_action` with no trades/unfunded buys, investable targets are
unchanged, and the 26 nonzero serialized targets are exactly the
non-investable holdings zeroed in target-weight serialization (they
keep their positions; no trades). Note the two-layer semantics in the
report (`recommended_method` at optimizer layer vs withheld
counterfactual selection) — documented here to avoid confusion.

## Covariance construction verified (current basis)

- **Panel:** 72 assets (69 listing/instrument groups over all 122 lots +
  3 currency cash buckets), 121 benchmark month-end dates → 120 monthly
  returns, closes forward-filled ≤45 days, returns FX-adjusted per asset
  currency (recorded FX series).
- **Shrinkage:** constant-correlation shrinkage over the full panel —
  61 assets entered (after zero-variance removal), intensity 61/120 =
  **50.8333%** (panel-wide, not investable-sleeve-wide); average sample
  correlation 14.1270%.
- **Eligibility/integrity:** ≥24 observations and majority pair overlap;
  zero-variance exclusion (base cash; 1 series with non-finite closes);
  4 integrity-rejected assets (implausible monthly return >300% or
  annualized variance >6). Estimated panel assets 57; missing 15.
- **Mapping/proxy:** first-listing rekey onto the 40-issuer investable
  order → 30 estimated, 10 substituted (25.00% of issuers). Substituted
  issuers receive average estimated annualized variance (proxy variance
  0.136641, σ≈36.96%) and proxy correlation 15.7344% — never zero
  correlation. Substituted and missing sets match the report by identity.
- **PSD:** minimum eigenvalue ≥ 0 on the full annualized
  proxy-completed matrix (independent Jacobi check).
- **Stress:** current semantics raise *every* off-diagonal correlation
  (including negative) to the floor, then PSD-clip (eigenvalues clipped
  at 0, rebuilding variances). Floor 0.85 on the current matrix:
  **16.5016% annualized** (4.7636% monthly equivalent), variances
  preserved pre-clip. The pre-fix positive-only variant on the same
  matrix gives 16.4008% annualized (4.7345% monthly) — close to, but not
  the same object as, the 7.3-era stress figure of 4.73% monthly
  (16.3852% annualized), which used the old semantics on that era's
  snapshot and matrix. The integrated run itself applies no stress
  (`stress_correlation` null).

## Why the (annualized) volatility is legitimately moderate

7.8328% annualized against 17.7080% weighted-average asset volatility
(diversification ratio 2.2607): effective diversification across
40 issuers at 14.1270% average correlation, 5.7838% cash, and the
largest holding now 13.2791% of NAV in a cash-like overnight-rate
instrument (annualized volatility 0.5031%). The 26.71% of invested
value held outside the investable order (excluded sleeves) contributes
no variance in the investable-sleeve calculation — a stated scope
limit, not a hidden zero: those holdings are in NAV/weights but outside
the optimization universe by asset-class eligibility.

## Expected returns, wealth and selection (reconstructed)

- Single company-specific (price-only) issuer DCF roll-forward rebuilt
  from its explicit cash flows, terminal value, discount factors, claim
  drag and share-count audit: EV/share ratio 1.000000; 5y central CAGR
  −6.1950%, cumulative −27.3678%, fundamental-only CAGR +2.1480%, 10y
  CAGR −3.2437% — all within tolerance. Hand cases (convergence
  discount/premium, zero-growth fair value, roll-forward EV(5)=TV,
  additive reported dividends) pass.
- Portfolio moments reproduce from weighted optimizer rows over the
  investable order: expected return 3.0409% of NAV (4.2264% on covered
  capital), downside −7.0849%, 5y gross wealth ×1.16158, downside
  wealth ×0.69252. Company-specific research is 6.9099% of covered
  weight (generic baseline 93.0901%) → withhold/`do_nothing` selection
  verified (turnover 0, all candidate deltas 0). Note: a few integrated
  expected-return rows carry null annual returns for included issuers
  while the optimizer rows used for moments carry baseline values.
- Controlled synthetic cases pass for the paths the real (withheld)
  book does not exercise: turnover, transaction costs (minimum
  commission, spread/slippage, FX conversion), same-account funding
  with unfunded remainder, FIFO disposal gains, unknown-tax bounds
  ordering (low ≤ high), post-trade cash conservation, economic
  downside as a separate axis, stress including the negative-correlation
  hand case under current semantics, and a two-asset
  variance/risk-contribution hand case (Euler identity also verified on
  the real annualized matrix).

## Residual limitations

- Missing-currency cash row treated as base currency (disclosed
  warning; ≈1.52% of NAV, FX risk omitted).
- 1 disclosed broker-reconciliation data-quality error and 3 warnings
  (counts tracked; magnitudes are account-statement differences outside
  the sanitized record).
- Monthly engine units internally; annualization is a boundary
  conversion — consumers must not re-annualize.
- Per-asset risk contributions and optimizer target weights are not
  serialized; optimizer current volatility is verified directly against
  the shared covariance, method target weights only via turnover/volatility
  serialization consistency.
- 1 panel series contains non-finite closes (zero-variance exclusion;
  small weight) and 4 assets are integrity-rejected for implausible
  returns — all receive proxy treatment, never zero risk.
- Excluded sleeves (26.71% of invested value by point-in-time value)
  are in NAV but outside the investable covariance/optimizer universe.
- Historical volatility is not a forecast.

No material discrepancy remains: all 69 checks pass on the corrected
production basis.
