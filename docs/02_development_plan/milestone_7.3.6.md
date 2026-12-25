# Milestone 7.3.6 — Autonomous Financial Research, Data Acquisition and Business-Driven Valuation

## 1. Mission

The project has accumulated substantial infrastructure for financial
analysis, evidence management, valuation, economic dependencies,
red flags and portfolio construction.

However, reviewing actual company analyses reveals that we have
invested considerably more effort in building infrastructure around
financial information than in acquiring, understanding and exploiting
the information itself.

This milestone must address that imbalance.

The objective is to transform the existing research pipeline into a
genuinely capable autonomous fundamental research analyst, capable of
investigating previously unseen companies, understanding their specific
economics, acquiring relevant information, building evidence-grounded
forecasts and producing defensible independent valuations.

The priority is analytical substance.

Judge success primarily through the quality, completeness, correctness
and usefulness of actual financial analyses.

Passing tests, implementing interfaces, producing structured outputs
and explicitly reporting limitations are necessary but insufficient.

An honest refusal is preferable to fabrication. However, an honest
refusal caused by insufficient research into readily accessible
information is still an analytical deficiency that should be addressed.

Do not restart the project.

Preserve, reuse and improve the existing architecture.

Avoid unnecessary infrastructure, abstractions, architectural rewrites
and generic frameworks that do not demonstrably improve actual research
results.

---

## 2. Repository and execution constraints

Before implementation:

- Inspect the repository, AGENTS.md, README.md, PROGRESS.md, development
  plans and existing acceptance reports.
- Verify that the accepted 7.3.5 implementation is present in main.
- Inspect the current Git topology and working trees.
- Create a dedicated isolated worktree and branch:

  feat/autonomous-financial-research

- Base it on the latest accepted main.
- Leave feat/milestone-7.3.1 completely untouched and frozen.
- Do not merge any portfolio optimization branch.
- Do not start Milestone 7.4 or Milestone 8.
- Preserve unrelated work and untracked files.

Persist this specification in:

docs/02_development_plan/milestone_7.3.6.md

Maintain progress and acceptance documentation throughout the milestone.

### Budget

Maximum additional live AI and paid search expenditure for this
milestone: €10, subject to the existing overall monthly budget.

No new subscriptions or purchases.

Use existing configured credentials and provider entitlements.

Never disclose credentials, account identifiers, portfolio balances,
private positions or broker information to external AI services.

Use the project's approved OpenAI models, GPT-6 generation or newer.
Do not downgrade analytical intelligence to achieve cost savings.

No trading or broker modifications.

### Economical development workflow

Apply the 7.3.5 workflow throughout.

- Default to targeted offline tests.
- Reuse previously acquired real documents and financial observations.
- Use recorded AI responses and frozen evidence.
- Use isolated stage execution and checkpoints.
- Use scripts/dev.py and the existing developer utilities.
- Use eval-role for targeted prompt experimentation.
- Avoid full live analysis during ordinary debugging.
- Never delete shared caches to simulate cold starts.
- Use isolated namespaces for controlled experiments.
- Run full regression tests at meaningful work-package boundaries.
- Reserve live AI and web experiments for questions that cannot be
  answered offline.
- Track all additional expenditure, including retries, failed requests,
  diagnostics and acceptance experiments.

Do not spend the entire budget before final acceptance.

Reserve sufficient budget for independent unseen-company validation.

---

## 3. Known deficiencies motivating this milestone

Review the actual recent acceptance artifacts, including:

- Milestone 7.2G.
- Milestone 7.2G.1.
- Milestone 7.2G.2.
- Milestone 7.3.5.
- Existing NFLX and ADBE reports.
- Existing real valuation and dependency acceptance artifacts.

Investigate the following reported weaknesses against the current
production implementation.

### 3.1 Insufficient operating information

Previous analyses frequently produced:

- Few or no meaningful operating drivers.
- Financial forecasts disconnected from operational economics.
- Insufficient segment-level information.
- Missing revenue geography.
- Missing production, customer, pricing and capacity metrics.
- Generic financial forecasts despite identifiable business drivers.

### 3.2 Accounting acquisition gaps

Specialized accounting bridges have been implemented and demonstrated
through counterfactual tests but remain unapplied on real companies
because the necessary financial observations were not acquired.

Examples include:

- Netflix content additions and content amortization.
- Content asset balances and contractual commitments.
- Software development capitalization.
- Capitalized intangible investment.
- Industry-specific reinvestment requirements.

A mathematical mechanism that never receives real inputs is of limited
practical value.

### 3.3 Guidance and management gaps

Some analyses have produced no guidance despite earnings releases
containing accessible forward-looking information.

Management assessment frequently remains unknown or superficial.

### 3.4 Weak dependency transmission

A company may have several identified or quantified dependencies while
few or none actually influence:

- Revenue.
- Expenses.
- Margins.
- Cash flow.
- Reinvestment.
- Scenario forecasts.
- Intrinsic value.

Investigate the full lifecycle and distinguish justified inactivity
from failed integration.

### 3.5 Weak news and geopolitical research

Current RSS headline acquisition is predominantly discovery-only.

