# Milestone 7.5.3 WP2–WP5 — Operating research baseline and recovery

Mode: **RECOMPUTE** on frozen evidence + cached primary filings; **0 AI / €0**; no full-company analyses.
Machine-readable: `docs/audit/m7_5_3_operating_economics.json` (`m7_5_3_operating_economics.py`).

## Strict levels (never interchangeable)

1 financial statements acquired · 2 business identified · 3 material products/segments identified ·
4 operating KPIs identified · 5 historical KPI observations acquired · 6 operating economics
understood · 7 drivers linked to financial statements · 8 drivers incorporated into forecasts ·
9 drivers affecting intrinsic valuation.

## Baseline/recomputed across 14 recorded issuers

Scope: NFLX, ADBE, ASML, TSM, DE, NVDA, MSFT, AMZN, GOOG, XOM, DAL, JPM, SAP and REIT O.

| Measure | Result |
|---|---:|
| Issuers with financial statements | 14 / 14 |
| Business identified (archetype) | 13 / 14 (O is statements-only) |
| Material segments identified in structured profile | 3 / 14 |
| Issuers with operating KPIs identified | 12 / 14 |
| Historical KPI observations (validated or partial) | 56 |
| Drivers identified (recomputed) | 35 |
| Issuers with more drivers than frozen stored baseline | 5 |
| Issuers with interpreted guidance commitments | 10 / 14 (265 commitments) |
| Production forecast path available | 4 / 14 (NFLX, ADBE, ASML, TSM) |
| Material intrinsic-value attribution vs historical baseline | 4 / 14 |
| Highest level distribution (1/5/6/9) | 1 / 5 / 4 / 4 |

## What was actually recovered

- Added production cached-filing operating evidence acquisition
  (`invest.analysis.operating_acquisition.acquire_cached_operating_evidence`) that mines relevant
  paragraphs from annual/interim filings already in the permitted per-ticker cache, preserving issuer
  ownership, form, source URL, locator, publication date, report period, currency and cutoff.
- ADBE recovered additional ARR, RPO, price and subscription-revenue concepts from cached filings
  (6 kinds vs 4 frozen); NFLX recovered deferred revenue, FX-neutral growth and streaming revenue
  concepts; JPM recovered deposit growth, credit provisions, tangible book value and revenue drivers;
  DAL recovered load factor/price/customer/capex evidence; SAP recovered backlog/customer/FX-neutral
  evidence.
- Gap that remains material: most companies still have only **one** comparable historical period
  per KPI definition (max comparable periods for a validated definition is generally 1–2). This is
  why pure operating-driver trend forecasts are refused and only combined operating-evidence +
  guidance paths applied. Segment profiles remain weak: only 3 / 14 have structured segment rows.
- NVDA, MSFT, AMZN and GOOG remain at level 5/6: statements and extracted KPI signals exist, but
  definition-compatible historical KPI depth and reconciled link to statements are insufficient.

## Benchmark regression cases (recorded evidence)

| Case | Recovered / preserved result |
|---|---|
| Netflix | Guidance commitments 53; operating margin/FCF/revenue/revenue-growth metrics; FCF and margin beats corrected in credibility. Content-capex implications remain partial (content liabilities absent). |
| Adobe | ARR/RPO/subscription/price drivers; FY2026 updated revenue baseline vs original; FY2027 targets; historical guidance evaluated 6 with 5 latest hits (3 original hits). |
| ASML | Systems/services + RPO/units/capex drivers; FY2026 revenue range €44–45B and gross margin 56%; Q4 2026 €14.2–15.2B / 57%; no seven-year extrapolation of annual guidance. |
| TSM | New acquisition recovered 4Q26 revenue US$52.3–54.3B, gross margin 65–67%, operating margin 56.5–58.5%, and FY2026 revenue growth ~44%; currency preserved; capital budget phrasing not fabricated. |
| XOM / DAL | XOM acquired 2027 outlook: production ~5M boe/d (Permian 2M), capex $28–30B, buybacks $20B, 2030 earnings growth $25B. DAL acquired revenue growth, FY2026 EPS/FCF, fuel price and reaffirmations; opposite fuel/production economics kept distinct. |
| O (REIT) | Statements-only analysis artifact (level 1); guidance-only acquisition recovered AFFO/share, same-store rent growth and investment volume without requiring a full analysis or valuation. |

## Limitations and misses

- Independent accessible-KPI recall ≥80% was **not** established: no independently labelled
  observation-level KPI denominator was created in this pass; 56 observations were recovered, but
  many detailed physical KPIs (e.g. exact paid memberships, paid seats, airline ASM/RPM, ASML China
  exposure, REIT same-property NOI) remain publicly undisclosed or unrecovered.
- Cached filing acquisition depends on existing documents; TSM's annual/interim bodies were not in
  the per-ticker cache before guidance acquisition, so only its newly acquired releases were mined.
- No AI business-model investigation was launched (€0 budget); deterministic classification and
  frozen archetypes are used. New company-specific AI agendas remain a future capability.
- No generic driver trend was fabricated where comparable history was missing.
