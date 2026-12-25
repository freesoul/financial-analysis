# Milestone 7.5.1 — Component testing guide (offline, zero-cost)

All component execution runs **offline** with `INVEST_OFFLINE=1` (configured automatically by
`scripts/dev.py`); unexpected network/AI access raises instead of going live. Commands accept a
frozen company analysis document or a frozen integrated portfolio report and execute the existing
production Python function directly — no acquisition, full research run, AI call or portfolio
optimisation is triggered.

Every `run-stage` result contains:

- `source`: evidence path, SHA-256, ticker, analysis mode, as-of;
- `inputs` and `outputs`: component-specific relevant inputs/results;
- `validation`: `{status, checks, failures, warnings}` and top-level `validation_failures`;
- `source_references`: evidence ids, source URLs, locators and availability dates;
- `elapsed_seconds`, `api_calls: 0`, `ai_calls: 0`, `ai_eur: 0.0`.

## Quick commands (copyable)

```bash
# Independent company components (frozen regression artifacts are resolved automatically)
python scripts/dev.py run-stage --ticker ASML --stage geography --offline
python scripts/dev.py run-stage --ticker DE --stage debt --offline
python scripts/dev.py run-stage --ticker ADBE --stage guidance --offline
python scripts/dev.py run-stage --ticker TSM --stage reinvestment_validation --offline

# Any cached portfolio company evidence can be selected explicitly
python scripts/dev.py run-stage --ticker ASML --stage valuation_eligibility \
  --evidence .cache/reports/research/asml.json --offline
python scripts/dev.py run-stage --ticker ASML --stage expected_return \
  --evidence .cache/reports/research/asml.json --offline

# Portfolio coverage recalculation from a frozen integrated report
python scripts/dev.py run-stage --stage portfolio_coverage --offline
python scripts/dev.py run-stage --stage portfolio_coverage \
  --report .cache/rebuild/portfolio/m7_5_1_revalidated_report.json --offline

# Write full JSON to a file and print a compact execution summary
python scripts/dev.py run-stage --ticker ASML --stage geography --offline --out /tmp/asml_geo.json

# Revalidate the eight recorded diagnostic-only valuations offline (rebuilds scoped copies/report)
python docs/audit/m7_5_1_revalidation.py
```

Evidence resolution order when `--evidence` is omitted: frozen regression artifact
`docs/audit/m7_3_6_1_regression_<TICKER>.json`, then `.cache/reports/research/<ticker>.json`
(or ticker-prefixed cached file), then `.cache/invest/analyze/<ticker>/analysis.json`.
For `portfolio_coverage`, the default report is the revalidated report
`.cache/rebuild/portfolio/m7_5_1_revalidated_report.json` when present, else
`.cache/rebuild/portfolio/portfolio-analyze.json`.

Stage aliases and the full supported list are in `docs/audit/m7_5_1_component_matrix.md`.
`run-stage --stage <unknown>` and any non-offline mode raise an explicit error.

## Practical acceptance measurements

Measured on the repository's frozen evidence (`date`/`perf_counter` load + execution included where
noted; component internal `elapsed_seconds` in parentheses). **Expected external calls: 0; measured
external calls: 0; AI calls: 0; AI expenditure: €0.00.**

