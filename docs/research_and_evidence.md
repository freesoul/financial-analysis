# Research and evidence

The research system is designed to distinguish what is directly evidenced from what is derived,
assumed, merely discovered or unresolved. This document records source, event and research-quality
rules.

## Source hierarchy and routing

- **Primary regulatory/company sources**: SEC EDGAR filings and Inline XBRL/company facts, issuer
  annual reports and ESEF/UK structured filings, official earnings releases and exhibits, Federal
  Register rules and official government/regulator documents.
- **Macro and official statistical sources**: FRED with ALFRED vintages, EIA supply/production
  observations, Federal Reserve/ECB official statements and rates. Point-in-time vintage and
  frequency-aware freshness are preserved.
- **Market and reference data**: recorded price/FX/fundamentals and verified issuer identity
  mappings. Market data is filtered for corporate actions and point-in-time availability.
- **Discovery and third-party context**: Google News RSS, GDELT, Finnhub and other provider
  headlines are discovery leads, not verified material facts. Discovery-only items remain marked
  unknown until primary evidence is acquired. Provider/analyst views are external context, never
  automatically accepted as primary financial evidence.
- Source routing records entitlement/rights, availability, retrieval status and whether an excerpt
  was actually acquired. Rate limits, missing credentials and provider outages are isolated and
  disclosed; a failed provider call does not poison identity caches or erase successful results.
- Primary-source claims carry accession/URL, locator, form, period, currency/unit and extraction
  method. Source ownership/scope checks prevent peer, foreign or unknown-company records from being
  attributed to the subject.

## Evidence grades and refusal

- Financial and event relationships use the A–F quantification hierarchy (A disclosed sensitivity
  → F qualitative only). Any numeric effect requires traceable evidence and resolved magnitude;
  company exposure share, units and tax basis must be known. Missing exposure remains unresolved,
  not zero.
- Qualitative mechanisms are never converted to numbers. Assumption ranges stay labelled
  scenario-only and are not promoted to disclosed facts. AI-proposed coefficients without evidence
  are refused.
- Indicators retain freshness (`current`, `delayed`, `stale`, `discontinued`,
  `definition_changed`, `insufficient_history`, `unavailable`) and definition/scope metadata.
- Where evidence is insufficient (for example a PDF-only issuer, missing ADR-cover evidence,
  ambiguous identity or unresolved material claim), the system returns an explicit refusal or
  conditional state with reasons. It does not fabricate inputs or silently substitute defaults.

## Event intelligence

- Canonical events are append-only with versions, open categories, lifecycle states and
  source/claim verification. Deduplication distinguishes syndication from independent corroboration
  and records corrections/amendments/reversals. Point-in-time timelines and selective invalidation
  are preserved.
- Event relevance/materiality separates: event occurrence, subject relevance, financial
  materiality, substantiveness (actual document body versus header/cover/shell), verification status
  and accounting treatment (recurring vs exceptional candidate). Corporate announcements without
  value/magnitude remain leads.
- Material headline follow-up uses a bounded outcome ladder (confirmed / insufficient / rejected /
  etc.) and never auto-promotes discovery-only evidence. Benchmark labels are frozen; re-evaluation
  does not change labels.
- Event transmission, duration, probabilities, beneficiaries, opposing exposures, thesis changes,
  red-flag deduplication and portfolio look-through are described in `financial_methodology.md`
  and `portfolio_methodology.md`. Beneficiary research candidates require a supported mechanism,
  evidence and capture capability; opposing exposures are preserved rather than netted silently.
- Portfolio event briefings use verified direct/verified look-through/unmapped/qualitative/
  assumption exposure categories, preserve opposing exposures, separate short interest and
  distinguish fund look-through. Private briefing detail remains in gitignored `.cache/`.

## Research workflow, stopping and AI

- Research is bounded and value-of-information driven: absence of evidence is not immateriality;
  attempted/acquisition outcomes and remaining gaps are recorded. Research depth changes evidence
  coverage, not forecast horizon or analytical gates.
- All external calls and AI calls are budgeted, recorded in a usage ledger and cacheable.
  Provider prompt caching and deterministic AI-result caching are used where safe; `--refresh` and
  `--no-ai-cache` are explicit cost/reproducibility trade-offs.
- AI roles are advisory, schema-validated and citation-grounded; they cannot clear red flags,
  override publication/allocation gates or trigger trades. Missing or malformed AI output degrades
  to explicit warnings/refusals, not silent baseline promotion.
- Recorded evidence, prompts and responses are reusable for offline evaluation. Live calls are
  reserved for questions offline evidence cannot answer, with scoped caches and explicit caps.
- Report reading has found real inconsistencies (guidance/KPI/scale anomalies, stale or
  contradictory statements, misleading wording, specialized refusals). Reports are not assumed to
  be internally consistent without spot-checked data provenance; known gaps are recorded in
  `known_limitations.md`.

## Independent validation and benchmarks

- `tests/validation/` contains independent numerical reconstructions and accuracy verification
  utilities that do not import the production calculations they verify. They compare primary
  documents/independent formulas against production outputs and write temporary results under
  `.cache/validation/`.
- `benchmarks/` contains frozen, independently labelled datasets and evaluation scripts:
  - `m7_3_6_research_benchmark.json` — 8-company/153-item primary-source research benchmark;
  - `m7_5_4b_1_event_quality_benchmark.json` + builder — frozen 36-case event-quality benchmark;
  - `m7_5_6_adversarial_benchmark.py` + label hashes and adjudication — frozen adversarial-review
    training/holdout evaluation (fixtures under `tests/fixtures/`).
- Benchmarks evaluate deterministic extraction/rules against frozen labels. They do not establish
  predictive investment performance or live-AI quality beyond the recorded evaluation scope.