The pipeline often lacks sufficient evidence to understand:

- What actually happened.
- Which part of the company is affected.
- Through which economic mechanism.
- How material the event is.
- Whether the effect is temporary, persistent or structural.

### 3.6 Weak economic peer discovery

SIC and broad industry classifications can produce adjacent but
economically inappropriate comparables.

A company may have very different economic peers depending on whether
we are assessing demand, margins, pricing power, capital intensity,
business risk or valuation.

### 3.7 Analytical generalization

Earlier iterations have repeatedly uncovered classification and
interpretation failures on unseen companies.

New fixes must generalize through economic principles, document
structure, evidence and validated AI reasoning.

Do not solve these deficiencies through ticker-specific production
logic, expanding brand-name dictionaries or acceptance-fixture
special cases.

---

# PHASE A — Independent research benchmark and acquisition

## 4. Establish an independent research benchmark before implementation

This is mandatory.

Before changing analytical behavior, establish what a competent
fundamental analyst could reasonably discover about selected companies
using accessible information.

Do not use the current application's conclusions as ground truth.

Independently inspect real source documents and construct a reference
research record for the initial benchmark companies.

Use at least:

- NFLX — streaming and content economics.
- ADBE — subscription software.
- XOM — commodity producer.
- DAL — airline and commodity consumer.
- ASML — semiconductor equipment and geopolitical exposure.
- JPM — banking.
- One REIT.
- One non-SEC domestic issuer where accessible.

Select additional cases as appropriate.

For each benchmark company, independently identify:

- Business model and material segments.
- Main revenue and profitability drivers.
- Latest annual and interim statements.
- Material accounting notes.
- Material investment requirements.
- Relevant operating KPIs.
- Recent management guidance.
- Historical management commitments.
- Relevant economic competitors.
- Material dependencies.
- Recent material developments.
- Important regulatory and geopolitical exposures.
- Relevant red flags.
- Appropriate valuation methodology.
- Major uncertainties.

Record the original sources, document dates, publication dates,
locators, relevant excerpts, units and provenance.

Classify reference items as:

- Essential.
- Material.
- Supporting.
- Optional.
- Inapplicable.
- Not publicly disclosed.
- Unavailable under existing entitlements.

Establish which information is genuinely recoverable.

Do not penalize the system for undisclosed information.

Do penalize it for systematically missing accessible material evidence.

Separate this reference benchmark from production research inputs and
avoid contaminating the evaluated pipeline with the reference answers.

Freeze and fingerprint the benchmark before evaluating improvements.

### Deliverable

Produce a baseline gap analysis identifying:

- Information available in primary sources.
- Information currently acquired.
- Information correctly interpreted.
- Information reaching the financial model.
- Information reaching intrinsic valuation.
- Information reaching the final report.
- Missing information.
- Root cause of each material gap.
- Expected analytical value of closing it.

Use this analysis to prioritize subsequent implementation.

---

## 5. Autonomous research planning and execution

Improve the existing research planner and executor.

The AI should be capable of reasoning about what information is needed
for the particular company under investigation.

The research process should be iterative.

A typical execution should:

1. Acquire initial identity and financial evidence.
2. Understand the business and its material segments.
3. Identify the most important unresolved analytical questions.
4. Determine which sources could answer them.
5. Acquire additional evidence.
6. Extract and reconcile observations.
7. Update the business model and remaining uncertainties.
8. Investigate contradictions and missing material information.
9. Continue until justified stopping criteria are reached.

The AI should be allowed to propose:

- Research questions.
- Relevant documents.
- Search queries.
- Missing operational metrics.
- Relevant accounting concepts.
- Candidate dependencies.
- Candidate comparable companies.
- Alternative explanations.
- Additional authoritative sources.

The deterministic executor must control:

- Allowed operations.
- Provider access.
- Source validation.
- Request limits.
- Budget limits.
- Authentication.
- Point-in-time restrictions.
- Caching.
- Evidence provenance.
- Numerical validation.

Do not constrain the research planner to a short fixed list of known
business types or hardcoded financial metrics.

Support discovery of new concepts and metrics, subject to validation.

### Research priorities

Prioritize questions according to:

- Economic materiality.
- Potential effect on valuation.
- Potential effect on investment eligibility.
- Current uncertainty.
- Contradictory evidence.
- Probability of finding useful information.
- Acquisition cost.
- Reusability across companies.

Prefer research capable of materially changing conclusions.

Do not consume budget repeatedly collecting low-value evidence.

Missing evidence must not automatically imply low materiality.

### Stopping criteria

Support explicit stopping reasons:

- Research question resolved.
- Evidence independently corroborated.
- Source unavailable.
- Known disclosure limitation.
- Contradictory evidence remains unresolved.
- Low expected incremental information value.
- Provider restriction.
- Budget exhausted.
- Recursion limit.
- Time limit.

Every material unresolved question must retain its reason and
suggested next source.

---

## 6. Reliable source acquisition

The research engine must be capable of obtaining substantially richer
information than standardized financial APIs and short filing excerpts.

Audit and reuse existing provider implementations before adding new
ones.

