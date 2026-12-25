# Milestone 7.5.2B — Acceptance

Date: 2026-12-28. Branch: `feat/financial-reconciliation` (not merged into `main`). Same frozen portfolio snapshot/as-of 2026-12-25 and 47 research-eligible issuers as the 7.5.2 final pass. No complete company research was rerun; one integrated offline coverage rebuild (`m7_5_2b_after/portfolio-analyze.json`). Live AI calls: **0**, AI spend **€0.00** of the €0.25 budget. Targeted public primary-data refresh used only free SEC companyfacts/submissions cached through the existing HTTP cache; no paid provider, no broker sync.

## 1. Before / after readiness table (issuer counts and NAV-weighted)

Denominators: research-eligible operating NAV (47 issuers); applicable NAV shown where a capability applies only to a business model. All percentages are from `docs/audit/m7_5_2b_portfolio_coverage.json`.

| Metric | Before (7.5.2 final) | After (7.5.2B) |
|---|---:|---:|
| Eligible operating issuers | 47 | 47 |
| Financial statements available (basic research ready) | 41/47 (87.23%; 88.57% NAV) | 41/47 (87.23%; 88.57% NAV) |
| Historical cash-flow readiness | 39/47 (82.98%; 87.58% NAV) | 39/47 (82.98%; 87.58% NAV) |
| Direct independent reconciliation (grade A) | 4/47 (8.51%; 1.49% NAV) | **37/47 (78.72%; 81.11% NAV)** |
| Independent component-based reconciliation (grade B) | 0 | 0 |
| Independently corroborated derivation (grade C) | 0 | 0 |
| Identity-only derivation (grade D) | 25+ (represented as derived in 7.5.2) | **5/47 (10.78% NAV)** |
| Unresolved/inconsistent (grade E) | 4 not checked + 11 income material differences in legacy reconciliation | **2/47 (2.64% NAV)** |
| Verified financial debt | 39/44 matched | **37/44 matched (82.45% applicable matched NAV; 78.31% of research NAV)** |
| Verified cash and investments | not separated | **22/44 (69.92% applicable matched NAV)** |
| Resolved minority interests | — (24 blocked) | **31/44 (80.79% NAV)**, 13 unresolved (13.75% NAV) |
| Resolved preferred claims | — (20 blocked) | **36/44 (88.73% NAV)**, 8 unresolved (5.80% NAV) |
| Resolved lease obligations | — (2 blocked) | **39/44 (88.89% NAV)**, 5 unresolved (5.65% NAV) |
| Resolved short-term investments | — (17 FCFF blocked) | **22/44 (69.92% NAV)**, 22 unresolved (24.61% NAV) |
| Enterprise valuation readiness | not reported separately | **30/47 (63.83%; 74.92% NAV)** |
| Common-equity bridge readiness | not reported separately | **14/47 (29.79%; 55.50% research NAV)** |
| Conventional FCFF valuation readiness (applicable) | 0/38 (0.00% applicable NAV) | **14/38 (36.84% issuers; 62.94% of applicable 88.17% NAV)** |
| Specialized methodology readiness | 1/6 (16.67%; 12.92% applicable NAV) | **3/6 (50.00%; 25.71% applicable NAV)** — BNP bank, Realty Income REIT, W.P. Carey REIT |
| Mathematically computed valuations (existing full analyses) | 10 publishable | 10 publishable (all independently evidenced/recovered; no new full research) |
| Diagnostic-only valuations | 0? existing non-publishable statements-only; no new valuations | unchanged; statements-only issuers have no fabricated valuations |
| Publishable valuations | 10/47 (46.26% NAV) | **10/47 (46.26% NAV)** — all 10 affirmative, claims complete |
| Company-specific expected returns | 10/47 | **10/47** |
| Valuation-driven allocation eligibility | 0/47 | **0/47** (separate adversarial/manual/forecast gates unchanged) |
| REIT primary FFO/AFFO evidence | 0 | **2 issuers** (Realty Income FFO/AFFO reconciled; W.P. Carey FFO/AFFO disclosed-only) |

