# Milestone 7.5.3 — Operating Economics, Management Intelligence and Business-Driven Forecasting

## Mission

Move the application beyond financial-statement extrapolation toward economically grounded business
forecasting: understand how a company makes money, what drives revenue/profitability/investment,
which operating indicators matter, whether management executes its promises and allocates capital
well, which assumptions justify forecasts and how those assumptions affect intrinsic value.
Optimize for financial quality, explanatory power and usefulness of underlying research — not for
the number of published valuations or allocation-eligible securities. Preserve all existing
financial safeguards.

## Constraints and economy

- Work directly on `main`; preserve unrelated changes and historical acceptance artifacts.
- Additional live AI expenditure cap: **€1** (reserve ≥€0.30 for final validation). Public financial
  document acquisition is authorized; no paid upgrades/subscriptions.
- Never transmit private portfolio data, accounts, positions, balances or credentials to external AI.
- Reuse recorded reports, evidence and caches. Do not delete shared caches. No full-company reruns
  for ordinary development; no AI planner/valuation invocation for a guidance-parser change.
- Keep execution modes distinct: **INSPECT**, **VALIDATE**, **RECOMPUTE**, **ACQUIRE**.
- Do not start Milestone 7.5.4/7.5.5/8; no global screening, new portfolio optimization or trading.
- Deliverables: this plan plus audit reports under `docs/audit/m7_5_3_*.md`, machine-readable benchmark
  and coverage JSON, component-testing guide update, README/PROGRESS update, tests, lint, commit/push
  coherent work packages; report actual measured results and misses honestly.

## PHASE A — Outstanding financial correctness repair

**WP1. Correct peer-derived financial claim bounds** — Investigate `src/invest/analysis/reliability.py`.
Distinguish direct issuer observation, explicit issuer zero, independently corroborated absence,
deterministic issuer-specific bound, evidence-grounded contractual bound, statistical peer estimate,
analyst assumption and unbounded claim. Preserve peer estimates for conditional sensitivity analysis;
never let peer evidence alone establish a publishable upper bound. Fix zero-percentile defect
(`[0,0,0,0,0,0.08]`); all peers reporting zero does not establish zero for the subject; missing peer
values are not zeros. Require issuer-specific corroboration for publishability. Add regression tests,
recompute AMZN/AVGO and existing cached analyses, report eligibility/publication/expected-return/
portfolio effects (preserve honest coverage reductions), commit separately, €0 AI.

## PHASE B — Understand businesses through operating evidence

**WP2. Operating research baseline** — Do not conflate levels: statements acquired; business
identified; material products/segments; operating KPIs identified; historical KPI observations;
operating economics understood; drivers linked to statements; drivers in forecasts; drivers affecting
valuation. Use NFLX, ADBE, ASML, TSM, NVDA, MSFT, AMZN, GOOG, XOM, DAL, JPM, a REIT (O), one
international company (SAP), plus DE. Avoid full live analyses.

**WP3. Autonomous business-model investigation** — Determine company-specific analyst questions
(revenue mechanism, pricing power, churn/retention, gross margin/operating leverage, investment
requirements, declining/emerging lines, invalidation). Evidence-grounded AI where deterministic
extraction fails; preserve issuer wording/provenance. Materiality by revenue/profit/capital/valuation
sensitivity/growth/downside/uncertainty/acquisition cost — not document frequency.

**WP4. Operating KPI discovery and acquisition** — Use annual/interim reports, 10-K/Q, 20-F/40-F,
8-K/6-K, MD&A, segment tables, presentations, IR releases, industry data; prioritize tables/sections.
Check original filing when excerpts are insufficient. Retain canonical identity, issuer terminology,
definition, unit, scale, period, scope, segment/geography, source, locator, available-at, history,
definition changes, confidence, interpretation. Preserve stock/flow, quarterly/annual, reported/
constant-currency, levels/growth, gross/net additions, capacity/utilization, bookings/revenue,
forecast/actual distinctions. Acquire ≥3 comparable annual or several quarterly observations where
possible; never fabricate discontinued metrics.

**WP5. Segment-level economics** — For material segments: revenue/growth/operating income/margin,
capital employed/capex, KPIs, customers, pricing/cost drivers, investment needs, geography, outlook,
competitive threats, dependencies. Reconcile to consolidated statements, preserve unallocated items,
eliminations, shared assets, reorganizations and dimensions. Do not infer segment profitability from
revenue shares or treat geography as segments without evidence. Distinguish growth/mature, profitable/
loss-making, recurring/cyclical, capital-light/heavy, subsidizing/cash-generating/uncertainty-driving
segments; deterministic code validates ownership/compatibility/arithmetic; retain segment research
even when SOTP unsupported.

## PHASE C — Management guidance and historical execution

