# Milestone 7.5.3 WP9–WP12 — Management execution, credibility, governance, capital allocation and red flags

Mode: **RECOMPUTE + cached public filing replay**; **0 AI / €0**.
Machine-readable: `m7_5_3_management_execution.json` (`m7_5_3_management_execution.py`).

## WP9 — Promise ledger and credibility

Corrections from implausible prior results (investigated, not threshold-tuned):
1. Latest revised target now drives headline hit/forward guidance while original target is retained
   and evaluated separately (`original_hit`, `latest_hit`, `original_achieved`).
2. Strict range containment remains in `within_range`, but favourable beats (revenue/margin/FCF above
   range, or cost below range) count as `achieved`/`met`; distance from range and midpoint distance
   are reported separately.
3. Implausible magnitude comparisons (>5x for absolute currency millions, e.g. 4,000 vs 27,558, or
   1,900 vs 28,263) are excluded as scale/period mismatches instead of being rewarded as beats.
4. Contribution/impact/FX annotation observations are no longer evaluated as standalone targets;
   tables labelled "Prior guidance" are not forward commitments; duplicate revisions count once.
5. Range width is exposed; ranges >100% of midpoint receive half weight in the sharpness-adjusted
   credibility; credibility is withheld below 3 evaluated comparable commitments.

| Company / model | Disclosures | Commitments | Evaluated | Latest hits | Original hits | Credibility | Range-width note |
|---|---:|---:|---:|---:|---:|---:|---|
| NFLX (streaming) | 12 | 53 | 8 | 6 (75%) | 6 | 0.700 | reported |
| ADBE (subscription software) | 13 | 85 | 6 | 5 (83%) | 4 (67%) | 0.500 | reported; original FY2024 scale mismatch excluded |
| ASML (semiconductor equipment) | 36 | 58 | 5 | 4 (80%) | 5 | 0.714 | reported; quarterly misperiods excluded |

Hits/misses include range containment, favourable beats, distance from range, midpoint relative
distance and revision counts in the JSON. Execution failures are attributed only where no external
shock is recorded; incompatible periods/currencies/basis/definitions are refused. With 5–8 evaluated
commitments per company, these are evidence reconstructions, not authoritative management scores.

## WP10 — Governance / management evidence acquisition

Offline replay of cached SEC DEF 14A/10-K/20-F/8-K evidence for six issuers recovered auditor,
executive turnover, related-party transactions, litigation, independent-director percentage,
compensation and some accounting-integrity observations (ADBE independent directors 91%; JPM/O/NFLX
turnover and accounting categories covered; XOM 10-K disclosures). Coverage of the six category flags
is **18 / 36 = 50.0%**: insider transactions, pledging and several accounting-integrity flags remain
unavailable because Form 4/ownership disclosures were not acquired and some proxies lack parseable
categorical text. Missing evidence remains **unknown**, never clean or good management.

## WP11 — Capital allocation intelligence

New production module `invest.analysis.capital_allocation.analyze_capital_allocation` produces a
multi-year table (revenue, OCF, FCF, capex, R&D, buybacks, dividends, SBC, debt/cash, shares,
invested capital, ROIC, incremental ROIC, cash conversion, capital intensity), share-count evolution
separating gross buybacks from net dilution, acquisition analysis when structured facts exist, and
balanced observations without an aggregate score.

| Company | Periods | Latest ROIC | Incremental ROIC (median) | Buybacks/SBC | Key limitation |
|---|---:|---:|---:|---:|---|
| NFLX | 5 | 38.4% | 108.6% | 11.25x | dividends absent; content liabilities absent; acquisition facts absent |
| ADBE | 5 | 63.2% | n/a | 5.50x | latest-period capex/R&D incomplete; dividends absent |
| ASML | 5 | 101.1% | 34.1% | 29.67x | dividends absent; acquisition facts absent |
| TSM | 5 | 49.9% | 52.0% | n/a | several allocation buckets missing in history |

Missing categories are never inferred as zero; gross repurchase shares/average repurchase price are
not fabricated. Acquisition consideration/goodwill/impairment requires structured facts and is
reported as unavailable otherwise.

## WP12 — Red-flag integration

Extended `context_builder.attach_redflags_to_analysis` to pass governance, structured guidance and
capital-allocation intelligence into the existing `invest.redflags` payload. The isolated
`management_redflags` stage now replays cached governance evidence and capital intelligence.

| Company | Baseline findings | Enhanced findings | Status movement (baseline → enhanced) |
|---|---:|---:|---|
| NFLX | 35 | 35 | clear 12→17, unknown 22→16, informational 1→2 |
| ADBE | 39 | 39 | clear 13→17, unknown 25→19, informational 1→2, warning 0→1 |
| ASML | 38 | 38 | clear 15→18, unknown 22→18, informational 1→2 |
| XOM | 38 | 38 | clear 10→11, unknown 26→22, warning 1→3, informational 1→2 |
| JPM | 35 | 35 | clear 7→10, unknown 24→20 |

No new competing red-flag engine was introduced. Previously unknown diagnostics became evaluable
with evidence; severity/confidence/lifecycle/eligibility semantics preserved. No arbitrary valuation
haircuts or double penalties were added; concerns feed valuation only through existing evidence/
mechanism/eligibility policies.
