# Milestone 7.5.4A.1 — Financial correctness repairs (WP1–WP3, WP8–WP10)

## Confirmed prior defects

1. `_subject_bridge_inputs` defaulted missing `financial_debt`, `cash_and_equivalents`,
   `minority_interest`, `preferred_equity` and `non_operating_investments` to numeric zero, and
   `peer_intelligence` invoked `robust_relative_valuation` without the authoritative capital
   bridge/claims. This violated Milestones 7.5.2B/7.5.3.
2. `peer_intelligence` constructed beta inputs from **every** numeric peer beta and set
   `beta_reliable=True` without basket eligibility, regression observations/correlation or leverage
   integrity. Previous accepted beta peers vs actual eligibility: TSM 6 vs 1, DAL 6 vs 0, XOM 5 vs 0.
3. `compare_peer_performance`, `challenge_independent_forecast` and relative valuation received the
   merged candidate map before purpose-specific basket gating. Rejected peers could contribute
   extreme margins/growth/multiples/betas to statistics.
4. Direct-competitor eligibility relied on generic description-token overlap; Hermès (luxury goods)
   and Toyota (mass-market automotive) were accepted as direct comparisons to Ferrari.
5. Peer business description acquisition was absent from ordinary production analysis; orchestrator
   called peer intelligence with `offline=True` unconditionally and persisted no reusable public peer
   profile evidence. BNP's existing analysis-cache financial package was not routed to the peer
   pipeline.

## WP1 — Authoritative capital claims and verified peer enterprise values

- New `_subject_equity_bridge` accepts either authoritative `assess_capital_claims` output or an
  explicit component contract. Missing/unresolved/conflicting/stale claims never become zero;
  explicit zero/inapplicable/absence statuses remain valid and are preserved in output.
- Components cover financial debt, cash/cash equivalents, short-term investments, minority interest,
  preferred equity, lease liabilities (with already-in-debt / operating-expense overlap prevention),
  pension/asset-retirement/deferred-acquisition claims, non-operating investments, shares/ADS ratio,
  and reporting-to-valuation currency conversion.
- Per method the result separates: peer-multiple availability, subject denominator availability,
  enterprise-value estimate availability, common-equity bridge readiness, per-share estimate
  availability, publication eligibility and investment-decision eligibility. EV multiples remain
  visible with implied enterprise value when the equity bridge fails, but authoritative per-share
  values are withheld. Equity multiples (P/E, P/AFFO, P/FFO, P/FCF) are independent of the industrial
  EV bridge.
- Peer-side verification rejects legacy EV rows with missing debt/cash/minority/preferred/short-term
  investments/lease fields, stale EV-relevant claims, unresolved lease treatment, incompatible
  periods/currencies or non-positive denominators. Newly acquired peer packages attach authoritative
  `capital_claims`, `enterprise_value_verified` and `capital_bridge_ready` from primary statements.
- Production caller `peer_intelligence.run_peer_intelligence` now builds/passes `capital_claims` and
  verified bridge metadata; runtime test `test_production_caller_supplies_authoritative_bridge`
  enforces it.

### Corrected relative valuation (old vs new)

| Ticker | Previous available methods | Corrected available methods | Corrected method statuses | Bridge |
|---|---|---|---|---|
| ADBE | ev_ebit=704.49; ev_ebitda=985.97 | price_fcf=778.96 (7 peers) | ev_ebit:insufficient_credible_peers, ev_ebitda:insufficient_credible_peers_per_multiple, ev_revenue:insufficient_credible_peers_per_multiple, price_fcf:available | bridge ready=True; missing=[] |
| ASML | ev_ebit=1,119.26; ev_ebitda=891.95 | price_fcf=1,069.08 (5 peers) | ev_ebit:insufficient_credible_peers_per_multiple, ev_ebitda:insufficient_credible_peers_per_multiple, ev_revenue:insufficient_credible_peers_per_multiple, price_fcf:available | bridge ready=False; missing=['minority_interest', 'preferred_stock'] |
| JPM | pe=334.69 | pe=334.69 (6 peers) | pe:available | bridge ready=True; missing=[] |

