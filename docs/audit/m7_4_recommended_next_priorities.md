# Milestone 7.4 — Recommended next priorities (WP18)

These priorities follow the actual integrated portfolio results (offline, as of 2026-12-25), not
theoretical completeness. No backlog item was implemented during 7.4.

## What the portfolio results show

- **Company research coverage is the dominant blocker.** 31 of 55 research-eligible issuers have
  no current company analysis; primary missing-coverage root causes cover 94.21% of accounting
  NAV, led by `missing_company_research` (42 issuers, 64.37% NAV).
- **Where research exists, publishable valuation is still absent.** 0 of 67 assessed rows have a
  publishable point-estimate valuation in this offline run; company-specific expected return
  covers only 8 issuers (13.91% of research-eligible NAV, 6.91% of covered expected-return weight).
  Generic fallback accounts for 93.09% of covered expected-return weight, so valuation-driven
  optimization is `ineligible` and the active recommendation is correctly withheld
  (`insufficient_company_specific_research`).
- **The next-largest evidence gaps are analytical, not just missing acquisitions:**
  - `insufficient_management_evidence`: 16 issuers, 13.54% NAV (statements-only/partial analyses);
  - `unsupported_specialized_methodology`: 5 issuers, 5.02% NAV;
  - `unresolved_claims`: 1 issuer, 4.97% NAV;
  - `unavailable_external_provider`: 2 issuers, 4.78% NAV;
  - `material_red_flags`: 1 issuer, 1.53% NAV (purchase gate correctly blocks automatic increase/open);
  - remaining 5.79% of NAV is cash.
- **Cost/runtime are not the constraint.** The full estimated auto-depth research plan costs
  ≈€3.62 (662 provider requests, 355 AI calls, 2.3M tokens; deterministic estimate), and the whole
  offline integrated analysis runs in ~4.3 s on the real book. Zero live spend was needed for
  7.4's integration acceptance.

## Recommended order for the next milestone

1. **Complete company research for material uncached issuers** (starting with the 31 missing
   research-eligible issuers, prioritised by NAV/risk/decision impact). Execute incrementally
   with the deterministic budget cap, resumable state and cached reuse already implemented in
   `research_orchestration.py`; validate live research quality on a single-role recorded set before
   scaling, and reuse the plan/estimate-only workflow.
2. **Management evidence and guidance precision** for the 16 statements-only/partial issuers
   (13.54% NAV): acquisition/extraction of management commentary, guidance history and credible
   commitments; target the `insufficient_management_evidence` root cause.
3. **Economic peer acquisition and cross-company reuse**: populate peer sets needed for relative
   valuation and competitive-position evidence; reuse peer research across issuers and avoid
   duplicate acquisition (the identity/cache contract is ready for this).
4. **Industry-specific financial models / specialized methodology support** for the 5 issuers
   (5.02% NAV): banks, REITs, insurers, commodity/utility/high-growth archetypes where the generic
   FCFF path is not publishable; preserve explicit refusals where inputs are missing rather than
   forcing a dense model.
5. **Fund look-through** for the `other` asset-class sleeve (≈21.6% of NAV in the current book):
   decompose funds/ETFs to economic issuer/factor exposure so coverage and risk include the
   underlying holdings without double counting and with correct NAV/identity treatment.
6. **News, geopolitical and provider-entitlement acquisition** for `unavailable_external_provider`
   (4.78% NAV) and time-sensitive risks (rates/commodity/currency stress unresolved exposures are
   reported; closing them improves stress usefulness); scope entitlements to measured gaps, not
   open-ended subscriptions.
7. **More efficient research orchestration** as a cost/quality multiplier: reuse the new
   selective invalidation, progressive depth `auto`, exact/fuzzy identity matching and budget caps;
   measure incremental NAV coverage and publishable-valuation coverage per euro (not just research
   availability), and keep recorded responses for replay.

## Staged first tranche (suggested)

- Start with the highest-priority missing issuers whose addition moves NAV research coverage most
  and can reach a publishable valuation; run plan/estimate-only first, then a bounded live
  batch (budget cap, per-role evidence capture, recorded cache) and replay offline.
- Track both:
  1. **research availability** coverage (currently 44.98% of research-eligible NAV from cache;
     full plan targets 100% availability), and
  2. **publishable valuation / company-specific expected-return** coverage (currently 0 publishable
     valuations; 13.91% of research-eligible NAV for company-specific expected return) — the
     metric that actually unlocks valuation-driven optimization.
- Do not treat research availability as valuation publishability; do not fabricate missing
  evidence; keep unknown tax, restricted assets and insufficient-research withholding as hard
  gates.

## Explicit non-goals for 7.4 (unchanged)

No implementation of the backlog above during 7.4; no merge to `main`; no broker execution or
subscription purchase; no deletion of recorded caches/evidence.