Reconciliation grade hierarchy after: **A 37 (81.11% NAV), B 0, C 0, D 5 (10.78%), E 2 (2.64%)**. Before legacy reconciliation categories were: independent identities 4, derived identities 25, material differences 11, not checked 4. Only A/B/C are counted as independently reconciled.

## 2. Attribute improvements (kept separate)

- **Newly acquired public documents:** free SEC companyfacts/submissions cached for legacy matched issuers to recover previously missing public observations; no new company research/AI. Primary 10-K texts were already cached for claim/FFO parsing. No improvement is attributed to acquisition when it came from logic changes.
- **Recovered existing observations:** **469 observations** recovered from cached public facts/text; **109 liability observations**; **54 filing-text claim evidence items** (minority/preferred/short-term investments/lease and REIT FFO/AFFO). No existing non-missing value was overwritten; conflicts recorded.
- **Improved accounting extraction/normalization:** total liabilities, current/noncurrent liability component reconstruction, preferred shares authorized/issued/outstanding and value, NCI equity subtotal difference, restricted cash, marketable securities/short-term investments, audited report balance-sheet/equity-section text, REIT FFO/AFFO component reconciliation.
- **Correct economic applicability:** liabilities never debt; authorized-unissued preferred creates no obligation; operating leases vs finance leases/IFRS16; short-term investments included in other current assets not added separately; bank funding distinct from industrial debt; REITs/banks not forced into industrial capex.
- **Corrected readiness logic:** independent balance-sheet verification separated from methodology-specific financial sufficiency (AMZN identity-only grade D still method-ready because all valuation claims verified); FCFF readiness no longer requires an unavailable total-liabilities presentation line when valuation inputs are verified. This accounts for a large part of the readiness increase and is not attributed to financial acquisition.
- **Corrected peer claim bounds:** removed legacy missing-to-zero defaults for peer minority/preferred/lease metrics; no claim bound relies on fabricated peer zeros.

## 3. Acceptance objectives

| Objective / aspirational target | Result | Status |
|---|---|---|
| Substantial improvement in independent reconciliation from genuine evidence | 4 → **37** issuers; 1.49% → **81.11%** NAV | Met |
| Substantial reduction in unresolved minority and preferred claims | minority 24 blocked → 13 unresolved (80.79% NAV resolved); preferred 20 → 8 (88.73% NAV resolved) | Met |
| Material improvement in enterprise/common-equity valuation readiness | enterprise 30/47 (74.92% NAV); common equity/FCFF 14/47 (62.94% applicable NAV) | Met |
| Explicit reconciliation of all ten publishable valuations with readiness requirements | All 10 traced; all 10 claim-complete/publishable; 9 grade A, AMZN grade D presentation-only with method-specific sufficiency; no unexplained contradictions | Met |
| No unsupported accounting observations; no circular reconciliation; no double counting | Provenance/hierarchy/circular flags in outputs; 24 mandatory tests pass; no plugs; no liabilities-as-debt; no duplicate cash/investments/leases/debt | Met |
| Independently testable accounting components | 4 isolated stages + component tests + accuracy script; zero external/AI; <0.4 s stage recomputation | Met |
| No weakening of existing safeguards | Publication/allocation gates unchanged; unbounded material claims still block authoritative publication; allocation remains 0 | Met |
| ≥70% applicable issuer NAV independently corroborated balance-sheet reconciliation | **81.11% NAV** | Met |
| ≥80% applicable issuer NAV adequately resolved financial debt and cash claims | debt **82.45% NAV** (met); cash + investments **69.92% NAV** (unmet; short-term investments unresolved 24.61% NAV) | Partially met |
| ≥60% conventional operating-company NAV with sufficient accounting evidence to attempt conventional valuation | **62.94% of applicable NAV** | Met |

