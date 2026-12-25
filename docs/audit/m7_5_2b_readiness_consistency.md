# Milestone 7.5.2B — Readiness consistency: ten publishable valuations vs zero FCFF-ready (WP2/WP11)

Date: 2026-12-28. Evidence: recovered frozen packages and shared production functions; no live AI; no complete company analyses. Detailed provenance: `docs/audit/m7_5_2_publishable_provenance.json`, `docs/audit/m7_5_2b_portfolio_coverage.json`.

## 1. Why previously 10 publishable valuations vs 0 conventional FCFF-ready

The apparent contradiction came from **three different definitions of reconciliation and readiness in different layers**, not from ten unsupported valuations:

1. **Statement-completeness audit (7.5.2)** required *independent balance-sheet reconciliation* (reported total liabilities or component reconstruction) and *all applicable priority claims resolved* before `conventional_fcff_valuation_ready`. Frozen cached packages had not been refreshed with the newly recoverable liability/claim evidence, so:
   - only 4 matched packages had independent balance-sheet reconciliation (the others were identity-only or missing),
   - 24 packages had unresolved minority interest and 20 unresolved preferred stock,
   - hence 0/38 conventional FCFF-ready and 0 common-equity readiness even though 39 were historical-cash-flow ready.
2. **Analysis eligibility (`analysis/eligibility.py`, `analysis/revalidation.py`, `analysis/reliability.py`)** used a different, narrower definition: `financially_reconciled` meant annual availability, required bridge actuals (revenue, operating income, cash, total debt, diluted shares), no unresolved *required* claims and no interim gap. Optional claims (minority, preferred, lease) were evaluated through peer/stale-based claim bounds; a valid bounded optional uncertainty (or peer-explicit-zero bound in cached full analyses) allowed conditional/bounded publication. The ten cached full analyses satisfied this and had affirmative `point_estimate_publishable = true` after the production revalidation fix.
3. **Valuation publication** (`portfolio/expected_returns.py`) requires affirmative eligibility/publication evidence and rejects conditional/unresolved-claim valuations unless uncertainty is explicitly bounded and immaterial. The ten full analyses used the established full-research methodology set (`consolidated_fcff_dcf` + `multi_stage_fade_fcff` + `peer_valuation` where applicable) with forecasts and economic/adversarial validation from the original research; publication was not based on statement completeness alone.

A further real defect was found and fixed: cached peer metrics had defaulted missing minority/preferred/lease fields to **0.0**, creating peer-explicit-zero claim bounds for some unresolved claims. Peer claim metrics now preserve missing as `None`; unresolved claims are only bounded by genuinely reported comparable peer values, and recovered issuer evidence resolves the claims directly for the ten companies.

## 2. Reconciled result for the ten valuations

After shared evidence recovery and readiness separation:

- **All 10 issuers have affirmative publication** (`publishable = true`, status `publishable`), claim status `complete_claims_observed`, no remaining unresolved priority claims, and conventional FCFF readiness **true** in method-specific terms.
- **9 of 10 have independent balance-sheet reconciliation grade A** (GOOG, ASML, NVDA, MSFT, NFLX, AVGO, META, ADBE, MU).
- **AMZN is grade D (identity-only liabilities)** because its audited balance sheet does not present a separately tagged total-liabilities line; all valuation-relevant claims (debt, cash/marketable securities, minority, preferred, operating obligations) are independently verified and its method-specific common-equity bridge is ready. This is a presentation-convention difference, explicitly disclosed, not a material equity-bridge uncertainty. It does not revoke a valuation whose relevant financial claims are verified, and it does not count as independent balance-sheet reconciliation.
- Per-company methods, recovered claims, grade and publication (all affirmative):

