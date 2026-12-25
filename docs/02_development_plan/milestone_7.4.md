# Milestone 7.4 — Integrated Financial Research, Portfolio Intelligence and Rebalancing

## 1. Mission

Integrate the latest financial research and valuation engine with
the previously developed and independently validated security-level
portfolio optimization and rebalancing engine.

This milestone brings together the major components of the project:

- Macroeconomic and financial-market conditions.
- Geopolitical and regulatory developments.
- Sector and economic-cycle analysis.
- Company fundamental research.
- Management and governance assessment.
- Recursive economic dependencies.
- Independent valuations.
- Red flags and investment eligibility.
- Broker portfolio accounting.
- Multi-asset risk analysis.
- Strategic and tactical asset allocation.
- Security-level portfolio optimization.
- Transaction costs, taxation and funding constraints.
- Counterfactual portfolio comparisons.

The final objective is a coherent, end-to-end investment research
and portfolio decision-support system.

The user should be able to analyze an existing real portfolio and
understand:

- What they own.
- What economic risks they are exposed to.
- Which holdings warrant further investigation.
- Which holdings appear fundamentally attractive or unattractive.
- Which conclusions are sufficiently supported.
- How macroeconomic conditions affect the portfolio.
- What asset allocation is appropriate under their mandate.
- Which feasible adjustments could improve the portfolio.
- Whether making no changes is preferable.
- What additional information could materially improve decisions.

The project remains read-only.

No trading, order submission, broker modifications or autonomous
execution.

Do not start Milestone 8 or implement global opportunity screening.

---

## 2. Repository and branch management

Current expected repository state:

- main at or after 888d79d.
- feat/milestone-7.3.1 frozen at 24a0de8.
- 7.3.5 AI efficiency integrated into main.
- 7.3.6 autonomous financial research integrated into main.
- 7.3.6.1 financial correctness repairs integrated into main.

Verify the actual current state before proceeding.

Read:

- AGENTS.md.
- README.md.
- PROGRESS.md.
- Relevant development plans.
- Relevant acceptance and independent review reports.
- Milestone 7.3 and 7.3.1 specifications.
- Milestone 7.3.5 efficiency documentation.
- Milestone 7.3.6 and 7.3.6.1 acceptance documentation.
- Existing portfolio optimization acceptance experiments.

Do not restart previous milestones.

### Branch strategy

1. Fetch origin.
2. Inspect local changes, branches and working trees.
3. Preserve all unrelated and untracked work.
4. Create an isolated worktree from the latest accepted main.
5. Create branch:

   feat/portfolio-integration

6. Perform all Milestone 7.4 work there.

The first work package is merging feat/milestone-7.3.1 into this
integration branch.

Do not merge directly into main.

Do not rewrite the frozen branch.

Do not force-push, discard changes, delete unrelated worktrees or
modify unrelated branches.

Persist this specification in:

docs/02_development_plan/milestone_7.4.md

Maintain concise progress documentation and commit coherent work
packages separately.

---

## 3. Development economy and execution constraints

Development cost and duration matter.

Use the economical development workflow introduced by 7.3.5.

### Default development behavior

- Offline execution.
- Recorded real financial evidence.
- Existing frozen company analyses.
- Existing portfolio snapshots.
- Targeted unit tests.
- Isolated stage execution.
- Persistent provider and research caches.
- Deterministic reconstruction.
- Incremental validation.

Do not repeatedly execute full company analyses or portfolio research
during ordinary development.

Do not delete shared caches.

Do not re-acquire known evidence unnecessarily.

Do not repeat paid AI calls to test deterministic calculations.

Use existing scripts/dev.py utilities and offline checkpoints.

### AI and external expenditure

Integration and deterministic development: €0 live AI expenditure.

Final targeted live acceptance: maximum €3 additional application AI
and paid-search expenditure, within the overall monthly budget.

Before live acceptance:

- Estimate expected expenditure.
- Identify available cached research.
- Identify remaining information gaps.
- Prioritize the highest-value missing analyses.
- Allocate the available budget accordingly.
- Preserve sufficient budget for final validation.

Use approved GPT-6-generation or newer models.

No new subscriptions or purchases.

Public data acquisition is permitted when genuinely necessary,
respecting existing provider limitations and acquisition policies.

### Coding-agent economy

Avoid extensive repetitive exploration and unnecessary rewrites.

Reuse existing abstractions, commands and financial engines.

Do not create a second portfolio optimizer, research engine,
valuation engine or broker-accounting implementation.

Use additional agents only when independent expertise or review
provides substantial value.

Avoid concurrent modifications to shared modules.

Do not spend substantial effort on unrelated lint cleanup, cosmetic
refactoring or speculative architecture.

---

