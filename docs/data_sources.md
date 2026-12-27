# Data sources, entitlements and caching

The engine treats providers as replaceable evidence sources behind explicit clients. Source rights,
entitlement and acquisition outcome are recorded per observation.

## Source catalogue

| Domain | Sources | Notes |
|---|---|---|
| Company filings (primary) | SEC EDGAR submissions/filings, Inline XBRL, company facts; issuer-hosted ESEF/UK Inline XBRL annual reports; earnings releases/exhibits | Primary evidence; period/accession/scope and publication date checked. Free. |
| Regulatory/geopolitical | Federal Register API, official regulator/government releases | Used for rules/sanctions/export controls; legal applicability to a company still needs product/geography evidence. |
| Macro and commodities | FRED/ALFRED (vintages), EIA | Point-in-time release vintages; frequency-aware freshness. FRED key optional for basic access; EIA needs `EIA_API_KEY`. |
| News discovery | Google News RSS, GDELT, Finnhub news, Federal Reserve/ECB/company feeds | Discovery-only unless a primary excerpt is acquired. Rate limits/outages recorded. |
| Market/reference | Recorded price/FX histories and profiles; OpenFIGI (`OPENFIGI_API_KEY`); provider fundamentals from FMP/EODHD/Marketstack/Alpha Vantage/Finnhub where configured | Entitlements differ by plan; unavailable providers degrade explicitly. |
| International identity | EDINET (`EDINET_API_KEY`), OpenDART (`OPENDART_API_KEY`), ESEF/UK sources | Coverage depends on structured filing availability; PDF-only or exempt filers remain unsupported. |
| AI | OpenAI via `chat_json` client (`OPENAI_API_KEY`) | Advisory roles only, budgeted, cached, citation-grounded. No AI without explicit key/allowance. |
| Brokers (read-only) | IBKR Flex/Web API, eToro API | Import snapshots only; no orders or mutations. See `broker_integration.md`. |

Configuration keys are documented in `.env.example`. Never commit real credentials, broker exports,
account identifiers or private portfolio reports.

## Entitlements and known operational limits

- SEC and free search/news routes cover the large majority of listed equity issuers; paid tiers
  did not add material NAV coverage in prior evaluations and are deliberately optional.
- ESEF/UK structured coverage is incomplete: PDF-only issuers (e.g. Rheinmetall), F-6-only issuers
  (e.g. Hermès) and ambiguous cross-listings can be unsupported. Restricted/inaccessible assets
  (e.g. NOVATEK) are treated as restricted in the portfolio, not as missing research.
- FRED/EIA/GDELT/Finnhub/FMP free tiers have rate limits or missing fields; provider errors are
  isolated, cached separately and disclosed. Some macro/sector series can be stale or discontinued.
- Identity resolution distinguishes resolved/no-match/ambiguous/rate-limited/auth/entitlement/
  provider-outage/network/insufficient-evidence outcomes with separate caches and TTLs, so transient
  failures do not poison verified mappings.
- No external call is made in offline mode: `INVEST_OFFLINE=1` (or `--offline`) raises
  `OfflineViolation` on unexpected network access.

## Caching and privacy

- Persistent caches under `.cache/` hold HTTP responses, AI results, usage/quota ledgers, broker
  snapshots, financial packages and recorded prompts/responses. They are gitignored and must be
  preserved; tests use private cache directories per worker.
- Generated reports, acceptance outputs and temporary experiments belong under `.cache/` (for
  example `.cache/reports/`, `.cache/validation/`, `.cache/benchmarks/`). Do not delete shared
  caches to simulate cold starts; use a fresh scoped directory for cold-start experiments.
- Permanent recorded fixtures live under `fixtures/real/` (real evidence), `fixtures/synthetic/`
  (clearly synthetic), `tests/fixtures/` (minimal regression inputs) and `benchmarks/` (frozen
  labelled benchmarks). `tests/validation/` holds independent reconstruction utilities.
- Provider responses and AI usage ledgers are reused across sessions to avoid paying twice.
  `--refresh` and `--no-ai-cache` are explicit opt-outs; offline replays never mutate caches.
- Commands: `uv run invest providers status`, `uv run invest ai usage`, `scripts/dev.py
  ai-cache-check`, `scripts/dev.py timings`.
