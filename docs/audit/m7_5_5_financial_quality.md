# Milestone 7.5.5 — Financial data-quality audit

**Scope.** Independent audit of the Milestone 7.5.5 WP1 corrections (WP1.1–WP1.4)
and of aggregate portfolio financial-quality evidence at Checkpoints A and B.
This document was produced by reading the changed code, the new tests, the
recorded primary evidence, and small aggregate fields of the private
checkpoint summaries. No production code, tests, manifest, or prior audit
artifact was modified by this audit. No private amounts, holdings, weights,
or account identifiers are included: portfolio figures are issuer counts and
aggregate percentages of research-eligible NAV only. Company names are used
only for the public correction case studies (ExxonMobil, Adobe, Netflix) and
for the two classification examples named in the session brief.

**Sources checked.**

- Milestone specification: `docs/milestones/m7.5.5.md` (WP1.1–WP1.4, WP6–WP12,
  WP19, WP20, WP22, WP24, WP25, deliverables).
- `git diff` for the WP1.1/WP1.2/WP1.4 production files and the three new
  test modules listed in §7.
- Recorded XOM evidence: `docs/audit/wp_a_dependency_results_v2.json`
  (XOM result; historical, pre-fix) and
  `docs/audit/m7_5_4b_1_case_studies.json` (Cases A and C).
- Cached Adobe SEC Exhibit 99.1 body:
  `.cache/invest/events/53dc0cdf421663bc24f2759fafe3316c3d1d936388269bb04ff52a25f3bdc58d.body`.
- Private checkpoint aggregates (small fields only):
  `.cache/rebuild/portfolio/m7_5_5/checkpoints/A/summary.json`,
  `.../checkpoints/B/summary.json`, `.../acquisition/summary.json`, and
  selected aggregate sub-objects of `.../analysis_A.json`
  (`readiness.summary`, readiness-row counters for the 47 research-eligible
  issuers, and `valuations` blocker flags).

## Executive summary

| Work package | Verdict | Headline result |
|---|---|---|
| WP1.1 XOM sensitivity period | Corrected and test-pinned | $5/bbl for 12 months = **$3,500m** annual after-tax effect (disclosed and native paths identical); the old magnitude heuristic is removed |
| WP1.2 Adobe fiscal calendar | Corrected and test-pinned | The 53rd week belongs to **FY2027**, not FY2026; reported growth **5.10%** vs comparable 52-week growth **3.15%** at the guidance midpoint |
| WP1.3 Headline follow-up | Implemented; 2 of 5 leads confirmed | Adobe weak-guidance leads confirmed from cached SEC Exhibit 99.1; 3 Netflix World Cup leads remain `insufficient_evidence` — nothing fabricated |
| WP1.4 Residual event quality | Corrected | Materiality phrases, first-version timeline, customer factor IDs, and generic duration descriptions fixed |
| Portfolio financial quality (47 research-eligible issuers) | Partial | 41 issuers (87.2%) have usable statements, but only 10 (21.3%) have full research documents, only 5 (10.6%; 23.1% of research-eligible NAV) have publishable valuations, and **0** are allocation-eligible |

The dominant portfolio-level finding is not missing statements — production
completeness is 41/47 — but shallow downstream evidence: balance-sheet
reconciliation grades, unresolved capital claims (minority interest,
preferred equity), claim-bounds validation, and classification errors limit
how much of that statement coverage can become publishable, allocation-grade
research. §4–§6 quantify this from the checkpoint files.

---

## 1. WP1.1 — ExxonMobil sensitivity period consistency

### 1.1 Recorded source evidence (pre-fix file, values unchanged)

The historical result in `docs/audit/wp_a_dependency_results_v2.json`
(XOM, as of 2026-12-22) records, from the 10-K:

- Disclosed sensitivity: **$700m annual after-tax effect per $1/bbl** Brent
  move, for the year 2026; scope "Upstream consolidated plus equity
  company"; excludes derivatives; approximate filing language.