# PHASE A — Branch reconciliation and analytical contracts

## WP1. Merge and preserve both implementations

Merge the frozen feat/milestone-7.3.1 branch into
feat/portfolio-integration.

Before merging, compare both branches and identify overlapping
changes, incompatible contracts and likely semantic conflicts.

Do not assume that a clean Git merge establishes functional
compatibility.

Pay particular attention to:

- src/invest/cli.py.
- src/invest/portfolio/security_assessment.py.
- Expected-return calculations.
- Portfolio eligibility.
- Research result schemas.
- Accounting and instrument identity.
- Portfolio research acquisition.
- Portfolio allocation and reporting.
- README.md and PROGRESS.md.
- Test fixtures and acceptance scripts.

Preserve the latest main implementations of:

- Financial observation normalization.
- Currency and listing integrity.
- AI efficiency and budget accounting.
- Research caching.
- Economic classification.
- Guidance and management research.
- Dependency compilation and transmission.
- Valuation publication restrictions.
- Diagnostic valuation separation.
- Red-flag consequences.
- Point-in-time controls.

Preserve the frozen branch's validated improvements to:

- DCF roll-forward.
- Shareholder total-return calculations.
- Cash and NAV decomposition.
- Security-level covariance.
- Portfolio optimization.
- Security permissions.
- Strategic allocation integration.
- Funding and account-level cash conservation.
- Tax-lot provenance.
- Counterfactual post-trade reconstruction.
- Economic downside assessment.
- Tax uncertainty bounds.
- Decision consistency.

Create a reconciliation record identifying the major differences,
chosen resolutions and regression tests.

Run the existing regression suite after merge.

Investigate any regression against both parent branches.

Commit the merge and necessary compatibility repairs separately
where practical.

---

## WP2. Unified research-to-portfolio data contract

Trace the complete production data flow:

Broker holdings
→ Instrument identity
→ Economic classification
→ Issuer resolution
→ Company research
→ Financial statements
→ Economic dependencies
→ Valuation
→ Red flags
→ Eligibility
→ Expected returns
→ Portfolio optimization
→ Counterfactual comparison
→ Final decision report.

Identify existing disconnected stages, incompatible field names,
fallback paths, lost identifiers and silently discarded observations.

Use one authoritative interpretation of each financial concept
throughout the integrated system.

### Required identity distinctions

Preserve:

- Issuer identity.
- Instrument identity.
- Listing identity.
- Share class.
- ADR/ADS ratio.
- Broker-specific instrument identifiers.
- Reporting currency.
- Trading currency.
- Portfolio base currency.
- Economic currency exposure.
- Domicile.
- Operating geography.
- Listing venue.

Research may be reused across multiple holdings of the same issuer.

Market prices, tradability, currency conversion, broker restrictions
and tax lots must remain instrument-specific.

Prevent duplicate research for identical economic issuers.

Prevent double-counting issuer exposure through cross-listings,
multiple accounts and fund look-through.

Never transfer a price between listings without verified economic
and currency conversion.

### Compatibility

Provide explicit handling of:

- Missing fields.
- Legacy cached research.
- Incompatible schema versions.
- Superseded evidence.
- Different reporting timestamps.
- Incomplete classifications.
- Conditional calculations.

Do not silently treat an incompatible cached result as a current,
fully validated analysis.

---

## WP3. Publication, red flags and eligibility

This is a critical integration requirement.

The latest main implementation introduced strict separation between
authoritative valuations and diagnostic calculations.

The integration must preserve it throughout portfolio analysis.

### Mandatory invariants

A company-specific valuation may influence authoritative portfolio
allocation only when the necessary conditions are satisfied.

At minimum:

eligible_for_valuation_driven_allocation
implies point_estimate_publishable.

A withheld valuation must not become an actionable expected return
through another field or fallback.

A diagnostic valuation must not be interpreted as an authoritative
investment opportunity.

A missing price must not become zero.

A missing expected return must not become zero.

Missing research must not become positive investment evidence.

Missing red-flag coverage must not imply health.

A failed analysis must not discard successful analyses of unrelated
companies.

A critical red flag must preserve its purchase restriction.

A manual-review requirement must remain visible and enforceable.

An inaccessible asset must not contribute deployable capital.

An investment restriction must constrain the optimization itself,
rather than only generating a warning after optimization.

### Distinguish portfolio capabilities

Report separate eligibility for:

- Portfolio accounting.
- Historical performance.
- Market-risk analysis.
- Covariance-based analysis.
- Strategic asset allocation.
- Fundamental scenario analysis.
- Security-level optimization.
- Valuation-driven optimization.
- Transaction implementation simulation.
- Manual-review-only analysis.

Do not make unavailable fundamental analysis block unrelated
market-risk calculations.

