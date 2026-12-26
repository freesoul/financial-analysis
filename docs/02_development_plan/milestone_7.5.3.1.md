# Milestone 7.5.3.1 — Independent operating forecasts and valuation integrity

## Context

Milestone 7.5.3 (pushed through 5c9f2ad) improved guidance, KPIs, management analysis and valuation
transmission, but acceptance review showed that all four demonstrated business-driven valuations
(NFLX -49.4%, ADBE -17.4%, ASML +42.0%, TSM +16.4%) were reproduced entirely by management guidance
alone: operating-driver-only valuations equalled the historical baseline (zero independent
contribution) while guidance-only valuations equalled the combined valuation. This milestone
establishes genuine independent business forecasting, verifies the economic validity of guidance,
and corrects production/evaluation discrepancies without restarting the implementation.

## Constraints

- Work directly on `main`; preserve unrelated changes; do not start 7.5.4 or 8.
- Maximum incremental OpenAI spend **€1.00**; prefer deterministic processing and cached evidence;
  public primary-source acquisition encouraged; no new subscriptions; no cache deletion; no full
  live company research runs; no portfolio-wide AI; targeted component execution throughout; full
  offline regression suite once at final acceptance; preserve publication/allocation/accounting/
  evidence/privacy/point-in-time safeguards; use/extend `scripts/dev.py`.

## WP1 — Acceptance discrepancies and analytical cutoffs

- Correct Markdown attribution: operating-driver-only = historical baseline, guidance-only =
  combined in 7.5.3; distinguish discovered/interpreted/eligible-for-forecasting/used/valuation-
  affecting operating evidence and quantitative guidance; independent corroboration vs
  contradiction; never count guidance forecasting as independent operating forecasting. Generate
  Markdown tables from authoritative JSON and add consistency assertions.
- Remove hardcoded fallback dates (`document.as_of or "2026-12-31"`) in stages and related modules;
  use shared cutoff resolution; historical execution requires explicit request/document/financial
  package cutoff; current execution only with explicitly captured timestamp; missing/malformed
  historical cutoff produces classified refusal; audit future leakage paths.
- Regression tests: historical cutoffs, missing/malformed dates, future publications, revised
  documents, same evidence at two cutoffs.

## WP2 — Verify and repair production integration

- Determine whether every important 7.5.3 capability is reachable through ordinary
  `invest analyze`: cached operating evidence acquisition, historical KPI discovery, guidance
  acquisition, management/governance acquisition, capital allocation, promise ledger, operating
  forecast construction, guidance comparison, forecast application, valuation transmission and
  red-flag integration.
- Extract shared production functions used by both orchestrator and component stages; no superior
  dev-only parallel implementations. Verify equivalent outputs through direct production service,
  isolated component and orchestrated path with unrelated expensive stages mocked/replayed.

## WP3 — Historical operating KPI acquisition

- Discover business drivers per company (illustrative lists for streaming, subscription software,
  semiconductor equipment/manufacturing, energy, airlines, REITs; not a closed list or ticker
  branching). Use classification, existing evidence, industry vocabularies and bounded AI proposals
  only when deterministic discovery is insufficient; quantities grounded in primary evidence.
- Acquire historical observations from SEC 10-K/10-Q/20-F/40-F, 8-K/6-K earnings exhibits, issuer
  supplements, ESEF/international routes, inline-XBRL/HTML tables/narrative and permitted issuer
  documents; reuse existing documents/download once; prefer ≥3 comparable annual or ≥8 quarterly
  observations; preserve canonical identity, issuer, segment, geography, period start/end/kind,
  publication/availability, value/currency/unit/scale, accounting/measurement basis, definition,
  source URL/locator, evidence ID, extraction method, restatement/supersession, confidence and
  limitations.
