# Milestone 7.5 — Financial Intelligence, Research Coverage and Portfolio Decision Quality

## 1. Mission

Milestone 7.4 has successfully integrated the financial research,
valuation, risk analysis, portfolio construction and security-level
optimization engines.

However, real portfolio acceptance has revealed a fundamental
imbalance:

The portfolio optimizer is considerably more sophisticated than
the financial information feeding it.

Current reported results include:

- 55 research-eligible companies.
- 24 compatible cached analyses.
- 44.98% research-eligible NAV with cached analysis.
- 8 company-specific expected returns.
- 6.91% company-specific expected-return weight.
- 93.09% generic baseline expected-return weight.
- Zero publishable point-estimate valuations.
- Valuation-driven recommendations correctly withheld.

The system possesses substantial analytical infrastructure but
remains insufficiently effective at acquiring, interpreting and
exploiting actual financial information.

This milestone must improve the financial intelligence of the
application and measure its practical usefulness against the
user's actual portfolio.

The objective is to generate materially better company research,
fundamental forecasts, independent valuations and portfolio inputs.

Do not build another financial framework.

Do not redesign the optimizer.

Do not introduce unnecessary infrastructure.

Prioritize substantive improvements in the information reaching
existing analytical engines.

This milestone combines:

- Final Milestone 7.4 integration verification.
- Targeted real-portfolio research experiments.
- Financial information acquisition improvements.
- Research accuracy and completeness improvements.
- Coverage-driven development.
- Improved financial inputs for portfolio decisions.

---

# 2. Repository and execution constraints

Current expected main includes Milestone 7.4, merged at approximately
e9ba2e3.

Verify the actual repository state.

Inspect:

- AGENTS.md.
- README.md.
- PROGRESS.md.
- Milestone 7.3.5 economical development workflow.
- Milestone 7.3.6 research specification and acceptance.
- Milestone 7.3.6.1 correctness acceptance.
- Milestone 7.4 integration and acceptance artifacts.
- Existing research coverage and recommended-next-priorities reports.

Read additional files only when relevant to the specific task.

Avoid repeatedly loading large documentation and report files.

Do not modify historical acceptance artifacts.

Persist this specification in:

docs/02_development_plan/milestone_7.5.md

Commit coherent work packages independently.

Do not start Milestone 8.

Do not submit trades or modify broker accounts.

Do not purchase subscriptions.

Preserve user privacy.

---

# 3. CRITICAL — Economical development methodology

Development duration and monetary cost are explicit requirements.

Previous development sessions spent excessive time repeatedly
executing complete live company and portfolio analyses merely
to verify individual corrections.

This must stop.

Use the existing Milestone 7.3.5 development workflow extensively.

## 3.1 Development levels

Use the smallest sufficient validation level for each change.

### L1 — Targeted unit tests

Examples:

- Extracting an individual financial observation.
- Parsing a guidance range.
- Validating an issuer identity.
- Calculating a financial ratio.
- Reconciling an accounting bridge.
- Evaluating an eligibility rule.

Target duration: milliseconds to a few seconds.

No network.
No AI calls.

### L2 — Isolated production-stage execution

Execute the actual affected production stage against recorded
real evidence.

Examples:

- Parse previously downloaded SEC documents.
- Extract operating KPIs from an earnings presentation.
- Reconcile guidance against actuals.
- Rebuild one company's forecast.
- Recalculate one company's valuation.
- Evaluate management evidence.
- Recalculate portfolio coverage after injecting a corrected result.

No unnecessary upstream execution.

Target duration: under several seconds where practical.

### L3 — Offline company replay

Use existing persistent provider caches, recorded AI responses,
checkpoints and frozen analysis inputs.

Use this only when validating interactions between multiple stages.

No external requests.

### L4 — Targeted live research

Execute only the specific acquisition or AI role required to resolve
a genuine uncertainty.

Examples:

- Obtain one missing annual report.
- Fetch one earnings-release exhibit.
- Investigate an issuer's investor-relations document.
- Test one AI extraction prompt against frozen evidence.
- Acquire one missing economic indicator.
- Verify one provider's accessible endpoint.

Do not automatically launch the entire company analysis pipeline.

### L5 — Full integration acceptance

Reserve full production execution for:

- Initial baseline recording where no suitable existing artifact exists.
- Final acceptance.
- A genuinely necessary end-to-end integration investigation.

Do not repeatedly execute full pipelines after individual corrections.

## 3.2 Execution discipline

Before executing an expensive operation, determine:

- What exact question does this operation answer?
- Can existing evidence answer it?
- Can an isolated stage answer it?
- Can an offline fixture answer it?
- Is live AI genuinely necessary?
- What is the smallest input and execution scope required?

Prefer existing scripts/dev.py utilities, including:

- eval-role.
- capture-prompts.
- revalue.
- report.
- redflags.
- offline-replay.
- ai-cache-check.

Extend those utilities only where necessary to unblock fast
targeted development.

Do not build another developer framework.

Never delete shared caches.

Never delete previously paid AI responses.

Do not repeatedly purge unrelated caches to simulate cold starts.

Use temporary isolated namespaces when necessary.

Do not run the full regression suite after every small edit.

Run targeted tests throughout implementation and the full suite
at meaningful checkpoints, including final acceptance.

Do not introduce arbitrary sleeps, avoidable retries or excessively
long provider timeouts into the development loop.

When evidence has already been acquired, subsequent parser and
calculation experiments should normally cost €0.

## 3.3 Coding-agent economy

The cost of operating the development agent itself matters in
addition to application API expenditure.

- Avoid large repetitive repository scans.
- Avoid repeatedly reading entire large JSON artifacts.
- Extract only relevant fields from existing reports.
- Avoid unnecessary subagents.
- Do not use a large model for trivial mechanical exploration.
- Avoid speculative refactoring.
- Avoid repeating planning discussions.
- Do not produce excessive progress narration.
- Maintain a compact continuation record in PROGRESS.md.
- Prioritize corrections with demonstrable financial benefit.

Use independent reviewers only for bounded, material questions
after implementation.

---

# 4. Budget

Maximum additional live application AI and paid-search expenditure:
€5, subject to the overall monthly ceiling.

Suggested allocation:

- €0: integration correctness and deterministic investigation.
- €0.75: targeted research and extraction experiments.
- €2.50: prioritized missing company research.
- €1.25: final acceptance and unseen-company validation.
- €0.50: contingency and necessary repairs.

These allocations may be adjusted within the total authorized cap.

Record actual expenditure cumulatively.

Use the existing usage ledger.

Include retries, failed responses where usage is known, diagnostics,
live evaluations and acceptance runs.

Do not increase the budget without explicit authorization.

Do not treat the unused budget as money that must be spent.

Use existing approved GPT-6-generation or newer models.

Prioritize analytical quality over token reduction.

Reuse public acquisition routes and existing credentials.

If a paid provider might materially improve coverage, document its
cost and verified incremental benefit without purchasing it.

---

# PHASE A — Resolve remaining integration inconsistencies

## WP1. Reconcile research eligibility and expected returns

Investigate the apparent contradiction:

- Zero publishable company valuations.
- Eight company-specific expected returns.

Trace all eight cases individually through:

- Original company analysis.
- Analysis timestamp.
- Schema version.
- Issuer identity.
- Valuation result.
- Publication status.
- Portfolio eligibility.
- Expected-return construction.
- Counterfactual input.
- Optimizer input.
- Final report.

Determine whether the explanation is:

- Legacy cached analyses.
- Missing eligibility fields.
- Incompatible schema handling.
- Different reporting denominators.
- Distinct expected-return methodologies.
- Diagnostic valuation leakage.
- Incorrect publication gating.
- Incorrect coverage classification.

Do not assume the eight returns are necessarily invalid.

Require explicit evidence for their classification.

### Mandatory safeguards

A company-specific valuation-derived return may influence
authoritative valuation-driven allocation only when the necessary
positive eligibility evidence exists.

Missing legacy publication fields must not automatically imply
publishability.

Distinguish:

