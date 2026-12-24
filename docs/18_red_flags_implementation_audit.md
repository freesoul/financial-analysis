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

---

# 7.2E continuation (post-review of a4fd399)

An independent review of the 7.2E foundation found incomplete integration and correctness risks.
This continuation makes the red-flag service work autonomously against real companies and the
real portfolio. None of the findings below are described as general detection accuracy.

## Delivered (commit references in git log)

- **Evidence-based coverage** (`redflags/coverage.py`, `service.py`, `integration.py`): coverage is
  fully/partially assessed, insufficient evidence, unassessed or not applicable, per diagnostic
  category and per applicable rule. `run_red_flags` no longer passes `covered=True`; a non-empty
  list of unknown findings is **not** coverage. Unknown-only issuers are `unassessed`; critical
  findings block automatic purchase eligibility; serious findings require manual review with
  consistent machine-readable permissions; a category-filtered view never changes or conceals the
  issuer-wide eligibility (an explicit `view` block plus issuer-wide `assessment`). Regression tests
  in `tests/redflags/test_coverage.py`.
- **Production adapter** (`redflags/context_builder.py`): reuses M2 financials, M3 conditions, M4
  intelligence, M5 dependencies, M6 valuation, M7.1.3 identity to populate facts/history (annual
  target 5–10y, quarterly 8–12q with explicit limitations), metrics, provenance (currencies, units,
  accounting standard, restatements, filing dates), governance/capital/guidance. Ordinary analysis
  no longer needs a hand-prepared `--context`; `--context` replay is kept for tests/replay. CLI
  `red-flags`/`management`/`guidance-history`/`capital-allocation` auto-analyse.
- **Governance acquisition** (`redflags/governance_fetch.py`): real extraction from 8-K 5.02/4.01/
  ICFR/4.02, DEF 14A (board, compensation, related-party, pledging), litigation, and 20-F/6-K for
  foreign issuers; unavailable evidence is marked `*_covered=False`, foreign issuers are not treated
  as lower-risk. Live-validated on Apple.
- **Industry diagnostics** (`redflags/industry.py`, `rules_industry.py`): 23 rules across software,
  semiconductors, banks, REITs, luxury, energy and pharmaceuticals with availability checks and
  explicit unsupported/unknown states; the taxonomy plus coverage scopes prevent generic industrial
  ratios from being applied to banks/REITs.
- **AI investigation** (`redflags/ai_investigation.py`): bounded follow-up research on material
  deterministic anomalies (e.g. receivables vs revenue), reusing the existing `OpenAIClient`
  budget/cache/replay, with quantitative-claim verification and a privacy guard; offline proposals
  when no client is supplied.
- **One authoritative consequence model** (`analysis/reliability.py`, `analysis/eligibility.py`,
  `analysis/orchestrator.py`): the count-based red-flag penalty is removed; confidence is reduced once
  per advanced economic cause (no duplicate penalty), critical causes block initiation, coverage gaps
  become conditions, and no arbitrary valuation haircut is applied when the risk already affects
  forecasts. `redflags_integration_summary` exposes the gate to screening/optimisation.
- **Automatic promise ledger** (`redflags/promise_ledger.py`): extracts real quantitative guidance
  from earnings releases and reconciles it against SEC XBRL quarterly actuals, point-in-time, with
  revisions counted once, abandoned objectives and external shocks. Demonstrated on real issuers
  (AAPL: 24 commitments, 12 evaluated; ASML: 9; MSFT honestly has no quantitative guidance).
- **Thesis automation** (`redflags/thesis_automation.py`): generates an evidence-grounded initial
  thesis with falsifiable thresholds, preserves user-authored theses separately, and assesses a
  chronological update at two cutoffs (ASML under_pressure, NVDA intact).
