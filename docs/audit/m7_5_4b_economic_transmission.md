# Economic transmission, financial impact and event exposure (Milestone 7.5.4B)

Date: 2026-12-26. All deterministic; zero AI calls; primary acceptance evidence is recorded in
`docs/audit/m7_5_4b_event_case_studies.json`, `docs/audit/m7_5_4b_portfolio_event_briefing.json` and
`docs/audit/m7_5_4b_component_testing.json`.

## 1. Event-to-financial transmission

Production module: `src/invest/analysis/event_transmission.py`.

Canonical events are mapped into an explicit transmission chain:

`Event → economic/factor channel → operating driver → financial line → valuation scenario → portfolio exposure`

The exploratory graph keeps unresolved hypotheses (`exploratory_graph`). The quantitative execution graph
(`quantitative_execution_graph`) enforces:

- evidence-graded quantification hierarchy A–F (reused `invest.dependencies.estimation.METHOD_LABELS`):
  - A direct disclosed sensitivity
  - B derived from disclosed operating data
  - C empirical historical relationship
  - D comparable company or industry benchmark
  - E explicit assumption range (scenario assumption only, never disclosed fact)
  - F qualitative only (never numeric)
- traceable evidence for any numeric effect; a proposed AI-generated coefficient without evidence is refused;
- explicit company-specific `affected_share`; missing exposure stays unresolved and is never verified zero;
- no promotion of method-E assumptions to disclosed facts; no promotion of qualitative relationships to numbers;
- explicit units and tax basis for absolute numeric effects;
- lag and duration windows for time-indexed effects;
- materiality threshold, edge de-duplication and cycle removal when integrated with existing company dependency
  graph edges (`existing_dependency_edges`).

Every relationship records: cause, effect, direction, mechanism, scope, affected share, geography, lag, duration,
non-linearity, mitigating factors, hedging, pass-through, substitution, evidence, estimation method/methodology,
confidence and unresolved inputs.

## 2. Financial-transmission validation

`transmit_event_to_financials`:

- applies only relationships with evidence-supported methods and resolved magnitude/share;
- multiplies the baseline line by `magnitude × affected_share × (1 − hedged_share) × (1 − contract_lock_share)`;
  pass-through is applied only to revenue/cogs relationships;
- computes year-by-year effects using lag/duration intervals (partial years are prorated deterministically);
- propagates revenue/cogs/opex/capex/working-capital/financing-cost deltas through operating income, taxes and FCFF
  using an explicit tax rate (never double-taxing when no tax basis is supplied);
- reports `revenue`, `volume`, `selling_prices`, `cogs`, `opex`, `margin`, `capex`, `working_capital`,
  `financing_cost`, `taxes`, `fcff` and `intrinsic_value` line effects.

### Double-counting guards

The following are handled explicitly rather than silently summed or duplicated:

- event effect already embedded in management guidance → no incremental effect;
- event effect already in current actuals → no incremental effect;
- existing recognized commodity price move → no duplicate revenue/cogs effect;
- duplicate mechanism/event/line/company from a prior event → rejected with a guard record;
- distinct mechanisms on the same line (for example volume restriction and price pass-through) are preserved;
- the components expose baseline-without-incremental-effects, existing recognized effects, incremental scenario,
  combined scenario and final financial-statement effects separately.

### Systematic risk and intrinsic value

- Negative news does not mechanically increase WACC; `systematic_risk.wacc_adjustment_basis_points = 0` unless
  explicit systematic-risk evidence is supplied.
- Intrinsic-value change is produced only with a supported valuation transmission coefficient/multiple; otherwise
  the valuation effect is refused and the cash-flow effects are reported alone.
- Intrinsic-value changes are never converted into immediate market-price losses; immediate market-price estimates
  require an explicit estimate and basis.

### Currency translation

`build_currency_translation_relationships` translates a reporting-currency move through `foreign_revenue_share` and
`foreign_cost_share`, capped by `local_cost_share` and explicit pass-through. A strengthening currency lowers
translated foreign revenue and only the foreign cost share offsets; the full cost base reduction is never assumed.
Tax basis, units and translation-before-tax status are preserved.

## 3. Event duration and scenarios