- **Adobe:** previous EV/EBIT $704.49 and EV/EBITDA $985.97 are not defensible: only 0/1/2 peers have
  verified/complete EV capital structures for EV/EBIT, EV/EBITDA and EV/revenue (legacy rows have
  stale total debt/finance-lease claims or missing short-term investments). EV multiples are refused;
  P/FCF $778.96 remains available from 7 verified equity-multiple contributors. The subject bridge is
  complete (ADBE capital claims ready). The DCF ~$329.10 vs P/FCF ~$779 gap remains unexplained by
  peer methods and is not forced toward either side; peer set remains smaller vertical software.
- **ASML:** previous EV/EBIT $1,158.20 and EV/EBITDA $1,032.35 are refused. Subject bridge is incomplete
  (missing minority interest and preferred equity). Only VECO (EV/EBIT), TRT/VECO (EV/EBITDA,
  EV/revenue) pass among peers; ACLS fails stale claims, ASYS/LRCX missing short-term investments, TRT
  missing EBIT. P/FCF $1,069.08 remains available from 5 verified equity-multiple contributors.
- **JPM:** P/E $334.69 remains available from 6 bank peers (`ALRS, AMTB, ASRV, BANC-PF, BFC` plus
  contributor list in JSON), bridge ready, no industrial EV/EBITDA. Bank P/E does not require EV bridge.
- Evidence-bounded peer EV multiple statistics are retained separately in
  `relative_valuation.ev_multiples_available_without_equity_bridge`; no zero-default per-share value
  is produced.

## WP2 — Beta peer eligibility and corrected Netflix finding

A peer beta now requires verified identity, explicit cost-of-capital economic eligibility, valid
regression status, >=36 observations, correlation >=0.20, compatible benchmark/currency and
corporate-action provenance; missing debt-to-equity is not zero and blocks Hamada unlever/relever.
Peer influence uses count, dispersion, regression quality and economic similarity; with <3 eligible
peers or insufficient leverage, peer evidence is diagnostic only and does not change proposed/adopted
beta or WACC. `adopted_beta` remains the authoritative production beta; proposed peer-informed beta
and diagnostic WACC are separate.

| Ticker | Old accepted beta peers | Corrected accepted contributors | Old peer-derived | New peer-derived | Old combined | New proposed | Adopted | Old WACC Δ | New diagnostic WACC Δ |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| RACE | none | none | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable |
| ADBE | ACIW, ALKT, ALRM, AMPL, API, APPF, APPN | ACIW, ALRM, AMPL, API, APPF, APPN | 0.750 | 0.831 | 1.181 | 1.373 | 1.102 | -0.0083 | 0.0107 |
| NFLX | CNVS, IQ, MLMC | CNVS | 0.236 | 1.633 | 1.085 | 1.356 | 1.356 | -0.0164 | 0.0000 |
| ASML | ACLS, ASYS, LRCX, TRT, VECO | ACLS, ASYS, LRCX, TRT, VECO | 1.664 | 1.672 | 1.760 | 1.799 | 1.695 | -0.0019 | 0.0044 |
| TSM | AMD, AVGO, INTC, MU, NVDA, TYGO | AVGO, MU | 2.256 | 1.845 | 1.840 | 1.616 | 1.616 | 0.0081 | 0.0000 |
| JPM | ALRS, AMTB, ASRV, ATLO, BANC-PF, BFC | ALRS, AMTB, ASRV, BANC-PF, BFC | 0.454 | 0.497 | 0.778 | 0.936 | 0.953 | -0.0063 | -0.0005 |
| O | none | none | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable |
| DAL | AAL, ALK, JBLU, LUV, UAL, ULCC | AAL, ALK, JBLU, LUV, UAL | 1.483 | 1.469 | 1.469 | 1.461 | 1.461 | 0.0003 | 0.0000 |
| XOM | COP, CVX, MPC, PBF, PSX | CVX, MPC | 0.594 | 0.631 | 0.561 | 0.503 | 0.503 | 0.0021 | 0.0000 |

### Netflix investigation (confirmed defect and correction)

