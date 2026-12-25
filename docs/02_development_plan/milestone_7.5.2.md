# Milestone 7.5.2 — Global Financial Data Acquisition and Statement Completeness

## 1. Mission

Milestone 7.5.1 established independently executable analytical components and recovered
previously unused cached information. The latest real-portfolio acceptance reported 55
research-eligible companies, 24 with cached financial statements, 8 full cached research
documents, 16 statements-only documents, 31 without compatible cached research, approximately
44.98% financial-statement coverage by research-eligible NAV, 5 publishable valuations,
3 diagnostic-only valuations blocked by ADS/FX issues and 0 valuation-driven allocation.

The objective is to substantially improve reliable **new** financial statement acquisition and
completeness across the actual portfolio and previously unseen international companies. The
principal deliverable is demonstrably greater availability of correct, current, reconciled
financial information — not documentation, cache reprocessing or unused interfaces.

## 2. Scope and constraints

- Branch `feat/financial-data-acquisition` from main including commit `21011d4`.
- Reuse existing acquisition, normalization, provider, identity, financial statement, evidence
  and component-testing infrastructure. Do not replace the financial data framework.
- Do not start milestone 7.5.3 or 8; no new portfolio optimization methodologies; no unrelated
  rewrites or lint cleanup.
- Preserve caches, worktrees, private snapshots and historical audit artifacts.
- Private issuer-level portfolio data stays in gitignored artifacts; commit sanitized aggregates.

## 3. Development economy

- L1 targeted unit tests, L2 isolated production stage on a frozen report, L3 offline pipeline
  replay on a recorded cache, L4 full regression, L5 live acceptance only when necessary.
- Offline by default (`INVEST_OFFLINE=1`). Never delete shared caches.
- Reuse recorded documents; acquire a missing document once and keep it in the permitted cache.
- Max additional live AI expenditure: **€0.50**; deterministic acquisition/extraction preferred.
- Free public provider calls and primary-document downloads are explicitly authorized and
  expected; respect quotas, licensing, authentication and access restrictions.
- No new subscriptions or provider upgrades, no broker changes, no private data to external AI.

## 4. Work packages

### Phase A — Repair existing analytical inconsistencies

- **WP1 Production/offline revalidation equivalence**: fix the isolated revalidation discrepancy
  (`stale_metrics` passed as `{}` while production supplies
  `financial_package["company_inputs"]["stale_metrics"]`), audit the full revalidation contract
  (actuals, freshness, stale metrics, share-count evidence, claim bounds, currency/scale,
  ADS/FX, peer evidence, economic validation, adversarial review, red flags, publication and
  allocation), extract shared production functions for ordinary and isolated execution, add
  stale-observation regression tests and re-evaluate the eight cached full analyses offline.
- **WP2 Currency, ADS and listing correctness**: represent issuer, instrument, primary and
  secondary listing, ordinary share, depositary receipt, ADS ratio, reporting/forecast/trading/
  portfolio-base currencies independently. Distinguish verified non-identity conversion,
  verified identity conversion, conversion not applicable, required but unavailable conversion,
  ambiguous security identity and unverified share-class relationship. A verified ordinary share
  never requires an ADR conversion; identical verified currencies never require an external FX
  quote; a USD listing never establishes US domicile; a foreign issuer does not imply a
  depositary receipt; a EUR listing of a foreign ordinary share may require FX without a share
  ratio; never silently default ratio 1 when identity is uncertain. Verify NFLX, AMZN, ADBE,
  ASML, TSM, NVO, a cross-listed ordinary share and an ambiguous instrument, and recompute
  publication/expected return without rerunning research.
- **WP3 Historical market-data coverage discrepancy**: trace price acquisition → persistent
  cache → identity → normalization → risk engine → portfolio assessment → coverage → report.
  Propagate the real historical-data coverage instead of reporting `unknown` for all 67
  instruments. Distinguish technical presence, matched listing/currency, sufficient
  observations, sufficient duration, volatility eligibility, covariance eligibility and
  historical-performance-reconstruction eligibility. Never label reconstructed current-holdings
  history as actual historical investor performance.

### Phase B — Diagnose missing financial information

