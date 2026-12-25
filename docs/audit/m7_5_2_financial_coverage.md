# Milestone 7.5.2 — Portfolio financial coverage (WP14, final verification update)

Date: 2026-12-28 (final offline verification pass). Authority: stored IBKR/eToro snapshots; no broker reauthentication, live synchronization or new acquisition. Individual issuer holdings/amounts are in gitignored `.cache/audit/m7_5_2_issuer_inventory.json`. Machine-readable sanitized aggregates: `docs/audit/m7_5_2_portfolio_coverage.json` (authoritative source for all counts and percentages below).

## 1. Executive result

| Stage | Research-eligible universe | Usable/statement availability | NAV-weighted |
|---|---:|---|---:|
| Milestone 7.5.1 baseline (reported) | 55 rows (pre-dedup) | 24 with statements; 5 publishable valuations; 3 blocked FX/ADS; 0 allocation-eligible | 44.98% statement NAV |
| After identity/dedup/fund/restricted correction + existing cache recovery (no new acquisition) | 47 unique research-eligible operating issuers | 40 available + 1 partial statements; 10 publishable valuations (46.26% NAV) | 92.16% available + 1.05% partial = 93.21% any statement |
| After public primary acquisition (BNP, Rolls-Royce, W.P. Carey) + AEM refresh | 47 unique research-eligible operating issuers | 43 available + 1 partial statements; 44 with annual statements; 10 publishable valuations | **93.49% available + 1.05% partial = 94.54% any statement** |
| Strict package completeness (basic research readiness; presence is never completeness) | 47 unique research-eligible operating issuers | **41/47 = 87.23% usable** (37 usable-not-fully-reconciled + 4 sufficiently-complete-reconciled) + **3 partial** + **3 missing** | **88.57% usable NAV** + 5.97% partial + 5.46% missing |

Targets: ≥80% of research-eligible NAV and ≥70% of issuers with usable financial statements, where publicly accessible. Both remain exceeded: **88.57% usable NAV / 87.23% of issuers**; 94.54% NAV with statement availability including the single partial legacy package (TSM). Denominator changes are explicit and auditable: 55 original rows − 6 duplicate economic issuers across brokers/listings − 1 verified fund (C3M) − 1 acknowledged inaccessible restricted asset (NOVATEK, excluded from research/actionable denominators but preserved in accounting NAV) = **47**.

## 2. Detailed before/after table (sanitized aggregates)

