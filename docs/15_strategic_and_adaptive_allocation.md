# Milestone 7.2 — Strategic and adaptive asset allocation

> **Reliability audit (post-6e255e2):** a targeted audit corrected automatic CMA
> acquisition (live FRED), tactical↔conditions wiring, honest recommendation selection
> (incl. current portfolio), the nine methods (analytic min-variance, full Black-Litterman,
> verified scenario constraint, distinct 60/40 traditional), empirical covariance,
> canonical asset-class mapping (no silent equity fallback), simulation-based drawdown &
> constraint audit, a comprehensive report, and opt-in controlled AI. See
> `docs/16_allocation_reliability_acceptance.md`.
>
> **Final quantitative correction (post-4dd23cb):** empirical (not interpolated) drawdown
> exceedance with a 95% CI from a single reconciled path set; one shared covariance model
> across every risk consumer; infeasible mandates refused (`recommendation=null`); corrected
> `estimation_robustness` scoring and a 7-candidate multi-horizon CRN comparison with
> scoring-sensitivity analysis; CMA reliability ladder with explicit
> `equity_valuation_observed` disclosure. See `docs/16` and
> `tests/test_allocation_quant_corrections.py`.
>
> **Comparison-report correction (post-0967f9d):** terminal wealth no longer double-counts
> initial principal (real terminal-wealth multiplier mapped once), opportunity cost is an
> equal-units wealth difference vs growth, CAGR is the simulated geometric distribution
> (separate from the arithmetic expectation), and scoring sensitivity preserves the real
> profile/hard constraints. Invariants in `tests/test_allocation_report_invariants.py`.

Aggregate-only, sanitized record. Private NAV/position values stay in gitignored
storage. Not an allocation or trade recommendation.

## 7.2A — Investor profile & capital market assumptions

- `portfolio/policy` + `assumptions.py`: configurable investor profiles
  (horizon, objectives, contributions/withdrawals, emergency reserves, income
  stability, risk tolerance & capacity, max drawdown, min liquidity, tax,
  currency/geography, broker restrictions, locked assets, leverage) with four
  presets (capital preservation → aggressive growth) and the user's default
  (15y, ~35% drawdown tolerance, no leverage, min liquidity).
- Capital market assumptions per asset class over 1/3/5/10y: nominal & real,
  downside/central/upside, volatility, liquidity, confidence, rationale,
  provenance, currency/hedging assumption. Anchored on observable inputs
  (policy rate, inflation, earnings yield, bond yield, credit spread) — not
  mechanical historical extrapolation; anchors overridable.
- `currency_model.py` (7.2A regression foundation): the five currency
  dimensions per position (trading / share-class / economic-exposure currency,
  FX hedging, asset risk class) with a **double-counting guard** so a listed
  price that already embeds economic-currency FX is not re-attributed.
- Alternate-exchange pricing now verifies instrument identity/share class from
  provider name evidence (issuer, Acc/Dist, currency), not just ticker+currency.

### OM3G regression case
trading EUR / share-class USD / underlying USD credit / unhedged /
corporate_bond; the EUR price already embeds USD/EUR FX (guard set). Covered by
`tests/test_currency_model.py`.

## 7.2B — Strategic allocation

`portfolio/strategic-allocation` and `allocation-compare`. Methodologies:
reference (profile-anchored), equal-weight, traditional, min-variance,
risk-parity, constrained mean-variance, robust (shrunk returns),
scenario-constrained, Black-Litterman. Long-only, no-leverage, per-class caps,
max concentration, min cash, illiquid & crypto caps — enforced via a
water-filling simplex projection (caps/floors honoured exactly). Reports
**capital allocation and risk contribution separately** (a small crypto weight
can dominate volatility). When objectives are infeasible, the incompatibility is
reported rather than a constraint relaxed.

## 7.2C — Tactical allocation & dynamic cash reserves

`portfolio/tactical-allocation` (`tactical.py`). Bounded, evidence-tagged tilts
from named regime signals (risk appetite, rate cycle, credit stress, inflation,
valuation stretch, geopolitics, commodity disruption, sector cycle, volatility).
Each adjustment carries signal, evidence, confidence, expected duration and
reversal conditions. Neutral/absent signals produce zero tilt. Per-class tilt
cap + total tracking-error cap vs strategic. Dynamic cash reserve within a band,
plus quantified opportunity cost of staying defensive. Anti-churn: sub-threshold
tilts suppressed; cadence bounded by expected duration.

## 7.2D — Simulations, robustness & reporting

`portfolio/allocation-stress` and `allocation-report` (`allocation_sim.py`).
Monte Carlo (seeded, correlated), historical block bootstrap, multi-period
wealth projection (nominal/real, contributions/withdrawals, sequence-of-returns,
depletion), 14 default stress scenarios (recession, equity crash, stagflation,
rate/credit shocks, semiconductor/AI, Taiwan, energy, EUR moves, dual
equity+bond losses, gold decline, crypto collapse) with incomplete-scenario
flags so unspecified classes are not assumed unaffected, and robustness to
return error, vol scaling and correlation breakdown.

## CLI

```
invest portfolio policy
invest portfolio assumptions
invest portfolio strategic-allocation
invest portfolio tactical-allocation
invest portfolio allocation-compare
invest portfolio allocation-stress
invest portfolio allocation-report
```

## Real-portfolio result (illustrative; exact NAV omitted)

Reference strategic allocation for the default profile (5y CMA horizon):
~64% equities, ~16% government bonds, ~9% corporate bonds, ~5% cash, gold,
real estate — expected ~5% nominal annual, ~10.5% vol, risk dominated by
equities; approximate drawdown within the 35% tolerance. Methodology comparison
shows the capital-vs-risk divergence (e.g. equal-weight's crypto drives risk
despite a 1/8 capital weight). Stress/robustness and simulations run on the
reference weights.

## Limitations

- CMAs are anchored estimates with uncertainty bands, not forecasts; anchors are
  auto-sourced from live FRED inputs with provenance, and remaining assumptions
  (e.g. equity earnings yield) are labelled.
- Tactical signals are derived from the M3 macro/risk/valuation conditions; they
  are neutral when evidence is weak and `unavailable` (never silently neutral)
  when inputs are missing.
- Long-only, no-leverage, asset-class level; individual-security optimization is
  Milestone 7.3.
- 7.2 is deterministic; AI is opt-in, budget-capped and advisory only (it never
  changes numbers or weights). No subscriptions were used.
