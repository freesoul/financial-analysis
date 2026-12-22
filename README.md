# Invest research engine

Offline-first Python research engine following `docs/02_development_plan/Global_Investment_Research_Plan.md` and `Investment_System_Master_Prompt.md`.

Milestone 0 (first offline slice) is implemented. It uses synthetic fixtures only, makes no network or AI calls, and costs €0.

## Requirements

- Python 3.11+
- No runtime dependencies; tests use the standard library `unittest`

## Commands

Run the offline case (default cutoff: before the dated revision):

```bash
PYTHONPATH=src python3 -m invest offline-case --format text
```

Write JSON and replay it from the frozen manifest:

```bash
PYTHONPATH=src python3 -m invest offline-case --format json --output runs/m0.json
PYTHONPATH=src python3 -m invest replay runs/m0.json --format text
```

Apply the dated revision by moving the point-in-time cutoff forward:

```bash
PYTHONPATH=src python3 -m invest offline-case --as-of 2026-07-01T12:00:00Z --format text
```

Change one company's recovery assumption and compare the shared tariff effect:

```bash
PYTHONPATH=src python3 -m invest offline-case --recovery-aurora 0.8 --format json
PYTHONPATH=src python3 -m invest offline-case --recovery-borealis 0.9 --format json
```

Repeat an unchanged run with the same cache directory; the cost summary reports zero external calls:

```bash
PYTHONPATH=src python3 -m invest offline-case --cache-dir .cache/invest --format json
PYTHONPATH=src python3 -m invest offline-case --cache-dir .cache/invest --format json
```

Run the tests:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Optional editable install:

```bash
python3 -m pip install -e . --no-build-isolation
invest offline-case --format text
```

## Milestone 0 status

Verified by 29 automated tests:

- FCFF valuation reproduces the hand-checked case: terminal value 1,648, enterprise value 1,552.293578, €6.761468 per share.
- A 5-percentage-point duty on 1,000 customs value with 60% recovery and 25% tax relief costs 15 after tax per year: €0.068807 per share for one year and €0.189847 for three years, with the terminal value unchanged.
- Two listings of one issuer (EUR ordinary shares and USD ADR with a 2:1 ratio) reconcile to one issuer; holdings aggregate by ordinary-share equivalents.
- Dated duty evidence has versions v1 (5%) and v2 (7%); an earlier cutoff cannot see v2; both companies consume the same selected version from one shared lookup.
- Changing Aurora's recovery assumption changes Aurora only; Borealis's valuation is unchanged.
- An unchanged rerun makes zero external calls and keeps the same calculation fingerprint.
- Replay reproduces the report offline from frozen manifest evidence with zero external calls.
- The engine rejects same-period calculation cycles, inconsistent units, WACC less than or equal to terminal growth, and invalid exposure ranges.

Not verified in this milestone (planned for later gates): live filings, macro/sector/news sources, AI extraction, real issuers, peer discovery, portfolio imports and allocation. All companies and numbers in milestone 0 are synthetic fixtures.

Next acceptance gate: milestone 1 — symbol-by-field pilot scorecard, point-in-time selection and one permitted real filing in the same report.

## Key decisions

- Standard-library-only runtime and tests keep the first slice reproducible and free.
- Each fact is stored append-only with publication/retrieval times and selected strictly by `as_of`.
- The shared duty rate is a canonical factor separate from company-specific recovery, customs, tax and volume assumptions.
- Temporary tariff costs are discounted overlays; they never reduce terminal value.
- The manifest fingerprint covers inputs, evidence versions, identity, formulas and model versions; costs and cache statistics are reported separately.
- Replay uses frozen manifest evidence instead of refetching, and verifies the fingerprint before returning a report.
