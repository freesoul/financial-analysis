# Milestone 7.1.3D/E — dependency aggregation, coverage, readiness and real-portfolio acceptance

Sanitized, aggregate-only record. Private position values and full reports live
in gitignored local directories (`.cache/reports/`), never in version control.
This is **not** an allocation or trade recommendation; the readiness engine
reports eligibility only.

## 1. Shared dependency aggregation

The factor engine maps each holding to one shared economic factor. Milestone
7.1.3D seeds that map from trusted, deterministic evidence (each entry is
provenance-tagged):

- **company-research dependency graph** — an analysed issuer's disclosed drivers
  are mapped to the shared taxonomy (the same graph company stress uses);
- **fund look-through** — an ETF inherits the dominant factor of its
  looked-through holdings;
- **deterministic economic classification** — sector/industry keyword mapping.

On the real portfolio this yields **100% factor-mapped NAV (0% unmapped)** with
sources: company-research graph, industry keyword, sector mapping and fund
look-through. Any instrument without defensible evidence is left unmapped and
reported — never zeroed.

The factor classifier was refined so semiconductor capacity/wafer-output
drivers map to `semiconductor_demand_capacity` and enterprise-software demand to
`software_demand` (both are now in the taxonomy), instead of collapsing to a
generic consumer-demand bucket.

## 2. Coverage and readiness (real portfolio, as of 2026-12-23)

All figures are real public-provider market data + persisted broker snapshot.

| Engine | Status | Key coverage evidence |
| --- | --- | --- |
| Market-data series | 67 / 69 holdings (~93% priceable NAV) | currency-matched provider series; 2 unresolved (OM3G, delisted NOVATEK) |
| NAV reconciliation bridge | `fail` (honest) — residual ~€0, but ~5.6% NAV unresolved | position/currency revaluation; unresolved exposure measured by value, not difference |
| Historical performance | `eligible_with_conditions` | hypothetical current-holdings basis, 59 monthly periods, priceable-weight coverage 85% |
| Portfolio risk | `eligible_with_conditions` | monthly VaR/CVaR, n_obs 59, coverage 85% of priceable weight |
| Covariance-based allocation | `eligible_with_conditions` | 120 effective monthly observations (pairwise), PSD covariance, ~91% combined weight coverage |
| Strategic asset allocation | `eligible_with_conditions` | ≥4 asset classes, real observed data, risk model eligible |
| Fundamental scenario analysis | `ineligible` | validated company-analysis NAV share 2% (< 80%) — the real constraint |
| Valuation-driven optimization | `ineligible` | depends on the above two |

The **honest constraint** is now company-analysis coverage: only SEC-covered
issuers are analysable by the generic pipeline (banks/REIT/insurers and
non-SEC foreign issuers are explicitly refused pending specialised acquisition),
so validated valuation covers ~2–15% of NAV; that correctly keeps fundamental
scenario and valuation-driven optimization ineligible. Risk, covariance and
strategic asset-class analysis are eligible on real data with disclosed
conditions (hypothetical performance basis, CVaR tail sample, partially
qualitative factor exposures).

### Correctness fixes that unblocked readiness (without loosening gates)

- **Coverage basis:** risk coverage is measured against the *priceable* weight of
  the holdings actually in each period. Permanently unpriceable holdings
  (unresolved/delisted) are excluded from the per-period denominator and
  disclosed separately (`priceable_weight`, `unpriceable_assets`) rather than
  counted as "missing every period"; the 80% threshold itself is unchanged.
  Hypothetical returns are renormalised over the covered weight each period so
  unpriceable holdings are not silently treated as zero-return, and the original
  NAV coverage is reported alongside. The NAV bridge is not downgraded to pass
  while material exposure is unresolved: unresolved holdings are valued at
  their position value, so ~5.6% NAV unresolved keeps the bridge at `fail`.
  Company-analysis coverage reports count, eligible-equity-value and total-NAV
  percentages distinctly, with eligibility independent of whether a record exists.
- **Performance disclosure:** hypothetical results explicitly state they are
  **not realized investor outperformance** and enumerate selection bias,
  survivorship bias, constant current weights, monthly rebalancing without
  costs/taxes/slippage, absence of investor cash flows and in-sample look-ahead.
- **Company-analysis matching:** eToro holdings (null issuer/listing ids,
  qualified symbols like `AVGO.EUR`) now match their research records by
  instrument symbol and base ticker.
- **Real-data classification** is propagated from the provider acquisition so the
  readiness engine correctly sees real observed data.

## 3. Real-portfolio acceptance (Milestone 7.1.3E)

Use the latest stored broker snapshot (IBKR + eToro) with independently acquired
public market data:

```
uv run python -m invest portfolio risk-report --latest --as-of 2026-12-23 \
  --market-data .cache/reports/market_data.json --analysis-results .cache/reports/research \
  --format json --output .cache/reports/risk-report.json \
  --report .cache/reports/risk-report.md --xlsx .cache/reports/risk-report.xlsx
uv run python -m invest portfolio readiness --latest --as-of 2026-12-23 \
  --market-data .cache/reports/market_data.json --analysis-results .cache/reports/research \
  --format json --output .cache/reports/readiness.json
```

Acceptance criteria met:

1. No hypothetical excess return is presented as realized outperformance —
   every hypothetical figure carries the explicit disclosure.
2. The overview/risk-report NAV discrepancy is resolved; both reconcile to a
   residual ~€0 bridge with a position- and currency-level reconciliation.
3. The 13 unresolved symbols are investigated (venue suffixes fixed, currency
   crosses FX-converted, `.RTH`/currency-tag resolution); 67/69 holdings now
   covered, the remainder disclosed with reasons.
4. Correlation coverage is no longer truncated to 14 observations; the
   pairwise complete-case sample is 120 effective monthly observations, PSD
   covariance over 58 assets, still gated by minimum observations and coverage.
5. Readiness statuses reflect actual coverage; engines that lack valid data
   (fundamental scenarios, valuation optimization) remain ineligible with
   explicit codes rather than being forced eligible.

## 4. Residual limitations

- Historical performance is a reconstructed hypothetical of today's holdings,
  not an investor statement; actual investor history needs a longer snapshot
  series or the parked transaction ledger.
- Company analysis is limited to SEC-covered issuers; foreign/bank/REIT issuers
  need specialised acquisition (out of scope for 7.1.3).
- NOVATEK is delisted/unsanctioned-suspended; its market value is stale and
  disclosed rather than repriced.
- Fund look-through uses fact-sheet top holdings (partial, residual disclosed);
  full issuer-level fund holdings require a holdings provider entitlement.
