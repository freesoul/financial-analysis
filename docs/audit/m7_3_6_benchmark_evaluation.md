# Milestone 7.3.6 — Production output evaluation against the independent benchmark

Frozen commit: `63ee39c7c7ad9d6f866e91e384558354d4d2901f` · cutoff 2026-12-20 · quick production runs for all 8 benchmark companies (NFLX/ADBE also evaluated at standard/deep in the depth report). Benchmark record: `m7_3_6_research_benchmark.json` (8b28069beab4dbb2ac96911e06af197db5ffd563c43aa3424d3ce2064b62921f).

| Company | Run | Archetype / canonical | Segments | Geo | Guidance | Drivers | Dep. stmt/val | News verified | Report |
|---|---|---|---|---|---|---:|---|---:|---|
| NFLX | complete | Subscription video streaming platform / media_streaming | consolidated | True | 10 | 9 | 1/1 | 3 | 25 |
| ADBE | complete | Subscription-led application software provider / software_saas | consolidated | True | 44 | 3 | 1/1 | 3 | 25 |
| XOM | complete | operating company / industrial_equipment | consolidated | False | 0 | 1 | 1/1 | 0 | 25 |
| DAL | complete | Network airline with an integrated fuel refinery / commodity_producer | consolidated | False | 0 | 2 | 0/2 | 0 | 25 |
| ASML | complete | Semiconductor-sector product company / industrial_equipment | consolidated | True | 1 | 2 | 1/1 | 0 | 25 |
| JPM | partial | bank / other | consolidated | False | 0 | 1 | 0/0 | 3 | 25 |
| O | failed | None / None | - | - | - | - | -/- | - | none |
| SAP | complete | Application software company / software_saas | consolidated | False | 0 | 0 | 2/2 | 3 | 25 |

## Company-level matches and gaps

### NFLX

**Matched / recovered:**
- Single streaming reportable segment; FY2025 revenue 45,183m; geography 100% (North America 44.2%, EMEA 32.1%, Latin America 11.9%, Asia Pacific 11.8%); FY2026 guidance range 50.7-51.7B and 32.6% margin recovered at deep; content additions/amortization/liabilities/assets acquired; 3 verified news events quick / 10 deep; USD dependency transmits.
**Gaps / failures (as observed; frozen implementation not changed):**
- Paid memberships/ARM are not recovered (benchmark marks not recoverable / not disclosed).
- Content FCFF bridge refuses (no independent cash-paid tag; D&A basis mismatch) — reported honestly.
- Some noisy/non-target guidance commitments (e.g. negative operating margin -1.2%, FX-neutral revenue 12.9B) remain.
- Driver forecast applies a constant 13% growth path from structured guidance.

### ADBE

**Matched / recovered:**
- Digital Media 17,649m / Digital Experience 5,864m / Publishing 256m; geography 100% FY2025; software determination (no capitalized software reported, R&D expensed, RPO 23.36B); FY2026 revenue 26.50-26.60B, FY2027 27.90-28.10B and segment subscription ranges recovered at quick; 11.7% then 5.46% extrapolated driver path; 3 verified news events quick.
**Gaps / failures (as observed; frozen implementation not changed):**
- Standard/deep guidance history regresses to 1 OCF commitment and 0 verified news because an upfront 8-K exhibit satisfies the guidance gap and its kind is not treated as an accessible news primary.
- SOTP achieved only at deep; quick/standard remain consolidated despite segment revenue.
- Quick guidance credibility withheld (0/29 evaluated).

### XOM

**Matched / recovered:**
- Statements and capex/revenue drivers acquired; at least one quantitative dependency transmits to statements and valuation; 25-section report with honest refusals.
**Gaps / failures (as observed; frozen implementation not changed):**
- Archetype resolves industrial_equipment rather than commodity producer/oil & gas; commodity template not engaged.
- Segments are statement revenue components (Sales & other operating revenue, Income from equity affiliates, Other revenue), not business segments; SOTP refused.
- No geography shares, guidance, news or company-specific production/reserve/realized-price KPIs extracted at quick.

### DAL

**Matched / recovered:**
- Load factor KPI extracted alongside revenue/capex; news/queries bounded; dependency effects reach valuation (2); 25-section report.
**Gaps / failures (as observed; frozen implementation not changed):**
- Canonical archetype mislabeled commodity_producer despite network airline description; airline-specific ASM/RPM/yield/fuel/guidance not extracted.
- No segments, geography, guidance or verified news extracted at quick.

### ASML

**Matched / recovered:**
- Inline facts acquired (28 records), geography group identified with 9 members, quantitative semiconductor-utilization dependency transmits to statements and valuation; guided revenue commitment captured; 25-section report.
**Gaps / failures (as observed; frozen implementation not changed):**
- Geography coverage only 12.5% (US + Rest of Asia) because two-letter country codes JP/KR/SG/TW/CN/NL are not canonicalized.
- Segmentation consolidated as single_business even though inline segment group was unreconciled; no business segment mix.
- Single annual guidance value broadcast as 34.7% growth across all 7 forecast years.
- No verified news; canonical archetype industrial_equipment rather than semiconductor equipment.

### JPM

**Matched / recovered:**
- Bank archetype at descriptive level; formal quantitative guidance correctly absent/refused (benchmark says no formal guidance); 3 verified news events; 25-section report partial status.
**Gaps / failures (as observed; frozen implementation not changed):**
- Canonical archetype resolves other instead of bank; bank-specific NIM/CET1/credit metrics not extracted at quick.
- No business segments/geography extracted; no dependency transmits; status partial with missing data.

### O

**Gaps / failures (as observed; frozen implementation not changed):**
- Analysis crashes with KeyError: affo_multiple (same REIT failure as blind holdout VICI); no report produced.

### SAP

**Matched / recovered:**
- Software subscription archetype recognized (software_saas); dependencies transmit to statements and valuation (2); 3 verified news events; 25-section complete report.
**Gaps / failures (as observed; frozen implementation not changed):**
- No segments, geography, guidance or company-specific cloud/CCB/ARR metrics extracted from 20-F/6-K evidence at quick; drivers 0.
- IFRS/foreign-private-issuer XBRL/text coverage remains limited beyond inline annual extraction.

## Cross-company conclusions
- Source-grounded extraction and honest refusal generally worked: 6/8 benchmark companies produced complete reports, 1 partial (JPM), 1 failed (REIT O).
- The benchmark revealed genuine gaps in non-streaming/software archetypes (energy, airline, bank, semiconductor canonical labels and KPIs), foreign-private-issuer disclosures, geography ISO-code canonicalization, segment-name reconciliation, and REIT valuation crash handling.
- Guidance and news quality remain sensitive to which evidence kinds an initial research request acquires; quick vs standard/deep can differ non-monotonically for ADBE.
- These findings are recorded as acceptance limitations/failures; no post-freeze production changes were made.

