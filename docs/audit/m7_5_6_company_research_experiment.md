# Milestone 7.5.6 — Company-research conversion experiment

## Design and frozen cohort

The experiment converts statements-only issuers into full company research using the ordinary
production `invest analyze` pipeline (acquisition → evidence grounding → research roles →
operating drivers/independent forecast → guidance reconciliation → peers → economic/adversarial
validation → valuation → eligibility). No parallel analysis framework or manual JSON assembly is
used for company analysis; the audit runner (`docs/audit/m7_5_6_cohort.py`) only invokes the CLI,
enforces the budget ledger, records costs/timings and persists the produced documents for
offline portfolio replay.

The 12-issuer cohort was frozen before any live AI execution on
2026-12-26T20:45:00+00:00 at analytical cutoff 2026-12-26T19:20:00Z (private freeze:
`.cache/rebuild/portfolio/m7_5_6/cohort.json`). It covers
12.99% of research-eligible NAV
and 44.2% of statements-only NAV,
prioritizing materiality, cached-evidence completeness, sector/business-model/jurisdiction
diversity, specialised archetypes and evidence recovery potential.

| Issuer | Ticker | Sector/business | Baseline reconciliation grade | Cached bodies at freeze | Selection rationale |
|---|---|---|---:|---:|---|
| Coca-Cola | KO | consumer_staples | None | 94 | Mature global beverage franchise with concentrate/finished-product mix, bottler network, FX and dividend policy; mature dividend payer and pricing-power test. |
| McDonald's | MCD | consumer_discretionary | D | 102 | Franchise-heavy restaurant model with royalty/rent mix, refranchising and buybacks; mature dividend payer with high ROIC. |
| MLB1 | MELI | consumer_discretionary_tech | D | 168 | Latin American e-commerce and fintech growth company; multiple jurisdictions, credit book and marketing reinvestment. |
| NOV | NOV | energy_equipment | D | 87 | Oilfield equipment and technology cyclical; capital spending exposure and backlog conversion. |
| AE9 | AEM | materials_mining | None | 84 | Canadian gold miner with multi-jurisdiction mines; commodity price, reserves and AISC cost drivers. |
| RACE | RACE | consumer_discretionary_luxury | D | 181 | Ferrari luxury automotive manufacturer with brand pricing, order book and exclusivity; non-US IFRS/ESEF-style disclosure. |
| TSFA | TSM | information_technology | E | 42 | TSMC semiconductor foundry with advanced-node capacity, capex intensity and geopolitical concentration; non-US Taiwanese issuer. |
| MC | MC | financials_advisory | D | 81 | Moelis & Co investment-bank advisory; revenue follows M&A cycles, compensation ratio drives margins, capital-light balance sheet. |
| VICI Properties Inc | VICI | real_estate | D | 11 | Net-lease experiential real estate REIT with long-duration leases and tenant concentration; specialized REIT methodology. |
| Realty Income Corp | O | real_estate | D | 188 | Net-lease retail REIT with monthly dividends and acquisitions funded by equity/debt; specialized real-estate model. |
| UNH | UNH | health_care_insurance | D | 88 | US managed-care insurer with medical-loss ratio, reserves and policy/regulatory risk; complex accounting and claims. |
| DG | DG | consumer_staples_discount | D | 85 | Discount retailer with consumables mix, shrink/inventory and store growth pressures. |

## Checkpoints and guardrails

- **Checkpoint B (deterministic recovery, €0 AI):** production claim/classification/return
  recovery on cached evidence; validated by offline portfolio rebuild and tests.
- **Checkpoint C (targeted free acquisition, €0 AI):** production deterministic pipeline
  (`ScriptedAI`, zero paid calls) and free SEC/FRED/public routes warm the shared cache before
  paid inference. Cache additions are recorded from the frozen pre-experiment inventory
  (`.cache/rebuild/portfolio/m7_5_6/baseline_cohort_cache_inventory.json`); no paid AI is used
  and no cached audit artifacts are deleted or rewritten.
- **Checkpoint D (pilot two issuers, budget cap €0.75 cumulative):** ordinary live `invest
  analyze` for two frozen-cohort issuers; review generated reports/evidence, fix systemic
  production defects before expansion.
- **Checkpoint E (expanded cohort, budget cap €3.00 cumulative):** convert the remaining frozen
  cohort in bounded runs, respecting the shared €5.00 milestone cap and pausing if the marginal
  information value falls below material cost.
