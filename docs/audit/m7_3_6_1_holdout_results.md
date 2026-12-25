# Milestone 7.3.6.1 — Holdout results

Cutoff: **2026-12-20** · Branch: `feat/financial-correctness` · Base: `main@78f4f90`.

## A. Previous holdout companies (post-repair regression)

Post-repair evaluations are identified separately from the preserved 7.3.6 first-run/frozen
artifacts. No original failure was deleted or overwritten.

| Company | Original 7.3.6 result | Post-repair result | Evidence |
|---|---|---|---|
| **UNH** | Partial; classified **bank**; segment reconciliation failed; value None | Offline-verified: **managed care / managed_care**; segment identity **4/4** (UnitedHealthcare, Optum Health, Optum Insight, Optum Rx); no live full rerun | Deterministic replay on frozen evidence + `test_m7_3_6_1_correctness`; regression notes file |
| **DE** | Partial; total debt unresolved (stale $32.888B used as bound); valuation None; geo rows omitted; segments failed | **Live partial without crash**: total debt **$61,217M** verified from 15,102 + 5,503 + 40,612 inline components; value **$178.05** diagnostic; geography coverage 81.8%; classification `industrial_equipment`; point estimate refused on remaining unbounded senior claims | `docs/audit/m7_3_6_1_regression_DE.json` (+ report); inline extraction verified from cached 10-K |
| **TSM** | Complete; canonical `other`; US country risk; 5% capex/D&A; value **$149.31** | **Live complete**: **semiconductor foundry / semiconductor_foundry**; country **Taiwan**; capex `[34,33,32,30,28,27]%`; D&A `[23,23.5,24,24,23.5,23]%`; value **$121.41** diagnostic; risk eligible; point estimate not publishable; geography still missing (refused, not zeroed) | `docs/audit/m7_3_6_1_regression_TSM.json` (+ report) |
| **VICI** | Failed: `KeyError: 'affo_multiple'` | Unit-verified named-input refusal path (same repair as O); live REIT rerun pending; issuer-reported FFO/AFFO/NOI inputs required | `test_m7_3_6_1_correctness.ReitAndMethodologyTests`; preserved frozen failure |

## B. Fresh blind holdout selection and freeze record

Selection was made from candidate tickers absent from existing benchmark, audit, fixture and
acceptance artifacts (checked repository-wide for ticker occurrences; candidates with prior
occurrences were rejected). The selected set covers the requested diversity:

| Ticker | Company / listing | Diversity axis | First-run artifact | Implementation/selection status |
|---|---|---|---|---|
| **STLA** | Stellantis N.V. (euronext/US ADR, EUR reporting) | Non-US domestic issuer; capital-intensive automotive | `m7_3_6_1_holdout_STLA.json` / `_report.md` | Frozen selection; first run refused honestly (loss-making turnaround) |
| **FICO** | Fair Isaac Corporation (US) | Unusual revenue/accounting economics (software/analytics, credit scoring) | `m7_3_6_1_holdout_FICO.json` / `_report.md` | Frozen selection; first run completed with economic blocker |
| **RTO** | Rentokil Initial plc (UK ADR, GBP reporting) | Non-US services; capital allocation/accounting mix | `m7_3_6_1_holdout_RTO.json` / `_report.md` | Frozen selection; first run partial with claim/reconciliation refusal |
| **UNP** | Union Pacific Corporation (US) | Capital-intensive operation; misleading sector/risk text | `m7_3_6_1_holdout_UNP.json` / `_report.md`; post-repair `_post_repair.json` | Frozen selection; first run misclassified commodity; post-repair rerun railroad |

**Freeze fingerprint:**

- Base branch/commit: `main` at `78f4f90` (7.3.6 merged state); working branch
  `feat/financial-correctness`.
- Cutoff: `2026-12-20T23:59:59Z` for every run.
- Research depth: `quick` (budget-capped; same evaluation criteria for all).
- Configuration: configured OpenAI generation model from environment (no downgrade); no
  private portfolio/account data transmitted.