## 4. Remaining blockers (prioritized by financial impact)

1. **Short-term investments / cash-investments unresolved — 22 matched packages, 24.61% NAV.** Many are legacy packages lacking cached current annual report text or standardized tags; some public disclosures exist in current assets/other current assets or combined cash+marketable-securities lines. Further deterministic primary-document extraction/acquisition could resolve; missing is never zero-filled.
2. **Minority interest unresolved — 13 packages, 13.75% NAV.** Mostly legacy statements-only packages without cached filing text/equity statements; public evidence may exist in audited annual reports. Requires additional primary-document extraction or accounting judgment on applicability; not an entitlement issue.
3. **Financial debt unresolved — 7 packages, 12.09% NAV.** Includes bank/legacy packages where industrial debt tags do not apply or raw evidence is incomplete; bank funding readiness uses specialized observations. Requires bank-specific/legacy extraction.
4. **Identity-only balance-sheet liabilities — 5 packages, 10.78% NAV.** Presentation-limit issue (no reported total liabilities); not a valuation blocker when debt/cash/claims are independently verified, but independent balance-sheet reconciliation remains grade D. AMZN is the demonstration case.
5. **Preferred stock unresolved — 8 packages, 5.80% NAV.** Public disclosures likely exist in annual reports; legacy packages lack cached filing text. Requires targeted filing-text extraction.
6. **Lease liabilities unresolved — 5 packages, 5.65% NAV.** Legacy/annual-only packages; need presentation-compatible lease notes; operating lease treatment must not become debt automatically.
7. **Missing compatible analysis — 3 issuers, 5.46% NAV.** Genuinely unsupported investable issuers from 7.5.2 (PDF-only/ambiguous identity/non-SEC source).
8. **Legacy grade E extraction — 2 packages, 2.64% NAV.** TSM and NU legacy statements-only caches lack current balance-sheet observations; requires legacy extraction repair.
9. **Specialized REIT evidence — 2 of 4 REITs missing FFO/AFFO** (VICI/ADC); O and WPC resolved from cached 10-K; supplemental/earnings-release acquisition for VICI/ADC could resolve.
10. **Allocation eligibility 0/47 and remaining 37 non-publishable issuers:** operational forecasting/management evidence, peer discovery, adversarial/manual-review gates — belongs to subsequent forecasting/management milestone, not accounting correction.

## 5. Answers to the milestone questions

