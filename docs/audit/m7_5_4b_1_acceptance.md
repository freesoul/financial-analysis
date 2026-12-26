# Milestone 7.5.4B.1 — acceptance

**Status:** complete with documented limitations. Offline deterministic verification on cached/frozen evidence; bounded live AI; no full live company analyses, no broker mutations, no private portfolio data sent to AI.

## Confirmed previous defects

The prior 7.5.4B acceptance defects were reproduced/confirmed: filing-header and routine-8-K false positives; ASML/SK Hynix article as material event; politician trade as material; Brent price observation as causal supply/demand event; unrelated Delta regulatory exemption; generic 18-month durations; empty profile fields; no real numerical event valuation; synthetic portfolio acceptance; no live AI-assisted event investigation; ordinary analysis consuming a reduced event summary.

## Actual corrections

- **Claim/source classification:** official rules with technical words like `guidance systems` and SEC exhibits with incidental `estimates/intends` are no longer downgraded; reported-result/concrete-action evidence takes precedence. SEC filing excerpts infer `sec_edgar`; company name stems match headlines; source aliases (`issuer_press_release`, `european_commission`) added.
- **Filing shells vs substantive evidence:** 8-K Item 2.02/exhibit-list shells, 6-K exhibit lists and generic press-release headers classify `document_publication` / `header_only_or_boilerplate_only`; substantive 8-K agreements and specific factual issuer releases verify primary; full-text substance is preserved through registry excerpt truncation.
- **Applicability/relevance:** generic product words (`systems`, `software`, `equipment`) never establish direct scope; FR 2026-25447 is contextual/relevant-but-immaterial for ASML; EIA supply disruption is `underlying_supply_demand_event` while FRED Brent stays `commodity_price_movement`; easing final rules are `enacted_regulation`; politician trade is irrelevant; relevance stopwords/context tightened.
- **Materiality:** neutral debt refinancing is relevant-but-immaterial; corporate announcements without value/magnitude or verified dependency become potential leads; body evidence (contract value/terms) now reaches materiality.
- **Live AI robustness:** production analyst token cap raised 2200→6000 after a reasoning-exhausted empty response; case 3 retried once successfully.
- **Benchmark integrity:** frozen labels unchanged; synthetic subject-ticker entity tags removed from documents that do not name the issuer; minimal public profiles supplied for defence evaluation context.

## Event-quality benchmark (WP15)

- 36 real cases: 8 previously-known false-positive regression cases kept separate + 28 unseen evaluation cases; labels frozen before evaluation (`2026-12-26T18:48:58Z`, SHA-256 `49c776c89294a6c31a256dd36beeec880566d5e407853c90bb19c83aa1ef4808`).
- **Regression split:** all 8 false positives rejected (0 event/material false positives; header verification 0).
- **Overall:** event identification P/R **1.00 / 0.90** (TP18 FP0 FN2 TN16); event-kind accuracy **0.85** (17/20); relevance accuracy **0.861** (31/36); substantive accuracy **1.00** (36/36); **0 header-verification violations; 0 unsupported quantitative/causal claims**; duplicate event rate **1.00**.
- **Materiality:** strict verified-material P/R **1.00 / 0.375** (TP3 FP0 FN5; 6 uncertain excluded). The five strict recall misses are discovery-only headlines; on substantive-supported labels P/R is **1.00 / 1.00 (n=9)** and discovery-only material leads surfaced as `potential_important_lead` **5/5 (1.00)** without claiming verified material.
- **Failures:** 15 entries across 8 cases (details in `m7_5_4b_1_event_quality.json`): discovery-only relevance/verification differences; 2 event-kind inference misses; 1 label ambiguity (EC funding allocation vs regulatory_proposal); duplicate merging not achieved for 3 discovery-only headline groups. Labels were not changed or lowered to meet targets.

## Case studies A–D (WP11/WP16)

