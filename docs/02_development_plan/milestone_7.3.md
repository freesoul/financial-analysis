Implement Milestone 7.3 — Individual security optimization,
portfolio construction and actionable rebalancing.

Milestones 7.2A–F are accepted as the development foundation.

The combined implementation is available at commit d23dd87.

Read the original project specification, README.md, PROGRESS.md,
docs/14_remaining_development_roadmap.md and the existing
valuation, portfolio, allocation, red-flag and acquisition audits.

First persist this specification in:

docs/19_security_optimization_and_rebalancing_spec.md

Reference it from PROGRESS.md.

The central objective is to transform the existing top-down
economic research, company intelligence, independent valuations,
portfolio accounting and strategic allocation into a coherent,
evidence-grounded portfolio decision engine.

Given an existing portfolio, determine which securities deserve
to be increased, maintained, reduced or removed, in what amounts,
under which conditions and for what economic reasons.

This milestone is strictly analytical and read-only.

No broker order placement, cancellation or modification.
No new subscriptions.
Do not start Milestone 8 yet.

============================================================
7.3A — SECURITY-LEVEL EXPECTED RETURNS AND ELIGIBILITY
============================================================

1. UNIFIED SECURITY ASSESSMENT

Create a reusable security assessment model integrating:

- Current verified listing price.
- Independent intrinsic valuation.
- Valuation uncertainty.
- Reverse DCF and market-implied expectations.
- Historical and forecast financial performance.
- Expected revenue and earnings growth.
- Free cash flow.
- Dividends and distributions.
- Net buybacks and dilution.
- Management competence and integrity.
- Capital allocation quality.
- Competitive advantages and deterioration.
- Guidance credibility.
- Industry and sector cycles.
- Macroeconomic exposure.
- Geopolitical exposure.
- Recursive economic dependencies.
- Red flags and investment thesis validity.
- Independent analyst comparisons where available.
- Liquidity and transaction costs.

Reuse the existing M3–M7 services.

Do not create a second valuation engine or duplicate research
pipelines.

Research each unique underlying issuer once and reuse it across
multiple listings and brokers.

Preserve listing-specific prices, currencies, share classes
and ADR ratios.

2. FORWARD-LOOKING INVESTMENT RETURNS

Translate independent valuations into conditional investment
return scenarios over 1, 3, 5 and 10 years where appropriate.

Distinguish:

- Current intrinsic value.
- Expected future intrinsic value.
- Current market price.
- Potential valuation convergence.
- Expected cash distributions.
- Reinvestment.
- Changes in valuation multiples.
- Currency effects.
- Permanent impairment.

A 40% discount to estimated intrinsic value does not imply
a 40% expected annual return.

Do not automatically assume full valuation convergence.

Compare multiple convergence assumptions, including persistent
undervaluation and further multiple contraction.

Avoid double-counting growth, reinvestment, dividends,
buybacks, dilution and terminal valuation effects.

Calculate:

- Expected arithmetic return where defensible.
- Compound annual growth scenarios.
- Inflation-adjusted return.
- Downside and upside ranges.
- Break-even assumptions.
- Margin of safety.
- Potential permanent capital loss.
- Confidence and sensitivity to key assumptions.

Do not invent scenario probabilities.

Use common economic scenarios across companies where appropriate.

Quantify how much expected return depends on fundamentals
versus multiple expansion or valuation convergence.

Use a dependable fallback or explicit refusal where no
credible valuation is available.

3. ELIGIBILITY AND RED-FLAG CALIBRATION

The current acceptance report shows:

- 48 assessed issuers.
- 2 allowed.
- 12 partial coverage.
- 33 manual review.
- 1 insufficient evidence.

Investigate the distribution of manual-review reasons.

Identify rules generating unusually frequent findings and
determine whether this reflects real economic risks,
industry-specific characteristics, missing evidence,
historical events or false positives.

Produce a private breakdown by rule, severity, industry,
confidence and affected NAV.

Do not lower thresholds simply to increase eligibility.

Review representative cases independently.

Implement explicit action-specific permissions for:

- Portfolio risk analysis.
- Existing-position assessment.
- Maintaining an existing position.
- Increasing an existing position.
- Opening a new position.
- Reducing exposure for risk management.
- Valuation-driven optimization.
- Mandatory manual review.
- Restricted or inaccessible holdings.