| Issuer | Valuation methods used | Balance-sheet reconciliation | Recovered claims (before → after) | FCFF / common-equity readiness | Publication |
|---|---|---|---|---|---|
| ADBE | consolidated_fcff_dcf, multi_stage_fade_fcff, peer_valuation | A | lease_claim, minority_interest resolved; preferred explicit zero | true / true | publishable |
| AMZN | consolidated_fcff_dcf, multi_stage_fade_fcff, peer_valuation | D (identity-only presentation) | minority_interest resolved; preferred explicit zero | true / true (method-specific) | publishable |
| ASML | consolidated_fcff_dcf, multi_stage_fade_fcff, peer_valuation | A | minority/preferred economically inapplicable (audited report review) | true / true | publishable |
| AVGO | consolidated_fcff_dcf, multi_stage_fade_fcff, peer_valuation | A | short-term investments already in other current assets; minority/lease resolved; preferred explicit zero | true / true | publishable |
| GOOG | consolidated_fcff_dcf, multi_stage_fade_fcff, peer_valuation | A | minority interest $3.4bn verified; preferred explicit zero | true / true | publishable |
| META | consolidated_fcff_dcf, multi_stage_fade_fcff, peer_valuation | A | minority/preferred economically inapplicable (report review) | true / true | publishable |
| MSFT | consolidated_fcff_dcf, multi_stage_fade_fcff, peer_valuation | A | minority/preferred economically inapplicable (report review) | true / true | publishable |
| MU | consolidated_fcff_dcf, multi_stage_fade_fcff, peer_valuation | A | minority/preferred resolved; short-term investments 5,070m recovered; lease resolved | true / true | publishable |
| NFLX | consolidated_fcff_dcf, multi_stage_fade_fcff | A | minority resolved; preferred explicit zero; lease resolved | true / true | publishable |
| NVDA | consolidated_fcff_dcf, multi_stage_fade_fcff, peer_valuation | A | minority resolved; preferred explicit zero; marketable securities 51,951m recovered; lease resolved | true / true | publishable |

No valuation was blanket-revoked; none was preserved uncritically. All ten are now consistent with recovered shared financial evidence and explicit methodology-specific requirements. Recovered claim values update eligibility/bridge disclosure; forecast-based valuation outputs were not recomputed (recorded with `valuation_recomputed=false`). Recovered claim materiality was checked relative to base equity: none exceeded the 15% threshold; GOOG NCI $3.4bn is ~0.15% of base equity.

## 3. Unified readiness/publication semantics implemented

Statement completeness now exposes distinct, shared-ready capabilities consumed by component runners and coverage:

1. `basic_fundamental_research_ready` — usable income, balance, cash, share basis, currency/period; preserves preliminary coverage (41/47 issuers, 88.57% NAV).
2. `financial_statements_reconciled` — independent balance-sheet reconciliation grades A/B/C only (37/47, 81.11% NAV; D 5, E 2).
3. `historical_cash_flow_analysis_ready` — applicable complete cash-flow statement + ≥2 cash-flow history periods (39/47, 87.58% NAV).
4. `enterprise_valuation_ready` — conventional applicable model with basic + historical cash-flow + verified financial debt (30/47 overall, 74.92% NAV).
5. `common_equity_bridge_ready` — enterprise inputs + verified cash/investments + share basis + resolved applicable priority claims (14/47, 55.50% research NAV; 62.94% of applicable industrial NAV).
6. `conventional_fcff_valuation_ready` — same as common-equity bridge for conventional industrial model; explicitly not applicable to banks/insurers/REITs.
7. `specialized_methodology_ready` — bank/REIT/insurer-specific observations + basic + independent reconciliation (3/6 specialized issuers: BNP bank; Realty Income and W.P. Carey REIT FFO/AFFO).
8. `diagnostic_valuation_available` — computed valuation remains available when diagnostic; separate from authoritative publication.
9. `point_estimate_publication_eligible` — affirmative eligibility + bounded/immaterial claim bridge (10 valuations, 46.26% NAV).
10. `company_specific_expected_return` — 10 issuers available; `valuation_driven_allocation_eligibility` remains 0/47 (separate adversarial/manual-review/peer/forecast gates unchanged).

Invariants preserved: authoritative common-equity publication is blocked with unbounded material bridge uncertainty; diagnostic values stay labelled; no portfolio authorization follows from missing eligibility status; bounded immaterial disclosure does not imply purchase eligibility; every capability discrepancy is explained by named missing requirements/claims and actual evidence.

## 4. Remaining inconsistency items

- 5 grade-D issuers remain balance-sheet presentation-only (identity-only liabilities); their valuation readiness is decided separately from verified claim inputs. 2 grade-E legacy packages (TSM/NU) require legacy extraction repair.
- The 37 non-publishable issuers are statements-only/no-forecast cases or have unresolved evidence/forecast-management gaps, not suppressed publishable valuations. Allocation eligibility remains 0 because it requires additional publication/forecast/adversarial gates beyond financial readiness (next research milestone).
