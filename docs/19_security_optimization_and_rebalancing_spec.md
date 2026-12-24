# Milestone 7.3 — Individual security optimization, portfolio construction and actionable rebalancing

Status: specification persisted from `docs/02_development_plan/milestone_7.3.md`; implementation
recorded as work packages 7.3A–7.3D complete. This document is the authoritative specification
for Milestone 7.3 and the continuation record. Milestones 7.2A–F are accepted as the
development foundation (combined implementation at commit `d23dd87`).

This milestone is strictly analytical and read-only. There is no broker order placement,
cancellation or modification, no new subscription, and Milestone 8 is out of scope.

## Objective

Transform the existing top-down economic research, company intelligence (M4), independent
valuations (M6), recursive economic dependencies (M5), portfolio accounting (7.0), risk and
stress analysis (7.1) and strategic/tactical allocation (7.2) into one coherent,
evidence-grounded portfolio decision engine.

Given an existing portfolio, determine which securities deserve to be increased, maintained,
reduced or removed, in what amounts, under which conditions and for what economic reasons.

## Global invariants

- **Reuse, never duplicate.** The valuation engine, the M4 research pipeline, the M5 dependency
  graph, the M3 conditions and the M7.2 allocation/covariance engines are consumed as-is. 7.3 adds
  no second valuation engine and no parallel research pipeline.
- **Issuer research is shared, listing prices are not.** One research record per underlying
  issuer is reused across listings, brokers and share classes; listing-specific prices, currency,
  share class and ADR ratio are preserved.
- **Deterministic numbers, advisory AI.** Position sizing, optimization, transaction quantities,
  tax lots and funding are deterministic. AI may interpret qualitative evidence but can never
  compute/alter quantities, authorize actions or override a hard constraint.
- **Missing evidence is never health.** Unassessed, partial or manual-review status limits
  *purchase* eligibility; it never mechanically triggers liquidation, and an unresolved holding is
  never silently dropped from portfolio risk.
- **A model does not clear its own critical finding to make an investment eligible.** Dated
  analyst-review decisions are explicit, evidence-linked, rationale-documented, expiring and
  versioned; they are never auto-generated to bypass a block.
- **No invented scenarios or probabilities.** Scenario returns are unweighted unless a calibrated
  probability basis exists; the report states what is assumption, estimate, qualitative or
  verified.
- **No private data leaves the machine.** No portfolio quantities, balances, account identifiers
  or tax lots are transmitted to AI providers; private reports are written under the gitignored
  cache directory.
- **Explicit refusals over fabricated outputs.** When inputs are insufficient the engine returns a
  labelled `insufficient_evidence` / `infeasible` / conditional result with reasons, rather than a
  plausible-looking trade.

---

## 7.3A — Security-level expected returns and eligibility

### 1. Unified security assessment

`portfolio.security_assessment` builds a reusable assessment model per issuer and per listing,
integrating: current verified listing price; independent intrinsic valuation and its
uncertainty; reverse-DCF / market-implied expectations; historical and forecast performance;
expected growth; free cash flow; dividends and distributions; net buybacks and dilution;
management competence/integrity; capital-allocation quality; competitive advantages and
deterioration; guidance credibility; industry/sector cycles; macro, geopolitical and recursive
economic exposure; red flags and thesis validity; independent analyst comparisons; and liquidity
and transaction costs.

Each component is reported with a coverage state (`available`, `partial`, `unavailable`,
`not_applicable`) so gaps are visible and never silently treated as neutral or healthy. Because
the current research pipeline provides no dividends/buybacks/distributions field, those
components are reported as `unavailable` with an explicit gap note rather than assumed zero cash
return.

### 2. Forward-looking investment returns

`portfolio.expected_returns` translates valuations into conditional investment-return scenarios
over 1, 3, 5 and 10 years, separating current intrinsic value, expected future intrinsic value,
current market price, valuation convergence, cash distributions, reinvestment, multiple changes,
currency effects and permanent impairment.

- A discount to intrinsic value does **not** imply an equal expected annual return; convergence is
  an explicit, configurable assumption, not a default of 100%.
- Several convergence assumptions are compared (full, partial, persistent undervaluation, further
  multiple contraction).
- Growth, reinvestment, dividends, buybacks, dilution and terminal valuation effects are not
  double-counted: the fundamental component is derived from the DCF free cash flow per share
  against the current price (already net of reinvestment), and convergence is applied to the
  valuation gap only.
- The report distinguishes how much of the expected return comes from fundamentals versus
  multiple expansion/convergence, and provides an explicit fallback (`market_baseline` with wide
  uncertainty) or an explicit refusal where no credible valuation exists — never a fabricated
  point forecast.
- Missing valuation caps confidence and widens the range; it is never replaced by a zero return
  presented as fact.

