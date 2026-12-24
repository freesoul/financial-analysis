# Milestone 7.2E — sanitized implementation audit (red flags, management, thesis)

Sanitized, aggregate-only. Private NAV/position amounts stay in gitignored storage
(`.cache/redflags/`); this audit discloses architecture, coverage and behaviour, not balances.
Not an allocation, valuation or trade recommendation. Read-only; no trading, no broker changes.

Spec: `docs/17_advanced_red_flags_and_thesis_monitoring_spec.md`. Package: `src/invest/redflags/`
(17 modules, ~3,200 lines), separate from the oversized `company.analysis` module.

## Framework (7.2E-A)

- `models.py`: `Finding` (32 auditable fields), `EvidenceRef`, enums `Status` (clear/
  informational/warning/serious/critical/unknown/not_applicable), `Lifecycle` (new/persistent/
  worsening/improving/disputed/resolved/superseded), `Severity`, `Confidence`, `Materiality`
  (independent axes), `ClaimCategory` (confirmed_fact/statistical_anomaly/allegation/hypothesis/
  estimate/missing_evidence/unknown), `EligibilityEffect`.
- `registry.py`: versioned `RuleDefinition` (applicability, thresholds, required inputs, history
  window, industry adjustments, evidence requirement); default registry = **35 rules**.
- `engine.py`: evaluates applicable rules; **missing inputs → UNKNOWN (never CLEAR)**; excluded
  industry → NOT_APPLICABLE; **stable deterministic finding IDs**.
- `store.py`: append-only JSON store, lifecycle diffing, **point-in-time replay** (availability
  date ≤ cutoff) for look-ahead control; dispute transitions appended.

## Accounting & financial quality (7.2E-B)

Earnings quality (OCF/NI, FCF conversion, accruals, receivables vs revenue), working capital,
balance sheet (leverage, interest coverage, goodwill concentration), profitability (ROIC<WACC,
margin deterioration), accounting integrity (restatement, auditor change, material weakness).
Diagnostic models with verified formulas and **population refusal**: **Beneish M-Score** (8
variables), **Altman Z** (public/private/non-manufacturer variants), **Piotroski F-Score**,
accrual ratios. A model breach is `statistical_anomaly`, never fraud. Banks/insurers/REITs are
refused for the models.

## Management & governance (7.2E-C)

Unexpected CEO/CFO turnover, board independence, dual-class/founder control, compensation vs
shareholder outcome, clustered discretionary insider selling (10b5-1/routine sales are clear),
pledging, material related-party, severe litigation (open matter = allegation; regulator-
confirmed = fact). **Competence is separate from integrity**; poor performance alone never flags
integrity.

## Capital allocation (7.2E-D)

Buybacks offsetting only SBC dilution, debt-funded buybacks, repeated value-destructive
acquisitions (later impairment), excessive dilution, unsustainable dividends, declining
incremental ROIC — judged on point-in-time information (no hindsight).

## Guidance / promise ledger (7.2E-E)

Commitment ledger with hit rate, directional accuracy, optimism/conservatism, revision counts
(**revisions of one commitment count once**), deadline slips, definition changes, abandoned
commitments; a miss is an execution failure only absent an external shock; incompatible
period/currency/definition comparisons refused.

## Business deterioration (7.2E-F)

Market-share loss, pricing power, customer concentration, **cyclical vs structural** decline,
industry template; unsupported industries emit an evidence-backed diagnostic proposal and a
coverage-gap note (no universal thresholds).

## Thesis monitoring (7.2E-G)

Persistent append-only thesis with **distinct user vs AI origin**; evolution states
(strengthened/intact/under_pressure/partially_invalidated/invalidated/insufficient_evidence);
price-vs-fundamental classification; material-changes explanation; never rewrites history.

## Source-grounded AI (7.2E-H)

Seven investigation roles; claim taxonomy enforced; **citation + grounding validation**;
counterevidence required for serious/fraud hypotheses; **prompt-injection defence** (evidence
wrapped as UNTRUSTED DATA, control chars stripped); offline deterministic proposal without a
client; all calls via the existing budget/cache/replay `OpenAIClient`. Additional live AI spend
this milestone: **€0** (no client supplied; offline proposals only), well within the €4 cap.

## Integration (7.2E-I)

Findings grouped by **economic cause** to avoid double-counting; consequences are confidence/
review/scenario based with **no arbitrary numerical valuation haircut**; critical unresolved
findings **block automatic purchase eligibility** (never an automatic sell); no-coverage issuer
is **unassessed, never healthy**; portfolio NAV affected counted once per issuer.

## CLI & reports (7.2E-J)

`invest red-flags|management|guidance-history|capital-allocation TICKER` (--context/--format
text|json|markdown/--output), `invest thesis TICKER [--history] [--thesis-file]`; portfolio
aggregation via the service. Excel export deferred (text/JSON/Markdown implemented).

## Validation (7.2E-K)

Deterministic reconstructed point-in-time case studies (high-quality, accounting manipulation/
restatement, excessive leverage, governance failure, temporary cyclical deterioration,
successful executor):

| Case | Highest severity | Purchase eligibility | Actionable rules |
|---|---|---|---|
| high_quality | none | allowed | — |
| successful executor | none | allowed | — |
| manipulation/restatement | high | manual_review | cash-conversion, receivables, ROIC<WACC, Beneish M |
| excessive leverage | high | manual_review | interest coverage, leverage, ROIC<WACC |
| governance failure | high | manual_review | exec turnover, board independence, related-party, litigation |
| temporary cyclical | medium | allowed | ROIC<WACC only (cyclical flagged, **not** structural) |

False-positive cases: **none** (0% on the two credible businesses). Patterns detected: manipulation,
leverage, governance. Cyclical correctly not flagged as structural. **Caveat:** deterministic
detection on reconstructed inputs demonstrates the rules fire on the pattern; it does **not**
prove predictive power, and AI retrospective recognition is excluded from these counts.

## Real-portfolio coverage

The real synced portfolio (~65+ issuers) was run through the service offline. Because no SEC
structured facts were loaded in this pass, **every issuer was `unassessed` (0% research
coverage)** — reported explicitly as *not healthy*, not as clean. This is the intended
missing-evidence behaviour; a live run with SEC/XBRL facts or AI investigation would populate
coverage. Private report: `.cache/redflags/real_portfolio_red_flags.json` (gitignored).

## Quality

- 76 redflags tests (framework, diagnostics exact values, rule packs, ledger, thesis, AI,
  integration, service/CLI, validation, branch regressions). Full suite: 744 passing.
- Ruff clean; unfiltered Pylint **9.93/10 (baseline maintained, +0.00)**.

## Known limitations / gaps

- Live data wiring: the CLI consumes a normalized `--context` JSON; a live SEC/M4 adapter that
  populates `facts/governance/capital` is the remaining integration step.
- Industry templates are modelled generically; only the coverage-gap proposal is implemented
  for the full sector list (per-sector ratio sets are a follow-up).
- Excel export and a dedicated `portfolio red-flags`/`portfolio thesis-changes` subcommand that
  reads the portfolio overview automatically are not yet wired (service + aggregation exist).
- AI adult-use is opt-in and was not exercised live (€0 spent).

## Milestone 7.3 not started.
