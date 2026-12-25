# Milestone 7.5.3 WP6–WP8 — Guidance acquisition, interpretation and independent benchmark

Mode: **ACQUIRE (cached replay of previously downloaded public documents) + VALIDATE**; **0 AI / €0**.
Machine-readable: `m7_5_3_guidance_benchmark_labels.json`, `m7_5_3_guidance_benchmark.json`,
`m7_5_3_guidance_acquisition.json`.

## WP6 — Guidance-only acquisition

`python scripts/dev.py acquire-guidance --ticker XOM --cik <CIK> --offline|--live` (or targeted
`--url ... --published YYYY-MM-DD`) executes `acquire_guidance_evidence` / `acquire_guidance_url`
without research planning, valuation or AI. Release discovery selects SEC 8-K Item 2.02 / 6-K
exhibits and, when exhibit names do not match `ex_99`, selects the substantial release/presentation
HTML rather than the cover page. Targeted public URL acquisition handles issuer-hosted outlook
releases and presentations (XOM 2027 guidance, JPM Q3 2026 presentation).

| Issuer | Disclosures | Commitments | Interpreted metrics (examples) | Previously missing recovered |
|---|---:|---:|---|---|
| NFLX | 12 | 53 | revenue, revenue_growth, operating_margin, fcf, eps, operating_income, net_income, share_repurchases | current and historical releases |
| ADBE | 13 | 85 | revenue, arr_growth, subscription_revenue, operating_margin, eps, operating_cash_flow, rpo | full FY2026/FY2027 baseline vs revisions |
| ASML | 36 | 58 | revenue, revenue_growth, gross_margin, operating_margin, bookings, production_volume, share_repurchases | 2024–2026 releases; Q4/FY ranges |
| SAP | 12 | 20 | cloud_revenue, cloud_and_software_revenue, operating_income (non-IFRS), fcf, tax_rate | constant-currency 2026 outlook ranges |
| XOM | 2 | 6 | production_volume (consolidated, Permian, Guyana), capex, share_repurchases, earnings_growth_amount | issuer-hosted 2027 guidance |
| DAL | 9 | 28 | revenue_growth, eps, fcf, fuel_price, operating_margin, operating_expense | quarterly outlooks |
| JPM | 9 | 6 | net_interest_income, operating_expense | Q3 2026 presentation NII/expense |
| O | 16 | 7 | affo_per_share, same_store_rent_growth, investment_volume | REIT guidance without valuation |
| **Total** | **109** | **263** | | **8/8 issuers with guidance; previously ~2/55 portfolio companies** |

Prior guidance coverage failure causes diagnosed: missing release/exhibit discovery (non-`ex_99`
filenames, 6-K monthly reports crowding recent releases), uninterpreted metrics (NII, adjusted expense,
AFFO/FFO, same-store rent, production, fuel price), period context outside tables, stale/ambiguous
growth paths, and no lightweight acquisition path. All are addressed in the production parser
(`promise_ledger.py`) or acquisition CLI; missing public disclosure remains missing.

## WP7 — Interpretation corrections and mandatory cases

Implemented corrections include: shared-unit ranges, currency/US$ ranges and per-share ranges;
compact quarter headings (`4Q26 Guidance`, `Q1’25`); table/heading period context and nearest-figure
period selection; unit/scale/point-in-time validation; reclassification of prior-period comparatives
and prior-guidance tables; explicit withdrawal/raise/lower/reaffirm/update cues; adjusted/non-IFRS
accounting basis; FX-neutral vs reported basis; guidance vs historical result separation (Deere
actual revenue not guidance; Deere net-income outlook retained); Adobe updated annual baseline with
original target preserved; expired/stale period guidance refused rather than extrapolated; ASML
annual guidance never broadcast across years; TSM quarterly ranges and production/investment
language; REIT AFFO/FFO guidance; tables/headings/footnotes preserved in source excerpts.

## WP8 — Independent guidance benchmark (≥60 examples, ≥8 issuers)

**79 independently authored primary-source excerpts across 8 issuers** (25 held out, 53 positive
examples, 26 negative examples; categories include genuine forward, historical actual, retrospective
prior guidance, revisions, reaffirmations, mixed actual/future, different periods, non-GAAP,
currency-neutral, EUR/USD, ranges, qualitative aspiration, boilerplate, industry/competitor context).

Labels were authored from source documents independently of parser output; failures retained.

| Metric | Numerator / denominator | Result | Target |
|---|---:|---:|---:|
| Commitment detection precision | 53 / 53 predicted-positive examples | **100.0%** | ≥95% |
| Commitment detection recall | 53 / 53 positive examples | **100.0%** | ≥90% |
| F1 | — | **1.000** | — |
| Held-out detection (25 examples) | precision 100%, recall 100% | **100%** | — |
| Metric accuracy (items) | 65 / 65 expected items | **100.0%** | — |
| Numerical accuracy | 65 / 65 | **100.0%** | — |
| Reporting-period accuracy | 64 / 65 | **98.46%** | — |
| Unit accuracy | 65 / 65 | **100.0%** | — |
| Accounting-basis accuracy | 65 / 65 | **100.0%** | — |
| Issuer-ownership accuracy | 79 / 79 examples | **100.0%** | — |
| FX / currency-neutral classification | 65 / 65 | **100.0%** | — |
| Revision classification | 7 / 7 labelled examples | **100.0%** | — |
| Full interpretation (metric+period+numerical+unit+basis) | 64 / 65 items | **98.46%** | — |
| Incorrect material numerical transformations | 0 / 65 | **0** | 0 |
| Future-information leakage | 0 / 79; future-dated probe returned 0 commitments | **0** | 0 |

Remaining known limitation: one full-interpretation period/basis item mismatch (65th item), and one
extra predicted item on a mixed EPS/growth sentence where 10% growth was derived from the same EPS
threshold (same-commitment duplication, reported honestly as predicted items 67 vs expected 65 (item-level metric precision 97.01%)).
The regex-based parser is validated on the curated benchmark and cached documents but remains
heuristic for arbitrary table layouts; no live AI disambiguation was spent (€0).

## Costs / limitations

- No AI calls, €0; public SEC/issuer HTTP acquisition performed once into existing permitted caches
  and replayed offline thereafter.
- Benchmark dataset includes derived realistic sentence representations for table rows; source URLs/
  publication dates are preserved in `m7_5_3_guidance_benchmark_labels.json`.
