Here is the **complete remaining roadmap**, incorporating our original development plan and the refinements we agreed upon throughout development.

Your project is currently at the transition from **financial research and portfolio understanding** to **investment decision-making**.

# Overall roadmap

| Milestone | Objective | Status |
|---|---|---|
| 1 | Foundations, evidence, identity and data acquisition | ✅ |
| 2 | Financial statements and normalization | ✅ |
| 3 | Macroeconomy, geopolitics, volatility and sector cycles | ✅ |
| 4 | Company intelligence and fundamental research | ✅ |
| 5 | Recursive economic dependencies | ✅ |
| 6 | Independent valuation and valuation templates | ✅ |
| 7.0 | Portfolio inventory and accounting | ✅ |
| 7.1 | Portfolio risk and stress testing | ✅ |
| 7.1.1 | Numerical correctness and historical validation | ✅ |
| 7.1.2 | IBKR and eToro integration | ✅ |
| 7.1.3 | Autonomous portfolio enrichment | ✅ |
| **7.2** | **Strategic and adaptive asset allocation** | **Next** |
| 7.2E | Advanced red flags, management integrity and investment thesis monitoring | Pending |
| 7.3 | Individual security optimization and rebalancing | Pending |
| 8 | Investment screening and opportunity discovery | Pending |
| 9 | Backtesting, calibration and performance evaluation | Pending |

---

# Milestone 7.2 — Strategic and adaptive asset allocation

**Central question:** How much of my wealth should I allocate to each asset class given my objectives, market conditions and available opportunities?

This milestone operates primarily at the asset-class level.

## 7.2A — Investor profile and capital market assumptions

### Investor profile

Create configurable investment policies incorporating:

- Investment horizon.
- Financial objectives and future expenditure.
- Expected contributions and withdrawals.
- Emergency reserves.
- Income stability.
- Risk tolerance and financial capacity to absorb losses.
- Maximum acceptable drawdown.
- Minimum liquidity requirements.
- Tax preferences.
- Currency and geographical preferences.
- Broker-specific restrictions.
- Locked and inaccessible assets.
- Leverage restrictions.

Support multiple profiles, from capital preservation to aggressive growth.

Your own configurable profile would include EUR reporting, Luxembourg residence, long-term growth, approximately 35% drawdown tolerance, no leverage and minimum liquidity across brokers.

### Capital market assumptions

Develop independent, forward-looking estimates for each asset class.

| Asset class | Relevant return drivers |
|---|---|
| Equities | Earnings growth, starting valuations, margins, dividends, dilution, buybacks |
| Government bonds | Yield curves, duration, interest rates, inflation |
| Corporate bonds | Credit spreads, defaults, recoveries, refinancing |
| Cash | Policy rates, broker remuneration, inflation |
| Gold | Real yields, currency conditions, monetary demand, geopolitical risks |
| Commodities | Supply, demand, inventories, production costs |
| Crypto | Adoption, liquidity, regulation, structural risks |
| Real estate | Rental income, financing costs, occupancy, capitalization rates |

Produce estimates over **1, 3, 5 and 10 years**, where defensible.

Each estimate should include:

- Nominal and inflation-adjusted returns.
- Downside, central and upside scenarios.
- Expected volatility.
- Liquidity.
- Confidence and uncertainty.
- Economic rationale.
- Source provenance.
- Currency and hedging assumptions.

Avoid mechanically extrapolating historical returns.

### Supplementary requirements

Include the previously discussed OM3G, alternative exchange identification, currency exposure and restricted-asset regression tests.

---

## 7.2B — Strategic asset allocation

Determine an appropriate long-term distribution of capital.

Implement and compare several methodologies:

- Reference policy portfolios.
- Equal weighting.
- Traditional equity/bond allocations.
- Minimum variance.
- Risk parity.
- Constrained mean-variance optimization.
- Robust optimization.
- Scenario-constrained optimization.
- Black-Litterman, where appropriate.

Account for both **capital allocation and risk contribution**.

For instance, a portfolio with 10% crypto exposure may derive a much greater percentage of its volatility from that allocation.

### Constraints

- Minimum cash.
- Asset-class limits.
- Maximum concentration.
- Currency exposure.
- Geographic diversification.
- Liquidity requirements.
- Locked holdings.
- Transaction costs.
- Drawdown tolerance assessment.
- No leverage unless explicitly authorized.

