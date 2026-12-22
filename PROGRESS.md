# Progress

Last updated: 2026-12-22

## Status

- Milestone 0: complete and re-verified.
- Milestone 1: complete.
- Milestone 2: complete.
- Test suite: 81 tests pass.
- Static checks: `ruff check .`, `ruff format --check .` and `pylint src tests` pass cleanly; tooling is configured in `pyproject.toml`.
- Milestone 2 fixtures use recorded real SEC, ESEF and Taiwan MOPS data; forecast paths are explicitly labelled illustrative assumptions, not guidance.
- Cost incurred: €0.00 new subscriptions and €0.00 paid AI calls; existing configured keys were reused.

## API credential limitation reported before proceeding

- `EDINET_API_KEY` and `OPENDART_API_KEY` are still placeholders in `.env`. Japan EDINET and Korea OpenDART routes were therefore not used.
- Milestone 2 completed the Asian local filing requirement through the public Taiwan MOPS/TWSE route (no API key, no subscription), and the European route through Ferrari N.V. ESEF xBRL-JSON (public filing index, no key).
- `ALPHA_VANTAGE_API_KEY` remains limited to the non-premium tier (`OVERVIEW` refused as premium). No Alpha Vantage upgrade is needed because EODHD/FMP/Marketstack provide required profile/price fields.
- No new API key or subscription is required for milestone 2.

## Milestone 0 acceptance

Verified by tests and CLI:

- FCFF valuation reproduces terminal value 1,648, enterprise value 1,552.293578 and €6.761468 per share.
- 5-point duty on 1,000 customs value with 60% recovery and 25% tax relief gives 15 after tax per year, €0.068807 per share for one year and €0.189847 for three years, with no terminal haircut.
- Two listings of one issuer, dated revision with two evidence versions, shared-input update affecting both companies, isolated recovery override, earlier-cutoff exclusion and zero external calls on unchanged rerun work.
- Same-period cycles, inconsistent units and WACC less than or equal to growth are rejected.
- CLI text/JSON reports and frozen-evidence replay work.

## Milestone 1 acceptance

Verified:

- Pilot scorecard: 12 global issuers × 8 fields = 96 rows with provider, status, cost, delay, legal use, fallback and limitation; 36 gaps visible.
- Real providers recorded in `fixtures/real/provider_responses/`: SEC EDGAR, GLEIF, OpenFIGI, Marketstack, Finnhub, FMP, EODHD and ECB.
- Identity registry derived from real provider responses with LEI, CIK, ISIN, FIGI, MIC, currency, venues, ticker history and corporate actions. Unverified voting rights are explicit; unverified listing dates are null.
- TSMC ADR ratio 5:1 from real 20-F cover text; multi-currency lots use real EOD prices and real FX.
- Meta FB→META from real SEC 8-K; Twitter delisting from SEC 25-NSE/15-12G; Apple split from SEC 8-K Exhibit 99.1.
- Microsoft FY2026 10-K point-in-time facts, balance reconciliation and machine replay verified.

## Milestone 2 acceptance

Acceptance gate: verify interim and annual documents, an Asian and a European local filing, translated evidence, units and a corrected release; run the initial cash-flow model and checks on a real issuer.

Verified with recorded real filing snapshots under `fixtures/real/statements/`:

