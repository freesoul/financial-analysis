# Milestone 7.2E — Advanced red flags, management integrity and investment thesis monitoring

Status: in progress. This document is the authoritative specification for 7.2E and the
continuation record. Implementation lives in `src/invest/redflags/`. It substantially
expands the Milestone 4 red-flag foundation (`invest.company.analysis._red_flags`) rather
than duplicating it. Milestone 7.3 is out of scope.

This is a read-only, evidence-grounded research service. It never trades, never places
orders and never changes broker state. Findings are advisory and deterministic-first; AI is
constrained to qualitative evidence interpretation with verified citations.

## Objective

A comprehensive, reusable service for detecting financial deterioration, accounting
anomalies, management problems, governance risks, business deterioration and investment
thesis invalidation — to help distinguish genuinely attractive investments from potential
value traps.

## Global invariants

- **Severity, confidence and economic materiality are independent axes.** A confirmed,
  low-confidence, immaterial finding is not the same as a suspected, high-confidence,
  material one.
- **Missing evidence never yields a "clear" result.** Absent inputs produce `unknown`
  (with an explicit missing-evidence note), never `clear`.
- **Statistical anomalies are never proof of fraud.** A model breach is an anomaly
  (`statistical_anomaly`), not a finding of misconduct. Allegations stay labelled
  `allegation`; unverified claims are never raised to `confirmed_fact`.
- **Append-only history and point-in-time replay.** Findings carry observation and
  availability dates; the store never overwrites dated findings. Evaluation accepts an
  `as_of` cutoff and must not use information published after it (look-ahead control).
- **Deterministic numbers.** All numerical indicators are computed deterministically from
  supplied facts; AI never computes or alters numbers.
- **No double-counting of one economic risk** across cash-flow adjustments, discount-rate
  changes and independent confidence penalties. Related findings are aggregated by
  underlying economic cause.
- **A red flag never mechanically sells a position.** Critical unresolved findings block
  automatic *purchase* eligibility pending review.

## 7.2E-A — Red-flag framework

A modular `redflags` package (separate from the oversized `company.analysis` module).

- `models.py`: dataclasses for `Finding`, `Evidence`, `RuleDefinition`, `RuleResult`,
  `FindingLifecycle`. Enumerations for `Status` (clear, informational, warning, serious,
  critical, unknown, not_applicable), `Lifecycle` (new, persistent, worsening, improving,
  disputed, resolved, superseded), `ClaimCategory` (confirmed_fact, statistical_anomaly,
  allegation, hypothesis, estimate, missing_evidence, unknown), `Severity`, `Confidence`,
  `Materiality`.
- `registry.py`: versioned rule definitions with applicability conditions, thresholds,
  required inputs, historical windows, industry adjustments and evidence requirements.
- `engine.py`: evaluates rules against a `CompanyContext`, produces findings;
  sets `unknown` (never `clear`) when required inputs are missing; applies lifecycle by
  diffing against the previous append-only snapshot.
- `store.py`: append-only JSON store keyed by (issuer, rule, observation date); point-in-
  time retrieval; lifecycle transitions recorded, never rewritten.

## 7.2E-B — Accounting and financial quality

Rules (historical + peer-adjusted where data allows):

- Earnings quality: NI vs OCF; FCF conversion; accruals; revenue recognition; non-recurring
  gains; reliance on adjusted earnings; recurring "exceptional" expenses; aggressive
  capitalisation.
- Working capital: receivables growth vs revenue; inventory build; DSO, DIO, DPO; cash
  conversion cycle; supplier financing / factoring.
- Balance sheet: leverage; net debt; interest coverage; debt-maturity concentration;
  refinancing exposure; covenant pressure; liquidity / going concern; off-balance-sheet;
  leases; pensions; contingencies; goodwill & intangible concentration.
- Profitability: gross/operating margin trends; ROIC and incremental ROIC; returns below
  cost of capital; dividend sustainability; operating leverage.
- Accounting integrity: restatements; auditor changes/resignations; qualified opinions;
  material weaknesses; ICFR deficiencies; delayed filings; policy changes; related-party
  transactions.

Diagnostic models (formulas verified against original sources, with applicability limits
and refusal conditions):

- **Beneish M-Score** (8 variables; manufacturing/general firms; not banks/insurers/REITs).
- **Altman Z-Score** (original public-manufacturing 5-ratio; private-firm Z'; non-mfr Z'';
  emerging-market Z'' variants; not for financials).
- **Piotroski F-Score** (9 binary signals; requires prior-year comparatives).
- **Accrual quality** (Sloan accruals; scaled balance-sheet accruals).

Each model returns `applicable`/`refused(reason)` and never asserts fraud.

## 7.2E-C — Management and governance

Evidence sources: annual/interim filings, proxy/remuneration reports, SEC DEF 14A, Form 4,
8-K/6-K, AGM documents, governance reports, earnings releases, official enforcement
announcements, international equivalents, reliable independent reporting.

Analyses: CEO/CFO tenure; executive turnover; unexpected resignations; board independence;
founder control; dual-class; compensation incentives vs shareholder outcomes; insider
ownership; insider purchases/sales; scheduled vs discretionary; pledging; related-party;
conflicts; governance controversies; litigation/investigations.

Management **competence** is assessed separately from **integrity**. Poor performance alone
never implies dishonesty; routine departures/sales are not inherently suspicious;
context/corroboration/materiality required.

## 7.2E-D — Capital allocation quality

Acquisitions, divestitures, internal investment, R&D, capacity, debt issuance/repayment,
equity issuance, buybacks, SBC, dividends, cash accumulation.

