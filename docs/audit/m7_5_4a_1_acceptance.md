# Milestone 7.5.4A.1 — Acceptance

**Verdict:** financial correctness repairs implemented; autonomous acquisition demonstrated with real
public HTTP and live AI; ready for Milestone 7.5.4B with residual limitations below.
Provider HTTP cache entries created: **314**; OpenAI HTTP attempts: **4**
(3 successful AI roles, 1 length-limit failure retried successfully); **AI spend €0.027004**
of €3.00. Remaining AI reserve €2.972996 (≥€0.50 required).
No broker mutations, subscriptions, full live analyses, portfolio-wide AI, cache deletion or privacy leaks.

## 1. Defects confirmed and corrected

- **WP1 capital claims:** zeros were silently substituted for missing debt/cash/minority/preferred/
  non-operating claims; production relative valuation did not receive the authoritative bridge. Now
  `_subject_equity_bridge` uses `assess_capital_claims`/explicit component statuses, refuses per-share
  EV values when bridge incomplete, keeps peer EV multiples/implied EV visible, preserves equity
  method independence, blocks lease double-counting, handles ADS/ordinary conversion, and verifies
  peer-side enterprise values. Production caller passes the bridge; 11 mandatory capital tests pass.
- **WP2 beta eligibility:** betas were accepted from all numeric rows with `beta_reliable=True` and
  zero leverage defaults. Now identity, cost-of-capital basket, regression status/observations/
  correlation, benchmark/currency/corporate-action and leverage rules gate contributors; <3 eligible
  peers or insufficient leverage is diagnostic only; adopted production beta/WACC is not auto-changed.
  Previous accepted peers vs corrected: TSM 6→2 (no combination, <3), DAL 6→5, XOM 5→2, O 0→0,
  NFLX 3→1, ADBE 7→6, ASML 5→5, JPM 6→5, RACE 0→0. Netflix old combined 1.085/WACC −1.64pp corrected to
  adopted/proposed 1.356/1.356, WACC change 0.00pp; IQ was low correlation 0.083, MLMC had no
  regression status/window.
- **WP3 contributor eligibility:** comparison/challenge/relative/beta now consume purpose-specific
  baskets and metric eligibility. Unit tests prove rejected extreme peers do not change statistics,
  metric-specific rejection leaves unrelated metrics, duplicates do not change samples, and every
  sample size equals contributors.
- **WP8/WP9/WP10:** old EV relative values were unsupported; corrected methods:
  ADBE EV/EBIT 0 / EV/EBITDA 1 / EV/revenue 2 credible peers → refused, P/FCF $778.96 from 7 verified
  peer contributors (old $704.49/$985.97 withdrawn); ASML EV/EBIT 1 / EV/EBITDA 2 / EV/revenue 2 →
  refused, subject bridge incomplete (minority/preferred), P/FCF $1,069.08 from 5 contributors (old
  $1,158.20/$1,032.35 withdrawn); JPM P/E $334.69 from 6 bank peers retained and bridge ready.
  Independent reconstructions match exactly for ADBE/ASML P/FCF, JPM P/E, ADBE EV, ADBE/MSFT Rule-of-40
  (MSFT 37.98% both after consistent FY2026 period; old 37.14% vs 34.32% discrepancy resolved), core
  metrics for ADBE/ASML/MSFT/DAL/JPM, and capital-structure debt weights for five companies.
- **WP6/WP7:** generic category-specific product and price-segment logic prevents Hermès/Toyota
  generic-brand direct-peer errors; Ferrari distinct luxury (Hermès economic), automotive (BMW direct),
  and industrial/cost (Toyota) baskets are demonstrated from acquired/verified evidence.

## 2. Before → after benchmark coverage

| Ticker | Candidates | Verified issuers | Business verified | Metrics peers | Any-basket peers | Relative valuation | Eligible beta contrib | Challenge |
|---|---:|---:|---:|---:|---:|---|---:|---|
| RACE | 6→12 | 2→4 | 8 | 2 | 3 | False | 0 | insufficient_evidence |
| ADBE | 7→7 | 7→7 | 7 | 7 | 7 | True | 6 | unresolved |
| NFLX | 3→3 | 3→3 | 3 | 3 | 3 | False | 1 | challenged |
| ASML | 5→5 | 5→5 | 5 | 5 | 5 | True | 5 | challenged |
| TSM | 6→6 | 6→6 | 3 | 3 | 2 | False | 2 | insufficient_evidence |
| JPM | 6→6 | 6→6 | 6 | 6 | 6 | True | 5 | insufficient_evidence |
| O | 1→7 | 1→7 | 7 | 5 | 7 | False | 0 | insufficient_evidence |
| DAL | 6→6 | 6→6 | 6 | 6 | 6 | False | 5 | corroborated |
| XOM | 6→6 | 6→6 | 6 | 6 | 5 | False | 2 | insufficient_evidence |