- **Annual and interim documents**: Microsoft FY2026 10-K (`0001193125-26-323660`, accepted 2026-07-29T20:08:01Z) and Q1 FY2027 10-Q (`0001193125-26-436133`, accepted 2026-10-28T20:07:39Z). Annual revenue 331,839 USD_m, net income 133,749; interim revenue 92,279, net income 36,629; both balance-sheet identities passed with zero difference.
- **European local filing**: Ferrari N.V. 2025 ESEF xBRL-JSON (`filings.xbrl.org`, LEI 549300RIVY5EX8RCON76). Revenue 7,145.768 EUR_m, profit 1,599.516, assets 9,628.352, equity 3,914.742, EquityAndLiabilities 9,628.352 (reconciled difference 0.0), derived liabilities 5,713.610, operating cash flow 2,349.306 and capex 485.210; FY2024 comparative revenue 6,676.668. Original report XHTML URL and response digest recorded.
- **Asian local filing**: TSMC Taiwan MOPS real inline XBRL annual 2025Q4 and interim 2026Q2. Units explicitly read as 新臺幣仟元 / NT$ thousands (scale=3); normalized to TWD_m. Annual revenue 3,809,054.272, assets 7,933,023.878, liabilities 2,472,228.595, equity 5,460,795.283; interim Q2 revenue 1,270,380.250 (standalone quarter), operating cash flow 1,482,341.242 (year-to-date 2026-01-01..2026-06-30). Both balance identities passed with zero difference.
- **Translated evidence**: real Chinese labels preserved next to issuer's official English bilingual labels (e.g. 營業收入合計 → Total operating revenue) with `verified_issuer_bilingual` status and source locators. An unresolved critical translation raises `TranslationError` and blocks calculation (tested).
- **Units**: explicit normalization for USD_m (SEC raw USD / 1e6), EUR_m (ESEF xBRL-JSON EUR / 1e6) and TWD_m (MOPS raw thousand × 1e3 / 1e6); normalization check passed.
- **Corrected release**: real TSMC 6-K (2025-07-17) and 6-K/A (2025-07-21). Earlier cutoff sees `to increase by close to 30%`; later cutoff sees `to increase by around 30%`; corrected claim supersedes the earlier claim version and superseded version remains in history. Original presentation page 9 is an image; original wording is quoted verbatim in the real 6-K/A cover description.
- **Initial real-issuer cash-flow model**: Microsoft FY2026 actual bridge: cash tax rate 12.77% (cash taxes / pretax income), NOPAT 135,414.89, D&A 44,403, capex 115,948, NWC increase 4,895; FCFF from drivers 58,974.89 vs OCF-based FCFF 60,317.31 (difference -1,342.42, 2.2%, within 5% tolerance; passed). Base/bear/bull per-share values USD 155.60 / 87.30 / 220.50; EV 1,123,145.93 USD_m base; terminal value share 84.7% (high dependence explicitly reported); 9-point WACC/terminal-growth sensitivity table; market reference EODHD close 458.76 USD on 2026-12-21 shown but not used in intrinsic value. All 16 checks passed.
- **Replay**: all statements fixtures digests verified; replay reproduces report and fingerprint with zero external calls; tampered digest rejected.

## Commands

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
ruff check .
ruff format --check .
pylint src tests

PYTHONPATH=src python3 -m invest offline-case --format text
PYTHONPATH=src python3 -m invest offline-case --format json --output runs/m0.json
PYTHONPATH=src python3 -m invest replay runs/m0.json --format text

PYTHONPATH=src python3 -m invest coverage --format text
PYTHONPATH=src python3 -m invest coverage --format json
PYTHONPATH=src python3 -m invest coverage --live --format text --save-snapshot fixtures/real/pilot_coverage.json

PYTHONPATH=src python3 -m invest identity --ticker RACE --mic XNYS --format json
PYTHONPATH=src python3 -m invest identity --isin TW0002330008 --format json

PYTHONPATH=src python3 -m invest data-case --format text
PYTHONPATH=src python3 -m invest data-case --format json --output runs/m1.json
PYTHONPATH=src python3 -m invest replay runs/m1.json --format text