- **Portfolio commands** (`redflags/portfolio_service.py`, CLI `portfolio red-flags|thesis-changes|
  management|guidance-history`): read the latest sync, deduplicate issuers across brokers/listings,
  reuse cached analyses, and separate research-eligible NAV from total NAV; private Markdown/JSON/
  Excel under gitignored `.cache/`. `issuer_resolution.py` maps broker-local symbols to the SEC-
  registered listing of the same company using public identifiers only (never portfolio data).
- **Real-data validation** (`redflags/real_validation.py`): an 8-case historical set across
  manipulation/restatement, governance failure, leverage, aggressive acquisitions, guidance
  credibility, healthy, cyclical and complex-but-legitimate accounting, reported with sample sizes,
  Wilson 95% CIs, misses and false positives, and documented retrospective contamination. It
  complements — does not replace — the two synthetic fixtures, which are not evidence of general
  accuracy.

## Real-portfolio acceptance (actual, not synthetic)

- 68 issuers; research-eligible NAV was ~36% of total NAV (funds/ETP/cash/crypto/commodity
  excluded and reported separately); most research-eligible NAV was initially unassessed and
  reported as unknown, not healthy. Absolute balances are intentionally omitted (see privacy note).
- 4 issuers analysed end-to-end (ASML, DG, RACE, UNH), all `manual_review` (serious findings under
  partial coverage) — the advanced service changes eligibility, it does not grant "allowed".
- Two data-boundary limitations are disclosed, not hidden: most research-eligible holdings are
  European secondary listings without a US ADR, and the M2 acquisition pipeline requires an
  SEC-registered ticker; FMP symbol search was rate-limited during the run. These issuers remain
  unassessed rather than guessed.
- A review-flagged false positive (Ferrari "restatement") was a clawback-policy phrase; fixed so a
  conditional clawback policy is never recorded as an actual restatement.

## Privacy / cost

