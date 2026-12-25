# Milestone 7.5.2 — Portfolio financial coverage (WP14)

Date: 2026-12-25. Authority: stored IBKR/eToro snapshots; no broker reauthentication or live synchronization. Individual issuer holdings/amounts are in gitignored `.cache/audit/m7_5_2_issuer_inventory.json`. Machine-readable sanitized aggregates: `docs/audit/m7_5_2_portfolio_coverage.json`.

## 1. Executive result

| Stage | Research-eligible universe | Usable/statement availability | NAV-weighted |
|---|---:|---|---:|
| Milestone 7.5.1 baseline (reported) | 55 rows (pre-dedup) | 24 with statements; 5 publishable valuations; 3 blocked FX/ADS; 0 allocation-eligible | 44.98% statement NAV |
| After identity/dedup/fund correction + existing cache recovery (no new acquisition) | 48 unique operating issuers | 40 available + 1 partial statements; 10 publishable valuations (46.26% NAV) | 92.16% available + 1.05% partial = 93.21% any statement |
| After new public primary acquisition (BNP, Rolls-Royce, W.P. Carey) + AEM refresh | 48 unique operating issuers | 43 available + 1 partial statements; 44 with annual statements; 10 publishable valuations | **93.49% available + 1.05% partial = 94.54% any statement** |
| Strict package completeness (not counting object presence) | 48 unique operating issuers | **41/48 = 85.4% usable packages** (3 partial, 4 missing) | **88.57% usable NAV** |

Targets: ≥80% of research-eligible NAV and ≥70% of issuers with usable financial statements, where publicly accessible. Both are exceeded on the publicly accessible universe: 88.57% usable NAV / 85.4% issuers; 94.54% NAV with statement availability including the one partial legacy package (TSM). Denominator changes are explained and auditable: 7 pre-dedup rows removed = 6 duplicate economic issuers across brokers/listings + 1 verified fund (C3M); no difficult operating issuer was excluded.

## 2. Detailed before/after table (sanitized aggregates)

| Metric | Baseline 7.5.1 | Existing evidence only (after WP1-WP5) | After public acquisition |
|---|---:|---:|---:|
| Unique operating issuers | 55 rows (pre-dedup) | 48 | 48 |
| Verified issuer identity | not available | 46 | 46 |
| Latest annual statements acquired/present | 24 with statements | 43 (40 avail + 1 partial + 3 acquired counted unavailable in the comparable pre-acquisition view) | 44 |
| Latest interim statements present | not measured | 30 (of matched packages) | 34 (of 44 matched packages) |
| Five-year annual history available | not measured | 38 | 42 (of 44) |
| TTM statements available | not measured | 30 | 33 (of 44) |
| Income statement complete (strict) | not measured | 37 | 41 (of 44) |
| Balance sheet complete (strict) | not measured | 40 | 43 (of 44) |
| Cash-flow statement complete (strict) | not measured | 32 | 35 (of 44) |
| Reporting currency verified | not measured | 41 | 44 (of 44 packages) |
| Verified currency/ADS basis (non-blocking valuation translation) | not measured | 15 | 15; statements-only packages explicitly do not assert a valuation listing currency/ADS basis |
| Verified cash and debt | not measured | 39 | 43 (of 44) |
| Reconciled financial claims (independent identity check) | not measured | 28 | 31 (of 44); 4 sufficiently complete + reconciled after fresh/acquired packages; legacy packages are labelled usable-not-fully-reconciled rather than silently reconciled |
| Financially usable issuer packages (strict) | not measured | 37 usable + 1 partially complete | **41 usable + 1 partial + 4 missing** |
| Companies still missing material financial information | 31 rows | 7 operating issuers | 4 operating issuers (5.46% NAV) |
| Existing valuations revalidated | 5 publishable; 3 FX/ADS blocked | 10 publishable (46.26% NAV); 8/8 previously cached full analyses publishable at component level | 10 publishable; 3 FX/ADS blockers resolved (NFLX/AMZN/ADBE); remaining blockers 38 issuers |
| Allocation-eligible | 0 | 0 | 0 (not a milestone target; other gates such as peer/management evidence and unresolved specialist claims remain) |
| Public acquisition provider requests | — | — | 4 live SEC requests for WP Carey + 1 issuer-hosted ESEF document each for BNP and Rolls-Royce + 1 SEC refresh for AEM + 1 failed SEC companyfacts probe for RMS (~8 requests); offline replays: 0 requests |
| Cache hits | — | existing caches reused | 1–11 recorded cache hits per offline component replay; shared caches preserved |
| AI calls / expenditure | — | 0 / €0.00 | 0 / €0.00 |
| Runtime (offline component demos) | — | ~0.01–0.2 s per stage | ~0.01–1.2 s per command; integrated portfolio replay ~5–8 s |

