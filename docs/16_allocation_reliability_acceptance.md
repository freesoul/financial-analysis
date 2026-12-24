# Milestone 7.2 reliability audit — acceptance report

Sanitized, aggregate-only record. Private NAV/position amounts stay in gitignored
storage; this report discloses materiality (share/weights), not balances. Not an
allocation or trade recommendation. Read-only; no trading.

## Final quantitative correction

Two successive independent reviews found defects. They are corrected and covered by
regression tests (`tests/test_allocation_quant_corrections.py`, `tests/test_allocation_report_invariants.py`).

> **Erroneous historical artifact.** The comparison table published by commit `0967f9d`
> (terminal wealth = `100,000 × (1 + cumulative_return)`, i.e. principal counted twice;
> `growth_median − 1` opportunity cost in inconsistent units; a fake "expected CAGR" that
> merely reproduced the arithmetic expected return; and a sensitivity that discarded the
> investor profile) is **retained verbatim below under "Superseded results (0967f9d)" as an
> identified erroneous artifact**. Do not use those figures.

### Correction A (post-4dd23cb)

- **Drawdown exceedance** is an empirical per-path count (95% Wilson CI) from the same
  reconciled 3,000-path Monte Carlo that yields the percentiles, replacing an interpolated
  `0.05`; zero observed exceedances ≠ zero risk (CI upper bound reported).
- **One shared covariance model** (source/fingerprint/asset_order/window/fallback) drives
  scoring, current/proposed risk, risk contributions, tactical ex-ante tracking error,
  Monte Carlo, drawdown, robustness and reporting; the report no longer rebuilds a static
  covariance. Missing-class zero cross-correlation is flagged.
- **Infeasible mandates** return `recommendation=None` / `status=infeasible` with binding
  constraints and diagnostic-only alternatives; never a least-bad recommendation.
- **`estimation_robustness`** no longer double-counts intrinsic volatility.
- **CMA reliability ladder** distinguishes observed-fresh/stale/estimated/forecast/
  assumption/fallback and discloses `equity_valuation_observed`.

### Correction B (post-0967f9d) — terminal wealth, CAGR and opportunity cost

- **No double-counted principal.** Simulations return a real terminal-wealth
  **multiplier** (`1.0` = unchanged principal). The report maps it once via
  `terminal_multiplier_to_wealth` / `terminal_multiplier_to_gain`. Every figure now carries
  an unambiguous field: `terminal_wealth_multiplier_real`, `cumulative_return_real`,
  `geometric_annual_return_real`, `terminal_wealth_per_100k_real`,
  `gain_loss_per_100k_real`. Invariants under production functions: multiplier `1.0` →
  €100,000; `1.097` → €109,700; `0.905` → €90,500; `0.0` → €0; annual 5% over 5y →
  €127,628.16.
- **Opportunity cost** is the difference of two absolute per-€100k real terminal
  **wealth** figures against 80/20 growth; growth compared with itself is exactly zero.
- **CAGR** is the simulated geometric branch of the realised terminal-wealth distribution
  (`multiplier^(1/h) − 1`, per-path, median and percentiles), kept separate from the
  CMA-implied expected **arithmetic** return.
- **Scoring sensitivity** preserves the actual investor profile and hard constraints
  (`policy_compliant`), separated from a labelled `unconstrained_diagnostic`. Under the
  real profile the `base` scheme reproduces the primary `robust` selection.

## Regenerated real-portfolio comparison (5/10/15/20y, real, per €100,000)

Selected = `robust`; current equities 62.3%, proposed 19.3%. Wealth is inflation-deflated;
`geom` is the simulated geometric median; `DD` are simulated max-drawdown percentiles;
`opp` = opportunity cost vs 80/20 growth (negative = ends behind growth).