- **Checkpoint F (targeted investigation):** any additional paid call must answer a concrete
  remaining uncertainty after offline/deterministic validation; no autonomous rerun loops.
- **Checkpoint G (final offline integration):** rebuild the integrated portfolio report and
  private dossier from the new research documents with `INVEST_OFFLINE=1` and zero AI calls.

AI budget is tracked incrementally from the persistent usage ledger
(`.cache/rebuild/portfolio/m7_5_6/ai_budget.json`, `cohort_runs.json`); only public company
information is transmitted to providers; portfolio weights/lots/balances/credentials never enter
AI prompts. Run outputs, token usage and costs are recorded per run.

## Preflight and free acquisition

Checkpoint C used the production deterministic pipeline with `ScriptedAI` (zero paid AI calls) to
warm the frozen cohort's shared evidence caches via free public routes. Free/deterministic
preflight succeeded for all 12 cohort issuers (no paid calls); recorded cache-file additions from
the preflight batch for nine non-rerun tickers were: AEM 230, DG 202, MC 242, NOV 238, O 182,
RACE 168, TSM 236, UNH 200, VICI 384; earlier pilot preflights added KO 135, VICI 192 and MCD 94
files, and MELI preflight added ~196 files. From the pre-experiment inventory to the final state,
cache files grew for every issuer (e.g. VICI 25→415, TSM 87→333, NOV 177→423, AEM 172→410,
RACE 365→553, MELI 339→551, UNH 179→381, DG 173→383, O 379→563, KO 192→462, MCD 207→443,
MC 165→425), including guidance releases, additional filings/companyfacts, peer financials,
market/FX and event evidence. No cached audit artifact was deleted or rewritten; the frozen
baseline copies remain under `.cache/rebuild/portfolio/m7_5_6/baseline/`.

Primary SEC earnings-release guidance evidence was acquired for all 11 converted issuers:
guidance evidence records (commitments in parentheses): KO 9 (29), MCD 10 (16), NOV 21 (39),
TSM 1 (6), MELI 3 (6), AEM 5 (15), VICI 16 (23), RACE 4 (10), O 11 (32), UNH 11 (29), DG 6 (18);
total 97 evidence records / 223 structured commitments. This materially improved the primary
evidence base before paid inference (e.g. MCD/MELI/TSM gained guidance evidence that the
statements-only cache lacked; KO's guidance evidence count rose from 1 commitment in the initial
pilot to 29 structured commitments after production guidance acquisition was integrated).
Quantified economic dependencies compiled for all 11 converted issuers (21 quantified edges
across their dependency graphs; 3–6 dependency concerns each), and every converted issuer now
has an independent operating forecast artefact (historical revenue trend or better) plus
peer/market context. The 11 new full-research documents are 11 of the 21 total full-research
documents; MC failed before producing a document because cached statements lacked revenue and
operating income, and that evidence gap is recorded rather than fabricated.

## Live conversions, review and remaining blockers

The frozen cohort was converted with ordinary production `invest analyze --research-depth
standard` runs at cutoff `2026-12-26T19:20:00Z`. The runner (`docs/audit/m7_5_6_cohort.py`)
recorded per-run command, output hash, token usage, cost and timing; results were persisted under
`.cache/reports/research/<ticker>.json` and the ticker analysis cache for offline replay. The
live set comprises 13 attempts for 12 issuers (one KO rerun after classification fixes):

