# Analysis run status

> **ATTENTION — this run did not complete cleanly.** Failures and degradations are listed below before any analysis.

## ❌ Failed tickers
- **STLA**: ValidationError: STLA: generic analyze requires positive historical revenue and operating income; loss-making turnaround path is refused without explicit financing/turnaround evidence


# Consolidated Investment Research Comparison

| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|

**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication.



## Shared-factor reuse verification

- Companies analyzed: 
- Companies with shared-factor registry: 0; common registry factor IDs: 0
- Shared scenario factor paths common to 0 companies: none
- Quantitative edge factor reuse across companies: none
- Verification note: Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies.
## Run errors
[
  {
    "ticker": "STLA",
    "error": "ValidationError: STLA: generic analyze requires positive historical revenue and operating income; loss-making turnaround path is refused without explicit financing/turnaround evidence"
  }
]