Do not allow successful market-risk analysis to override unavailable
fundamental research.

### Permission model

Distinguish:

- Hold permitted.
- Increase permitted.
- Reduce permitted.
- Exit permitted.
- Purchase prohibited.
- Manual review required.
- Locked.
- Restricted.
- Untradeable.
- Insufficient information.

A red flag does not automatically imply a sale.

A missing valuation does not automatically imply a sale.

A stock trading below purchase price must not automatically be
considered attractive or unattractive.

Preserve the user's explicit investment policy.

---

# PHASE B — Portfolio-wide research intelligence

## WP4. Automatic portfolio research orchestration

Integrate the production invest analyze engine into the ordinary
portfolio workflow.

The system should automatically determine:

- Which holdings require issuer research.
- Which holdings already have valid cached research.
- Which research components are stale.
- Which holdings require incremental investigation.
- Which instruments need asset-specific analysis.
- Which holdings cannot currently be assessed.

Do not require the user to prepare hand-written research JSON files.

Use existing commands and extend them where necessary.

### Research prioritization

Research should be prioritized according to:

- Percentage of portfolio NAV.
- Economic materiality.
- Contribution to portfolio risk.
- Concentration.
- Research staleness.
- Missing information.
- Exposure to material recent events.
- Red-flag severity.
- Potential decision impact.
- Expected information gained per euro.
- Cross-company reusability.

A small but highly concentrated economic risk may warrant research
ahead of a larger, well-understood holding.

### Progressive research depth

Support:

- Cached-only assessment.
- Quick research.
- Standard research.
- Deep research.
- Automatic/adaptive research depth.

For automatic mode, escalate research when additional evidence
could materially change:

- Eligibility.
- Risk classification.
- Expected return.
- Valuation range.
- Proposed allocation.
- Investment thesis.
- Portfolio-level decision.

Reuse compatible evidence when escalating depth.

Do not launch deep research independently for every company.

### Research planning

Before a potentially expensive portfolio run, support a research
plan or estimate-only mode showing:

- Unique issuers.
- Research already available.
- Research requiring refresh.
- Missing stages.
- Planned depth.
- Estimated provider requests.
- Estimated AI calls.
- Estimated token consumption.
- Estimated expenditure.
- Expected NAV coverage improvement.
- Reason for prioritization.

Provide a deterministic budget cap.

When exhausted, preserve completed work and report remaining
research priorities.

Support resumable execution.

---

## WP5. Shared economic intelligence and cache reuse

Integrate portfolio research with the existing macroeconomic,
sector, geopolitical and recursive dependency infrastructure.

Shared information should be acquired and processed once per
compatible analytical context.

Examples:

- Interest-rate curves.
- Inflation.
- Credit conditions.
- Currency movements.
- Commodity prices.
- Oil and jet-fuel prices.
- Tariffs.
- Export restrictions.
- Semiconductor investment cycles.
- Sector operating conditions.
- Regulatory changes.
- Industry peer financials.

Reuse existing canonical factor identities.

Maintain freshness and point-in-time semantics.

Distinguish:

- Shared observations.
- Shared economic events.
- Shared scenario paths.
- Issuer-specific exposure.
- Issuer-specific sensitivity.
- Portfolio-level aggregate exposure.

A shared event does not imply identical consequences across issuers.

For example, the same oil-price increase may benefit an energy
producer while harming an airline.

### Selective invalidation

Demonstrate that:

- A new oil-price observation invalidates relevant downstream analyses.
- It does not invalidate unrelated governance research.
- A new filing invalidates affected issuer research.
- A changed listing price does not invalidate fundamental evidence.
- A new geopolitical event invalidates affected exposure assessments.
- A formatting change requires no new AI calls.
- Repeating the same analysis reuses compatible results.

Measure actual reuse rather than counting matching factor IDs.

Do not create another independent cache framework.

---

## WP6. Real portfolio research coverage

Use the latest authoritative stored portfolio snapshot.

Do not require live broker reauthentication to perform ordinary
integration validation.

Use read-only broker access only when already available and necessary.

Respect existing snapshot provenance and staleness.

Never mix demonstration holdings with the user's portfolio.

Never use stored enriched reports as authoritative accounting inputs.

Preserve previously established restrictions, including stranded
or inaccessible assets.

### Build a complete coverage funnel

For each instrument and issuer report:

- Accounting identification.
- Economic classification.
- Issuer identity resolution.
- Market price availability.
- Historical market-data coverage.
- Financial statement availability.
- Research availability.
- Guidance availability.
- Management evidence.
- Red-flag evidence coverage.
- Peer availability.
- Dependency coverage.
- Quantified dependencies.
- Publishable valuation.
- Expected-return availability.
- Allocation eligibility.
- Purchase eligibility.
- Remaining limitations.