| Ticker | Status | Cost (€, wrapper) | Elapsed s | Calls | Evidence/commitments | Deps (quantified) | Effective classification (after revalidation) | Publication |
|---|---|---:|---:|---:|---:|---:|---|---|
| KO | complete | 0.1411 (rerun 0.0096) | 199.5 (54.8) | 13 | 9 / 29 | 4 (2) | branded consumer staples business | publishable |
| MCD | complete | 0.1395 | 191.5 | 13 | 10 / 16 | 3 (1) | restaurant and franchise business | publishable |
| MELI | conditional_valuation | 0.1478 | 200.8 | 13 | 3 / 6 | 3 (1) | retail and consumer distribution business | withheld (claims/peers/quality) |
| NOV | conditional_valuation | 0.1764 | 255.5 | 14 | 21 / 39 | 6 (4) | industrial manufacturer | withheld (valuation/economic validation) |
| AEM | conditional_valuation | 0.1657 | 212.4 | 14 | 5 / 15 | 4 (2) | mining and natural resources extraction business | withheld (claims/economic validation) |
| RACE | conditional_valuation | 0.1458 | 207.0 | 14 | 4 / 10 | 3 (1) | industrial manufacturer | withheld (claims/reconciliation) |
| TSM | conditional_valuation | 0.1409 | 185.6 | 13 | 1 / 6 | 3 (1) | semiconductor and chip technology business | withheld (claims/economic validation) |
| VICI | conditional_valuation | 0.1583 | 204.7 | 13 | 16 / 23 | 4 (2) | real estate investment trust | withheld (REIT AFFO/NOI assumptions missing) |
| O | partial (usable) | 0.1578 | 206.7 | 14 | 11 / 32 | 3 (2) | real estate investment trust | withheld (claims/REIT assumptions) |
| UNH | partial (usable) | 0.1452 | 211.6 | 13 | 11 / 29 | 6 (4) | healthcare services or provider business (canonical managed care) | withheld (insurer normalized ROE/growth missing) |
| DG | conditional_valuation | 0.1362 | 196.2 | 13 | 6 / 18 | 3 (1) | retail and consumer distribution business | withheld (claims/quality) |
| MC | failed (exit 2) | 0.1440 | 105.6 | — | — | — | no document | not assessed — cached statements lack revenue/operating income |

Notes: MELI's live raw document initially carried a media label and O a consumer-staples label;
the production reconciliation layer corrected both to the effective labels above (company
reports were regenerated offline from the effective documents). O and UNH returned partial CLI
status after valuation refusal but produced usable full research documents; the runner/adoption
logic persisted those production results. MC's failure was a generic-analysis refusal because
the cached financial package lacked revenue/operating income; the run cost is reported and the
gap is explicit. All 11 successful conversions include company-specific disclosed evidence,
research-role sections, guidance reconciliation artefacts, peers, dependencies and an independent
operating-forecast artefact. Publication decisions are governed by the existing safeguards;
only KO and MCD cleared the publication gate among new conversions, joining the 10 publishable
cached full-research documents for 12 publishable valuations (50.34% of research-eligible NAV).
Allocation eligibility remains 0; every issuer still carries separate risk/manual-review,
claims, peer or model-uncertainty blockers with structured minimum additional evidence.

Total incremental ledger spend for the milestone is **€1.7293** (persistent usage ledger 3.9411→
5.6704); wrapper-estimated per-run costs sum to €1.8085 (small estimation-vs-ledger differences).
Only public issuer information was sent to providers; portfolio weights, lots, balances and
credentials never entered prompts. Full timings/cost/value analysis is in
`m7_5_6_cost_benefit.md`; report-quality reading is in `m7_5_6_financial_quality.md` and
`m7_5_6_report_reading_part*.md`.

## Economic dependencies, macro and sector context (WP11)

Production dependency research is retained for all 21 full-research issuers: 21 issuers have
quantified economic dependencies (65.2% of research-eligible NAV), up from 10 baseline issuers
(46.3%). The 11 converted companies contribute 21 quantified edges (3–6 dependency concerns each;
examples KO 4 concerns/2 quantified, MCD 3/1, NOV 6/4, UNH 6/4, AMZN-style third-party exposures
retained qualitatively where not quantifiable). Opposing and offsetting exposures remain in the
same dependency graph (e.g. input-cost versus pricing pass-through; demand exposure versus
currency translation), each with explicit mechanism/transmission/financial-line and evidence
links; qualitative mechanisms are preserved without fabricated numerical effects and are not
double-counted with the operating forecast, macro overlay or discount rate.

Macro/industry evidence was refreshed through existing free public providers at one analytical
cutoff: ALFRED point-in-time FRED observations (vintage as of cutoff) for the full production
series set including sector operating indicators, with frequency-aware freshness (monthly
first-of-month observations are not falsely marked stale); missing series 0, stale only
AMTMNO. Operating-cycle indicators are available for 10/11 sectors (Information Technology has
one indicator, insufficient); market price performance remains separate; valuation-cycle
fundamental evidence is explicitly unavailable, so `sector_rotation_conclusion` is
`not_supported_missing_valuation_cycle_evidence` and `rotation_readiness` is false for every
sector. This prevents price-only sector-rotation conclusions while preserving the operating and
price evidence for research context. The refreshed conditions artifact is private under
`.cache/reports/portfolio/7_5_6/conditions.json`; default production selection uses the cached
single-cutoff data only.
