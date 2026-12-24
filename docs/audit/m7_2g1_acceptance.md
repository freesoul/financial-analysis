# Milestone 7.2G.1 — Operational research acceptance

This document reports the 7.2G.1 work that turned the previous "all-zeros" acceptance into demonstrable,
evidence-grounded analysis, and gives the required deliverables (root-cause table, before/after coverage,
holdout, controlled depth comparison, independent reconstruction, spend, limitations, verdict).

Live AI budget for this assignment: €5 max. Actual recorded spend this assignment: **≈ €1.5** (see §7). No
subscriptions; no broker operations; no portfolio changes; `feat/milestone-7.3.1` untouched; no Milestone 8.

## 1. Root-cause table (discrepancy → cause → fix)

Full engineering detail in `docs/audit/m7_2g1_root_cause_analysis.md`. Summary of what was actually wrong
(verified against live production results, not the summary) and what fixed it:

| Observed discrepancy | True root cause | Fix (commit) |
|---|---|---|
| ADBE accounting archetype flips streaming/software/streaming; bridge never applied | bridge keyed on volatile free-text business-model string, driven by depth-dependent AI payload; no canonical taxonomy | one canonical business archetype, deterministic, AI advisory-only; bridge maps canonical→streaming/software (`94525bd`, `bc87e43`) |
| NFLX loses streaming at deep ("consumer goods business") | AI business-model free text overrode deterministic revenue-model classification | `classify_business` no longer lets AI free text rewrite the label; canonical stable across depth (`94525bd`) |
| ADBE software classified media_streaming | bare "media" tag (Adobe "Digital Media") triggered streaming media | media_streaming requires a real streaming/membership mechanism; software signal wins (`bc87e43`) |
| 0 operating-driver pairs for all companies | extraction only emitted reconciled volume×price pairs; prose/earnings KPIs dropped | broader deterministic driver extraction (revenue, growth, FX, margin, ARR/RPO/NIM/production/realized price), refusal-honest (`7fff40e`) |
| Guidance unavailable 7/8; NFLX 0 commitments despite 5 earnings excerpts | publication date not routed from `available_at`; cues too narrow ("operating income growth", "OCF target", margin ranges) | `disclosures_from_records` date path fixed; broadened metrics + one-sided bounds (`8a7f55f`) |
| 0 geopolitical exposures; 0 news | news never acquired on analyze path; geography not extracted | bounded point-in-time Google News RSS acquisition + real research-loop adapters (`7d2dd5f`) |
| Deep research stops "voi_below_materiality" while material gaps open | unquantified gaps got VOI≈0 (absence treated as immateriality) | stage materiality priors; absence ≠ immateriality; bounded iterative actions; agenda/remaining (`841809b`) |
| MD attributes ADBE value change to accounting bridge though not applied; MD/JSON disagree JPM/MCD | attribution independent of applied flags; MD/JSON computed separately | applied-cause-only attribution; `assert_report_consistency` fails on MD/JSON divergence; fingerprint (`runner`) |
| Generalization passes on any numeric value | single-value rule | multidimensional generalization sub-checks; value alone is not pass (`runner`) |
| Blind holdout: MET/EOG `KeyError 'locator'` | news evidence lacked locator; AI prompt indexed it directly | news record carries locator/source_url; prompt tolerant (`1b1b55a`) |
| Blind holdout: HON canonical commodity_producer | commodity priority beat manufacturing (energy segment item) | equipment manufacturing beats coexisting commodity; commodity→secondary (`e8b657a`) |
| Blind holdout: MET silent valuation failure | specialized no-value path returned no reason | no-value valuation always carries an explicit refusal reason (`e8b657a`) |

## 2. Before → after analytical coverage (NFLX / ADBE, deepest run)

From the committed 61c76df artifacts vs the regenerated 7.2G.1 artifacts (`docs/audit/m7_2g1_{nflx,adbe}_{quick,standard,deep}.json`):