Metrics: historical & incremental ROIC; acquisition spend & later impairments; acquisition
goodwill; organic vs acquired growth; net share-count evolution; buyback spend vs actual
dilution reduction; dividend sustainability; reinvestment efficiency; deployment vs stated
commitments.

Detections: repeated value-destructive acquisitions; empire building; debt-funded buybacks;
buybacks merely offsetting SBC dilution; persistent low-return programs; excessive dilution;
allocation inconsistent with stated strategy.

Decisions judged **using information available at the time** (no hindsight).

## 7.2E-E — Guidance and management promise ledger

Extends the guidance subsystem into a historical commitment ledger: original statement,
publication date, representative, metric & basis, forecast period, original range, revisions,
actual result, external circumstances, explanation.

Covers revenue, margins, earnings, FCF, capex, capacity, launches, cost savings, debt
reduction, synergies, market share.

Metrics: hit rates, directional accuracy, systematic optimism/conservatism, revision
frequency, miss magnitude, repeated deadline slips, definition changes, abandoned
commitments, statements-vs-actions consistency. Repeated revisions of one commitment are not
counted as independent forecasts. Comparable periods/currencies/definitions required.
Distinguish execution failure from genuine external shocks.

## 7.2E-F — Business and competitive deterioration

Integrate M4 company intelligence, M5 dependencies, M3 conditions. Investigate market-share
loss, moat erosion, pricing power, churn, supplier/customer concentration, unit economics,
cannibalisation, obsolescence, regulation, structural decline, geopolitics, patents, capacity
overinvestment, commodity dependence, substitution, new entrants. AI discovers
company-specific risks. Distinguish cyclical vs structural. Industry-specific templates:
software/subscriptions, semiconductors, banks, insurance, REITs, industrials, luxury, retail,
energy/commodities, airlines, pharma/biotech, utilities. Unsupported industries get
evidence-backed diagnostic proposals and coverage-gap notes.

## 7.2E-G — Investment thesis monitoring

Persistent per-issuer thesis: rationale, counter-thesis, valuation assumptions, expected
developments, dependencies, competitive advantages, management expectations, financial
thresholds, falsifiable assumptions, monitoring indicators, invalidation conditions. User
and AI theses kept distinct by origin. On update, classify evolution: strengthened, intact,
under_pressure, partially_invalidated, invalidated, insufficient_evidence. Historical theses
never rewritten. Distinguish price-down/fundamentals-intact vs price-down/thesis-deteriorated
vs price-up-overheated vs improved-fundamentals vs discount-rate-driven. Produce an
explanation of what materially changed.

## 7.2E-H — Source-grounded AI investigation

Roles: forensic accounting, management & governance, industry-specific deterioration,
capital allocation, contradictory-evidence discovery, promise extraction, adversarial thesis
review. AI identifies questions, acquires permitted evidence via bounded tools, extracts
verifiable claims, flags uncertainty. Every material qualitative finding cites evidence with
context. Counterevidence required for serious findings. Claim taxonomy enforced. Prompt-
injection defence on acquired documents. Deterministic numbers preserved. Reuses existing
caching, provider budgets, evidence validation, freshness and replay. Total additional live
AI spend ≤ €4 within the existing monthly budget.

## 7.2E-I — Valuation and portfolio integration

Integrate into generic `invest analyze`, company intelligence, valuation reliability,
dependency research, portfolio enrichment/risk reporting, future screening/optimisation.
Consequences: additional evidence requirements, reduced confidence, wider forecast
uncertainty, alternative downside scenarios, mandatory manual review, position-initiation
restrictions, thesis reassessment. **No arbitrary numerical valuation penalties.** No
double-counting the same risk. Replace simplistic flag-count penalties with cause-grouped
consequences. Critical unresolved findings block automatic purchase eligibility. Never
auto-sell on a flag. Never treat unavailable data as healthy. Aggregate by economic cause.

## 7.2E-J — CLI and reports

```
invest red-flags TICKER
invest management TICKER
invest guidance-history TICKER
invest capital-allocation TICKER
invest thesis TICKER [--history]
invest portfolio red-flags
invest portfolio thesis-changes
```

Text, JSON, Markdown, private Excel. Show history, evidence links, severity, confidence,
materiality and investigation priorities. Portfolio report: highest-severity findings, newly
emerging, worsening, resolved, invalidated theses, manual-review holdings, total NAV
affected, coverage of eligible company research, missing evidence/unassessed exposure; never
sum overlapping exposure repeatedly.

## 7.2E-K — Validation and acceptance

Independent deterministic validation; synthetic exact cases; real historical case studies
(accounting manipulation/restatement, excessive leverage, governance failure, misleading or
repeatedly missed guidance, successful execution, temporary cyclical deterioration, high-
quality businesses with few false positives). Reconstruct only information available before
events were public; test look-ahead including AI knowledge leakage; never present retrospective
AI recognition as predictive detection. Include unseen issuers and real holdings. Measure
false positives, defensible false negatives, coverage, missing-data sensitivity. Run on
material actual holdings within budget. Private portfolio report + sanitized audit. Preserve
all existing functionality. Full tests, Ruff, unfiltered Pylint; maintain the Pylint baseline
(no new violations).

## Implementation packages (commits)

- A: package core (models, registry, engine, store) + spec doc.
- B: accounting/financial quality rules + diagnostic models.
- C: management & governance.
- D: capital allocation.
- E: guidance/promise ledger.
- F: business deterioration + industry templates.
- G: thesis monitoring.
- H: AI investigation roles.
- I: valuation/portfolio integration.
- J: CLI + reports.
- K: validation, real-portfolio run, sanitized audit, acceptance report.

Each package is separately reviewable and independently committed.