### 3. Eligibility and red-flag calibration

`portfolio.eligibility` and `portfolio.calibration` consume the 7.2E red-flag portfolio output.

- A private breakdown of findings by rule, severity, industry, confidence and affected NAV
  exposes rules that fire unusually often and lets the analyst distinguish real economic risk,
  industry characteristics, missing evidence, historical events and false positives. Thresholds
  are never lowered merely to increase eligibility.
- Explicit, action-specific permissions are computed for: portfolio risk analysis; existing-position
  assessment; maintaining an existing position; increasing an existing position; opening a new
  position; reducing exposure for risk management; valuation-driven optimization; mandatory manual
  review; and restricted/inaccessible holdings.
- Dated analyst-review decisions (`portfolio.review_decisions`) may upgrade a specific action for a
  specific issuer; they are explicit, evidence-linked, rationale-documented, expiring and reject an
  AI-originated self-clearance.

### 4. Automatic research completion

`portfolio.research_plan` determines, per material holding, what information is missing and
prioritises additional research by position weight, risk contribution, potential allocation
change, uncertainty, red-flag severity, value of additional information and availability of cached
research. Existing compatible cached analyses are reused/refreshed. Partial portfolio analysis is
supported: decisions that cannot be made are reported with reasons, and unresolved holdings remain
in portfolio risk.

---

## 7.3B — Portfolio construction and position sizing

### 5. Connecting strategic and security-level allocation

The strategic and tactical ranges from 7.2 are consumed as conditional policy inputs with explicit
uncertainty and decision-use eligibility. Supported modes: optimizing an existing portfolio,
constructing from a supplied candidate universe, investing contributions, reducing risk, raising
cash, increasing diversification, maintaining the strategic allocation, and bounded tactical
deviations. The current portfolio is always a comparison candidate. The previously generated
19.3% equity allocation is **not** imposed; if the strategic allocation is insufficiently reliable
the engine supports security-level analysis within the current asset-class structure.

`portfolio.construction` builds the investable base and constraints; `portfolio.optimizer`
produces transparent, deterministic, constrained security-level targets.

### 6. Position sizing and optimization

Multiple defensible methodologies are compared: current unchanged holdings; equal-risk /
risk-budget; robust constrained mean-variance (shrunk expected returns, shrunk covariance);
scenario-based downside optimization; uncertainty-adjusted expected returns; and
turnover-penalised optimization. Estimation-error safeguards shrink unreliable expected returns and
covariance, and expected returns are capped; unreliable inputs cannot produce extreme allocations.

Each method reports convergence, constraint violations, optimality diagnostics and sensitivity.
Continuous targets are distinguished from realistically implementable discrete positions
(post-rounding risk and constraint re-validation live in 7.3C).

### 7. Hidden economic concentration

`portfolio.concentration` integrates the existing recursive dependency graph and fund look-through
to compute direct, indirect, gross and net overlapping exposures across direct holdings, funds and
shared businesses — AI infrastructure capex, semiconductor manufacturing, Taiwan/China, energy,
consumer discretionary demand, credit conditions, interest rates, commercial real estate,
regulation, foreign currencies and dynamically discovered factors. Qualitative dependencies,
assumption ranges and verified quantitative sensitivities are kept distinct; correlated companies
are not counted as independent diversification. Each position's marginal impact on portfolio
return, volatility, severe-scenario loss, economic concentration, liquidity and diversification is
computed deterministically.

### 8. Constraints

`portfolio.constraints` supports configurable hard and soft constraints: no leverage; no short
selling; minimum cash per broker; minimum consolidated liquidity; asset-class ranges; individual,
sector and regional limits; economic-dependency limits; currency limits; maximum turnover; minimum
transaction size; restricted/non-tradable holdings; investment eligibility; available capital; and
funding/settlement constraints. Manual external assets are preserved. Restricted assets are never
funding sources. Mandatory constraints are never silently relaxed: an infeasible mandate returns an
infeasible result with the binding constraints and explanations.

---

## 7.3C — Broker, tax-lot and cost-aware rebalancing

### 9. Multi-broker implementation

`portfolio.multiaccount` targets holdings at consolidated, broker, listing and (where supported)
lot level using the existing IBKR and eToro integrations. It accounts for settled vs unsettled
cash, reserved cash, pending orders, fractional-share support, instrument availability, broker
restrictions, currency conversion, duplicate holdings, CFD vs underlying ownership, trading venue
and liquidity. Cash at one broker never silently finances purchases at another; transfers are
modelled separately with delays and costs. Pending orders are modelled as executed, partially
executed or unfilled without proposing duplicate exposure.

### 10. Transaction costs and tax lots