| Metric | Baseline 7.5.1 | Existing evidence only (after WP1-WP5, restricted-aware) | After public acquisition |
|---|---:|---:|---:|
| Research-eligible operating issuers | 55 rows (pre-dedup) | 47 | 47 |
| Verified issuer identity | not available | 46 | 46 |
| Latest annual statements acquired/present | 24 with statements | 40 available + 1 partial + 3 acquired counted unavailable + 3 missing | 44 (of 47) |
| Latest interim statements present | not measured | 30 (of matched packages) | 34 (of 44 matched packages) |
| Five-year annual history available | not measured | 38 | 42 (of 44) |
| TTM statements available | not measured | 30 | 33 (of 44) |
| Income statement complete (business-model applicable) | not measured | 37 | 42 (of 44) |
| Balance sheet complete (business-model applicable) | not measured | 40 | 43 (of 44) |
| Cash-flow statement complete (business-model applicable) | not measured | 34 | 41 (of 44) |
| Reporting currency verified | not measured | 41 | 44 (of 44 packages) |
| Verified currency/ADS basis (non-blocking valuation translation) | not measured | 15 | 15; statements-only packages explicitly do not assert a valuation listing currency/ADS basis |
| Verified financial debt (not total liabilities) | not measured | 39 | 39 (of 44 matched packages; total liabilities never counted as debt) |
| Verified cash and debt | not measured | 39 | 39 (of 44 matched packages; requires verified cash and verified financial debt) |
| Reconciled financial claims (independent reported-identity reconciliation) | not measured | 4 | 4 (of 44); 25 are reconciled only with derived liabilities (not counted as independent); 11 material differences, 4 not checked — all retained as limitations, never plugged |
| Financially usable issuer packages (strict basic readiness) | not measured | 37 usable + 1 partial | **41 usable + 3 partial + 3 missing = 47** (41 = 37 usable-not-fully-reconciled + 4 sufficiently-complete-reconciled) |
| Companies still missing compatible analysis (unsupported investable operating issuers) | 31 rows | 4 operating issuers incl. restricted NOVATEK | **3 operating issuers** (Rheinmetall, Leonardo/LDO, Hermès/RMS; 5.46% NAV); NOVATEK is separately acknowledged inaccessible/restricted |
| Existing valuations revalidated | 5 publishable; 3 FX/ADS blocked | 10 publishable (46.26% NAV); 8/8 previously cached full analyses publishable at component level | 10 publishable; 3 FX/ADS blockers resolved (NFLX/AMZN/ADBE); remaining blockers 37 issuers |
| Allocation-eligible | 0 | 0 | 0 (other gates such as peer/management evidence and unresolved specialist claims remain) |
| Public acquisition provider requests | — | — | 4 live SEC requests for W.P. Carey + 1 issuer-hosted ESEF document each for BNP and Rolls-Royce + 1 SEC refresh for AEM + 1 failed SEC companyfacts probe for RMS (~8 requests); offline replays: 0 requests |
| Cache hits | — | existing caches reused | 1–11 recorded cache hits per offline component replay; shared caches preserved |
| AI calls / expenditure | — | 0 / €0.00 | 0 / €0.00 |
| Runtime (offline component demos) | — | ~0.01–0.2 s per stage | ~0.01–1.2 s per command; integrated portfolio replay ~5–8 s |

Notes: `strict usable` is basic fundamental research readiness: applicable income + balance statements + cash + share basis + verified reporting currency and period; it deliberately does not require complete cash flow, reconciliation or financial debt, preserving preliminary research coverage. The three partial packages are legacy/current extraction gaps (two missing current revenue observations; one statements-only package with missing current balance/cash-flow fields). A `financial_package` object's mere presence is never completeness.

## 3. Capability readiness (business-model aware)

Business-model classification of the 44 matched packages: **38 industrial (88.17% of research-eligible NAV), 4 REIT (3.95% NAV), 2 bank (2.42% NAV)**. Banks and REITs do not inherit industrial capex/D&A requirements: bank cash-flow readiness uses operating cash flow; REIT readiness uses operating cash flow and depreciation/amortisation (industrial capex is not forced); conventional FCFF is not applicable to banks, insurers or REITs.

| Capability | Ready issuers / research-eligible issuers | Ready issuer % | Ready NAV % of research-eligible NAV | Applicable issuers (NAV % of research-eligible) | Ready % of applicable |
|---|---:|---:|---:|---:|---:|
| Basic fundamental research readiness | 41/47 | 87.23% | 88.57% | — | — |
| Financial statement reconciliation | 4/47 | 8.51% | 1.49% | — | — |
| Historical cash-flow analysis readiness | 39/47 | 82.98% | 87.58% | — | — |
| Conventional FCFF valuation readiness | 0/47 | 0.00% | 0.00% | 38 (88.17%) | 0.00% issuer; 0.00% NAV |
| Specialized methodology readiness | 1/47 | 2.13% | 0.82% | 6 (6.36%) | 16.67% issuer; 12.92% NAV |

