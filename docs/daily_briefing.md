# Daily investment briefing (Milestone 7.6)

`invest briefing` is a stateful, incremental monitoring layer over the existing research
engine. It coordinates existing services — broker snapshot consolidation and accounting,
portfolio risk, macro/sector conditions, the event registry, company research cache,
red-flag rules, thesis monitoring, valuation and expected-return gates, the decision engine
and the bounded research planner — and presents a concise, prioritized, evidence-grounded
daily assessment.

It is not a second financial-analysis engine. Every number, valuation, gate and thesis
state is taken from an existing production service and retains its provenance,
publication/eligibility state and evidence basis. Missing evidence is shown as
`unavailable` or `insufficient_evidence`, never as zero or neutral.

## Commands

```bash
invest briefing                         # economical default: saved snapshot + cached evidence, no paid AI
invest briefing --offline               # hard offline: no network, no AI, explicit freshness limits
invest briefing --refresh               # bounded refresh when not offline (failure preserves last snapshot)
invest briefing --since 7d              # comparison window: yesterday | 7d | session | week | ISO date
invest briefing --as-of 2026-12-27 --session morning
invest briefing --ticker ASML --watchlist
invest briefing --changes-only          # only new/revised material developments
invest briefing --plan-only             # preview research priorities/cost; no acquisition or baseline update
invest briefing --format markdown|json  # text (default, sanitized) | markdown | full JSON
invest briefing --no-open               # do not auto-open the interactive HTML briefing
invest briefing --budget 0.25           # optional AI cap (reserved; deterministic milestone spends EUR 0)
```

Defaults: investor timezone `Europe/Luxembourg` (or `INVEST_TIMEZONE`), `--research-depth quick`,
`--budget 0`, no broker login required (last valid stored snapshot is used and its age is
disclosed). Timezone-aware market sessions (weekend/holiday/pre-market/regular/after-hours/closed)
use `data/briefing/calendars.json` and `zoneinfo` with DST handling.

## Outputs and privacy

- Terminal/executive output is sanitized: no absolute portfolio amounts, quantities, account
  identifiers or tax lots; weights and percentages only.
- Detailed private reports are written under `.cache/reports/briefing/`:
  - `latest.json`, `latest.md`, `latest_executive.md`, `latest_executive.html`
  - `briefings/<YYYY-MM-DD>/<briefing_id>.json|.md|.executive.md|.executive.html`
  - `state/latest.json`, `state/history.json`, `state/state/<as-of>/<briefing_id>.json`
- `latest_executive.html` is a self-contained interactive briefing rendered from the structured
  report (not a Markdown conversion): sidebar navigation, search, development filters, decision
  tabs, sortable tables, collapsible evidence and print support. It is public-sanitized like the
  executive Markdown, works offline from `file://`, and the CLI prints its path and attempts to
  open it in the browser after the terminal output (unless `--no-open` or `INVEST_NO_BROWSER`).
- Private local outputs may contain amounts; committed examples and public logs never do.
- `invest briefing --format json` prints the full structured report locally; use the renderer's
  `public_report()` for any shared or committed excerpt.

## Incremental state and comparison

The state store persists dated briefing snapshots containing analytical/information cutoffs,
portfolio snapshot identity and market-data timestamps, source/research fingerprints, previous
valuations and assumptions, thesis/risk/macro/sector conditions, significant events, and
missing evidence. The first briefing establishes a baseline and does not claim existing
conditions or historical events as new. Subsequent briefings compare against the previous
authoritative briefing (or the requested `--since` window / explicit analytical date) and
distinguish newly observed/published/verified, revised, improved, deteriorated, resolved,
superseded, persistent, unchanged, unavailable and recovered items.

Only successful, non-dry-run, non-historical, non-partial runs advance the authoritative
baseline. Dry runs write nothing. Failed, preview, plan-only, historical and partial runs
(with outputs enabled) write uncommitted audit records without replacing the baseline. Writes are atomic (temp + fsync + replace) and
serialized with an exclusive file lock; malformed or interrupted state is recovered without
corrupting the previous baseline.

## Selective recomputation

