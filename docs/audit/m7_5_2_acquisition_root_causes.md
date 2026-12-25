# Milestone 7.5.2 — Acquisition root causes (WP4/WP5, final verification update)

Date: 2026-12-28. Sources: authoritative stored IBKR/eToro snapshots (no broker re-authentication or live sync), prior 7.5.1 integrated report, verified identity cache, existing research/statements caches and public primary documents acquired once in the original milestone pass. Final verification performed no live acquisition or full research. Individual issuer holdings/amounts and the full issuer matrix remain in gitignored `.cache/audit/m7_5_2_issuer_inventory.json`; only sanitized aggregates are committed.

## 1. Issuer inventory reconciliation

The 7.5.1 report contained **55 research-eligible issuer rows** and **31 rows without compatible cached company research** (24 with statements; ~44.98% research-eligible NAV).

Verified issuer identity resolution (broker metadata → WKN/symbol → ISIN/CIK/verified cache → canonical issuer) shows:

- **6 duplicate economic issuers** across brokers/listings were merged once: Alphabet, Amazon, Broadcom, MercadoLibre, NVIDIA and Netflix. Listing-specific values and currencies remain independent; accounting is reused once.
- **1 non-company fund** (`C3M`) was removed from operating-company research eligibility.
- **1 acknowledged inaccessible/restricted asset** (`NOVATEK OAO`, declared status `inaccessible`) was excluded from the research-eligible and actionable-research denominators while remaining in accounting NAV and historical records. It is no longer treated as a missing-research company.
- Result: **47 unique research-eligible operating issuers** (55 − 6 duplicate rows − 1 fund − 1 restricted/inaccessible). 46 of 47 have a verified identity record; the two unresolved non-SEC names are LDO (fuzzy SEC collision rejected) and NOVATEK is outside the research denominator (RMS has a verified SEC record but only F-6 filings).

## 2. Why the original 31 rows lacked compatible research

| Root cause (sanitized aggregate) | Rows | Resolution |
|---|---:|---|
| Existing statements cached under canonical ticker/CIK but not linked to broker-local WKN/alias | 17 | Recovered from existing caches via verified identity resolution; company statements reused across listings/accounts |
| Duplicate listing/account of an issuer already covered under another broker symbol | 6 | Merged into the existing economic issuer; no new acquisition needed |
| Missing public route never attempted (non-SEC ESEF/issuer IR for BNP/Rolls-Royce; SEC compact-name/40-F route for W.P. Carey) | 3 | Acquired new public primary statements; 0 AI calls |
| Misclassified non-operating fund (C3M) | 1 | Removed from operating-company research eligibility |
| Acknowledged inaccessible restricted/nontradable asset (NOVATEK declaration, status `inaccessible`) | 1 | Excluded from research-eligible/actionable denominators; accounting NAV and historical records preserved |
| Ambiguous identity: fuzzy SEC name collision (Leonardo SPA → Leonardo DRS) rejected; no verified structured non-SEC source found yet | 1 | Correctly kept unsupported; never silently reused the wrong company |
| SEC filer with no financial statement facts: F-6/12G3-2B-type registration only (Hermès/RMS); non-SEC report is not machine-readable via the available route | 1 | Kept unsupported; root cause `sec_entity_without_financial_statement_facts` |
| Non-SEC issuer with only issuer-hosted PDF annual report (Rheinmetall); ESEF directory `filings.xbrl.org` unreachable (TLS handshake failure) | 1 | Kept unsupported; classified as unsupported PDF-only format, not a paid-provider problem |

One of the 17 cache-recovered rows contained a **stale legacy annual observation** (Agnico Eagle/AEM cached from a 2012 20-F while the company now files 40-F). The stale cache was detected by comparing report period vs as-of; a fresh FY2025 40-F was acquired from SEC EDGAR and re-verified complete/reconciled.

**Counts:** 23 of 31 rows recovered from existing caches (17 unique newly-covered operating issuers + 6 duplicate listings), 3 resolved through new issuer-level public acquisition, 1 fund excluded, 1 acknowledged restricted/inaccessible asset excluded from research denominators, **3 remain genuinely unsupported investable issuers** (5.46% of research-eligible NAV). A fourth public acquisition refreshed the stale AEM cache.

