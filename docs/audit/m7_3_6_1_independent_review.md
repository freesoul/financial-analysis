# Milestone 7.3.6.1 — Independent review record

Independent reviewer context was invoked after the first implementation pass:
- **Code reviewer** (fresh context): reviewed the production diff and new regression tests.
- **Domain expert** (fresh context): reviewed the defect register, benchmark/regression/holdout
  evidence and independent reconstruction; challenged classification, currency, debt, publication,
  guidance freshness and benchmark claims. Reviewers were not instructed to approve.

## Material findings raised and disposition

| # | Severity | Finding | Disposition in branch |
|---|---|---|---|
| 1 | Critical | ASML mixed EUR guidance with USD forecast baseline (26% error in year-one growth) | **Fixed**: reporting-currency baseline conversion in orchestrator; live ASML rerun growth 12.73% (was 4.48%) on EUR base 39,473.5; independent reconstruction corrected to USD basis |
| 2 | Critical | Decimal-comma guidance parsing (`4,5 billion`, `12,5%`) misparsed | **Fixed**: sentence-level decimal-comma normalization + percent regex; regression tests added |
| 3 | High | TSM omitted ~$31.2bn debt because inline component synthesis overrode 20-F text fallback | **Fixed**: 20-F text fallback supersedes inline-synthesized debt; inline debt only verified when itself derived; composition edge cases fixed; tests added |
| 4 | High | Publication gate not wired: diagnostic values still populated `base_value_per_share_published` | **Fixed**: `_apply_publication_gate` withholds published value/status when `point_estimate_publishable` is false; test added |
| 5 | High | Full-year release reconciliation rejected >25% YoY growth | **Fixed**: annual releases reconcile to prior-year comparative, not prior annual anchor |
| 6 | High | Stale inline total debt could be marked verified by unrelated inline key | **Fixed**: debt verified only when synthesized from inline components; test added |
| 7 | High | Inline debt composition undercount/double-count edge cases | **Fixed**: prefer total when current/noncurrent incomplete; `DebtCurrent`/including-current-portion handling tightened |
| 8 | High | Domicile extraction could capture subsidiary jurisdiction | **Fixed**: subject-context guard scoped to current sentence; test added |
| 9 | High | Full-year release/history schema crash in red-flag context builder | **Fixed**: history source metadata emitted as dict with tag/filed; live ADBE completed |
| 10 | Medium | Segment equal-best ambiguity greedily matched | **Fixed**: equal-best sources produce ambiguity conflict; test added |
| 11 | Medium | Sub-terminal/negative guidance fade metadata/target inconsistent | **Fixed**: fade target 3% terminal and per-row growth_kind; test added |
| 12 | Medium | News termination-fee/asset-disposal patterns overbroad; export controls shadowed | **Fixed**: tightened regexes and tariff_trade overlap; test added |
| 13 | Medium | Methodology audit missing on refusal envelopes / non-boolean match | **Fixed**: `methodology_audit_for` attached on refusal path; boolean result; test added |
| 14 | Medium | REIT invalid ranges/missing net income could still raise uncaught errors | **Fixed**: finite/range validation and named refusals; tests added |
| 15 | Medium | EUR reporting currency guessed Netherlands for US-listed issuers | **Fixed**: multi-country currency made explicit ambiguity warning; test added |
| 16 | Medium | Oversized filing skipped silently | **Fixed**: skipped-filing metadata/limited status recorded |
| 17 | Medium | Hospital operator mentioning Medicaid classified as managed care | **Fixed**: bare Medicaid removed from strong managed-care cues; test added |
| 18 | Medium | “Expects revenue to exceed $X” treated as historical actual | **Fixed**: forward-to-exceed guard; test added |
| 19 | High/Medium | ADBE forward guidance summary still showed stale Q4 FY2026 guidance despite FY2026 actual; share count/buyback bridge not updated | **Open limitation**: documented; no fabricated share update. Needs a dated share/buyback bridge in next pass |
| 20 | Medium | RTO/DE limitation wording (RTO USD/ADS, US domicile fallback; DE 81.8% geography mapping gap; unbounded item is asset short-term investments) | **Open documentation correction**: noted here; requires correction in regression/holdout narrative |
| 21 | Medium | Benchmark evaluation target section repeats before rates; after metrics only partially offline-verified; guidance precision not measured | **Open limitation**: explicitly disclosed in benchmark evaluation and acceptance; full live benchmark/depth reruns not performed |

## Verdict

The first review pass raised critical currency, debt and publication-gate defects; those were
repaired and covered by regression tests before the stop instruction. Remaining open items
(dated share bridge, limitation wording, full live standard/deep and benchmark reruns, REIT live
report completion) are explicitly recorded and mean the milestone is **not complete** as an
independent financial acceptance; the branch is merged at the user's request in its current
state.
