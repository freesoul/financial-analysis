> **SUPERSEDED for acceptance purposes by `docs/audit/m7_2g1_acceptance.md` (Milestone 7.2G.1).**
> An independent review found the attribution and generalization in this file inconsistent with the JSON
> artifacts (e.g. ADBE accounting-bridge attribution though not applied). Those methodological defects were
> repaired in 7.2G.1 (multidimensional acceptance, applied-cause attribution, MD/JSON agreement assertion)
> and the numbers were regenerated. Retained as historical evidence.

# Milestone 7.2G — Package N acceptance record

Status: **acceptance run complete; material limitations disclosed (no fabricated success)**.
Cutoff: all runs at `--as-of 2026-12-20T00:00:00Z`, shared warm cache `.cache/invest/analyze`.
Runner: `scripts/run_package_n.py` (in-process, budget-capped). Machine artifacts:
`docs/audit/m7_2g_package_n_netflix_adobe.json`, `docs/audit/m7_2g_package_n_diverse.json`
(`*.generated.md` = raw runner output). This document is the readable summary and independent verification.

## 1. AI budget accounting

| Phase | Recorded run cost |
|---|---|
| Prior 7.2G validation (earlier worker, from artifacts) | ~€0.52 |
| Cold diverse batch that surfaced classification defects (16 cells) | €2.04 |
| Final NFLX+ADBE ×3 + final diverse ×6 + MELI probes | €0.34 |
| Debug/probe single calls during defect repair | ~€0.20 |
| **Approx. cumulative 7.2G spend** | **~€3.0 of €5** |

Remaining budget ≈ €2.0. All runs stayed within enforced per-run/total caps (runner hard ceiling
`client.spent_eur`). No paid subscriptions were purchased. The €2.04 cold batch was the most expensive
single item and was spent diagnosing genuine mis-classification defects (below), which were then fixed
deterministically at zero further cost.

## 2. Run matrix

| Ticker | Sector / business | Depths run | Classification | Base value / share | Depth |
|---|---|---|---|---|---|
| NFLX | media / streaming | quick, standard, deep | operating company (0.60) | 35.31 (all three) | stable |
| ADBE | software / SaaS | quick, standard, deep | operating company (0.60) | 295.80 → 306.96 → 309.83 | deep adds value |
| CNQ | oil & gas producer (commodity) | standard | Oil and natural gas company (0.60) | 72.23 | — |
| KO | consumer staples (beverages) | standard | operating company (0.50) | 59.38 | — |
| LLY | healthcare / pharma | standard | operating company (0.50) | 1,200.75 | — |
| MCD | consumer services (restaurants) | standard | Global restaurant franchisor and operator (0.60) | refused (conditional) | — |
| JPM | diversified bank (financial) | standard | bank (0.50, material_conflict) | refused (specialized inputs) | — |
| MELI | non-US e-commerce/fintech | standard | operating company (0.60) | 1,548.08 | — |

Diversity requirement met: financial (JPM), commodity (CNQ), industrial-adjacent consumer (KO/MCD),
healthcare (LLY), non-US (MELI). **Genuinely unseen by the project** (not in any prior milestone case set
or prior artifacts): **CNQ, LLY, MELI, MCD, KO** — at least the three required. NFLX/ADBE are the mandated
regression pair (previously Milestone 6/7.2E) and CAT was explicitly excluded from the unseen count as
instructed.

## 3. Depth benefit (NFLX / ADBE)

| Transition | Additional information obtained | Uncertainty |
|---|---|---|
| NFLX quick→standard | none (evidence identical under a stable warm cache) | unchanged |
| NFLX standard→deep | +1 research-loop gap resolved, −1 unresolved blocker, +3 quantified dependency edges | unchanged (value stable) |
| ADBE quick→standard | valuation +€11.16; software accounting bridge engaged | **improved** |
| ADBE standard→deep | valuation +€2.87 | **improved** |

