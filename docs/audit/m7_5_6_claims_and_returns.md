# Milestone 7.5.6 — Capital claims and expected shareholder returns (WP2/WP3/WP4)

This document records the correctness repairs for issuer-specific capital claims, the
expected-return bound invariant and distribution evidence. Public issuer names and aggregate
sanitized metrics only; private portfolio data stays in the gitignored reports.

## WP2 — Issuer-specific capital-claim evidence and revaluation before unlock

**Problem verified in the baseline.** Five full-research valuations (ASML, Microsoft, Amazon,
Broadcom, Meta) were withheld only because senior optional claims (minority interest, preferred
equity, short-term investments, lease claim) were unresolved after statistical peer estimates
were correctly demoted to conditional sensitivity. Cached annual reports and SEC companyfacts
already contained primary issuer evidence the extraction did not recognise: ASML's "No cumulative
preference shares have been issued"; Amazon/Broadcom balance-sheet "no shares issued or
outstanding" table wording; Microsoft/Meta mentions only outside the equity statements; current
companyfacts preferred-share zeros; and NCI handling falsely triggered by `equity_including_nci`.

**Generic repair.** `financial_reconciliation.py` now recognises explicit-zero wording for
cumulative preference shares and table-wrapped "no/none issued or outstanding" statements;
scopes out-of-statement mentions (fair-value methodology, charter authorisation, risk factors,
third-party/indirect holdings) only when complete primary statements and balance-sheet equity
composition contain no such claim class; distinguishes actual NCI balance/income/redeemable tags
and the equity-including-NCI minus parent-equity difference from a mere tag presence; accepts SEC
companyfacts explicit zeros only when the latest filing before the cutoff is current within the
tighter currency window (stale zeros such as ASML 2017/2014/2009, Meta 2012 and Broadcom's 2018
minority tag are rejected with reasons); requires period/accession/scope match; and searches for
conflicting redeemable/mezzanine/temporary-equity claims. Provenance records source
(filing URL/accession or companyfacts tag URL), form/period, locator, basis and reasoning.

| Issuer | Previously unresolved senior claim(s) | Resolved status | Basis |
|---|---|---|---|
| ASML | preferred stock; minority interest | `explicitly_zero` (0.0); `independently_corroborated_absence` | 20-F: "No cumulative preference shares have been issued"; complete statements with no NCI term; stale companyfacts zero rejected |
| Microsoft | preferred stock; minority interest | `independently_corroborated_absence` (both; not numeric zero) | Complete statements/equity composition; out-of-scope preferred mentions only in Level-1 fair-value discussion |
| Amazon | minority interest; preferred stock | `independently_corroborated_absence`; `explicitly_zero` | Complete statements with one out-of-scope indirect third-party-seller mention; companyfacts `PreferredStockSharesOutstanding=0` (2026-09-30 10-Q) and balance-sheet wording |
| Broadcom | minority interest; preferred stock; short-term investments; lease claim | `independently_corroborated_absence`; `explicitly_zero`; `already_included_elsewhere`; `directly_verified` | 10-K "none issued and outstanding"; companyfacts zero; equity including NCI equals parent equity (difference 0), stale 2018 minority tag rejected; short-term investments disclosed within other current assets |
| Meta | preferred stock; minority interest | `independently_corroborated_absence` (both; not numeric zero) | Complete statements; preferred mention only in charter/risk-factor authorisation; stale 2012 facts rejected |

**Revaluation before unlock.** Recovered claims now flow through
`recompute_equity_bridge_after_claim_recovery`: enterprise values/forecast discounting are
preserved and only claim-bridge component deltas are applied using the production equity-bridge
policy, with double-counting controls (finance leases embedded in total debt not deducted again;
US-GAAP operating leases in operating expense for FCFF and not EV claims; short-term investments
already inside combined cash not added again; corroborated absence never becomes a numeric
deduction). Each recovered claim records before/after component and delta. The five recovered
valuations keep their intrinsic values **unchanged** because the recovered items were either
verified zero/absence or already included by policy (e.g., Broadcom's 1,159m lease claim is a
US-GAAP operating lease already expensed in FCFF, delta 0; short-term investments already in
cash), and the recomputation metadata proves this rather than merely updating labels: ASML
411.55, Microsoft 373.39, Amazon 119.77, Broadcom 157.47, Meta 498.31 per share.

**Outcome.** All five profile unresolved-claim lists become empty; capital-claims
`equity_bridge_ready=True`; publication-gate blockers clear; `point_estimate_publishable=True`.
Portfolio rebuild offline: publishable valuations **5 → 10**, publishable share of
research-eligible NAV **23.10% → 46.26%**; withheld full-research valuations **5 → 0**. Remaining
allocation blockers are separate safeguards (validated adversarial highs, model uncertainty/low
financial-data quality for AVGO), not publication/claim-bound uncertainty. Peer estimates remain
non-publishable sensitivity only; absence is never converted to a numeric zero.

**Statements-only conversion extension.** The same generic recovery now records a corroborated
absence for short-term investments/marketable securities only when complete primary statements
and notes contain no such terminology (value None, never numeric zero), and derives a missing
pretax-income/cash-tax-rate forecast anchor from the reported accounting identity
`NetIncome = PretaxIncome − IncomeTaxExpense` and reported cash/income taxes paid with explicit
provenance. Share-count facts reported in millions are no longer divided by one million a second
time. Shared-package recovery mutations return the corrected package consistently to
`analyze_ticker`. Together these unblocked the McDonald's statements-only preflight (canonical
restaurant/franchise classification, complete conditional valuation, publication allowed;
allocation still governed by separate manual-review and peer-sample safeguards).

