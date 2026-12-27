# Financial methodology

This document records the durable analytical rules of the system. It replaces chronological
milestone reports; historical acceptance evidence remains in Git history.

## 1. Point-in-time evidence and provenance

- Every analysis has an explicit analytical cutoff (`as_of`). Observations, filings, guidance,
  macro observations and news are filtered by period end and publication/retrieval date; future
  documents are rejected rather than used silently.
- Macro series use released vintages where available (ALFRED/FRED realtime fields), not revised
  history presented as known at the cutoff. Stale or frequency-mismatched series carry explicit
  freshness states.
- Observations retain source URL/locator, accession/form, period, currency, unit, scale and
  derivation basis. Derived proxies are labelled as derived and are not treated as reported facts.
- A missing value is not zero. Evidence states distinguish directly verified, independently
  derived, explicit zero, corroborated absence (no numeric zero claimed) and missing/unresolved.
- Historical acceptance, cost and AI usage records are not runtime dependencies; durable rules live
  in this document and in executable code/tests.

## 2. Financial statement extraction and reconciliation

- Primary extraction uses SEC Inline XBRL/company facts, issuer ESEF/UK structured filings and
  filing text, with period-aware annual anchors, interim bridges and TTM assembly from compatible
  concept families. Mixing concept families across TTM periods is rejected.
- Balance-sheet identities, income-statement bridges and cash-flow bridges are independently
  reconciled. Reconciliation status is reported (for example A/E/D grades) rather than assumed.
- Filings are size-bounded without silently skipping real annual reports; guidance acquisition
  retains multiple form classes (annual, interim, earnings releases) and point-in-time routing.
- Segment and geography tables require mutually exclusive reportable components and a reconciled
  denominator; product/service tables or geography dimensions are not automatically treated as
  reportable segments. Segment-name normalization handles punctuation, abbreviations and suffixes
  while rejecting ambiguous merges.
- Debt is reconstructed only from debt observations/components. Total liabilities are never
  substituted for financial debt. Combined cash/investments are used once and never added on top
  of their components. Bank funding is treated separately from industrial debt.
- Lease treatment respects presentation: US-GAAP operating leases remain operating expense; finance
  leases and IFRS 16 lease liabilities are debt-like only when not already inside reported debt.
- Capital claims are treated explicitly before the equity bridge: minority/non-controlling
  interest, preferred stock (authorized-but-unissued creates no deduction), short-term investments,
  restricted cash, pensions/ARO/debt-like items only when observed. NCI is deducted once from the
  appropriate parent-equity basis.
- Absence is established only from complete primary statements/equity composition or current
  explicit-zero tags within the currency window. Keyword absence, stale facts, out-of-statement
  mentions or mere tag presence never establish zero.
- Materiality records percentage of equity/EV/per-share effect and aggregate exposure. Unresolved
  material claims block common-equity bridge readiness and authoritative publication; conservative
  floors are monotone and become unknown rather than being asserted upward.
- Recovered claim evidence flows through the production equity-bridge recomputation with
  double-count controls; recovered zero/absence items must not change intrinsic value by
  construction, and the before/after component deltas are recorded.

## 3. Currency, listing and ADR translation

- Reporting currency, valuation/forecast currency, trading/listing currency and portfolio base
  currency are independent facts. Ordinary shares are not penalized for an inapplicable ADR ratio.
- Depositary receipts require a verified ADS ratio (filing-cover disclosure or a medium/high
  confidence market cross-check). A low-confidence fallback of 1.0 is not accepted as verified.
- Foreign private issuer status or a US listing does not by itself prove a depositary receipt or US
  domicile. Instrument kind comes from explicit metadata, cover evidence, verified identity
  resolution or verified ratio evidence.
- FX conversions use verified rates/directions (including GBp/GBP and inverse/triangulated rates)
  and are injected before accounting. Missing FX blocks valuation comparison/translation rather
  than silently defaulting to 1.0. Growth comparisons distinguish reported, FX-neutral and
  comparable-basis figures.
- Cost of capital and terminal economics use the appropriate economic currency and country risk;
  listing venue is not substituted for domicile.

## 4. Valuation and accounting models

- Valuation uses versioned templates selected through an applicability contract. Industrial firms
  use FCFF DCF and relative methods; banks use residual-income/equity models with bank funding
  economics; REITs require FFO/AFFO and named inputs; insurers, commodity producers, utilities and
  asset-based businesses use their own templates. Non-applicable templates are refused rather than
  forced through an industrial DCF.
- Missing named inputs produce explicit refusals. Specialized models never inherit industrial
  capex/debt defaults. Fallback ratios anchor to recent reported history where available;
  economically implausible reinvestment or margin paths become material validation failures.
- Internally frozen forecasts are constructed before external guidance. Management guidance is
  reconciled separately; the independent forecast remains the policy base unless an explicit review
  decision changes it.
- WACC is company-specific (risk-free, country risk, equity risk premium, levered beta from
  eligible peers, after-tax cost of debt, capital structure). Negative news or red flags do not
  mechanically raise WACC; scenario shocks hold terminal value fixed unless explicitly modelled.
- Terminal value is cross-checked against reinvestment/ROI consistency and reverse-DCF expectations.
  Scenarios and ranges are conditional, not probabilities or price predictions.

## 5. Cash-flow forecasting

- Every factor observation carries provenance: independent observed factor, derived operating
  factor, independently forecast factor, historical identity reconstruction (rejected for
  independence), historical revenue trend (low-confidence fallback), conditional operating forecast
  or insufficient evidence (refusal).