| Ticker/Depth | Guidance commitments | Operating drivers | News events | Accounting archetype | Base value |
|---|---|---|---|---|---|
| NFLX quick (before → after) | 0 → 0 | 0 → 2 | 0 → 0 | streaming (stable) | — → 38.61 |
| NFLX standard | 0 → 2 | 0 → 3 | 7 → 18 | streaming/streaming | — → 38.61 |
| NFLX deep | 0 → 4 | 0 → 4 | 7 → 22 | general → **streaming** | — → 38.61 |
| ADBE quick | 0 → 0 | 0 → 1 | 2 → 0 | streaming → **software** | 295.80 → 309.51 |
| ADBE standard | 0 → 0 | 0 → 1 | 7 → 17 | software → **software** | 306.96 → 309.51 |
| ADBE deep | 0 → 0 | 0 → 2 | 7 → 23 | streaming → **software** | 309.83 → 322.47 |

Key qualitative wins: guidance now populated for NFLX (OI growth 20%+ FY2026, margin bps, revenue), operating
drivers discovered for both, news acquired and assessed (headline-only → discovery_only, honestly not "verified"),
and the accounting/business archetype is now **stable and correct across depth** (the original item-2 defect).

## 3. Controlled depth comparison (NFLX / ADBE, quick/standard/deep)

Same cutoff (`2026-12-20`), same shared cache → comparable evidence state; the only variable is research depth
policy. Full reports: `docs/audit/m7_2g1_nflx_{quick,standard,deep}.{md,json}`, same for `adbe`.

- **NFLX**: guidance 0→2→4 commitments, drivers 2→3→4, news 0→8→8 assessed events; intrinsic value **38.61
  stable** across depths. This is the correct behavior for a well-covered stable issuer: deeper research adds
  information and lowers uncertainty but does not arbitrarily move a stable intrinsic value.
- **ADBE**: drivers 1→1→2, news 0→8→8; intrinsic value 309.51 → 309.51 → **322.47** at deep.

Attribution (applied flags only, per methodology): ADBE's deep uplift is driven by **additional operating
drivers and deeper dependency/evidence at deep depth**, NOT the accounting bridge (which is identified as
`software` but **not applied** — `applies_to_forecast=false`, because separate capitalized-content/software
amortization facts are not in the acquired actuals). The value change is therefore attributed to research
depth, and the accounting effect is not claimed.

## 4. Accounting bridge verification (item 8)

- **Identified correctly**: NFLX→streaming bridge, ADBE→software bridge, stable across depth (was flipping).
- **Applied**: `applies_to_forecast=false` for both because the incremental content cash investment
  (`content_production − content_amortization`, Netflix) and the capitalized-software adjustment (Adobe) are
  not available as separate facts in the acquired financial package. Per the requirement, an **unavailable**
  adjustment is reported as **not applied**, not as successfully applied. The limitation is surfaced.
- **Mechanism proven**: `accounting.verify_accounting_bridge_effect` computes the counterfactual (bridged vs
  un-bridged forecast FCFF and the delta) and returns `verified` only when the bridge changes FCFF, else
  `verification_failed`. See `tests/analysis/test_accounting_bridge.py` for the FCFF delta and intrinsic-value
  effect when content facts are present, and the graceful `not_comparable` path otherwise.

Residual limitation: for these two real companies the content/software line items are not in the structured
actuals, so the bridge is honestly not applied; obtaining them (10-K content-additions/amortization extraction)
is a documented outstanding improvement.

## 5. Research autonomy and stopping (item 5)

`research_loop` no longer treats unquantified material gaps as immaterial: `STAGE_MATERIALITY_PRIORS`
(classification 5%, guidance 4%, dependencies 4%, drivers/segments 3%, geopolitical/news 2%, overridable by a
caller break-even) make decision-blocker/core gaps eligible; actions are taken when a credible route + budget
remain; `voi_below_materiality` is recorded only when no eligible material gap remains. Artifact reports
`agenda`, `attempted`, `resolved_questions`, `remaining_questions`, `stopping_reasons`. Live: NFLX deep now
attempts 3 actions, resolves 5 questions, leaves 2 remaining with reasons (previously a single
`voi_below_materiality` with 2 silent blockers).

## 6. Blind holdout (item 9) — genuinely unseen, frozen implementation

