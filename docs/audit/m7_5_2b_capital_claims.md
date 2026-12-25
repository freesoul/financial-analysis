# Milestone 7.5.2B — Capital claims, financial debt, cash and leases (WP5-WP10)

Date: 2026-12-28. Shared production implementation: `invest.analysis.financial_reconciliation.assess_capital_claims`; extraction improvements in `invest.valuation.data` and `invest.analysis.financial_reconciliation`. Aggregate coverage: `docs/audit/m7_5_2b_portfolio_coverage.json`.

## 1. Claim resolution before/after

Counts are among the 44 matched research-eligible packages; NAV percentages use total research-eligible NAV (the 3 issuers without compatible analysis are 5.46% NAV and are not counted as resolved claims).

| Claim | Before 7.5.2B | Resolved after | Resolved NAV | Unresolved after | Unresolved NAV |
|---|---:|---:|---:|---:|---:|
| Minority / non-controlling interest | 24 issuers blocked | **31** | 80.79% | 13 | 13.75% |
| Preferred equity | 20 issuers blocked | **36** | 88.73% | 8 | 5.80% |
| Lease obligations | 2 issuers blocked | **39** | 88.89% | 5 | 5.65% |
| Financial debt | 4 issuers blocked | **37** | 82.45% | 7 | 12.09% |
| Short-term investments | 17 FCFF blocked | **22** | 69.92% | 22 | 24.61% |

(Counts include claims independently verified before and after; the improvement is from recovered source evidence and correct applicability, not from relaxing safeguards.)

## 2. Evidence and economic treatment

### Minority / non-controlling interests (WP5)
- Recovered from reported NCI/VIE tags (`NoncontrollingInterestInVariableInterestEntity`, `MinorityInterest`), independent equity-subtotal difference (`equity_including_nci − parent equity`), or explicit audited-report statements.
- Status vocabulary distinguishes `directly_verified` (e.g., Alphabet NCI $3.4bn from FY2025 facts/text), `independently_derived` (equity subtotal difference), `explicitly_zero` (e.g., parent equity equals total equity), `economically_inapplicable` (full audited report contains no NCI line or note), and `missing_and_unresolved`.
- When consolidated equity includes NCI, parent common equity is reduced by NCI **once**. The conservative common-equity floor uses the reconciliation-selected equity basis (parent-only vs total including NCI) and never double-deducts NCI. For GOOG: reported stockholders' equity 415,265m includes NCI 3,400m → parent common equity 411,865m.
- Book value is used only as a disclosed accounting basis, not as an assertion of market value; unresolved NCI is not assumed zero.

### Preferred equity and senior claims (WP6)
- Added extraction of `PreferredStockSharesAuthorized`, `PreferredStockSharesIssued`, `PreferredStockSharesOutstanding` and use of `PreferredStockValue`/IFRS preference concepts.
- **Authorized but unissued** preferred stock creates no deduction; explicit zero issued/outstanding (share tags or audited report text) creates `explicitly_zero` (0 value, no bridge deduction). Examples recovered: Alphabet, NVIDIA, Netflix, Broadcom, Adobe, Amazon (explicit “No preferred stock was outstanding”), Meta/Microsoft/ASML/Micron (audited balance-sheet equity-section review shows no preferred class/authorized-only class; classified `economically_inapplicable`).
- Outstanding preferred stock (when reported >0) is a verified senior equity claim deducted once in the equity bridge; no double deduction with debt/diluted shares.
- Unresolved preferred remains explicit for 8 packages (5.80% NAV), mostly legacy packages without cached annual-report text.