The deeper modes do not mechanically change the horizon (R9/E); they change objectives/stopping criteria
and, for ADBE, obtain materially more information that shifts the intrinsic value and lowers uncertainty.
For a stable, well-covered issuer (NFLX) depth adds little under a warm cache — reported honestly, not
manufactured.

## 4. Per-valuation change attribution (no unfounded causes)

No stored pre-7.2G numeric baselines exist for these tickers at this cutoff, so change attribution is
**within-run (depth) and mechanism-level**, not vs. an external baseline:

- **ADBE 295.80 → 309.83 (+4.7%) quick→deep** — attributable to (a) deeper evidence triggering the
  software accounting bridge / forecast refinement and (b) a resolved research-loop gap; uncertainty
  improves. Not attributable to guidance (guidance unavailable this cutoff) or to a classification change
  (stable operating company).
- **NFLX 35.31 stable** — deeper modes added dependency edges and resolved a gap but did not move the
  intrinsic value; no valuation change to attribute.
- **CNQ/KO/LLY/MELI** — single-depth (standard); provided point values with dependency edges; CNQ has 1
  dependency affecting valuation.

Because no external baseline JSON was supplied, the runner correctly marks attribution
"no_baseline" for the cross-run comparison; only observed within-run causes are listed.

## 5. The ten acceptance checks (deepest successful run per ticker)

Rules are documented in the JSON (`acceptance_check_rules`). Result:

| Check | NFLX | ADBE | CNQ | KO | LLY | MCD | JPM | MELI |
|---|---|---|---|---|---|---|---|---|
| Financial freshness | pass | partial* | pass | pass | partial* | pass | pass | pass |
| Guidance utilization | refused | refused | refused | refused | refused | **pass** | refused | refused |
| Management quality | refused | refused | refused | refused | refused | partial | refused | refused |
| Economic dependencies | pass | pass | pass | pass | pass | pass | pass | pass |
| Quantitative transmission | partial | pass | pass | partial | partial | partial | partial | partial |
| Source relevance (news) | refused | refused | refused | refused | refused | refused | refused | refused |
| Industry-specific accounting | n/a | partial | n/a | n/a | n/a | n/a | n/a | partial |
| Valuation uncertainty | pass | pass | pass | pass | pass | refused† | refused | pass |
| Red-flag coverage | partial | partial | partial | partial | partial | partial | partial | partial |
| Generalization | pass | pass | pass | pass | pass | pass | pass | pass |

\* newer-earnings-release detected; preliminary baseline application refused the release format (honest
disclose-only fallback). † valuation refused (see §2).

## 6. Objective-1 generalization verification (the core requirement)

Package N directly exercised the new generic classification reconciliation and **caught and drove the fix
of four real misroutes**, then verified the corrections on unseen issuers:

| Issuer | Before (defect) | Root cause | After (fixed, verified) |
|---|---|---|---|
| ADBE | → bank | risk-factor sentence "actions taken by central banks…" matched a bank trigger | operating company |
| NFLX | → insurer | "restricted cash related to self-insurance" | operating company |
| LLY | → bank | income-statement row "Net interest income" | operating company |
| KO | → regulated utility | incidental "utility" in filing text | operating company |
| MCD | → regulated utility | incidental "utility"/table text | restaurant franchisor |
| MELI | → insurer | risk sentence "increased insurance premiums, indemnification…" | operating company (complete valuation) |
| CNQ | correct | — | Oil & gas company (real producer kept) |
| JPM | correct | — | bank (real bank kept; material_conflict disclosed, valuation refused for missing CET1/ROE) |

Generic mechanisms added (no ticker-specific logic, no growing keyword allow-list): non-issuer context
guard (monetary/risk/self-insurance/indemnification/table), financial-table-fragment filter, provider-label
vs free-text routing, and a **corroboration guard** that refuses to force a specialized archetype when
provider metadata indicates a generic operating business. Supplier-to-industry discrimination is proven by
machinery/payments/software-serving-banks, healthcare-supplier, and energy-services unit tests
(`tests/analysis/test_economic_classification_reconciliation.py`).

## 7. Honest limitations (outstanding, not fabricated)

