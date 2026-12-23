# Milestone 7.2 reliability audit — acceptance report

Sanitized, aggregate-only record. Private NAV/position amounts stay in gitignored
storage; this report discloses materiality (share/weights), not balances. Not an
allocation or trade recommendation. Read-only; no trading.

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
