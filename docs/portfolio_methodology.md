# Portfolio methodology

The portfolio layer is read-only and accounting-grounded. It separates identity, accounting,
coverage, risk, expected return, allocation eligibility and execution feasibility.

## Identity and accounting

- Issuer identity (research/economic entity), instrument identity (share class, ADR/fund unit),
  listing identity (venue, symbol, broker instrument id), share class/ADS ratio, reporting/trading/
  base currencies and economic exposure are distinct and never collapsed.
- Research is reused by issuer; prices, tradability, restrictions, FX and tax lots remain
  instrument/listing-specific. Cross-listings and fund look-through exposures are shown as separate
  listings with duplicate-exposure warnings rather than silently merged prices. Fund look-through
  does not double-count NAV.
- Market FX is applied to raw lots before accounting. Missing FX or cash currency is disclosed
  rather than silently reducing NAV or assuming 1.0. Multi-currency costs/FX attribution are
  explicit.
- Lots, cash, pending orders, dividends, fees, financing, contributions/withdrawals and corporate
  actions (splits, ticker changes, ADS/FX adjustments) are recorded with provenance. FIFO/AVCO lot
  matching is supported where appropriate; snapshot dates are never treated as proven acquisition
  dates.
- Cash is reserved per account and reconciled per broker; no cross-broker funding and no leverage.
  Withdrawals are not silently clipped; underfunding is reported. Restricted/locked/non-tradable
  assets are preserved in accounting NAV but excluded from investable NAV and never sold/deployed.
- NAV decomposition reconciles to 1.0 across investable base, cash/liquid assets, restricted/
  locked assets, funds/alternatives and excluded items. Unsupported/unknown tax is conditional or
  unknown, never zero.

## Coverage and readiness

- Separate denominators: total accounting NAV, investable NAV, research-eligible NAV,
  operating-company equity NAV, security-optimization universe and applicable asset-class NAV.
  Non-research assets (cash, gold, funds, crypto) are not counted as missing company research.
- Statement availability, research availability, publishable valuation, allocation eligibility and
  purchase eligibility are distinct; the funnel never treats a generic baseline as company-specific
  research.
- Per-holding funnel: accounting identification → economic classification → issuer identity →
  price/history → statements → research → guidance/management/red flags → peers/dependencies →
  publishable valuation → expected return → allocation/purchase eligibility → limitations.
- Missing coverage is grouped by primary root cause with NAV impact: identity conflict or ambiguous
  classification, statement-acquisition-only, missing valuation inputs, publication evidence required,
  missing company research, missing filing/observation, insufficient management evidence, unsupported
  specialized methodology, unavailable provider, budget, stale data, validation failure, material red
  flags, unresolved claims or allocation-eligibility blockers. Structured outcome evidence takes
  precedence over generic prose keyword matches.
- Research depth has a versioned target policy (`research_importance_policy_v2`): known eligible
  exposure sets the base tier (>=10% deep, >=1% standard, <1% quick; unknown exposure starts at
  standard pending verification), and high/critical severity, high risk contribution,
  decision-critical gaps, verified/thesis-changing material news or extreme relative volume can
  raise it under the explicit promotion rules. The achieved tier comes only from validated artifact
  stages (quick baseline, broader evidence, recorded deep dependency review). Requested depth labels
  never prove achieved depth. Coverage is reported independently as uncovered,
  baseline-complete-upgrade-pending, target-met or blocked, with an explicit separate coverage action;
  the underlying research outcome retains its own next-action field.
- Auto research signals include per-listing relative volume (latest completed volume / median of up
  to 20 prior sessions; one verified representative listing, never summed venues) and dated material
  news events. Verified material events raise the target one tier, credible unresolved events set a
  standard floor, recorded thesis-changing events authorise deep research, and volume alone never
  authorises deep research. Missing/stale/split-disordered volume and unscanned news remain explicit
  missing reasons, not healthy or safe states.
