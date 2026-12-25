# Milestone 7.4 — Research coverage and orchestration (WP4, WP5, WP6)

Run: offline, as of 2026-12-25, recorded portfolio snapshot + recorded market data (market FX
injected before accounting). No live provider or AI calls; no broker mutation. Sanitized:
counts, NAV fractions and percentages only.

## 1. Automatic research plan (WP4)

The unified workflow (`invest portfolio analyze`, `portfolio/research_orchestration.py`) builds one
research plan for the whole portfolio before executing anything, deduplicates by economic issuer and
plans progressive depth (`auto`, `cached`, `quick`, `standard`, `deep`) with a deterministic
budget cap and resumable state.

| Plan metric | Value |
|---|---|
| Input rows | 67 |
| Unique issuers | 67 |
| Research-eligible issuers | 55 |
| Non-research-eligible issuers | 12 |
| Compatible research already available | 24 (43.6% of eligible issuers; 44.98% of research-eligible NAV weight) |
| Missing / needing research | 31 |
| Stale / incompatible | 0 |
| Planned research count (auto depth) | 31 |
| Estimated provider requests (full plan) | 662 |
| Estimated AI calls (full plan) | 355 |
| Estimated tokens (full plan) | 2,309,000 (1,916,000 in / 393,000 out) |
| Estimated expenditure (full plan) | €3.62 (deterministic estimate, not spent) |
| Budget for this offline run | €0.00 |
| Expected NAV research-coverage improvement (full funded plan) | +55.02 pp (44.98% → 100% research availability) |
| Expected NAV improvement within budget | 0.00 pp (budget €0) |

Execution in the offline run: 24 cached outcomes, 31 `deferred_offline`, 0 researched, 0 failed,
**€0.00 spent and 0 AI calls**. A deterministic budget-exhaustion acceptance case with a €0.50 cap
executed a priority prefix, spent €0.40, and preserved completed analyses for resumption
(remaining priorities retained). A failing/deferred issuer never discards other issuers' results:
acquisition and execution isolate per issuer.

## 2. Cache discovery and reuse (WP2/WP4)

Offline cache discovery now indexes both exported analyses (`*.json`, including wrapper documents
`{results:[...]}`) and full analyses under the analyze cache root (`*/analysis.json`). In this
book:

- 53 files indexed, 53 compatible, 0 rejected legacy/superseded/incompatible;
- 24 successes matched by verified identity: 6 by ticker, 15 by exact normalised name, 3 by strong
  unique fuzzy name;
- 31 failures were missing company research (no arbitrary fallback to a different issuer);
- no future-dated (point-in-time refused) or stale cache was accepted; the assessment fallback was
  removed when a research execution outcome exists so deferred/refused decisions cannot be bypassed.

## 3. Coverage funnel and denominators (WP6)

Accounting NAV is the denominator baseline; all weights below are fractions of accounting NAV.

| Denominator | NAV fraction of accounting NAV |
|---|---:|
| Total accounting NAV | 100.00% |
| Investable NAV | 71.95% |
| Operating-company equity NAV | 71.95% |
| Research-eligible NAV | 62.02% |
| Security-optimization universe | 71.95% |
| Relevant asset-class NAV | 100.00% |

Capability readiness in the real run:

- manual-review-only analysis: `eligible`;
- accounting, fundamental scenario analysis, market risk, security-level optimization, strategic
  asset allocation, transaction implementation simulation: `conditional`;
- covariance-based analysis, historical performance: `unknown` (not treated as covered);
- valuation-driven optimization: **`ineligible`** (company-specific research coverage below the
  policy threshold).

Expected-return provenance in the real run (covered weight basis):

| Provenance | Weight share | Share of covered expected return |
|---|---:|---:|
| Company-specific financial research | 6.91% | −10.13% (negative contributed return on covered weight) |
| Generic market baseline / fallback | 93.09% | 110.13% |
| Asset-class assumptions | 0.00% | n/a |
| Cash assumptions | 0.00% | n/a |
| Unresolved exposures | 0.00% | n/a |

Research capability: 8 of 55 research-eligible issuers (13.91% of research-eligible NAV) have a
company-specific expected return; 59 of 67 issuers (86.09% of accounting NAV) remain
baseline/missing. Because company-specific coverage is 6.91% of covered expected-return weight, the
counterfactual recommendation is `do_nothing` with status `withheld_insufficient_research`
(`insufficient_company_specific_research`) — the current portfolio is explicitly not presented as
proven optimal.

## 4. Missing-coverage root causes (primary, one per unresolved holding)

| Root cause | Issuers | NAV fraction | Primary impact |
|---|---:|---:|---|
| Missing company research | 42 | 64.37% | No current company analysis available offline (31 eligible issuers planned/deferred + 11 non-research-eligible) |
| Insufficient management evidence | 16 | 13.54% | Statements-only/partial analysis; valuation/management evidence withheld |
| Unsupported specialized methodology | 5 | 5.02% | Specialized company type not covered by a publishable method |
| Unresolved claims / economic validation | 1 | 4.97% | Material claims unresolved; cannot publish point estimate |
| Unavailable external provider | 2 | 4.78% | Provider series unavailable |
| Material red flags | 1 | 1.53% | Red-flag gate blocks automatic increase/open |
| **Total primary root causes** | **67** | **94.21%** | Remaining 5.79% of NAV is cash |

The funnel separately reports statement coverage (8 full analyses / 24 cached analyses including
statements-only), valuation publication (0 publishable point-estimate rows in the real run; all
67 assessed rows are withheld/diagnostic/unavailable), allocation eligibility and purchase
eligibility. Statement coverage is **not** presented as valuation coverage; generic baseline is
**not** presented as company research.

## 5. Selective invalidation (WP5)

`src/invest/portfolio/selective_inputs.py` plans affected/unaffected consumers and never deletes
shared caches:

- price-only refresh: invalidates market/covariance/stress/expected-return/optimization consumers;
  company research and management/guidance/thesis/red-flag AI conclusions remain reusable;
- macro factor update: invalidates shared-factor/stress/dependency consumers via
  `DependencyResultCache.invalidate_factor`; unrelated company analyses and non-dependent
  consumers stay reusable;
- company filing/evidence change: isolated to the affected issuer's research and AI roles; other
  issuers remain reusable;
- corporate action / FX: scoped to affected issuer/listing/currency; research untouched unless
  the issuer itself changed.

Acceptance evidence: scenario 25 (changed filing) refreshed only 1 selected issuer out of 55 and
left 54 planned depths unchanged; scenario 26 (price-only refresh) affected 8 consumers, left 7
unaffected, and required only adversarial review AI re-analysis — management/guidance/red-flags
AI roles stayed reusable.

## 6. Limitations and disclosures

- 31 research-eligible issuers (31/55) had no current cached company analysis; this is the dominant
  limitation and determines the next priorities (`m7_4_recommended_next_priorities.md`).
- Valuation-driven optimization is ineligible and no publishable point-estimate valuation exists
  on the real book under the current evidence.
- The single missing-currency cash row (≈1.52% of NAV) is treated as base currency with a
  `missing_cash_currency` warning; its FX risk is omitted.
- 1 broker reconciliation data-quality error and 3 warnings are disclosed; no decision is
  pretended executable while reconciliation is open.
- The existing 7.2E/7.3.6.1 research gaps (management evidence, guidance precision, peer
  acquisition, industry-specific models, fund look-through, provider entitlements) remain visible
  in the root-cause table rather than being hidden.