- **A — Oil disruption / XOM & DAL:** EIA documented supply disruption, FRED price observation kept separate; analyst-chosen Brent scenarios through production dependencies and valuation engine: XOM +$5/bbl 12m **+$3.50b after-tax / +$0.7838 per share**; DAL same shock **+$859.6m fuel cost / -$0.8942 per share**; persistent 5y and -$10 normalization shown; terminal frozen. Independent reconstruction matched all 6 annual effects to **0.0** difference.
- **B — Semiconductor restrictions / ASML:** FR 2026-25447 effective 2026-12-15 covers helium refrigeration/Cryo-ECAD/resonator cavities/BSPD; ASML products have no overlap; event classified `effective_restriction`, verified primary, relevance `contextual`, materiality `relevant_but_immaterial`, applicability `geographic_exposure_without_direct_scope_match`; quantification refused.
- **C — Adobe:** management FY27 guidance midpoint $28.00b implies **5.10%** reported growth (~3.15% underlying after ~$520m/1.95% 53rd week) vs frozen independent **11.30%**; ~**$1,654m** year-1 gap; frozen model disagreement preserved; production `assess_event_thesis_change` reassesses a stated ~11.3% thesis to **`weakens_thesis`** with original thesis unchanged.
- **D — European defence:** Rheinmetall >EUR1b signed Bundeswehr artillery call-off (delivery by 2029, plants full), Leonardo sixth-minehunter addendum (value undisclosed), EC EUR61.2m grants (not company revenue), BAE source blocked/unused; beneficiary analysis evidence-grounded; quantitative valuation refused.

## Live AI investigations (WP6)

3 economically distinct cases completed within caps; **7 calls / EUR 0.075955** (cap EUR 3.00; reserve EUR 0.50 intact): ASML export rule refusal (2 calls, EUR 0.0166), Adobe guidance vs forecast preserving disagreement (2 calls, EUR 0.0180), European defence beneficiaries (3 calls incl. one bounded analyst retry, EUR 0.0414). Citations validated against supplied cached evidence; no fabricated ticker/product/quantitative claim accepted. Artifact: `docs/audit/m7_5_4b_1_live_ai_investigations.json`.

## Real private portfolio briefing (WP14)

Private report written to gitignored `.cache/audit/m7_5_4b_1_private_portfolio_briefing.md/.json` (read-only, 0 AI/HTTP calls); sanitized tracked summary: 122 lots, 87 resolved issuers incl. look-through (67 direct); processed **7 issuers / 9.8708% NAV**; unprocessed **60 / 84.4477%**; unavailable 0; genuinely unaffected 1 / 2.0636%; potential association weight **7.8072% NAV** (never an amount at risk); fund look-through partial top-holdings only (4/11 funds, 4.2993% of fund NAV), separated from direct exposure. No private holdings/amounts entered tracked docs or AI.

## Validation

- Targeted: **32 tests** (29 event-quality + 3 runtime integration), all pass.
- Full offline regression: **183 modules OK in 83.0 s** with 8 workers.
- Ruff check on 18 changed/new Python files: clean; format check: 18 files already formatted; unfiltered pylint changed production modules: **10.00/10**.
- Offline benchmark/case-study/portfolio builds and live-AI dry-run pass with zero network/AI; caches and private reports preserved/gitignored.
- Residual follow-ups: strict all-label material recall due discovery-only labels (substantive-supported P/R 1.00; lead recall 1.00), duplicate merge rate 1.0, case-study noted token/timeline/customer-factor noise, portfolio coverage 84.45% unprocessed. See `m7_5_4b_1_acceptance.json` for complete structured limitations.

## Deliverables

`docs/audit/m7_5_4b_1_acceptance.md/.json`, `m7_5_4b_1_case_studies.md` (+`.json`), `m7_5_4b_1_event_quality.json` (+ benchmark JSON/builder), `m7_5_4b_1_live_ai_investigations.json` (+ script), `m7_5_4b_1_portfolio_sanitized.md/.json` (+ builder/private gitignored report), `m7_5_4b_1_component_testing.md`, updated `m7_5_2_component_testing_guide.md` and `PROGRESS.md`.