- Planning reserves a minimal quick baseline for every uncovered issuer before upgrades, persists
  queue age/first-deferral sequence for fairness, prunes queue entries for issuers no longer in the
  portfolio, and never reports planned NAV as achieved coverage. Held non-company positions are
  reported separately with their exclusion reason rather than silently dropped or turned into jobs.
  Preview/estimate-only runs never write state. Resume completion entries are lookup hints validated
  against actual artifacts and coverage target, not proof of completion.
- Deep research uses the existing discovery engine for a bounded, configurable upstream branch
  expansion (default at most two upstream edges, node/model/cost caps, run-delta cost budget), folds
  discovered relationships back through the deterministic estimator, rejects cycles/duplicates,
  records stop reasons/unresolved branches, and preserves fallback lags alongside cumulative
  upstream-lag disclosure. Upstream propagation hops remain part of dependency/scenario propagation
  but are not counted as independent holding factor exposures; depth upgrades request the target
  analysis again through the shared evidence/AI caches rather than maintaining parallel stage trees.
- Research has one explicit outcome: excluded, missing, failed, statements-only, incomplete,
  refused, diagnostic, published or allocation-eligible. Blockers retain structured codes and required
  evidence; structured outcomes take precedence over prose keyword classification.
- Broker listing symbol/exchange and the verified canonical research ticker/CIK stay separate.
  Verified identifier conflicts block cache reuse and paid acquisition until confirmed; cache
  reuse requires a compatible identity, and the most complete valid as-of result is preferred.
- `--refresh-missing` completes missing required outcomes at the requested depth (statements-only,
  incomplete or a depth upgrade), not merely missing files or stale dates. Refused/diagnostic and
  published-but-not-allocatable cases go to targeted-evidence triage instead of automatic paid reruns.
- Research budget admission uses estimates as reservations. Settled AI spend is reported separately
  when measurable; a failed pre-AI identity lookup consumes no AI budget. Unaffordable items are
  skipped without starving cheaper later work, authentication failures stop remaining paid attempts,
  and unchanged failed attempts are not repeated until identity/evidence or the cutoff changes.
  Per-company research may run concurrently under an explicit `--parallelize` bound; rate-limited
  attempts lower that concurrency, apply bounded backoff (honouring provider Retry-After when
  available) and retry the affected company without duplicating settled budget. The requested bound
  is a ceiling, not an instantaneous launch count: live submissions start with one admitted issuer
  and earn each additional concurrent slot only after a terminal attempt completes under safe
  headroom and a later periodic Linux memory sample still shows safe headroom — completion credit
  resets after every slot increase, so banked rapid completions earn at most one slot; the reduced
  tier earns only up to its half-cap while pressure stays serial (MemAvailable and
  finite cgroup v1/v2 headroom with inactive-file reclaim credit, discovered at the cgroup root,
  a hybrid `unified`/`memory` mount, or a mountinfo mount; swap is never counted as RAM).
  Fractions use the binding source's capacity (host total or binding cgroup limit), and byte
  thresholds scale to that capacity (critical at min(1 GiB, 10% of reference) admits 0; pressure
  at min(2 GiB, 20%) admits 1; reduced headroom below 35% admits about half). Falling headroom
  resets the ramp to the startup cap, warns on stderr, and stops new launches; critically low
  headroom — before any launch or once nothing is running — defers remaining live work as
  `deferred_memory` while preserving completed/cached work and resume state. Already-running
  work receives no memory protection and may exhaust RAM or be killed; admission only gates new
  launches. Requested vs effective workers, admitted/total counts, and the low-memory reason are
  reported under `parallelization`, with sparse admitted/actual-worker progress when progress
  reporting is observable.
- Statements-only acquisition may persist normalized primary-report evidence with exact missing
  observations, but it remains partial and never counts as a valuation. Cached specialized-input
  recovery and deterministic revaluation run only from already-acquired evidence and are revalidated
  through the same publication gates.

## Historical performance and risk

- Historical performance reports TWR/XIRR, volatility, downside/drawdown, VaR/CVaR, beta, Sharpe,
  Sortino and Calmar, with local/FX attribution and coverage/liquidity caveats. Reconstructed
  holdings history is labeled reconstructed, not actual investor performance; hypothetical
  counterfactuals are separated from realized results.
