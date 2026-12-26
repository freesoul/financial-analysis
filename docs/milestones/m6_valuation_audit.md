# Milestone 6 Independent Valuation Audit

**Audit date:** 2026-12-22
**Scope:** review of the Milestone 6 valuation framework before portfolio construction.
**Corrected report:** `fixtures/real/valuation/live_valuation_report.json` / `.xlsx` (fingerprint `52476631885fc837df4844ba62cbc4dd87fb42ae9bdb97fc108b51ff6c6ea8bc`)
**Frozen M6 report:** `fixtures/real/valuation/live_valuation_report_frozen_m6.json` / `.xlsx` (fingerprint `1a39ed973b9e37943625de168f723e76c4f40f438e43133303926986b375c9f3`)

## Verdict

Milestone 6 is **not ready as the sole basis for portfolio construction / Milestone 7**. Outputs are transparent, versioned research prototypes with conditional/low-confidence disclosures. Corrected values are explicitly post-reveal corrections because external analyst data were present during the audit.

## Key results (previous → corrected base value/share)

- Microsoft $297.43 → $284.98; Ferrari €399.11 → €294.02; XOM $126.29 → $122.59; Delta $84.61 → $64.30; TSMC ADR $128.04 → $125.34; Salesforce $169.25 → $167.36; JPMorgan $302.91 → $183.53; VICI $28.37 → $28.37 (NAV $28.68 → $27.50); Caterpillar $264.17 → $183.49.
- Independent simplified reconstructions reproduce all corrected base values to the cent; no assumptions were fitted to market/analyst targets.
- External consensus was available for Microsoft, XOM, Delta, TSMC and JPMorgan and unavailable for Ferrari, Salesforce, VICI and Caterpillar (FMP HTTP 402 / Finnhub HTTP 403 recorded as warnings).

## Material corrections

- Freshness-anchored XBRL selection rejects stale facts (JPM 2013 debt, XOM 2013 shares, VICI 2019/2020 capex/income); current lower-priority tags win; missing debt/cash/shares refuse the bridge.
- Capex includes capitalised intangibles/software where material; operating leases remain operating expense; finance leases are debt-like only when not already in total debt; verified minority/preferred claims are deducted.
- Bank beta uses own equity beta (JPM 1.043) rather than industrial Hamada; noisy/mismatched peer sets use disclosed credibility-weighted blends.
- Normalized terminal FCFF applies one growth step; reverse DCF/break-even solve the full model; SBC is treated as a cash-equivalent expense with current shares held constant.
- Claims carry explicit statuses; missing optional claims produce `conditional_on_unresolved_claims` and low confidence rather than a bounded range.
- REIT NAV cap-rate and AFFO multiple sensitivities are separate; issuer-reported AFFO is not an independent reconciliation.
- Generic cold-cache `valuation-stock` produced ADBE/KO/NVS valuations from fresh caches with no ticker-specific logic; bank/REIT/insurer/loss-making issuers are refused.

## Remaining limitations

- Conditional claims affect eight of nine cases; no bounded range is published for unresolved claims.
- Missing bank capital/asset-quality/NIM data and REIT property/tenant/lease data; incomplete commodity cycle and segment/capacity/customer data.
- Terminal-value dependence remains high (69–87% for DCF cases); TSMC 2025 inputs remain filing excerpts because SEC companyfacts lagged.
- Country exposure is a sales/domicile approximation; live market snapshots are not historical point-in-time backtests.

## Artifacts and reproduction

- `docs/audit/consolidated_valuation_table.json` — consolidated audited table.
- `docs/audit/independent_reconstruction.py` / `independent_reconstruction_results.json` — independent decomposition.
- `docs/audit/generalization_cold_cache_results.json` — fresh-cache ADBE/KO/NVS run.
- `fixtures/real/valuation/live_valuation_report.json` / `.xlsx` — corrected report/workbook; frozen originals preserved under `*_frozen_m6.*`.
- Regression tests: `tests/test_valuation_audit_corrections.py`, `test_valuation_data.py`, `test_valuation_generic_pipeline.py`.