**WP6. Guidance document acquisition** — Investigate low guidance coverage; distinguish genuinely not
issued, not discovered, not acquired, not retrieved, results confused with guidance, unsupported
wording, wrong period/unit/scale, rejected commitment, missing propagation. Acquire quarterly/annual
releases, 8-K Item 2.02 exhibits, 6-K, presentations, capital markets day material, permitted
transcripts, official outlook publications. Build lightweight guidance-only acquisition independent of
full research/valuation/AI.

**WP7. Financial guidance extraction and interpretation** — Support revenue, organic/reported/
constant-currency growth, operating income/margin, gross margin, EPS, cash flow, FCF, capex,
production, customer/segment objectives, investment programs, strategic milestones, long-term goals;
exact/range/floor/ceiling/approximate/directional/qualitative, changes, withdrawals, reaffirmations,
assumptions. Preserve historical actuals vs prior/new/revised guidance vs aspirations/scenarios/analyst
expectations/industry projections/risk boilerplate. Validate subject, fiscal year/quarter, reporting
period, publication date, currency, scale, percent vs pp, adjusted vs statutory, constant-currency vs
reported, segment vs company, forecast vs actual, range endpoints; preserve table context/headings/
footnotes; AI only for semantic disambiguation; deterministic recomputation/validation. Mandatory
regression cases: Deere actual revenue vs genuine net-income outlook; ASML shared-unit range and
annual guidance not extrapolated over seven years; Adobe annual vs updated baseline and expired
quarterly guidance; Netflix commitments and actuals; TSM revenue/investment guidance; a REIT FFO/AFFO
guidance.

**WP8. Independent guidance precision and recall benchmark** — ≥60 diverse real primary-source
examples across ≥8 issuers, including positive/negative cases, revisions/withdrawals/reaffirmations,
mixed actual/future, periods, non-GAAP, currency-neutral, currencies, ranges, qualitative, boilerplate,
competitor/industry. Independent labels (not parser output); holdout subset; retain failures. Measure
detection precision/recall/F1, metric/numerical/unit/period/issuer/accounting-basis/revision accuracy,
and complete interpretation separately from detection. Targets: ≥95% precision, ≥90% recall, zero
incorrect material numerical transformations, zero future leakage; report numerators/denominators,
limitations and failures; run independently of company analyses.

**WP9. Management promise ledger and credibility** — Track original commitment, publication, target
period/definition/range, revisions, withdrawal, actual, first-availability date, comparable basis,
verification/attribution. Do not count repeated references as separate predictions or erase originals
after revision. Distinguish original vs latest accuracy, revision frequency/magnitude, directional
optimism, range width, objective delivery/deadline adherence. Match only compatible periods/basis/
currencies/segments/continuing operations/definitions; evaluate range containment, distance from
range and midpoint; avoid artificial credibility from wide ranges; separate execution, forecast
accuracy, shocks, regulation, M&A, exceptions, definition changes; withhold authoritative scores for
small/incompatible/incomplete samples; expose evidence. Reconstruct ≥3 historical ledgers for
different business models incl Netflix and Adobe; investigate implausible results.

## PHASE D — Management quality, governance and capital allocation

**WP10. Management evidence acquisition** — Improve evidence to management analysis and existing
`invest.redflags`: DEF 14A/proxy, annual/remuneration reports, governance statements, 8-K management
changes, 20-F governance, insider filings, announcements, releases, capital-allocation presentations,
regulatory disclosures. Prioritize material evidence; do not require premium transcripts. Examine
CEO/CFO tenure, succession, experience, insider ownership/voting, board independence, compensation/
incentives, related-party, insider transactions/pledging, controversies, auditor changes,
investigations, material weaknesses, restatements, shareholder treatment. Preserve point-in-time,
current/former, routine/unusual, allegation/investigation/confirmed, active/remediated, competence vs
integrity. Missing evidence stays unknown; no unsupported accusations.

**WP11. Capital allocation intelligence** — Multi-year allocation across organic reinvestment, R&D,
capacity/maintenance, acquisitions/divestitures, buybacks, dividends, debt repayment/issuance, cash,
SBC/dilution. Evaluate historical/incremental ROIC, reinvestment efficiency, cash conversion, capital
intensity, acquisitions/goodwill/impairments, debt-funded distributions, dividend sustainability,
buyback effectiveness, share-count/net dilution, incentives vs outcomes. Buybacks: gross spend,
shares repurchased/issued, SBC dilution, net reduction, average price, funding — large buyback ≠
distribution/value creation; compare repurchase prices to reliable point-in-time valuation without
hindsight. Acquisitions: consideration/financing/rationale/synergies/segment performance/goodwill/
impairment; avoid causal over-attribution. Balanced evidence-grounded assessment, no opaque aggregate
score hiding contradictions.