## WP3 — Expected-return bounds

**Defect.** `scenario_return` used different convergence assumptions for central (partial 0.5)
and bull (full 1.0), so for a material overvalued issuer (Netflix) the improved-value scenario
returned *less* than central: baseline portfolio triple expected **-3.6979%**, downside
**-5.8045%**, upside **-5.5526%** (`central > upper`). The bear leg was separately clipped to
central, hiding the inconsistency.

**Repair.** Bear, central and bull vary only the present-value uncertainty multiplier
(`1 ± band`) under the same convergence fraction and cap. Ordered bounds are enforced for
convergence ≥ 0: any violation returns explicit refusal (`reason="inconsistent_scenario_bounds"`,
`bounds_inconsistent=True`) with raw values preserved; nothing is mechanically sorted, clipped or
expanded. For contraction cases (negative convergence) higher intrinsic value can lower the
converged return, so the two shocks are labelled non-ordered independent economic shocks
(`cagr_value_impaired/improved`) and no ordered bound triple is emitted; contraction paths that
imply a negative terminal share price are refused explicitly. `bounded_expected_return` refuses
inconsistent hand-built rows and caps bounds monotonically, keeping uncapped values and
`bounds_semantics`/capped status visible. Integrated headline rows carry the refusal reason,
bound semantics, capped/uncapped status and distribution state rather than only nested horizons.

**Reconstruction (Netflix frozen document, P0=65.61, V0=35.169862, band 0.35, c=0.5, 5y).**
Old improved-value leg (convergence 1.0) annualized **-4.8370%**, below central **-3.6979%**.
New same-convergence triple: impaired **-6.1746%** ≤ central **-3.6979%** ≤ improved
**-1.4526%** (cumulative figures preserve ordering). The rebuilt portfolio report with snapshot
inputs reports Netflix downside **-5.80%** / expected **-3.70%** / upside **-1.76%**. Invariant
checks across all publishable rows pass; inconsistency count **1 → 0**.

## WP4 — Distribution evidence and return policy

New deterministic `analysis/distributions.py` extracts ordinary dividends, special dividends,
total dividends paid, share repurchases/issuance, share-count evolution and SBC from the cached
financial package and CIK-matched cached SEC companyfacts with filing/as-of cutoff filtering,
explicit tag/period/unit/currency/form/accession/locator provenance and raw-vs-derived labels.
Broad totals that may embed specials are distinguished from ordinary-specific totals and specials
removed where evidenced; interim ordinary DPS/declarations inform classification and forecast;
issuer policy requires actual issuer/filing/board/guidance provenance (analyst/commentary prose
never qualifies); splits, ADS ratios and FX conversions are applied; yields use the exact
scenario initial price in the valuation/reporting currency. Missing/stale data never becomes a
verified non-payer, and old/current evidence contradiction (initiation/suspension/interim positive)
blocks verified non-payer or forecast use.

| Issuer | Distribution state | Forecast basis |
|---|---|---|
| Alphabet (ABEC) | `payer_with_forecast_evidence` | Interim ordinary-dividend continuity; conditional hold-current DPS 0.83 |
| NVIDIA (NVD) | `payer_with_forecast_evidence` | Multi-year ordinary history; conditional hold-current DPS 0.04 |
| Microsoft (MSF) | `payer_with_forecast_evidence` | Multi-year ordinary history; conditional hold-current DPS 3.64 |
| ASML | `payer_with_forecast_evidence` | Multi-year ordinary history; split/ADS/FX-adjusted USD DPS 7.012 |
| Broadcom (1YD) | `payer_with_forecast_evidence` | Multi-year ordinary history; conditional hold-current DPS 2.60 |
| Meta (FB2A) | `payer_with_forecast_evidence` | Interim ordinary-dividend continuity; conditional hold-current DPS 2.10 |
| Micron (MU) | `payer_with_forecast_evidence` | Explicit management continue policy; conditional hold-current DPS 0.53 |
| Netflix (NFC) | `verified_non_payer` | Complete current dataset with no ordinary-dividend tag/references; verified zero distribution |
| Adobe | `verified_non_payer` | Verified zero distribution |
| Amazon (AMZ) | `verified_non_payer` | Verified zero distribution |

Forecast distributions are explicitly conditional **hold-current nominal ordinary DPS** with no
growth extrapolation; special dividends are never extrapolated; missing/insufficient/stale states
stay price-only with explicit state. Buybacks are recorded as evidence but never added as yield
(the existing share-count factor models dilution/buybacks once); where the DCF lacks a share
forecast no buyback yield is fabricated. The simple-additivity convention (non-reinvested cash
distributions added once to price return) is explicitly labelled as an approximation when the full
cash/share-count bridge is unavailable; no implied-payout WACC-growth shortcut is enabled. Memo:
price 100, 3% yield, five years → 15% cumulative distribution contribution before compounding; no
double counting with share growth. The four states and balance-sheet/payout limitations are
propagated into integrated expected-return rows and company reports.

## Related verification

- Production offline rebuild: 10 publishable valuations, 46.26% of research-eligible NAV, 0
  allocation-eligible; all publishable expected-return triples ordered (baseline warning 1 → 0).
- Component tests: `test_m7_5_6_claim_evidence`, `test_m7_5_6_revalidation_integration`,
  `test_m7_5_6_short_term_investments_absence`, `test_m7_5_6_distributions`,
  `test_m7_5_6_expected_returns`, plus existing reconciliation/returns/portfolio suites (see
  `m7_5_6_component_testing.md`).
- Independent numerical reconstruction for selected companies is recorded in
  `m7_5_6_financial_quality.md`.