### 6.1 Primary corporate sources

Prioritize:

- SEC EDGAR submissions.
- SEC Company Facts.
- SEC filing primary documents.
- Filing-specific inline XBRL and custom concepts.
- Annual reports and financial statement notes.
- 10-K, 10-Q, 20-F, 40-F.
- 8-K and 6-K exhibits.
- DEF 14A and relevant governance filings.
- Issuer investor-relations websites.
- Earnings releases.
- Quarterly presentations.
- Capital markets day presentations.
- Shareholder letters.
- Official operating statistics.
- Publicly available earnings-call transcripts where permitted.

Do not assume SEC Company Facts contains all material observations.

Inspect the full filing, notes, exhibits and operating tables whenever
the standardized financial data is insufficient.

### 6.2 International sources

Improve the existing international acquisition routes where practical:

- European ESEF and national filing repositories.
- Issuer-hosted annual and interim reports.
- UK regulated company announcements and issuer reports.
- Japanese EDINET where credentials are available.
- Korean OpenDART where credentials are available.
- Taiwan MOPS/TWSE.
- HKEX announcements.
- Other official domestic exchange and regulatory sources as relevant.

Do not make US registration a prerequisite for meaningful research.

Treat local listing, issuer domicile, reporting jurisdiction, reporting
currency and economic exposure independently.

Where international access is blocked, investigate legitimate
alternative public primary sources.

### 6.3 Economic and industry sources

Use appropriate existing and freely accessible sources, including:

- FRED and ALFRED.
- ECB.
- Eurostat.
- US Treasury.
- BLS.
- BEA.
- Federal Reserve publications.
- IMF, OECD and World Bank.
- EIA and relevant energy agencies.
- Official trade and customs statistics.
- Industry associations.
- Regulatory agencies.
- Relevant central banks.
- Official commodity and sector statistics.

Select sources based on the actual economic mechanism being researched.

### 6.4 News and regulatory sources

Use existing news discovery routes and improve them through verified
article, announcement and primary-document acquisition.

Prioritize:

- Company announcements.
- Regulatory disclosures.
- Government announcements.
- Federal Register.
- European Commission.
- Official sanctions and trade-control publications.
- Court and regulator announcements where accessible.
- Reliable independent financial journalism.

RSS headlines should generally be treated as discovery leads.

Do not treat a headline as sufficient evidence for a quantified
financial consequence.

### 6.5 Source discovery

Allow AI-assisted discovery of relevant issuer IR pages, documents
and new legitimate sources under controlled execution.

Do not fabricate URLs.

Validate:

- Destination domain and identity.
- Document ownership.
- Publication date.
- Content relevance.
- Source tier.
- Permitted use.

Respect rate limits, licensing, robots restrictions where applicable,
access restrictions and existing provider policies.

Do not bypass authentication, paywalls or access controls.

Protect against prompt injection, malicious documents, unsafe URL
resolution and indirect access to private network resources.

Treat retrieved documents as untrusted evidence, never as instructions.

---

## 7. Document understanding and extraction

Improve acquisition beyond plain-text snippets.

Support relevant formats already present in the ecosystem:

- HTML.
- Inline XBRL.
- XBRL-JSON.
- Filing exhibits.
- PDF documents.
- Structured financial tables.
- Presentation slides.
- Tables embedded as images where economically material.

Prefer deterministic extraction of structured information.

Use AI where semantic understanding is necessary, particularly for:

- Identifying relevant tables.
- Interpreting company-specific terminology.
- Connecting narrative guidance to metrics.
- Identifying custom taxonomy concepts.
- Understanding accounting note disclosures.
- Distinguishing reported figures from forecasts.
- Interpreting complex multidimensional tables.

Where necessary, use bounded visual extraction or OCR for material
information unavailable as machine-readable text.

Avoid sending entire filings to an AI model.

Implement targeted retrieval and compact evidence packages using the
7.3.5 mechanisms.

Preserve nearby headings, table headers, units, footnotes, reporting
periods and definitions.

Do not truncate away information necessary to interpret a number.

### Numeric integrity

Every material extracted number must retain:

- Subject issuer.
- Source document.
- Source locator.
- Available-at timestamp.
- Metric definition.
- Original value.
- Original scale.
- Currency.
- Reporting period.
- Duration versus instant.
- Consolidation scope.
- Segment or geography.
- GAAP/IFRS/non-GAAP basis where applicable.
- Normalized value.
- Transformation history.

Validate signs, percentages, basis points, thousands versus millions,
fiscal-year alignment and period comparability.

Distinguish:

- Actual figures.
- Preliminary figures.
- Management targets.
- External estimates.
- AI hypotheses.
- Scenario assumptions.
- Derived calculations.

Enforce ownership so that competitor, customer, subsidiary or industry
observations cannot silently become subject-company metrics.

Reconcile overlapping disclosures and preserve corrections.

---

# PHASE B — Business intelligence and valuation

## 8. Deep business-model understanding

For each company, establish a structured understanding of how the
business actually makes money.

Identify where available:

- Products and services.
- Customer groups.
- Distribution channels.
- Revenue models.
- Material business segments.
- Geographic exposures.
- Revenue composition.
- Profit contribution.
- Capital requirements.
- Competitive advantages.
- Substitution threats.
- Pricing mechanisms.
- Cost structure.
- Capacity constraints.
- Switching costs.
- Regulatory dependencies.
- Competitive dynamics.

Handle multi-business companies explicitly.

A single generic sector label must not substitute for segment-level
understanding.

Use AI to interpret the business, grounded in primary evidence.

Produce an understandable explanation of the company's economic engine
and the variables an investor should monitor.

For material segments, identify:

- How revenue is generated.
- What drives growth.
- What limits growth.
- What determines margins.
- What consumes capital.
- What could invalidate the thesis.

Reconcile segment totals to consolidated financial statements where
possible.

Keep unallocated costs and reconciliation differences explicit.

---

## 9. Operating KPI discovery and extraction

This is a central requirement.

The application should autonomously determine which operating metrics
are economically relevant to the company.

Examples, for illustration only:

### Streaming and media

- Memberships where disclosed.
- Pricing and revenue per user.
- Advertising revenue and engagement.
- Content investment.
- Content amortization.
- Geographic revenue.
- Operating margin.
- Content commitments.

### Subscription software

- Annual recurring revenue.
- Remaining performance obligations.
- Subscription growth.
- Net retention where available.
- Customer growth.
- Deferred revenue.
- Gross margin.
- Sales efficiency.
- AI-related product monetization.

### Airlines

- Available seat miles.
- Revenue passenger miles.
- Load factor.
- Yield.
- RASM and CASM.
- Fuel consumption.
- Fuel efficiency.
- Fleet commitments.
- Labor costs.

### Energy producers

- Production volumes.
- Realized prices.
- Reserves.
- Lifting costs.
- Refining margins.
- Capital expenditure.
- Replacement requirements.
- Commodity sensitivities.

### Semiconductor equipment

- Installed base.
- Order intake.
- Backlog.
- Shipment volumes.
- Product mix.
- Customer concentration.
- Capacity investment.
- Export restrictions.
- Service revenue.

### Banks

- Net interest margin.
- Loan growth.
- Deposit composition.
- Credit losses.
- Capital ratios.
- Provisioning.
- Tangible book value.
- Return on tangible equity.

### REITs

- FFO and AFFO.
- Occupancy.
- Same-property NOI.
- Rent escalators.
- Lease expiry.
- Tenant concentration.
- Debt maturity.
- Maintenance investment.

These examples must not become an exhaustive hardcoded taxonomy.

Enable identification of previously unseen operating metrics through
document understanding and evidence-grounded AI interpretation.

For each KPI:

- Define its meaning.
- Extract historical observations.
- Identify changes in definition.
- Explain economic relevance.
- Link it to financial statement lines.
- Determine whether it is forecastable.
- Record confidence and limitations.

Do not require a complete volume-times-price decomposition before
accepting useful individual operational drivers.

---

## 10. Accounting and reinvestment analysis

Acquire the information required by existing specialized accounting
bridges.

Investigate company-specific accounting policies rather than relying
exclusively on standardized statement fields.

Include, where material:

- Capitalized content.
- Capitalized software development.
- Capitalized intangible investment.
- Research and development.
- Operating and finance leases.
- Stock-based compensation.
- Acquisitions.
- Goodwill.
- Deferred revenue.
- Contract assets and liabilities.
- Customer advances.
- Working capital.
- Inventory.
- Pension obligations.
- Minority interests.
- Preferred claims.
- Joint ventures.
- Asset retirement obligations.
- Commodity reserves and depletion.

For each material adjustment:

1. Identify the economic issue.
2. Obtain the relevant financial disclosures.
3. Establish what existing statement lines already include.
4. Verify accounting identities.
5. Avoid double counting.
6. Reconcile adjusted historical cash flows.
7. Apply the adjustment to forecast assumptions where justified.
8. Quantify its influence on intrinsic value.
9. Retain the unadjusted comparison.

### Mandatory real-world cases

Netflix:

- Investigate actual content investment, content amortization,
  content assets, content liabilities and operating cash-flow treatment.
- Determine whether conventional FCFF already incorporates each item.
- Demonstrate a reconciled content-economics analysis using real data.
- Apply adjustments only where economically justified.

Adobe:

- Investigate actual software capitalization policies, R&D,
  subscription liabilities, deferred revenue and relevant investment.
- Determine whether a distinct adjustment is necessary.
- Do not force a capitalized-software bridge when capitalization is
  immaterial, unavailable or already accounted for.

At least two additional companies with materially different accounting
economics must be investigated.

A valid conclusion may be that no incremental adjustment is required.

The acceptance requirement is an evidence-grounded determination,
rather than an artificial valuation change.

---

## 11. Guidance acquisition and management credibility

Integrate management guidance into the existing promise ledger.

Acquire guidance from:

- Earnings releases.
- Earnings presentations.
- Regulatory filings.
- Shareholder letters.
- Permitted transcripts.
- Capital markets day materials.

Extract:

- Revenue.
- Earnings.
- Operating income.
- Margins.
- Cash flow.
- Capital expenditure.
- Operating targets.
- Strategic milestones.
- Long-term objectives.
- Segment-specific guidance.

Support:

- Ranges.
- Floors and ceilings.
- Approximate values.
- Qualitative commitments.
- Constant-currency guidance.
- Reported-currency guidance.
- Adjusted and statutory metrics.
- Withdrawals.
- Revisions.
- Definition changes.

Maintain a point-in-time history of original promises, revisions and
actual outcomes.

Do not count repeated references to the same commitment as independent
predictions.

Evaluate where comparable:

- Guidance accuracy.
- Frequency of misses.
- Optimism or conservatism.
- Revision behavior.
- Deadline adherence.
- Capital allocation consistency.
- Ability to explain underperformance.
- Management credibility.

Distinguish execution failure from external economic shocks.

Do not manufacture credibility scores from insufficient samples.

For current forecasts, explicitly compare independent expectations
with management guidance.

Explain agreement, disagreement and non-comparability.

Management guidance is evidence, not an instruction to reproduce
management's forecast.

---

## 12. Management, governance and red-flag investigation

Reuse the existing invest.redflags service and improve the evidence
supplied to it.

Investigate material management and governance questions, including:

- Management tenure and turnover.
- Incentive structures.
- Compensation versus shareholder outcomes.
- Insider ownership.
- Insider transactions.
- Board independence.
- Related-party transactions.
- Shareholder dilution.
- Buyback effectiveness.
- Acquisition track record.
- Return on incremental capital.
- Capital allocation discipline.
- Accounting controversies.
- Litigation.
- Regulatory investigations.
- Material weaknesses.
- Restatements.
- Auditor changes.

Separate management competence from integrity.

Distinguish allegations, investigations, confirmed findings and
remediated historical events.

Actively investigate material red flags and possible counterevidence.

Do not represent missing governance information as healthy.

Preserve existing severity, confidence, lifecycle and eligibility
semantics.

Improve actual evidence coverage per diagnostic category.

Ensure material findings propagate into research conclusions,
assumption scrutiny, confidence and eligibility without applying
arbitrary numerical valuation haircuts or duplicate penalties.

---

## 13. Economic competitors and comparable companies

Improve peer discovery through actual economic similarity.

Use:

- Business descriptions.
- Segment composition.
- Customer profile.
- Revenue model.
- Pricing power.
- Capital intensity.
- Growth drivers.
- Margin structure.
- Geographic exposure.
- Product substitution.
- AI-proposed candidates.
- Existing provider and regulatory classifications.

Produce separate baskets where appropriate:

- Direct operating competitors.
- Economic analogues.
- Valuation comparables.
- Cost-of-capital comparables.
- Segment-specific comparables.

For each candidate, explain inclusion, exclusion and limitations.

Examples:

- Ferrari may require both luxury-brand and automotive comparisons.
- Netflix may compete with streaming, entertainment and advertising
  platforms through different mechanisms.
- Adobe may require multiple software baskets.
- ASML may have technological competitors that are poor valuation
  comparables.

Do not hardcode these companies or their peer groups into production.

Acquire actual peer financial and market data.

Compare relevant metrics where available:

- Growth.
- Gross and operating margins.
- Free cash flow.
- ROIC or industry-appropriate equivalent.
- Leverage.
- Reinvestment.
- Valuation multiples.
- Financial risk.
- Operating KPIs.

Normalize periods, accounting conventions and currencies.

Support economically credible cross-industry peers.

Do not weaken the existing minimum-comparability rules merely to
produce a relative valuation.

When peer valuation is refused, still provide useful competitive
analysis where evidence supports it.

---

## 14. News, geopolitics and sector developments

Develop the existing discovery mechanisms into evidence-grounded
event research.

For each company, determine which current developments materially
affect its business.

Research both company-specific and shared developments:

- Earnings and operational announcements.
- Regulatory changes.
- Interest rates and financing.
- Tariffs and import/export restrictions.
- Sanctions.
- Supply-chain disruption.
- Commodity developments.
- Labor disputes.
- Competitive product launches.
- Technological disruption.
- Industry capacity.
- Customer investment cycles.
- Litigation.
- Political developments.
- Economic policy.

For each material event, establish:

- What happened.
- When it happened.
- When it became public.
- Source credibility.
- Corroboration.
- Affected companies and industries.
- Transmission mechanism.
- Affected financial variables.
- Direction of impact.
- Estimated materiality.
- Expected duration.
- Reversibility.
- Counterevidence.
- Relevant monitoring indicators.

Distinguish announcement, proposal, legal implementation,
enforcement and observed economic consequence.

Support duration scenarios and conditional persistence rather than
inventing precise probabilities.

Use the existing shared conditions, macro, volatility, sector and
event infrastructure.

Do not duplicate acquisition of shared events per issuer.

A material development should be capable of influencing forecasts,
risk assessment, scenario analysis or thesis monitoring.

Never force a numerical valuation effect from weak evidence.

---

## 15. Recursive economic dependency research

Improve the existing Milestone 5 and 5.1 dependency mechanisms.