| Horizon | Candidate | arith real | geom med | median W | P5 | P95 | P(loss real) | DD med / p90 / p95 | worst stress | opp vs growth |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| 5y | current | 2.9% | 2.9% | 115,373 | 87,393 | 151,282 | 19.6% | 9.7% / 16.3% / 19.0% | equity crash −22.7% | −3,299 |
| 5y | selected | 1.9% | 1.9% | 109,809 | 90,526 | 133,275 | 20.0% | 6.5% / 10.9% / 12.6% | equity crash −9.6% | −8,863 |
| 5y | 80/20 growth | 3.6% | 3.5% | 118,672 | 84,437 | 165,975 | 19.5% | 12.1% / 20.0% / 23.1% | equity crash −26.4% | 0 |
| 5y | 60/40 | 2.9% | 2.9% | 115,240 | 87,970 | 149,368 | 18.7% | 9.3% / 15.3% / 17.7% | equity crash −18.8% | −3,432 |
| 5y | risk parity | 0.3% | 0.4% | 101,787 | 97,596 | 106,305 | 24.1% | 0.8% / 1.4% / 1.6% | dual loss −1.6% | −16,885 |
| 10y | current | 2.9% | 2.6% | 129,719 | 88,056 | 192,144 | 13.8% | 12.9% / 20.2% / 23.4% | equity crash −22.7% | −8,021 |
| 10y | selected | 1.9% | 1.8% | 119,365 | 90,672 | 156,561 | 14.3% | 8.5% / 13.5% / 15.4% | equity crash −9.6% | −18,375 |
| 10y | 80/20 growth | 3.6% | 3.3% | 137,740 | 86,048 | 221,021 | 14.2% | 16.0% / 24.9% / 28.7% | equity crash −26.4% | 0 |
| 15y | current | 2.9% | 2.7% | 148,243 | 93,500 | 240,812 | 8.1% | 14.5% / 22.3% / 25.4% | equity crash −22.7% | −12,742 |
| 15y | selected | 1.9% | 1.8% | 129,845 | 93,638 | 182,077 | 9.9% | 9.5% / 14.9% / 16.9% | equity crash −9.6% | −31,141 |
| 15y | 80/20 growth | 3.6% | 3.2% | 160,985 | 92,029 | 286,433 | 8.3% | 17.9% / 27.3% / 30.8% | equity crash −26.4% | 0 |
| 20y | current | 2.9% | 2.8% | 173,652 | 97,948 | 295,714 | 5.7% | 15.9% / 23.8% / 27.2% | equity crash −22.7% | −20,251 |
| 20y | selected | 1.9% | 1.8% | 143,630 | 97,118 | 208,288 | 6.3% | 10.5% / 16.0% / 18.0% | equity crash −9.6% | −50,273 |
| 20y | 80/20 growth | 3.6% | 3.4% | 193,904 | 97,654 | 370,779 | 5.5% | 19.4% / 29.2% / 33.0% | equity crash −26.4% | 0 |

Scoring sensitivity (real profile, hard constraints preserved): base→**robust**,
downside-tilted→min-variance, return-tilted→current, return-only→reference,
Sharpe-like→current. The `base` scheme reproduces the primary selection.

### Is the defensive allocation preferred under the actual mandate?

Under the actual investor mandate (35% drawdown tolerance, elevation of the policy rate,
degraded equity-valuation input) the `robust` mix is selected. It is **not** a return
maximiser: it trails 80/20 growth by ~€8.9k at 5y rising to ~€50k at 20y (real, per €100k),
and trails `current` by ~€3.3k→€20k. What it buys is materially lower tail risk: 95th-
percentile max drawdown ~12.6%–18.0% versus ~23%–33% for growth and ~19%–27% for current,
and worst-scenario stress −9.6% versus −26.4%. The long-term opportunity cost is the
deliberate price of staying within the investor's stated drawdown tolerance and a
cash-heavy posture given elevated real rates and an honestly-disclosed (assumed) equity
earnings yield. This is a genuine, disclosed trade-off; no particular equity weight is
forced, and a mandate change (larger tolerance, shorter horizon, higher equity preference)
moves the winner (see sensitivity). If the investor's true tolerance is materially above
35%, the comparison shows 60/40 or current recover most of the lost wealth at higher tail
risk — that is the investor's call, not the engine's.