- Economically verified peers in at least one basket: **9/9** (RACE, ADBE, NFLX, ASML, TSM, JPM, O,
  DAL, XOM) — target 8/9 exceeded (contrast prior 7/9 where DAL/XOM had none).
- Meaningful quantitative financial comparisons: **7 companies** (ADBE, ASML, TSM, JPM, O, DAL, XOM;
  plus narrow NFLX) — target 6 met.
- Relative valuation calculated defensibly: **3** (ADBE, ASML P/FCF; JPM P/E) — target 3 met; six
  refusals (RACE, NFLX, TSM, O, DAL, XOM) with explicit reasons.
- **Newly acquired peer evidence:** 25 unique business profiles +
  17 normalized financial packages; ≥3 target exceeded; international profiles 5; international
  financial package TM (Toyota) 1 — international acquisition target exceeded.
- **Forecast challenges:** ADBE unresolved (11.26% vs management 5.10%, peer median 18.45%),
  ASML challenged (26.51% vs peer median 7.99%, no comparable guidance), NFLX challenged (15.46% vs
  peer median −15.92%, narrow peer set), DAL corroborated (3.10% vs peer median 1.44%); plus 7
  portfolio-scale challenges executed with supported evidence. At least three distinct economic
  challenges demonstrated; Adobe prioritized; no unsupported numerical revision applied.
- **Cross-company reuse:** demonstrated (ADC package reused in second REIT subject replay; BNP existing
  analysis cache reused; TM reuse in RACE; quota preservation test; selective invalidation test).
- **AI-assisted semantic discovery with verified results:** O (7 AI candidates → 7 verified profiles,
  5 financial packages), RACE (6 → 4 verified issuers/baskets, 2 profiles + financial reuse), BNP (7
  → 2 verified peers, profile/reuse).
- **Invariants:** zero unauthorized contributor inputs (tests + contributor lists), zero fabricated
  capital claims (explicit missing/unresolved statuses), zero fabricated beta reliability (missing
  metadata rejected), zero offline external calls (tests/CLI).

## 3. Acquisition summary and source types

See `docs/audit/m7_5_4a_1_acquisition.md` for every profile/package, URLs/evidence locators,
eligibility before/after, identity collisions, and BNP diagnosis. Summary: 314 provider HTTP cache
entries (SEC companyfacts/filings, issuer-hosted docs, FMP profiles/search, Finnhub attempts),
4 OpenAI HTTP attempts (3 successful semantic roles, 1 length failure), €0.027004 AI cost.
Examples: DAL 5 new FMP descriptions + AAL/LUV/UAL packages; XOM 6 descriptions + CVX/MPC packages;
O AI 7 candidates → 7 descriptions + 5 SEC packages (ADC/BNL/EPRT/FCPT/NNN); RACE AI 6 → BMWYY/LVMHF
descriptions + TM/LVMH packages and MC→Moelis collision rejected; BNP BNPQY profile + BNP existing
3-period IFRS package reused offline.

## 4. Independent verification

`docs/audit/m7_5_4a_1_independent_verification.json`: ADBE/ASML/MSFT/DAL/JPM core metrics exact;
ADBE/ASML/MSFT Rule-of-40 consistent-period exact (51.23%, 49.04% manual vs N/A production for ASML
because production marks incomplete period alignment, 37.98% MSFT exact); relative valuation manual
vs production differences 0.00000000 for ADBE/ASML P/FCF and JPM P/E; ADBE EV manual $89,875.1m and
bridge components reconcile; ASML EV refusal explicitly documented; debt weights exact for 5.

## 5. Portfolio coverage (WP16)

`docs/audit/m7_5_4a_1_portfolio_coverage.json`: offline isolated-component coverage over **47
research-eligible issuers** and 44 loaded documents; no full research/AI. Private NAV amounts and
issuer-level rows excluded.