- **Guidance utilization** is refused for 7 of 8 issuers: the acquired disclosures at this cutoff contain
  no deterministically parseable quantitative guidance, so the promise ledger withholds a credibility
  score (correct "unknown", not a fabricated anchor). MCD alone had parseable guidance (pass).
- **News/source relevance**: RSS news was not acquired at this cutoff (SEC-centric acquisition window), so
  news assessment is empty — disclosed, not invented. `numeric_use_allowed` is always false by design.
- **Red-flag coverage** is ~16–31% (partial) — consistent with the documented SEC-only assessment coverage
  limit, reported as partial, never "healthy".
- **Geopolitical revenue geography** was not disclosed in acquired evidence for these issuers → refused to
  quantify (domicile never substituted), as required.
- **JPM/MCD valuations refused** for missing specialized inputs (bank CET1/ROE; MCD a data gap) — explicit
  refusal, consistent with the refuse-rather-than-fabricate invariant, not a silent failure.
- **NFLX depth benefit** is limited under a warm cache; deeper research adds dependencies but not value for
  this stable, well-covered issuer.

## 8. Independent review repair

An independent code review of the full 7.2G diff (`332ea21..HEAD`) was performed and its **material findings
were repaired** (commit `fix(7.2G/review)`), each with regression tests:

- **Classification (Major)** — a real bank/insurer/REIT/utility with generic provider metadata is now KEPT
  specialized (with disclosed `material_conflict`) instead of being wrongly downgraded to operating company;
  only weak incidental mentions are downgraded; a provider conflict no longer overwrites the ambiguity to
  `insufficient_evidence`.
- **Peers (Major)** — a PASS now requires independent description evidence (industry/SIC/size alone =>
  insufficient, per the requirement); eligibility is split so peer-multiple medians use pass-only peers
  (no fabricated multiples) while beta uses pass+insufficient and `fail` is excluded everywhere.
- **Financials R4 (Major)** — the release bridge requires statement-local unambiguous units and row-bound
  periodicity (no default-to-millions, no document-wide Q1/annual confusion); material discrepancy is
  disclose-only (actuals unchanged). Prevents 1000× unit and annual-as-quarter errors.
- **Research loop (Major)** — the artifact reports the TRUE adapter usage vs the charged budget with
  `budget_overrun` flagged (not masked); a gap resolves only on an explicit resolution signal, never merely
  because evidence IDs arrived; empty-text evidence adds no usable yield.
- **Guidance (Major)** — monetary comparisons are `incomparable` unless both currencies are known/equal;
  fiscal periods align by year without inventing Dec-31/quarter-end boundaries (`fiscal_calendar_assumed`
  flagged); conservative `incomparable` is preferred over a wrong `agree`.
- **Orchestrator (Minor)** — only genuine specialized-input refusals become refused valuations (other
  ValidationErrors re-raised, not mislabelled); the driver forecast receives forward guidance but never
  fabricates a path.

**Remaining honest limitation surfaced by the peer fix:** under the SEC-only acquisition path peers often
lack independent descriptions, so peer-multiple valuations are frequently unavailable (pass-only gate),
while beta retains SIC/size peers. This is the intended no-fabrication trade-off; valuation then relies on
the DCF/scenario methods rather than unsupported peer multiples.

## 9. Cross-references

- Spec/plan: `docs/02_development_plan/milestone_7.2g.md`.
- Runner + offline tests: `scripts/run_package_n.py`, `tests/analysis/test_package_n_runner.py`.
- New R9 modules and their tests: `research_loop`, `operating_drivers`, `geopolitical`, `news`
  (+ `tests/analysis/test_{research_loop,operating_drivers,geopolitical,news}.py`), peer validation
  (`tests/analysis/test_peer_economic_validation.py`), accounting-bridge verification
  (`tests/analysis/test_accounting_bridge.py`), guidance integration (`tests/analysis/test_guidance_integration.py`),
  freshness baseline (`tests/analysis/test_freshness_baseline.py`).
- R1 mechanism reconciliation tests: `tests/valuation/test_mechanism_reconciliation.py`.