Missing evidence must not imply financial health.

Manual-review status must not mechanically cause liquidation.

Support explicit dated analyst-review decisions with rationale,
evidence, expiration and invalidation conditions.

A model must not clear its own critical finding merely to
make an investment eligible.

4. AUTOMATIC RESEARCH COMPLETION

Before optimization, determine what information is missing
for each material holding.

Prioritize additional research according to:

- Position weight.
- Risk contribution.
- Potential allocation change.
- Uncertainty.
- Red-flag severity.
- Estimated value of additional information.
- Availability of cached research.

Automatically reuse and refresh existing compatible results.

Support partial portfolio analysis when some companies remain
unresolved.

Report exactly which decisions cannot be made and why.

Do not silently exclude unresolved holdings from portfolio risk.

============================================================
7.3B — PORTFOLIO CONSTRUCTION AND POSITION SIZING
============================================================

5. CONNECT STRATEGIC AND SECURITY-LEVEL ALLOCATION

Consume the strategic and tactical allocation ranges from
Milestone 7.2.

Treat them as conditional policy inputs with explicit
uncertainty and decision-use eligibility.

Support:

- Optimizing an existing portfolio.
- Constructing a portfolio from a supplied candidate universe.
- Investing additional contributions.
- Reducing risk.
- Raising cash.
- Increasing geographical diversification.
- Maintaining current strategic allocation.
- Allowing bounded tactical deviations.

Use the current portfolio as a mandatory comparison candidate.

Do not automatically impose the previously generated 19.3%
equity allocation.

Reassess whether the strategic allocation is supported by
fresh assumptions and investor preferences.

If strategic allocation is insufficiently reliable, support
security-level analysis within the current asset-class structure.

6. POSITION SIZING AND OPTIMIZATION

Implement transparent, deterministic and constrained security-level
optimization.

Consider:

- Expected forward returns.
- Return uncertainty.
- Valuation confidence.
- Downside scenarios.
- Empirical covariance.
- Stress-regime covariance.
- Marginal risk contribution.
- Concentration.
- Economic dependencies.
- Geographic exposures.
- Currency exposures.
- Liquidity.
- Management and governance risks.
- Existing positions and unrealized gains.
- Transaction costs.
- Tax consequences where applicable.

Compare multiple defensible methodologies, including:

- Current unchanged holdings.
- Equal-risk or risk-budget approaches.
- Robust constrained mean-variance.
- Scenario-based downside optimization.
- Uncertainty-adjusted expected returns.
- Turnover-penalized optimization.

Use appropriate estimation-error safeguards.

Prevent unreliable expected returns or covariance estimates
from producing extreme allocations.

Report convergence, constraint violations, optimality diagnostics
and sensitivity.

Where necessary, distinguish continuous allocation targets from
realistically implementable discrete positions.

7. HIDDEN ECONOMIC CONCENTRATION

Integrate the existing recursive dependency graph.

Calculate overlapping exposures across direct holdings,
fund holdings and shared underlying businesses.

Investigate exposure to:

- AI infrastructure expenditure.
- Semiconductor manufacturing.
- Taiwan and China.
- Energy and commodity prices.
- Consumer discretionary demand.
- Credit conditions.
- Interest rates.
- Commercial real estate.
- Regulatory changes.
- Foreign currencies.
- Other dynamically discovered economic factors.

Distinguish direct, indirect, gross and net exposures.

Avoid counting correlated companies as independent diversification
without examining their shared causes.

Preserve the distinction between qualitative dependencies,
assumption ranges and verified quantitative sensitivities.

Calculate each position's marginal impact on:

- Portfolio expected return.
- Portfolio volatility.
- Severe scenario losses.
- Economic concentration.
- Liquidity.
- Diversification.

8. CONSTRAINTS

Support configurable hard and soft constraints:

- No leverage.
- No short selling.
- Minimum cash per broker.
- Minimum consolidated liquidity.
- Asset-class target ranges.
- Individual position limits.
- Sector limits.
- Regional limits.
- Economic dependency limits.
- Currency exposure limits.
- Maximum turnover.
- Minimum worthwhile transaction size.
- Restricted holdings.
- Non-tradable assets.
- Investment eligibility.
- Available capital.
- Funding and settlement constraints.

