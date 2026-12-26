# Milestone 7.5.5 — Cost and value audit

**Budget cap:** €5.00 additional application AI. **Actual additional spend:** €0.136752 (2.74% of cap). Canonical usage-ledger baseline €3.804345 → final €3.941097 (all-history ledger; not a provider invoice — token estimates with configured pricing/EUR rate).

No live AI calls were made at Checkpoints A/B, no paid market-data/AI source was purchased, no AI calls were made in Checkpoint F, and the warm-cache replay used only the existing local result cache (€0.000000 incremental AI).

## 1. Spend by checkpoint

| Checkpoint | Step elapsed (s, approx) | Incremental AI € (actual ledger) | Cumulative AI € (actual ledger) | Data acquisition € | New verified observations |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | n/a | 0.000000 | 0.000000 | 0.00 | 0 |
| B | 53.0 | 0.000000 | 0.000000 | 0.00 | 41 |
| C | 15.0 | 0.057447 | 0.057447 | 0.00 | 16 |
| D | 50.0 | 0.034963 | 0.092410 | 0.00 | 14 |
| E | 45.0 | 0.044342 | 0.136752 | 0.00 | 4 |
| F | 20.0 | 0.000000 | 0.136752 | 0.00 | 0 |

Checkpoint cumulative ceilings were C ≤ €1, D ≤ €2, E ≤ €3 and F ≤ €5 as the hard overall cap; all ceilings were met by a wide margin. Elapsed times are step measurements/approximations recorded in checkpoint summaries and include tool/command overhead where noted; they are not compute benchmarks.

## 2. Spend by research action

All actions supplied only public cached evidence; no portfolio weights, holdings, balances, account identifiers or prioritization were transmitted. Each completed action is a single bounded structured call; failed or superseded attempts were paid and are included in the actual ledger cost.

| Action | Checkpoint | Public company topic | Status | Actual ledger cost € | Findings (fact/inference/unknown) | Supported conclusions | Unresolved questions | Materiality |
| --- | --- | --- | --- | ---: | --- | ---: | ---: | --- |
| C1_adbe_guidance_forecast_reconciliation | C | ADBE | completed | 0.035087 | 8 (2/5/1) | 3 | 3 | high |
| C2_vici_reit_economics | C | VICI | completed | 0.011820 | 8 (6/1/1) | 2 | 3 | high |
| C3_unh_medical_cost_trend | C | UNH | completed | 0.010540 | 11 (8/0/3) | 2 | 4 | high |
| D1_asml_export_customers | D | ASML | completed | 0.015981 | 9 (3/3/3) | 2 | 3 | unknown |
| D2_nflx_content_obligations | D | NFLX | completed | 0.009757 | 7 (5/0/2) | 2 | 3 | unknown |
| D3_ko_management_capital | D | KO | completed | 0.009225 | 7 (6/1/0) | 3 | 4 | high |
| E1_goog_valuation_gap | E | GOOG | completed | 0.034771 | 8 (1/7/0) | 2 | 3 | high |
| E2_avgo_red_flags_allocation | E | AVGO | completed | 0.009571 | 8 (3/3/2) | 2 | 5 | high |

- Sum of latest recorded successful-call costs: €0.086689. Failed/truncated/superseded attempts and re-runs: €0.050063 (transparently retained in the ledger; no cost was hidden or removed).
- Total findings across completed actions: 66; verified-fact findings: 34; supported conclusions: 18.
- Effective cost per completed action: €0.017094; cost per fact finding ≈ €0.004022.

## 3. Free acquisition and warm-cache value

- **Free SEC acquisition:** €0 paid, 6/6 guidance targets returned disclosures, 24 primary guidance excerpts, **41 structured commitments**, 49 cached HTTP response bodies (9.92 MB). Guidance evidence coverage rose from 5 to 11 research-eligible issuers (10.6% → 23.4% of issuers; 12.6% → 30.5% of research-eligible NAV) at zero monetary cost and without granting publishable valuation or allocation permission.
- **Missing-international attempts:** 3 attempted, 0 acquired, €0 paid. Failure classes: unresolved issuer identity (fuzzy SEC name collision), ESEF source/directory unavailable or unsupported format, and an SEC entity without financial-statement facts (exempt F-6/12G3-2B-style filer). No paid substitute was purchased.
- **Warm-cache action replay:** 6/8 actions replayed with **exact identical outputs** at **€0.000000** incremental AI; first-run cost of those actions was €0.064329, so avoided repeat spend was €0.064329. Replay used the local deterministic AI result cache (6 cached calls), not provider prompt caching (0 provider prompt-cache calls). Two early actions lacked a persisted first-run evidence snapshot and were safely skipped rather than reconstructing a possibly different prompt.
- **Warm-cache latency:** total action warm replay 6.05 ms vs 106715 ms first-run call latency (not a controlled benchmark; network/provider variance dominates first-run latency). Production checkpoint-A report re-ran offline in 20.06 s (approx first run 24.0 s including tool overhead), with identical summary and publishable valuation count (5) and 0 AI calls.
- **Cache layers:** local AI result cache (exact prompt/model/role/version/controls/cutoff hash), local HTTP body cache under `.cache/invest/ai` and `.cache/invest/analyze`, provider prompt cache on billed calls (distinct and not assumed here), and derived portfolio caches. No shared cache was deleted; no cold-start cache reset was simulated.

## 4. Value delivered vs cost

**Delivered for €0.136752 (2.7% of the €5 cap), plus free primary data:**

- 4 production corrections with 53 new regression tests (24 XOM period-basis, 18 fiscal-calendar, 11 headline-follow-up/residual event quality) and full 186-module offline suite green at the implementation boundary.
- Independent verification of 41 numerical/structure/privacy/cache checks (40 pass, 1 transparent warning, 0 fail).
- 8 bounded research actions giving 34 evidence-cited factual findings, 66 findings total and 18 supported conclusions, plus explicit falsification tests and unresolved questions on public evidence.
- 41 structured guidance commitments for 6 statements-only issuers at zero AI cost, directly exposing REIT AFFO/leverage/occupancy and consumer/insurer guidance evidence that was previously absent.
- A complete private investor report (Markdown/JSON/XLSX, 15 sheets), immutable manifest/snapshot, sanitized audit trail, and warm-cache reproducibility evidence.

**What the spend did not buy:** the paid AI actions did not increase publishable valuations (5) or allocation eligibility (0), and did not change production gates or create new full company research documents. That is by design: the outputs were evidence-cited research notes, not automatic model updates. The dominant value came from production fixes, offline/free evidence recovery and verification; paid AI was a small targeted validation layer.

**Marginal-value/stop finding:** after 8 actions, the remaining evidence gaps were structural (statements-only issuers needing full research, withheld claim-bounds packaging, international source access, stale/limited sector and macro inputs) rather than single-question gaps. Additional small AI calls would mainly restate already identified missing evidence. Checkpoint F therefore spent €0 and stopped; total spend stayed far below the €5 cap. If further AI budget is used, it should be tied to a complete, evidence-rich full-research workflow on a prioritized issuer with an explicit output gate, not more isolated conversations.

_Costs are estimates from recorded token usage and configured pricing/EUR conversion; the canonical ledger is the source of truth for this experiment. This document contains no private holdings, issuer weights, balances or account identifiers._
