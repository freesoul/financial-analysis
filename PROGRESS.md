# Progress

Last updated: 2026-12-22

## Status

- Milestone 0: complete and re-verified.
- Milestone 1: complete.
- Test suite: 65 tests pass.
- Static checks: `ruff check .`, `ruff format --check .` and `pylint src tests` pass cleanly; tooling is configured in `pyproject.toml`.
- Milestone 1 fixtures use recorded real provider responses; no identity field, market price, LEI, ISIN, MIC or corporate-action date is manually invented.
- No subscription purchased in this milestone; no paid AI calls. Existing configured provider keys were used for Marketstack, Finnhub, FMP, EODHD and OpenFIGI. Estimated incremental cost €0.00 (per-call billing is not exposed by the configured providers).

## Milestone 0 acceptance

Verified by tests and CLI:

- FCFF valuation reproduces terminal value 1,648, enterprise value 1,552.293578 and €6.761468 per share.
- 5-point duty on 1,000 customs value with 60% recovery and 25% tax relief gives 15 after tax per year, €0.068807 per share for one year and €0.189847 for three years, with no terminal haircut.
- Two listings of one issuer, dated revision with two evidence versions, shared-input update affecting both companies, isolated recovery override, earlier-cutoff exclusion and zero external calls on unchanged rerun work.
- Same-period cycles, inconsistent units and WACC less than or equal to growth are rejected.
- CLI text/JSON reports and frozen-evidence replay work.

## Milestone 1 acceptance

Acceptance gate: show a symbol-by-field pilot scorecard, point-in-time selection and one permitted real filing in the same report.

Verified with real provider responses (recorded under `fixtures/real/provider_responses/`):

- **Pilot scorecard**: 12 global issuers, 96 field rows (legal identity, market instrument, filings, financial facts, local filings, FX, prices, analyst views) with 36 visible gaps and fallbacks/limitations.
- **Providers actually called and recorded**:
  - SEC EDGAR submissions + companyfacts for 13 filers (live probe, recorded trimmed responses).
  - GLEIF LEI records for all pilot issuers + Meta/Apple; Hermes LEI found by GLEIF fuzzy search (`gleif_search.json`).
  - OpenFIGI keyed ISIN mapping for 16 securities.
  - Marketstack keyed V2 ticker metadata for pilot/local lines (V1 fallback for RACE.XMIL and delisted TWTR) supplying MIC, ISIN, LEI, CIK, venue.
  - Finnhub keyed profiles/quotes for accessible symbols supplying exchange/currency/IPO and quote cross-checks; some local endpoints return 403 on the current plan (recorded as limited gaps).
  - FMP stable profile keyed responses (legacy endpoint unavailable; stable endpoint worked) supplying ISIN/CIK/currency/exchange/price cross-checks.
  - EODHD keyed EOD prices/search/FX for local lines and EURTWD; 10 pilot lines verified, Toyota/HDFC local EOD unavailable so their price rows are limited to US/ADR cross-checks.
  - ECB EUR/USD reference rates.
- **Identity registry**: generated from those responses; LEI, CIK, ISIN, FIGI, share-class FIGI, MIC, venue, currency, listing validity and ticker history. `voting_rights` is explicitly `not_verified_in_milestone_1`; listing dates are null where no matched source verified them.
- **DR and cross-currency lots**: TSMC ordinary (`2330.TW`, TWD) and ADR (`TSM`, USD) share one issuer; 5:1 ratio verified from the real FY2025 20-F cover text. Cross-currency lots aggregate once by issuer with both lots preserved using real EODHD closes for 2026-12-21 and real ECB/EODHD FX.
- **Corporate actions**: Meta FB→META ticker change verified from real SEC 8-K `0001326801-22-000070` (effective 2022-06-09); Twitter delisting verified from real SEC 25-NSE/15-12G filings; Apple 4-for-1 split verified from real SEC 8-K Exhibit 99.1.
- **Point-in-time**: SEC filing acceptance time and fact availability enforced. At 2026-07-29T19:00Z FY2026 filing/facts are hidden; at 20:30Z they are visible. Earlier cutoff 2025-08-15 selects FY2025 10-K and revenue 281,724 USD_m. Restatement versions are preserved by accession.
- **Real filing**: Microsoft FY2026 10-K accession `0001193125-26-323660`, accepted 2026-07-29T20:08:01Z; revenue 331,839, net income 133,749, assets 758,376, liabilities 315,989, equity 442,387, operating cash flow 182,935, cash 20,935 USD_m. Balance-sheet reconciliation passed with difference 0.0. Real filing excerpt contains registrant name, fiscal-year heading and reported revenue display; full document digest recorded.
- **Caching/replay**: repeated HTTP cache hits make zero external calls; replay verifies fixture digests and reproduces reports with zero external calls.
- **Key hygiene**: API keys are redacted from recorded provider URLs and cache metadata; `.env` exists locally and is gitignored; `.env.example` documents all keys.

## Commands

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v

PYTHONPATH=src python3 -m invest offline-case --format text
PYTHONPATH=src python3 -m invest offline-case --format json --output runs/m0.json
PYTHONPATH=src python3 -m invest replay runs/m0.json --format text