- **WP4 Complete issuer-level acquisition audit**: use the latest authoritative stored IBKR and
  eToro snapshots; audit all 55 research-eligible issuers with focus on the 31 missing research
  documents; verify duplicate economic issuers across brokers/listings/aliases; classify the
  actual root cause per issuer; keep the issuer matrix private; commit sanitized aggregates.
- **WP5 Canonical issuer resolution and cross-listing reuse**: resolve the economic issuer
  separately from the traded instrument using existing broker metadata, CIKs, ISIN/LEI/FIGI,
  OpenFIGI, SEC registries, Finnhub search and verified mapping caches. Sort out WKN → security
  identity → ordinary share/depositary receipt → issuer → reporting entity → filings. Reject
  fuzzy collisions and unresolved ambiguity; acquire/normalize statements once per issuer and
  reuse across listings/accounts while preserving listing-specific market values and FX/share
  ratios.

### Phase C — Acquire actual primary financial information

- **WP6 Statements-only acquisition pipeline**: lightweight route for documents only, annual or
  interim statements, statement history, completeness assessment, missing observations and
  notes, reusing `financial_package` and existing acquisition infrastructure, without launching
  company AI research, management interpretation, peer/dependency discovery, forecasts,
  valuation or portfolio optimisation unless requested. Available to both `invest analyze` and
  `invest portfolio analyze`.
- **WP7 SEC financial acquisition**: improve annual/interim acquisition for US and foreign
  filers using submissions, Company Facts, filing primary documents, inline XBRL, statement
  tables, company extensions, notes, 10-K/10-Q/20-F/40-F/8-K/6-K/amendments; inspect alternative
  concepts and exhibits when facts are missing; normalize each document once and make it
  reusable; handle IFRS, extensions, reporting currency, fiscal years, 6-K/semiannual interim
  and ADR/ordinary distinctions; never infer missing interim reporting from absence of 10-Q.
- **WP8 International primary-source acquisition**: do not require SEC registration; prioritize
  actual non-US exposure (Europe ESEF/filings.xbrl.org/national stores/issuer IR, UK, Asia
  Taiwan MOPS, HKEX, EDINET/OpenDART where credentials exist, other official routes). Verify
  access mechanisms, respect restrictions, fall back to legitimate alternatives when one
  repository is unavailable, and demonstrate at least one successful non-SEC primary statement
  acquisition (acceptance examples: Rheinmetall, Rolls-Royce, BNP Paribas; no ticker-specific
  production code).

### Phase D — Financial extraction and reconciliation

- **WP9 Financial observation completeness**: income statement, balance sheet, cash flow and
  business-model-specific observations (banks, insurers, REITs, commodities, content, deferred
  revenue, capitalized development), preserving applicability by business model.
- **WP10 Financial statement history and TTM**: target five annual periods, latest annual,
  latest interim, prior-year comparative, quarterly/semiannual history and defensible TTM
  (`TTM = latest annual + current YTD - comparable prior YTD` for duration metrics only).
  Never mix annual/quarterly/YTD/TTM/preliminary/audited periods, currencies, fiscal calendars
  or scopes silently; preserve point-in-time selection and reporting vs public availability
  dates; handle restatements, amendments, FY-end changes, discontinued operations and currency
  changes.
- **WP11 Financial integrity and claim reconciliation**: preserve issuer, concept, canonical
  metric, source, locator, periods, publication/retrieval timestamps, currency, scale,
  normalized value, consolidation scope, transformation history, evidence quality and
  correction history. Implement applicable identities (assets = liabilities + equity, gross
  profit, cash-flow reconciliation, debt reconciliation, segment totals) without unexplained
  plugs. Prioritize recovery of valuation-blocking claims (cash, total debt, short-term
  investments, minority interest, preferred claims, leases, share basis, currency). Distinguish
  explicit zero, inapplicable, verified, derived, bounded, missing/unresolved, conflicting and
  stale; never turn missing into zero; never weaken bounded-claim safeguards.

### Phase E — Component-level acceptance

