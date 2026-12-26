# Milestone 7.5.5 — Remaining research priorities

These priorities are capability/evidence gaps, ordered by their effect on decision-ready research across the research-eligible operating-company universe (47 issuers), not by any single security's weight. They contain no private holdings, issuer weights, balances or account identifiers. No priority is a recommendation to trade.

## Priority 1 — Convert statements-only coverage into full company research (largest gap)

- **Verified state:** 41/47 issuers (87.2%) have usable financial statements, but only 10/47 (21.3%; 46.3% of research-eligible NAV) have full research documents. 34/47 issuers (72.3%) are statements-only and 3/47 (6.4%) have no cached document. Only 5/47 (10.6%; 23.1% of research-eligible NAV) have publishable valuations; 0 are allocation-eligible.
- **Why it matters:** accounting usability is not a business model, management assessment, independent forecast, peer comparison, intrinsic valuation or expected return. Statements-only issuers cannot produce publishable valuation outputs even when their financial statements are complete.
- **Next action:** run the production full-research workflow on the highest-priority statements-only issuers only after evidence prerequisites (business model, management/guidance, peers, forecast, red-flag coverage) are available; verify each stage with offline fixtures before full runs. Do not substitute AI prose for missing primary evidence.

## Priority 2 — Fix claim-bounds packaging/publication gate for otherwise complete full-research issuers

- **Verified state:** 10 full-research issuers have intrinsic valuation outputs, but 5 are withheld as diagnostic/conditional (`point_estimate_refused_unbounded_claims`, `conditional_claim_bridge`, `claim_bounds_validation_incomplete`). Publishable count is 5 (23.1% of research-eligible NAV); 5 diagnostic-only valuations remain. Exact attribution of the earlier frozen report's count of 10 vs current 5 was not isolated in the audit; current verified facts stand.
- **Why it matters:** claim-bounds validation failures block publication even where intrinsic valuation exists, and the resulting loss of coverage is large relative to statements-usable coverage.
- **Next action:** inspect the cached claim structures/bounds packaging for the five withheld full-research documents; repair missing claim-bound fields generically and add regression tests ensuring an unbounded senior claim still refuses publication. Then re-run the offline report and verify whether publishable count rises without weakening safeguards.

## Priority 3 — Keep allocation eligibility rigorously separate from publication; review the one expected-return bound inconsistency

- **Verified state:** 0 allocation-eligible and 0 purchase-eligible. All 5 publishable issuers are blocked by manual review and flags: high-severity adversarial challenges (5), high model uncertainty (2), red-flag coverage insufficient (2), inadequate peer sample (1). This is currently an economically necessary safeguard rather than a routing bug. Expected returns are conditional/price-only with distributions unavailable for all publishable rows; independent verification flagged one conditional expected return above its reported upside bound (both negative), which needs review.
- **Next action:** decide explicitly which safeguards must be satisfied for allocation; fix the bound-ordering/definition defect with a focused test; do not auto-promote manual review or adversarial challenges to clear allocation.

## Priority 4 — Recover international primary evidence for the missing issuers (zero-cost routes first)

- **Verified state:** 3 issuers have no cached document; free attempts failed for distinct reasons: unresolved identity with fuzzy SEC-name collision, ESEF directory/source unavailable or unsupported format, and an SEC filer without financial-statement facts (exempt F-6/12G3-2B style). No paid source was substituted.
- **Next action:** add/verify issuer identity resolution and a direct ESEF/annual-report route with explicit PDF/HTML extraction; record access restrictions distinctly. Only consider paid data if a free route is documented as impossible and the expected value is explicit.

## Priority 5 — Improve guidance, operating KPI and specialist-model input coverage

- **Verified state:** guidance evidence covers 11/47 issuers (23.4%; 30.5% of research-eligible NAV) after free SEC acquisition (from 5 issuers/12.6% NAV), with 24 primary excerpts and 41 structured commitments. Operating KPI presence is only 2/47 issuers (4.3%). Specialist business models (e.g., REIT/bank/insurer) need model-specific inputs; a REIT example showed AFFO/leverage/occupancy can be extracted from primary filings even when generic research is absent.
- **Next action:** extend free guidance acquisition to the remaining SEC-filer statements-only issuers; add structured operating-driver and specialist input extraction (AFFO/FFO, occupancy/tenant concentrations, bank/insurer ratios) before forcing conventional DCF; keep reported and comparable period measures separate.

## Priority 6 — Strengthen financial-statement reconciliation and capital-claim status

- **Verified state:** reconciliation grades: D=38, E=1, none recorded=8; statement_reconciled true=4, false=40, none=3. Weakest capital claims: minority interest missing/unresolved 25/47 and preferred equity missing/unresolved 21/47.
- **Why it matters:** presence of statements substantially overstates reconciliation quality, and missing minority/preferred claims can change equity value materially.
- **Next action:** resolve unexplained reconciliation gaps and minority/preferred/lease/share-count evidence generically before raising valuation-grade claims; document consistent claim-status vocabulary across document modes.

## Priority 7 — Extend quantified dependency mapping and shared-factor coverage beyond the full-research subset

- **Verified state:** quantified dependencies exist for 10/47 issuers (21.3%; 46.3% of research-eligible NAV), concentrated in the full-research subset. Stress scenarios show large unresolved exposure: AI capex contraction 33.4% NAV, oil +50% 28.9%, rates +100bp 38.3%, Taiwan disruption 33.4%, semiconductor -40% 8.9%; global equity -20% computes 18.7% NAV loss, global recession 23.4%, stagflation 14.0%.
- **Next action:** map shared energy, rates, AI-capex and supply-chain channels for statements-only issuers using primary disclosures; preserve zeros for unresolved as "not computable", never as immunity.

## Priority 8 — Repair sector/macro evidence freshness and operating-cycle views

- **Verified state:** US/global macro built from cached FRED series with status `ok_with_stale`; stale series include CPIAUCSL, CPILFESL, INDPRO, PAYEMS, PCEC96, RSAFS, UMCSENT, UNRATE. US headline CPI 3.73% YoY, core 2.93%, unemployment 4.0%, Brent $86.64, HY spread 3.58%, 10y real yield 2.86%. Sector view is a price-only 1-year cached ETF proxy (11 sectors) because the full sector builder lacked live inputs/crashed on a None momentum score; leader is Energy (38.7% 12m vs SPY 6.4%), laggard Consumer Discretionary (-3.4%).
- **Next action:** fix the sector builder robustness (explicit missing-indicator handling), refresh stale macro series within a single cutoff, and add operating/valuation cycle evidence before drawing sector-rotation conclusions. Price momentum alone is insufficient.

## Priority 9 — Classification and event-quality safeguards

- **Verified state:** 4 full-research documents carry an obviously wrong generic "automotive manufacturer" business classification (across semiconductor/technology names); report architecture uses the statement-completeness archetype for methodology, but labels must not leak into peer groups or reporting. Headline follow-up confirms 2 of 5 previously missed Adobe leads from cached primary evidence while 3 Netflix World Cup leads remain insufficient_evidence; verified-material recall remains limited by source routing/access.
- **Next action:** fix generic business-model classification and downstream label display with sector-grounded validation; preserve non-promotion rule for headlines; add bounded source routing for rights/contracts evidence, accepting insufficient_evidence when unavailable.

_Priorities are ordered by expected impact on decision-ready evidence quality; they are not instructions to trade and do not authorize automatic allocation._