Support both creating a portfolio from scratch and optimizing an existing portfolio.

The engine must be capable of explaining when objectives are incompatible.

---

## 7.2C — Tactical allocation and dynamic reserves

This is where the existing macroeconomic and geopolitical analysis becomes actionable.

The framework should adjust strategic allocations according to:

- Inflation and disinflation.
- Interest-rate cycles.
- Recession indicators.
- Economic expansion.
- Credit stress.
- Yield curves.
- Market valuations.
- Geopolitical events.
- Commodity disruptions.
- Regional opportunities.
- Sector cycles.
- Volatility and market concentration.

### Dynamic cash management

A particularly important feature for your use case.

Determine how much capital to maintain in:

- Immediately available cash.
- Interest-bearing broker balances.
- Money-market funds.
- Overnight-rate instruments.
- Short-duration bonds.
- Defensive assets.
- Opportunistic investment reserves.

Evaluate the opportunity cost of remaining defensive.

Develop conditional deployment strategies for market corrections while accounting for changing fundamentals and economic conditions.

### Sector and geographical positioning

Determine whether current conditions justify overweighting or underweighting particular sectors or regions.

For example, identify whether a depressed sector is experiencing:

- A temporary cyclical contraction.
- Early stabilization.
- A genuine recovery.
- Structural deterioration.
- Excessive pessimism.
- Unjustified speculative enthusiasm.

Every tactical adjustment must include evidence, confidence, expected duration and reversal conditions.

Prevent excessive turnover and repeated reactions to noisy signals.

---

## 7.2D — Simulations, robustness and reporting

Validate proposed allocations against adverse conditions.

### Simulations

- Monte Carlo simulations.
- Historical block bootstrap.
- Multi-period wealth projections.
- Inflation-adjusted outcomes.
- Sequence-of-returns risk.
- Unexpected withdrawals.
- Income interruptions.
- Liquidity shortfalls.
- Drawdown and recovery distributions.

### Stress scenarios

Include:

- Global recession.
- Severe equity crash.
- Stagflation.
- Interest-rate shocks.
- Credit crises.
- Semiconductor downturn.
- AI investment slowdown.
- Taiwan disruption.
- Energy crisis.
- EUR appreciation and depreciation.
- Simultaneous equity and bond losses.
- Gold declines.
- Cryptocurrency collapse.

### Robustness

Test sensitivity to:

- Incorrect expected returns.
- Alternative covariance estimates.
- Different historical windows.
- Correlation breakdown.
- Changing economic assumptions.
- Missing data.
- AI research variability.

### Expected deliverable

An allocation report resembling the following.

*Illustrative figures only.*

| Asset class | Current | Strategic | Tactical target | Acceptable range |
|---|---:|---:|---:|---:|
| Equities | 70% | 65% | 57% | 52–62% |
| Government bonds | 3% | 8% | 10% | 7–15% |
| Corporate bonds | 6% | 6% | 7% | 4–10% |
| Gold | 7% | 8% | 10% | 7–12% |
| Cash equivalents | 12% | 10% | 14% | 10–18% |
| Crypto | 2% | 3% | 2% | 0–4% |

The report should explain why each allocation is appropriate, its uncertainty, alternatives and expected consequences.

### Expected CLI

```bash
invest portfolio policy
invest portfolio assumptions
invest portfolio strategic-allocation
invest portfolio tactical-allocation
invest portfolio allocation-compare
invest portfolio allocation-stress
invest portfolio allocation-report
```

---


## 7.2E — Advanced red flags, management integrity and investment thesis monitoring

A dedicated, reusable red-flag and thesis-monitoring service, substantially
expanding the Milestone 4 red-flag foundation rather than duplicating it.

### Scope

1. Accounting quality and potential manipulation.
2. Management integrity, competence and governance.
3. Executive compensation and insider transactions.
4. Capital allocation, acquisitions, dilution and SBC.
5. Debt, liquidity, refinancing and solvency.
6. Business deterioration and competitive threats.
7. Customer, supplier and economic concentration.
8. Legal, regulatory and geopolitical risks.
9. Guidance credibility and historical management promises.
10. Investment thesis deterioration and invalidation.

### Method

- Combine deterministic financial tests, historical trends, industry-adjusted
  benchmarks, peer comparisons and evidence-grounded AI investigation.
