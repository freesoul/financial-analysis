# Milestone 7.5.2B — Financial statement reconciliation (WP1/WP3/WP4)

Date: 2026-12-28. Scope: frozen recorded financial packages plus cached public primary facts/filings; no complete company research; no live AI. Machine-readable aggregate: `docs/audit/m7_5_2b_portfolio_coverage.json`; private issuer matrix: gitignored `.cache/audit/m7_5_2b_issuer_inventory.json`.

## 1. Result

| Reconciliation hierarchy | Before 7.5.2B | After 7.5.2B | Research-eligible NAV |
|---|---:|---:|---:|
| A — direct independent reconciliation (reported assets, liabilities, equity) | 4/47 issuers (1.49% NAV) | **37/47 issuers** | **81.11%** |
| B — independent component reconstruction (current + non-current liabilities) | 0 | 0 (all recoverable cases had direct total liabilities) | 0.00% |
| C — independently corroborated derivation | 0 | 0 | 0.00% |
| D — identity-only derivation (assets − equity; not independent) | 25+ | **5 issuers** | 10.78% |
| E — inconsistent / unresolved | 5+ (including missing liabilities) | **2 issuers** | 2.64% |

Target: ≥70% of applicable issuer NAV with independently corroborated balance-sheet reconciliation. **81.11% NAV (78.72% of research-eligible issuers) now meets the target** through direct reported-liability evidence. No identity-only derivation is counted as independent.

## 2. What was recovered and how

- Targeted public acquisition refreshed **cached SEC companyfacts and submissions** for legacy matched issuers through the existing cached HTTP/data layer (free SEC public data, no new paid provider; no full research). **469 previously absent observations** were recovered across packages, including **109 liability-related observations**.
- Companyfacts liability tags (`Liabilities`, and where present `LiabilitiesCurrent` + `LiabilitiesNoncurrent` for component reconstruction) were re-extracted with the existing production extractor; reported liabilities were merged into frozen packages only where absent, preserving existing values and recording conflicts.
- Cached audited annual reports (10-K/20-F/ESEF) were used deterministically for claim evidence, balance-sheet line observations (e.g., marketable securities/short-term investments), and REIT supplemental disclosures; no values were inferred from missing rows.
- Reconciliation is now an explicit hierarchy (`invest.analysis.financial_reconciliation.reconcile_financial_statements`):
  - **A** direct: reported total liabilities + reported equity reconcile to assets within tolerance; independent.
  - **B** component reconstruction: current + non-current liabilities independently reconstruct total liabilities; independent.
  - **C** independently corroborated derivation: identity-derived value corroborated by compatible disclosed subtotals; independent.
  - **D** identity-only: liabilities = assets − equity; check marked circular and never independent.
  - **E** inconsistent/unresolved: missing components or material residual.
- Financial debt never uses total liabilities. Debt reconstruction and non-circular checks cover: assets = liabilities + equity, current + non-current liabilities, parent equity + NCI = total equity, debt subtotal = current + long-term components, revenue/cost/gross profit only when gross profit is reported (derived gross profit is marked circular), pretax/tax/net income, net income attribution, cash-flow component sum, and combined cash/investments not counted twice.
- Residual accounting differences are reported without plugs: currently **10 income-statement tax/pre-tax/net-income residuals** (presentation/definition differences, reported separately from balance-sheet grade) and **1 equity/NCI check** residual; no material balance-sheet identity residual remains for grade A issuers.

## 3. Economic interpretation of the remaining presentations

- **AMZN (grade D)**: the audited balance sheet does not present a separately tagged total-liabilities line, so liabilities are identity-only derived (`406,977m` presentation value) and are *not* claimed as independently reconciled. All valuation-relevant claims (financial debt, cash/marketable securities, minority interest, preferred stock, lease/operating obligations) are independently verified; consequently enterprise/common-equity method sufficiency is true even though independent balance-sheet reconciliation is not. This demonstrates the required separation between independent balance-sheet verification and valuation-method financial sufficiency; the presentation convention is not made a universal valuation blocker.
- **KO, RACE, MCD, Suncor (grade D)**: public filings report insufficient separately tagged liability subtotals for A/B/C; identity-only remains explicitly grade D. Their method readiness is separately reported and blocked where verified debt, cash/investments or claims are missing.
- **2 grade E legacy packages** (TSM and NU statements-only caches): current-period balance-sheet observations in the frozen package are incomplete/incompatible for independent reconciliation; root cause is legacy cache/extraction incompleteness rather than a market-data provider issue. Further targeted extraction of their cached primary facts is required.

## 4. Aspirational target assessment

- Independently corroborated balance-sheet reconciliation: **81.11% NAV** vs ≥70% — met.
- Adequately resolved financial debt and cash claims: verified financial debt **82.45% NAV** (met ≥80%); verified cash and investments **69.92% NAV** — **unmet** because short-term investments are unresolved for 22 matched packages (24.61% NAV). Investigation shows a mixed root cause: marketable securities/short-term investments separately disclosed for some issuers were recovered from primary text (NVDA, AMZN, O, MU); for others they are explicitly included within other current assets (AVGO/MU contexts) and not a separate add; the remaining legacy packages lack current filing text or standardized tags and require further primary-document extraction rather than a valuation change.
- Conventional operating-company NAV with sufficient accounting evidence to attempt conventional valuation: **62.94% of applicable NAV** vs ≥60% — met using method-specific sufficiency (basic + historical cash-flow + verified debt + verified cash/investments + resolved applicable priority claims). It does not imply complete forecasts, publishable valuations or allocation eligibility.