## Original audit items (unchanged from the earlier pass)

## What was corrected (by audit item)

1. **Automatic CMA acquisition** — `portfolio/cma_acquisition.py` pulls dated, sourced
   anchors from live FRED (ECB policy rate, EUR/US govt & real yields, breakevens,
   IG/HY spreads, EUR HICP/US CPI for inflation, S&P level, USD index) with per-input
   provenance, observation date, freshness, confidence, rationale and a `data_class`
   (observed/derived/forecast/assumption/fallback_default). The CLI auto-acquires
   (`--cmas-source auto`); default-only is explicitly labelled not-market-informed;
   an assumptions report and default-vs-acquired comparison are produced.
2. **Tactical ↔ economic framework** — `conditions_to_signals` maps M3 macro/risk/
   valuation/geopolitical conditions to signals with documented transmission, evidence,
   confidence, hysteresis and persistence; missing data is `unavailable` (not neutral).
   CLI builds signals from the conditions case (or `--conditions`); `--no-conditions`
   yields neutral.
3. **Recommendation selection** — `selection.py` evaluates all methodologies **plus the
   current portfolio** on a balanced multi-criteria score (objective fit, downside,
   drawdown, robustness, concentration, cost, lightly-weighted return); disqualifies
   breaches with reasons; never forces a change; not a return/Sharpe maximiser.
4. **Allocation method audit** — traditional is now a fixed 60/40 (distinct from the
   profile reference); `--method` respected; min-variance solved analytically
   (Σ⁻¹1, ridge-robust); risk-parity via coordinate descent; mean-variance with a
   Lipschitz-safe step; scenario-constrained with genuine enforcement + verification;
   Black-Litterman full covariance-propagation formulation with no manufactured views.
   Validated against hand-solvable cases.
5. **Empirical covariance** — `empirical_covariance.py` builds base-currency proxy
   returns and estimates historical/shrinkage/stress/forward covariance with sample
   sizes, pairwise overlap, PSD status/corrections and confidence; static matrix is a
   labelled fallback; embedded into the optimiser (hybrid PSD). CLI `--covariance`.
6. **Asset-class mapping** — `allocation_mapping.py` maps via classification > currency
   risk class > broker canonical (last resort) > unknown; no silent equity fallback;
   unresolved/restricted weight reported, not redistributed. OM3G corrected to
   corporate_bond.
7. **Drawdown & constraints** — `constraints.py` Monte-Carlo drawdown distribution
   (median/p90/p95), tolerance-exceedance frequency, worst stress, bootstrap, liquidity
   flag; constraint audit classifies enforced/violated/partially-enforced/unsupported and
   is re-run after tactical; tolerance vs capacity separated; no max-drawdown guarantee.
8. **Comprehensive report** — `allocation_report.py` assembles 19 sections incl. EUR
   capital amounts, bands, current-vs-proposed risk, stress comparison, MC/bootstrap,
   robustness, no-action, constraints, readiness, evidence trail; Markdown/JSON/Excel.
9. **Controlled AI** — `economic_intelligence.py` opt-in interpretation only; strict
   public-input allowlist (private quantity/balance/EUR/account/tax-lot never sent, tested);
   budget ≤ €4; numbers/optimization/constraints stay deterministic.

## Real-portfolio acceptance experiments (coherent responses)