`portfolio.costs` and `portfolio.tax` implement configurable transaction-cost models (commissions,
bid-ask spreads, FX conversion, slippage, transaction taxes, market impact) and investor
preferences (avoid realized losses/gains, prefer new contributions, minimise turnover, wait for
holding-period thresholds, retain minimum cash). Jurisdiction-aware tax modelling starts with
Luxembourg, versioned by effective date, distinguishing supported calculations from
unknown/conditional/insufficient cases. A universal six-month exemption or universal
loss-deductibility rule is never assumed. Only broker-supported lot selection (FIFO/AVCO) is
recommended. Gross and net expected benefits are compared.

### 11. Funding and implementability

`portfolio.rebalance` gives every proposed purchase an identified funding source (existing cash,
new contributions, sale proceeds, expected settlement proceeds, currency conversion, explicit
external transfer). Accounting conservation is asserted before and after costs; sale proceeds are
never used twice. Quantities, rounding, minimum increments and residual cash are validated, and
portfolio risk and constraints are recalculated on the implementable quantities.

---

## 7.3D — Actionable portfolio decision report

### 12. Decision engine

`portfolio.decisions` classifies each security as increase, maintain, reduce, exit, monitor,
investigate, restricted or insufficient evidence. It separates the desirability of owning a
company from the desirability of buying at today's price, and a high-quality/overpriced business or
an undervalued/deteriorating business from a simple valuation gap. Each recommendation carries the
current price and timestamp, current weight, proposed weight and range, capital change, quantity,
broker, funding source, relevant tax lots, estimated costs, expected improvement, economic
rationale, counter-thesis, principal risks, confidence, invalidation conditions and conditions that
would justify waiting. Immediate actions are distinguished from conditional opportunities; no
arbitrary price targets or timing are produced.

### 13. No-action and counterfactual comparisons

`portfolio.counterfactuals` compares do nothing, apply rebalancing, invest available cash only,
wait and maintain reserves, implement only high-confidence changes, and a lower-turnover
alternative; quantifying expected real and nominal wealth, downside distributions, stress losses,
concentration, liquidity, tax/transaction costs, expected opportunity cost and sensitivity. A
no-action recommendation is a valid successful outcome. Trades whose anticipated benefit is
immaterial relative to uncertainty and cost are rejected.

### 14. AI research and adversarial review

`portfolio.ai_review` supports controlled, budgeted OpenAI research on material unresolved
questions, valuation-vs-expectation contradictions, management credibility changes, thesis
invalidation, structural vs cyclical deterioration, mistaken-sale/purchase arguments and missing
evidence — and requires an adversarial review of material recommendations. Numerical sizing stays
deterministic; AI cannot authorize actions or override constraints. Private portfolio data is
never transmitted.

### 15. CLI and reports

`invest portfolio opportunities-existing|security-assessment|optimize|rebalance|actions|decision-report`
with `--contributions-only`, `--no-sales`, `--high-confidence-only`, `--what-if`, plus research
depth, budget limits, cached-only execution, as-of dates, broker selection, additional
contributions, required withdrawals, risk-profile overrides, and JSON/Markdown/Excel private
reports. The report has an executive summary, drill-down analysis, a prioritised action table and
a separate list of decisions blocked by insufficient evidence, and explicitly discloses stale
broker sessions, stale prices, missing transaction history and incomplete tax-lot data.

---

## Validation and delivery

Deterministic numerical tests and independently reconstructed reference cases cover optimization,
infeasible mandates, position sizing, transaction costs, tax-lot selection, multi-currency funding,
multiple brokers, pending orders, locked assets, missing valuations, manual-review findings, high
uncertainty, no-action outcomes, cash conservation and post-rounding compliance, including adverse
cases where an apparently attractive stock worsens portfolio quality and cases proving missing data
cannot cause automatic liquidation or fabricated opportunities.

Real-portfolio acceptance runs a complete private security assessment and supervised rebalancing
simulation against the latest authoritative synchronized portfolio, comparing current, optimized,
lower-turnover, no-sales and current-structure-with-security-improvements alternatives, reporting
coverage separately for company diagnostics, independent valuation, expected returns, management
assessment, economic dependencies, investment eligibility, tax-lot information and implementable
decisions. Where inputs are insufficient, conditional proposals are produced instead of pretending
decisions are executable.

Implementation is organised into the four independently reviewable packages 7.3A–7.3D, each
committed coherently, with `PROGRESS.md` maintained for continuation. The architecture is preserved
and working components reused; oversized orchestration modules and duplicated calculations are
avoided. The full test suite, Ruff and unfiltered Pylint are run; commits are reviewed for private
financial information and never contain actual balances, quantities, tax lots or private reports.
Additional live AI development expenditure is capped at €4 within the monthly budget; there are no
new subscriptions, broker mutations or trade execution.