1. **Why did ten companies previously have publishable valuations despite zero conventional FCFF readiness?** Because 7.5.2 statement completeness required independent balance-sheet reconciliation and all priority claims resolved on unrefreshed frozen packages, while analysis eligibility/publication used a narrower reconciliation definition (annual anchor + required bridge actuals + bounded optional claim uncertainty) and established FCFF/peer methodologies with existing forecasts. Frozen packages lacked recovered liabilities/claims, and cached peer claim metrics had missing-to-zero defaults. After recovery and unification: all 10 have recovered evidence/claims, 9 are grade A, AMZN is grade D presentation-only with verified valuation inputs; all 10 are now both method-specific FCFF-ready and affirmatively publishable.
2. **Which financial observations were genuinely recovered?** 469 previously missing observations across packages, including 109 liability observations, total liabilities/current-noncurrent components, minority/NCI evidence, preferred shares issued/outstanding/value, short-term investments/marketable securities, restricted cash, partner/consolidated cash observations, D&A components, and issuer-reported REIT FFO/AFFO plus reconciliation components (Realty Income 3,860.3m FFO / 3,885.9m AFFO reconciled to disclosed components).
3. **How many accounting statements now reconcile independently?** **37 of 47 issuers (78.72%), 81.11% of research-eligible NAV** (grade A direct reported-liability reconciliation). Component-based B/C were not needed because direct liabilities were recovered for all recoverable cases; 5 remain identity-only D (10.78% NAV), 2 unresolved E (2.64% NAV).
4. **Which missing capital claims were resolved and through what evidence?** Minority: 31 issuers/80.79% NAV resolved through reported NCI/VIE facts, equity-subtotal difference, explicit zero/equity evidence, or audited report NCI review (GOOG $3.4bn NCI verified). Preferred: 36 issuers/88.73% NAV resolved through share issued/outstanding zero, value zero, or audited balance-sheet equity-section/authorized-unissued review (10-K text; authorized-unissued = no obligation). Leases: 39/88.89%; debt: 37/82.45%; short-term investments: 22/69.92% (including NVDA 51,951m, AMZN 36,219m, MU 5,070m; AVGO/MU included-in-other-current-assets evidence where applicable).
5. **How many companies now possess sufficient financial information for economically defensible valuation?** Method-specific enterprise readiness: **30/47 (74.92% NAV)**; common-equity/conventional FCFF readiness: **14/47 (62.94% of applicable 88.17% NAV, 36.84% of 38 applicable issuers)**; specialized readiness: **3/6** (BNP, Realty Income, W.P. Carey; 25.71% applicable NAV). This measures accounting evidence sufficiency, not complete forecasts, publication (10 valuations, 46.26% NAV) or allocation (0).
6. **Which remaining blockers require additional financial data?** Short-term investments/cash-investments (24.61% NAV), minority interest (13.75%), financial debt (12.09%), preferred (5.80%), leases (5.65%), 2 grade-E legacy packages (2.64%), 3 missing compatible research issuers (5.46%), and REIT FFO/AFFO for two REITs. Most are public-evidence retrieval/extraction gaps (legacy packages lacking cached annual-report text or standardized tags), not paid entitlements; NOVATEK remains acknowledged inaccessible.
7. **Which remaining blockers concern operational forecasting rather than accounting?** Allocation eligibility 0/47, company-specific expected returns beyond the 10 published valuations, and any publishable valuation for statements-only companies require management forecasts, forecasts consistency, peer/industry context, adversarial review and economic validation; these are forecasting/management-milestone work, not financial statement reconciliation.
8. **Can these components now be independently tested without launching the complete pipeline?** Yes. `run-stage --stage {financial-reconciliation,capital-claims,equity-bridge,reit-financials}` with frozen evidence and `--offline --mode recompute`, plus the 24-case unit suite and accuracy script, execute in <0.35 s per stage (accuracy verification ~9 s for six companies), 0 external calls and 0 AI calls; isolation tests confirm no research/valuation/optimization stages are invoked.
9. **Is the financial foundation sufficient to proceed to 7.5.3?** Yes for financial statement acquisition/integrity and valuation-input readiness: independent reconciliation covers 81.11% NAV, verified debt/cash core covers most applicable NAV, conventional FCFF accounting sufficiency covers 62.94% of applicable NAV, and all publishable valuations are reconciled with readiness requirements. Before broad actionability, 7.5.3+ should address the remaining legacy/claim evidence gaps (short-term investments, minority/preferred/lease notes), produce standardized multi-period reconciliations and forecasts/management evidence, and keep allocation gated until those requirements are affirmatively met.

## 6. Verification and deliverables

- Deliverables: `docs/02_development_plan/milestone_7.5.2b.md`; `m7_5_2b_reconciliation.md`, `m7_5_2b_capital_claims.md`, `m7_5_2b_readiness_consistency.md`, `m7_5_2b_financial_accuracy.md`, `m7_5_2b_component_testing.md`, this acceptance; machine-readable `m7_5_2b_portfolio_coverage.json`, `m7_5_2b_financial_accuracy_results.json`, `m7_5_2b_component_testing_results.json`; private `.cache/audit/m7_5_2b_issuer_inventory.json`.
- 24 mandatory cases pass; component regression/accuracy commands pass; full offline regression, ruff and pylint results reported in the final summary. Existing baseline warnings are preserved separately.
