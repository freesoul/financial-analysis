# Milestone 7.5 Phase C — Research evidence recovery and comparative intelligence

Offline, zero-AI validation against the recorded research cache and the authoritative stored
portfolio snapshot. No network or AI calls were made. Figures are aggregate counts/NAV shares;
issuer-level matrices remain in the private local artifact.

## WP7 — Financial statement and accounting completeness

### Finding
- 16 of the 24 compatible cached company documents are `statements_only` records. They contain
  multi-year `financial_package.company_inputs.history`/`actuals`/`facts` but no full research or
  valuation block.
- The portfolio assessment only read `research.financial_position.metrics`; statements-only
  documents were therefore reported as `financial_statement_availability=unavailable` even though
  the financial statements were already present in the cache.

### Implemented correction (generic)
- `security_assessment._financial_performance_component` now recovers financial-statement evidence
  from `financial_package.company_inputs` in priority order: research metrics, latest history
  period merged with facts/actuals, preserving:
  - statement evidence only (never a fabricated forecast/valuation/expected return),
  - available vs partial based on multi-period history and core-metric presence,
  - missing core metrics explicitly (nondisclosure is never converted to zero),
  - claim-status buckets (`verified`, `verified_zero`, `missing_unresolved`,
    `unavailable_assumed_zero`, etc.) alongside the WP5 bounded-claim distinction,
  - `analysis_mode` provenance (`statements_only`) and an explicit limitation note.
- No forecast/valuation or eligibility gates were loosened. Statements-only documents still have
  no publishable valuation or company-specific expected return.

### Result
- Financial-statement availability: **8 → 24 issuers** (8 full research + 16 statements-only).
- Share of total NAV: **27.92%** (44.98% of company-research-eligible NAV), up from the 8 full
  documents only.
- `research_availability` remains honestly `partial` for statements-only issuers; publishable
  valuations remain 0.

## WP10 — Economic peers and comparative intelligence

### Finding
- The full cached research documents already contain `peers` baskets, candidate discovery,
  peer financial observations (revenue, margins, reinvestment, valuation multiples) and
  adequacy flags, but the security assessment never surfaced them. Coverage reported
  `peer_availability=unknown` for every company-research-eligible issuer (0 known).

### Implemented correction (generic)
- Added `security_assessment._peers_component`, exposed as `components.peer_availability`:
  - counts distinct included peers that carry usable financial observations (`revenue_m` and
    `operating_margin`),
  - `economic_financial_comparison_available` requires at least two such peers (sufficient for
    operating analysis),
  - `relative_valuation_adequate` / `adequate_relative_valuation_baskets` preserve the existing
    basket adequacy minimum (not lowered; three usable peers remains the relative-valuation gate),
  - per-basket included/useful counts, refusal reasons and discovery method are preserved.
- Coverage now resolves `peer_availability` from this component instead of leaving it unknown.

### Result
- On the 8 full cached analyses: peer availability **8 available (14.37% total NAV)**; the 16
  statements-only documents report peer availability unavailable (13.55% NAV) and the 31 issuers
  without current research remain explicitly unknown (34.16% NAV) rather than falsely unavailable.
- Peer basket financial comparison is now visible independently of relative-valuation eligibility,
  so a two-peer operating comparison is useful evidence without lowering the three-peer
  relative-valuation safeguard.

## WP6 / WP8 / WP9 / WP11 / WP12 — Investigation outcomes

### WP6 — Active investigation loop
- Reviewed the existing research plan/cache diagnostics: all company-research-eligible issuers
  have resolved identity; cached analyses are matched point-in-time with explicit refusal reasons;
  non-compatible/legacy records are not silently reused.
- No duplicate acquisition or paid research was performed. The deterministic stopping reasons
  remain explicit in the plan/cache diagnostics.
- Next deterministic acquisition stage is prioritized in the Phase D baseline: use cached
  documents and existing primary-filing caches before any new provider call or AI call.

### WP8 — Operating economics and business-driven forecasts
- Existing `operating_drivers` (extraction, proposal, application) and
  `economic_validation` (history anchors, mechanism justification, validation failures) machinery
  is present and preserves the historical-extrapolation baseline and safeguards.
- The recorded full cached documents predate/serialize driver attribution differently and cannot
  support an isolated business-driven re-forecast without re-running research; none was
  fabricated. No unsupported driver decomposition was forced. Isolated offline recalculation on
  recorded driver inputs remains an explicit next step rather than an unverified claim.

### WP9 — Management evidence and guidance precision
- Management evidence coverage remains 8 of 55 eligible issuers (14.37% total NAV, matching the
  full cached analyses); guidance coverage is available for 2 issuers (6.72% NAV).
- No manually verified labelled guidance sample exists in the repository; no paid AI calls were
  made to create one. No guidance parser semantic defect was modified without that validation
  evidence. The existing parser/ledger and precision/recall measurement gaps are documented as a
  remaining limitation rather than replaced by a fabricated accuracy figure.

### WP11 — News and material developments
- Cached full analyses contain `news_and_material_developments` items and claims, but they are not
  yet mapped into a portfolio-level material-development coverage stage; this remains a limitation.
- No original dated sources for the Netflix/WBD case are present in recorded evidence, so no
  conclusion was asserted and no exceptional-item normalized-earnings adjustment was invented.

### WP12 — Dependency intelligence and valuation transmission
- Dependency coverage remains available for the 8 full analyses (14.37% NAV): accepted/quantified/
  qualitative edges, compiled active quantitative dependencies and dependency summary are surfaced
  in `components.economic_exposure`; disclosed sensitivities and dependency value impacts remain in
  the analysis evidence.
- The existing Brent producer/consumer regression case is preserved (`scripts/run-tests.sh`).
- No new numerical coefficient was manufactured to increase coverage; dependency transmission to
  valuation was not re-run in this offline phase.

## Isolated tests added
- `tests/portfolio/test_m7_5_integration.py::ResearchEvidenceRecoveryTests`
  - statements-only cache recovers financial statement metrics, period count, claim-status
    buckets, and does not create a valuation/expected return;
  - coverage reflects `financial_statement_availability=available` and
    `research_availability=partial`;
  - peer financial comparison with two peers is surfaced while relative-valuation adequacy stays
    false; a single peer stays `partial`.

## Verification
- `PYTHONPATH=src python -m unittest tests.portfolio.test_m7_5_integration` — 14 tests OK.
- Full offline regression `scripts/run-tests.sh -j 8` — 154 modules OK.
- Offline integrated rebuild (`as_of=2026-12-25`, frozen snapshot + recorded cache, zero
  network/AI calls): denominators and risk audit reconcile; company-specific expected returns 0;
  financial statement coverage 8 → 24 issuers; peer coverage now explicit.

## Remaining limitations
- 31 of 55 company-research-eligible issuers still have no current compatible company research
  (34.16% of total NAV); 7 unresolved-claims and 1 provider-unavailable issuer remain.
- Management evidence, guidance precision, news/material-development mapping and operating-driver
  forecast attribution need recorded-evidence or bounded live work not undertaken here.
- Issuer identity duplication across broker name-only and ticker rows remains visible but unmerged.
