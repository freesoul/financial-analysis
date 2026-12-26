# Source routing, entitlement and rights acceptance (7.5.4B)

Bounded live probe executed 2026-12-26; AI calls: 0. See `m7_5_4b_source_entitlements.json` for the full capability ledger and source catalog.

## Probe summary

| Provider | Status | Credential env | Detail |
| --- | --- | --- | --- |
| sec_edgar | operational | n/a | submissions HTTP 200; name=Apple Inc. |
| federal_register | operational | n/a | documents HTTP 200; results=3866 |
| federal_reserve | operational | n/a | feed HTTP 200; bytes=9798 |
| ecb | operational | n/a | feed HTTP 200; bytes=5889 |
| gdelt | rate_limited | n/a | doc API HTTP 429; bytes=444 |
| google_news_rss | operational | n/a | feed HTTP 200; bytes=135716 |
| finnhub | operational | FINNHUB_API_KEY | company-news HTTP 200; items=250 |
| fred | operational | FRED_API_KEY | observations=5; latest=2026-12-22 |
| eia | unavailable_credentials | EIA_API_KEY | EIA_API_KEY not configured; alternative routes remain usable |

## Documented rights and tiers (selected routes)

| Source | Family | Tier | Access | Rights class | Redistribution | Excerpts |
| --- | --- | --- | --- | --- | --- | --- |
| sec_edgar | official_corporate | A | public_keyless | official_public_domain | False | True |
| issuer_ir | official_corporate | B | public_web | issuer_release | False | True |
| edinet | official_corporate | A | public_key_optional | official_public_domain | False | True |
| opendart | official_corporate | A | public_key_optional | official_public_domain | False | True |
| federal_register | official_government | A | public_keyless | official_public_domain | False | True |
| govinfo | official_government | A | public_key_optional | official_public_domain | False | True |
| bis | official_government | A | public_web | official_public_domain | False | True |
| ofac | official_government | A | public_web | official_public_domain | False | True |
| eurlex | official_government | A | public_keyless | official_public_domain | False | True |
| federal_reserve | monetary_macro | A | public_keyless | official_public_domain | False | True |
| ecb | monetary_macro | A | public_keyless | official_public_domain | False | True |
| fred | monetary_macro | A | public_key | statistical_series | False | True |
| eia | commodities_energy | A | public_key_optional | statistical_series | False | True |
| gdelt | global_news_discovery | D | public_keyless | discovery_only | False | False |
| google_news_rss | global_news_discovery | D | public_keyless | discovery_only | False | False |
| finnhub | financial_news_provider | C | existing_entitlement | public_api_metadata | False | True |
| alpha_vantage | financial_news_provider | C | existing_entitlement | public_api_metadata | False | True |
| fmp_news | financial_news_provider | C | existing_entitlement | public_api_metadata | False | True |
| eodhd_news | financial_news_provider | C | existing_entitlement | public_api_metadata | False | True |
| reliefweb | geopolitical_datasets | B | public_api | public_api_metadata | False | True |
| acled | geopolitical_datasets | C | access_restricted | public_api_metadata | False | True |

## Claim-dependent quality

- Source type, quality tier and authority are stored separately from claim status; an issuer/government statement is not independent verification of its own expected outcome.
- Discovery feeds and financial-news providers are discovery-only; headlines/snippets cannot establish a material quantitative claim.
- Evidence-status ladder: event reported → announcement verified → consequence hypothesized → consequence supported → consequence observed → quantitative impact verified.
- Material numeric claims require an accessible locator; unsupported causal explanations are rejected.
- Failed provider outcomes (rate limits, missing entitlement, temporary failures, unsupported routes, missing credentials) are tracked individually without discarding other providers' evidence.