- Definition continuity: distinguish ARR vs revenue, bookings vs revenue, stock vs additions,
  average vs ending, organic vs reported, constant currency vs reported, gross vs net, segment vs
  consolidated, quarterly vs YTD, production vs sales, orders vs deliveries, capacity vs
  utilization, adjusted vs GAAP/IFRS. Detect changes/discontinuations; never splice incompatible
  series.
- Segment economics: identify material segments, segment revenue/operating income, assets/capex,
  geography, eliminations/unallocated items; reconcile to consolidated; do not treat geography as
  operating segments or fabricate profitability from revenue shares.

## WP4 — Independent operating forecasting

- Guidance-blind independent path excluding management forward guidance, analyst estimates,
  market-implied forecasts, guidance-influenced assumptions and AI conclusions from management
  forecasts; historical actuals allowed after separating forward content. Verify provenance/
  perturbation independence; freeze before guidance.
- Deterministic economic identities: volume × price; customers × revenue per customer; traffic =
  capacity × load factor and passenger revenue = traffic × yield; energy production × realized
  price; semiconductor shipments × weighted realized price; property capacity × occupancy × rent;
  segment/component revenue with mix effects. Account for units/FX/timing/inventory/segment scope/
  M&A; quantify explained share, unexplained residual and reliability; do not assign unexplained
  revenue to a fabricated driver.
- Forecast hierarchy: reconciled operational identities > independent operating trends with
  constraints > segment-level forecasts with drivers > evidence-grounded conditional assumptions/
  scenario ranges > historical financial baseline > explicit refusal. Consider capacity,
  saturation, cyclicality, competition, mean reversion, input costs, pricing power, reinvestment,
  working capital, operating leverage, macro/dependency scenarios; preserve uncertainty ranges;
  no causal claim from correlation alone.
- Trace drivers → segment/consolidated revenue/profitability → EBIT/taxes/NOPAT → capex/
  depreciation → working capital → FCFF → EV → equity → per-share value; use specialized paths
  where applicable; preserve accounting bridges/capital claims; avoid double counting; enforce
  existing economic validation/publication safeguards; independent forecast may remain diagnostic
  only.

## WP5 — Guidance reconciliation and management credibility

After freezing independent forecast, compare each material comparable assumption: independent
forecast, guidance low/base/high/one-sided, period/accounting basis, absolute/relative difference,
historical accuracy, revisions, supporting/contradicting evidence, economic explanation, final
adopted assumption/reason. Outcomes: independently_corroborated, guidance_more_credible,
independent_forecast_more_credible, incompatible_basis, unresolved_disagreement,
insufficient_evidence. Guidance must not automatically replace independent forecasts; no
mechanical averaging; no precision credibility from small samples; report sample size, periods,
revision history, uncertainty and external shocks; material disagreement → separate scenarios/
greater uncertainty.

## WP6 — Investigate existing large valuation changes (mandatory)

Reproduce four frozen cases; verify original guidance documents (issuer, segment, actual vs
forecast, fiscal period, annual/quarterly/YTD, growth vs level, percent vs pp, revenue vs earnings,
currency/scale, reported vs constant currency, GAAP/adjusted, range endpoints, revisions, base
year, TTM partial representation). Numerical decomposition: exact sequential bridge or order-
independent attribution for first-year revenue, first-year margin, subsequent growth, margin
convergence, working capital, capex/depreciation, tax, terminal revenue/profitability, terminal
reinvestment/ROIC, claims/currency/share-count, interactions; reconcile to final per-share delta;
show PV explicit vs terminal vs equity bridge. Extrapolation risk: compare A historical baseline,
B independent forecast, C guidance only for explicitly covered period then independent trajectory,
D existing guidance extrapolation, E evidence-reconciled final; distinguish persistent level effects
from unsupported persistent growth; do not tune to market prices.

## WP7 — Full-document guidance validation