- **WP12 Independent acquisition and extraction tests**: separate discover/acquire/parse/
  extract/normalize/reconcile/validate/pass-downstream; explicitly distinguish INSPECT,
  VALIDATE, RECOMPUTE and ACQUIRE; add genuine recomputation support. Demonstrate SEC
  extraction, foreign 20-F/6-K extraction, non-SEC extraction where accessible, debt
  reconstruction, cash/investment reconciliation, currency/ADS treatment, annual-to-TTM,
  completeness assessment and claim-bound revalidation, reporting exact command, input,
  function, expected/actual output, time, external calls, AI calls and cost. Offline component
  tests must make zero external calls and must not invoke valuation/optimization.
- **WP13 Independent financial accuracy verification**: independently inspect primary
  disclosures for representative real companies (different business models/jurisdictions) and
  compare revenue, operating income/equivalent, net income, operating cash flow, capex, cash,
  debt, shares, currency and period against production outputs, validating definitions and
  scope; check annual, interim and TTM cases; use production output never as its own ground
  truth; retain compact permitted regression fixtures; investigate material disagreements.

### Phase F — Portfolio coverage acceptance

- **WP14 Incremental real-portfolio acquisition experiment**: use the authoritative stored
  snapshot and deduplicated issuer-level acquisition (no 55 full analyses). Stage 1 recover
  existing caches; Stage 2 acquire missing accessible public primary information prioritized by
  research-eligible NAV; Stage 3 alternative primary sources; Stage 4 targeted AI within €0.50
  only if useful; Stage 5 offline downstream revalidation of completeness, claim bounds and
  existing valuation eligibility without fabricating forecasts/valuations. Run the integrated
  portfolio coverage calculation once. Publish the before/after table by issuer count and
  NAV-weighted denominators (issuers, identity, annual/interim, five-year history, TTM,
  statement completeness, verified currency/ADS, verified cash/debt, reconciled claims, usable
  packages, remaining missing, revalidated valuations, remaining blockers, provider requests,
  cache hits, AI calls/spend, runtime). Distinguish statements present, partial, reconciled
  and sufficiently complete; never count a `financial_package` object as completeness.

## 5. Acceptance objectives

Baseline: 24/55 companies with statements; ~44.98% of research-eligible NAV; 31 missing research.
Targets: ≥80% of research-eligible NAV with usable financial statements where publicly
accessible; ≥70% of research-eligible issuers with usable financial statements; material
improvement in annual and interim coverage; no known material incorrect observation accepted;
no unsupported currency/share-ratio assumptions; no unexplained loss of valid evidence; no
future-information leakage; no fabricated values; no weakened safeguards; independently
executable acquisition/extraction components.

Misses must quantify root causes (publicly unavailable, inaccessible entitlement, quota/outage,
unsupported jurisdiction/format, unresolved identity, extraction defect, accounting
inconsistency, genuine missing disclosure) without manipulating denominators or excluding
difficult issuers.

## 6. Deliverables

- `docs/02_development_plan/milestone_7.5.2.md`
- `docs/audit/m7_5_2_acquisition_root_causes.md`
- `docs/audit/m7_5_2_financial_coverage.md`
- `docs/audit/m7_5_2_financial_accuracy.md`
- `docs/audit/m7_5_2_component_testing.md`
- `docs/audit/m7_5_2_acceptance.md`
- machine-readable aggregate results where useful; private issuer matrices gitignored.
- update README, PROGRESS and the developer component-testing guide.
- targeted component tests, financial acquisition tests, full offline regression once, ruff
  check/format on changed files and pylint on changed modules; report measured results and
  preserve baseline failures separately; commit work packages independently; push the branch
  without merging to main.

## 7. Priorities and completion rules

1. Production vs isolated revalidation inconsistency.
2. Inappropriate FX/ADS refusals.
3. Reusable existing financial evidence recovery.
4. Missing portfolio issuer identity resolution.
5. Missing public financial statement acquisition.
6. Extraction/reconciliation improvements.
7. Component-level recomputation.
8. Actual portfolio financial coverage improvement.

Do not stop at interfaces or passing tests; the defining result is the amount and quality of
actual financial information recovered. Final report must answer the ten questions from the
milestone brief (why the 31 lacked information, cache-resolved vs newly acquired counts,
observations recovered, genuinely unsupported companies, final NAV percentage, resolved
valuation blockers, independent extraction testability, additional access that would help, and
the next research improvement priority).