| Component invocation | Status | Internal elapsed | Wall time | External / AI calls | Key observed result |
|---|---|---:|---:|---:|---|
| `ASML geography` | warning (valid) | 0.260 s | 0.324 s | 0 / 0 | 9 geography rows; split reconciled; 82.76% of revenue disclosed; undisclosed remainder refused, not assumed zero; asset geography refusal surfaced |
| `DE debt` | pass | 0.031 s | 0.091 s | 0 / 0 | 3 debt/borrowing inline-XBRL facts reconstructed; production debt synthesis matches frozen total debt; status verified; no conflicts/issues |
| `ADBE guidance` | warning (valid) | 0.088 s | 0.148 s | 0 / 0 | 45 structured commitments extracted (all forward); limitations disclosed; numeric-use safeguards honored |
| `TSM reinvestment_validation` | fail (finding) | 0.013 s | 0.070 s | 0 / 0 | `reinvestment_growth_consistency` pass; material validation failure `unsubstantiated_capex_pct_revenue_departure` exposed under `validation_failures` |
| `ASML valuation_eligibility` (cached recorded analysis) | pass | 0.021 s | 0.079 s | 0 / 0 | Financial inputs compatible; bounded claims validated; publishable=True; allocation restricted (adversarial challenges + bounded-claim manual review) |
| `ASML expected_return --evidence .cache/reports/research/asml.json` | pass | 0.021 s | 0.079 s | 0 / 0 | Publication gate publishable; authoritative company-specific expected return calculated (`price_only_return`); zero diagnostic fallback needed |
| `portfolio_coverage` (revalidated report) | warning (documented diff) | 0.098 s | 0.161 s | 0 / 0 | 11 denominators recomputed and reconciled; 67 per-issuer rows; 5 company-specific expected returns (10.79% NAV); red-flag payload absent in frozen report explains documented stage-count warning |

All targeted components are under the 5-second target. The TSM validation status `fail` is a
legitimate exposed validation finding (material unexplained capex departure), not an execution
failure: the command completes and reports the exact failing check.

## Interpretation notes

- `validation.status` is `pass` when all checks pass, `warning` when only surfacing/limitation
  warnings exist, and `fail` when a validation rule fails (e.g., TSM material capex departure).
  A fail status still exits successfully from `run-stage`; the failure is reported in
  `validation_failures`.
- `geography` uses recorded inline-XBRL geography splits and the production geopolitical
  assessment; unreconciled splits are refused rather than used for weights.
- `debt` reconstructs accounting observations from frozen `xbrl_evidence` metadata and runs
  `_apply_inline_xbrl_summary`; it does not call EDGAR/SEC.
- `guidance` uses `build_structured_guidance` with the false-record cutoff from the frozen
  document's `as_of`; numeric-use limitations remain in force.
- `valuation_eligibility` and `expected_return` execute current production
  `_compute_claim_bounds`, hardened `validate_bounded_claim_evidence`, `assess_eligibility`,
  `valuation_publication`, `investment_return_scenarios` and `bounded_expected_return`.
- `portfolio_coverage` rebuilds the coverage funnel from frozen assessments/base/permissions using
  `coverage_report`. The frozen integrated report does not store the per-issuer red-flag payload,
  so red-flag-dependent stages may differ slightly; denominators, research stages and root-cause
  rankings are recomputed.

## Offline revalidation artifacts

```bash
python docs/audit/m7_5_1_revalidation.py
```

- Results table: `docs/audit/m7_5_1_revalidation.md`
- Updated portfolio coverage + remaining blockers ranked by NAV:
  `docs/audit/m7_5_1_portfolio_coverage.md`
- Private corrected copies and rebuilt report: `.cache/rebuild/portfolio/m7_5_1/` and
  `.cache/rebuild/portfolio/m7_5_1_revalidated_report.json` (original frozen files untouched).

## Milestone 7.5.2 update (financial data acquisition and statement completeness)

The guide above remains valid. Milestone 7.5.2 adds lightweight issuer-level statements acquisition and explicit
recomputation modes; see `docs/audit/m7_5_2_component_testing_guide.md` for the current command set:

- `python scripts/dev.py acquire-financials --ticker <id> [--documents-only|--mode annual|interim|documents] [--live]`
- `python scripts/dev.py run-stage --stage financials|debt|cash-flow|valuation_eligibility|expected_return --mode inspect|validate|recompute --offline`
- Focused offline suites: `tests.analysis.test_m7_5_2_translation`, `tests.statements.test_m7_5_2_inline_statements`,
  `tests.statements.test_m7_5_2_component_isolation`, `tests.redflags.test_m7_5_2_issuer_identity`,
  `tests.portfolio.test_m7_5_2_history_coverage`.

All new offline component demonstrations make zero external/AI calls and do not invoke research, valuation or
portfolio optimization. Live public acquisition is explicit (`--live`) and cached once.