Preserve manual external assets, including physical gold.

Restricted assets must never become funding sources.

Do not silently relax mandatory constraints.

Return an infeasible result with explanations when necessary.

============================================================
7.3C — BROKER, TAX-LOT AND COST-AWARE REBALANCING
============================================================

9. MULTI-BROKER IMPLEMENTATION

Use the existing IBKR and eToro integrations.

Determine target holdings at:

- Consolidated portfolio level.
- Broker level.
- Individual listing level.
- Individual acquisition-lot level where supported.

Consider:

- Settled versus unsettled cash.
- Reserved cash.
- Pending orders.
- Fractional-share support.
- Instrument availability.
- Broker-specific restrictions.
- Currency conversion requirements.
- Duplicate holdings.
- CFD versus underlying ownership.
- Trading venue and liquidity.

Do not assume that cash available at one broker can
immediately finance purchases at another.

Model transfers separately with explicit delays and costs.

Support scenarios where existing pending orders execute,
partially execute or remain unfilled.

Avoid proposing duplicate exposure through pending orders.

10. TRANSACTION COSTS AND TAX LOTS

Implement configurable transaction-cost models including:

- Broker commissions.
- Bid-ask spreads.
- FX conversion costs.
- Slippage.
- Applicable transaction taxes.
- Market-impact assumptions where relevant.

Support configurable investor preferences for:

- Avoiding unnecessary realized losses.
- Avoiding unnecessary taxable gains.
- Prioritizing investments through new contributions.
- Minimizing turnover.
- Waiting for relevant holding-period thresholds.
- Retaining minimum cash in both brokers.

Implement jurisdiction-aware tax modeling with Luxembourg as
the first personal-investor jurisdiction.

Research current applicable rules using authoritative sources.

Version tax assumptions by effective date.

Distinguish supported tax calculations from unknown,
conditional or insufficient-information cases.

Never assume a universal six-month exemption or a universal
loss-deductibility rule without checking applicable conditions.

Respect broker-supported disposal methods and actual lot
selection constraints.

Do not recommend tax-lot choices that the broker cannot execute.

Compare gross and net expected benefits.

11. FUNDING AND IMPLEMENTABILITY

Every proposed purchase must have an identified funding source.

Separate:

- Existing available cash.
- New contributions.
- Proceeds from proposed sales.
- Expected settlement proceeds.
- Currency conversions.
- Explicit external transfers.

Ensure accounting conservation before and after costs.

Do not use the same sale proceeds twice.

Validate proposed quantities, rounding, minimum increments
and residual cash.

Recalculate portfolio risk and constraints after converting
continuous weights into implementable quantities.

============================================================
7.3D — ACTIONABLE PORTFOLIO DECISION REPORT
============================================================

12. DECISION ENGINE

Produce per-security classifications:

- Increase.
- Maintain.
- Reduce.
- Exit.
- Monitor.
- Investigate.
- Restricted.
- Insufficient evidence.

Distinguish the desirability of owning a company from the
desirability of purchasing additional shares at today's price.

A high-quality business may be overpriced.

An undervalued business may have deteriorating fundamentals.

An existing holding may deserve retention without deserving
additional capital.

For every recommendation include:

- Current price and timestamp.
- Current weight.
- Proposed weight and acceptable range.
- Proposed capital change.
- Proposed quantity where supported.
- Broker.
- Funding source.
- Relevant tax lots.
- Estimated costs.
- Expected improvement.
- Economic rationale.
- Counter-thesis.
- Principal risks.
- Confidence.
- Invalidation conditions.
- Conditions that would justify waiting.

Distinguish immediate actions from conditional opportunities.

Do not generate arbitrary price targets or unjustified timing.

13. NO-ACTION AND COUNTERFACTUAL COMPARISONS

Compare at minimum:

- Do nothing.
- Apply proposed rebalancing.
- Invest available cash only.
- Wait and maintain reserves.
- Implement only high-confidence changes.
- Implement a lower-turnover alternative.

Quantify:

- Expected real and nominal wealth.
- Downside distributions.
- Stress losses.
- Concentration.
- Liquidity.
- Tax and transaction costs.
- Expected opportunity cost.
- Sensitivity to uncertain assumptions.

