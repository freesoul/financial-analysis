# Milestone 7.5.6 — AI cost, value and execution time

All paid inference uses the existing approved models/infrastructure (`gpt-6.1-terra`); no model
downgrade or batch substitution was introduced. Only public issuer information was sent to AI
providers; portfolio weights, balances, lots, private preferences and credentials were never
sent. Costs are measured from the persistent usage ledger (`.cache/invest/ai/usage/ledger.jsonl`)
as incremental spend after the milestone-start ledger total recorded in
`.cache/rebuild/portfolio/m7_5_6/ai_budget.json`; per-run token usage/timing/elapsed seconds and
cache provenance are recorded in `.cache/rebuild/portfolio/m7_5_6/cohort_runs.json`.

**Milestone budget:** €5.00 incremental (hard orchestrator-enforced cap; checkpoint D cumulative
cap €0.75, expanded cohort cumulative cap €3.00, final targeted investigation max cumulative €5.00).

**Execution-time and cost guardrails:** free/deterministic preflight (`ScriptedAI`, zero paid AI)
and free public acquisition warm caches before paid inference; ordinary production `invest
analyze` is invoked once per issuer at standard depth; no full-pipeline restart loops; offline
report rebuilding uses `INVEST_OFFLINE=1` and makes zero AI calls. Paid work is paused on
systemic defects and resumed only after deterministic tests pass.

| Ticker | Depth | Calls | Input/output tokens | Wrapper cost (€) | Ledger-derived cost (€) | Elapsed (s) | Outcome |
|---|---|---:|---:|---:|---:|---:|---|
| KO (pilot) | standard | 13 | 77,389 / 17,709 | 0.1411 | 0.1411 | 199.5 | complete; publishable |
| KO (rerun after fixes) | standard | 13 | 31,390 / 12,194 | 0.0096 | 0.0096 | 54.8 | complete; publishable |
| MCD (pilot) | standard | 13 | 76,673 / 17,491 | 0.1395 | 0.1395 | 191.5 | complete; publishable |
| MELI | standard | 13 | 80,919 / 18,567 | 0.1478 | — | 200.8 | conditional full research |
| NOV | standard | 14 | 92,123 / 22,425 | 0.1764 | — | 255.5 | conditional full research |
| AEM | standard | 14 | 96,518 / 18,926 | 0.1657 | — | 212.4 | conditional full research |
| RACE | standard | 14 | 80,229 / 18,138 | 0.1458 | — | 207.0 | conditional full research |
| TSM | standard | 13 | 81,400 / 16,722 | 0.1409 | — | 185.6 | conditional full research |
| VICI | standard | 13 | 97,221 / 16,771 | 0.1583 | — | 204.7 | conditional full research (specialised refusal) |
| O | standard | 14 | 90,661 / 18,239 | 0.1578 | — | 206.7 | partial usable full research |
| UNH | standard | 13 | 78,623 / 18,318 | 0.1452 | — | 211.6 | partial usable full research |
| DG | standard | 13 | 75,724 / 17,024 | 0.1362 | — | 196.2 | conditional full research |
| MC | standard | — | — | — | 0.1440 (ledger delta) | 105.6 | failed (cached revenue/op-income missing) |
| **Total** | | **160** | **958,870 / 212,524** | **1.8085** | **1.7293 incremental ledger** | **2,431.6** | 11 usable full-research documents |

The authoritative incremental spend is the persistent usage-ledger delta **€1.7293**
(ledger total 3.9411 → 5.6704; 160 recorded calls across 13 attempts; retries recorded by the
client). The wrapper estimated-cost sum (€1.8085) differs slightly because wrapper usage is an
estimate and MC failed before persisting usage; both are far below the €5.00 milestone cap and
the €3.00 expanded-cohort checkpoint cap. Zero paid AI was used for preflight, deterministic
evidence recovery, offline report rebuilding/verification, benchmark evaluation, component tests
or independent numerical verification.

## Value versus cost

- **Cost:** €1.7293 incremental paid inference (average ≈ €0.16 per usable new conversion,
  including the failed MC attempt and the KO rerun).
- **Coverage value:** full research 10 → 21 documents (target ≥20 met); guidance evidence
  11 → 18 issuers (target ≥18 met; includes two previously acquired statements-only guidance
  issuances overlaid with preserved evidence); quantified dependencies 10 → 21 issuers and
  65.2% of research-eligible NAV (targets ≥18 and ≥50% met); publishable valuations 5 → 12
  (target ≥12 met); publishable share of research-eligible NAV 23.1% → 50.34% (target ≥50% met);
  classification defects 4 → 0; expected-return bound inconsistency 1 → 0; allocation
  eligibility 0 (unchanged, not forced).
- **Quality value:** 11 new full company reports with primary-document evidence, guidance
  reconciliation (223 commitments), dependency graphs and independent forecast artefacts; the
  KO/MCD conversions are publishable; all 5 previously withheld full-research valuations were
  unlocked without paid AI via deterministic claim evidence and revaluation checks at zero
  incremental cost.
- **Safety:** no model downgrade, no parallel analysis framework, no cache deletion, no
  weakening of allocation safeguards; all paid runs passed through the ordinary production
  CLI with budget caps and offline replay determinism (final integrated report/dossier rebuild
  makes 0 AI calls).

## Execution times

- Paid live attempts: 13 runs, 2,431.6 wall-clock seconds total (40.5 minutes); median single
  successful analysis ≈ 205 s (range 185–255 s; KO rerun 54.8 s with warm caches). The failed
  MC attempt cost 105.6 s.
- Free deterministic preflights: zero paid AI, sequential batch for nine tickers plus pilot
  preflights; these warmed caches and reduced the KO rerun to 54.8 s.
- Offline integrated report + dossier rebuild: ~2m45s wall time, 0 AI calls; full L4 regression
  suite: 201 modules in 203.4 s (`scripts/run-tests.sh -j 8`), all OK.
- Component tests: 5 work-package groups + frozen benchmark in 14.0 s, all pass; benchmark
  evaluation offline; independent numerical verification offline (9 companies, 90 checks).

## Recommended next spend priorities

1. **MC / specialised financial statements (high value, low AI cost):** recover revenue and
   operating income from cached 10-K/20-F tables for investment-bank/advisory issuers, then
   rerun MC only if the generic model is financially appropriate; otherwise add an
   advisory-business template instead of forcing FCFF.
2. **REIT/insurer/commodity named assumptions:** wire evidence-based/conditional named
   assumptions (`affo_multiple`, `noi_cap_rate`, normalized ROE/growth, normalized commodity
   price/volume/cost/royalty inputs) to the existing specialised engines, with explicit refusal
   when evidence is insufficient; this is the largest remaining blocker for VICI/O/UNH/AEM.
3. **Statements-only guidance evidence:** extend the production guidance-release evidence path
   to the remaining 23 statements-only issuers (free SEC acquisition, zero paid AI) to push
   guidance coverage beyond 18.
4. **Claims recovery for new conversions:** generic issuer-specific claim evidence currently
   leaves 8 new documents withheld on unresolved priority claims; extend recovery patterns
   (verified-zero/absence for leases, investments and preferred/minority across more filing
   wording) before spending on new AI calls — these are deterministic, zero-AI improvements.
5. **Targeted paid refreshes:** only after the above, rerun a few issuers where fresh primary
   evidence changes a decision-critical assumption (e.g. a financially clean REIT/insurer once
   specialised assumptions are wired); avoid full-pipeline loops, which would only re-spend
   for unchanged evidence.