≥6 complete previously unevaluated earnings releases/equivalent documents, ≥4 issuers, ≥1 foreign,
≥1 without genuine quantitative guidance if available, straightforward and ambiguous statements.
Freeze independently prepared expected commitments before evaluation; do not use extractor output
as ground truth. Label genuine commitments and meaningful negatives (historical actuals, prior
guidance, withdrawals, aspirations, quantified risks, segment figures, non-GAAP vs reported,
FX-neutral, preliminary results, conditional forecasts). Evaluate entire document, one-to-one
matching; report detection precision/recall, commitment-level precision/recall, fully correct
precision/recall, numeric/currency/unit/period/accounting-basis accuracy, duplicates, false
positives per document, false negatives, known ambiguity. Targets: ≥95% commitment-level precision,
≥90% recall; report failures honestly; do not simplify benchmark until it passes.

## WP8 — Isolated component execution

Run-stage stages/equivalent: operating_document_acquisition, historical_operating_kpis,
kpi_definition_continuity, segment_economics, independent_operating_forecast,
guidance_document_acquisition, guidance_reconciliation, management_credibility,
valuation_attribution, forecast_comparison, production_integration_check. Support
inspect/validate/recompute where applicable, plus targeted live public acquisition via
`acquire-operating-documents --live` / `acquire-guidance --live`. Expose inputs/fingerprints,
selected evidence, outputs, refusals/missing info, validation, elapsed time, external calls,
AI calls/expenditure, cache hits/misses. Offline executions make zero external calls; change an
upstream observation and recompute to show genuine downstream change; target <5s per isolated
offline component on existing fixtures.

## WP9 — Financial acceptance and regression tests

Retain NFLX/ADBE/ASML/TSM; add data-rich cases XOM/DAL/one REIT/one industrial using recorded
caches/targeted acquisition; support different methodologies per company. Acceptance: ≥3
economically distinct businesses with genuine guidance-blind quantitative operating forecasts;
≥2 real companies independent operating assumptions transmit to statements/intrinsic value; ≥1
real case material independent-vs-guidance disagreement if exists; ≥1 appropriate refusal from
incompatible KPI definitions/insufficiency; full attribution of four old changes; full-document
guidance benchmark; production/component parity. Unchanged valuation/refusal acceptable; no
threshold manipulation/ticker-specific logic. Mandatory metamorphic tests: guidance removal/change
leaves independent unchanged; eligible KPI changes forecast; unrelated KPI does not; volume/price
at fixed other increases revenue; cost at fixed revenue reduces operating profit; duplicate
evidence no double count; incompatible definitions excluded; future evidence excluded;
deterministic reproduction; temporary guidance not broadcast; missing info not zero; missing
cutoff cannot introduce future evidence; no withheld valuation becomes allocation eligible.
Historical sanity check: ≥2 businesses, earlier cutoff forecasting subsequently reported period,
compare flat baseline, historical financial trend, independent forecast, guidance available at
cutoff, realized results; preserve vintages/no hindsight; diagnostic only, calibration deferred
to Milestone 9.

## WP10 — Deliverables and stopping conditions

`docs/02_development_plan/milestone_7.5.3.1.md`; `docs/audit/m7_5_3_1_acceptance.md`,
`m7_5_3_1_production_integration.md`, `m7_5_3_1_operating_forecasts.md`,
`m7_5_3_1_valuation_decomposition.md`, `m7_5_3_1_guidance_benchmark.md`,
`m7_5_3_1_component_testing.md` + machine-readable JSON; update component-testing guide and
PROGRESS.md. Before finishing: targeted tests, full offline suite once, Ruff check/format changed
files, unfiltered Pylint on changed modules (distinguish existing debt), zero unexpected external
calls offline, reconcile Markdown tables to JSON, no private balances/credentials/sensitive cache
files committed, commit coherent packages and push to main. Final response: production
discrepancies repaired; before/after four valuations; independent driver-only vs guidance
contribution; historical KPI coverage/comparable periods by company; full-document guidance
precision/recall; acceptance objective status; unresolved financial limitations; component runtimes;
AI expenditure; readiness verdict for Milestone 7.5.4A. Stop after 7.5.3.1.