- Labels: first-run artifacts retained unmodified. UNP post-repair rerun is clearly labelled
  `_post_repair` and does not replace the first run.
- Selection implementation commit: recorded on the branch commit containing these repairs (see
  `m7_3_6_1_acceptance.md` repository state); selection preceded post-repair work on UNP.

## C. Fresh holdout results (first run, preserved)

### STLA — refused (honest limitation)
- Result: failed validation with `ValidationError: generic analyze requires positive historical
  revenue and operating income; loss-making turnaround path is refused without explicit
  financing/turnaround evidence`.
- Cost: no completed AI run recorded; acquisition took place but no valuation was forced.
- Interpretation: consistent with “no forced numerical conclusions”; a turnaround case requires
  explicit financing/cash-runway/turnaround evidence not present at the cutoff.

### FICO — completed with diagnostic-only valuation
- Value: **$754.45** diagnostic (`consolidated_fcff_dcf` + `multi_stage_fade_fcff` selected and
  executed); classification `software_saas`.
- Guidance: 4 commitments; credibility **withheld** (inadequate eligible sample).
- Analytical validity: `valuation_mathematically_computed=True`,
  `forecast_economically_supported=False`, `valuation_financially_defensible=False`,
  `point_estimate_publishable=False`, `diagnostic_value_available=True`.
- Blocker: `economic_validation:unsubstantiated_nwc_pct_incremental_revenue_departure` (plus
  flags: red-flag coverage insufficient, conditional claim bridge, adversarial challenges,
  inadequate peer sample, low financial data quality, high model uncertainty).
- Secondary comments: software/analytics economics understood; valuation was not published as
  authoritative because of a material unsupported working-capital assumption; this is the
  intended WP8 separation.
- Usage: 13 calls, €0.1659.

### RTO — partial with refusal
- Value: **7.56** diagnostic GBP; descriptive archetype “Multi-region pest control and hygiene
  services provider”; canonical `other` (explicit uncertainty; vocabulary insufficient for
  services).
- Eligibility: risk false; blockers `unbounded_senior_claims_point_estimate_refused` and
  `financial_statements_not_reconciled`.
- Remaining limitation: foreign issuer statement reconciliation/claims inputs incomplete; no
  forced valuation. Usage: 12 calls, €0.1378.

### UNP — first run misclassification, post-repair corrected
- First run: canonical **commodity_producer** from risk boilerplate (“may affect the producers and
  consumers of the commodities we carry…”); value **$157.12**; risk eligible.
- Post-repair live rerun (after generic risk/exposure + railroad archetype repair): canonical
  **railroad**; descriptive archetype “Capital-intensive freight railroad”; value **$157.12**
  (unchanged operating DCF); risk eligible; point estimate not publishable due conditions; first
  run preserved. Usage: first run 13 calls €0.1493; post-repair 13 calls €0.0137 (cache reuse).

## D. Generalization assessment

Positive:

- The repairs generalized to an unseen capital-intensive railroad (UNP classification repair),
  an unseen software/analytics company (FICO produced a valid diagnostic value but the new
  economic gate withheld authoritative publication for an unsupported NWC assumption), and
  honest refusals for STLA and RTO rather than fabricated values.
- Live regression runs confirmed the intended fixes on ASML, ADBE, TSM and DE using real
  evidence and production AI.

Remaining gaps:

- Full post-repair live reruns for all 12 regression companies and standard/deep depth variants
  were not executed.
- TSM revenue geography and DE residual geography/claims coverage remain incomplete; RTO foreign
  statement reconciliation remains incomplete; O/VICI live reports did not complete within the
  test window (O timed out at 300 s; VICI shares the unit-verified repair path).
- No blind holdout has yet undergone an independent reviewer reconstruction beyond this pass;
  that is the next acceptance step before Milestone 7.4.
