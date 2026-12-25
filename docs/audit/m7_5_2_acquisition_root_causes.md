# Milestone 7.5.2 — Acquisition root causes (WP4/WP5)

Date: 2026-12-25. Sources: authoritative stored IBKR/eToro snapshots (no broker re-authentication or live sync), the prior milestone-7.5.1 integrated report, verified identity cache, existing research/statements caches and new public primary documents. Individual issuer holdings/amounts and the full issuer matrix are kept in gitignored `.cache/audit/m7_5_2_issuer_inventory.json`; only sanitized aggregates are committed.

## 1. Issuer inventory reconciliation

The 7.5.1 report contained **55 research-eligible issuer rows** and **31 rows without compatible cached company research** (24 with statements; ~44.98% research-eligible NAV).

Verified issuer identity resolution (broker metadata → WKN/symbol → ISIN/CIK/verified cache → canonical issuer) shows:

- **6 duplicate economic issuers** across brokers/listings (same CIK/issuer held under a broker-local symbol and an eToro/other listing) were merged once: Alphabet, Amazon, Broadcom, MercadoLibre, NVIDIA and Netflix. Their listing-specific values and currencies remain independent; company accounting is reused once.
- **1 non-company fund** (`C3M`, an ETF/fund basis in the verified resolver cache) was removed from operating-company research eligibility.
- Result: **48 unique operating issuers** (55 − 6 duplicate rows − 1 fund). Sixteen more were verified by canonical CIK/SEC identity; 46 of 48 have a verified identity record (the remaining two are unresolved non-SEC names below; LDO's fuzzy SEC collision was rejected, and NOVATEK is unresolved).

## 2. Why the original 31 rows lacked compatible research

| Root cause (sanitized aggregate) | Rows | Resolution |
|---|---:|---|
| Existing statements cached under canonical ticker/CIK but not linked to broker-local WKN/alias (missing canonical identity/cross-listing reuse) | 17 | Recovered from existing caches via verified identity resolution; company statements reused across listings/accounts |
| Duplicate listing/account of an issuer already covered under another broker symbol | 6 | Merged into the existing economic issuer; no new acquisition needed |
| Missing public route never attempted (non-SEC ESEF/issuer IR for BNP/Rolls-Royce; SEC compact-name/40-F route for WP Carey) | 3 | Acquired new public primary statements; 0 AI calls |
| Misclassified non-operating fund (C3M) | 1 | Removed from operating-company research eligibility |
| Ambiguous identity: fuzzy SEC name collision (Leonardo SPA → Leonardo DRS) rejected; no verified structured non-SEC source found yet | 1 | Correctly kept unsupported; never silently reused the wrong company |
| SEC filer with no financial statement facts: F-6/12G3-2B-type registration only (Hermès/RMS); non-SEC ESMA report is not machine-readable via the available route | 1 | Kept unsupported; root cause `sec_entity_without_financial_statement_facts` |
| Non-SEC issuer with only issuer-hosted PDF annual report (Rheinmetall); ESEF directory `filings.xbrl.org` unreachable (TLS handshake failure) | 1 | Kept unsupported; classified as unsupported PDF-only format, not a paid-provider problem |
| Non-SEC jurisdiction source inaccessible/absent (NOVATEK, Russian issuer) | 1 | Kept unsupported; 0% NAV contribution in the stored snapshot |

In addition, one of the 17 cache-recovered rows contained a **stale legacy annual observation** (Agnico Eagle/AEM cached from a 2012 20-F while the company now files 40-F). The stale cache was detected by comparing report period vs as-of; a fresh FY2025 40-F was acquired from SEC EDGAR and the statement package re-verified (complete/reconciled), eliminating the stale observation.

**Counts:** 23 of 31 rows recovered from existing caches (17 unique newly-covered operating issuers + 6 duplicate listings), 3 resolved through new issuer-level public acquisition, 1 fund excluded, 4 remain genuinely unsupported. A fourth public acquisition refreshed the stale AEM cache.

## 3. Canonical issuer resolution and cross-listing reuse (WP5)

- `src/invest/redflags/issuer_identity.py` loads the verified resolver store, re-validates fuzzy SEC name matches, rejects collisions, identifies non-company fund/crypto instruments and enriches portfolio rows with canonical ticker/CIK/name/venue/ADR evidence.
- `resolve_positions` / `_normalise_unique_issuers` merge duplicate economic issuers by canonical CIK/ticker/name aliases, propagate listing-specific values and identifiers, and `_AnalysisLibrary.lookup` matches cached analyses by canonical ticker/CIK/name in addition to broker symbols.
- `fuzzy_name_match` now requires candidate-side token coverage as well as query overlap: `LEONARDO SPA` no longer matches `Leonardo DRS, Inc.` (the candidate has an extra distinctive token `DRS`); genuine ADR abbreviations (e.g. `TAIWAN SEMICONDUCTOR-SP ADR` → TSM) remain accepted.
- Acquisition reuse: one issuer-level acquisition/normalization serves all broker accounts and listings; listing-specific market values/currencies and verified ADS/share ratios remain independent.
- Real evidence checked: ADBE, NFLX, AMZN (domestic ordinary shares), ASML, RACE (cross-listed ordinary shares with cover evidence), TSM/NVO (depositary receipts with disclosed ratios), LDO (ambiguous/collision) — see `tests/analysis/test_m7_5_2_translation.py` and `m7_5_2_acceptance.md`.

## 4. New public primary acquisition outcomes

| Issuer (public acceptance example) | Route | Outcome | Completeness |
|---|---|---|---|
| BNP Paribas SA (EUR, IFRS, bank) | Issuer-hosted ESEF package (alternate after unreachable filings.xbrl.org) | Acquired; 29 core/bank observations incl. deposits/loans; AI 0 | sufficiently complete + reconciled (bank model; industrial capex not applicable) |
| Rolls-Royce Holdings plc (GBP, IFRS, industrial) | Issuer-hosted ESEF Inline XBRL annual report | Acquired; all core income/balance/cash-flow observations; AI 0 | sufficiently complete + reconciled |
| W. P. Carey Inc. (USD, US GAAP, REIT) | SEC EDGAR Company Facts + 10-K FY2025 + 10-Q Q3 2026 | Acquired; annual + TTM bridge (revenue/net income/OCF); AI 0 | sufficiently complete + reconciled (REIT; industrial capex not disclosed/not forced) |
| Agnico Eagle Mines (USD/40-F, refresh) | SEC EDGAR Company Facts + 40-F FY2025 | Replaced stale 2012 20-F cache; AI 0 | sufficiently complete + reconciled |
| Hermès International (EUR, non-SEC) | SEC companyfacts attempted | No SEC financial statement facts (F-6 only); kept unsupported | failure classified, not treated as provider outage |
| Rheinmetall AG (EUR, non-SEC) | Issuer IR discovery | PDF-only annual report; ESEF directory unreachable; unsupported format | kept unsupported |
| Leonardo SpA | Fuzzy SEC collision rejected | Identity ambiguous; no structured source found | kept unsupported |

No AI was used for any acquisition or extraction (live AI spend **€0.00** of the €0.50 allowance). Public acquisition used free SEC/issuer-hosted documents. Cache hits and offline replays are recorded in `m7_5_2_portfolio_coverage.json`.