- Research observations available.
- Diagnostic valuation available.
- Publishable valuation available.
- Company-specific return computable.
- Company-specific return financially supported.
- Return comparable to other alternatives.
- Return eligible for authoritative optimization.

Allow diagnostic calculations for research purposes.

Prevent them from silently influencing authoritative recommendations.

Preserve independent market-risk and fundamental-risk analysis
where supported.

Use existing cached outputs and isolated tests.

Do not launch live analyses for this investigation.

---

## WP2. Reconcile portfolio accounting and coverage denominators

The previous integration report indicated approximately:

- Investable NAV: 71.95%.
- Operating-company equity NAV: 71.95%.
- Security optimization universe: 71.95%.
- Research-eligible NAV: 62.02%.

Investigate why three economically different denominators have
identical values.

Verify independently using the authoritative portfolio snapshot.

Trace:

- Equities.
- ADRs.
- REITs.
- Equity ETFs.
- Bond ETFs.
- Government and corporate bonds.
- Cash and cash equivalents.
- Gold.
- Crypto.
- Restricted assets.
- Other holdings.
- Pending transactions.
- Fund look-through.

Define and reconcile:

1. Total accounting NAV.
2. Accessible NAV.
3. Investable NAV.
4. Deployable cash.
5. Operating-company equity NAV.
6. Company-research-eligible NAV.
7. Asset-class-analysis-eligible NAV.
8. Security-optimization universe.
9. Valuation-driven allocation universe.
10. Restricted and unresolved capital.

Document each denominator and its exclusions.

Avoid double counting.

Do not classify securities that do not require company fundamental
analysis as missing company research.

A government bond, gold holding or cash position should not generally
reduce the measured completeness of operating-company research.

### Accounting corrections

Investigate:

- Missing currency on the cash row representing approximately
  1.52% of NAV.
- Existing broker reconciliation errors and warnings.
- Available original broker evidence.
- FX conversion provenance.
- Classification inconsistencies.

Recover missing information from existing broker snapshots and
permitted metadata wherever possible.

Do not silently assume EUR for a missing currency.

Do not invent missing amounts.

Do not require a live broker login unless genuinely unavoidable.

Preserve restricted-asset accounting and demonstration isolation.

---

## WP3. Complete risk and decision auditability

Expose existing calculations that are not fully represented in the
integrated machine-readable report.

Include where available:

- Per-security weights.
- Marginal risk contributions.
- Component risk contributions.
- Missing and excluded risk weights.
- Covariance coverage.
- Proposed security weights for each relevant alternative.
- Optimizer target versus implementable target.
- Economic exposure contributions.
- Expected-return provenance by holding.

Verify that risk contributions reconcile to portfolio volatility.

Do not rebuild the risk engine.

Do not expand reporting beyond what improves actual decision
traceability.

---

# PHASE B — Determine why financial research remains weak

## WP4. Construct a real portfolio research bottleneck analysis

Use the latest authoritative stored portfolio and available research
artifacts.

Before spending money, investigate the existing research coverage
for all research-eligible companies.

For each eligible issuer, determine:

- Identity and mapping confidence.
- Available listing and trading information.
- Available primary annual financial statements.
- Available interim financial statements.
- Available management guidance.
- Available business and operating evidence.
- Available management and governance evidence.
- Available peer information.
- Available dependencies.
- Last research date.
- Available cached analysis.
- Missing research stages.
- Valuation method.
- Valuation status.
- Eligibility blockers.
- Expected-return classification.

Construct a private issuer-level matrix.

Classify missing information by actual root cause:

A. No analysis has ever been executed.
B. Existing analysis is not discovered by cache lookup.
C. Incompatible historical analysis schema.
D. Incorrect issuer identity.
E. Missing provider entitlement.
F. Temporary provider failure.
G. Accessible information not acquired.
H. Acquired information not extracted.
I. Incorrect financial interpretation.
J. Financial modeling limitation.
K. Unsupported valuation methodology.
L. Insufficient economic evidence.
M. Excessively broad eligibility restriction.
N. Genuine fundamental risk.
O. Missing or contradictory required financial claims.
P. Genuine disclosure limitation.

Allow multiple causes, but identify primary and secondary blockers
without double-counting NAV.

Report:

- Number of issuers affected.
- Percentage of research-eligible NAV affected.
- Estimated acquisition effort.
- Estimated live expenditure.
- Expected analytical improvement.
- Whether resolving the issue would meaningfully affect decisions.

Do not initiate full analysis of every holding at this stage.

### Priority rule

Prioritize defects and missing information according to:

- Research-eligible NAV affected.
- Economic materiality.
- Potential decision impact.
- Number of companies benefiting.
- Probability of successful recovery.
- Development effort.
- Acquisition expense.

Spend development effort where it delivers the largest improvement
in useful financial intelligence.

---

## WP5. Investigate existing valuation refusals

The latest real portfolio run produced zero publishable valuations.

This deserves a detailed investigation.

For every existing assessed company, determine which conditions
prevent publication.

Construct a refusal funnel:

- Financial data unavailable.
- Financial data inconsistent.
- Missing financial claims.
- Unverified share counts.
- Insufficient accounting information.
- Unsupported specialized model.
- Forecast economic validation failure.
- Guidance mismatch.
- Management evidence limitation.
- Missing peers.
- Beta reliability.
- Cost-of-capital uncertainty.
- Terminal sensitivity.
- Red-flag review.
- Conditional valuation policy.
- Missing legacy fields.
- Other causes.

Identify which restrictions are:

1. Economically necessary.
2. Correct but resolvable through additional research.
3. Triggered by data acquisition defects.
4. Triggered by software defects.
5. Triggered by overly broad application of a valid rule.
6. Irrelevant to the selected valuation methodology.
7. Duplicated across several layers.

Investigate the marginal effect of resolving each blocker.

Use controlled offline counterfactuals to understand the effect
of particular missing inputs.

Never promote hypothetical counterfactuals into real financial evidence.

### Important

The objective is not to weaken eligibility until recommendations
appear.

Determine whether sufficiently supported valuations are being
unnecessarily withheld because of inappropriate requirements.

Examples to investigate:

- A credible independent DCF unnecessarily blocked solely by
  unavailable analyst targets.
- A valid operating valuation unnecessarily blocked solely by
  insufficient comparable-company multiples.
- A specialized bank model assessed against industrial FCFF rules.
- An optional disclosure being treated as an unbounded senior claim.
- An immaterial uncertainty causing a complete refusal.
- Stale or incompatible metadata causing a rejection.
- A missing governance metric preventing publication of otherwise
  valid financial arithmetic.

Distinguish investment eligibility from mathematical valuation
publication and research usefulness.

Preserve material safeguards.

Implement generic corrections only when supported by economic logic
and regression evidence.

---

# PHASE C — Improve financial information acquisition

## WP6. Active investigation of missing financial information

The research engine must actively investigate missing material
information.

Do not assume that a missing standardized API field means that
information is unavailable.

For each material missing item, investigate the appropriate sources:

- Existing normalized observations.
- Existing primary-document cache.
- Filing-specific inline XBRL.
- Company-specific XBRL extension concepts.
- Financial statement notes.
- Earnings releases.
- Investor presentations.
- Regulatory exhibits.
- Management commentary.
- Issuer investor-relations websites.
- Official operating reports.
- International domestic disclosures.
- Reliable government and industry publications.

Use existing provider abstractions and acquisition policies.

Prefer deterministic acquisition and extraction where possible.

Use AI for identifying relevant documents, interpreting unfamiliar
financial terminology, resolving semantic ambiguity and planning
additional research.

### Intelligent research loop

For material research gaps:

1. Identify the missing economic information.
2. Determine why it matters.
3. Determine whether it is likely publicly disclosed.
4. Identify the most promising existing evidence.
5. Identify additional reliable sources if needed.
6. Acquire the smallest sufficient document or evidence set.
7. Extract and validate.
8. Reconcile against existing observations.
9. Propagate the recovered information downstream.
10. Reassess remaining uncertainty and analytical value.

Do not terminate research simply because one document from a
particular category exists.