**WP12. Red-flag service integration** — Reuse/improve existing `invest.redflags`; do not create a
competing engine. Ensure new operating/management observations reach rules; investigate previously
unavailable diagnostics. Cover revenue quality, cash conversion, receivables/inventory divergence,
margin deterioration, customer/product concentration, leverage/refinancing, dilution, buybacks masking
compensation, poor acquisitions, aggressive accounting, management turnover, incentive misalignment,
persistent guidance misses, structural deterioration, competitive displacement. Distinguish temporary
cyclical, structural, accounting anomaly, evidence-backed concern, hypothesis. Preserve severity/
confidence/lifecycle/evidence/eligibility semantics; affect valuation only through defensible economic
mechanisms/policies, no arbitrary haircuts, no double counting through growth, margin, risk premium,
haircut or duplicate rule penalty.

## PHASE E — Business-driven forecasting

**WP13. Operating-driver forecasts** — Investigate prior ~39.4% forecast-integration result. Derive
material forecast variables from strongest available basis: units × price, customers × ARPC, capacity
× utilization × yield, backlog conversion + demand, subscription base + additions − churn, production
× commodity price, interest-earning assets × margin, occupied area × rent, segment mix, market growth/
share, management outlook with credibility/independent validation, historical relationships. Don't
force decomposition where observations insufficient; AI identifies company mechanisms; deterministic
code validates inputs/formulas/units/identities/scenarios/statements/value. Forecast hierarchy:
verified observations/contracted activity > evidence-supported operating mechanisms > relevant
guidance/independent assessment > historical/industry relationships > explicit evidence-anchored
assumptions > clearly labelled generic fallback. Expose approach per variable; never overwrite better
operating evidence with generic growth; guidance is not unquestionable truth.

**WP14. Forecast horizon and economic constraints** — Distinguish current realized period, remaining
year, explicit guidance horizon, medium-term development, normalization and terminal economics.
Single-period guidance must never automatically become multi-year growth. Validate period alignment,
annual/TTM points, growth, market size/capacity/utilization/share, pricing, margin/leverage, capex,
reinvestment, working capital, incremental returns, terminal growth/reinvestment/financing. Challenge
material departures; require explicit evidence for major margin expansion, high growth with low
reinvestment, capital-intensity reductions, share gains, capacity-breaking growth, cash-conversion
improvements, financing changes. Contradictions: investigate, preserve competing interpretations, widen
scenarios, refuse unsupported central assumptions; don't resolve solely by lowering confidence.

**WP15. Management guidance vs independent forecasts** — Compare outlook, independent forecast,
history, industry conditions and dependency scenarios; reconcile agreement/disagreement, evidence,
period mismatches, assumptions needed to meet/miss guidance; produce implied operational requirements
where justified (Q4 revenue, production, margin, backlog conversion, customer additions, cost cuts)
preserving seasonality/realized periods. Never force agreement with consensus or market price;
maintain valuation freeze-before-external behavior.

**WP16. Dependency and valuation transmission** — Connect operating intelligence to recursive
economic dependency graph: factor → exposure → operating driver → revenue/cost/investment →
statements → cash flow → intrinsic value (e.g., semiconductor capex → orders/backlog/shipments;
fuel prices → fuel expense → airline margin → cash flow → value). Use existing graph compilation,
sensitivity hierarchy and scenario machinery; avoid double counting operating forecasts, guidance,
macro overlays and dependency schedules. Preserve qualitative dependencies when quantitative
transmission unsupported. Compare historical baseline, operating-driver, guidance, combined,
dependency-adjusted scenarios and final integrated valuation; report changes in revenue, margin,
reinvestment, cash flow, value, uncertainty and eligibility; identify interactions; demonstrate
numerical transmission through production code, not report appearance; diagnostic transmission may be
labelled where authoritative valuation is withheld for an unrelated accounting reason.

## PHASE F — Component-level acceptance and actual analytical quality

**WP17. Isolated development capabilities** — Independently executable stages for business model,
KPI discovery/extraction/normalization, segment economics, guidance acquisition/extraction/
reconciliation, promise ledger/credibility, governance evidence, capital allocation, red-flag context,
operating forecast, guidance application, forecast validation, dependency transmission, valuation
attribution. Use the same production functions and validation as ordinary analysis; no duplicate
developer-only calculations. Demonstrate upstream perturbation changes downstream calculations.
Report frozen input, function, output, evidence, validation failures, time, external requests, AI calls,
cost; target <5s per offline component. Use recorded AI responses; eval-role only for interpretation
quality.