Report counts and NAV-weighted coverage.

Use appropriate denominators:

- Total accounting NAV.
- Investable NAV.
- Research-eligible NAV.
- Operating-company equity NAV.
- Security-optimization universe.
- Relevant asset-class NAV.

Do not confuse financial statement coverage with valuation coverage.

Do not confuse valuation coverage with allocation eligibility.

Do not report 100% research coverage merely because every holding
has a classification or generic baseline return.

### Explain missing coverage

Group unresolved holdings by root cause:

- Missing instrument identity.
- Missing issuer mapping.
- Missing filing.
- Missing financial observation.
- Insufficient management evidence.
- Unsupported specialized methodology.
- Unavailable external provider.
- Research budget.
- Stale data.
- Ambiguous economic classification.
- Economic validation failure.
- Material red flags.
- Unresolved claims.

Quantify the impact of each category on portfolio coverage.

This is a mandatory deliverable because it will guide subsequent
research improvements.

---

# PHASE C — Integrated expected returns and risk

## WP7. Expected-return reconciliation

Reconcile the frozen 7.3.1 expected-return machinery with the
latest research and valuation outputs.

Preserve genuine DCF roll-forward using forecast cash flows,
remaining future cash flows and terminal economics.

Do not substitute simple price-to-fair-value convergence for a
shareholder-return model.

Do not count convergence twice.

Do not automatically classify valuation upside as an annual return.

### Return components

Where supported, distinguish:

- Business growth.
- Evolution of intrinsic value.
- Change in market-price-to-intrinsic-value ratio.
- Dividends.
- Share repurchases.
- Dilution.
- Currency effects.
- Other shareholder distributions.

Ensure consistent timing and financing.

Avoid double-counting:

- Buybacks already represented by share-count changes.
- Dividends already included in total-return histories.
- Reinvestment already reflected in cash flows.
- FX already embedded in base-currency observations.
- Enterprise and shareholder cash flows.

Preserve appropriate differences between FCFF, FCFE, bank,
insurance and REIT methodologies.

### Critical known integration issue

The frozen 7.3.1 implementation propagates:

- return_basis
- total_return_conditional

through expected_returns.py and decision_engine.py.

However, the counterfactual implementation appears not to consume
these labels when classifying and comparing numerical returns.

Investigate and correct this end-to-end.

A price-only expected return must not silently compete with a total
shareholder return as if the two were equivalent.

Explicitly distinguish:

- Verified total return.
- Conditional total return.
- Price-only return.
- Strategic asset-class baseline.
- Generic market baseline.
- Missing return.

Require comparable bases for authoritative recommendations.

When incompatible, use justified comparable scenarios or withhold
the affected recommendation.

### Share-count integrity

Distinguish:

- Current shares outstanding.
- Weighted-average diluted shares.
- Forecast diluted shares.
- ADR/ADS ratios.
- Future buybacks.
- Stock-based compensation.
- Share issuance.

Do not silently substitute historical weighted-average diluted
shares for current outstanding shares.

Use an appropriate basis for earnings-per-share calculations and
an appropriate economically diluted denominator for intrinsic value.

Preserve unresolved limitations.

### Return horizons

Support applicable horizons such as 1, 3, 5 and 10 years.

Report annualized and cumulative returns separately.

Preserve downside, central and upside estimates.

Expose uncertainty and source provenance.

### Fallback behavior

The previous implementation sometimes assigned a common 5% baseline
to many holdings.

A generic baseline may support explicitly labelled risk or strategic
experiments.

It must not create artificial company-specific investment attractiveness.

Do not rank securities as fundamentally superior merely because one
has a favorable generic fallback.

Report the proportion of expected portfolio return originating from:

- Company-specific financial research.
- Asset-class assumptions.
- Generic fallback.
- Cash assumptions.
- Unresolved exposures.

---

## WP8. Risk and covariance reconciliation

Integrate the existing 7.1.3, 7.2 and 7.3.1 risk machinery.

Use coherent:

- Asset identities.
- Base currencies.
- Return definitions.
- Historical windows.
- Observation frequencies.
- Corporate-action adjustments.
- Portfolio weights.
- Excluded exposures.
- Covariance models.

Investigate the previously reported real-portfolio security-level
volatility of approximately 2.26%.

Determine independently whether it is correct.

Potential causes to investigate include:

- Sleeve versus whole-portfolio normalization.
- Missing holdings.
- Incorrect annualization.
- Percentage versus decimal conversion.
- Cash classification.
- Foreign-currency returns.
- Excluded instruments.
- Renormalization.
- Cross-listings.
- Covariance scaling.
- Stale prices.
- Pairwise missing-data handling.