No portfolio quantities, balances, account identifiers or tax lots were sent to OpenAI (only public
issuer evidence, and only for the issuer's own public filings). Live AI spend this pass: €0 of the
authorised €4. No new subscriptions.

## Quality

Full offline suite (~880 tests) passes; Ruff check and format clean; unfiltered Pylint 9.93/10
(baseline maintained, no new message categories; the previously reported analysis↔redflags cyclic
edge was removed).

## Final acceptance summary (post-review)

A second independent review of the continuation found five real defects; all are fixed with regression
tests: (1) an upstream "allowed" gate could override missing evidence — eligibility ordering is now by
restrictiveness so incomplete coverage is never masked; (2) a serious finding could read as generic
`eligible` — manual review now blocks initiation eligibility (portfolio-risk eligibility stays separate);
(3) promise-ledger actuals could leak hindsight and mix annual/quarterly points — actuals now respect a
reporting lag and are matched strictly like-for-like; (4) mixed million/billion ranges were mis-scaled —
each endpoint is scaled by its own unit; (5) AI quantitative verification is applied to every claim with
whole-token matching and unverified numbers are quarantined; thesis monitoring now persists append-only
dated evidence snapshots so repeated runs compare against the prior cutoff and supplied findings drive
invalidation.

Acceptance status: the red-flag service now runs autonomously on real company research and the real
portfolio. It produces private MD/JSON/XLSX reports; analysed issuers move to `manual_review` on serious
findings rather than being granted "allowed", and unassessed issuers are reported as unknown, not
healthy. Achieved research coverage is honestly low for this portfolio because most holdings are
European secondary listings without a US ADR (the acquisition pipeline requires an SEC-registered
ticker) and the symbol-resolution provider was rate-limited during the run; this is disclosed, not
fabricated. Live AI spend stayed at €0 of the authorised €4 and no portfolio data was shared. Milestone
7.3 is not started.


---

# 7.2E coverage-and-acceptance pass (international portfolio)

Objective: make the accepted red-flag service work reliably and autonomously across the real
international portfolio. No re-design of the service.

## NAV reconciliation (inflated vs authoritative accounting total)

Root cause found: the earlier acceptance report was generated from an **enriched stored overview
document** (`consolidated-overview.json`, re-passed via `--portfolio`). That document mixed manual
/**demonstration external assets** (gold, crypto, cash) and stale/enriched prices into the holdings,
and the red-flag report then chose the larger of the stated and reconstructed NAV. The authoritative
portfolio accounting total is authoritative (broker-accounted; independent revaluation within
0.2% of it). The earlier figure was inflated by a mix of demonstration assets and stale prices;
absolute balances are omitted here for privacy.

Fix: `portfolio_service` now treats the authoritative accounting total as final and **never replaces
it with a larger reconstructed sum**; a `nav_reconciliation` block reports the signed difference and
preserves residual/unallocated exposure. Regression tests cover both directions. The red-flag run now
reads the latest synchronized portfolio (`--latest`) rather than a stale enriched file, and FX
acquisition is disk-cached so an intermittent network failure cannot silently understate NAV.

## Issuer-count and research-eligibility funnel

The prior "30 eligible / 4 assessed" came from defaulting research eligibility to
`asset_class == "equity"`, which silently excluded genuine operating companies the broker tagged
`asset_class="other", instrument_type="real_asset"` (e.g. Alphabet, NVIDIA, Amazon, Coca-Cola,
Netflix, REITs such as VICI/Agree/Realty Income). A market-aware classifier (`research_eligibility.py`)
now reuses the authoritative economic classification (sector, instrument type, classification asset
class, canonical issuer identity): REITs, banks, insurers, ADRs, foreign shares and these real-asset
companies are eligible; funds/ETF/ETC/cash/crypto/restricted are not (and are reported with an explicit
reason and NAV). An instrument-level funnel now explains every excluded instrument and distinguishes
"research-ineligible" from "eligible but unresolved/acquisition-failed"; missing provider coverage never
shrinks the denominator.

Real effect: **research-eligible issuers 30 → 55**; successfully assessed **4 → 21**; core financial-
diagnostics coverage **~11% → 40.1% of research-eligible NAV**.

## Reuse and partial acquisition

`context_builder` builds diagnostics from cached analyses and from **statements-only** acquisitions:
a company with valid financial statements receives all applicable deterministic diagnostics even when
valuation, peers or governance are incomplete. `international_acquisition.py` resolves each issuer to a
verified SEC filer (US 10-K and foreign-private-issuer 20-F — ASML, Ferrari) via a deterministic name
match to an unambiguous CIK (never a fuzzy ticker), reuses cached analyses first, retries transient
failures once, and persists results (deterministic across runs). A rate-limited FMP/EODHD does not block
the independent keyless SEC path; identifiers already resolved are reused from a persistent symbol map
before any external call.

## Real-finding validation and AI

Independent review of the assessed issuers found and fixed systematic false positives: non-financial
"amended and restated" plans/charters and ICFR/auditor boilerplate were being recorded as restatements
(NVIDIA/Alphabet/ASML); multiple descriptions of one restatement event are now de-duplicated (NVIDIA's
single genuine non-reliance event counts once and is correctly critical); mixed-unit share-count series
no longer produce spurious 851% "dilution" flags (Netflix); and a first-ever thesis with no prior dated
baseline reports insufficient evidence rather than mass "partially invalidated". The controlled live AI
investigation path is validated end-to-end on real issuer evidence (grounded claims, whole-token numeric
verification, budget-capped, privacy-safe; ~€0.01 per issuer, well within the €4 ceiling).

## Remaining limitations (quantified)

- FMP and EODHD returned 429/402 during this pass; **34** research-eligible XETRA/Euro broker codes
  (a majority of research-eligible NAV) cannot be resolved to an issuer without FMP. They are reported
  as unassessed, not healthy; the persistent cache means resolution resumes automatically once quota
  resets. (Percent/issuer-count detail is kept; absolute balances are omitted for privacy.)
- Governance/insider/guidance coverage depends on filings being acquired (26.6% of eligible NAV where
  SEC governance was retrieved); statements-only issuers get financial diagnostics without governance.
- Quarterly promise-ledger actuals use calendar quarters as a fiscal-quarter proxy (documented).

Privacy: no portfolio quantities, balances, account identifiers or tax lots sent to any third party;
only public issuer evidence is researched. Read-only broker integration preserved. No new subscriptions.
Tests, Ruff and unfiltered Pylint pass; Milestone 7.3 not started.

## Privacy

Absolute personal portfolio balances (total NAV, research-eligible NAV in currency units) are not
recorded in tracked documentation; this audit reports issuer counts, percentages and NAV-weighted
coverage ratios only. Detailed real-portfolio acceptance outputs (with balances) are written to
gitignored private storage. Pre-existing earlier-milestone docs that cite specific per-share prices
or prior acceptance figures are unchanged historical records, not this milestone's outputs.

---

# Combined 7.2E-C3 + 7.2F integration acceptance

Both workstreams are merged at `07e0634` and reconciled. The combined resolver keeps every feature
from both sides: typed canonical identifiers (symbol/WKN/ISIN/FIGI/MIC/CIK), Finnhub global search,
OpenFIGI (ISIN/FIGI/WKN), SEC identifier mapping, classified acquisition outcomes, separate verified
and failed-resolution caches, expiring negative caches (a transient 429 never poisons resolution),
ESEF and 40-F (MJDS) acquisition, and fund identification/holdings look-through. No functionality was
overwritten or bypassed; resolver regression tests run against the combined tree and pass.

## Non-reliance semantics

A generic control-disclosure taxonomy replaces the previous single "restatement" treatment. Each
disclosure is classified as one of: financial-statement restatement; non-reliance on issued financial
statements; non-reliance on internal-control assessments; auditor opinion on financial statements;
auditor opinion on internal controls; material weakness without identified misstatement; confirmed
accounting misstatement; investigation/allegation; remediation/resolved historical. Severity and
purchase-eligibility consequences differ per category: an active *financial* restatement/misstatement
is CRITICAL (blocks initiative); an active ICFR non-reliance, auditor ICFR opinion, weakness-without-
misstatement or investigation is SERIOUS (manual review, not an automatic block); a remediated
historical matter is a WARNING. Related weaknesses and investigations in one filing collapse to a
single event so they are not counted as independent economic risks.

Using the real NVIDIA Form 10-Q (quarter ended 2026-10-25, accession 0001045810-26-000101), which
confirms ICFR material weaknesses and non-reliance on prior *control-effectiveness* conclusions while
explicitly stating the weaknesses did **not** result in a misstatement of previously issued financial
statements, the finding is now a control-integrity SERIOUS (manual review) — accurately reflecting the
disclosure, not a blocking financial restatement, and not force-downgraded. Its resolved 2006 options-
backdating restatement is a distinct, historical, remediated event. Regression tests use the verbatim
NVIDIA sentences plus contrasting synthetic examples.

## Final combined portfolio acceptance

Authoritative stored portfolio: 67 unique issuers / 55 research-eligible operating companies.
Identification: 53/54 resolved (SEC-reachable 92.6% of research-eligible NAV; 3 non-SEC EU/UK; 1 fund).
Financial acquisition + diagnostics: 48 issuers assessed (47/55 = 90.4% of research-eligible NAV for
financial-statement diagnostics), capital allocation 85.2%, governance/industry/guidance remain partial
(statements-first acquisition). This is an improvement over the previously reported 42 issuers / 82.2%,
with no regression. Investment eligibility is reported separately from identification/acquisition/
diagnostic coverage. Non-SEC EU/UK statements (Rheinmetall, BNP, Rolls-Royce) were not acquired because
`filings.xbrl.org` is unreachable from this environment (ESEF/GLEIF code path present; endpoint
degraded — an honest, quantified limitation, not a fabricated result). Absolute balances are private
and omitted from tracked docs.