- Security covariance uses the shared pairwise engine: monthly returns, pairwise-complete-case
  observations over the common window (120 observations target), corporate-action integrity
  filtering, currency/FX-aware returns, constant-correlation shrinkage and PSD validation.
  Insufficient-history names receive an explicit conservative proxy; annualization is applied at
  the security-covariance boundary (`×12`).
- Portfolio volatility reconciles as `wᵀΣw`; component and marginal risk contributions reconcile to
  total volatility. Optimizer covariance uses the same annualized basis. Stress correlation floors
  are explicit and supported scenarios/historical/hypothetical/custom shocks are reported with
  attribution and precedence.
- VaR/CVaR tail reliability is reported; thin samples are flagged. Factor look-through and
  overlapping economic exposures are used alongside instrument weights. Liquidity and survivability
  metrics use recorded inputs and disclose missing data.
- Risk metrics are descriptive statistics on recorded data; they do not predict returns.

## Expected returns and convergence

- Company-specific expected returns use the exact DCF roll-forward: enterprise value grows by the
  forecast free cash flow, equity is EV minus the capital claims bridge, and the price-to-value
  ratio converges symmetrically by a stated fraction toward intrinsic value. Zero-growth/no-claim
  cases reproduce intrinsic value; leverage, buybacks and dilution are handled consistently.
- Bounds keep the same convergence fraction and cap across bear/central/bull, varying only the
  present-value uncertainty multiplier (`1 ± band`). Ordered bounds are enforced for non-negative
  convergence; inconsistent bounds return explicit refusal with raw values preserved. Contraction
  cases with negative convergence can be non-ordered and are labelled as separate economic shocks;
  negative terminal price paths are refused.
- Non-DCF/relative-only templates refuse an industrial FCFF expected return rather than forcing a
  proxy. Refused/missing company returns are not fabricated; a generic market baseline may be shown
  with provenance but is marked unavailable/non-company-specific and excluded from valuation-driven
  eligibility.
- Share-count evolution models buybacks/dilution once; buyback yield is not added separately.
  Shareholder distributions use distribution evidence states (verified payer forecast, verified
  non-payer, unknown, etc.). Forecast distributions are conditional hold-current nominal ordinary
  DPS; special dividends are not extrapolated. Simple-additivity distribution contribution is an
  explicitly labelled approximation when the full cash/share-count bridge is unavailable.
- Return bases stay comparable: verified total return, conditional total return, price-only return,
  strategic asset-class baseline, generic market baseline and missing. Mixing material weights of
  incompatible bases withholds active recommendations.

## Optimization, rebalancing and safeguards

- Optimizer inputs distinguish solver convergence, constraint feasibility and economic
  eligibility. Permissions/restrictions are enforced as admissible weight bounds inside the solve
  (blocked cannot add; locked/restricted fixed). Constraints carry explicit status
  (`enforced`, `partially_enforced`, `unsupported`, `not_applicable`); unsupported mandatory
  constraints block authoritative recommendations. Infeasible mandates are explicit.
- Current holdings are always a valid do-nothing alternative. Reported transactions correspond to
  the selected counterfactual alternative; do-nothing yields no trades. Turnover uses true NAV
  weights and optimizable assets only.
- Transaction costs and conditional/unknown tax lots are explicit. Unknown tax feeds the
  material-unknown-tax gate; snapshot acquisition dates are unknown. Red-flag purchase gates
  (critical/serious/blocked) block valuation-driven optimization and purchases.
- Active recommendations are withheld when company-specific research coverage is below the
  configured minimum (50% of weighted expected return) or return bases are incompatible, and the
  report does not claim the current portfolio is proven optimal.
- Allocation states remain separate from publication: a publishable point estimate may still be
  allocation-ineligible due to manual review, model uncertainty, data-quality, peer-sample or
  adversarial-validation safeguards. The system never places orders or changes broker state.