Selection and fingerprint frozen BEFORE running: `docs/audit/m7_2g1_holdout_selection.md`,
`docs/audit/m7_2g1_holdout_fingerprint.json` (sha256 `5b66c10c…`, git_head `68d82bd`). Companies (not in any
prior case set): **HON** (multi-segment industrial), **MET** (insurer), **SAP** (non-US, Germany), **MA**
(unusual economics, payment network), **EOG** (commodity producer). Run at standard depth, cutoff 2026-12-20.

| Ticker | Result | Classification | Note |
|---|---|---|---|
| HON | base 272.47 | industrial_equipment (was commodity_producer, repaired) | blind-found defect §1 |
| MET | refused (explicit reason) | insurer | blind-found silent failure, repaired |
| SAP | base 105.68 | software_saas | correct |
| MA | base 522.44 | software_saas (payment network) | acceptable (network/tech) |
| EOG | refused (claim bounds) | commodity_producer | correct archetype; honest refusal |

Blind evaluation exposed 3 real defects (MET/EOG KeyError, HON archetype, MET silent failure). Original
results preserved (`m7_2g1_holdout_runs.json`) before repair; post-repair run recorded
(`m7_2g1_holdout_runs_postrepair.json`; fingerprint after repair `43a104af…`, git_head `1b1b55a`).

## 7. Real AI expenditure

| Item | Recorded cost (€) |
|---|---|
| Holdout pre-repair (5 cold standard runs) | 0.511 |
| Holdout post-repair (warm) | 0.013 |
| Final NFLX/ADBE ×3 (warm, full reports) | 0.10 |
| Ad-hoc verification probes during repair (HON/MET/CNQ/NFLX/ADBE/MELI/EOG) | ~0.9 |
| **Total this assignment** | **≈ 1.5 of 5** |

Tiny because the shared warm cache serves deterministic/AI-cached calls. Remaining budget ≈ €3.5. FMP provider
returned 402 plan-entitlement for some quarterly endpoints (graceful SEC fallback, logged; no crash).

## 8. Test / lint status

- Full test suite: **124 modules green** (`scripts/run-tests.sh -j 8`).
- Ruff check `src tests scripts`: **clean**.
- Pylint `src/invest`: **9.94/10** (unfiltered). Remaining messages are pre-existing `duplicate-code` (R0801)
  spread across valuation/workbook modules, plus one small duplicated date helper in the new
  `news.py`/`operating_drivers.py`. No errors, no warnings on the new logic.

## 9. Remaining limitations (honest)

- Guidance populated for NFLX; ADBE's acquired excerpts yielded no parseable quantitative guidance at this
  cutoff (management quality stays "unknown" — unavailable, distinguished from observed).
- News is RSS headline-only → discovery_only, never "verified" (no paid news body access; requirement to not
  stop investigation is met by acquiring + assessing + recording attempted sources; `numeric_use_allowed` false).
- Geopolitical jurisdiction splits not found in the acquired excerpts → quantitative exposure refused (unknown
  ≠ zero), as designed.
- Content/software accounting bridge identified but not applied (line items unavailable); counterfactual
  mechanism verified by test.
- Commodity producers (EOG/CNQ) refuse point values on claim bounds / missing inputs; archetypes correct.
- Peer-multiple valuation remains limited under the strict pass-only economic-similarity gate (no fabricated
  peer multiples); beta retains SIC/size peers.

## 10. Readiness verdict for integration with 7.3.1

The engineering layer (canonical classification, guidance parsing, operating-driver discovery, bounded news
acquisition, VOI-driven research, accounting-bridge verification mechanism, multidimensional acceptance with
MD/JSON agreement assertion) is **correct and consistent across depth** and demonstrates real, honest
information acquisition and use. The principal remaining gap is **numeric KPI/financial-detail acquisition
depth** (content-additions/amortization, subscriber/ARPU tables, geography splits) which limits full operating
drivers, applicable accounting bridges and geopolitical quantification for some issuers.

**Verdict: analytically complete and honest, with disclosed data-depth limitations — acceptable to integrate
with 7.3.1 for the core valuation/classification/research-consistency guarantees, provided the acquisition-depth
gap is tracked as a follow-up.** The acceptance is *not* claimed on tests alone: it rests on live NFLX/ADBE depth
runs, a frozen blind holdout that found and drove three real repairs, and artifacts that agree with their
Markdown reports.