Notes: `strict usable` uses `assess_statement_completeness` and requires income + balance + cash/debt + currency + period + share basis; mere presence of a `financial_package` is not counted. The 3 strict partial packages are legacy income partials (missing revenue observations in two legacy packages and incomplete balance/cash observations in one statements-only package); they remain explicitly partial rather than being promoted to complete. The pre-acquisition columns use the same 48-issuer denominator with the three acquired issuers counted unavailable, so the incremental public-acquisition effect is comparable.

## 3. Incremental experiment stages

1. **Stage 1 — Existing evidence:** verified identity/cross-listing reuse recovered 23 of the original 31 missing rows from existing caches (17 distinct issuers + 6 duplicate listings); 6 duplicate issuer rows and 1 fund were reconciled out. Revalidation of cached full documents produced 10 publishable valuations (including the previous 5 and 3 corrected FX/ADS refusals).
2. **Stage 2 — Public primary acquisition:** ISS-level lightweight acquisition (no full research, no AI) acquired BNP Paribas (ESEF package), Rolls-Royce (ESEF Inline XBRL) and W. P. Carey (SEC 10-K/10-Q), and refreshed stale AEM from a 2025 40-F. Successful public acquisition does not depend on SEC registration.
3. **Stage 3 — Alternative primary sources:** `filings.xbrl.org` was unreachable from this environment (TLS failure); issuer-hosted ESEF packages/Inline XBRL were used instead. Rheinmetall remains PDF-only (no structured XBRL linked from IR page); Hermès SEC is F-6 only; Leonardo's fuzzy SEC link was rejected and no verified structured non-SEC source was found. These are recorded as public-source/format limitations, not paid-provider needs.
4. **Stage 4 — Targeted AI:** not used; deterministic extraction/reconciliation was sufficient (€0.00 spend).
5. **Stage 5 — Offline downstream revalidation:** completeness, reconciliation, claim bounds and cached valuation eligibility were recomputed from frozen evidence; no forecasts or valuations were fabricated for statements-only companies. Integrated portfolio coverage was rerun once offline on the stored snapshot (`m7_5_2_after/portfolio-analyze.json`).

## 4. Observations recovered from new public acquisition

- **BNP Paribas (bank, EUR, IFRS):** revenue 51,223m; operating income 16,296m; net income 12,858m; operating cash flow 46,571m; cash 204,833m; debt securities 173,933m + subordinated debt 34,468m = total debt 208,401m; assets 2,792,981m; liabilities 2,660,808m; equity 132,173m; customer deposits 1,075,564m; customer loans 897,358m; derived diluted shares 1,188.05m; period 2025-12-31; reconciled (A = L + E).
- **Rolls-Royce (industrial, GBP, IFRS):** revenue 21,207m; operating income 4,468m; net income 5,836m; operating cash flow 4,565m; capex 621m; cash 6,244m; total debt 4,272m (current 1,426m + non-current 2,846m); assets 38,115m; liabilities 35,362m; equity 2,753m; derived diluted shares 8,448.08m; period 2025-12-31; reconciled.
- **W. P. Carey (REIT, USD, US GAAP):** revenue 1,716.485m; operating income 796.079m; net income 466.359m; operating cash flow 1,282.319m; cash 155.329m; assets 17,990.232m; liabilities 9,856.09m; equity 8,118.257m; minority interest 15.885m; total debt 8,722.69m; diluted shares 221.112m; TTM revenue 1,828.421m / net income 650.96m / OCF 1,243.205m; reconciled incl. NCI; industrial capex not reported and left missing.
- **AEM refresh:** fresh FY2025 40-F statements replaced stale 2012 20-F cache; complete/reconciled.

## 5. Genuine remaining gaps (4 issuers, 5.46% NAV)

| Root cause | Issuers | Classification |
|---|---:|---|
| Non-SEC issuer, only PDF annual report published; no structured XBRL; ESEF directory unreachable | 1 (Rheinmetall) | unsupported document format / public source access |
| SEC filer has only F-6/12G3-2B registration; no financial statement facts; ESEF/digital annual report not machine-readable via available route | 1 (Hermès/RMS) | source/format limitation |
| Ambiguous/fuzzy SEC identity rejected; no verified structured non-SEC source | 1 (Leonardo/LDO) | unresolved issuer identity/source |
| Non-SEC Russian issuer source inaccessible/absent | 1 (NOVATEK) | information publicly inaccessible/unavailable; 0% NAV |

No paid provider subscription is required to explain these remaining gaps; they are public structured-source availability or unresolved identity issues, not missing entitlements.