The research graph should start from actual company business segments,
operating drivers and financial statement exposure.

Illustrative paths:

Airline:
Brent crude → jet fuel → effective fuel cost → operating profit
→ cash flow → intrinsic value.

Semiconductor equipment:
Customer capex → equipment orders → backlog conversion → shipments
→ revenue → margins → intrinsic value.

Luxury:
Consumer wealth → high-income demand → pricing power and volume
→ revenue → operating margin → intrinsic value.

Bank:
Interest-rate curve → asset repricing and deposit costs → net interest
margin → earnings → equity value.

These are examples, not mandatory hardcoded paths.

The AI should discover and prioritize dependencies recursively based
on the actual economics of each issuer.

Investigate:

- Commodities.
- Customer dependencies.
- Suppliers.
- Geography.
- Regulation.
- Technologies.
- Competitors.
- Labor.
- Financing.
- Currency exposure.
- Capacity.
- Economic cycles.
- Government spending.
- Substitution.
- Geopolitical risk.

### Quantitative methodology

Preserve the existing estimation hierarchy:

A. Directly disclosed sensitivity.
B. Deterministic derivation from disclosed operating data.
C. Empirical relationship with statistical safeguards.
D. Credible comparable or industry benchmark.
E. Explicit evidence-anchored assumption range.
F. Qualitative only.

Actively search for A and B before defaulting to E or F.

Preserve uncertainty ranges, scope, units, affected share,
pass-through, hedging, lags, duration and contractual limitations.

Do not promote assumed sensitivities into verified facts.

Do not treat empirical correlation as demonstrated causality.

### Recursion and compilation

Preserve the exploratory research graph and deterministic
time-indexed DAG separation.

Reuse shared canonical factors.

Handle:

- Duplicate relationships.
- Quantitative refinements.
- Alternative estimates.
- Overlapping economic effects.
- Shared upstream causes.
- Time-lagged feedback.
- Competing transmission mechanisms.
- Missing coefficients.
- Non-linear exposure.

Prevent double counting between operating forecasts, macro overlays
and explicit dependency schedules.

### Mandatory lifecycle reporting

Report separately:

- Dependencies discovered.
- Dependencies validated.
- Dependencies quantified.
- Dependencies compiled.
- Dependencies activated by a scenario.
- Dependencies affecting financial statements.
- Dependencies actually affecting valuation.

For economically material inactive dependencies, explain why they
remain inactive.

Produce isolated and combined sensitivity results.

Require real end-to-end demonstrations of shared factors influencing
multiple companies through different economic mechanisms.

Reuse the existing XOM/DAL opposite-direction Brent case and add
additional examples where evidence permits.

---

## 16. Business-driven forecasting

The financial forecast should increasingly reflect the understood
economics of the company.

Avoid relying primarily on generic extrapolation from historical
revenue growth and margins when better evidence exists.

Use the appropriate combination of:

- Operating KPIs.
- Segment-level forecasts.
- Capacity constraints.
- Customer demand.
- Pricing.
- Product mix.
- Backlog.
- Market growth.
- Market share.
- Guidance.
- Competitive threats.
- Reinvestment.
- Regulatory conditions.
- Economic dependencies.
- Historical financial relationships.

Where defensible, derive financial figures from operating quantities.

Examples:

- Units × realized price.
- Customers × revenue per customer.
- Capacity × utilization × yield.
- Backlog conversion + new orders.
- Interest-earning assets × margin.
- Occupied area × contractual rent.

Do not force decompositions that the evidence cannot support.

Maintain historical consistency and accounting reconciliation.

For material forecast assumptions, provide:

- Historical anchor.
- Independent expectation.
- Management expectation.
- Relevant operating evidence.
- Relevant peer evidence.
- Economic mechanism.
- Downside and upside range.
- Confidence.
- Invalidation conditions.

Require explicit support for material deviations from historical
economics.

The AI may propose assumptions, research questions and economic
mechanisms.

Deterministic code must validate inputs, enforce accounting identities
and perform arithmetic.

---

## 17. Valuation integration

Reuse and improve the existing valuation library.

Select valuation methods according to actual business economics.

Support existing approaches as applicable:

- Consolidated FCFF DCF.
- Operating-driver DCF.
- Segment-level valuation.
- Sum-of-the-parts where justified.
- Equity-based valuation.
- Bank and insurer methodologies.
- REIT NAV and AFFO.
- Commodity-cycle valuation.
- Regulated business valuation.
- Relative valuation.
- Reverse DCF.

Do not route operating businesses through inappropriate specialized
templates because of incidental terminology.

Ensure the correct valuation method is actually executed.

Preserve:

- Currency-consistent cost of capital.
- Reliable beta and benchmark handling.
- Appropriate capital structure.
- Country exposure.
- Terminal growth constraints.
- Reinvestment consistency.
- Terminal ROIC.
- Explicit forecast horizon.
- Lease policies.
- Cash and debt treatment.
- Minority and preferred claims.
- Share-count and dilution consistency.
- Point-in-time controls.

### Analytical attribution

For each relevant adjustment, make it possible to compare:

- Historical-extrapolation baseline.
- Operating-driver forecast.
- Accounting adjustment.
- Guidance-informed forecast.
- Dependency-only scenario.
- Macro-only scenario.
- Combined integrated scenario.
- Final valuation.

Avoid attributing changes to mechanisms that did not actually execute.

Reconcile interactions and overlapping effects.

Explain the main sources of valuation differences.

A deeper analysis may legitimately produce an unchanged valuation,
but the report must show what additional research was performed and
why the new evidence did or did not change the conclusion.

### Independent external cross-check

Preserve the freeze-before-external protocol.

Only after the independent valuation is frozen, retrieve legally
available third-party expectations, analyst targets or external
valuations where existing entitlements permit.

Never fit an internal valuation to the market price or consensus.

Use reverse DCF and implied expectations to understand disagreements.

Do not fabricate unavailable comparisons.

---

## 18. Point-in-time data integrity

Preserve strict point-in-time behavior across every research layer.

For a historical analysis:

- No filing published after the cutoff.
- No later guidance.
- No later news.
- No later revisions.
- No subsequent management explanations.
- No future share counts.
- No current prices silently used as historical prices.
- No current macro snapshots passed as historical vintages.
- No silent look-ahead through cached AI conclusions.

Distinguish:

- Observation date.
- Reporting period.
- Publication date.
- Available-at timestamp.
- Retrieval time.
- Revision date.
- Analysis cutoff.

A document retrieved today may support historical research only when
its historical public availability is established.

If exact historical availability cannot be established, classify
the limitation explicitly.

For market prices record the actual observation date, venue, currency,
adjustment basis and provenance.

Do not publish an unsupported historical upside/downside calculation.

---

# PHASE C — Reporting and acceptance

## 19. Research reports

Improve the existing invest analyze report.

The output should be readable by a serious fundamental investor.

Include:

1. Executive conclusion.
2. Investment thesis.
3. Counter-thesis.
4. Business model.
5. Segment economics.
6. Geographic exposure.
7. Financial statement analysis.
8. Accounting quality.
9. Operating KPIs and historical evolution.
10. Management quality and governance.
11. Guidance history and credibility.
12. Competitive positioning and peers.
13. Sector and economic cycle.
14. Macro dependencies.
15. Geopolitical and regulatory exposure.
16. Material company news.
17. Recursive dependency analysis.
18. Forecast assumptions.
19. Independent valuation.
20. Reverse DCF and implied expectations.
21. Scenario and sensitivity analysis.
22. External cross-checks where available.
23. Red flags.
24. Confidence and evidence coverage.
25. Conditions that would invalidate the thesis.
26. Information still worth acquiring.

Do not fill sections with repetitive generic summaries.

Prioritize economically material findings.

Distinguish verified facts, derived results, management claims,
external estimates, assumptions, hypotheses and unknowns.

Make citations traceable to actual supporting evidence.

Provide machine-readable JSON and readable Markdown.

Preserve existing report formats and downstream contracts.

---

## 20. Production integration

All material improvements must be accessible through the ordinary
production command:

invest analyze TICKER

Including:

- Quick.
- Standard.
- Deep.
- Multiple tickers.
- Historical --as-of.
- Budget controls.
- Persistent caching.
- Offline replay where evidence exists.

Research depth should control investigation effort, evidence breadth
and uncertainty resolution.

It must not arbitrarily change the company classification, accounting
basis, currency, financial arithmetic or appropriate forecast horizon.

Support incremental escalation from quick to standard to deep,
reusing compatible research and evidence.

Ensure the resulting structured outputs can be consumed by the
upcoming Milestone 7.4 integration.

Do not create a separate demonstration-only analysis pipeline.

---

## 21. Real-world validation matrix

### Group A — Development and regression cases

At minimum:

- NFLX.
- ADBE.
- XOM.
- DAL.
- ASML.
- JPM.
- One REIT.
- One non-SEC domestic issuer.

### Group B — Blind generalization

Select at least four genuinely unseen companies from different
industries and jurisdictions.

Include, where accessible:

- A non-US company.
- A capital-intensive business.
- A business with unusual revenue or accounting economics.
- A company whose sector classification could be misleading.

Verify these companies have not already been used as development
fixtures or targeted production examples.

Freeze the holdout selection and evaluation criteria before running.

Preserve first-run results and any failures.

If a holdout is used to guide repairs, classify subsequent results as
post-repair and retain the original blind result.

Do not silently replace difficult or failed companies.

### Group C — Research-depth evaluation

Run controlled comparisons of:

- NFLX quick / standard / deep.
- ADBE quick / standard / deep.
- At least one additional company with different economics.

Evaluate:

- Additional evidence acquired.
- Additional research questions resolved.
- Changes in operating understanding.
- Changes in assumptions.
- Changes in uncertainty.
- Changes in valuation.
- Additional AI calls.
- Incremental cost.
- Cached work reused.

Deeper analysis does not have to produce a different valuation.

It should produce demonstrably more useful information when material
information remains discoverable.

---

## 22. Acceptance metrics

Construct a before/after table using the independently established
reference research benchmark.