### Financial debt reconstruction (WP7)
- Financial debt is reconstructed only from debt observations/components; **total liabilities are never substituted**. Status is `directly_verified` or `independently_derived`; absent debt is `missing_and_unresolved`.
- `total_liabilities` is retained separately as a balance-sheet presentation claim with economic treatment `balance_sheet_reconciliation_only_not_valuation_debt`.
- Debt subtotal check `TotalFinancialDebt = Current + LongTerm` prevents adding a subtotal and its components twice; component-derived debt is marked non-independent for self-validation. Bank operating funding (deposits/loans/debt securities) is kept distinct from industrial gross debt; banks do not inherit industrial debt/capex requirements.
- Unresolved financial debt remains for 7 matched packages (12.09% NAV), predominantly bank/legacy packages where industrial debt tags do not apply or raw evidence is incomplete; bank specialized readiness uses bank funding observations instead.

### Cash, investments and non-operating assets (WP8)
- Combined `cash_and_investments` is used once; if `cash_and_equivalents` and `short_term_investments` are separately present, combined is derived and marked circular for reconciliation. The bridge never adds combined plus its components.
- `short_term_investments` recovered from company facts (`MarketableSecuritiesCurrent`) and from audited balance-sheet text (e.g., NVDA marketable securities 51,951m; AMZN 36,219m; MU 5,070m). For AVGO/MU contexts where short-term investments are disclosed within other current assets, status is `already_included_elsewhere` (no separate addition).
- Restricted cash is a separate claim/observation (`restricted_cash`) and excluded from unrestricted excess cash; it is not automatically treated as excess cash. Financial-institution cash is not treated as industrial excess cash.
- Remaining short-term-investment ambiguity (24.61% NAV) is explicitly a missing-evidence/legacy-extraction gap, not zero-filled.

### Lease and debt-like obligations (WP9)
- US GAAP operating leases are retained as operating expense (not an EV debt deduction); finance leases are debt, and when `debt_includes_finance_leases` is true the lease liability is marked `already_included_in_financial_debt` and not deducted again. IFRS 16 lease liabilities are treated as debt-like only when not already inside reported debt.
- `operating_lease_liabilities`, `finance_lease_liabilities`, `lease_liabilities`, lease expense policy and `debt_includes_finance_leases` are preserved with provenance.
- Other debt-like obligations (pension, ARO, deferred acquisition payments, etc.) are only claims when explicitly observed; provisions are not blanket-classified as debt.

## 3. Materiality and aggregate uncertainty (WP10)

- Existing 15% equity threshold is retained for audit but **not used as the sole materiality test**. Materiality records each claim's % of base equity, % of enterprise value, per-share effect, % of expected equity return where available, and aggregate known claim exposure; `legacy_aggregate_material` flags when individually immaterial claims become material in aggregate (e.g., three 10%-of-equity claims sum to 30%).
- Unresolved priority claims are reported separately from operating-forecast uncertainty; an unbounded material equity-bridge claim prevents common-equity bridge readiness and authoritative publication; bounded/immaterial disclosure remains explicit. No circular use of an uncertain valuation to establish the threshold permitting its own publication: sensitivity/multiple lenses are reported.
- Conservative common-equity floor is monotone: increasing a senior claim reduces the floor; introducing an unresolved priority claim makes the floor `None` (cannot be asserted upward) rather than increasing it.

## 4. Remaining claim blockers (prioritized by NAV impact)

1. **Short-term investments unresolved — 22 matched packages, 24.61% NAV** (public evidence often exists in annual-report current-asset lines or combined cash/marketable-securities concepts; needs further deterministic extraction/targeted document acquisition for legacy packages).
2. **Minority interest unresolved — 13 issuers, 13.75% NAV** (mostly legacy packages lacking cached filing text/tags; public evidence may exist in audited reports/equity statements).
3. **Financial debt unresolved — 7 issuers, 12.09% NAV** (bank funding vs industrial debt distinction or incomplete legacy extraction).
4. **Preferred stock unresolved — 8 issuers, 5.80% NAV** (legacy packages without cached annual report text; absence of a standardized tag is not treated as zero).
5. **Lease liabilities unresolved — 5 issuers, 5.65% NAV** (legacy/annual-only packages; operating expense vs debt classification must remain presentation-compatible).

These are public-evidence/extraction/accounting-presentation blockers, not missing paid-provider entitlements. No AI was used to interpret any claim in this pass.