Capability notes:
- **Financial statement reconciliation** is strictly independent reported-identity reconciliation (reported liabilities + equity + assets, no derived-liability tautology). Legacy packages mostly lack reported total-liabilities extraction in their frozen assets (25 reconcile only with derived liabilities and are labelled `reconciled_with_derived_liabilities`, not fully reconciled). This is a real evidence gap, not a plug.
- **Historical cash-flow analysis** requires basic readiness, applicable complete cash-flow statement and at least two periods with cash-flow history. 39/47 pass; missing reasons include legacy/report-extraction gaps and annual-only packages.
- **Conventional FCFF valuation readiness** requires applicable industrial model + basic readiness + independent reconciliation + historical cash-flow readiness + verified financial debt (never total liabilities) + verified cash and investments + share basis + resolved priority claims (minority interest, preferred claims, leases). Currently **0/47**; the dominant missing reasons are independent reconciliation (36), unresolved minority interest (24), preferred claims (20), historical cash flow (5), verified financial debt (4), basic readiness (3), lease liabilities (2). This communicates that no company currently clears all FCFF claim/evidence safeguards; it is not a failure of the 7.5.2 acquisition targets.
- **Specialized methodology readiness** applies to 6 packages (2 banks, 4 REITs). BNP Paribas is ready using bank-specific observations (customer deposits, customer loans, debt securities, interest/fee income + basic/reconciled). The four REITs lack FFO/AFFO observations (`ffo` missing ×4); the other bank (NU) lacks extracted customer deposits/loans/debt securities/interest income and independent reconciliation. No specialized readiness is claimed without those observations.

## 4. Public acquisition experiment (incremental)

1. **Stage 1 — Existing evidence:** verified identity/cross-listing reuse recovered 23 of the original 31 missing rows from existing caches (17 distinct issuers + 6 duplicate listings); 6 duplicate issuer rows, 1 fund and 1 restricted/inaccessible asset were reconciled out of the research-eligible denominator. Revalidation of cached full documents produced 10 publishable valuations (including the previous 5 and 3 corrected FX/ADS refusals; see `m7_5_2_publishable_provenance.json`).
2. **Stage 2 — Public primary acquisition:** lightweight issuer-level acquisition (no full research, no AI) acquired BNP Paribas (ESEF package), Rolls-Royce (ESEF Inline XBRL) and W. P. Carey (SEC 10-K/10-Q), and refreshed stale AEM from a 2025 40-F.
3. **Stage 3 — Alternative primary sources:** `filings.xbrl.org` was unreachable from this environment (TLS failure); issuer-hosted ESEF packages/Inline XBRL were used. **The current BNP Paribas and Rolls-Royce source registry (`config/issuer_report_sources.json`) contains manually verified document locators** discovered from issuer investor-relations pages and fetched once; **it does not yet demonstrate autonomous international report discovery** (no automatic issuer-IR URL resolver). Rheinmetall remains PDF-only; Hermès SEC is F-6 only; Leonardo's fuzzy SEC link was rejected. These are recorded as public-source/format limitations, not paid-provider needs.
4. **Stage 4 — Targeted AI:** not used; deterministic extraction/reconciliation was sufficient (€0.00 spend).
5. **Stage 5 — Offline downstream revalidation:** completeness, capabilities, reconciliation, claim bounds and cached valuation eligibility were recomputed from frozen evidence; no forecasts or valuations were fabricated for statements-only companies. Integrated portfolio coverage was rerun once offline on the stored snapshot (`m7_5_2_after/portfolio-analyze.json`).

### Observations recovered from new public acquisition

- **BNP Paribas (bank, EUR, IFRS):** revenue 51,223m; operating income 16,296m; net income 12,858m; operating cash flow 46,571m; cash 204,833m; debt securities 173,933m + subordinated debt 34,468m = total debt 208,401m; assets 2,792,981m; liabilities 2,660,808m; equity 132,173m; customer deposits 1,075,564m; customer loans 897,358m; interest income 71,532m; fee commission income 17,727m; derived diluted shares 1,188.05m; period 2025-12-31; independently reconciled; bank specialized readiness true.
- **Rolls-Royce (industrial, GBP, IFRS):** revenue 21,207m; operating income 4,468m; net income 5,836m; operating cash flow 4,565m; capex 621m; depreciation/amortisation 737m (derived from disclosed cash-flow adjustment components); cash 6,244m; short-term investments 282m; total debt 4,272m (current 1,426m + non-current 2,846m); assets 38,115m; liabilities 35,362m; equity 2,753m; derived diluted shares 8,448.08m; period 2025-12-31; reconciled.
- **W. P. Carey (REIT, USD, US GAAP):** revenue 1,716.485m; operating income 796.079m; net income 466.359m; operating cash flow 1,282.319m; depreciation/amortisation 521.127m; cash 155.329m; assets 17,990.232m; liabilities 9,856.09m; equity 8,118.257m; minority interest 15.885m; total debt 8,722.69m; diluted shares 221.112m; TTM revenue 1,828.421m / net income 650.96m / OCF 1,243.205m; reconciled; REIT capex not forced; FFO/AFFO missing so specialized methodology not claimed ready.
- **AEM refresh:** fresh FY2025 40-F statements replaced stale 2012 20-F cache; complete/reconciled; industrial.

