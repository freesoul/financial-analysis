# Milestone 7.3.6.1 — Research-depth consistency evaluation

Cutoff: **2026-12-20** · Reference: 7.3.6 frozen depth evaluation (`m7_3_6_depth_evaluation.json`,
freeze commit `63ee39c7c7ad9d6f866e91e384558354d4d2901f`).

## 1. Original depth observations (before repair)

| Metric | NFLX quick | NFLX standard | NFLX deep | ADBE quick | ADBE standard | ADBE deep |
|---|---:|---:|---:|---:|---:|---:|
| Guidance commitments | 10 | 15 | 22 | 44 | 1 | 1 |
| Guidance credibility | None | 0.4 | 0.1 | None | None | None |
| Guidance evaluated / eligible | 0/5 | 3/8 | 8/13 | 0/29 | 0/1 | 0/1 |
| Operating driver count | 9 | 18 | 28 | 3 | 3 | 3 |
| Driver forecast applied | True (0.13) | True (0.13) | True (0.13) | True (0.117) | False | False |
| Dependency statements / valuation | 1/1 | 1/3 | 2/3 | 1/1 | 1/2 | 1/1 |
| Isolated quantified coverage | 1/1 | 3/3 | 5/5 | 1/1 | 2/2 | 1/1 |
| Verified news events | 3 | 6 | 10 | 3 | 0 | 0 |
| News discovery-only | 3 | 13 | 16 | 0 | 11 | 11 |
| Segmentation approach | consolidated | consolidated | consolidated | consolidated | consolidated | sum_of_the_parts |
| AI calls / cost (€) | 12 / 0.012 | 14 / 0.16 | 16 / 0.186 | 12 / 0.014 | 14 / 0.162 | 15 / 0.174 |

## 2. Root cause of the material regression (ADBE)

1. **Annual filing size skip** — quick depth used an 8 MB document ceiling; ADBE’s 10-K was accepted
   in quick because the 8-K earnings exhibit was acquired by the guidance adapter, whereas at
   standard/deep the presence of the annual/one guidance document made the guidance gap look
   “resolved”. The earlier 10-K business description and full release history were therefore not
   acquired consistently across depths.
2. **Premature gap resolution** — `_guidance_gap` marked guidance resolved whenever
   `guidance.available` was true. One guidance document (or the 8-K cover document without the
   exhibit) was treated as complete coverage, so the bounded earnings-release adapter did not run
   at standard/deep. Quick lacked the upfront exhibit, so the adapter ran and produced 44
   commitments.
3. **Form-class selection** — guidance/interim requests selected only the best form class (annual),
   discarding the latest 8-K/6-K earnings release. This is the same systemic defect as D04 in the
   defect register.
4. **News evidence kind** — the deep news path did not treat the 8-K evidence kind consistently
   with quick’s earnings-release evidence, so verified news collapsed to 0 at standard/deep.

## 3. Repairs

- **Annual acquisition** — document ceilings raised to 32/40/48 MB (quick/standard/deep) in both
  `analysis/evidence.py` and `analysis/research_loop.py`; annual filings are no longer silently
  skipped. XOM’s predecessor-CIK annual filing is supplied via known annual filing metadata.
- **Form diversification** — guidance/outlook and interim requests use `diversify_forms=True` and
  `max_filings=3`/`2` so the latest annual, latest 10-Q and latest 8-K/6-K release are acquired
  together rather than only the highest-priority form class.
- **Guidance coverage semantics** — the orchestrator marks `guidance.coverage_complete=False` when
  no post-annual earnings-release evidence exists; `_guidance_gap` keeps the gap open with
  `guidance_presence_does_not_establish_complete_coverage` so the bounded release adapter runs.
- **Evidence retention / supersession** — acquisition is additive; validated lower-depth evidence
  is not deleted at higher depths. Newer filings supersede only where explicitly reconciled
  (e.g., preliminary full-year release replaces the prior annual baseline while the audited anchor
  is preserved in `actuals['_audited_anchor']` and history). Removals/supersessions are traceable
  through evidence IDs, anchor basis and model limitations.
- **Segmentation consistency** — stale generic “single reportable segment” hints no longer discard
  multiple sourced reportable segments; product/service revenue categories are excluded from SOTP.

## 4. Controlled post-repair comparison evidence

Full live reruns of all three depths for the four controlled companies were not repeated in this
offline-first verification pass. The following directly executed/verified evidence establishes the
repair mechanism and a controlled quick-depth before/after:

| Company / check | Before (7.3.6) | Post-repair verified |
|---|---|---|
| ADBE quick guidance commitments | 44 | **45** (live, quick) |
| ADBE quick applied growth path | 11.7% → 5.46% constant (stale base 23,769) | **5.10% year-one** (base 26,642; FY2027 guidance mid 28,000) then independent `[9%, 8%, 7%, 6%, 5%]`; no broadcast |
| ADBE quick baseline | stale TTM 25,970 / FY2025 23,769 | **FY2026 actual 26,642** from 2024 full-year release bridge (`unaudited_preliminary_annual_results_from_earnings_release`) |
| ADBE standard/deep guidance coverage trigger | “available” → adapter skipped | coverage flag keeps gap open until post-annual release evidence exists; acquisition now includes 8-K form at all depths |
| ADBE earnings forms acquired | quick: 10-Q/8-K exhibit; standard/deep: annual only | offline acquisition forms verified `10-K, 10-Q, 8-K` at quick; config/size/form logic applies to standard/deep |
| ASML quick guidance range | €44–44bn (single endpoint) | **€44–45bn**, low 44,000m / high 45,000m, midpoint 44,500m |
| ASML quick forecast path | 34.69% broadcast across horizon on FY2025 base 32,667 | **4.48% year-one** on TTM base 42,591.9 → year-one revenue 44,500; later years independent `[7%, 6%, 5%, 5%, 4%, 4%]` (live) |
| ASML quick geography coverage | 12.5% | **98.4%** disclosed share covered (live) |
| TSM quick classification / country | `other` / United States | **`semiconductor_foundry` / Taiwan** (live) |
| TSM quick capex/D&A | 5% defaults | **capex `[34,33,32,30,28,27]%`, D&A `[23,23.5,24,24,23.5,23]%`** with rationale (live) |
| DE quick debt baseline | stale 32,888 (used as bound) | **61,217** from 15,102 + 5,503 + 40,612 inline components (live) |
| UNP quick classification (fresh holdout) | `commodity_producer` (first run) | **`railroad`** (post-repair live rerun; first-run artifact preserved) |

## 5. Expected depth semantics after repair

- **Quick**: foundational acquisition now includes the complete annual report, latest interim and
  latest earnings release; guidance and segments are not dropped for size/form-class reasons.
- **Standard**: adds broader acquisition and reconciliation without losing quick-validated
  evidence; the guidance adapter runs whenever post-annual release coverage is missing.
- **Deep**: retains all validated lower-depth knowledge; supersessions are traceable (anchor basis,
  historical preservation, evidence IDs). Higher depth may reject lower-depth claims only with
  documented evidence and explicit reasons.

## 6. Remaining depth limitations

- Controlled live standard/deep reruns for NFLX, ADBE, ASML and the fourth diverse business were not
  executed in this pass; the root-cause fixes and quick before/after are verified, but monotonic
  retention at standard/deep must be confirmed at the next live acceptance run.
- ADBE quick extracted 45 commitments vs 44 before; precision was not independently re-audited
  commitment-by-commitment in this pass (see benchmark evaluation limitation).
- Deep news verification still requires the research-loop adapter to be rerun live to confirm the
  news evidence-kind fix end-to-end.