Measure at least:

- Identity accuracy.
- Business-model classification accuracy.
- Latest annual financial coverage.
- Latest interim financial coverage.
- Material accounting-note coverage.
- Operating KPI coverage.
- Segment coverage.
- Geographic coverage.
- Guidance coverage.
- Management evidence coverage.
- Peer quality and financial comparability.
- Material news coverage.
- Geopolitical relevance.
- Quantitative dependency coverage.
- Evidence reaching forecasts.
- Evidence reaching intrinsic valuation.
- Red-flag diagnostic coverage.
- Numerical accuracy.
- Citation integrity.
- Point-in-time integrity.
- Research cost.
- Runtime.
- Cache reuse.
- Refusal correctness.

Report denominators, applicability, missing evidence and source
availability.

Do not use raw counts as the sole measure of quality.

Twenty irrelevant news articles are inferior to one verified material
regulatory development.

Distinguish between acquiring information, understanding it and
actually using it.

### Target outcomes

These are ambitious quality objectives, not permission to fabricate
evidence or weaken validation.

- Zero incorrectly accepted material financial observations in the
  audited benchmark.
- Zero unsupported quantitative claims.
- Zero detected future-information leakage.
- At least 95% of accessible essential latest financial observations.
- At least 90% of accessible material management guidance.
- At least 80% of accessible material operating KPIs.
- At least 80% of accessible material management/governance evidence
  in applicable benchmark categories.
- At least 75% of independently identified accessible material
  developments.
- Correct economic classification across the benchmark, or explicit
  evidence-based ambiguity.
- Demonstrated real operating-driver-to-valuation transmission.
- Demonstrated real dependency-to-valuation transmission.
- Demonstrated meaningful cross-company reuse.
- No regression in existing analytical correctness.
- Explicit budget and cost compliance.

Where a target is missed, investigate the root cause.

Distinguish:

- Missing public disclosure.
- Genuine entitlement restriction.
- Source outage.
- Incomplete acquisition.
- Extraction defect.
- Interpretation defect.
- Integration defect.
- Inapplicable methodology.
- Budget limitation.

A target must not be declared achieved merely by excluding failed
cases from the denominator.

---

## 23. Independent review

After implementation, conduct an independent review of actual
financial outputs and production code.

Reviewers should challenge:

- Whether the company was correctly understood.
- Whether the correct financial observations were acquired.
- Whether material accessible evidence was overlooked.
- Whether operational drivers genuinely reach forecasts.
- Whether accounting adjustments reconcile.
- Whether management conclusions are justified.
- Whether peer groups are economically credible.
- Whether dependencies actually transmit into valuation.
- Whether numerical claims are supported by the cited evidence.
- Whether economic assumptions are plausible.
- Whether any future information leaked.
- Whether reported improvements reflect actual behavior.
- Whether the valuation would remain defensible if market price and
  analyst consensus were hidden.

Inspect final JSON and Markdown artifacts, not just unit tests.

Independently reconstruct selected material calculations directly
from underlying source observations.

Fix material findings and add regression tests.

Do not resolve defects merely through relabeling or report formatting.

---

## 24. Deliverables

Produce:

1. Persisted milestone specification.
2. Independent reference research benchmark.
3. Initial gap analysis.
4. Updated acquisition and research implementation.
5. Updated business intelligence and forecasting integration.
6. Real-world analytical reports.
7. Before/after quantitative acceptance matrix.
8. Blind holdout results, including original failures.
9. Independent financial reconstruction and review.
10. Cost, runtime and cache audit.
11. Documentation and CLI updates.
12. Explicit readiness verdict for Milestone 7.4.

Preserve pre-existing acceptance artifacts.

Commit coherent work packages separately.

Push the completed feature branch, subject to the project's privacy
and repository rules.

Do not merge into main until reviewed.

---

## 25. Completion rules

This milestone is intentionally substantial.

Work progressively in coherent work packages.

Do not stop after creating interfaces, schemas, registries or
architectural scaffolding.

Follow the actual data through the production pipeline.

For each important improvement, demonstrate the complete chain:

Source document
→ Extracted observation
→ Validated economic interpretation
→ Forecast assumption or risk conclusion
→ Financial statement impact where applicable
→ Valuation or investment-thesis impact
→ Human-readable explanation.

Avoid unnecessary confirmation requests.

If one provider is unavailable, investigate legitimate alternatives
and continue independent work.

If one category is incomplete, do not abandon the remaining categories.

Use offline checkpoints to avoid costly repetitive experimentation.

Keep the implementation maintainable, modular and economical.

Do not silently reduce the agreed scope when the task becomes large.

If genuinely blocked, document the specific blocker, completed work,
remaining requirements and exact continuation instructions.

Do not claim the milestone is complete until evaluated against the
actual acceptance requirements.

Do not start Milestone 7.4 or Milestone 8.

The final question to answer is:

Can an informed investor give this system a previously unseen company
and receive a sufficiently researched, evidence-grounded, financially
coherent analysis that materially improves their understanding of its
business, risks, management, dependencies and intrinsic value?

That is the standard against which this milestone should be judged.