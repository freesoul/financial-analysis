# Generic Research Integration and Valuation Reliability

**Date:** 2026-12-22
**Entry point:** `PYTHONPATH=src python3 -m invest analyze TICKER [...]`
**Final artifact:** `docs/audit/generic_analysis_results_final.json` and `docs/audit/generic_analysis_report_final.md`

## Verdict

Conditionally useful for **supervised single-name research and analyst review**; not ready as an autonomous portfolio-construction engine or sole Milestone 7 input. Production logic lives in `src/invest/analysis/`; demonstration fixtures remain in `cases/valuation_case.py` and `fixtures/real/valuation/`. No ticker-specific literals or routing exist in the generic modules.

## What was implemented

- **Pipeline:** identity resolution, SEC/FMP/EODHD/FRED acquisition, annual + 10-Q interim/TTM financial reconciliation, 20-F/6-K evidence, evidence graph, peer discovery from SEC SIC/XBRL frames, recursive incremental dependency research, economic validation, adversarial review, repeated-run AI stability diagnostics, independent valuation, external cross-checks after freeze, reporting and replay.
- **Financial data:** SEC annual facts anchor; US 10-Q annual+YTD bridge for NVDA/NFLX; Visa latest annual without a newer 10-Q; foreign 20-F/6-K qualitative evidence with explicit numeric interim gaps for ASML/NVO. Filing-cover share/ADS extraction, FRED FX, FMP alternative statements when quota permits, and explicit claim statuses/bounds (unbounded claims refuse a point estimate).
- **Economic validation:** assumptions challenged against historical growth/margins/capex/D&A/NWC, peer medians, guidance/capacity/pricing evidence and incremental ROIC; material departures require an economic mechanism. Prompts exclude price, market cap and analyst targets. Adversarial findings lower confidence and add invalidation conditions rather than being averaged.
- **Stability:** five independent fresh-cache runs for NVDA/V/NVO found value dispersion of 20.3%/1.6%/12.6%; primary-configuration alignment was fixed, and unstable/out-of-range primaries are flagged for review rather than averaged.
- **Peers and dependencies:** SEC SIC Atom + XBRL revenue frames + FMP profile bundles; peers include semis, payments, software/cloud and pharma; NFLX refused with fewer than three credible peers. Shared registry/scenario factors are reused; only NVDA and ASML quantitative edges map to shared scenario paths (explicit cross-company transmission gap).
- **Valuation:** 7-year standard horizon (5 quick/10 deep), currency-matched risk-free/ERP/country CRP, short-window EODHD beta fallback (flagged low confidence when FMP beta quota is unavailable), claim bounds, uncertainty decomposition, external freeze before analyst retrieval and replayable manifests.

## Five-company generalization

NVDA $141.44 → $108.77 (−23.1%, medium); V $432.70 → $455.76 (+5.3%, low); NFLX $63.07 → $76.72 (+21.6%, medium); ASML $1,408.56 → $294.93 (−79.1%, medium); NVO $38.14 → $56.43 (+47.9%, low). FMP quota returned HTTP 429, so no external consensus was fabricated; SEC/EODHD/FRED fallbacks and warnings were recorded.

## Remaining blockers before Milestone 7

1. Affordable licensed fundamentals/analyst-consensus coverage (FMP quota/screener/foreign-statement limits).
2. Calibrated long-window/peer beta instead of short-window EODHD fallback.
3. Better peer baskets for adjacent SIC/payment/semiconductor cases and explicit automatic refusal.
4. Quantified cross-company shared-factor transmission and validation of method-E ranges.
5. Bounded verification of unresolved claims and foreign interim statements.
6. Stability controls/analyst override for high-dispersion names; no averaging incompatible theses.
7. Historical point-in-time mode with observation vs retrieval timestamps.

## Verification

Tests cover filing-cover shares/ADS, interim/TTM bridge, economic validation, claim bounds/refusal, reporting, stability dispersion, shared-factor reuse and ticker-agnostic modules. The five-company run recorded provider quota blocking, fallback paths and cost accounting; deterministic replay remains separate from live AI generation.