The briefing computes a change fingerprint set (portfolio snapshot, prices/FX, company
research versions, macro/sector conditions) and records components reused, invalidated,
recomputed, reasons and estimated avoided work in `metrics` / `incremental`. It does not
regenerate every company research report when a price or unrelated news article changes:
company evidence is read from the targeted cache (only portfolio/watchlist tickers, never a
full cache scan) and unchanged 30 MB analyses are reused by file fingerprint. Price/FX changes
affect valuation-gap/expected-return/weight exposure views; company evidence changes affect the
affected issuer's thesis/valuation views; unrelated issuers remain reused.

## Materiality and daily usefulness

Priorities are explainable rule-based levels (`critical`, `high`, `medium`, `informational`):
permanent impairment affecting a concentrated holding outranks ordinary market fluctuation;
material unquantifiable regulatory/geopolitical developments can be high (missing
quantification is not low materiality); low-reliability rumors are capped at medium; already
reflected developments are downgraded with a reason. Syndicated reports, repeated
announcements and multiple consequences of one event are deduplicated/grouped. A quiet day
produces a short briefing with no manufactured developments or opportunities.

## Execution modes

| Mode | Behaviour |
|---|---|
| `--offline` | No network/AI; cached evidence only; explicit freshness limitations. |
| default (quick) | Saved snapshot + cached evidence; no paid AI; targeted extraction cache reuse. |
| `--refresh` + `--research-depth quick|standard|deep` | Bounded refresh attempt where authorized; failure degrades explicitly. |
| `--budget` | Records an AI budget cap (per-run max €1.00) and enforces authorization rules; this deterministic milestone makes no paid AI calls (recorded in metrics/limitations). |
| `--plan-only` | Previews research priorities/cost, no acquisition or baseline update. |

## Component testing

Isolated offline stages reuse the same production functions as the CLI (see
`docs/development.md`). Representative commands:

```bash
scripts/run-tests.sh uv run python -m unittest tests.briefing.test_calendar tests.briefing.test_state \
  tests.briefing.test_snapshot tests.briefing.test_changes tests.briefing.test_environment \
  tests.briefing.test_transmission tests.briefing.test_upcoming tests.briefing.test_company \
  tests.briefing.test_portfolio_intel tests.briefing.test_render tests.briefing.test_quality \
  tests.briefing.test_orchestrator
python3 tests/validation/m7_6_briefing_validation.py REPORT.json
```

Private acceptance experiments are stored under `.cache/reports/briefing/acceptance/` and are
never committed.

## Measured offline acceptance (private, recorded)

On the real saved portfolio evidence (2026-12-27): baseline `invest briefing --offline`
completed in ~3.5 s CLI wall (~1.9 s internal); an immediate repeat took ~2.7 s CLI wall
(~1.0 s internal) with 0 new developments, 44 cached research reports reused, 0 provider
requests and EUR 0.00 AI; a third identical run reproduced the same content
fingerprint/briefing id. A bounded `--refresh` run reached live production conditions
(provider requests 1, EUR 0.00 AI, 25 s) while a failed broker sync preserved and disclosed the
stale stored snapshot. Isolated controlled evidence verified all material change classes and
shared-shock opposite-direction transmission; detailed records live under
`.cache/reports/briefing/acceptance/` (not committed).

## Point-in-time, scope and publication safeguards

- Historical cutoffs never substitute later evidence: broker/portfolio snapshots, cached
  conditions reports and individual observations postdating `as_of` are refused or marked
  unavailable rather than used as historical facts.
- Authoritative state is scoped by brokers/portfolio id/base currency/source; a scope change
  establishes a new baseline instead of comparing incompatible portfolios.
- Report outputs are rendered, quality-checked and staged before the authoritative baseline is
  committed; a rendering/staging/quality failure preserves the previous baseline.
- Public outputs redact account/position identifiers and sensitive balance-like amounts from
  both structured fields and free text; raw provider errors are kept only in a private
  diagnostic field stripped from public views.

## Known limitations

- Macro/sector indicator bands are observable bands, not calibrated recession/crash probabilities.
- Upcoming events are included only when recorded in available evidence; confirmed/estimated/
  uncertain dates are distinguished and dates are never fabricated.
- A broker reconciliation discrepancy restricts affected downstream conclusions visibly while
  still recording an authoritative briefing baseline.
- Calendars cover 2025–2028; early-close sessions and later years are explicitly listed as
  unmodelled limitations.
- Live provider refresh depends on available credentials/entitlements; Equibles is optional and
  is never required by this milestone.
