# Milestone 7.3.5 — AI execution inventory (Work Package A1/A2)

Read-only audit of the AI execution surface at branch point `feat/ai-efficiency` (from `main` @ `2af0228`).
All calls funnel through `OpenAIClient.chat_json` (`src/invest/company/ai.py:353-402`):
`POST https://api.openai.com/v1/chat/completions`, `response_format={"type":"json_object"}`, `max_completion_tokens`.
No call uses a structural JSON schema; schemas are hand-described in-prompt and validated in Python. Two sites
have an AI **repair** call (`forecast_ai`, company roles). Snapshot replay bypasses the live call for most roles.

## A1. Call inventory

| # | Call site (file:line) | Role(s) | Context / evidence | max_out | Repair | Upstream AI | Material? |
|---|---|---|---|---|---|---|---|
| 1 | `analysis/classification.py:1754` | `classification_analyst` | market metadata + `CANONICAL_CONCEPTS` + templates + evidence `text[:1500]` until 12k chars (first-N) | 1400 | no (deterministic baseline floor) | none | **yes** (archetype routes valuation) |
| 2 | `valuation/forecast_ai.py:263` | `forecast_planner:<id>` | compact actuals (12 keys) + `history[-4:]` + deps summary + evidence `[:12]` `text[:550]`; compact JSON `[:11000]` | 5200 | yes (#3) | #1, deps | **yes** (base forecast) |
| 3 | `valuation/forecast_ai.py:311` | `forecast_planner_repair:<id>` | validation errors + prev payload `[:3500]` (no evidence re-sent) | 4500 | — | #2 | conditional |
| 4 | `analysis/economic_validation.py:392` | `adversarial_reviewer` | sanitized profile + assumptions + peers `[:8]` + deps `[:8]` + conditions + evidence last-22 `text[:800]` | 3000 | no | #2, #7 | advisory (reported) |
| 5 | `dependencies/discovery.py:164` | `dependency_researcher:<node>` | full company dict + **all** evidence (uncapped) + catalog; **one call per node** (≤12) | 4000 | no | none | case-only (superseded by #7) |
| 6 | `dependencies/agent.py:276` | `research_planner:<id>` | company + evidence (12/900) + gaps + routes + allowlists; JSON `[:17000]`; 1–3 rounds | 3500 | no | none | indirect (drives evidence) |
| 7 | `dependencies/agent.py:496` | `estimation_planner:<id>` | company + factors + nodes + series meta + plan summary; JSON `[:36000]` (largest); up to 3 passes | 5000 | no (caller retries) | #6 | **yes** (dependency schedule) |
| 8a | `company/analysis.py:2203` | 7 roles (`business_model`, `segments_and_moat`, `financials_management_guidance`, `red_flags`, `peer_discovery`, `news_and_conditions`, `synthesis`) | **identical** context JSON `[:14000]` for all 7 (only `Role:` differs) | 1800×7 | yes (8b, citation only) | none between roles | mixed |
| 8b | `company/analysis.py:2210` | `<role>_repair` | same user + error | 1800×≤7 | — | #8a | conditional |
| 9 | `redflags/ai_investigation.py:100` | 7 investigation roles | `<EVIDENCE>` blocks, `evidence[:25]`, cap 4000 chars each | 1500 | no | deterministic anomalies | advisory; **no prod caller in src** (suite/controlled) |
| 10 | `portfolio/ai_review.py:86` | `adversarial_review` | 10 public fields per decision, `[:8]` | 500×≤8 | no | valuation outputs | advisory |
| 11 | `portfolio/economic_intelligence.py:116` | `portfolio_economic_intelligence` | allowlisted CMA facts + weights | 700 | no | deterministic CMA | advisory leaf |
| 12 | `portfolio/classification.py:602` | `portfolio_classification` | name/ticker/venue/currency only | 220 | no | none | material for Unknown instruments |

Approximate worst-case company `analyze` AI calls (cold): classification 1 + planner 1–3 + estimator 1–3 +
company roles 7 (+≤7 repair) + forecast 1 (+1 repair) + adversarial 1 ≈ **12–24 calls/company**, dominated by
the 7 company roles and the planner/estimator loop.

## A1. Dependency graph (edges upstream → downstream)

- research_planner(6) → executor → evidence/series → estimation_planner(7), forecast(2), classification(1), company roles(8)
- estimation_planner(7) → deps summary → forecast(2); → dep_brief → adversarial(4); → schedules → valuation
- estimation_planner(7) → additional_research_needed → extra planner round → re-estimate (6↔7 loop)
- classification(1) → archetype/profile → forecast(2), fallback assumptions, red-flag scoping, conditions
- company roles(8a) `business_model` → deterministic classify_business (advisory) → research report classification
- forecast(2) → base assumptions → validate → adversarial(4); forecast(2)+schedules+archetype → valuation → portfolio adversarial(10)

## A1. Unused / duplicated / superseded

- **#5 discovery** is case-only; the production analyze path uses #6+#7. Consolidate on #6/#7.
- **#8a 7 roles** share identical context/schema (only `Role:` differs); `synthesis` re-reads raw evidence and
  never sees other roles' outputs (cannot synthesize them). Prime consolidation target.
- **#9 investigation** has **no production caller** under `src/`; `adversarial_thesis_review` reads a missing
  `summary` key (dead edge). Service-only.
- **Three classifications** (#1, deterministic baseline, #8a `business_model`, #12) of the same business.
- **Three adversarial reviews** (#4 forecast, #9 dead, #10 portfolio).
- **peer_discovery role** re-derives deterministic peer selection; unused in production research path.
- **stability.py** re-calls forecast N times on identical evidence for variance.

## A2. Historical expenditure reconstruction

Method: reconcile recorded `usage_summary()` totals embedded in artifacts (`docs/audit/*.json`,
`PROGRESS.md`, acceptance records) plus the HTTP `metrics.json` request counts, keyed by original call where
possible. Distinguish billed vs estimated, cached-provider vs local-cache reuse, retries, diagnostic calls,
timed-out (unknown usage) and offline replay. **These are estimates, not invoices**; historical replay of the
same call is not counted twice. See acceptance record §A2 for the reconciled table. Known overlap: `m7_2g*`
acceptance docs each restate cumulative spend; the 7.3.5 baseline uses the latest single cumulative figure and
adds only post-dated runs.

## A3. Baseline plan (measured in acceptance record)

Recompute baselines from the current implementation for: quick/standard/deep cold, repeated (warm), price-only
refresh, macro-only refresh, new-quarter results, guidance revision, same-sector multi-company, shared-dependency
multi-company, 10-company portfolio, portfolio research planning. Historical references (NFLX deep
15/81,889/19,212; ADBE quick 13/67,505/14,885) are references only. Per-stage cost attribution comes from the
per-role `call_records` once cost accounting is added (Commit 1).