Production module: `src/invest/analysis/event_duration.py`; reuses Milestone 3 `event_duration_metrics` and
`DurationBranch`.

- Separates `event_duration_months` from `economic_impact_duration_months` and records inventory absorption,
  contractual protection, customer substitution, capacity replacement, supply-chain adjustment and accounting lag.
- Distinguishes formal effective duration, legal expiration/review dates, political dependencies, implementation
  constraints, persistence incentives, historical analogues, escalation and reversal factors.
- Six labelled scenario paths are available when no empirical distribution exists:
  `rapid_normalization`, `temporary_disruption`, `persistent_baseline`, `partial_escalation`, `severe_escalation`,
  `structural_regime_change`. Default weights are deliberately equal and labelled unweighted; AI confidence is never
  represented as an empirical probability.
- Empirical comparable durations, externally sourced probabilities, analyst assumption branches and unweighted paths
  are distinct `probability_basis` types with provenance and calibration flags.
- Lifecycle status is separate from anticipated effects; falsifiers and review dates are recorded.

Duration sensitivity (`duration_sensitivity`) verifies cumulative consequences rise with duration while the annual
effect remains active; end-state resolved/reversed/expired/superseded events stop forward impact.

## 4. Beneficiaries, opposing exposures and thesis changes

- `assess_beneficiary_candidates` rejects price-decline-only or unsupported competitor-weakness claims, requires a
  supported mechanism, traceable evidence and capture capability (capacity/switching/differentiation), records
  constraints/execution risk/timing/margin impact/counterarguments and returns research candidates only
  (`research_candidate_only=True`, no screener).
- Opposing exposures are preserved per issuer/event in `assess_event_relevance` and portfolio aggregation.
- `assess_event_thesis_change` preserves the thesis origin and original statement; classifies changes as
  strengthens/weakens/invalidates material assumption/introduces new risk/changes timeline/resolves concern/no
  material relevance/requires additional research; reports previous belief, new evidence, affected assumption,
  reason, quantitative impact only when supported, confidence, remaining uncertainty and next monitor; never
  triggers trades. Duplicate red flags for the same underlying event are collapsed into one consequence and no
  arbitrary valuation haircut is applied.
- `deduplicate_event_red_flags` collapses repeated flags for one event.

## 5. Live evidence demonstrations and limits

- ASML: primary Federal Register rule text (`2026-25447`) and SEC 6-K excerpt are recorded; product-level legal
  applicability remains unresolved because frozen profile fields lack structured products/geography. No numeric
  company impact is asserted; method-F mechanisms are recorded and illustrative method-E scenarios are labelled
  scenario-only.
- DAL: FRED/ALFRED latest Brent crude observation (`93.05`, 2026-12-22, vintage 2026-12-26) and Federal Reserve FOMC
  statement provide observed macro inputs; an airline adverse fuel-cost channel and a low-cost producer beneficial
  hypothesis are kept unconfirmed and separate (beneficiary status `unverified_capture_capability`).
- ADBE/NFLX: SEC 8-K excerpts and discovery-only provider headlines are present; discovery-only marks remain
  `unknown` verification and do not establish material quantitative impacts.

## 6. Tests

Mandatory regression and metamorphic coverage lives in:

- `tests/analysis/test_m7_5_4b_event_transmission.py` (quantification hierarchy, numeric refusal, hedging/contract
  locks, pass-through, duration/duration sensitivity, tax/FCFF, double counting, WACC, intrinsic value vs market
  loss, graph safeguards, beneficiaries, thesis changes, red-flag deduplication)
- `tests/analysis/test_m7_5_4b_mandatory.py` (mandatory scenario tests including currency translation, opposing
  commodity effects, portfolio look-through/short interest, qualitative-never-numeric)
- `tests/analysis/test_m7_5_4b_portfolio.py` (aggregation and component stage contracts)
- `tests/analysis/test_m7_5_4b_events.py` (registry, verification, duration, agenda/relevance)
- `tests/analysis/test_m7_5_4b_event_sources.py` (source rights, entitlement/status coverage, acquisition parsing)
- `tests/analysis/test_m7_5_4b_peer_forecast.py` (WP1 forecast-challenge correction)

All new test modules are offline with zero external or AI calls.