## 5. Restricted / acknowledged-inaccessible assets (NOVATEK and declarations)

- **NOVATEK OAO** is declared in `.cache/invest/brokers/restricted-assets-default.json` with status `inaccessible` (3 lots, same ISIN/instrument). The integrated analysis path now attaches restricted declarations before computing the portfolio, so the declaration is effective for the integrated coverage report as well as the legacy overview path.
- Result: NOVATEK has `research_eligible = false`, `excluded_from_research_denominator = true`, and no missing-company-research root cause; it is classified as **acknowledged inaccessible** rather than **unsupported investable**. It is excluded from research-eligible NAV, operating-company-equity NAV and the security-optimization/actionable-research universe.
- **Accounting NAV and historical records are preserved:** total accounting NAV is unchanged; restricted capital is reported separately (`restricted_and_unresolved_capital`, 3 lots, status `inaccessible`, aggregate NAV share rounds to 0.00% of total accounting NAV; private carrying value remains in the gitignored holdings cache). Coverage denominator checks reconcile: `accessible_nav + restricted_and_unresolved_capital = total_accounting_nav`; `research_eligible_nav = operating_company_equity_nav = security_optimization_universe`.
- Remaining **unsupported investable** operating issuers (3, 5.46% of research-eligible NAV): Rheinmetall (PDF-only public annual report, ESEF directory unreachable), Hermès/RMS (SEC F-6 only, no financial statement facts; non-SEC report not machine-readable via available route), Leonardo/LDO (SEC fuzzy collision rejected; no verified structured non-SEC source). These are distinct from acknowledged restricted/inaccessible NOVATEK.
- No paid provider subscription is required to explain these gaps; they are public structured-source availability, format or unresolved identity issues.

## 6. Publishable valuations reconciliation (8 frozen vs 10 integrated)

- The **8 frozen full analyses** (ASML, AVGO, GOOG, MU, NVDA, NFLX, AMZN, ADBE) are all affirmatively publishable after corrected production revalidation: each has a compatible cached full document, `revalidation.executed = true`, `revalidation.point_estimate_publishable = true`, `eligibility.point_estimate_publishable = true`, and `valuation_publication.publishable = true`.
- The integrated portfolio reports **10 publishable valuations** because two further cached full analyses satisfy the same affirmative criteria and were matched through verified issuer identity after 7.5.2 identity reuse: **MSFT** (`MSF` broker listing → `.cache/reports/research/msft.json`, CIK 789019) and **META** (`FB2A` → `.cache/reports/research/meta.json`, CIK 1326801). The previous 5 publishable valuations remain publishable; the 3 FX/ADS refusals are resolved.
- **Distinct economic issuer identity verified:** the 10 publishable rows map to 10 unique canonical CIKs/identity keys (Alphabet 1652044, ASML 937966, NVIDIA 1045810, Microsoft 789019, Netflix 1065280, Amazon 1018724, Broadcom 1730168, Meta 1326801, Adobe 796343, Micron 723125), selected from 10 unique cached analysis paths. Duplicate listings/accounts are merged before the count; the included/excluded row reconciliation removes 6 duplicate economic issuer rows and 1 fund. The analysis library indexed 57 compatible files with 0 rejected incompatible caches; every selected publishable document is schema-compatible (incompatible legacy documents cannot be selected or inflate the count).
- Full machine-readable provenance: `docs/audit/m7_5_2_publishable_provenance.json` (generated by `m7_5_2_publishable_reconciliation.py`).
