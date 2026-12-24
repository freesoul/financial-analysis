# Milestone 7.2G.1 — acceptance discrepancy root-cause analysis

Base commit inspected: `61c76dfe`. Start of 7.2G.1 work. This document traces each discrepancy reported
by the independent review of the Package N artifacts to the actual production `analyze_ticker` result
(re-run live at `--as-of 2026-12-20`, shared warm cache), so that fixes target causes, not the summary.

The committed JSON was verified to be a **faithful** compact extraction of the production result (the
production fields genuinely hold zero/none), i.e. the defects are **real analytical defects**, not
runner extraction bugs and not stale artifacts.

## Root-cause table

| # | Observed discrepancy | Verification against production result | Root cause (file:function) | Class |
|---|---|---|---|---|
| 1 | ADBE accounting bridge archetype flips streaming→software→streaming across depths; `applies_to_forecast=false` everywhere | `research.business_model.classification` varies by depth; bridge derives its archetype from that free-text string + industry | `analysis/accounting.py:assess_accounting_bridge` keyed on volatile free-text business-model string, which is driven by the depth-dependent AI `business_model` payload (`analysis/research.py:269` `classify_business(... ai_business_payload=ai_outputs["business_model"])`) | classification/accounting inconsistency |
| 2 | NFLX loses streaming classification / bridge=general at deep; `research.business_model="consumer goods business"` at deep but standalone `classify_business`→"media and content business" | AI `business_model` payload overrides the deterministic revenue-model classification with "consumer goods business" | same as #1: AI free-text overrides deterministic business model; no canonical taxonomy; depth-dependent. | classification inconsistency |
| 3 | `operating_drivers.pair_count=0` for all 8 companies; NFLX 0 drivers | 108 evidence records incl. 13 subscriber/membership excerpts, but **0 numeric subscriber/subscribers/memberships values** are present; the 10-K excerpts do not contain the membership tables (Netflix discloses members in 8-K shareholder letters) | (a) numeric KPI acquisition gap: earnings-release excerpts captured contain guidance prose but not the KPI tables; (b) `analysis/operating_drivers.py` requires a reconciled volume×price numeric pair and returns 0 drivers (not even qualitative) when only prose is present | acquisition + driver extraction |
| 4 | Guidance `available=false` for 7/8; NFLX 0 commitments despite 5 earnings-release excerpts + 16 guidance excerpts | `redflags/promise_ledger.disclosures_from_records` sets `published=None` (records only carry `metadata.published=None`, not `published_at/filed`); and `extract_commitments` cues do not recognize "operating income growth of 20%+" or "margin guidance" (only literal "operating margin") | `promise_ledger.disclosures_from_records` (no publication date → point-in-time drop) + too-narrow `GUIDANCE_CUES`/patterns; earnings-release excerpt metadata lacks period/published | guidance acquisition/parse |
| 5 | `management_quality=unknown` for all (even MCD with guidance available) | management quality is `None`/unknown because <3 evaluated commitments (no ledger history) | downstream of #4 (no commitments ⇒ no track record). Distinguishing "unavailable" vs "observed" is handled but there is nothing observed because #4. | guidance downstream |
| 6 | `geopolitical.exposure_count=0` all; refusals say "revenue geography unknown" | NFLX filings do disclose geographic revenue split (US/Canada, EMEA, LatAm, APAC) and Netflix is exposed to EU regulation/content quotas; acquisition excerpts did not include the geography split or dated regulatory events | `analysis/geopolitical.py` extracts only literal "X% of revenue" patterns from the excerpts present; the split lives in segment notes not captured; no active acquisition of regulatory events; news not acquired | geopolitical acquisition/extraction |
| 7 | news/source_relevance refused all | no `news_headline` evidence acquired; `news_and_material_developments.items` empty; RSS not fetched at this cutoff | news acquisition not wired into the analyze path at depth (dependencies research RSS not reached / unavailable); `analysis/news.py` has nothing to assess | news acquisition |
| 8 | Netflix deep research stops `voi_below_materiality` with 2 unresolved blockers while guidance/drivers/geo/news missing | `research_loop` gives unquantified material gaps `impact=None` ⇒ VOI=None ⇒ not eligible unless `decision_blocker`; but the analysis already has material open questions that are under-weighted | `analysis/research_loop.py` (VOI=materials×uncertainty×resolvability with impact=None ⇒ negligible); and orchestrator adapters are offline no-ops (no live acquisition from the loop) | research stopping / VOI |
| 9 | 6/8 companies have `dependencies.affecting_valuation=0`; only ADBE & CNQ have 1 | `dependencies` coverage reports quantified edges but `dependencies_affecting_valuation` counts only compiled-active edges reaching valuation; most edges stay qualitative/assumption-range without a quantified coefficient | dependency estimation hierarchy breadth (A–D rarely attempted) + transmission gating; needs disclosed/derived/empirical/assumption classification and transmission demonstration | dependency transmission |
| 10 | Markdown attributes ADBE valuation improvement to the software accounting bridge though JSON says not applied | MD assembled from `attribution[]`/`depth_benefit` heuristics that list causes; ADBE bridge not applied, so attribution is wrong | `scripts/run_package_n.py` attribution text is heuristic and can name a non-applied cause; must derive from actual applied flags | acceptance methodology |
| 11 | MD vs JSON generalization disagree for JPM/MCD | MD and JSON accept/refuse computed by different code paths / labels | `scripts/run_package_n.py` generalization check passes on "numerical value exists" in one path; MD rendering vs JSON field mismatch | acceptance methodology |
| 12 | "Generalization passes when any numeric base value exists" | runner `acceptance_checks` generalization = pass on success+value | `scripts/run_package_n.py:generalization` too weak | acceptance methodology |

## Summary of the true defects to fix (in dependency order)

1. **Canonical classification/business-model/accounting consistency** (#1, #2): one canonical business
   archetype shared by classifier, business-model, accounting bridge and template selection; depth and AI
   free-text may not arbitrarily change it; changes require new material evidence + explanation.
2. **Operating-driver acquisition + extraction** (#3): acquire numeric KPI tables (members, ARPU, volume,
   price, ARR/RPO, comparable sales, NIM, production/reserves) from filings/earnings releases; extract with
   periods/units; build drivers even when only qualitative (record partial), reconcile to statements.
3. **Guidance acquisition/parse/route** (#4, #5): carry publication date/period on earnings/6-K excerpts;
   broaden extracted metrics (operating-income growth, margin ranges); populate ledger; expose
   unavailable-vs-observed management quality.
4. **Geopolitical + news acquisition & assessment** (#6, #7): acquire geographic splits and dated regulatory
   events; run bounded news verification; record attempted sources/errors.
5. **Research-loop VOI & iterative acquisition** (#8): absence of a coefficient is not immateriality; use
   sensitivity/break-even to bound potential impact; bounded live acquisition routes; explicit agenda.
6. **Dependency transmission quality** (#9): classify disclosed/derived/empirical/peer/assumption/qualitative;
   report discovered→supported→quantified→activated→statements→valuation; demonstrate on price/volume cases.
7. **Accounting bridge verification** (#1/#12 accounting): counterfactual FCFF + intrinsic for NFLX content and
   ADBE software via the canonical archetype.
8. **Acceptance methodology** (#10, #11, #12): multidimensional acceptance, MD/JSON agreement assertion,
   attribution from applied flags, blind holdout.