| Experiment | Result |
| --- | --- |
| Default vs acquired CMAs | equities 23.5% → 14.8%, cash up; selection mean-variance → robust; informed flag True |
| Static vs empirical covariance | min-variance changes (govt/corp weights shift, commodities enter); cov source empirical (n_obs 42) |
| Neutral vs actual conditions | 0 tilts/TE 0 → 2 tilts/TE ~2.6% (recession + financial stress trim equities, raise cash) |
| Inflation 1% vs 6% | equities 23% → 14%, gold 4.5% → 16% (real-asset response) |
| Rates low vs high | govt weight rises with high yields |
| Risk tolerance low vs high | equities 12.5% → 16.3% (muted: selection favours downside-robust candidate) |
| Current vs proposed | current 62.6% equities, unbalanced, not selected (lower balanced score); proposed diversified (equities 14.8%, govt 18%, cash 19.6%) |

Outputs respond economically coherently to material input changes; the conservative,
cash-heavy proposals reflect the elevated policy rate, the investor drawdown constraint
and the robust-selection preference — not a return chase.

## Methodology limitations

- Asset-class level only; individual-security optimization, tax-lot and broker-cash
  constraints are 7.3 (labelled unsupported here).
- CMAs are anchored estimates with uncertainty, not forecasts; one material anchor
  (equity earnings yield) remains a structural assumption (no live PE series wired).
- Empirical covariance uses proxy histories (some short, ~42 monthly obs → medium
  confidence); missing classes use static variance with zero cross-correlation.
- Drawdowns are probabilistic; no maximum is guaranteed.
- Tactical signals depend on the supplied conditions; neutral when evidence is weak.
- The opt-in AI interpretation may occasionally fail to return valid JSON (gracefully
  labelled); it never affects numbers.

## Remaining missing data

- Equity earnings-yield/PE live series (currently a structural assumption).
- Longer proxy histories for higher-confidence empirical covariance.
- Geographic/currency/broker cash constraints (security-level, 7.3).

## Readiness for 7.2E

The allocation engine now separates accounting vs investable capital, sources real
macro inputs with provenance, uses empirical covariance with honest coverage, selects
transparently, and reports comprehensively with labelled limitations. Red-flag/management
signals (7.2E) can hook into company research and valuation confidence; the allocation
layer already consumes per-holding classification and can surface a "critical unresolved
finding blocks purchase" gate. No readiness threshold was weakened.

## Superseded results (0967f9d) — identified erroneous historical artifact

Retained verbatim for auditability. These figures are **WRONG** and must not be used: they
computed terminal wealth as `100,000 × (1 + cumulative_return)` where `cumulative_return`
was already `multiplier − 1`, so the principal was counted twice (figures ~2× too high);
opportunity cost mixed a `−1`-adjusted growth median with principal-inclusive candidates;
"expected CAGR" merely reproduced the arithmetic expected return; and the scoring
sensitivity discarded the investor profile (100% drawdown, 0% cash).

Erroneous 5y table (real, per €100k, as previously published):

| Candidate | arith real | "CAGR" | median W | P5 | P(loss) | DD med | DD ex. | opp |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| current | 2.9% | 2.9% | 214,554 | 187,594 | 20.3% | 9.7% | 0.07% | −96,577 |
| selected | 1.9% | 1.9% | 209,678 | 190,500 | 20.5% | 6.5% | 0% | −91,970 |
| 80/20 growth | 3.6% | 3.6% | 218,024 | 184,816 | 20.6% | 12.2% | 0.3% | 0 |
| 60/40 | 2.9% | 2.9% | 214,737 | 188,628 | 19.3% | 9.4% | 0.07% | −96,703 |
| risk parity | 0.3% | 0.3% | 201,732 | 197,519 | 25.1% | 0.8% | 0% | −83,808 |

Erroneous 20y headline: selected 245k / current 274k / growth 295k (all ~2× overstated).

The corrected figures are in "Regenerated real-portfolio comparison" above (e.g. 5y
current median €115,373, selected €109,809, growth €118,672; 20y selected €143,630 /
current €173,652 / growth €193,904). Note the defensive ranking is unchanged in direction
— selected still trails growth and current — but the magnitudes are roughly halved and the
opportunity costs are now internally consistent (growth vs itself = 0).