Stop when the question is resolved, genuinely inaccessible,
economically immaterial or no longer worth further investigation.

Record explicit stopping reasons.

---

## WP7. Financial statement and accounting completeness

The earlier 153-item benchmark indicated financial statement
completeness around 60.9%.

Investigate the real missing observations behind this figure.

Prioritize material inputs required for independent valuation:

- Revenue.
- Segment revenue.
- Operating profit.
- Net income.
- Taxes.
- Operating cash flow.
- Capital expenditure.
- Depreciation and amortization.
- Working capital.
- Cash and equivalents.
- Financial investments.
- Financial debt.
- Current and non-current borrowings.
- Lease liabilities.
- Minority interests.
- Preferred stock.
- Diluted and outstanding shares.
- Stock-based compensation.
- Acquisitions.
- Capitalized intangible investment.

Recover missing observations from actual source documents.

Investigate:

- Custom taxonomy concepts.
- Non-US accounting standards.
- Multiple reporting currencies.
- Conflicting fiscal dates.
- Annual versus interim reporting.
- Corrected filings.
- Different consolidation scopes.
- Reporting scale.
- Financial subsidiaries.
- Filing-specific dimensions.

A missing standard tag must trigger appropriate alternative acquisition.

For material senior and optional claims, distinguish:

- Verified amount.
- Verified absence.
- Verified inclusion in another line.
- Defensibly bounded uncertainty.
- Unresolved material uncertainty.

Avoid converting nondisclosure into zero.

Avoid treating every missing optional line as a material liability.

Demonstrate actual recovery of financial observations across several
different companies using isolated document and parser tests.

---

## WP8. Operating economics and business-driven forecasts

The previous benchmark indicated:

- Operating KPIs: approximately 76.5%.
- Forecast integration: approximately 39.4%.

Acquiring an operating KPI is insufficient if the financial forecast
ignores its economic meaning.

Investigate how the existing forecast engine consumes business
information.

Select representative companies according to portfolio materiality
and available evidence.

Include multiple business types such as:

- Subscription software.
- Semiconductor manufacturing.
- Semiconductor equipment.
- Consumer or luxury businesses.
- Energy production.
- Financial institutions.
- Real estate.
- Capital-intensive manufacturing.

These are illustrative categories, not an exhaustive taxonomy.

For each company:

1. Identify the actual economic engine.
2. Identify the material revenue drivers.
3. Identify the material profitability drivers.
4. Identify reinvestment requirements.
5. Identify relevant operating constraints.
6. Extract historical operating observations.
7. Determine defensible forecast mechanisms.
8. Integrate the mechanisms into financial forecasts.
9. Quantify their effect on valuation or explain why no adjustment
   is justified.

Examples:

- Volume × realized price.
- Customers × revenue per customer.
- Capacity × utilization.
- Production × realized commodity price.
- Opening backlog + orders − fulfilled revenue.
- Interest-earning assets × margin.
- Occupancy × rental rate.
- Subscription renewals + new business − churn.

Use these only when supported by actual evidence.

Do not force a decomposition that the company does not disclose.

### Forecast attribution

For important assumptions report:

- Historical anchor.
- Relevant management guidance.
- Operational evidence.
- Economic mechanism.
- Competitive evidence.
- Relevant dependency.
- Base assumption.
- Downside and upside assumptions.
- Confidence.
- Invalidation conditions.

Compare the historical-extrapolation baseline with the improved
business-driven forecast.

Show financial statement and valuation effects using isolated
offline recalculation.

Prevent unsupported exponential growth and inconsistent capital
requirements.

Preserve all existing accounting and economic validation safeguards.

---

## WP9. Management and governance research

The previous management evidence coverage was approximately 46.4%.

Improve actual evidence acquisition for:

- Management tenure.
- Executive turnover.
- Incentives.
- Compensation.
- Insider ownership.
- Capital allocation.
- Shareholder dilution.
- Buyback effectiveness.
- Acquisition performance.
- Debt-funded distributions.
- Related-party transactions.
- Accounting controversies.
- Material weaknesses.
- Auditor changes.
- Regulatory investigations.
- Strategic execution.

Reuse the existing redflags service.

Investigate relevant filings and primary documents, including
DEF 14A, annual reports, foreign governance reports and appropriate
8-K/6-K disclosures.

Separate:

- Management competence.
- Integrity.
- Capital allocation.
- Communication quality.
- Execution credibility.
- Governance risk.

Do not create authoritative assessments from an insufficient sample.

### Guidance precision

Measure the accuracy of the existing commitment extraction.

Use a manually or independently verified sample of real guidance
observations.

Calculate:

- Correctly identified commitments.
- False positives.
- Missed material commitments.
- Incorrect periods.
- Incorrect currencies.
- Incorrect accounting bases.
- Incorrect range endpoints.
- Incorrect commitment-to-actual matches.
- Duplicate commitments.

Report both precision and recall.

Repair recurring semantic defects.

Use targeted execution of the guidance parser and promise ledger
against recorded documents.

Do not launch complete company valuation pipelines to test guidance
parsing.

---

## WP10. Economic peers and comparative intelligence

The previous peer financial comparability result was approximately
12.5%.

Investigate why economically useful comparisons are frequently absent.

Distinguish:

- Candidate discovery failure.
- Identity resolution failure.
- Financial acquisition failure.
- Accounting comparability failure.
- Period mismatch.
- Economic similarity failure.
- Overly restrictive or irrelevant requirements.
- Genuine absence of comparable companies.

Improve the existing economic peer discovery machinery.

Use:

- Actual business activities.
- Revenue models.
- Customer profiles.
- Cost structure.
- Pricing power.
- Capital intensity.
- Segment economics.
- Historical growth.
- Geographic exposure.
- Competitive substitution.
- AI-assisted candidate discovery.

Preserve separate baskets where appropriate:

- Direct competitors.
- Economic analogues.
- Valuation comparables.
- Cost-of-capital comparables.
- Segment-level peers.

Acquire actual peer financial observations.

Prefer reusing existing research when a peer is also a portfolio
holding.

A complete independent valuation of every peer is unnecessary.

Acquire the minimum sufficient comparable data, such as:

- Revenue growth.
- Operating margin.
- Gross margin.
- Reinvestment.
- Return on capital.
- Leverage.
- Cash conversion.
- Relevant valuation multiples.

Distinguish economic comparison from relative valuation eligibility.

Two credible competitors can still support meaningful operating
analysis even if the existing relative valuation minimum requires
three credible peers.

Do not lower relative valuation safeguards merely to increase coverage.

Measure the actual improvement in useful peer financial comparisons.

---

## WP11. News and material economic developments

The previous material-development coverage was approximately 18.2%.

This is a substantial weakness.

Investigate why the current system misses important events despite
collecting news and regulatory evidence.

Improve the existing research mechanisms using:

- Official company announcements.
- Material-event filings.
- Earnings releases.
- Investor-relations publications.
- Regulatory announcements.
- Government publications.
- Trade and export-control announcements.
- Industry publications.
- Reliable independent journalism where accessible.
- Existing RSS discovery routes.

Headline discovery should initiate investigation of material events.

A headline alone must not establish a quantified economic consequence.

For each material event identify:

- The underlying event.
- Original source.
- Announcement date.
- Effective date.
- Affected business segment.
- Economic transmission mechanism.
- Possible financial statement effects.
- Materiality.
- Expected persistence.
- Reversibility.
- Counterevidence.
- Relevant monitoring conditions.

Distinguish:

- Announcements.
- Proposals.
- Confirmed decisions.
- Implementation.
- Observed economic effects.

Investigate specific previously documented missed events, including
the Netflix/WBD termination-fee case, against original dated sources.

Verify whether exceptional items are already reflected in financial
statements and whether they should influence normalized earnings.

Do not assume previous reviewer interpretations are automatically
correct.

Reuse shared macroeconomic, geopolitical and sector developments
across companies.

Do not repeatedly acquire the same event for different holdings.

---

## WP12. Dependency intelligence and valuation transmission

Review the complete lifecycle of material economic dependencies.

Identify where significant information fails to reach valuation.

Distinguish:

- Dependency discovered.
- Dependency verified.
- Exposure identified.
- Coefficient supported.
- Numerical schedule compiled.
- Scenario activated.
- Financial statement affected.
- Intrinsic valuation affected.

Prioritize disclosed and deterministically derivable sensitivities.

Preserve the existing quantitative hierarchy A–F.

Do not manufacture coefficients merely to increase quantitative
coverage.

Investigate whether the research process adequately searches for:

- Direct disclosed sensitivities.
- Operating volume.
- Unit economics.
- Input cost exposure.
- Revenue concentration.
- Geographic exposure.
- Hedging.
- Pass-through.
- Contract durations.
- Capacity limitations.

Reuse shared economic factors across companies.

Retain issuer-specific exposure and transmission.

Verify that dependency effects are not duplicated by:

- Management guidance.
- Base forecasts.
- Macro overlays.
- Operating-driver adjustments.
- Other dependency paths.

Demonstrate actual valuation transmission using isolated production
recalculations.

Preserve the existing Brent producer/consumer regression case.

Add further real examples where evidence permits.

---

# PHASE D — Controlled real portfolio research experiment

## WP13. Progressive, budgeted coverage experiment

After the highest-impact analytical corrections have been implemented,
perform controlled incremental research against the real portfolio.

Use the authoritative stored broker snapshot.

Do not require fresh broker authentication when existing snapshots
are sufficient.

Freeze the portfolio composition, analytical cutoff, configuration
and initial compatible research inventory.

Generate an initial baseline from existing cached data.

Prioritize missing research according to:

- Research-eligible NAV.
- Economic materiality.
- Portfolio risk.
- Existing evidence availability.
- Probability of recovering important information.
- Expected investment-decision impact.
- Research cost.
- Cross-company reuse potential.

Research missing issuers progressively.

Do not blindly perform complete deep analyses for all 55 companies.

Start with lightweight deterministic acquisition.

Reuse existing filings and research.

Escalate only the research stages that remain material.

### Incremental execution

The intended behavior is:

1. Research one prioritized issuer or missing component.
2. Persist its validated results.
3. Update the existing research inventory.
4. Recalculate affected coverage and eligibility.
5. Determine the next highest-value research task.

Do not rerun complete research

Exactly. I would make **independent testability of every research stage a mandatory architectural requirement** of this milestone.

For instance, if the system fails to extract ASML's geographic revenue, the developer should be able to run the geographic extractor against its previously downloaded filing in milliseconds, inspect the result, correct it and repeat. There should be no need to launch valuation, macroeconomic analysis, AI research or portfolio optimization.

I would combine the proposed 7.4.1 acceptance experiment and the first targeted research improvements into a single milestone.