A no-action recommendation is a valid successful outcome.

Reject trades whose anticipated benefits are immaterial
relative to uncertainty and implementation costs.

14. AI RESEARCH AND ADVERSARIAL REVIEW

Use controlled OpenAI research to investigate:

- Material unresolved investment questions.
- Contradictions between valuation and market expectations.
- Changes in management credibility.
- Thesis invalidation.
- Structural versus cyclical deterioration.
- Reasons a proposed sale or purchase could be mistaken.
- Missing evidence that could materially change a decision.

Require an adversarial review of material recommendations.

Keep numerical position sizing, optimization, transaction
quantities and funding deterministic.

AI must not independently authorize actions or override
hard constraints.

Do not transmit private portfolio quantities, balances,
account identifiers or tax lots.

15. CLI AND REPORTS

Implement commands equivalent to:

invest portfolio opportunities-existing
invest portfolio security-assessment
invest portfolio optimize
invest portfolio rebalance
invest portfolio rebalance --contributions-only
invest portfolio rebalance --no-sales
invest portfolio rebalance --high-confidence-only
invest portfolio rebalance --what-if
invest portfolio actions
invest portfolio decision-report

Support:

- Research depth.
- Budget limits.
- Cached-only execution.
- As-of dates.
- Broker selection.
- Additional contributions.
- Required withdrawals.
- Risk-profile overrides.
- JSON, Markdown and Excel.
- Private local reports.

Generate an executive summary followed by drill-down analysis.

Include a prioritized action table and a separate list of
decisions blocked by insufficient evidence.

Explicitly disclose stale broker sessions, stale market prices,
missing transaction history and incomplete tax-lot data.

============================================================
VALIDATION AND DELIVERY
============================================================

16. TESTING

Add deterministic numerical tests and independently reconstructed
reference cases covering:

- Portfolio optimization.
- Infeasible mandates.
- Position sizing.
- Transaction-cost calculations.
- Tax-lot selection.
- Multi-currency funding.
- Multiple brokers.
- Pending orders.
- Locked assets.
- Missing valuations.
- Manual-review findings.
- High uncertainty.
- No-action outcomes.
- Account-level cash conservation.
- Post-rounding constraint compliance.

Include deliberately adverse cases where an apparently
attractive stock worsens overall portfolio quality.

Test that missing data cannot cause automatic liquidation
or fabricated investment opportunities.

Validate against the existing strategic allocation and
risk engines.

17. REAL PORTFOLIO ACCEPTANCE

Use the latest authoritative synchronized personal portfolio.

Run a complete private security assessment and supervised
rebalancing simulation.

Compare:

- Current portfolio.
- Proposed optimized portfolio.
- Lower-turnover alternative.
- No-sales alternative.
- Current asset-class structure with security-level improvements.

Produce a private report containing actual company names,
position weights, amounts, quantities, funding and explanations.

Where current inputs are insufficient, provide conditional
proposals rather than pretending that decisions are executable.

Report coverage separately for:

- Company diagnostics.
- Independent valuation.
- Expected returns.
- Management assessment.
- Economic dependencies.
- Investment eligibility.
- Tax-lot information.
- Implementable rebalance decisions.

18. IMPLEMENTATION ORGANIZATION

Divide the work into independently reviewable packages:

7.3A — Security expected returns and eligibility.
7.3B — Portfolio construction and position sizing.
7.3C — Broker, tax-lot and cost-aware rebalancing.
7.3D — Decisions, counterfactuals and consolidated reporting.

Commit each coherent package separately.

Use a single development worktree for this assignment.
Avoid concurrent agents modifying shared files.

Maintain PROGRESS.md with explicit continuation instructions.

Preserve the existing architecture and reuse working components.

Avoid oversized orchestration modules and duplicated calculations.

Run the full test suite, Ruff and unfiltered Pylint.
Maintain or improve the current quality baseline.

Review all outgoing commits for private financial information.

Never commit actual portfolio balances, quantities, tax lots
or private reports.

Maximum additional live AI development expenditure €4,
subject to the overall monthly budget.

No new subscriptions or purchases.
No broker mutations.
No trade execution.

Proceed autonomously through the defined work packages.

Stop after Milestone 7.3 acceptance.

Do not implement Milestone 8 yet.