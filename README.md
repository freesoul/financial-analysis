# Invest research engine

Offline-first Python research engine following `docs/02_development_plan/Global_Investment_Research_Plan.md` and `Investment_System_Master_Prompt.md`.

Milestone 0 (fictional offline valuation slice) and Milestone 1 (data and identity) are implemented. Milestone 1 fixtures are recorded from real public and configured API responses; no market prices or identity fields are invented. No new subscription was purchased and no paid AI call was made.

## Requirements

- Python 3.11+
- No runtime dependencies; tests use the standard library `unittest`
- Copy `.env.example` to `.env` for live provider probes; `.env` is gitignored

## Commands

Milestone 0 (fictional valuation fixture):

```bash
PYTHONPATH=src python3 -m invest offline-case --format text
PYTHONPATH=src python3 -m invest offline-case --format json --output runs/m0.json
PYTHONPATH=src python3 -m invest replay runs/m0.json --format text
```

Milestone 1 coverage and identity:

```bash
PYTHONPATH=src python3 -m invest coverage --format text
PYTHONPATH=src python3 -m invest coverage --format json
PYTHONPATH=src python3 -m invest coverage --live --format text --save-snapshot fixtures/real/pilot_coverage.json

PYTHONPATH=src python3 -m invest identity --ticker RACE --mic XNYS --format json
PYTHONPATH=src python3 -m invest identity --isin TW0002330008 --format json
PYTHONPATH=src python3 -m invest identity --ticker META --mic XNAS --format json
```

Milestone 1 combined report and replay:

```bash
PYTHONPATH=src python3 -m invest data-case --format text
PYTHONPATH=src python3 -m invest data-case --format json --output runs/m1.json
PYTHONPATH=src python3 -m invest replay runs/m1.json --format text
```

Run tests:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Optional editable install:

```bash
python3 -m pip install -e . --no-build-isolation
invest data-case --format text
```

## Milestone 1 status

Verified by 65 automated tests:

- Pilot scorecard: 12 global issuers × 8 fields = 96 rows with provider, status, cost, delay, legal use, fallback and limitation; 36 gaps remain visible.
- Real providers recorded in `fixtures/real/provider_responses/`: SEC EDGAR submissions/companyfacts, GLEIF LEI records, OpenFIGI keyed mappings, Marketstack keyed V1/V2 ticker responses (MIC/ISIN/LEI/CIK), Finnhub profiles/quotes, FMP stable profiles, EODHD EOD prices/FX/search, and ECB reference rates.
- Identity registry in `fixtures/real/identity_registry.json` is generated from those real responses: LEI, CIK, ISIN, FIGI, share class FIGI, MIC, venue, currency, listing validity and ticker history. Unverified voting rights are marked `not_verified_in_milestone_1`; unknown listing dates are null.
- TSMC ordinary/Taiwan and TSM ADR/New York share one issuer; 5:1 ADR ratio verified from the real FY2025 20-F cover text excerpt. Multi-currency lots (TWD and USD) aggregate once by issuer while both lots survive, using real EODHD prices and real ECB/EODHD FX.
- Historical ticker and delisting: Meta FB→META verified from SEC 8-K `0001326801-22-000070`; Twitter delisting verified from SEC Form 25-NSE/15-12G; Apple 4-for-1 split verified from SEC 8-K Exhibit 99.1.
- Point-in-time: SEC filing acceptance time and fact publication are enforced; FY2026 10-K/facts are hidden before acceptance and visible after; earlier cutoff selects the FY2025 10-K.
- Real filing: Microsoft FY2026 10-K `0001193125-26-323660`; normalized facts show revenue 331,839, net income 133,749, assets 758,376, liabilities 315,989, equity 442,387 and operating cash flow 182,935 USD_m; Assets = Liabilities + Equity with difference 0.0; real filing excerpt and full-document digest recorded.
- Caching/replay: repeated HTTP cache hits make zero external calls; replay verifies fixture digests and reproduces reports with zero external calls.

Still not integrated (visible in scorecard): local non-US filing routes, analyst/consensus feeds, translated evidence, intraday/bid-ask pricing and AI research. Some local price/FX lines are limited on current plans and fall back to US/ADR cross-checks where noted.

Next gate: milestone 2 — global statements, interim/annual documents, an Asian and a European local filing, translated evidence, units, corrected releases and the initial real-issuer cash-flow model.

## Key decisions

- Use official/free routes first where possible (SEC, GLEIF, ECB) and existing configured keys for mapping/price cross-checks (OpenFIGI, Marketstack, Finnhub, FMP, EODHD). No new subscription purchased.
- Never store or print API keys: provider URLs are redacted in recorded responses and cache metadata; `.env` stays gitignored.
- Distinguish verification levels in manifests: recorded real provider responses per field, verified SEC/ECB/text evidence, and explicit `not_verified` or `null` where no source proves a claim.
- Keep append-only fact versions keyed by accession/tag/period and select strictly by acceptance/publication time.
- Resolve identity by ISIN or ticker+MIC; refuse ambiguous tickers instead of guessing.
- Prices and FX for lots are real dated provider closes; holdings quantities are deterministic test inputs, explicitly labelled not a real portfolio.
