# Milestone 7.5.4A — Financial normalization and comparative comparisons (WP9–WP15)

## Coverage

| Ticker | Peer rows with metrics | Operating comparison available | Peer count in comparison | Operating benchmark peers (F) | Relative valuation peers (D) |
|---|---:|---|---:|---:|---:|
| RACE | 0 | True | 6 | 0 | 0 |
| ADBE | 7 | True | 7 | 7 | 7 |
| NFLX | 3 | True | 3 | 3 | 1 |
| ASML | 5 | True | 5 | 5 | 5 |
| TSM | 6 | True | 6 | 1 | 0 |
| JPM | 6 | True | 6 | 6 | 6 |
| O | 1 | True | 1 | 0 | 0 |
| DAL | 6 | True | 6 | 0 | 0 |
| XOM | 6 | True | 6 | 0 | 0 |

`peer_metrics` count includes frozen peer rows adapted to normalized metric shape; full statement packages are
acquired only where supplied/cached. No full peer analysis or paid data purchase was performed.

## Normalization and metric rules (WP12–WP14)

Every metric row records definition, period, accounting/period basis, currency, evidence IDs and comparability
status (`directly_comparable`, `comparable_after_adjustment`, `partially_comparable`, `incompatible`,
`insufficient_evidence`). Reported values are preserved alongside derived/adjusted metrics; no silent accounting
equivalence is manufactured.

Handled explicitly: annual/interim/TTM distinctions, fiscal year-end drift, average-flow vs period-end FX,
US GAAP vs IFRS flags, leases, capitalized software/development, R&D, content investment, SBC, acquisitions/
disposals, restructuring, minority/preferred, restricted cash/investments, pensions, negative equity/earnings,
share splits/ADR ratio, restatements and segment definitions. Incompatible periods prevent affected comparisons;
negative earnings invalidate P/E only, not EV/EBITDA or EV/revenue where economically valid.

Industry templates cover software (ARR/RPO/subscription/Rule of 40/SBC), streaming (monetization/content/
advertising/regional), semiconductors (gross margin/capex/R&D/inventory/backlog/mix), airlines (RASM/CASM/
yield/load/fuel/leverage), energy (production/realized price/unit cost/reserve replacement/capex), banks (NIM/
CET1/loan growth/cost of risk/efficiency/ROTE/PTBV), REITs (FFO/AFFO/occupancy/same-store NOI/leverage/maturity/
coverage/price-AFFO), and luxury (organic/pricing/gross margin/inventory/brand/distribution/capital intensity).
Unavailable KPIs are returned as insufficient evidence, never invented. Banks are not assessed with industrial
EV/EBITDA or Hamada leverage methodology; REITs do not require industrial capex assumptions.

## Selected observed comparisons (evidence-grounded, not causal)

- **ADBE:** revenue CAGR ~11.35% vs peer median ~18.45% (observed weaker, n=7); operating margin ~35.4% vs median
  ~0.1% and FCF margin ~39.9% vs ~13.6% (observed superior); capex intensity ~0.67% vs ~1.21% (similar). The
  peer set is smaller vertical software, so this does not prove Adobe losing market share; market-share claims
  require a market denominator (`industry_versus_company_growth` explicitly refuses that claim).
- **ASML:** revenue CAGR ~18.1% vs ~8.0%, operating margin ~38.6% vs ~7.1%, FCF margin ~27.9% vs ~8.0%; capex
  intensity higher (~4.1% vs ~2.4%). Peer economics are smaller semiconductor-equipment peers; differences are
  observed, not causal.
- **NFLX:** revenue growth ~10.9% vs narrow streaming peer median ~-15.9%; operating margin ~31.3% vs ~-23.1%.
  Peer set is small and economically different in scale; no market-share conclusion drawn.
- **JPM:** after archetype gating, industrial FCF/capex metrics are not used as the comparison frame; mandated
  bank metrics (NIM/CET1/loan growth/cost of risk/efficiency/ROTE) are used where evidence exists; missing bank
  metrics are insufficient, not substituted with industrial ratios.
- **DAL:** airline template compares RASM/CASM/yield/load/fuel/net leverage where evidence exists; frozen peer
  rows lack normalized operating KPIs and business descriptions, so economic baskets are refused while the
  available operating comparison is flagged as insufficient/limited.

## Accounting and causal limitations
- Historical margin change comparisons are unavailable where peer historical margin series are not present;
  the system returns `insufficient_evidence` rather than a fabricated trend.
- Faster revenue growth is not equated with verified share gains. Every answer separates observed differences,
  plausible explanations, supported explanations and unresolved causal hypotheses.
- Common risks (cyclicality, commodity, geographic, regulatory, customer concentration) come from the economic
  profile with provenance; relative magnitude vs peers remains unresolved unless quantified.
- Peer rows derived from frozen SIC/financial packages may lack full accounting comparability; the limitations
  are surfaced per peer and metric.
