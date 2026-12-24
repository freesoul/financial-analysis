# Milestone 7.2 reliability audit — acceptance report

Sanitized, aggregate-only record. Private NAV/position amounts stay in gitignored
storage; this report discloses materiality (share/weights), not balances. Not an
allocation or trade recommendation. Read-only; no trading.

## Final quantitative correction (post-audit)

An independent source inspection of `4dd23cb` found three defects and a potential
systematic defensive bias. They are corrected and covered by regression tests
(`tests/test_allocation_quant_corrections.py`).

### 1. Drawdown exceedance — empirical, single path set
`constraints.assess_drawdown` previously *interpolated* the tolerance-exceedance
frequency (returning 0.05 when tolerance ≥ p95). It now counts the actual simulated
paths whose max drawdown exceeds the threshold from the **same** Monte Carlo paths that
produce the percentiles:
- reports `n_paths`, `n_exceedances`, `empirical_frequency`, 95% Wilson CI, horizon/periodicity, seed, covariance fingerprint;
- the consolidated report now runs **one** 3,000-path Monte Carlo; drawdown percentiles, exceedance frequency and terminal-wealth percentiles are reconciled (`11_drawdown.simulation_reconciliation`), removing the old 3,000(MC)+1,500(drawdown) split;
- zero observed exceedances no longer implies zero risk — the Wilson upper bound quantifies residual risk.
Real portfolio (selected, 5y): 0/3,000 paths exceeded the 35% tolerance → empirical
frequency 0.0 with 95% CI [0.0, 0.13%]; median drawdown 6.5%. Regression tests cover
thresholds below, within and above the observed drawdown distribution.

### 2. Covariance consistency
The report previously reconstructed a **static** covariance while the optimizer used
**empirical**. Every consumer (candidate construction, scoring, current/proposed risk,
risk contributions, tactical tracking error, Monte Carlo, drawdown, robustness, report)
now uses one shared `covariance_model` with `source`, `fingerprint`, `asset_order`,
observation window and fallback assumptions. Verified on real data: drawdown, Monte
Carlo and the evidence trail all carry the same fingerprint (empirical `3eff…`, static
`4c57…`). Classes without an empirical proxy are flagged as `artificial_diversification_classes`
(zero cross-correlation), not silently defaulted. A simulation-reproduces-target-covariance
test pins the engine; alternative regimes are labelled sensitivity inputs.

### 3. Infeasible mandates are refused
When every candidate violates a mandatory constraint (drawdown tolerance, cash floor),
`selection` returns `selected=None`, `status='infeasible'`, explains each binding
constraint, and returns least-bad candidates as `diagnostic_alternatives` only.
`strategic_allocation` sets `recommendation=None`/`recommendation_method=None`; the CLI
withholds tactical/stress/report. Hard restrictions are separated from soft preferences.
Tests prove an impossible mandate cannot produce an actionable recommendation.

### 4. Defensive-bias investigation (not force-aligned to expectations)
The earlier `estimation_robustness` criterion used `Σ weight·vol`, double-counting
intrinsic volatility already penalised by drawdown/downside. It now scores sensitivity to
*return-assumption error* (wide-band equity/RE/EM vs narrow cash/govt), isolating
estimation uncertainty from intrinsic risk. A 7-candidate comparison harness (current,
selected, reference, 60/40, 80/20 growth, risk parity, mean-variance) reports, per
€100,000 and with common random numbers, over 5/10/15/20y: nominal/real annual return,
expected CAGR, median and P5/P25/P75/P95 real terminal wealth, probability of real capital
loss, simulated drawdown exceedance, recovery duration, worst stress, turnover/cost, and
opportunity cost vs growth. Scoring sensitivity re-ranks under return-tilted, downside-
tilted, return-only and Sharpe-like weightings.

Real-portfolio 5y (real, per €100k): current median 214.6k / drawdown 9.7%; selected
(robust) 209.7k / 6.5%; 80/20 growth 218.0k / 12.2%; 60/40 214.7k / 9.4%; risk parity
201.7k / 0.8%. At 20y: selected 245k vs current 274k vs growth 295k. **Conclusion:** the
defensive allocation is *economically* prior-guided (high policy rate, 35% drawdown
tolerance, degraded equity-valuation input) and **costs real wealth at every horizon** in
exchange for materially lower drawdown — this is a genuine trade-off, disclosed, not a
return chase and not an artefact of a single weight set. The base scoring would pick
mean-variance under relaxed constraints; the robust selection is specifically the product
of the hard drawdown gate plus the balanced weights.

### 5. CMA input reliability
`data_quality` no longer conflates “no fallback” with “observed & fresh”. Per-input ladder:
observed-fresh / observed-stale / estimated / forecast / structural-assumption / fallback.
Live FRED run: `all_observed=False` (3 observed-fresh, 1 observed-stale
[`govt_bond_yield`], 1 estimated, 9 structural assumption, 0 fallback);
`material_inputs_observed=4/5`; **`equity_valuation_observed=False`** is disclosed explicitly —
a free, current index earnings-yield series is not reliably available (FRED’s free series
end 1938; Yahoo PE is auth/rate-limited), so the earnings-yield anchor is a labelled
structural assumption, not a current observation. Any equity-vs-bond claim discloses this.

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