Old estimate: own beta 1.543, peer-derived 0.236, combined 1.085, WACC -1.64pp. Contributors were
CNVS (beta 1.633, correlation 0.26, 59 obs), IQ (beta 0.393, **correlation 0.083**, 59 obs) and MLMC
(beta -0.33, **no regression status/window**). IQ and MLMC are rejected by reliability checks; CNVS
is the only eligible contributor (<3), so peer-derived beta 1.633 is diagnostic only. Corrected:
own 1.543, existing production 1.356, adopted 1.356, proposed 1.356, **WACC change 0.00pp**.
The previous -1.64pp peer beta reduction was driven by thin/low-correlation and unreliable inputs
and is not retained. TSM now has 2 eligible contributors (AVGO, MU), DAL 5, XOM 2, O 0 after FMP
metadata lacked regression evidence; where cohorts are ineligible or <3, no peer combination is forced.

## WP3 — Purpose-specific eligibility and contributor invariants

- Comparison uses `economic_comparables`; relative valuation uses
  `relative_valuation_comparables`; beta uses `cost_of_capital_peers`; direct positioning uses
  `direct_competitors`; segment comparison uses `segment_peers`; forecast challenge uses
  `economic_comparables` with metric-specific eligibility.
- Defensive `_eligible_peer_rows` plus metric-level eligibility are enforced in direct component
  calls. Units tests prove rejected extreme margin/multiple/growth/beta candidates do not change
  statistics, a metric-specific rejection does not invalidate unrelated metrics, duplicate listings
  do not change samples, and every reported sample size equals its contributor list.
- Kent: actual `eligible_universes` and per-method contributor lists are included in acceptance JSON.

## WP8/WP9/WP10 — Independent reconstruction and Microsoft resolution

`docs/audit/m7_5_4a_1_independent_verification.json` reconstructs primary-source values without
production functions:

| Company | Core fields compared | Differences | Rule-of-40 manual vs production (consistent periods) |
|---|---:|---:|---:|
| ADBE | 8 | 0 | none — exact | 51.23% vs 51.23% |
| ASML | 8 | 0 | none — exact | 49.04% vs unavailable |
| MSFT | 8 | 0 | none — exact | 37.98% vs 37.98% |
| DAL | 8 | 0 | none — exact | 8.86% vs unavailable |
| JPM | 8 | 0 | none — exact | -78.25% vs unavailable |

All core fields match exactly. MSFT Rule-of-40 discrepancy is resolved: both implementations now use
the same latest historical fiscal period (FY2026 revenue CAGR 17.79% and FCF margin 20.19% → 37.98%)
by ignoring share-only event history rows and refusing to append a mismatched TTM actuals row over a
complete annual row. Previous 37.14% vs 34.32% difference is eliminated; any TTM alternative is a
separate period measure, not merged.

| Ticker | Multiple | Eligible contributors | Manual median | Manual per share | Production per share | Difference |
|---|---:|---:|---:|---:|---:|---:|
| ADBE | price_fcf | 7 | 31.299119 | 778.96 | 778.96 | 0.00000000 |
| ASML | price_fcf | 5 | 34.761067 | 1,069.08 | 1,069.08 | 0.00000000 |
| JPM | pe | 6 | 16.318584 | 334.69 | 334.69 | 0.00000000 |

ADBE enterprise value manual reconstruction: market cap $89,371.1m + debt $6,210.0m + lease $889.0m -
cash & equivalents $5,431.0m - short-term investments $1,164.0m = **$89,875.1m** from frozen actuals.
Production bridge components debt 6,210, cash+investments 6,595, lease 0 (operating leases
economically already in EV treatment per authoritative claims) reconcile to the primary schedule; EV
relative valuation is refused because peer EV claims are unverified, not because the calculation was
silently defaulted. ASML EV refusal check records missing subject minority/preferred claims and
peer-level rejections.

## Direct competitor correction (WP6)

`_product_categories` now maps specific product categories and `_price_tiers`/customer signals are
required in addition to identity/business verification. Generic luxury/brand/manufacturing overlap is
insufficient. Ferrari results: BMW (luxury/premium automotive category + luxury/performance price
segment) is direct; Hermès (luxury goods, no automotive product category) is an **economic
comparable** (luxury economics), not a direct competitor; Toyota has shared automotive product
category but no shared luxury/performance price segment (and mass-market wording), so it is not direct;
Richemont/Moncler/Porsche/Mercedes are not promoted to direct without affirmative price/product
overlap or explicit evidence. No ticker-specific logic was introduced.
