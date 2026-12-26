# Component testing guide and evidence (7.5.4B)

All 16 production components were executed individually through `scripts/dev.py run-stage --offline`-equivalent calls on frozen/recorded ASML evidence. Zero external HTTP requests and zero AI calls were made during stage execution.

| Stage | Validation | API calls | AI calls | Cache hits/misses | Elapsed (s) |
| --- | --- | --- | --- | --- | --- |
| news_discovery | pass | 0 | 0 | 0/0 | 0.0078 |
| news_document_acquisition | pass | 0 | 0 | 0/0 | 0.0071 |
| news_relevance | pass | 0 | 0 | 0/0 | 0.3391 |
| event_extraction | pass | 0 | 0 | 0/0 | 0.323 |
| event_deduplication | pass | 0 | 0 | 0/0 | 1.4438 |
| event_verification | pass | 0 | 0 | 0/0 | 1.4559 |
| event_timeline | pass | 0 | 0 | 0/0 | 1.4455 |
| event_duration | pass | 0 | 0 | 0/0 | 1.4236 |
| geopolitical_exposure | pass | 0 | 0 | 0/0 | 1.3888 |
| economic_transmission | pass | 0 | 0 | 0/0 | 1.4037 |
| event_financial_impact | pass | 0 | 0 | 0/0 | 1.4036 |
| event_valuation_impact | pass | 0 | 0 | 0/0 | 1.4084 |
| beneficiary_discovery | pass | 0 | 0 | 0/0 | 1.4056 |
| thesis_changes | pass | 0 | 0 | 0/0 | 1.4142 |
| event_cache_reuse | pass | 0 | 0 | 0/0 | 2.5266 |
| event_portfolio_exposure | pass | 0 | 0 | 0/0 | 0.0002 |

## Component stage commands

```bash
python scripts/dev.py run-stage --stage news_discovery --ticker ASML
python scripts/dev.py run-stage --stage news_document_acquisition --ticker ASML
python scripts/dev.py run-stage --stage news_relevance --ticker ASML
python scripts/dev.py run-stage --stage event_extraction --ticker ASML
python scripts/dev.py run-stage --stage event_deduplication --ticker ASML
python scripts/dev.py run-stage --stage event_verification --ticker ASML
python scripts/dev.py run-stage --stage event_timeline --ticker ASML
python scripts/dev.py run-stage --stage event_duration --ticker ASML
python scripts/dev.py run-stage --stage geopolitical_exposure --ticker ASML
python scripts/dev.py run-stage --stage economic_transmission --ticker ASML
python scripts/dev.py run-stage --stage event_financial_impact --ticker ASML
python scripts/dev.py run-stage --stage event_valuation_impact --ticker ASML
python scripts/dev.py run-stage --stage beneficiary_discovery --ticker ASML
python scripts/dev.py run-stage --stage thesis_changes --ticker ASML
python scripts/dev.py run-stage --stage event_cache_reuse --ticker ASML
python scripts/dev.py run-stage --stage event_portfolio_exposure --evidence <portfolio_event_document.json>
```

Each stage returns `{stage, ticker, inputs, outputs, validation, source_references, elapsed_seconds, api_calls, ai_calls, ai_eur, cache_hits, cache_misses}` and reuses the production services from `invest.analysis.event_*`.

## Freshness, reuse and selective invalidation

- Freshness policies separate source refresh, event state, economic assessment, dependency estimation and company impact; historical evidence is immutable unless corrected.
- A new article repeating an existing event does not automatically trigger complete AI reanalysis; freshness actions report `refresh_source` with `ai_reanalysis_required=false` until substantive economic facts change.
- Consumer registrations store consumed economic fact fingerprints; changing lifecycle/effective dates invalidates affected company assessments while preserving unrelated companies' cached conclusions.
- Failed transient requests use negative caching; missing entitlements are configuration-aware and never block other providers.
- Cross-company reuse shares canonical event identity while keeping company-specific consequences, evidence and thesis interpretations separate.
