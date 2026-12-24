# Milestone 7.2G.1 — blind holdout selection (frozen before run)

Implementation fingerprint at freeze: sha256 `5b66c10c05b424b9ddfdbed32bab14f96545b8a4c9833ec076a2f0956c9e5617`
(git_head `68d82bd0618f9fa55aece8045e3f9f9d696bfb4c`), recorded in
`docs/audit/m7_2g1_holdout_fingerprint.json`.

These companies were chosen AFTER the implementation was frozen and were NOT used to discover or repair any
classification/accounting defect. They are genuinely unseen by the project (not in any prior case set:
XOM, DAL, TSMC, Ferrari, Salesforce, AAPL, ASML, MSFT, NVDA, ADBE, NFLX, CAT, JPM, CNQ, KO, MCD, LLY, MELI).

| Ticker | Company | Category | Why |
|---|---|---|---|
| HON | Honeywell | Multi-segment industrial | Segments (aerospace, building tech, performance materials, energy & sustainability) - tests reconciliation and industrial_equipment canonical archetype |
| MET | MetLife | Financial / insurer | Tests insurer specialized path and refusal integrity |
| SAP | SAP SE | Non-US (Germany, ADR) | Non-US issuer; software_saas canonical; 20-F style reporting |
| MA | Mastercard | Unusual business economics | Payment network: high-margin network effects, not a generic manufacturer/retailer |
| EOG | EOG Resources | Commodity producer | Tests price/volume commodity transmission and commodity_producer archetype |

Depth: standard (the acceptance depth). Shared warm cache `.cache/invest/analyze`; cutoff
`--as-of 2026-12-20T00:00:00Z`.

Rule: the implementation must not be modified during blind evaluation. If a defect is found, the ORIGINAL
results are preserved first (this file + the JSON), then repaired and the repair documented separately.