- Stored graph edge: sensitivity **175** (USD_m per USD_per_bbl), the
  quarterly model-period representation (700 / 4).
- The edge's `calculation_audit.period_basis` at that time was free prose
  ("sensitivity expressed per model period; any annual-to-quarter conversion
  must be explicit in formula/audit") — a note, not a machine-readable basis.

Case A of `docs/audit/m7_5_4b_1_case_studies.json` uses the same cached XOM
analysis. These source values (700 annual / 175 quarterly) are the correct
inputs; the defect was in how downstream code decided whether to multiply
by four.

### 1.2 The bug, before and after (`git diff` evidence)

**Before.** In `event_financial_integration.py` the native-edge annual effect
was computed by a magnitude heuristic:

```python
annual_effect = (
    delta * per_period_sensitivity * multiplier * 4.0
    if per_period_sensitivity < abs(float(edge.get("sensitivity", {}).get("high") or 0.0)) * 2
    and str(edge.get("factor_unit")) in {"USD_per_bbl", "USD_per_gallon"}
    and str(edge.get("basis_label") or "") != "disclosed"
    else delta * per_period_sensitivity
)
```

Annualisation (×4 or ×1) was therefore decided by comparing the sensitivity
to its own low/high bound — an unrelated quantity. The same economic
sensitivity could be annualised ×4 or ×1 depending on the width of its
disclosed range. `DependencyEdge` carried no `period_basis` fields, the
estimator stored only prose in the audit, and disclosed proposals recorded
no explicit annual→quarterly conversion.

**After.** Explicit `period_basis` is required and preserved end to end:

- `dependencies/model.py`: canonical bases (annual, quarterly, semi-annual,
  monthly), `normalize_period_basis` (unsupported explicit basis raises
  `ValidationError`), `annualization_factor_for_period_basis`, and
  `period_basis` / `source_period_basis` fields on `DependencyEdge` with
  `to_dict`/`from_dict` round-trip. Legacy payloads without a basis default
  to the quarterly model-period schema default — explicitly recorded as a
  schema default, never inferred from magnitude.
- `analysis/disclosed_sensitivities.py`: parsed rows record
  `period_basis=annual`, `supported_duration_months=12`; proposals record
  both bases plus `period_basis_conversion` (factor 0.25) and
  `period_applicability`.
- `dependencies/estimation.py`: resolves the explicit basis, stores
  `period_basis_info` (both bases, source, conversion) in the calculation
  audit, preserves filing scope, tax basis, metric and filing year on the
  edge, and rejects unsupported bases.
- `analysis/event_financial_integration.py`: annualisation is
  `delta × sensitivity × PERIOD_BASIS_PERIODS_PER_YEAR[explicit basis]`
  only (annual ×1, quarterly ×4, semi-annual ×2, monthly ×12); unsupported
  bases are refused, not guessed; applications beyond the supported
  12-month period are classified `extrapolation_beyond_supported_period`.
- `analysis/dependencies.py`: edge period bases are carried into research
  output summaries.

### 1.3 Corrected full-chain numbers ($5/bbl sustained shock)

Disclosed annual sensitivity $700m per $1/bbl; quarterly edge $175m.

| Sustained $5/bbl duration | Annual effect in each affected year | Total over scenario | Applicability |
|---:|---:|---:|---|
| 3 months | $875m in Year 1 | $875m | Within supported period |
| 6 months | $1,750m in Year 1 | $1,750m | Within supported period |
| 12 months | **$3,500m** in Year 1 | $3,500m | Within supported period |
| 24 months | $3,500m in each of Years 1–2 | $7,000m | **Extrapolation beyond 12-month disclosed applicability — flagged** |
| 36 months | $3,500m in each of Years 1–3 | $10,500m | **Extrapolation — flagged** |

The two wrong outcomes the old heuristic could produce for a 12-month
$5/bbl shock, both now test-pinned as excluded:

- **$875m** — treating the quarterly $175m edge value as if it were annual.
- **$14,000m** — treating the annual $700m value as quarterly and
  multiplying by four again.

Disclosed-path and native-edge-path activations produce **identical**
annual effects ($3,500m) and identical year-by-year paths, including lag
shifts across year boundaries (6-month lag + 12-month duration splits
$1,750m / $1,750m across Years 1–2 and flags extrapolation). No double
counting: when a disclosed Brent sensitivity is present, the native Brent
edge is suppressed (direct-disclosed-sensitivity priority), so exactly one
activation is counted.

**Residual limitation.** The historical `wp_a_dependency_results_v2.json`
file itself was not regenerated by this audit (it is historical evidence).
The corrected numbers above are reconstructed from its recorded source
values (700 annual / 175 quarterly) through the fixed code paths and are
pinned by the new tests in §7. The downstream valuation delta of the
correction on any stored XOM analysis was not re-run here and remains
unverified in this audit.

---

## 2. WP1.2 — Adobe fiscal calendar (53-week FY2027)

### 2.1 Correction

Milestone 7.5.3.2 (`docs/audit/m7_5_3_2_acceptance.md`) stated that
"FY2026's additional week ≈ $520m". That attribution is **wrong**. The
cached SEC Exhibit 99.1 body states, verbatim in substance:

> "FY2027 is a 53-week fiscal year, with the additional week occurring in
> Q1. We expect the additional week to contribute approximately $520
> million to Q1 and full-year revenue compared to a typical 52-week
> fiscal year."

The same exhibit guides FY2027 revenue of $27.90bn–$28.10bn. Case C of
`m7_5_4b_1_case_studies.json` (generated 2026-12-26) already records the
FY2027 attribution correctly in its evidence register.

### 2.2 Reported vs comparable growth (guidance midpoint)

FY2026 base revenue $26,642m; FY2027 guidance midpoint
(27,900 + 28,100) / 2 = $28,000m; disclosed extra-week revenue ≈ $520m.

| Measure | Calculation | Result |
|---|---|---:|
| Reported FY2027 growth | 28,000 / 26,642 − 1 | **5.10%** |
| Comparable 52-week growth | (28,000 − 520) / 26,642 − 1 | **3.15%** |
| Extra-week contribution | 520 / 26,642 | **1.95pp** |
| Comparable growth at guidance low ($27,900m) | (27,900 − 520) / 26,642 − 1 | 2.77% |
| Comparable growth at guidance high ($28,100m) | (28,100 − 520) / 26,642 − 1 | 3.52% |

Reported guidance is **not** rewritten: the $520m remains inside reported
FY2027 revenue. Comparable 52-week growth is shown alongside, never instead.

### 2.3 Generic implementation (no Adobe-specific production logic)

- New `src/invest/analysis/fiscal_calendar.py`: pure, deterministic
  extraction of disclosed 52/53-week calendars from filing text (fiscal
  year, weeks, additional-week quarter, extra-week amount/currency,
  evidence quote, limitations) and `reported_and_comparable_growth`.
  Verified by inspection: no issuer, ticker, or amount is hardcoded.
  Comparable growth is `None` — never fabricated — when no calendar or no
  extra-week amount is disclosed, or on currency mismatch.
- `guidance.py`: structured guidance attaches `fiscal_calendar`,
  `fiscal_calendars`, and `fiscal_calendar_growth`; individual commitments
  carry reported and comparable growth separately. Credibility and
  historical-accuracy evaluation are unchanged by the calendar (test-pinned),
  and `compare_guidance_to_forecast` keeps its reported-basis classification
  without mutating guidance.
- `financials.py`: calendars extracted from annual filings and earnings
  releases are attached as separate metadata (`fiscal_calendars`,
  `history_fiscal_calendars`); history rows and reported metrics are never
  relabelled or rewritten.
- `reporting.py`: renders a separate disclosed-fiscal-calendar line with
  reported vs comparable growth.

---

## 3. WP1.3 — Material headline follow-up; WP1.4 — residual event quality

### 3.1 Five previously missed material leads, re-evaluated without label changes

`follow_up_material_lead` (`analysis/news.py`) implements a bounded outcome
ladder — lead identified → verification attempted → primary evidence
retrieved → independent corroboration → material development confirmed /
claim contradicted / access restricted / insufficient evidence — backed by
`acquire_primary_evidence_candidates` (`analysis/event_sources.py`: SEC
8-K/6-K substantive excerpts, then one caller-verified issuer-IR document;
offline cache misses recorded per route, never retried live). Headlines are
never auto-promoted: promotion requires validated, accessible, correctly
attributed primary evidence published no later than the evaluation date,
and the input lead is not mutated.

Offline re-evaluation of the five frozen benchmark leads
(`docs/audit/m7_5_4b_1_event_quality_benchmark.json`; benchmark labels
asserted unchanged by the test) gives:

| Lead | Duplicate group | Outcome | Evidence / failure reasons |
|---|---|---|---|
| ADBE weak-guidance RPT-3 | adbe-weak-guidance-2027 | `material_development_confirmed` | Cached SEC Exhibit 99.1 primary evidence (`ADBE-Q4FY26-EXHIBIT-item`) |
| ADBE weak-guidance RPT-5 | adbe-weak-guidance-2027 | `material_development_confirmed` | Same cached Exhibit 99.1 item |
| NFLX World Cup RPT-72 | nflx-worldcup-rights | `insufficient_evidence` | `accessible_but_not_acquired`, `missing_source_routing`, `entity_or_relevance_classification_failure` |
| NFLX World Cup RPT-89 | nflx-worldcup-rights | `insufficient_evidence` | Same three failure reasons |
| NFLX World Cup RPT-90 | nflx-worldcup-rights | `insufficient_evidence` | Same three failure reasons |

Summary: 2 confirmed, 3 insufficient; summary reproduced by a targeted
offline run for this audit (see §7). No confirmation was fabricated for the
Netflix leads: no cached NFLX/FIFA primary document exists in the offline
pool. Whether primary evidence is obtainable online remains **unresolved**
— this re-evaluation was deliberately offline and bounded.

### 3.2 Residual event-quality fixes (WP1.4)

| Issue | Fix | Test-pinned behaviour |
|---|---|---|
| Materiality token fragments (`event_understanding.py`) | Relevance now requires distinctive alphabetic, non-generic tokens; numeric fragments (years, guidance amounts) and generic words never establish relevance; affected business is matched at structured-phrase level, else explicit empty/unresolved | Affected business = structured phrases only (e.g. "lithography equipment"); fragments such as "2026", "27.90", "520", "should" never appear; numeric/generic overlap alone is not relevance |
| First-version timeline noise (`event_registry.py`) | Version 1 records `changed_fields=[]`, `is_initial_version=True`; timeline reports `change_kind=initial_version`, `is_material_change=False`, empty newly-known set for v1; identical re-ingestion creates no new version | First version is a definition, not a material change |
| Generic customer factor-ID labelling (`event_intelligence.py`) | Customer/supplier classification requires an explicit relationship field or named customer; canonical dotted factor IDs are never labelled customers (the ASML-type customer factor-ID issue) and financial-line "revenue" no longer implies a customer relationship | Factor IDs appear under dependencies, never under customers |
| Invented generic duration descriptions (`event_duration.py`) | No generic "formal adoption/implementation/appeal milestone" is invented; upcoming decisions recorded only when explicitly supplied; reported results and non-events get no conditional duration paths; unknown duration stays unknown (`unsupported_unknown_duration`, indicative months `None`) | Unknown stays unknown; no fabricated duration text |

---

## 4. Portfolio financial-quality aggregates (Checkpoints A and B)

Denominator throughout: **47 research-eligible operating issuers**.
Checkpoint A is the zero-cost frozen-cache baseline; Checkpoint B adds free
SEC primary-document acquisition (zero paid AI). Percentages below are
shares of research-eligible issuers / research-eligible NAV as recorded in
the checkpoint summaries.

### 4.1 Coverage and document depth

| Capability | Checkpoint A | Checkpoint B | Notes |
|---|---:|---:|---|
| Usable financial statements (production completeness) | 41 issuers; 87.2%; 88.6% NAV | 41; 87.2%; 88.6% | Unchanged by guidance acquisition |
| Interim/TTM usable | 34; 72.3%; 82.8% | 34; 72.3%; 82.8% | Checkpoint metric; the narrower `ttm_ready` flag alone counts 33 (definition difference, §8) |
| Full cached research documents | 10; 21.3%; 46.3% NAV | 10; 21.3%; 46.3% | Unified generic analysis documents |
| Statements-only documents | 34 | 34 | Financially usable without management/guidance/valuation evidence |
| Missing documents | 3 | 3 | International access/format/identity constraints (§4.4) |
| Guidance evidence | 5; 10.6%; 12.6% NAV | **11; 23.4%; 30.5% NAV** | +6 issuers from free SEC acquisition: 24 guidance disclosures, 41 structured commitments, 49 new primary documents |
| Independent forecast / independent valuation present | 10; 21.3%; 46.3% NAV | 10; 21.3%; 46.3% | Same 10 full-research issuers |
| Operating KPIs present | 2; 4.3% | 2; 4.3% | Thinnest capability in the full-research set |
| Management/governance evidence | 10; 21.3%; 46.3% NAV | 10; 21.3%; 46.3% | Statements-only issuers contribute none |
| Publishable valuation | 5; 10.6%; **23.1% NAV** | 5; 10.6%; 23.1% | See §5 |
| Allocation-eligible | **0** | **0** | See §5 |

Primary root causes at Checkpoint A/B (one per issuer, sums to 47):
insufficient management evidence 34, unresolved claims 5, unsupported
specialised methodology 4, missing company research 3, unavailable external
provider 1. The 34 statements-only issuers are therefore blocked mainly by
absent management/research evidence, not by absent statements.

### 4.2 Balance-sheet reconciliation

Among the 47 research-eligible issuers, recorded `reconciliation_grade`
values are: **D for 38 issuers, E for 1, none recorded for 8** (including
the 3 missing-document issuers). Only **4 of 47** statements are flagged
`statement_reconciled = True` (all four statements-only); 40 are `False`
and 3 are without a statement. All 10 full-research documents carry grade
**D** with `statement_reconciled = False`. In other words: statement
*presence* (41/47) substantially overstates balance-sheet *reconciliation*
(4/47). The precise grade-definition semantics were not reproduced in the
checkpoint summaries; this audit reports the recorded grades and flags as
found, without re-deriving a grading scale (§8).

### 4.3 Capital-claim method status (aggregate, recorded status strings)

Counts are over the 47 research-eligible issuers, using the recorded
evidence-status values literally. "Missing/unresolved" is recorded as such
and is **not** treated as zero by this audit; the small `assumed_zero`
counts are explicit production assumptions, flagged here as findings.

| Claim | Verified / present | Verified zero or alternative zero | Missing / unresolved | Other recorded values |
|---|---:|---:|---:|---|
| Share count | 44 verified (39 reported shares outstanding, 5 derived from EPS/profit) | — | 3 (no document) | Basis is direct for 39, derived for 5 |
| Financial debt | 34 verified (+1 20-F text fallback, +1 verified zero) | 1 verified zero (included above) | 6 missing/unresolved | 5 none recorded |
| Cash | 40 verified (+1 20-F text fallback) | — | 1 missing/unresolved | 5 none recorded |
| Minority interest | 13 verified | 4 zero verified by an alternative route (3 FMP alternative zero, 1 verified zero) | **25 missing/unresolved** | 2 assumed zero; 3 none recorded |
| Preferred equity | 2 verified | 19 zero (17 verified zero, 2 FMP alternative zero) | **21 missing/unresolved** | 2 assumed zero; 3 none recorded |
| Leases | 35 populated (10 "present" in full-research docs, 25 "verified" in statements-only docs) | — | 7 missing/unresolved | 5 none recorded; label vocabulary differs by document mode (§8) |

For the 10 full-research documents specifically: debt and cash are verified
10/10; share count is verified 10/10 (9 reported, 1 derived); minority
interest is missing/unresolved for 7 and alternative-zero for 3 (never
plain "verified"); preferred equity is verified-zero for 5,
alternative-zero for 2, and missing/unresolved for 3. Minority-interest
and preferred-equity evidence are therefore the weakest capital claims —
this is the mechanical core of the `unresolved_claims` root-cause group (5)
and of the conditional valuation statuses in §5.

### 4.4 The 3 missing issuers (Checkpoint B acquisition attempts)

Free-acquisition attempts on the 3 missing-document issuers all failed with
explicit classifications, and no paid source was substituted: unresolved
issuer identity (fuzzy SEC name collision — a similarly named but different
registrant must not stand in for the issuer), source unavailable or
unsupported format (ESEF directory unavailable; a direct-report route would
be required), and an SEC entity without financial-statement facts (exempt
F-6/12G3-2B-style filer; a non-SEC primary source is required). These are
access/format/identity constraints, not evidence of zero financials.

### 4.5 Company-research classification errors

The readiness summary records **4 classification issues**, all in
full-research (unified generic analysis) documents, all labelled with the
generic business-model classification **"automotive manufacturer"** in
conflict with their recorded sectors (Technology / Communication Services)
and business summaries. The two examples named in the session brief are
ASML and NVD; the file records two further issuers with the same wrong
label. All four are statement-usable with reconciliation grade D.

**Discrepancy found:** the session brief described "2 full-research docs"
with this label. Direct inspection of `analysis_A.json`
(`readiness.summary.classification_issues` and the corresponding readiness
rows) shows **4** such documents, not 2. This audit reports the verified
count of 4. Because the label feeds business-archetype-dependent logic,
any downstream methodology selection for these issuers should be treated
as suspect until the classification is corrected; no such correction is
in scope for this audit.

---

## 5. Publication and allocation eligibility; guidance and forecast credibility

### 5.1 The eligibility funnel (47 research-eligible issuers)

| Stage | Issuers | Comment |
|---|---:|---|
| Research-eligible operating issuers | 47 | Denominator |
| Usable financial statements | 41 | Production completeness (87.2%) |
| Reconciled statements (`statement_reconciled`) | 4 | Grade D dominates (§4.2) |
| Full research documents | 10 | Forecast, peers, dependencies, management evidence exist only here |
| Intrinsic valuation present | 10 | 5 publishable + 5 diagnostic-only/withheld |
| Publishable valuation | **5 (23.1% of research-eligible NAV)** | All 5 carry valuation status `conditional_on_unresolved_claims` |
| Allocation-eligible | **0** | Publishable is not allocation-eligible (below) |

### 5.2 Why allocation eligibility is zero

For the 5 publishable valuations, recorded blockers are: manual review
required before adding capital (**5/5**); high-severity adversarial
challenges, level 3 (**5/5**); high model uncertainty (2/5); insufficient
red-flag coverage (2/5); inadequate peer sample (1/5). The checkpoint
summary's own conclusion is that this is "an economically necessary
safeguard rather than a routing defect" — but it also means the system
cannot issue automatic valuation-driven actions for any issuer.

Separately, the other 5 intrinsic valuations are withheld as
diagnostic-only with `claim_bounds_validation_incomplete`,
`conditional_claim_bridge`, and `point_estimate_refused_unbounded_claims`
flags. Across all 47, valuation status is: conditional on unresolved
claims 8, complete claims observed 2, none 37 (no valuation attempted).
Claim-bounds validation is therefore a blocker for the withheld five and
— via unresolved minority/preferred claims — a condition on the
publishable five; it is not recorded as a direct blocker flag on the
publishable set itself, and this audit does not assert otherwise.

**Unverified prior-comparison claim.** The brief states a prior report
showed 10 publishable valuations before a stricter claim-bounds gate,
versus 5 now. The checkpoint files inspected record the current 5
publishable + 5 diagnostic split and the claim-bounds flags above, which
are *consistent* with a stricter gate withholding five; however, no prior
report count was verified in the files checked for this audit. The
10-vs-5 comparison and its causal attribution are marked **unresolved**
(§8) and are not relied on anywhere in this document.

### 5.3 Guidance and forecast credibility (aggregate)

- Guidance evidence more than doubled with free acquisition (5 → 11
  issuers; 12.6% → 30.5% of research-eligible NAV) using the existing
  deterministic parser on newly cached SEC exhibits — no AI was used, and
  41 structured commitments were extracted. The acquisition summary is
  explicit that deeper guidance evidence alone does not confer publishable
  valuation or allocation permission; Checkpoint B publishable count
  indeed stayed at 5.
- Independent forecasts exist only for the 10 full-research issuers;
  operating-KPI history exists for only 2. Forecast credibility at
  portfolio level is therefore mostly *unevaluated*, not failed: 37
  issuers have no independent valuation attempt at all.
- Among the 10 annotated valuations (5 publishable + 5 diagnostic), the
  median absolute gap between base intrinsic value and market price is
  34%, and 2 issuers show a gap of at least 40%. These are recorded
  aggregate fields over that 10-issuer annotated set; per-issuer gaps are
  not disclosed here. No forecast-credibility *distribution* (historical
  accuracy by issuer) is present in the checkpoint summaries inspected;
  that breakdown is unresolved in this audit (§8) rather than estimated.
- Fiscal-calendar treatment does not alter guidance credibility: the
  WP1.2 tests pin credibility and historical-accuracy evaluation as
  identical with and without a disclosed calendar, with reported-basis
  forecast classification unchanged (§2.3).

---

## 6. Event quality summary

Beyond the WP1.3/WP1.4 fixes in §3, the checkpoint evidence base for events
remains thin at portfolio level: quantified dependencies are recorded for
the same 10 full-research issuers (46.3% of research-eligible NAV), and the
five-lead benchmark re-evaluation (§3.1) shows the discovery→confirmation
path works when cached primary evidence exists (Adobe) and correctly
refuses to fabricate when it does not (Netflix). The WP1.4 fixes remove
four classes of noise that previously inflated materiality, timelines,
customer lists, and duration text; they do not by themselves raise
verified-event coverage, and no coverage increase is claimed here.

---

## 7. Test evidence and reproduction (offline only)

| Evidence | Command | Result | Run by |
|---|---|---|---|
| WP1 targeted tests (24 sensitivity-period + 18 fiscal-calendar + 11 news-followup) | `scripts/run-tests.sh uv run python -m unittest tests.analysis.test_m7_5_5_sensitivity_period tests.analysis.test_m7_5_5_fiscal_calendar tests.analysis.test_m7_5_5_news_followup` | **53 tests, OK** (0.084s) | This audit (targeted rerun) |
| Five-lead offline re-evaluation snippet (benchmark pool → `reevaluate_material_leads`) | Targeted offline Python via `scripts/run-tests.sh` (details in companion JSON) | 2 confirmed / 3 insufficient; `benchmark_labels_unchanged = True` | This audit |
| Full offline regression | `scripts/run-tests.sh -j 8` | **186 modules, OK** | Main session record quoted in the brief — **not rerun by this audit**; do not read this as independently re-verified here |

Reproduction commands (all offline; no network or paid AI):

```bash
scripts/run-tests.sh uv run python -m unittest \
  tests.analysis.test_m7_5_5_sensitivity_period \
  tests.analysis.test_m7_5_5_fiscal_calendar \
  tests.analysis.test_m7_5_5_news_followup
python -m json.tool docs/audit/m7_5_5_financial_quality.json > /dev/null
```

The targeted tests pin, among other things: XOM 700 annual → 175 quarterly
edge → $3,500m for $5 × 12 months and exclusion of $875m/$14,000m;
6/3/24/36-month paths with extrapolation flags; disclosed/native equality
and no double counting; Adobe FY2027 extraction from the cached exhibit
with reported 5.10% vs comparable 3.15% and no FY2026 53-week entry;
five-lead re-evaluation with unchanged labels; and the four WP1.4
behaviours in §3.2.

---

## 8. Limitations and unresolved areas

1. **Prior publishable-count comparison (10 vs 5) — unresolved.** Not
   verified in the checkpoint files inspected; see §5.2. The current
   5 publishable + 5 diagnostic split and its flags are verified.
2. **Classification-issue count discrepancy — resolved against the file.**
   Brief said 2; `analysis_A.json` records 4 (§4.5). Downstream impact of
   the wrong "automotive manufacturer" label on methodology selection was
   not traced issuer-by-issuer in this audit and remains a follow-up item.
3. **Lease-treatment vocabulary — unresolved semantics.** Full-research
   rows record `lease_treatment="present"` while statements-only rows
   record `"verified"`; whether these are the same underlying status
   expressed by different code paths was not established from the
   summaries. Counts are reported literally in §4.3.
4. **Reconciliation-grade scale — unresolved definition.** Grades D/E are
   reported as recorded; the grading rubric itself was not re-derived.
   The `statement_reconciled` flag (4/47 true) is the harder finding.
5. **Guidance-credibility distribution — unresolved.** Checkpoint
   summaries record evidence *counts*, not per-issuer credibility or
   historical-accuracy distributions; none are estimated here.
6. **Interim/TTM definitions.** The checkpoint metric counts 34
   interim/TTM-usable issuers; the narrower readiness `ttm_ready` flag
   counts 33. This audit uses the checkpoint metric and flags the
   difference rather than reconciling the two definitions.
7. **XOM downstream valuation impact — not re-run.** Corrected cash-flow
   paths are test-pinned (§1.3); any change to a stored XOM valuation from
   regenerating analyses under the fixed code was not executed here.
   The historical evidence file is unchanged by design.
8. **Adobe comparable growth is approximate by construction.** It uses
   the disclosed *approximate* $520m extra week and the guidance
   midpoint; the low/high sensitivity range (2.77%–3.52%) is given in
   §2.2. Reported growth is exact arithmetic on reported figures.
9. **Netflix primary evidence — unresolved online.** Offline
   re-evaluation correctly refuses confirmation; whether a primary source
   is retrievable online was not attempted in this bounded audit.
10. **Full-suite evidence is second-hand.** The 186-module OK result is
    quoted from the main session record per the brief; this audit
    independently reran only the 53 targeted WP1 tests (§7).
11. **Checkpoint C–F / progressive AI spend (WP6–WP9), marginal value
    (WP19/WP20), and product-usefulness verdict (WP24/WP25)** are outside
    the evidence supplied to this audit deliverable (Checkpoints A/B and
    WP1 only) and are not assessed here. Companion deliverables own those
    questions; nothing in this file should be read as a verdict on them.

## Verification status

- WP1.1 magnitude heuristic removed; explicit period basis required and
  preserved (`model.py`, `estimation.py`, `disclosed_sensitivities.py`,
  `event_financial_integration.py`, `dependencies.py` diffs inspected).
- WP1.2 FY2027 attribution verified against the cached SEC exhibit;
  reported/comparable separation verified in code and tests.
- WP1.3/WP1.4 verified in code, tests, and a targeted offline
  re-evaluation run; no fabricated confirmations found.
- Portfolio aggregates recomputed from checkpoint summary fields and
  readiness-row counters (47-issuer denominator) as documented in §4–§5;
  private amounts excluded by construction.
- Companion structured record: `docs/audit/m7_5_5_financial_quality.json`.
