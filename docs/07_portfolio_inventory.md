# Milestone 7.0 — Portfolio Inventory and Accounting

**Scope:** generic read-only portfolio ingestion and accounting infrastructure. No trading, broker writes, optimization, allocation recommendations or Milestone 7.1 optimization.

## Entry points

```bash
PYTHONPATH=src python3 -m invest portfolio import --broker ibkr --file fixtures/synthetic/portfolio/ibkr_statement.csv --portfolio /tmp/portfolio.json --fx-rates fixtures/synthetic/portfolio/fx_rates.json
PYTHONPATH=src python3 -m invest portfolio overview --portfolio /tmp/portfolio.json --format text
PYTHONPATH=src python3 -m invest portfolio validate --portfolio /tmp/portfolio.json --format json
```

Views: `validate`, `overview`, `accounts`, `asset-classes`, `currencies`, `exposures`, `issuers`, `data-quality` (text/JSON; optional `--analysis-results` enrichment only).

## Architecture (`src/invest/portfolio/`)

- `importers.py`: IBKR Activity Statement CSV, eToro CSV, generic CSV/JSON and manual asset JSON; raw rows, source SHA-256, parser version and import batch preserved; duplicate imports idempotent and duplicate lots rejected/warned.
- `accounting.py`: canonical identities and accounting, FX translation, corporate actions, snapshots/as-of reconstruction, exposures, reconciliation and validation.
- `reporting.py`: inventory views.

## Identities, accounting and safeguards

- **Identities:** issuer, instrument (ISIN preferred; equity/fund/bond/money-market/precious-metal/crypto), listing (exchange/ticker/currency/ADS ratio), account, lot (quantity, cost basis/currency, acquisition date, price/value, locked/restricted flags, raw provenance).
- **Provenance:** append-only imports; statement positions authoritative for inventory, transactions retained for audit; duplicate canonical lot IDs rejected/warned.
- **FX:** `fx_rates` + dated `fx_rate_history`; missing rates are explicit errors and unconvertible values excluded from base totals rather than assumed 1:1.
- **NAV definitions:** total net assets = all non-cash positions + total cash; available cash = settled − reserved − locked; liquid value = liquid positions + available cash; look-through rows are exposure-only (`counted_in_nav=false`) and never added to NAV; external wallets/vaults counted once.
- **Corporate actions:** splits/reverse splits adjust quantity/price with cost basis preserved; ticker-change/merger remaps listing; spin-offs/other terms flagged for manual review. Actions already reflected in an imported statement are not re-applied.
- **Pricing/reconciliation:** statement price/value first, optional analysis price fallback, cost-basis fallback with warning, or exclusion with error. Broker totals reconcile to computed account NAV with explicit tolerance.
- **Data quality:** errors/warnings/info for missing FX/prices/identity/ISIN, duplicate lots/transactions, corporate-action review, broker discrepancies, pending-order cash, missing analysis links.

## Synthetic verification

Under `fixtures/synthetic/portfolio/`, combined IBKR/eToro/generic/manual import yields EUR-base net assets ≈ **€47,440.63**, invested **€34,368.65**, liquid **€26,740.63**, available cash **€10,071.98**, total cash **€13,071.98**, locked/restricted **€17,700**, look-through **€2,000** excluded from NAV, broker reconciliation pass and zero errors/warnings. Tests cover idempotency, duplicate lot detection, splits/ticker changes, missing FX, broker discrepancies, analysis enrichment and all CLI views.

## Snapshot accounting repair

- Import metadata records `statement_date`, `statement_date_source` and `import_mode` (`snapshot` vs `transactions`).
- Per-account append-only `snapshots` preserve immutable lots/cash/pending/broker totals/raw rows/hash/provenance. A newer full snapshot replaces active state, so sold/closed positions and cancelled orders disappear; an older-after-newer import is preserved in history without overriding active state.
- `compute_portfolio(as_of=...)` reconstructs each account from the latest snapshot with `statement_date <= as_of`.
- Transaction-only imports append/deduplicate transaction history without wiping active positions/cash/pending orders.
- Statement-reflected corporate actions are marked `reflected_in_statement`; actions apply only when `effective_date <= as_of`.

## Historical FX, price and cross-listing integrity

- Historical reconstruction selects FX rates available on/before the cutoff and rejects future rates (`missing_fx_rate` if none).
- `market_price_history` supplies point-in-time prices; future analysis prices are blocked for historical cutoffs.
- Issuer research may be reused across listings for context, but price fallback requires exact listing identity and matching currency (or explicit listing price); cross-currency/share-class/ADR transfer without verified conversion is blocked.

## Limitations and readiness

Only synthetic statements were available; real anonymized IBKR/eToro formats (PDF/XLSX/Flex XML) still need validation. Fund look-through is user/statement supplied; no automatic fund decomposition, tax-lot FIFO/LIFO accounting, live price feed, performance time series, benchmark comparison or currency hedging. No trading or optimization.

The accounting framework is ready as a **read-only foundation for Milestone 7.1** with synthetic verification and explicit limitations; real-statement validation and stale-price/corporate-action operational controls are required before real-money use.