**WP18. Financial regression cases** — Using recorded evidence and targeted public documents,
demonstrate Netflix (operating/content economics, drivers, guidance, commitments, corrected
credibility, content capex implications), Adobe (subscription indicators, ARR/RPO, current outlook,
period alignment, expired guidance removal, dilution/buyback, independent vs management outlook), ASML
(operating indicators, bookings/backlog/installed base, correct revenue range, no multi-year
broadcasting, capacity/cycle), TSM (capacity/investment, guidance, capital intensity, growth vs
reinvestment, currency/period preservation), XOM and DAL (distinct economics, production/fuel,
opposite-direction support, commodity vs operational assumptions), financial institution or REIT
(specialized indicators/guidance/methodology, no inappropriate industrial assumptions), plus ≥2
previously unused business models/companies frozen before evaluation. Preserve first-run failures and
post-repair results; no ticker-specific production logic.

**WP19. Metamorphic and numerical validation** — Tests: higher volume/price → higher revenue at fixed
inputs; higher input costs → lower operating profit; utilization respects capacity; backlog not
recognized twice; higher reinvestment lowers immediate FCF; one-year guidance change does not set all
future growth; realized quarter not forecast again; revised commitment preserves original; annual
guidance not matched to quarterly actuals; non-GAAP not compared to GAAP actuals; currency-neutral not
reported; duplicate statements do not multiply guidance hits; missing observations not zero; missing
management evidence not good management; single temporary shock not structural deterioration; no
double counting; identical evidence/assumptions reproduce deterministic forecasts/valuations. Edge
cases: incompatible periods, negative earnings, loss-making segments, changing definitions.

## PHASE G — Coverage and integrated acceptance

**WP20. Portfolio-wide evidence recovery** — Apply improved lightweight operating/guidance/management
components to the 47 research-eligible operating issuers and existing packages, prioritizing materiality
and available evidence; no 47 full analyses, no valuation prerequisite. Measure KPI availability/depth,
segment economics, guidance documents/current interpretation/historical commitments, management
execution/governance/capital allocation, red-flag diagnostic coverage, operating-driver forecast
availability/application, valuation transmission, remaining forecast blockers; report issuer counts and
applicable NAV-weighted denominators; distinguish available/acquired/interpreted/incorporated/
demonstrably affecting valuation. Perform final offline coverage calculation; preserve private data
protections; report allocation eligibility changes separately; do not weaken restrictions.

**WP21. Acceptance objectives** — Use existing independent benchmark where applicable; measured
before/after for operating, guidance, management and forecast items. Aspirational: ≥80% accessible
material KPI observations recovered; ≥90% accessible material guidance recall; ≥95% guidance detection
precision; ≥80% accessible material management evidence in applicable categories; material improvement
over 39.4% forecast integration; ≥4 real businesses operating-driver-to-forecast transmission; ≥3 real
businesses traceable operating evidence affecting valuation; ≥3 historical credibility
reconstructions; zero known unsupported material numerical claims; zero future leakage; no accounting/
valuation eligibility regression. Report numerators/denominators/evidence; do not exclude fails or
invent KPI/valuation changes; unchanged valuation can be appropriate; classify misses (public disclosure,
acquisition, extraction, interpretation, definition incompatibility, integration, methodology, budget).

## Deliverables

`docs/02_development_plan/milestone_7.5.3.md`; audit reports:
`m7_5_3_peer_bound_correction.md`, `m7_5_3_operating_economics.md`,
`m7_5_3_guidance_benchmark.md`, `m7_5_3_management_execution.md`,
`m7_5_3_forecast_attribution.md`, `m7_5_3_component_testing.md`,
`m7_5_3_acceptance.md`; machine-readable benchmark/coverage results; component-testing guide update;
README/PROGRESS update; preserve historical artifacts; no private data or restricted documents;
targeted tests, guidance benchmark, metamorphic tests, full offline regression, Ruff check/format,
Pylint on changed modules; report actual measured results; commit/push coherent packages; no unrelated
cleanup.

## Execution order and stopping rule

1. Correct peer bounds. 2. Research baseline. 3. Recover useful KPIs. 4. Targeted guidance acquisition.
5. Correct guidance interpretation and historical reconciliation. 6. Management/capital allocation
intelligence. 7. Operating evidence to forecasts. 8. Demonstrate valuation transmission. 9. Measure
portfolio improvements. 10. Final validation/documentation. Stop after Milestone 7.5.3; do not start
subsequent milestones (peer discovery, geopolitical news infrastructure, global screening or
portfolio-wide live research experiments).

### Completion questions (to answer in final report)

1. Which previously missing business-specific operating information was recovered?
2. Which required new acquisition?
3. How accurately does the system extract management guidance?
4. Can it distinguish promises from reported results?
5. Can it independently evaluate historical execution?
6. Can it explain capital allocation?
7. Which operating drivers genuinely influence forecasts?
8. Which assumptions remain generic fallbacks?
9. How much does operating intelligence influence intrinsic valuation?
10. Which research weaknesses most limit portfolio usefulness?
11. What is the measured portfolio research coverage improvement?
12. How much time and money does independent component development require?
