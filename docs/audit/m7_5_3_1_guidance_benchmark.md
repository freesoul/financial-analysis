# Milestone 7.5.3.1 WP7 — Full-document guidance benchmark

Mode: **VALIDATE** on complete cached primary documents; 0 AI / €0. Labels independently authored and frozen before evaluation (`m7_5_3_1_full_document_guidance_labels.json`); extractor output not ground truth. Machine-readable: `m7_5_3_1_guidance_benchmark.json`.

| Document | Issuer | Form | Expected | Predicted | Detection TP/FP/FN | Commitment precision / recall | Fully correct TP | FP | FN | Duplicates |
|---|---|---|---:|---:|---|---|---:|---:|---:|---:|
| Adobe Q4 FY2025 earnings release | ADBE | 8-K | 19 | 19 | 19/0/0 | 100.00% / 100.00% | 19 | 0 | 0 | 0 |
| ASML Q3 2026 results release | ASML | 6-K | 4 | 4 | 4/0/0 | 100.00% / 100.00% | 4 | 0 | 0 | 0 |
| SAP Q3 2026 Quarterly Statement | SAP | 6-K | 5 | 5 | 5/0/0 | 100.00% / 100.00% | 5 | 0 | 0 | 0 |
| Realty Income Q3 2026 earnings release | O | 8-K | 9 | 9 | 9/0/0 | 100.00% / 100.00% | 9 | 0 | 0 | 0 |
| Delta Air Lines Q3 2026 earnings release | DAL | 8-K | 7 | 8 | 7/0/0 | 87.50% / 100.00% | 6 | 0 | 0 | 1 |
| TSMC September 2026 revenue report (no forward guidance) | TSM | 6-K | 0 | 0 | 0/0/0 | n/a / n/a | 0 | 0 | 0 | 0 |

## Aggregate

| Metric | Numerator / denominator | Actual | Target |
|---|---:|---:|---:|
| Commitment-level precision incl. duplicates | 44/45 | 97.78% | ≥95% |
| Commitment-level precision excl. duplicates | 44/44 | 100.00% | — |
| Commitment-level recall | 44/44 | 100.00% | ≥90% |
| Fully correct precision | 43/45 | 95.56% | — |
| Fully correct recall | 43/44 | 97.73% | — |
| Numeric accuracy | — | 97.73% | — |
| Unit accuracy | — | 100.00% | — |
| Fiscal-period accuracy | — | 100.00% | — |
| Accounting-basis accuracy | — | 100.00% | — |
| FX/currency-neutral accuracy | — | 100.00% | — |
| Duplicate predictions | — | 1 | report |

Documents: 6 across 6 issuers; foreign ASML, SAP, TSM; no-guidance document TSM. One duplicate historical table-row prediction remains (DAL adjusted operating margin 11.1%); failures are preserved in JSON.