PYTHONPATH=src python3 -m invest statements-case --format text
PYTHONPATH=src python3 -m invest statements-case --format json --output runs/m2.json
PYTHONPATH=src python3 -m invest replay runs/m2.json --format text
```

## Implementation decisions

- Use official public routes where available; keep all new milestone 2 report-time operations offline and deterministic from recorded real snapshots.
- Parse structured XBRL/iXBRL before OCR or AI: SEC XBRL facts, ESEF xBRL-JSON, MOPS inline XBRL. Preserve raw values, source multipliers, units, periods, labels, source URLs and digests.
- Distinguish period kinds explicitly: `instant`, `standalone` quarter, `year_to_date` cumulative flow and `annual`; never infer standalone quarterly performance by subtracting annual figures.
- Preserve original Chinese text and issuer-provided English labels as translation evidence; unreviewed critical translation blocks calculation.
- Keep claim versions append-only with `available_at`, `first_observed_at`, `version` and `supersedes`; select strictly by cutoff and never overwrite superseded claims.
- Consolidated FCFF model requires named actual inputs, validates WACC > terminal growth and tax/margin ranges, uses cash taxes for NOPAT, reconciles FY drivers to OCF-based FCFF within a visible 5% tolerance, and displays terminal dependence and scenario/sensitivity ranges.
- Forecast assumptions are explicit illustrative drivers anchored to real FY2026 actuals; they are not company guidance or a price target.

## Verified versus unverified

Verified with real data:

- Microsoft FY2026 10-K and Q1 FY2027 10-Q facts, periods, acceptance times and balance sheets.
- Ferrari 2025 ESEF xBRL-JSON facts, periods, units, comparative year and balance identity.
- TSMC 2025Q4/2026Q2 MOPS inline XBRL facts, Chinese/English labels, units, scale, cumulative/standalone periods and balances.
- TSMC 6-K → 6-K/A correction wording and supersedes chain from real SEC filings.

Explicitly limited / unverified:

- European ESEF index metadata page and report XHTML timed out/flaked during capture; xBRL-JSON facts and digests are recorded and original report XHTML URL is preserved, but ESEF validation messages/publication timestamp were not captured.
- Original TSMC presentation page 9 is an image; original wording comes from the issuer's quoted correction in real 6-K/A, not OCR.
- MOPS snapshots use retrieval time as conservative availability timestamp because MOPS page does not expose an exact acceptance timestamp.
- Translations use issuer bilingual labels only; no independent human translation or AI translation review was performed.
- Corrected release is a qualitative outlook wording correction, not a numeric restatement.
- Forecast assumptions and scenarios are illustrative; cash-flow bridge residual is within 5% tolerance but not zero because companyfacts does not expose every OCF adjustment line.
- Local non-US filing routes beyond the integrated Ferrari ESEF and TSMC MOPS paths remain unintegrated; Japan EDINET and Korea OpenDART need free keys (`EDINET_API_KEY`, `OPENDART_API_KEY`).
- Analyst views, intraday/bid-ask prices, translated free-text notes and numeric restatement detection remain pending.

## Required and optional API credentials

No paid credential or new subscription was required for milestones 0–2. `.env` is populated locally and gitignored; `.env.example` documents all keys.

| Provider | Required? | Registration / docs | Tier and price | Env var | Free alternative |
| --- | --- | --- | --- | --- | --- |
| SEC EDGAR | Contact required for live requests | https://www.sec.gov/about/developer-resources | Free public; no paid tier; <10 req/s | `SEC_USER_AGENT_CONTACT` | None; official free route |
| GLEIF / ECB | No | https://www.gleif.org/en/lei-data/gleif-api ; https://data.ecb.europa.eu/help/api/overview | Free public | none | None needed |
| OpenFIGI | Optional/free key used | https://www.openfigi.com/api/documentation | Free; key raises limits | `OPENFIGI_API_KEY` | Anonymous OpenFIGI |
| Marketstack / Finnhub / FMP / EODHD | Existing keys used | see `.env.example` registration URLs | Existing plans; no purchase made | respective env keys | Permitted CSV/manual and cross-provider routes |
| Taiwan MOPS / TWSE | No | https://mopsov.twse.com.tw/ | Free public | none | None needed |
| ESEF / filings.xbrl.org | No | https://filings.xbrl.org/ | Free public | none | Issuer/ESEF official report package |
| EDINET | Needed for Japan local route | https://disclosure2.edinet-fsa.go.jp/guide/static/disclosure/WEEK0060.html | Free registration/API key | `EDINET_API_KEY` (placeholder) | JPX/TDnet permitted public pages |
| OpenDART | Needed for Korea local route | https://opendart.fss.or.kr/ | Free API key | `OPENDART_API_KEY` (placeholder) | DART public viewer permitted import |
| FRED / ALFRED | Optional for next milestone macro | https://fred.stlouisfed.org/docs/api/api_key.html | Free | `FRED_API_KEY` | ECB/BIS/World Bank public APIs |
| OpenAI | Optional | https://platform.openai.com/api-keys | Paid pay-as-you-go under €15/month AI allowance | `OPENAI_API_KEY` | Deterministic model with no AI; not used so far |
| Alpha Vantage | Optional | https://www.alphavantage.co/support/#api-key | Current key refused `OVERVIEW` (premium-only); premium plans paid | `ALPHA_VANTAGE_API_KEY` | EODHD/FMP/Finnhub already provide needed fields |

Budget controls in `.env.example`: `INVEST_MONTHLY_BUDGET_EUR=50`, `INVEST_FEED_CEILING_EUR=27`, `INVEST_AI_ALLOWANCE_EUR=15`, `INVEST_AI_RESERVE_EUR=5`.

## Outstanding limitations and technical debt

- ESEF index metadata/validation messages and MOPS acceptance timestamps not captured; add cached index metadata where accessible.
- MOPS parser handles consolidated face facts and bilingual labels; notes, segment dimensions and complex tables are not yet parsed.
- ESEF parser supports a mapped IFRS subset; taxonomy extensions and all statement line items are not fully normalized.
- Corrected-release support models textual claims; numeric restatement graph/diff and amendment invalidation across all document types are still pending.
- Translation workflow lacks human/LLM review queue and language detection beyond issuer bilingual labels.
- Cash-flow model forecast assumptions are static illustrative paths; automate driver derivation, longer horizon options, working-capital/segment detail and scenario persistence.
- Terminal value share is 84.7% in the base case; production model needs longer explicit horizon and reverse DCF/expectations bridge.
- No paid analyst feed, intraday/bid-ask data, live consensus or event calendar integrated yet.
- Snapshot refresh is manual; add retry/backoff and recording of source response timestamps for flaky public endpoints.
- `.env` exists locally and is ignored; never commit it or print its values.

## Next milestone: 3 — Shared conditions (step 5)

Acceptance gate: publish dated economic, volatility, event-duration and sector outputs with uncertainty, kept separate from company calculations and visibly sourced.

Detailed tasks:

1. **Economic conditions**: integrate free/configured macro sources (ECB/BIS/World Bank public; FRED/ALFRED if the free `FRED_API_KEY` is populated) for policy rates, inflation, growth, credit and yield curves; store dated snapshots with vintage/revision metadata.
2. **Market/volatility conditions**: record dated volatility proxies (realized volatility from configured EOD prices, CBOE/public index if permitted), FX and commodity conditions, covariance/uncertainty bands and staleness flags.
3. **Event duration and sector conditions**: implement a dated economic/event calendar and sector-cycle indicators with event-duration windows, confidence/uncertainty labels and source provenance; avoid calendar lookahead.
4. **Uncertainty and separation**: output `conditions` records separate from company/intrinsic calculations with central/adverse/favorable paths and uncertainty intervals; ratio/sector overlays must be attributable and optional.
5. **Point-in-time and coverage**: apply strict publication/first-observation cutoffs, revisions and source snapshots; expose missing/stale series with fallback limitations.
6. **Report and CLI**: add a `conditions-case` report/CLI and replay manifest, joined into documentation; keep existing commands functional.
7. **Tests and verification**: unit tests for vintage selection, uncertainty bounds, event windows, stale data refusal, sector mapping and replay; record real provider snapshots; update PROGRESS.md and report any credentials needed (FRED key free if selected).