## 3. Canonical issuer resolution and cross-listing reuse (WP5)

- `src/invest/redflags/issuer_identity.py` loads the verified resolver store, re-validates fuzzy SEC name matches, rejects collisions, identifies non-company fund/crypto instruments and enriches portfolio rows with canonical ticker/CIK/name/venue/ADR evidence.
- `resolve_positions` / `_normalise_unique_issuers` merge duplicate economic issuers by canonical CIK/ticker/name aliases, propagate listing-specific values and identifiers, and `_AnalysisLibrary.lookup` matches cached analyses by canonical ticker/CIK/name in addition to broker symbols.
- `fuzzy_name_match` requires candidate-side token coverage as well as query overlap: `LEONARDO SPA` no longer matches `Leonardo DRS, Inc.`; genuine ADR abbreviations (e.g. `TAIWAN SEMICONDUCTOR-SP ADR` → TSM) remain accepted.
- Acquisition reuse: one issuer-level acquisition/normalization serves all broker accounts and listings; listing-specific market values/currencies and verified ADS/share ratios remain independent.
- Real evidence checked: ADBE, NFLX, AMZN (domestic ordinary shares), ASML, RACE (cross-listed ordinary shares with cover evidence), TSM/NVO (depositary receipts with disclosed ratios), LDO (ambiguous/collision) — see `tests/analysis/test_m7_5_2_translation.py`.

## 4. New public primary acquisition outcomes

| Issuer (public acceptance example) | Route | Outcome | Completeness |
|---|---|---|---|
| BNP Paribas SA (EUR, IFRS, bank) | Issuer-hosted ESEF package (manually verified locator; filings.xbrl.org unreachable) | Acquired; 29 core/bank observations incl. deposits/loans; AI 0 | sufficiently complete + independently reconciled; bank specialized readiness true (industrial capex not forced) |
| Rolls-Royce Holdings plc (GBP, IFRS, industrial) | Issuer-hosted ESEF Inline XBRL annual report (manually verified locator) | Acquired; all core income/balance/cash-flow observations incl. D&A 737m derived from disclosed components; AI 0 | sufficiently complete + independently reconciled; historical cash-flow ready |
| W. P. Carey Inc. (USD, US GAAP, REIT) | SEC EDGAR Company Facts + 10-K FY2025 + 10-Q Q3 2026 | Acquired; annual + TTM bridge (revenue/net income/OCF); AI 0 | sufficiently complete + independently reconciled; REIT capex not forced; FFO/AFFO missing so specialized readiness not claimed |
| Agnico Eagle Mines (USD/40-F, refresh) | SEC EDGAR Company Facts + 40-F FY2025 | Replaced stale 2012 20-F cache; AI 0 | sufficiently complete + independently reconciled |
| Hermès International (EUR, non-SEC) | SEC companyfacts attempted | No SEC financial statement facts (F-6 only); kept unsupported | failure classified, not treated as provider outage |
| Rheinmetall AG (EUR, non-SEC) | Issuer IR discovery | PDF-only annual report; ESEF directory unreachable; unsupported format | kept unsupported |
| Leonardo SpA | Fuzzy SEC collision rejected | Identity ambiguous; no structured source found | kept unsupported |

**Manual-locator disclosure:** `config/issuer_report_sources.json` contains **manually verified document locators** for BNP Paribas and Rolls-Royce, discovered from issuer investor-relations pages and fetched once into the permitted cache. It does **not** yet demonstrate autonomous international report discovery or automatic issuer-IR URL resolution; each locator is marked `verification_mode: manual_verified_locator` and `autonomous_discovery: false`.

No AI was used for any acquisition or extraction (live AI spend **€0.00** of the €0.50 allowance). Public acquisition used free SEC/issuer-hosted documents. Cache hits and offline replays are recorded in `m7_5_2_portfolio_coverage.json`.
