"""Read-only consolidation of broker-scoped portfolio files into one point-in-time view.

Broker sync writes one document per broker (``<broker>-<portfolio-id>.json``).
This module merges those documents in memory for a combined overview or risk
run without changing the on-disk layout. Overlapping account identifiers are
rejected rather than silently merged.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from ..portfolio.accounting import new_portfolio

_LIST_COLLECTIONS = ("lots", "transactions", "cash_positions", "pending_orders", "corporate_actions", "broker_totals", "lookthrough_holdings", "snapshots", "imports", "historical_balances")
_DICT_COLLECTIONS = ("accounts", "issuers", "instruments", "listings", "fx_rates")


class ConsolidationError(RuntimeError):
    """Broker documents cannot be safely combined."""


def load_broker_portfolios(paths: list[Path]) -> list[tuple[str, dict]]:
    """Load existing broker documents, skipping missing files."""
    loaded = []
    for path in paths:
        path = Path(path)
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ConsolidationError(f"cannot read portfolio document: {path.name}") from None
        if not isinstance(data, dict):
            raise ConsolidationError(f"invalid portfolio document: {path.name}")
        loaded.append((path.name, data))
    return loaded


def _require_lists(rows, label: str) -> list:
    if not isinstance(rows, list):
        raise ConsolidationError(f"{label} is not a list")
    return rows


def consolidate_portfolios(documents: list[tuple[str, dict]], *, base_currency: str = "EUR", portfolio_id: str = "consolidated") -> dict:
    """Merge several broker portfolio documents into one in-memory portfolio.

    Account identifiers must be globally distinct; a clash means two documents
    claim the same account, which would double count holdings and is rejected.
    FX rates from later documents override earlier ones for the same currency.
    """
    if not documents:
        raise ConsolidationError("no broker portfolios are available to consolidate")
    merged = new_portfolio(base_currency=base_currency, portfolio_id=portfolio_id)
    merged["schema_version"] = documents[0][1].get("schema_version", merged.get("schema_version"))
    seen_accounts: dict[str, str] = {}
    for name, doc in documents:
        accounts = doc.get("accounts") or {}
        if not isinstance(accounts, dict):
            raise ConsolidationError(f"{name}: accounts is not an object")
        for account_id in accounts:
            if account_id in seen_accounts:
                raise ConsolidationError(f"account {account_id} appears in both {seen_accounts[account_id]} and {name}")
            seen_accounts[account_id] = name
            merged["accounts"][account_id] = copy.deepcopy(accounts[account_id])
        for key in _DICT_COLLECTIONS:
            if key == "accounts":
                continue
            values = doc.get(key) or {}
            if not isinstance(values, dict):
                raise ConsolidationError(f"{name}: {key} is not an object")
            merged.setdefault(key, {}).update(copy.deepcopy(values))
        for key in _LIST_COLLECTIONS:
            values = doc.get(key) or []
            _require_lists(values, f"{name}: {key}")
            merged.setdefault(key, []).extend(copy.deepcopy(values))
        for issue in doc.get("import_issues") or []:
            merged.setdefault("import_issues", []).append(copy.deepcopy(issue))
        for history_key in ("fx_rate_history", "market_price_history"):
            values = doc.get(history_key) or []
            _require_lists(values, f"{name}: {history_key}")
            merged.setdefault(history_key, []).extend(copy.deepcopy(values))
    merged["fx_rate_history"] = _dedupe_fx_history(merged.get("fx_rate_history") or [])
    return merged


def _dedupe_fx_history(rows: list[dict]) -> list[dict]:
    seen = {}
    for row in rows:
        key = (row.get("currency"), row.get("as_of"), row.get("rate"))
        seen.setdefault(key, row)
    return sorted(seen.values(), key=lambda row: (row.get("currency") or "", row.get("as_of") or ""))


def consolidate_paths(paths: list[Path], *, base_currency: str = "EUR") -> dict:
    """Convenience wrapper: load and merge broker documents by path."""
    return consolidate_portfolios(load_broker_portfolios(paths), base_currency=base_currency)
