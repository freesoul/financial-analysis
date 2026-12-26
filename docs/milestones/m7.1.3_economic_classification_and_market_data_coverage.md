# Economic classification and market-data coverage (Milestone 7.1.3B)

Sanitized, aggregate-only record. Concrete position values and private reports
live in gitignored local directories (`.cache/`), never in version control.

## 1. Historical performance semantics

The 105.03% "TWR" vs 61.64% benchmark figure came from the *hypothetical*
current-holdings path, and its inputs were also wrong (see §2). The semantics
were already labelled `hypothetical_current_holdings` /
`hypothetical_historical_performance_of_current_holdings` in
`performance_analysis`, but the labels were easy to miss. `performance_analysis`
now always carries an explicit `performance_disclosure` block:

- `basis`: actual reconstructed / hypothetical current-holdings / synthetic.
- `investor_outperformance_claim`: `null` unless the basis is real investor
  history; hypothetical and reconstructed histories can never assert realized
  outperformance.
- `hypothetical_performance_disclosures` (hypothetical only): selection bias
  (today's winners are held for the whole window), survivorship bias (delisted
  holdings are absent), constant current weights, monthly rebalancing
  assumption with no trading costs/taxes/slippage, no investor cash flows, and
  in-sample plus data-acquisition look-ahead bias.
- `excess_return_disclaimer`: states that any excess return is a hypothetical
  model result, not realized investor outperformance.

The mode label is also propagated to the CLI header, the JSON
(`performance_basis`, `performance_classification`,
`hypothetical_current_holdings`) and the Markdown report so no consumer can
present a hypothetical excess return as actual.

### Why the historical path cannot be a real investor history here

The synchronized snapshot history for both brokers is intraday on a single
calendar day (IBKR and eToro snapshots all dated the sync day). The requirement
for `actual_history` is two snapshots at least a year apart or >= 24 monthly
observations, so the actual path is not eligible. The historical broker
transaction ledger needed for exact flow timing is not exposed read-only
(IBKR Flex is parked; the eToro closed-trades feed has no instrument identity on
the stored rows). This is reported, not hidden.

## 2. NAV discrepancy (overview vs risk report)

Investigated by reproducing both values and reconciling position by position.

| Figure | Value (EUR) | Cause |
| --- | --- | --- |
| Broker-accounted overview | ~152.48k | Broker marks, broker/reference FX |
| Earlier risk-report NAV | ~159.22k | FX stored base-per-unit but *used* as currency-per-base |

Root cause: the stored FX convention is "base per 1 unit of the foreign
currency" (e.g. USD=0.934 EUR), but `_fx_on` applied `src/dst` as if the map
held currency-per-base, so USD holdings were divided by 0.934 instead of
multiplied. That overstated USD exposure by ~EUR 6.7k. A second defect
(provider series relabelled across currencies, e.g. RR.L pence treated as USD
major units) moved individual positions by thousands.

The new `portfolio nav-bridge` command reconciles:

- broker-accounted NAV (positions at broker marks, broker/reference FX), and
- independent market-revalued NAV (positions at provider adjusted closes, market
  FX at the price date),

position by position and currency by currency, with an explicit residual that
**fails** the bridge when it exceeds the explanation threshold rather than
widening a tolerance or applying a balancing adjustment. It additionally
reports checks for applied-vs-independent prices, price timestamps/staleness,
FX direction and cross-check (Yahoo vs EODHD), adjusted-vs-unadjusted closes,
splits/corporate actions, listing/currency mismatches, ADR usage, cash and
pending orders, duplicates/collisions and broker pricing conventions.

Current result on the real portfolio: residual ~EUR 0 against total NAV (exact figure not disclosed)
(price-timestamp noise between broker intraday marks and provider daily
closes). The bridge is **not** downgraded to "pass" while material exposure is
unresolved: unresolved holdings are measured by their value (not their zero
market-vs-broker difference), and ~5.6% of NAV (the delisted NOVATEK plus one
German OTC-only line) has no independent series, so the bridge status is
honestly `fail` until that exposure is repriced or written down. The residual
and unresolved exposure are disclosed side by side rather than masked.

## 3. Market-data coverage and covariance quality

The 13 previously unresolved symbols had four distinct causes:

1. nominal suffix wrong (IBIS2/FWB were sent to `.DE` Yahoo suffixes that do not
   exist; `.F`/`.XETRA` are correct): C67, RME, AE9, TSFA, M1Z, 2VZ, LE6N;
2. eToro "regular trading hours" pseudo-suffixes (`MU.RTH`, `SNDK.RTH`) that
   Yahoo rejects;
3. currency-tagged symbols (`AVGO.EUR`) treated literally;
4. genuine non-tradable/delisted instruments (NOVATEK `NVTKL.L`).

Provider API keys are redacted from the `source_url` provenance stored in market data, so report artifacts never contain credentials. Fixes: venue-suffix map, `.RTH` stripping, currency-suffix resolution to the
domestic venue, EODHD fallback with venue suffixes, query2 retry, end-of-day
`period2`. Current coverage is 66/69 distinct holdings (~93% of priceable NAV);
the three remaining are the delisted NOVATEK stub and two exotic German venues
without a fetchable series, reported per instrument with attempts.

The 14-observation correlation coverage was **not** a complete-case bug in the
correlation code: the panel already forward-fills per asset. It was caused by
requiring every asset to share one common sample, so wrong-currency/failed or
short backfilled series truncated the whole portfolio. Correlation and
covariance now use **pairwise** complete-case samples: each asset pair uses only
the periods both series report, short-history instruments stay in the
pairwise table without entering the covariance on a handful of points, the
effective sample is reported as a pair-count distribution rather than a single
all-asset number, and covariance publication requires combined coverage on the
original weight basis (pre-existing and covariance exclusions are not tested
independently). Real portfolio: 120 effective monthly observations (vs 14),
PSD covariance over the eligible assets with ~91% combined weight coverage.

## Limitations

- Prices are public provider adjusted closes, not the broker's own historical
  ledger; performance is a reconstruction, not an investor statement.
- NOVATEK is delisted and unsanctioned-suspended; its market value is stale.
- The covariance quality improvements are validated by code/tests and coverage
  disclosure; statistical acceptance on the real portfolio continues in 7.1.3C–E.