- Investigate established diagnostic models where applicable (Beneish M-Score,
  Altman Z-Score, Piotroski F-Score, accrual-quality measures) and respect their
  applicability limitations (banks, insurers, REITs and other specialised
  businesses).
- Never equate a statistical warning indicator with proven fraud.

### Findings model

Every finding carries: severity, confidence, evidence, economic materiality,
potential consequences, counterevidence, resolution conditions and dates; and is
categorised as confirmed fact, statistical anomaly, allegation, hypothesis or
missing evidence.

An append-only history records each finding's lifecycle: new, persistent,
worsening, improving, resolved and disputed.

### Management promise ledger and thesis tracking

- A historical management promise-versus-delivery ledger.
- Record the original investment thesis and its falsifiable assumptions, then
  reassess whenever material information arrives.

### Integration and safeguards

- Integrate findings into company research, valuation confidence, scenario
  assumptions, screening, position sizing, purchase eligibility and portfolio
  monitoring.
- Avoid double-counting risks already in financial forecasts, discount rates or
  scenario valuations.
- Critical unresolved findings block automatic purchase recommendations pending
  review.
- Never mechanically sell existing positions because a red flag was detected.

### Expected CLI

```bash
invest red-flags TICKER
invest management TICKER
invest thesis TICKER
invest portfolio red-flags
invest portfolio thesis-changes
```

# Milestone 7.3 — Individual security optimization and rebalancing

**Central question:** Given the desired asset allocation, which particular investments should I hold, increase, reduce or remove?

This connects the company valuation framework to the portfolio allocation engine.

I would organize it into four packages.

## 7.3A — Security-level expected returns

Integrate:

- Independent intrinsic valuations.
- Current market prices.
- Expected earnings and cash-flow growth.
- Dividends and distributions.
- Valuation uncertainty.
- Fundamental quality.
- Management quality.
- Competitive advantages.
- Red flags.
- Economic dependencies.
- Cyclical positioning.
- External analyst comparisons.
- Downside and permanent impairment risk.

Translate valuation estimates into conditional investment returns over multiple horizons.

A stock trading 40% below estimated intrinsic value should not automatically receive a 40% expected annual return.

Preserve company-specific eligibility requirements.

## 7.3B — Portfolio construction and position sizing

Determine optimal individual position sizes considering:

- Expected risk-adjusted returns.
- Valuation confidence.
- Downside scenarios.
- Correlations.
- Common business dependencies.
- Sector concentration.
- Geographic and currency exposure.
- Liquidity.
- Existing positions.
- Direct and indirect ETF exposure.

Recognize hidden concentration.

For example, several apparently different companies could all depend heavily on AI infrastructure expenditure or semiconductor availability.

Calculate each security's **marginal contribution to the entire portfolio**.

## 7.3C — Tax-aware and cost-aware rebalancing

Determine how to move from current holdings to target holdings.

Consider:

- Individual acquisition lots.
- Purchase dates.
- Unrealized gains and losses.
- Applicable tax rules.
- Broker commissions.
- Currency conversion costs.
- Bid-ask spreads.
- Available cash by broker.
- Pending orders.
- Fractional share support.
- Minimum worthwhile transaction size.
- Locked positions.
- Turnover.

Your preference to avoid selling losing positions should be configurable as a soft preference, while allowing economically justified exceptions.

Support rebalancing through new contributions before unnecessary sales.

## 7.3D — Actionable recommendations

Produce an ordered proposal.

| Security | Current | Target | Action | Amount | Priority |
|---|---:|---:|---|---:|---|
| Company A | 8% | 5% | Reduce | €4,500 | High |
| Company B | 3% | 5% | Increase | €3,000 | Medium |
| Company C | 4% | 4% | Hold | €0 | None |
| Cash | 10% | 11% | Retain | €1,500 | High |

*Illustrative figures only.*

Each recommendation should include:

- Investment thesis.
- Counter-thesis.
- Valuation range.
- Expected return.
- Principal risks.
- Suggested amount and quantity.
- Appropriate broker.
- Funding source.
- Transaction costs.
- Tax implications where supported.
- Conditions that would invalidate the recommendation.
- Consequences of doing nothing.

The framework must be able to conclude that **no action is warranted**.

### Expected CLI