| Coverage | Research-eligible issuers | All-47 % | Loaded docs | Loaded % | NAV weight % (all 47) |
|---|---:|---:|---:|---:|---:|
| economic_profile_available | 44/47 | 93.62% | 44/44 | 100.0% | 94.54% |
| peer_relationships_available | 10/47 | 21.28% | 10/44 | 22.73% | 46.26% |
| economically_verified_peers | 10/47 | 21.28% | 10/44 | 22.73% | 46.26% |
| financial_comparisons_available | 10/47 | 21.28% | 10/44 | 22.73% | 46.26% |
| relative_valuation_technically_eligible | 9/47 | 19.15% | 9/44 | 20.45% | 42.16% |
| relative_valuation_calculated | 3/47 | 6.38% | 3/44 | 6.82% | 8.62% |
| verified_peer_beta_available | 10/47 | 21.28% | 10/44 | 22.73% | 46.26% |
| forecast_challenge_executed | 11/47 | 23.4% | 11/44 | 25.0% | 42.46% |
| forecast_challenge_supported_sufficient_evidence | 7/47 | 14.89% | 7/44 | 15.91% | 34.16% |
| material_forecast_challenge | 6/47 | 12.77% | 6/44 | 13.64% | 33.54% |
| allocation_eligible | 0/47 | 0.0% | 0/44 | 0.0% | 0.0% |

- Forecast challenges executed 11/47 (25% of loaded) and supported by sufficient peer evidence 7/47
  (15.9% loaded, 34.16% NAV), material challenges 6/47 (33.54% NAV) — previous 0/44 corrected by
  isolated independent-forecast recomputation from cached operating history.
- Allocation eligibility under corrected gates is **0/44**; legacy cached eligibility fields were not
  counted, and revalidation was executed. All research/economic profiles remain available separately.
- Root causes: 34 no cached peer candidates/profiles, 7 insufficient qualified peers or missing
  price/financials, 3 covered. Coverage is honestly limited by cached evidence, not newly claimed.

## 6. Validation and budget

- New tests: 24 correctness + 27 peer/intelligence + 7 Phase A = **58 OK**; prior 7.5.3.2 integrity **22 OK**.
- Full offline suite: **175 modules OK** in 101.0s (8 workers).
- Ruff: format check clean, lint **All checks passed**.
- Unfiltered Pylint: new peer production modules **10.00/10**; changed test modules **10.00/10**;
  all changed production modules **9.70/10** (repository baseline below fail-under 10; remaining
  warnings duplicate-code/preexisting structure; no fatal/error-level peer issues).
- Runtime parity: 8 production-orchestration tests (accepted, disputed, refused, peer parity, online
  acquisition initiation vs offline no-call, eligibility/manual review).
- Offline isolation: targeted CLI and replay make **0 external/AI calls**; Euro budget remaining
  €2.972996 of €3.00; final reserve ≥€0.50 respected.
- Privacy: no credentials, private NAV amounts, or issuer-level portfolio data committed; caches
  preserved; no broker/trading/subscription/news/screener/optimization/Milestone 8 changes.

## 7. Remaining limitations / readiness for 7.5.4B

- Peer provider plan entitlements restrict primary non-US exchange profiles (FMP 402); OTC ADR
  search-resolved profiles work for several issuers (BMWYY, LVMHF, BNPQY, ING, UBS); Porsche AG etc.
  remain identity/description incomplete. This is provider/identity coverage, not a gate relaxation.
- O lacks normalized AFFO/FFO fields for valuation; relative valuation refused. DAL/TSM/O/XOM
  relative valuation refused because peer capital/price/period evidence is unverified, not forced.
- BNP peer financial statements remain unavailable; existing BNP package reuse and two peer profiles
  verified, but BNP quantitative peer comparison not yet achieved. International holdout remains
  partial.
- ASML subject capital bridge lacks minority/preferred evidence; EV per-share methods remain refused
  until primary evidence is acquired; P/FCF is available but small-sample/wide relative to DCF.
- Forecast challenge coverage in the portfolio is 11 executed/7 supported because most cached full
  analyses lack peer candidate profiles; the mechanism is verified on real ADBE/ASML/NFLX/DAL cases.
- Relative valuation remains diagnostic and separate from standalone DCF; no forced convergence.

**Readiness verdict for Milestone 7.5.4B:** ready to proceed with focused expansion of international
peer identity/financial acquisition, AFFO/FFO and operating-KPI normalization, BNP peer financial
coverage, and production integration of materially supported peer scenarios. Core financial
correctness, contributor invariants, autonomy and cache reuse are now demonstrably operational.