PYTHONPATH=src python3 -m invest coverage --format text
PYTHONPATH=src python3 -m invest coverage --format json
PYTHONPATH=src python3 -m invest coverage --live --format text --save-snapshot fixtures/real/pilot_coverage.json

PYTHONPATH=src python3 -m invest identity --ticker RACE --mic XNYS --format json
PYTHONPATH=src python3 -m invest identity --isin TW0002330008 --format json
PYTHONPATH=src python3 -m invest identity --ticker FB --mic XNAS --format json

PYTHONPATH=src python3 -m invest data-case --format text
PYTHONPATH=src python3 -m invest data-case --format json --output runs/m1.json
PYTHONPATH=src python3 -m invest replay runs/m1.json --format text
```

## Implementation decisions

- Use official/free routes first (SEC EDGAR, GLEIF, ECB) and existing configured keys for mapping/price cross-checks (OpenFIGI, Marketstack, Finnhub, FMP, EODHD). No new subscription.
- Record trimmed real provider responses with source URL (secrets redacted), retrieved timestamp and response digest; build the identity registry from those files instead of hand-entering fields.
- Distinguish verification levels in manifests: recorded real provider responses per field, verified SEC/ECB/text evidence, and explicit `not_verified`/`null` where no source proves a claim. `voting_rights`, unprobed listing dates and missing local lines stay visible.
- Keep append-only fact versions keyed by accession/tag/period; point-in-time selection uses acceptance time when filing metadata matches, otherwise next UTC day for date-only facts.
- Resolve identity by ISIN or ticker+MIC; refuse ambiguous tickers rather than guessing.
- Model listing currency separately from security; one security can have several listings/currencies.
- HTTP cache keys use the secret request URL hash, while persisted metadata and recorded responses store redacted URLs so API keys never appear in fixtures or reports.
- `.env` is gitignored; `.env.example` documents every required/optional key.

## Verified versus unverified

Verified with real data:

- SEC EDGAR submissions/companyfacts and real Microsoft FY2026 10-K facts/metadata/document digest.
- GLEIF LEI records, OpenFIGI keyed mappings, Marketstack keyed ticker metadata, Finnhub keyed profiles/quotes, FMP stable profiles, EODHD keyed EOD/search/FX, ECB reference rates.
- Real TSMC FY2025 20-F cover text for ADR ratio 5.
- Real SEC filings for Meta ticker change, Twitter delisting and Apple split.
- Real EOD closes used in lots case (TSMC 2330.TW 2195 TWD, TSM 358.04 USD on 2026-12-21) and real FX (ECB EUR/USD 1.0707; EODHD EUR/TWD 35.338001251221).

Explicitly labelled / limited / not verified:

- `voting_rights` is not extracted in milestone 1 and is marked `not_verified_in_milestone_1`.
- Listing `valid_from` is populated only from a matching Finnhub IPO profile; otherwise null.
- Sample lots quantities are deterministic test inputs (not a real portfolio); prices and FX are real dated provider closes.
- M1 local non-US filing routes, ESEF, EDINET, OpenDART, MOPS/TWSE, HKEX, NSE, CVM and ASX connectors are not integrated; gaps visible.
- Toyota/HDFC local-line EOD prices unavailable on current configured routes -> price row limited to US/ADR cross-checks.
- FX verified for USD/EUR/TWD only; JPY/KRW/HKD/INR/BRL/AUD conversions remain limited.
- Analyst views, translated evidence, corrected releases and intraday/bid-ask data are not integrated.
- Provider responses stored in fixtures are trimmed field subsets with recorded digests/transformations, not full raw archives; SEC full 10-K excerpt/digest is recorded.
- Milestone 0 fixtures remain synthetic by design (fictional issuers) and are kept separate under `src/invest/cases/offline_fixture.py`.

## Required and optional API credentials

No paid credential is required for milestone 1. `.env` is populated locally and gitignored. For milestone 2 local filings, one free key is needed depending on the chosen Asian route:

| Provider | Required? | Registration / docs | Tier and price | Env var | Free alternative |
| --- | --- | --- | --- | --- | --- |
| SEC EDGAR | Contact required for live requests | https://www.sec.gov/about/developer-resources | Free public; no paid tier; <10 req/s | `SEC_USER_AGENT_CONTACT` | None; official free route |
| GLEIF | No | https://www.gleif.org/en/lei-data/gleif-api | Free public | none | None needed |
| OpenFIGI | Optional/free key used | https://www.openfigi.com/api/documentation | Free; API key raises limits | `OPENFIGI_API_KEY` | Anonymous OpenFIGI (lower limits) |
| ECB Data Portal | No | https://data.ecb.europa.eu/help/api/overview | Free public | none | None needed |
| Marketstack | Existing key used | https://marketstack.com/pricing | Existing plan; no purchase in milestone 1 | `MARKETSTACK_API_KEY` | V2 ticker + V1 fallback; manual CSV |
| Finnhub | Existing key used | https://finnhub.io/pricing | Existing plan; free tier may be limited for local markets | `FINNHUB_API_KEY` | Profile/quote fallback via FMP/Marketstack |
| FMP | Existing key used | https://site.financialmodelingprep.com/developer/docs/pricing | Stable profile endpoint worked; legacy endpoint unavailable | `FMP_API_KEY` | EODHD/Marketstack cross-checks |
| EODHD | Existing key used | https://eodhd.com/pricing | EOD data allowed on current key; no intraday | `EODHD_API_KEY` | Marketstack/FMP/Finnhub |
| FRED / ALFRED | Optional future macro | https://fred.stlouisfed.org/docs/api/api_key.html | Free | `FRED_API_KEY` | ECB/BIS/World Bank public APIs |
| OpenAI | Optional future AI | https://platform.openai.com/api-keys | Paid pay-as-you-go under €15/month AI allowance | `OPENAI_API_KEY` | Deterministic model with no AI |
| EDINET | Needed for Japan local filing route | https://disclosure2.edinet-fsa.go.jp/guide/static/disclosure/WEEK0060.html | Free registration/API key | `EDINET_API_KEY` | JPX/TDnet permitted public pages |
| OpenDART | Needed for Korea local filing route | https://opendart.fss.or.kr/ | Free API key | `OPENDART_API_KEY` | DART public viewer permitted import |
| Alpha Vantage | Optional | https://www.alphavantage.co/support/#api-key | OVERVIEW returned premium-only on current key; premium plans paid | `ALPHA_VANTAGE_API_KEY` | EODHD/FMP/Finnhub |

Budget controls in `.env.example`: `INVEST_MONTHLY_BUDGET_EUR=50`, `INVEST_FEED_CEILING_EUR=27`, `INVEST_AI_ALLOWANCE_EUR=15`, `INVEST_AI_RESERVE_EUR=5`.

Asked user: for milestone 2 local Asian filing choose either Japan EDINET (`EDINET_API_KEY`) or Korea OpenDART (`OPENDART_API_KEY`) free registration; no subscription purchase required. The current Alpha Vantage key cannot access `OVERVIEW` (premium); alternatives EODHD/FMP/Marketstack already provide profile/price fields, so no Alpha Vantage upgrade is needed.

## Outstanding limitations and technical debt

- Snapshot refresh is manual; no scheduled refresh, retry-after handling, exponential backoff or negative-cache policy yet.
- Provider response fixtures are trimmed subsets; full raw archive/CDN snapshot store not built.
- Coverage latency is recorded as probe output, not longitudinal delay metrics.
- OpenFIGI exchange code to MIC mapping is curated; Marketstack verification covers selected symbols only.
- SEC companyfacts parser covers nine mapped tags; custom tags, dimensions, notes, amendments and corrected release diffs are pending milestone 2.
- FX verified only USD/EUR/TWD; add verified rates for JPY/KRW/HKD/INR/BRL/AUD.
- Toyota/HDFC local prices limited; need a route for local exchange EOD or clearly keep US/ADR proxy labelled.
- Voting rights and detailed share-class rights are not extracted.
- Local non-US filing connectors and translations are pending milestone 2.
- No historical intraday/bid-ask store; EOD only.
- Milestone 1 replay verifies recorded local fixture digests, not a self-contained embedded archive.
- `.env` exists locally and is ignored; never commit it or print its values.

## Next milestone: 2 — Global statements (steps 3 and 4)

Acceptance gate: verify interim and annual documents, an Asian and a European local filing, translated evidence, units and a corrected release; run the initial cash-flow model and checks on a real issuer.

Detailed tasks:

1. **European local filing route**: integrate one official ESEF/local repository (e.g. filings.xbrl.org or national repository) for a European pilot issuer; record access terms, parser, digest and fallback.
2. **Asian local filing route**: integrate one official route — Japan EDINET (needs free `EDINET_API_KEY`) or Korea OpenDART (needs free `OPENDART_API_KEY`); ask user for the chosen free key before live testing; Taiwan MOPS/TWSE as alternative.
3. **Interim + annual document verification**: ingest annual and interim filings, detect forms/periods, compare against SEC 20-F/6-K where available.
4. **Corrected releases / amendments**: store original, amendment and restatement versions with announced/available timestamps and supersedes chain; test corrected-release invalidation without overwriting prior facts.
5. **Translation evidence**: preserve original-language excerpt + locator, translation, translator/model identifier and review state; link both to same evidence ID.
6. **Units and taxonomies**: add IFRS/Japanese/Korean/Taiwanese XBRL mappings, currency scaling (JPY/KRW/TWD/EUR/USD), fiscal-period reconciliation and confidence labels; verify FX rates for required currencies using configured providers or add needed free/paid route.
7. **Initial real-issuer cash-flow model**: run the common FCFF model from step 4 on one real issuer using verified actuals from a real filing, explicit forecast drivers, WACC/growth validation, balance-sheet/cash-flow checks and refusal reasons for missing inputs.
8. **Tests and report**: offline real snapshots + opt-in live probes, PIT amendment test, translated evidence test, unit reconciliation, corrected-release invalidation, real-issuer valuation report, CLI update and PROGRESS update.
