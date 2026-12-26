# Broker integration implementation audit (Milestone 7.1.2)

This is a sanitized, aggregate-only audit. It contains no account identifiers,
credentials, raw broker responses, positions or balances. Actual financial data
and private reports live outside version control (`.cache/`, private broker dirs).

## Sources (read-only)

| Broker | Primary source | Reads |
| --- | --- | --- |
| Interactive Brokers | Local Client Portal Gateway (manual browser login, daily) | accounts, meta, summary, ledger, positions, pending orders |
| eToro | Public REST API (`x-api-key`/`x-user-key`/`x-request-id`) | portfolio, per-position PnL, balances/equity, closed trades, balance history, instrument metadata |
| Manual | Local `manual` document | physical metals, external cash, crypto wallets, other |

IBKR Flex is implemented but parked; it is not used by the default flow.

## Implemented capabilities

- Per-broker read-only sync with private evidence storage and shared rate budgets.
- Current NAV from broker-reported equity, reconciled against computed values
  within tolerance; residuals explained (rounding/FX/bid-ask), never masked.
- Instrument identity resolution to 100% of positions (symbol/name/ISIN/exchange)
  with a persistent private cache; unresolved identities are preserved explicitly.
- Per-broker portfolio documents consolidated into a point-in-time view; dated
  snapshot accumulation with intraday observations and end-of-day selection.
- Idempotent, revision-aware historical balance persistence.
- Manual external assets that survive broker refresh.
- Offline audit commands: `brokers reconcile | history | diagnostics | identity`
  and `portfolio readiness`.

## Distinctions preserved

- Instrument **identification** (id/symbol/ISIN) vs **economic classification**
  (asset class/CFD) vs **issuer resolution** vs **fundamental research coverage**
  are tracked separately. Identification is complete; classification and research
  coverage are not.
- Broker-reported NAV vs independent market revaluation are reported distinctly.
- Historical data gaps do not block current inventory/NAV accounting.

## Readiness (aggregate)

Inventory/NAV accounting is ready. Historical performance, market-risk,
covariance allocation, fundamental-scenario and valuation-optimization readiness
are currently ineligible because no historical market-data series and no company
analysis are linked. These gaps are reported with explicit structured codes and
quantified NAV coverage rather than silently assumed safe.

## Privacy

No credentials, real account identifiers, raw broker responses, positions,
balances or private reports are committed. Broker data resides only in gitignored
local directories; TLS material is gitignored.