```bash
invest portfolio optimize
invest portfolio rebalance
invest portfolio rebalance --contributions-only
invest portfolio rebalance --no-sales
invest portfolio rebalance --tax-aware
invest portfolio actions
invest portfolio what-if
```

Actual broker order execution remains outside this milestone.

---

# Milestone 8 — Global investment screening and opportunity discovery

**Central question:** What investments am I missing that could improve my portfolio?

This extends analysis beyond existing holdings.

## 8A — Global investment universe

Construct a reusable, regularly refreshed instrument universe covering:

- United States.
- Europe.
- Japan.
- South Korea.
- Taiwan.
- China and Hong Kong.
- Canada.
- Australia.
- Emerging markets.
- Other supported markets.

Include equities, funds, bonds and other relevant investment vehicles.

Track broker availability, trading restrictions, liquidity, data completeness and listing identity.

## 8B — Multi-stage intelligent screening

Avoid spending expensive AI calls on thousands of companies unnecessarily.

Use a progressive screening funnel.

| Stage | Example universe size | Analysis |
|---|---:|---|
| Global universe | 30,000 | Basic eligibility |
| Quantitative screening | 3,000 | Financial metrics and valuation |
| Economic screening | 500 | Sector, geography and cycle |
| Preliminary research | 100 | Business quality and risks |
| Deep research | 20 | Full company analysis |
| Portfolio candidates | 5–10 | Portfolio contribution |

These numbers are illustrative and configurable.

### Screening strategies

- Quality compounders.
- Undervalued growth.
- Deep value.
- Contrarian recovery.
- Dividend sustainability.
- Defensive investments.
- Cyclical recovery.
- Structural growth.
- Inflation protection.
- Recession resilience.
- Special situations.
- Geographic diversification.

AI should also identify relevant screening criteria specific to an industry's business model.

## 8C — Portfolio-aware opportunity discovery

This is one of the most important parts of your original concept.

The screener should identify investments that address the portfolio's actual weaknesses.

For example:

- Excessive US exposure → investigate attractive non-US companies.
- Excessive technology concentration → investigate complementary economic exposures.
- Insufficient inflation protection → investigate appropriate assets.
- Excessive sensitivity to oil → investigate potential offsets.
- Attractive sector entering recovery → identify strong companies within it.

A highly attractive company may be rejected because it duplicates an existing portfolio risk.

## 8D — Candidate comparison and funding

Compare potential additions against:

- Existing holdings.
- Increasing existing positions.
- Holding cash.
- Buying a broad index.
- Other candidates.
- Doing nothing.

Every proposed addition must explain:

- Why it merits inclusion.
- What it contributes.
- How much to allocate.
- Where the capital comes from.
- What existing holding, if any, it replaces.
- Whether the improvement survives transaction costs and uncertainty.

### Expected CLI

```bash
invest screen
invest screen --strategy quality
invest screen --strategy contrarian
invest screen --region europe
invest screen --sector healthcare

invest portfolio gaps
invest portfolio opportunities
invest portfolio additions
invest portfolio rebalance --allow-additions
```

---

# Milestone 9 — Backtesting, calibration and performance evaluation

**Central question:** Does the framework actually make better decisions, and under which conditions?

This is essential before placing substantial trust in its recommendations.

## 9A — Point-in-time historical reconstruction

Reconstruct what the system could genuinely have known at a historical date.

Prevent:

- Look-ahead bias.
- Survivorship bias.
- Restatement leakage.
- Future macroeconomic revisions.
- Future analyst forecasts.
- Selection bias.
- Historical universe contamination.
- AI knowledge leakage into historical decisions.

Use historical vintages and explicitly refuse unsupported historical reconstructions.

## 9B — Valuation and forecast calibration

Measure the accuracy of:

- Revenue forecasts.
- Earnings forecasts.
- Margins.
- Free cash flow.
- Management guidance.
- Dependency sensitivities.
- Commodity assumptions.
- Economic regime assessments.
- Valuation scenarios.
- Confidence scores.

Evaluate how frequently actual results fall within predicted ranges.

Assess errors by industry, geography, business type, valuation template and AI methodology.

Distinguish financial forecast accuracy from subsequent market-price performance.

## 9C — Portfolio strategy backtesting

Compare strategies against:

- Buy and hold.
- Broad global indices.
- Conventional equity/bond portfolios.
- Equal weighting.
- Static strategic allocation.
- No tactical adjustments.
- Existing holdings without intervention.

Include realistic:

- Transaction costs.
- Taxes where defensible.
- Currency conversions.
- Execution delays.
- Liquidity limitations.
- Information publication delays.

Measure:

- Annualized returns.
- Real returns.
- Volatility.
- Maximum drawdown.
- Recovery time.
- Sharpe and Sortino ratios.
- Turnover.
- Tax drag.
- Benchmark-relative performance.
- Goal attainment.

## 9D — Paper portfolio and continuous evaluation

Maintain a forward-running simulated portfolio.

Record every recommendation before its outcome becomes known.

Evaluate:

- Recommended purchases.
- Recommended sales.
- Rejected opportunities.
- Decisions to remain in cash.
- Tactical reallocations.
- Missed opportunities.
- False crash warnings.
- Premature exits.
- AI research errors.

Compare the proposed portfolio with your actual portfolio and benchmark alternatives.

Version all models, prompts, assumptions and decision rules.

Changes should be justified through evidence and validated on unseen periods.

### Expected CLI

```bash
invest backtest
invest backtest --strategy adaptive
invest backtest --compare-benchmarks

invest evaluate valuations
invest evaluate forecasts
invest evaluate decisions
invest evaluate calibration

invest paper-portfolio create
invest paper-portfolio update
invest paper-portfolio report
```

---

# Beyond Milestone 9 — Recommended extensions

These are additional recommendations. The original agreed roadmap ends with validation and expansion.

| Milestone | Objective |
|---|---|
| **10** | Continuous monitoring, alerts and scheduled research |
| **11** | Interactive dashboard and investment decision interface |
| **12** | Controlled broker order preparation and execution |
| **13** | Commercialization, licensing and multi-user support |

## Milestone 10 — Continuous intelligence

Automatically monitor:

- Earnings releases.
- Guidance changes.
- Material news.
- Valuation opportunities.
- Macroeconomic regime changes.
- Commodity shocks.
- Portfolio drift.
- Investment thesis deterioration.
- Newly attractive candidates.

Use selective cache invalidation to refresh affected analyses only.

Generate daily, weekly and exceptional-event reports.

## Milestone 11 — Dashboard

Build an interface for exploring:

- Portfolio composition.
- Risk concentration.
- Economic dependency graphs.
- Company valuations.
- Macro conditions.
- Sector opportunities.
- Historical decisions.
- What-if simulations.
- Recommended actions.

## Milestone 12 — Controlled execution

Introduce optional broker order preparation with explicit authorization, order validation, duplicate prevention, spending limits and post-execution reconciliation.

Keep autonomous execution disabled by default.

## Milestone 13 — Commercialization

Prepare for potential commercialization through:

- Data redistribution rights.
- Provider licensing.
- Regulatory assessment.
- Multi-user data isolation.
- Authentication.
- Security.
- Billing.
- Operational cost management.
- Model governance.
- Audit trails.

---

# The final system

Ultimately, the framework should work through this complete decision process:

```mermaid
flowchart TD
    A["Global economic conditions"] --> B["Geopolitics and resource markets"]
    B --> C["Regional and sector cycles"]
    C --> D["Company intelligence"]
    D --> E["Recursive economic dependencies"]
    E --> F["Independent valuations"]
    F --> G["Security expected returns"]
    A --> H["Strategic and tactical allocation"]
    C --> H
    I["Investor profile and constraints"] --> H
    J["Existing broker portfolios"] --> K["Portfolio risk and exposure"]
    H --> L["Portfolio optimization"]
    K --> L
    G --> L
    M["Global opportunity screening"] --> L
    L --> N["Rebalancing and proposed additions"]
    N --> O["Validation and performance tracking"]
    O --> P["Evidence-based model improvements"]
    P --> D
    P --> H
```

The ultimate objective is that a single command such as:

```bash
invest portfolio rebalance \
    --refresh \
    --allow-additions \
    --depth deep \
    --budget 5
```

produces a comprehensive, independently researched, economically grounded, uncertainty-aware and actionable portfolio proposal.

**My recommendation for your next coding session:** have the agent persist this entire roadmap in `docs/14_remaining_development_roadmap.md` before implementing 7.2A. That will prevent future context resets from losing the project's intended direction.