```markdown
# Milestone 7.4.1 — Research Coverage, Financial Intelligence and Component-Level Validation

## 1. Mission

Milestone 7.4 successfully integrated the financial research,
valuation and portfolio optimization engines.

However, real-portfolio acceptance revealed a fundamental imbalance:

The portfolio optimizer is considerably more sophisticated than
the financial information feeding it.

The recorded offline portfolio results included:

- 55 research-eligible issuers.
- 24 compatible cached company analyses.
- 31 issuers without compatible cached research.
- Approximately 44.98% research-eligible NAV coverage.
- 8 company-specific expected returns.
- Approximately 6.91% company-specific expected-return weight.
- Approximately 93.09% generic baseline weight.
- Zero publishable point-estimate valuations.
- Portfolio recommendation withheld for insufficient research.

Earlier financial research benchmarks also identified significant
weaknesses in:

- Financial statement completeness.
- Operating KPI acquisition.
- Management and governance evidence.
- Economic peer comparisons.
- Geographic and segment information.
- Guidance extraction and interpretation.
- Material news acquisition.
- Economic dependency quantification.
- Forecast integration.
- Valuation publication.

This milestone has three primary objectives:

1. Diagnose and correct remaining portfolio-integration inconsistencies.

2. Substantially improve the acquisition, interpretation and use
   of material financial information.

3. Ensure every important analytical component can be developed,
   executed, inspected, benchmarked and validated independently,
   without repeatedly launching the complete research or portfolio
   pipeline.

The third objective is a mandatory engineering requirement applying
to all work packages.

The objective is to improve actual analytical usefulness per unit
of development effort and research expenditure.

Do not restart the project.

Do not build another financial engine.

Reuse the existing architecture and improve its weakest components.

---

## 2. Repository and execution constraints

Inspect:

- AGENTS.md.
- README.md.
- PROGRESS.md.
- Existing development plans.
- Milestone 7.3.5 efficiency and development workflow.
- Milestone 7.3.6 research implementation and benchmark.
- Milestone 7.3.6.1 financial correctness acceptance.
- Milestone 7.4 integration and acceptance artifacts.

Verify that main includes the 7.4 integration.

Expected integration merge commit: e9ba2e3 or later.

Create a dedicated branch from the latest main:

Preserve unrelated changes, existing caches, fixtures, broker data
and historical acceptance artifacts.

Persist this specification in:

docs/02_development_plan/milestone_7.4.1.md

Commit coherent work packages independently.

Do not start Milestone 8.

Do not implement global screening, broker execution, automated
trading or unrelated optimization methodologies.

Do not purchase subscriptions.

---

## 3. Development economy

Development time and coding-agent expenditure are important.

The project already supports offline replay, recorded AI responses,
checkpointing, component execution and persistent acquisition caches.

Inspect and reuse these capabilities before implementing anything new.

### Application expenditure

Maximum additional live AI and paid search expenditure: €3.

This includes diagnostics, failed requests, retries and final live
acceptance.

No new subscriptions or paid provider upgrades.

Remain within the overall monthly research budget.

Public financial data acquisition is permitted when genuinely
necessary, respecting provider policies.

Use the existing approved OpenAI models, GPT-6 generation or newer.

### Coding-agent economy

- Prefer direct targeted inspection over broad repository exploration.
- Avoid repeatedly rereading large documentation files.
- Maintain a concise working defect register.
- Avoid unnecessary architectural rewrites.
- Avoid repeated full-suite execution after minor changes.
- Avoid repeated full-company research.
- Avoid extensive speculative documentation.
- Delegate only bounded tasks that clearly justify their cost.
- Do not use parallel agents to modify shared production modules.
- Minimize repeated narration and progress reports.

Prioritize high-value corrections.

Do not spend substantial time improving a metric that has little
economic impact on the actual portfolio.

---

# PHASE A — Mandatory component-level development workflow

## WP1. Independently executable analytical components

This is a central requirement of the milestone.

The application must allow developers to investigate and improve
individual analytical stages without launching the complete pipeline.

Audit the current implementation and identify where unnecessary
coupling prevents independent execution.

Reuse existing production functions and developer utilities.

Do not create a duplicate implementation of the analytical pipeline.

Extract small reusable production functions where the current
orchestrator unnecessarily combines multiple independent operations.

### Required independently testable capabilities

At minimum, ensure the following components can be executed and
tested independently where applicable:

#### Identity and acquisition

- Issuer identification.
- Listing and share-class resolution.
- Currency resolution.
- Filing discovery.
- Filing selection.
- Document downloading.
- Document parsing.
- Inline-XBRL extraction.
- Financial statement normalization.
- Annual and interim reconciliation.
- TTM construction.

#### Business understanding

- Economic classification.
- Business-model identification.
- Segment extraction.
- Segment reconciliation.
- Geographic revenue extraction.
- Operating KPI extraction.
- Competitive advantage assessment.

#### Accounting

- Debt and cash extraction.
- Capital bridge.
- Share-count reconciliation.
- Lease treatment.
- Content accounting.
- Software capitalization.
- Capitalized intangible investment.
- Working capital.
- Reinvestment analysis.
- Accounting normalization.

#### Management and business quality

- Governance extraction.
- Insider activity.
- Management compensation.
- Guidance discovery.
- Guidance parsing.
- Guidance-to-actual reconciliation.
- Management credibility.
- Capital allocation.
- Red-flag evaluation.
- Thesis monitoring.

#### External context

- News discovery.
- News verification.
- Material event extraction.
- Geopolitical exposure.
- Sector conditions.
- Macroeconomic conditions.
- Competitor discovery.
- Peer financial acquisition.
- Economic peer ranking.

#### Dependencies and forecasting

- Dependency discovery.
- Sensitivity acquisition.
- Quantitative estimation.
- Dependency reconciliation.
- Graph compilation.
- Scenario transmission.
- Operating-driver forecasts.
- Forecast validation.
- Reinvestment consistency.
- Guidance application.

#### Valuation

- Risk-free rate acquisition.
- FX conversion.
- Beta estimation.
- WACC calculation.
- Valuation template selection.
- Specialized methodology execution.
- DCF calculation.
- Reverse valuation.
- Scenario calculation.
- Valuation publication eligibility.

#### Portfolio integration

- Research planning.
- Research eligibility.
- Research coverage.
- Expected-return derivation.
- Return-basis compatibility.
- Position eligibility.
- Portfolio exposure aggregation.
- Coverage-denominator calculation.

Do not implement dozens of unnecessary CLI commands if a small,
generic developer utility can provide equivalent functionality.

Prioritize independently testable production functions and reusable
stage runners.

---

## WP2. Frozen real inputs and reusable stage checkpoints

Create or extend the existing stage-checkpoint mechanism so that
real production inputs can be recorded once and reused indefinitely
for development where permitted.

Support the distinction between:

1. Raw source documents.
2. Extracted document structures and tables.
3. Normalized financial observations.
4. Validated analytical facts.
5. AI requests and raw responses.
6. Business-model conclusions.
7. Forecast assumptions.
8. Valuation inputs.
9. Portfolio analytical inputs.
10. Final reports.

The exact storage design should follow existing architecture.

Avoid unnecessary duplication of large documents.

Allow checkpoints to reference existing immutable cached documents
by identifier and digest.

### Required checkpoint metadata

- Issuer identity.
- Instrument identity where relevant.
- Analysis cutoff.
- Original document identity.
- Source digest.
- Available-at timestamp.
- Retrieval time.
- Schema version.
- Stage identifier.
- Relevant configuration.
- Input fingerprint.
- Output fingerprint.
- Prompt/model version where applicable.
- Provenance.

Separate the validity of upstream evidence from the version of the
downstream implementation being tested.

Changing a geographic extraction function must not invalidate an
unchanged downloaded annual report.

Changing a valuation formula must not invalidate an unchanged
financial statement.

Changing an AI prompt must not require new document acquisition
when previously recorded evidence remains appropriate.

Reject incompatible checkpoint inputs explicitly.

Never silently substitute newly acquired or future information into
a frozen historical experiment.

### Mandatory development use cases

A developer should be able to:

- Re-extract ASML geography from a previously downloaded filing.
- Reconcile Deere debt using frozen XBRL observations.
- Re-evaluate Adobe guidance against a recorded earnings release.
- Investigate Netflix content investment using stored financial notes.
- Test TSM reinvestment assumptions using frozen financial history.
- Recalculate a WACC using previously acquired market inputs.
- Re-evaluate a REIT valuation using stored AFFO inputs.
- Recompute portfolio research coverage using frozen issuer analyses.

None of these operations should require execution of unrelated
research stages.

---

## WP3. Component execution and debugging tools

Extend the existing scripts/dev.py or equivalent developer utilities.

Illustrative commands:

    python scripts/dev.py stages

    python scripts/dev.py inspect-input \
        --ticker ASML \
        --stage geography

    python scripts/dev.py run-stage \
        --ticker ASML \
        --stage geography \
        --offline

    python scripts/dev.py run-stage \
        --ticker DE \
        --stage debt \
        --offline

    python scripts/dev.py run-stage \
        --ticker ADBE \
        --stage guidance \
        --offline

    python scripts/dev.py run-stage \
        --ticker TSM \
        --stage reinvestment \
        --offline

    python scripts/dev.py compare-stage \
        --stage operating-kpis \
        --tickers NFLX,ADBE,TSM

    python scripts/dev.py benchmark-stage \
        --stage guidance \
        --offline

    python scripts/dev.py eval-role \
        --ticker NFLX \
        --role dependency_researcher \
        --offline

Adapt command syntax to the existing architecture.

These examples describe capabilities rather than mandatory names.

### Component execution requirements

Support:

- Execution from recorded inputs.
- Inspection of relevant source excerpts and financial tables.
- Inspection of intermediate normalized observations.
- Comparison against previous component output.
- Comparison against independently verified benchmark observations.
- Optional execution of directly affected downstream stages.
- Explicit refusal when required inputs are missing.
- Deterministic output where applicable.
- Machine-readable JSON.
- Concise human-readable diagnostics.

Provide the ability to identify why a financial observation:

- Was not acquired.
- Was discarded.
- Failed validation.
- Was considered stale.
- Was rejected for incompatible units.
- Was considered immaterial.
- Was excluded from a forecast.
- Failed to reach valuation.

The developer must be able to debug the actual financial reasoning
without reading thousands of lines of final report JSON.

---

## WP4. AI component isolation

Every material AI research role modified during this milestone should
be independently testable against frozen real evidence.

Separate:

- Evidence construction.
- Prompt construction.
- Model execution.
- Response parsing.
- Grounding validation.
- Numerical validation.
- Deterministic downstream consequences.

Support:

1. Inspecting the assembled prompt.
2. Inspecting evidence sent to the model.
3. Estimating token consumption and cost.
4. Injecting previously recorded AI responses.
5. Revalidating previously recorded responses.
6. Testing malformed or incomplete responses.
7. Executing a single live role when explicitly requested.
8. Comparing candidate and baseline outputs.

Preserve the distinction between:

- Strict request replay.
- Explicit fixture injection.
- Actual live model evaluation.

Do not claim live AI quality validation from replayed outputs.

When prompt changes are necessary, test the individual role first.

Do not launch a full live research pipeline simply because one
extraction prompt changed.

---

## WP5. Development performance and test isolation

Use four ordinary validation levels:

L1 — Targeted unit tests.
Target below 2 seconds where practical.

L2 — Single production component on recorded real evidence.
Target below 5 seconds where practical.

L3 — Relevant multi-company component regression.
Target below 15 seconds where practical.

L4 — Complete offline regression and final integrated acceptance.
Run at meaningful work-package boundaries.

Live validation is a separate exceptional activity.

Measure actual elapsed time.

Do not sacrifice correctness to achieve artificial performance
targets.

For every important repaired component, demonstrate that unrelated
stages were not invoked.

Use test doubles, spies, call counters or explicit dependency
injection where necessary.

Examples:

- Geography extraction must not call valuation.
- Debt extraction must not invoke AI.
- Guidance parsing must not download filings unnecessarily.
- WACC recalculation must not run company intelligence.
- Red-flag evaluation must not launch peer discovery.
- Portfolio coverage calculation must not rerun company research.

Offline execution must enforce zero external calls.

Preserve existing offline transport protections.

### Avoid building infrastructure for its own sake

Do not spend the majority of this milestone constructing a generic
testing framework.

Implement component isolation progressively while repairing actual
financial deficiencies.

Reuse ordinary Python functions and existing fixtures wherever they
already provide sufficient isolation.

Every new developer utility must demonstrate a practical debugging
benefit on a real financial case.

---

# PHASE B — Correct the integrated portfolio acceptance issues

## WP6. Investigate zero publishable valuations versus eight company-specific returns

The 7.4 acceptance reports:

- Zero publishable point-estimate valuations.
- Eight company-specific expected returns.

Investigate the actual eight cases individually using existing
private cached evidence.

Trace:

Research artifact
→ Publication status
→ Eligibility
→ Expected-return calculation
→ Portfolio expected-return map
→ Optimizer input
→ Counterfactual comparison
→ Final decision.

Determine whether the apparent discrepancy originates from:

- Legacy analyses missing publication fields.
- Incompatible schemas.
- Coverage calculation differences.
- Diagnostic valuation leakage.
- Different dates or snapshots.
- Legitimate independent return methodologies.
- Misclassified generic baselines.
- Missing eligibility propagation.

Inspect specifically:

- portfolio/expected_returns.py
- portfolio/security_assessment.py
- portfolio/decision_engine.py
- portfolio/counterfactuals.py
- portfolio/coverage.py

Verify actual paths against the implementation.

### Mandatory invariants

An authoritative valuation-derived company-specific expected return
requires affirmative evidence of valuation publication eligibility.

A missing publication field must not silently grant authorization.

A legacy cached analysis should be revalidated against the current
eligibility rules or classified as incompatible.

A diagnostic valuation cannot become an authoritative investment
recommendation through an alternative field.

Legitimate non-valuation-derived return estimates must remain
separately labelled and must not imply a publishable valuation.

Ensure reported coverage reflects the actual eligibility of the
returns consumed.

Do not merely relabel the eight cases without understanding their
economic and technical origin.

Validate this work package entirely offline.

---

## WP7. Reconcile portfolio accounting and coverage denominators

The previous acceptance reported:

- Investable NAV: 71.95%.
- Operating-company equity NAV: 71.95%.
- Security optimization universe: 71.95%.
- Research-eligible NAV: 62.02%.

Investigate why these three denominators are identical.

Do not assume they are incorrect solely because they match.

Independently reconstruct from the authoritative account holdings:

- Accounting NAV.
- Investable NAV.
- Deployable cash.
- Operating-company equity NAV.
- Equity ETF NAV.
- Bond and cash-equivalent NAV.
- Precious metals NAV.
- Crypto NAV.
- Other assets.
- Restricted assets.
- Research-eligible NAV.
- Security optimization universe.

Ensure the distinction between investment eligibility and company
research applicability.

A bond fund, physical gold or cash balance does not automatically
constitute missing company research.

Correct the reported missing-coverage root-cause analysis so that
research-inapplicable assets are not counted as failed issuer
research.

Distinguish:

- Research not applicable.
- Research required but missing.
- Research cached but incompatible.
- Research available but incomplete.
- Valuation withheld.
- Allocation prohibited.
- Market-risk data missing.

Use denominators appropriate to each capability.

### Accounting discrepancies

Investigate:

- The cash row missing currency, approximately 1.52% of NAV.
- The remaining broker reconciliation error.
- Missing serialized risk contributions and target weights.

Trace raw broker records, normalization, FX acquisition, account
merging and reporting.

Use verified currency metadata where available.

Do not default unknown currency to base currency without an explicit
conditional accounting treatment.

Do not widen reconciliation tolerances simply to achieve a pass.

Preserve restricted assets, manual holdings, account-specific cash
and private data isolation.

Validate using existing stored snapshots wherever possible.

No live broker login is required for ordinary development.

---

## WP8. Audit cached issuer identity and research compatibility

The prior integrated run reused:

- 6 ticker matches.
- 15 exact normalized-name matches.
- 3 fuzzy name matches.

Verify the actual issuer identities independently.

A fuzzy name match alone must not establish eligibility to apply
a valuation to a holding.

Require sufficient corroboration through appropriate identifiers:

- CIK.
- ISIN.
- LEI.
- FIGI.
- Verified issuer identity.
- Share class.
- Listing metadata.
- Filing ownership.
- ADR relationship.

Allow issuer-level research reuse where appropriate.

Prevent transfer of listing-specific:

- Prices.
- Currency.
- Share ratios.
- Market capitalizations.
- Tax-lot information.

Review all 24 reused analyses for:

- Current schema compatibility.
- Point-in-time compatibility.
- Evidence freshness.
- Correct issuer ownership.
- Analytical completeness.
- Publication and eligibility semantics.

Where a legacy cached analysis contains valid underlying evidence
but outdated analytical conclusions, reuse the evidence and recompute
only the affected stages.

Do not discard expensive valid research unnecessarily.

---

# PHASE C — Establish a real analytical coverage baseline

## WP9. Component-level research coverage audit

Before implementing broad research improvements, produce a diagnostic
matrix identifying why the available companies lack useful research.

Use:

- Existing 7.3.6 independent 153-item benchmark.
- Existing 7.3.6.1 regression artifacts.
- Existing recorded company analyses.
- Compatible private portfolio research.
- Previously acquired source documents.

For each material analytical category, establish:

1. Was relevant information publicly available?
2. Was the source discovered?
3. Was it acquired?
4. Was the relevant table or document section located?
5. Was the observation extracted?
6. Was it correctly interpreted?
7. Was it correctly normalized?
8. Was it accepted or rejected?
9. Was it retained in the business model?
10. Was it available to forecasting?
11. Was it transmitted into valuation where applicable?
12. Was it presented correctly?

Produce machine-readable failure classifications.

Examples:

- SOURCE_NOT_DISCOVERED
- SOURCE_NOT_ACQUIRED
- SOURCE_ACCESS_RESTRICTED
- DISCLOSURE_UNAVAILABLE
- DOCUMENT_PARSE_FAILURE
- TABLE_NOT_FOUND
- METRIC_NOT_RECOGNIZED
- WRONG_ISSUER
- WRONG_PERIOD
- UNIT_MISMATCH
- ACCOUNTING_BASIS_MISMATCH
- STALE_OBSERVATION
- VALIDATION_REJECTION
- UNSUPPORTED_ECONOMIC_MODEL
- DATA_DROPPED_DURING_INTEGRATION
- FORECAST_NOT_CONNECTED
- VALUATION_NOT_CONNECTED
- ELIGIBILITY_RESTRICTION
- RESEARCH_BUDGET_LIMIT

Reuse existing status vocabularies where possible.

Distinguish between information that was never acquired and
information that the application already possesses but fails to use.

### Prioritization

Rank remaining defects by:

- Percentage of research-eligible NAV affected.
- Number of issuers affected.
- Effect on business understanding.
- Impact on valuation.
- Impact on investment eligibility.
- Implementation complexity.
- Additional provider expenditure.
- Expected information gained.

Prioritize systematic reusable corrections over isolated improvements
to a single company.

---

# PHASE D — Improve the financial information feeding the optimizer

## WP10. Financial statement and accounting completeness

The previously reported financial statement coverage was approximately
60.9% in the partial benchmark.

Investigate the missing observations individually.

Improve acquisition and reconciliation of:

- Revenue.
- Segment revenue.
- Operating income.
- Net income.
- Cash and cash equivalents.
- Financial debt.
- Current and non-current debt.
- Cash-flow statements.
- Capital expenditure.
- Capitalized intangible investment.
- Depreciation and amortization.
- Working capital.
- Stock-based compensation.
- Shares outstanding.
- Lease obligations.
- Minority interests.
- Preferred claims.
- Investments and non-operating assets.

Prioritize missing items that prevent defensible valuations.

Investigate actual filing content before accepting missing data.

Use:

- SEC Company Facts.
- Filing-specific inline XBRL.
- Custom issuer taxonomy concepts.
- Financial statement notes.
- 8-K and 6-K exhibits.
- Annual and interim reports.
- Issuer investor-relations documents.
- Existing international filing routes.

Where one representation lacks the information, investigate another
appropriate representation.

Do not assume standardized API fields are exhaustive.

Preserve:

- Accounting scope.
- Currency.
- Scale.
- Reporting period.
- Filing and amendment chronology.
- Entity ownership.
- Original evidence.
- Point-in-time availability.

### Component acceptance

Build reusable financial observation fixtures and run only the
relevant acquisition, extraction or normalization stage.

Demonstrate material recovered financial observations across
multiple companies.

Show how each recovered observation affects the corresponding
valuation or eligibility blocker.

Avoid requiring a complete live analysis for every extraction fix.

---

## WP11. Operating economics and forecasting integration

Previous acceptance indicated approximately:

- 76.5% operating KPI coverage.
- 39.4% forecast integration.

Establish which important observations are already present but
ignored by the forecasting process.

For each applicable business model, investigate:

- Sales volumes.
- Pricing.
- Product mix.
- Customer growth.
- Customer retention.
- Recurring revenue.
- Backlog.
- Production.
- Capacity.
- Utilization.
- Cost structure.
- Unit economics.
- Investment requirements.
- Replacement requirements.
- Margin drivers.
- Industry demand.
- Competitive position.

Allow AI to identify additional metrics specific to the issuer.

Do not limit research to predefined industry vocabularies.

For material operating drivers, preserve the complete chain:

Source observation
→ Economic interpretation
→ Forecast variable
→ Financial statement line
→ Cash-flow consequence
→ Valuation impact.

Where a KPI is economically relevant but cannot be quantified,
preserve its qualitative implication and missing information.

Prevent generic forecast assumptions from overriding stronger
operating evidence without justification.

### Required component tests

Test the forecast builder independently using frozen:

- Financial histories.
- Operating KPIs.
- Management guidance.
- Industry conditions.
- Economic dependencies.

Demonstrate that changing an economically relevant input produces
the expected financial effect where the methodology supports it.

Verify signs, units, timing and accounting consistency.

Avoid forcing changes when the input is immaterial or already
incorporated elsewhere.

---

## WP12. Guidance and management intelligence

The previous benchmark indicated:

- Guidance recall approximately 87.5%.
- Guidance precision unmeasured.
- Management evidence approximately 46.4%.

Improve these capabilities through targeted source acquisition and
component-level validation.

### Guidance

Independently validate:

- Actual versus forecast classification.
- Fiscal period.
- Publication date.
- Metric definition.
- Range endpoints.
- Currency.
- Scale.
- Constant-currency treatment.
- Adjusted versus statutory metrics.
- Revision history.
- Superseded commitments.
- Commitment-to-actual compatibility.

Measure both recall and precision.

Build an independently labelled guidance test collection including:

- Genuine guidance.
- Historical actuals.
- Mixed actual/forecast sentences.
- Withdrawn guidance.
- One-sided guidance.
- Revised ranges.
- Long-term aspirations.
- Quarterly versus annual periods.
- Non-GAAP guidance.
- Constant-currency guidance.
- Misleading financial boilerplate.

Use recorded real earnings releases and primary filings.

Test extraction independently from forecasting and valuation.

### Management

Improve evidence acquisition for:

- Historical execution.
- Capital allocation.
- Management turnover.
- Incentives and compensation.
- Acquisition outcomes.
- Dilution.
- Buyback effectiveness.
- Governance.
- Material investigations.
- Accounting controversies.
- Management responses to adverse developments.

Use appropriate proxy filings, annual reports, earnings releases
and available official disclosures.

Reuse the existing red-flag service.

Distinguish competence, execution, integrity and structural business
risk.

Do not convert missing evidence into a healthy assessment.

Do not calculate management credibility from incompatible or
insufficient observations.

Investigate whether missing management coverage originates from
absent source acquisition or incorrect integration into the existing
red-flag context.

---

## WP13. Economic peers and comparable financial information

This is a high-priority research improvement.

The previous partial benchmark reported approximately 12.5%
peer financial comparability.

Investigate the root causes.

Separate:

- Peer discovery.
- Issuer resolution.
- Economic similarity.
- Financial acquisition.
- Accounting comparability.
- Period normalization.
- Valuation comparability.
- Cost-of-capital comparability.

A company may have useful economic competitors even when a formal
peer valuation is inappropriate.

Improve autonomous discovery through:

- Business descriptions.
- Segment economics.
- Revenue models.
- Customers.
- Pricing power.
- Growth drivers.
- Capital intensity.
- Geographic exposure.
- Competitive substitution.
- AI-proposed candidates.
- Existing industry classifications.
- Available primary financial sources.

Acquire relevant actual peer financials.

Reuse existing company research and cached normalized financials
where available.

Avoid performing complete deep research on every peer merely to
obtain comparable metrics.

Use lightweight statement-only acquisition when appropriate.

Produce comparison tables using relevant measures, including:

- Revenue growth.
- Operating and gross margins.
- ROIC or industry-appropriate profitability.
- Free-cash-flow conversion.
- Reinvestment intensity.
- Leverage.
- Valuation multiples.
- Financial risk.
- Industry operating KPIs.

Preserve distinct peer baskets for:

- Operating competition.
- Economic analogues.
- Valuation.
- Cost of capital.

Do not weaken minimum comparability requirements to inflate coverage.

### Component tests

Allow a developer to independently run:

- Candidate discovery.
- Candidate identity resolution.
- Peer ranking.
- Peer financial acquisition.
- Comparable metric normalization.

Verify results against several real companies without invoking
subject-company valuation or portfolio optimization.

---

## WP14. News, geopolitics and material event acquisition

This is another high-priority improvement.

The previous partial benchmark reported approximately 18.2%
material-development coverage.

Investigate why relevant events were missed.

Distinguish:

- Discovery failure.
- Missing source verification.
- Incorrect issuer attribution.
- Event deduplication failure.
- Incorrect date filtering.
- Incorrect materiality ranking.
- Failed economic interpretation.
- Failure to reach research or valuation.

### Source acquisition

Use appropriate accessible sources:

- Regulatory filings.
- Issuer announcements.
- Earnings releases.
- Investor-relations websites.
- Government publications.
- Trade and sanctions announcements.
- Industry regulators.
- Reliable independent journalism.
- Existing RSS discovery routes.
- Legitimate public primary documents.

Treat unverified headlines as discovery leads.

Do not fabricate numerical event impacts.

Prioritize economically significant developments over large quantities
of superficial news.

Investigate events such as:

- Regulatory decisions.
- Tariffs.
- Export restrictions.
- Merger announcements.
- Termination fees.
- Litigation.
- Restructuring.
- Changes in customer demand.
- Competitive disruption.
- Material supply-chain changes.
- Financing and refinancing.
- Major investment programs.
- Government policy changes.

For each material event identify:

- What happened.
- When it became public.
- Whether implementation is confirmed.
- Source credibility.
- Affected economic mechanism.
- Estimated duration.
- Exposed financial variables.
- Direction and materiality.
- Reversibility.
- Counterevidence.
- Relevant monitoring conditions.

Distinguish exceptional financial events from recurring economics.

Ensure shared events are cached and reusable across issuers.

### Component testing

Allow event discovery, verification, classification, materiality
ranking and economic transmission to be tested independently.

Build a small collection of verified historical material events and
measure retrieval and interpretation against them.

Include the previously identified Netflix/WBD event investigation
using actual primary evidence.

Do not require full-company valuation to test a news extraction fix.

---

## WP15. Dependency intelligence and valuation eligibility

Review why few portfolio companies produce usable quantitative
dependencies and defensible valuations.

Investigate:

- Missing disclosed sensitivities.
- Missing operating inputs.
- Unsupported scenario assumptions.
- Unit or sign conflicts.
- Missing factor histories.
- Material dependencies remaining qualitative.
- Inactive scenario paths.
- Financial-line mapping failures.
- Duplicated economic mechanisms.
- Generic overlays hiding actual dependency effects.

Preserve the established sensitivity hierarchy:

A. Direct disclosure.
B. Deterministic derivation.
C. Empirical relationship.
D. Credible comparable benchmark.
E. Evidence-anchored assumption.
F. Qualitative only.

Actively investigate A and B before defaulting to assumptions.

Ensure economically material evidence reaches the financial
forecast where justified.

Inspect valuation publication blockers across the portfolio.

Classify them into:

- Genuine financial uncertainty.
- Insufficient evidence.
- Missing acquisition.
- Incorrect normalization.
- Incompatible periods.
- Stale observations.
- Excessively generic assumptions.
- Economic consistency failures.
- Unsupported methodologies.
- Red flags or governance concerns.
- Overly restrictive or inconsistent eligibility logic.

Do not weaken economically justified safeguards.

Where an eligibility restriction is unnecessarily broad, correct it
only with a documented economic justification and regression tests.

The objective is to improve the quality of inputs until they satisfy
the requirements.

Do not obtain better coverage by simply lowering the requirements.

---

# PHASE E — Real portfolio research experiment

## WP16. Controlled incremental live acceptance

Only after offline component development and validation, execute a
controlled real-portfolio research experiment.

Use the latest authoritative stored IBKR and eToro snapshots.

Preserve privacy, accounting consistency and restricted assets.

Do not require broker reauthentication if stored snapshots suffice.

Freeze the portfolio snapshot and accounting FX basis for comparisons.

### Stage 1 — €0 baseline

Recalculate portfolio coverage using:

- Existing cached evidence.
- Repaired production components.
- Compatible issuer mappings.
- Current eligibility rules.
- Reprocessed legacy evidence.

No new AI calls.

Measure the improvement achieved purely through better processing
of existing information.

### Stage 2 — Public acquisition

Acquire missing relevant publicly available primary information.

Prioritize reusable statement-only acquisition, issuer evidence,
governance filings, guidance, peer data and official developments.

No paid AI calls are necessary for purely deterministic acquisition
and extraction.

Measure the improvement attributable to additional data acquisition.

### Stage 3 — Incremental targeted AI research

Use the remaining application AI budget progressively.

Record cumulative coverage at approximately:

- €0.
- €1.
- €2.
- €3.

These are spending ceilings, not mandatory spending targets.

Do not spend money on low-value research simply to reach a checkpoint.

Prioritize issuers according to:

- NAV.
- Decision importance.
- Missing research.
- Risk concentration.
- Probability of resolving a material blocker.
- Reusability across companies.
- Expected improvement per euro.

Prefer targeted AI research roles over complete company analyses.

Escalate to deeper research only when economically justified.

Preserve completed work and resume incrementally.

Do not restart earlier experiments at every budget checkpoint.

### Mandatory comparison table

Report at each checkpoint:

- Total eligible issuers.
- Identified issuers.
- Companies with usable financial statements.
- Companies with meaningful fundamental research.
- Companies with operating KPI evidence.
- Companies with management evidence.
- Companies with useful peer comparisons.
- Companies with material news coverage.
- Companies with quantified dependencies.
- Companies with mathematically computed valuations.
- Companies with publishable valuations.
- Companies with company-specific expected returns.
- Companies eligible for valuation-driven allocation.
- Research-eligible NAV coverage.
- Company-specific expected-return weight.
- Generic baseline weight.
- Unresolved expected-return weight.
- AI calls and tokens.
- Cumulative expenditure.
- Runtime.
- Portfolio decision status.

Provide both issuer-count and appropriate NAV-weighted denominators.

Explain the marginal improvement from each additional euro.

Do not expose private monetary amounts in committed documentation.

---

## WP17. Re-evaluate the integrated portfolio decision

Using the repaired and progressively enriched research, rerun the
existing portfolio optimization workflow.

Do not modify the fundamental optimizer unless a genuine integration
defect is demonstrated.

Determine:

- Whether company-specific expected returns become more informative.
- Whether research coverage remains the dominant limitation.
- Whether the portfolio optimizer can differentiate holdings.
- Whether portfolio eligibility increases.
- Whether the largest risk exposures change.
- Whether proposed adjustments become feasible.
- Whether no-action remains appropriate.
- Which decisions are still blocked by missing information.

Preserve all existing 7.4 safeguards.

Distinguish:

- Insufficient information to recommend changes.
- Current portfolio genuinely preferred.
- Alternative portfolios economically equivalent.
- Excessive transaction costs.
- Investment restrictions.
- Infeasible portfolio mandate.

Do not force an actionable recommendation.

An honest unanswered question is preferable to a fabricated result.

---

# PHASE F — Validation and acceptance

## WP18. Component-level regression matrix

Produce a table showing each important analytical component.

For each component report:

- Available isolated developer command or direct test entry point.
- Required frozen inputs.
- Relevant test module.
- Real financial fixture.
- Previous behavior.
- Corrected behavior.
- Execution time.
- External calls.
- AI calls.
- Estimated cost.
- Whether unrelated components were invoked.

At minimum demonstrate independent execution of:

1. Financial statement normalization.
2. Debt and capital bridge.
3. Segment extraction.
4. Geographic extraction.
5. Operating KPI extraction.
6. Guidance extraction.
7. Guidance reconciliation.
8. Management evidence.
9. Peer discovery.
10. Peer financial comparison.
11. Material event extraction.
12. Dependency estimation.
13. Scenario transmission.
14. Operating forecast.
15. Valuation calculation.
16. Valuation eligibility.
17. Expected-return derivation.
18. Portfolio research coverage.

Existing direct production-function tests are acceptable.

Do not build a dedicated CLI wrapper for every function if that adds
unnecessary complexity.

Every targeted component test must be capable of running without
launching the entire company or portfolio pipeline.

---

## WP19. Financial correctness and independent validation

Use the existing 153-item benchmark as a reference where applicable.

Measure actual before/after improvements using the relevant
independent component inputs.

Distinguish:

- Correct acquisition.
- Correct interpretation.
- Correct normalization.
- Correct analytical use.
- Correct downstream integration.
- Correct refusal.

Measure precision and recall where applicable.

Do not treat the number of extracted observations as proof of
financial quality.

Independently inspect representative real results against their
original sources.

Verify:

- Issuer identity.
- Units.
- Currency.
- Fiscal periods.
- Reporting scope.
- Publication dates.
- Accounting treatment.
- Economic plausibility.
- Valuation transmission.
- Point-in-time integrity.

Preserve original 7.3.6 and 7.4 acceptance artifacts.

Add regression tests for material corrections.

Run the full offline suite at final acceptance.

Run Ruff check, format check and unfiltered Pylint.


Avoid unrelated cleanup.

---

## 20. Deliverables

Produce:

- docs/02_development_plan/milestone_7.4.1.md
- docs/audit/m7_4_1_component_testing_guide.md
- docs/audit/m7_4_1_component_regression_matrix.md
- docs/audit/m7_4_1_coverage_root_causes.md
- docs/audit/m7_4_1_accounting_reconciliation.md
- docs/audit/m7_4_1_research_improvements.md
- docs/audit/m7_4_1_incremental_budget_experiment.md
- docs/audit/m7_4_1_recommended_next_priorities.md
- docs/audit/m7_4_1_acceptance.md

Provide machine-readable results where useful.

Update README, PROGRESS and AGENTS.md with the practical component
development workflow.

Private portfolio reports must remain gitignored.

Do not commit private balances, credentials, personal positions,
raw restricted-provider responses or sensitive broker information.

Commit independent work packages.

Push the completed feature branch.

Do not merge into main until reviewed.

---

## 21. Execution priorities and completion rules

This milestone contains a broad financial research scope.

Prioritize in this order:

1. Critical correctness and eligibility defects.
2. Independent testability of affected financial components.
3. Recovery of useful information already available in existing data.
4. Acquisition of missing accessible primary evidence.
5. Improvements that unblock the largest economically material
   portfolio exposures.
6. Targeted AI research.
7. Integrated portfolio acceptance.
8. Documentation.

Do not spend the majority of development effort building testing
infrastructure, registries, abstract frameworks or reports.

Implement component-level testability through actual financial
improvements.

Do not attempt to perfect every financial category before completing
the real portfolio experiment.

If significant acquisition limitations remain after reasonable
investigation, quantify their practical impact and identify the
most economical next solution.

Do not repeatedly launch complete analyses during development.

Do not request repetitive permission to continue already authorized
work.

If blocked, record the precise blocker, remaining work and next
executable action.

Before completion, answer the following questions:

1. What percentage of the portfolio can now be meaningfully analyzed?
2. Why were eight company-specific returns previously available
   despite zero publishable valuations?
3. Which financial observations were recovered from existing evidence?
4. Which required genuinely new acquisition?
5. Which research stages remain the principal bottlenecks?
6. How much company-specific research can be obtained for €1,
   €2 and €3?
7. Which components can now be improved independently without
   executing the whole pipeline?
8. How much of the optimizer still relies on generic assumptions?
9. Are portfolio decisions materially more informative?
10. What is the highest-value next development investment?

The final objective is a research system whose individual analytical
components can be improved rapidly, economically and independently,
and whose portfolio decisions are increasingly supported by genuine
financial understanding.

Do not start Milestone 8.