# Milestone 7.5.4B.1 WP14 — sanitized portfolio briefing summary

Offline, deterministic, local-only mapping of researched public events to the stored private portfolio (production `compute_portfolio` with look-through, production event-portfolio aggregation and rendering). AI calls: 0. HTTP calls: 0. No broker refresh, no orders, no cache deletion.

This tracked document contains only percentages, issuer counts and methodological findings. It contains no holdings list, quantities, amounts, account details or weights by issuer. The thorough private report is gitignored under `.cache/audit/`.

## Coverage (explicit denominators)

- Resolved issuers incl. look-through-only rows: 87 (direct resolved issuers: 67; position lots: 122).
- Lots without a base-currency value after FX handling: 0 (0.0%). USD FX was injected from a stored verified FRED EUR/USD observation via the production FX-injection path; without any USD rate, production accounting excludes USD lots from base-currency totals entirely.
- Processed: 7 issuers (9.8708% of NAV); unprocessed: 60 (84.4477%); unavailable: 0 (0%); genuinely unaffected among processed: 1 (2.0636%).
- NAV potentially exposed (material/contextual assessed issuers): 7.8072% — association weight only, never an amount at risk.
- Same-event opposing exposures established: 0.

## Per-event-class association (counts and NAV percentages only)

| Event class | Candidates considered | Direct matched | Indirect-only (partial look-through) | Not held either way | Direct NAV % | Indirect % of NAV |
|---|---:|---:|---:|---:|---:|---:|
| documented Middle East oil supply disruption | 2 | 0 | 0 | 2 | 0% | 0% |
| US semiconductor/quantum export-control interim final rule | 5 | 4 | 0 | 1 | 6.58% | 0.16% |
| software issuer quarterly results and guidance issuance | 1 | 1 | 0 | 0 | 0.38% | 0% |
| European defence contract call-off (artillery ammunition) | 1 | 1 | 0 | 0 | 2.51% | 0% |
| European defence procurement addendum (naval minehunters) | 1 | 1 | 0 | 0 | 0.4% | 0% |
| European common-procurement programme allocation announcement | 0 | 0 | 0 | 0 | 0% | 0% |

## Fund look-through honesty

- Funds in computed coverage: 11; with partial top-holdings: 4; without holdings: 7. Looked-through weight: 4.2993% of fund NAV; underlying exposure rows: 21.
- Classification: partial fact-sheet top-holdings only — NOT a verified complete look-through. Indirect matches were downgraded from verified status, separated from direct exposure, and never added to NAV.

## Methodological findings

- A commodity price observation was kept distinct from an underlying supply event: causal attribution required documented production shut-ins/flow constraints, not a price level.
- An effective export-control rule for four named technology categories was not mapped onto sector neighbours by keyword: one equipment issuer had no direct product match (refused), and others remained unresolved/contextual without product-level mapping.
- A quarterly earnings exhibit was classified as reported results plus guidance issuance, not as a guidance revision, absent a prior-vintage comparison; the pre-existing expectation disagreement was preserved unresolved.
- Defence benefit was credited only on signed contract/call-off and signed procurement-addendum evidence; a programme allocation announcement without a named beneficiary was left unresolved and produced no issuer exposure.
- Funds look-through in stored computed coverage is partial fact-sheet top-holdings for a minority of funds; indirect matches were downgraded from verified status and separated from direct exposure.
- No generic event durations were assigned: explicit effective dates and contractual delivery schedules were used where present, otherwise duration was recorded as unknown.
- Opposing signs on a shared commodity factor were preserved per issuer (producer-beneficial versus fuel-cost-adverse channel) rather than netted at portfolio level.

## Limitations

- Only six researched public events were mapped; most resolved issuers remain unprocessed for event risk (see coverage).
- Partial top-holdings look-through cannot support complete indirect exposure claims; funds without holdings files contribute no underlying mapping.
- Where no stored verified sensitivity bridge existed, only direction/mechanism are reported; magnitudes are refused rather than invented.
- Company analyses were available for only a subset of holdings, limiting offline production event-summary cross-checks to that subset.

## Scenario discipline

- The only scenario size used is an explicitly labelled illustrative Brent +$5/bbl path for 12 months. Company-level annual effects are reported privately only where a stored verified sensitivity bridge activated; in this run: activations with an annual effect = 0, engine revaluations completed = 0. No portfolio loss figure is formed from scenario sensitivities, and no intrinsic-value change is presented as a market-price move.