Do not assume the previous result is wrong simply because it is low.

Independently reconstruct representative risk calculations.

Require:

Portfolio variance = wᵀΣw.

Risk contributions reconcile to portfolio volatility under the
chosen methodology.

Use consistent covariance fingerprints throughout each comparison.

Report:

- Coverage before renormalization.
- Effective sample size.
- Missing NAV weight.
- Proxy exposure.
- Covariance quality.
- Positive-semidefinite validation.
- Fallback assumptions.
- Artificial diversification risks.

Never silently assign zero risk to unobserved risky assets.

Preserve base-currency cash and foreign-currency cash distinctions.

---

## WP9. Integrated economic exposure and stress testing

Use the combined issuer research and shared economic graph to
assess portfolio-wide dependencies.

Identify material common exposures such as:

- Interest rates.
- Inflation.
- Credit conditions.
- USD/EUR and other currencies.
- Energy prices.
- Semiconductor capital expenditure.
- Artificial intelligence investment.
- Consumer demand.
- Chinese economic activity.
- Taiwan-related risk.
- Tariffs.
- Export restrictions.
- Regulatory action.

These are examples, not mandatory hardcoded portfolio factors.

Discover additional material shared causes from actual holdings.

Distinguish direct, indirect and overlapping exposure.

Report gross sensitivity, offsetting exposures and net impact.

Preserve uncertainty and unresolved exposures.

Separate:

A. Immediate market-price stress.
B. Fundamental intrinsic-value stress.
C. Multi-period cash-flow stress.

Do not add these together without a justified mechanism.

Ensure dependency-based changes and market-based scenario changes
are not double counted.

Use existing scenario and transmission machinery.

Demonstrate at least one real shared-factor scenario across
multiple holdings where cached evidence permits.

---

# PHASE D — Strategic and security-level optimization

## WP10. Strategic allocation integration

Integrate the existing 7.2 strategic and tactical asset allocation
with the 7.3.1 security optimizer.

Use the user's configured policy and actual portfolio constraints.

Do not silently invent preferences.

Preserve the existing default long-term profile where configured:

- Long investment horizon.
- Approximately 35% drawdown tolerance as a risk preference.
- No leverage.
- Minimum liquidity.
- Cash reserves where explicitly configured.

Distinguish hard restrictions from soft preferences.

Support existing asset classes:

- Equities.
- Equity ETFs.
- Government bonds.
- Corporate bonds.
- Short-duration instruments.
- Money-market instruments.
- Gold and precious metals.
- Cash.
- Crypto.
- Other and restricted assets.

Preserve the distinction between instrument trading currency and
economic exposure.

For example, a EUR-quoted unhedged USD bond fund remains exposed
to USD economics.

### Integration modes

Support:

1. Current allocation preserved.
2. Strategic allocation used as a soft preference.
3. Strategic allocation used as a hard mandate.
4. User-specified target allocation.

Explain the distinction between:

- Whole-portfolio targets.
- Equity-sleeve targets.
- Security weights within a sleeve.
- Investable capital.
- Locked and restricted capital.

Do not renormalize an equity sleeve to the entire portfolio.

Do not force a strategic target when no permitted instrument exists.

Report unmet asset-class targets as implementation gaps.

Global discovery of new securities belongs to Milestone 8.

---

## WP11. Security optimization and feasibility

Preserve the existing security optimization methodologies.

Verify that all authoritative inputs originate from the integrated
research, eligibility and risk engines.

Apply relevant constraints during optimization:

- No leverage.
- Position limits.
- Issuer concentration.
- Sector concentration.
- Geographic exposure.
- Currency exposure.
- Shared economic factor exposure.
- Asset-class limits.
- Liquidity requirements.
- Turnover limits.
- Broker-account cash reserves.
- Purchase restrictions.
- Restricted holdings.
- Locked positions.
- User-specified constraints.
- Relevant tax-lot preferences.

Do not describe a constraint as enforced if it is only reported.

Distinguish:

- Enforced.
- Partially enforced.
- Unsupported.
- Not applicable.

Where mandatory constraints are unsupported, prevent authoritative
recommendation publication.

Preserve the distinction between:

- Numerical convergence.
- Mathematical feasibility.
- Economic eligibility.
- Implementation feasibility.
- Recommendation eligibility.

An infeasible mandate must return an explicit infeasible status.

Never promote the least-bad infeasible alternative to a recommendation.

Do not force the optimizer to produce transactions.

Preserve the existing portfolio as a genuine alternative.

---

## WP12. Transaction, funding and tax-lot integration

Preserve and validate the 7.3.1 transaction implementation machinery.

This remains a simulation only.

For each alternative:

1. Determine permitted target positions.
2. Convert target weights to quantities.
3. Apply listing and instrument constraints.
4. Apply fractional-share and rounding rules.
5. Determine intended purchases and sales.
6. Apply funding by account and currency.
7. Apply available cash and cash reserves.
8. Account for transaction and FX costs.
9. Evaluate tax lots and known taxes.
10. Reconstruct the post-transaction portfolio.
11. Re-evaluate policy compliance.
12. Recalculate risk and expected wealth.

No fictional transfers between brokers.

No assumed cross-account liquidity.

No spending of restricted capital.

No double-counting pending orders or reserved cash.

No double application of corporate actions.

Preserve user-supplied manual assets and isolated demonstration
portfolios.

### Tax treatment

Preserve existing jurisdiction-aware tax configuration.

Do not introduce unsupported tax rates or legal assumptions.

Respect acquisition-date and cost-basis provenance.

Distinguish:

- Known taxes.
- Estimated taxes.
- Conditional taxes.
- Unknown taxes.
- Acquisition dates unavailable.
- Tax-lot history incomplete.

Preserve conservative uncertainty bounds.

Material unresolved tax uncertainty must not silently become zero.

Verify that unknown-tax bounds are correctly ordered.

Do not compare a tax uncertainty bound with an economic downside
scenario as if they were the same quantity.

---

## WP13. Counterfactual decisions

Evaluate applicable alternatives through the same complete
post-transaction pipeline.

At minimum consider:

- Do nothing.
- Apply optimized allocation.
- Lower-turnover adjustment.
- Cash-only deployment.
- Contributions-only rebalancing.
- Risk-reduction-only adjustment.
- Strategic allocation adjustment.
- Deferred adjustment pending research.

Where an alternative is unavailable, state why.

For each alternative report:

- Expected gross return.
- Expected wealth after costs.
- Expected wealth after known taxes.
- Conditional net wealth bounds.
- Economic downside.
- Risk and volatility.
- Drawdown estimates where applicable.
- Concentration.
- Liquidity.
- Turnover.
- Transaction costs.
- Tax exposure.
- Coverage.
- Uncertainty.
- Constraint compliance.

Use identical assumptions, horizons and comparable return bases.

Use common random numbers for comparable simulations where applicable.

The final selected alternative must be the one whose actual
post-transaction portfolio was evaluated.

Do not generate transactions from a different target.

### Do-nothing semantics

Distinguish:

- Do nothing because the current portfolio is preferable.
- Do nothing because improvements are economically insignificant.
- Do nothing because costs exceed expected benefits.
- Do nothing because available research is insufficient.
- Do nothing because restrictions prevent improvements.
- No feasible solution because the mandate is impossible.

These outcomes are economically different.

A portfolio with insufficient company-specific research must not be
presented as proven optimal merely because the optimizer generated
no trades.

This distinction is a mandatory acceptance criterion.

---

# PHASE E — User-facing integrated workflow

## WP14. Unified CLI and reporting

Provide a coherent production workflow from the latest portfolio
snapshot to the final integrated analysis.

Reuse existing commands where appropriate.

The user should be able to obtain a complete portfolio analysis
without preparing intermediate JSON files manually.

A desired command could resemble:

invest portfolio analyze \
    --latest \
    --research-depth auto \
    --budget 2 \
    --base-currency EUR \
    --format markdown \
    --report .cache/reports/portfolio/analysis.md

Adapt naming to existing conventions and avoid duplicate commands.

Support, where appropriate:

- Offline execution.
- Cached-only analysis.
- Research planning.
- Estimate-only execution.
- Selected issuer refresh.
- Full refresh.
- Policy configuration.
- Historical cutoff.
- Budget cap.
- Research depth.
- Scenario selection.
- Strategic allocation mode.
- JSON, Markdown and Excel output.

### Final portfolio report

The primary human-readable report should contain:

1. Executive conclusion.
2. Data quality and freshness.
3. Accounting and NAV reconciliation.
4. Current portfolio composition.
5. Asset-class allocation.
6. Geographic and currency exposure.
7. Sector exposure.
8. Economic dependency concentration.
9. Macroeconomic and geopolitical environment.
10. Market and fundamental stress scenarios.
11. Individual holding assessments.
12. Management and red flags.
13. Independent valuations and limitations.
14. Expected returns and uncertainty.
15. Strategic target allocation.
16. Security-level optimization.
17. Counterfactual alternatives.
18. Funding, costs and taxes.
19. Proposed changes where eligible.
20. Reasons for retaining existing positions.
21. Missing information and research priorities.
22. Conditions that would invalidate the decision.

Provide an easily readable consolidated holdings table.

For each applicable holding include:

- Instrument.
- Portfolio weight.
- Economic classification.
- Current price and currency.
- Valuation status.
- Published intrinsic value or explicit withholding.
- Expected-return status.
- Red-flag status.
- Confidence.
- Economic dependencies.
- Risk contribution.
- Eligibility.
- Proposed action or reason for no action.

Do not drown material conclusions in repetitive generic explanations.

Require JSON, Markdown and Excel to agree on material numerical
results, recommendations and eligibility.

### Privacy

All actual user portfolio reports must remain in private gitignored
directories.

Committed acceptance documentation may contain anonymized findings
and aggregate coverage percentages.

Do not commit precise balances, position values, account identifiers,
broker responses or secrets.

---

# PHASE F — Acceptance and independent validation

## WP15. Real portfolio acceptance

Use the actual latest stored IBKR and eToro portfolio snapshots.

Use existing private caches and research outputs where compatible.

Do not fabricate missing data to demonstrate success.

Do not require a live broker login if existing snapshots are
sufficient for integration validation.

Disclose any staleness.

### Mandatory experiments

Run and record the following scenarios using real portfolio evidence
and controlled deterministic fixtures where appropriate:

1. Current portfolio versus itself.
2. No trading allowed.
3. Existing portfolio under configured policy.
4. Cached research only.
5. Budget-limited incremental research.
6. Strategic allocation as soft preference.
7. Strategic allocation as hard mandate.
8. Impossible mandate.
9. Restricted asset present.
10. Critical red flag present.
11. Manual-review security.
12. Missing company valuation.
13. Diagnostic-only valuation.
14. Price-only versus total-return incompatibility.
15. Unknown material tax liability.
16. High transaction costs.
17. Multi-broker funding restriction.
18. Cash-only deployment.
19. Withdrawal requiring liquidity.
20. Increased equity correlations.
21. Interest-rate shock.
22. Commodity shock with opposing issuer exposures.
23. Currency shock.
24. Material concentration limit.
25. Changed company filing.
26. Price-only refresh.
27. Repeated identical analysis.
28. Deliberately incomplete research coverage.

Reuse and extend the existing 7.3.1 experimental harness.

Do not unnecessarily repeat expensive live research for each scenario.

Freeze one consistent private acceptance snapshot and reuse it across
experiments.

### Required invariants

- Current portfolio versus itself has zero turnover and zero costs.
- No-trading produces zero transactions.
- Restricted capital is never deployed.
- A blocked security cannot be increased.
- An infeasible mandate cannot produce an actionable recommendation.
- Unknown material tax cannot be silently ignored.
- Diagnostic valuations cannot drive authoritative decisions.
- Missing company returns cannot silently become zero.
- Generic baseline returns cannot masquerade as company-specific
  research.
- All material return comparisons have compatible bases.
- All post-transaction portfolios reconcile.
- Cash is conserved per account and currency.
- Risk calculations use the intended covariance.
- Reported transaction costs match reconstructed transactions.
- Final actions match the selected counterfactual.
- Identical evidence and configuration permit deterministic replay.
- Research failures for one issuer preserve other successful results.
- Repeating an unchanged analysis incurs no unnecessary AI calls.

Convert these into executable assertions.

Do not merely describe them in documentation.

---

## WP16. Independent numerical reconstruction

Independently reconstruct selected real and controlled cases.

Do not import the production calculation functions being verified.

At minimum independently verify:

- Accounting and investable NAV.
- Portfolio weights.
- Cash and restricted exposure.
- Portfolio variance.
- Risk contributions.
- Company-specific expected returns.
- Portfolio expected returns.
- Turnover.
- Transaction costs.
- Funding constraints.
- Tax bounds.
- Post-trade holdings.
- Economic downside.
- Net wealth comparison.
- Selected alternative.

Report numerical tolerances and discrepancies.

Investigate any economically material disagreement.

Verify that deterministic reconstruction reproducing a number is
supported by appropriate financial inputs.

---

## WP17. Independent integration review

After implementation, perform a bounded independent review.

Review the actual merged production code and generated portfolio
outputs.

Prioritize:

- Eligibility bypasses.
- Diagnostic valuation leakage.
- Price-only versus total-return mixing.
- Incorrect security identity.
- Baseline fallback dominance.
- Financial and economic double counting.
- Portfolio risk scaling.
- Missing exposure.
- Tax and funding errors.
- Recommendation consistency.
- False claims of analytical completeness.
- Cache contamination.
- Private data leakage.

Repair confirmed material defects.

Use targeted regression tests and offline replay.

Avoid open-ended additional work packages.

---

# PHASE G — Final assessment and next development priorities

## WP18. Quantify the actual usefulness of the integrated system

This is one of the most important deliverables of the milestone.

Using the user's real portfolio, answer:

1. What percentage of portfolio NAV is reliably accounted for?
2. What percentage has reliable historical market data?
3. What percentage has meaningful issuer research?
4. What percentage has sufficient financial statements?
5. What percentage has useful management analysis?
6. What percentage has credible economic peer comparisons?
7. What percentage has quantified dependencies?
8. What percentage has financially defensible valuations?
9. What percentage has company-specific expected returns?
10. What percentage is eligible for valuation-driven allocation?
11. How much of the optimizer relies on generic assumptions?
12. How much of the portfolio requires manual review?
13. Which missing information most limits useful decisions?
14. What would it cost to materially improve that coverage?
15. Can the optimizer currently make economically meaningful
    distinctions between holdings?
16. Does the integrated system provide useful conclusions even
    when no transactions are recommended?

Provide NAV-weighted results and issuer counts.

Distinguish data acquisition deficiencies from analytical deficiencies
and genuine investment restrictions.

### Recommended future improvements

Produce a prioritized development backlog for a possible Milestone 7.5.

Rank proposed improvements by:

- Portfolio NAV affected.
- Economic materiality.
- Decision impact.
- Implementation effort.
- Incremental data cost.
- Estimated improvement in research coverage.
- Reusability across companies.

Examples may include:

- International filing coverage.
- Operating KPI extraction.
- Guidance precision.
- Management evidence.
- Economic peer acquisition.
- Industry-specific financial models.
- Fund look-through.
- News and geopolitical acquisition.
- Additional provider entitlements.
- More efficient research orchestration.

Do not begin implementing this backlog during 7.4.

The objective is to let actual portfolio results determine the
next research priorities.

---

# 19. Final engineering verification

Run:

- Targeted integration and regression tests.
- Existing 7.3.1 numerical reconstruction.
- Updated integrated acceptance experiments.
- Complete offline test suite.
- Ruff check.
- Ruff format check.
- Full unfiltered Pylint.
- Clean-checkout verification where practical.

Record actual results.

Establish pre-existing quality baselines before attributing failures.

Do not hide issues through filtering, disabled tests or relaxed
thresholds.

Do not undertake unrelated project-wide cleanup.

---

# 20. Deliverables

Produce:

- docs/02_development_plan/milestone_7.4.md
- docs/audit/m7_4_merge_reconciliation.md
- docs/audit/m7_4_analytical_contracts.md
- docs/audit/m7_4_research_coverage.md
- docs/audit/m7_4_expected_return_validation.md
- docs/audit/m7_4_risk_reconciliation.md
- docs/audit/m7_4_experiments_table.md
- docs/audit/m7_4_independent_reconstruction.py
- docs/audit/m7_4_independent_reconstruction_results.json
- docs/audit/m7_4_integration_review.md
- docs/audit/m7_4_cost_runtime_cache_audit.md
- docs/audit/m7_4_recommended_next_priorities.md
- docs/audit/m7_4_acceptance.md

Provide machine-readable equivalents where useful.

Generate the actual integrated portfolio report in a private,
gitignored location.

Update README and PROGRESS accurately.

Preserve original 7.3.1 and 7.3.6 acceptance artifacts.

Commit coherent work packages separately.

Push feat/portfolio-integration when completed, subject to privacy
verification.

Do not merge into main until reviewed.

---

# 21. Execution and completion rules

Work progressively through the milestone without unnecessary
confirmation requests.

Do not stop after the Git merge.

Do not stop after making the test suite green.

Do not stop after integrating interfaces without exercising actual
financial and portfolio calculations.

Do not attempt to solve every remaining acquisition weakness.

Where information remains genuinely unavailable, preserve the
limitation and continue integrating the supported functionality.

Use the existing research and optimization machinery rather than
rebuilding it.

If context becomes limited, persist precise continuation state with
completed work, pending requirements, current budget and next
executable steps.

Avoid repetitive narration of intended tool calls.

When a material design question arises, inspect the existing
implementation, specifications and evidence before asking the user.

The final acceptance report must distinguish:

- Engineering integration readiness.
- Portfolio accounting readiness.
- Portfolio risk-analysis readiness.
- Strategic allocation readiness.
- Supervised security-optimization readiness.
- Autonomous valuation-driven recommendation readiness.

Do not conflate these readiness levels.

A successful technical integration may legitimately reveal that
valuation-driven recommendations remain unavailable for much of
the portfolio.

That is a useful result when the limitations are quantified,
explained and enforced.

Do not start Milestone 7.5 or Milestone 8.

Final objective:

Given the user's actual portfolio, produce a coherent, reproducible,
economically defensible assessment of current holdings, risks,
strategic allocation, security-level alternatives and research gaps,
with simulated recommendations only where supported by sufficiently
reliable evidence.