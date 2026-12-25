# Milestone 7.5.2B — Independent real financial accuracy verification (WP15)

Date: 2026-12-28. Script: `docs/audit/m7_5_2b_financial_accuracy.py`; results: `docs/audit/m7_5_2b_financial_accuracy_results.json`. Runtime ~9.0 s; external calls 0 (recorded evidence); AI calls 0; AI cost €0.00.

Method: raw cached public companyfacts JSON and audited filing text were inspected with independent minimal parsing in the accuracy script (no production calculation used as ground truth); values were compared with production recovered statements/claims/bridge/REIT outputs, including accounting scope, period, currency and definitions.

| Case (required category) | Independent primary evidence | Key verified observations | Production result | Match |
|---|---|---|---|---:|
| Alphabet Inc. (US technology; material NCI) | FY2025 10-K companyfacts: Assets 595,281m; Liabilities 180,016m; StockholdersEquity 415,265m; NCI VIE 3,400m; PreferredStockSharesOutstanding/Issued 0; debt 49,085m | Assets = liabilities + total equity (NCI included in equity); parent common equity = 415,265 − 3,400 = 411,865m; preferred explicit zero; debt reconciled | Grade A independent; NCI directly verified; preferred explicit zero; conservative parent common equity 411,865m | yes |
| BNP Paribas SA (foreign IFRS bank) | ESEF primary report: assets 2,792,981m; liabilities 2,660,808m; equity 132,173m; customer deposits 1,075,564m; loans 897,358m; interest income 71,532m; fee income 17,727m | A = L + E reconciled; bank-specific claims present; preferred inapplicable per report | Grade A; bank specialized readiness true; preferred economically inapplicable | yes |
| Rolls-Royce Holdings plc (capital-intensive manufacturer, UK IFRS) | ESEF Inline XBRL: revenue 21,207m; operating income 4,468m; net income 5,836m; OCF 4,565m; capex 621m; assets 38,115m; liabilities 35,362m; equity 2,753m; D&A components 241 + 338 + 158 = 737m | Balance sheet reconciled; D&A derived from disclosed cash-flow components | Grade A; D&A 737m with derivation basis; independent verified | yes |
| ASML Holding NV (cross-listed foreign IFRS ordinary shares) | FY2025 20-F companyfacts: Assets 50,566.6m; Liabilities 30,954.4m; StockholdersEquity 19,612.2m; Cash 12,916m | Balance sheet reconciled; cover evidence registers ordinary shares (not ADS) | Grade A; preferred economically inapplicable; ordinary-share identity from cover evidence | yes |
| Amazon.com Inc. (unissued preferred + presentation limit) | FY2025 10-K text: “No preferred stock was outstanding for any year presented”; no total-liabilities tag; marketable securities 36,219m | Preferred claim explicit zero; total-liabilities presentation absent; all valuation-relevant claims verified | Preferred explicit zero; grade D identity-only preserved; conventional FCFF readiness true via method sufficiency | yes |
| Realty Income Corporation (REIT FFO/AFFO) | FY2025 10-K primary text: FFO available to common 3,860.3m; FFO/share 4.25; AFFO 3,885.9m; AFFO/share 4.28; reconciliation net income 1,058.590 + D&A 2,524.200 − FF&E depreciation 2.622 + impairment 434.497 − gains 177.640 + unconsolidated 33.345 − NCI 10.047 = 3,860.323m; diluted shares from per-share implied 908.334m | Reported FFO/AFFO extracted; FFO reconciled to disclosed components (residual 0.023m, tolerance 19.302m); per-share consistency implied shares 908.3m | `ffo_available_to_common_m=3860.3`, `affo=3885.9`, per share 4.25/4.28, status reconciled; REIT specialized readiness true | yes |

Result: **all six independent cases match** (`all_cases_match = true`). Improvements originate from better source evidence and economically justified interpretation:
- recovered reported liabilities/claims from public companyfacts and audited report text;
- explicit preferred-unissued/non-applicable evidence rather than assuming zero;
- NCI derivation/verification and parent-vs-total equity distinction;
- separation of identity-only presentation from verified valuation inputs;
- real primary-source REIT FFO/AFFO extraction and non-circular component reconciliation.