- Circular identities are rejected: derived ARPU = revenue/memberships is not treated as observed
  ARPU; equipment price derived from consolidated revenue is not treated as an independent driver.
  Components must be mutually exclusive/reconciled to the consolidated total; residuals are explicit
  and `explained_share + residual_share = 1`.
- Freshness is tracked per factor and at the latest joint comparable period. Stale, discontinued,
  definition-changed or insufficient-history factors cannot support high confidence; future
  observations are excluded.
- Forecast bases reconcile to current reported/TTM revenue and respect fiscal calendars (52/53-week
  years, year-end months). Reported vs comparable growth is separated. Single-period guidance does
  not broadcast across multi-year horizons; subsequent years use an independent path or explicit
  damped fade.
- Forecast horizons are chosen from the business/economic cycle, not research depth. Depth changes
  evidence coverage, not the economic horizon.
- Guidance alignment requires matching forecast year, period, accounting basis, currency and
  reported/comparable status. Incompatible basis is labelled; independent and management values are
  never averaged; guidance is never auto-adopted. Outcomes are corroborated, guidance-more-credible
  (recommendation only), independent-more-credible, unresolved disagreement, incompatible basis or
  insufficient evidence.
- Capital allocation and shareholder returns are modeled consistently with the cash-flow bridge;
  SBC, dilution, buybacks and distributions are not double-counted.

## 6. Dependencies and event transmission

- Dependency estimation follows the A–F hierarchy: A direct disclosed sensitivity; B derived from
  disclosed operating data; C empirical historical relationship; D comparable/industry benchmark;
  E explicit assumption range (scenario-only, never a disclosed fact); F qualitative only (never
  numeric).
- Edges record canonical direction/sign, units, period basis, lag, duration, affected share,
  geography, hedging, contract locks, pass-through, substitution, circularity/overlap checks and
  lifecycle status. Period-basis mismatches (annual vs quarterly/per-occurrence) are explicit.
- Shared factors are reused without duplicate transmission; duplicate mechanisms/events/lines are
  guarded; double-count guards detect effects already in guidance, actuals, recognized market moves
  or earlier events. Combined scenarios separate baseline, existing effects and incremental effects.
- Negative events do not mechanically change WACC. Intrinsic-value change requires a supported
  valuation transmission basis; intrinsic change is never equated with immediate market-price loss.
- Currency translation effects use foreign revenue/cost shares and pass-through; only the exposed
  cost share offsets translation, never the full cost base.
- Event duration separates formal event duration from economic impact duration with inventory,
  substitution, contract and lag factors; probabilities are labelled by basis and unweighted scenario
  paths remain unweighted. Thesis changes preserve prior statements and never trigger trades.

## 7. Peer comparability and relative valuation

- Peer discovery is evidence-grounded and multi-archetype: business profile, economic comparability,
  product/price segment and seven economic baskets are recorded with reasons. SIC/size alone is
  insufficient.
- Eligible contributors require verified identity, currency/period comparability, fresh/verified
  financial packages and appropriate claims/enterprise-value bridges. Missing peer claims are not
  zero-filled. Relative multiples are withheld when the subject bridge or contributor minimum is
  inadequate.
- Beta eligibility requires verified cost-of-capital/business-risk peers with regression evidence
  (observations, correlation, benchmark, currency, corporate-action integrity); no zero-leverage
  default. Insufficient peers remain diagnostic.
- Comparison, challenge, relative-valuation and beta purposes use purpose-specific contributor
  universes; minimum sample-size and contributor invariants are enforced.

## 8. Adversarial challenges and red flags

- Adversarial forecast challenges use a defined taxonomy. A material challenge requires comparable
  forward/economic evidence on a broad comparable sample; historical divergence, mixed-direction
  disagreement or unsupported objections are not material. Corroboration requires matching
  evidence, period and scope; duplicate challenges retain the strongest. A resolved correction
  needs proof; credible unresolved challenges require manual review. Zero-challenge support is
  allowed. Fixture-based benchmark metrics measure label agreement, not predictive accuracy.
- Red flags keep severity, confidence and materiality independent, with append-only lifecycle and
  point-in-time status. Accounting restatement/material-weakness findings are age- and
  remediation-aware; recurrence stays critical. Missing evidence is unknown, never cleared.
  Critical findings and blocked purchase gates propagate to allocation; serious findings require
  manual review. Red-flag language uses contextual/word-boundary guards. No arbitrary valuation
  haircut is applied for a red flag.

## 9. Publication, allocation and portfolio use

- Calculation, publication and allocation eligibility are distinct gates. A diagnostic/conditional
  valuation is visible but not a publishable point estimate; withheld valuations cannot become
  expected returns or drive optimization.
- Publication requires affirmative evidence, resolved material claims/validated forecasts and an
  applicable template. Expected-return bounds keep the same convergence policy across bear/central/
  bull value-uncertainty scenarios; inconsistent or contraction bounds are refused or labelled
  non-ordered rather than sorted or clipped.
- The portfolio layer keeps accounting, coverage, risk, expected-return, allocation and execution
  states separate. Missing company research never becomes a company-specific return; generic
  baselines are labelled and excluded from valuation-driven eligibility. Insufficient research
  coverage or incompatible return bases withhold active recommendations.
- See `portfolio_methodology.md` for covariance, expected-return and allocation rules, and
  `known_limitations.md` for open gaps.
