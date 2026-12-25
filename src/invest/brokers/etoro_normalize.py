"""Conservative normalization of private eToro portfolio responses.

The eToro portfolio endpoint returns open positions but no per-position
current market value, and ``credit`` is only the available trading balance.
Every value that cannot be established from the response is left ``None`` and
reported as a limitation instead of being estimated.
"""

from __future__ import annotations

import hashlib
import math
import re
from datetime import UTC, datetime

from .base import batch
from .errors import BrokerReportIncompleteError
from .etoro_parser import EToroPayloadError, parse_portfolio

_OWNERSHIP_CLASS = {
    "cfd": "cfd",
    "real_asset": "real_asset",
    "swap": "swap",
    "crypto_margin_trade": "crypto_margin_trade",
    "future_contract": "future_contract",
    "unknown": "unknown",
}


def _invalid():
    raise BrokerReportIncompleteError("eToro portfolio response is incomplete or invalid")


def _optional_number(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        _invalid()
    return float(value)


def _number(value):
    result = _optional_number(value)
    if result is None:
        _invalid()
    return result


def _timestamp(value, label):
    if not isinstance(value, str):
        _invalid()
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        _invalid()
    if parsed.utcoffset() is None:
        _invalid()
    del label
    return parsed


def _account_hash(account_id: str) -> str:
    return hashlib.sha256(account_id.encode()).hexdigest()[:16]


def _cash_position(account_id: str, credit, bonus_credit, currency: str = "USD"):
    credit_value = _optional_number(credit)
    bonus_value = _optional_number(bonus_credit)
    if credit_value is None and bonus_value is None:
        return []
    settled = (credit_value or 0.0) + (bonus_value or 0.0)
    return [
        {
            "account_id": account_id,
            "cash_id": f"etoro_{_account_hash(account_id)}_{currency.lower()}",
            # Milestone 7.5 WP2: emit the currency explicitly (previously omitted, so downstream
            # accounting silently treated the ~1.5% NAV cash row as base currency EUR).
            "currency": str(currency or "").upper() or None,
            "settled_amount": settled,
            "unsettled_amount": 0.0,
            "unclassified_amount": 0.0,
            "reserved_amount": 0.0,
            "locked_amount": 0.0,
            "metadata": {"source": "etoro_portfolio_credit", "credit_and_bonus_only": True, "settlement_breakdown_complete": False},
        }
    ]


def _broker_totals(account_id: str, day: str, currency: str, parsed, lots: list[dict], broker_equity):
    """Reconcile against the broker-reported equity when available, else cash + position exposure."""
    cash = (parsed.available_trading_credit or 0.0) + (parsed.bonus_credit or 0.0)
    position_value = sum(lot["market_value"] for lot in lots if isinstance(lot.get("market_value"), (int, float)))
    values_known = all(isinstance(lot.get("market_value"), (int, float)) for lot in lots)
    equity = _optional_number(broker_equity)
    if equity is not None:
        net = equity
        source = "etoro_balances_total"
    elif values_known:
        net = cash + position_value
        source = "computed_cash_plus_exposure"
    else:
        return []
    return [
        {
            "account_id": account_id,
            "as_of": day,
            "currency": currency,
            "total_net_assets": net,
            "cash": cash,
            "positions_market_value": position_value if values_known else None,
            "source": source,
        }
    ]


def _position_row(account_id: str, record: dict, index: int, *, pnl_by_position: dict | None = None, account_currency: str = "USD", instrument_metadata: dict | None = None):
    """Map one parsed position to registry rows, enriching value and identity when available."""
    instrument_id = record.get("instrument_id")
    ownership = _OWNERSHIP_CLASS.get(str(record.get("ownership") or "unknown"), "unknown")
    broker_instrument = f"etoro_{int(instrument_id)}_{ownership}" if ownership != "unknown" else None
    if broker_instrument is None:
        _invalid()
    position_id = record.get("position_id")
    units = _number(record.get("units"))
    leverage = _number(record.get("leverage"))
    allocated = _optional_number(record.get("allocated_amount_usd"))
    initial = _optional_number(record.get("initial_amount_usd"))
    open_rate = _optional_number(record.get("open_rate"))
    pnl = record.get("unrealized_pnl")
    pnl_value = None
    market_value = None
    market_price = None
    position_pnl = (pnl_by_position or {}).get(record.get("position_id"))
    if isinstance(position_pnl, dict):
        market_value = _optional_number(position_pnl.get("exposureInAccountCurrency"))
        pnl_value = _optional_number(position_pnl.get("pnL"))
        close_rate = _optional_number(position_pnl.get("closeRate"))
        conv = _optional_number(position_pnl.get("closeConversionRate"))
        if close_rate is not None:
            market_price = close_rate * conv if conv is not None else close_rate
    if pnl_value is None and isinstance(pnl, dict):
        pnl_value = _optional_number(pnl.get("pnL"))
    elif pnl_value is None and pnl is not None:
        _optional_number(pnl)
    opened_at = record.get("opened_at")
    acquisition_date = None
    if isinstance(opened_at, str) and opened_at:
        try:
            acquisition_date = datetime.fromisoformat(opened_at).date().isoformat()
        except ValueError:
            acquisition_date = None
    meta = (instrument_metadata or {}).get(instrument_id) or {}
    name = meta.get("name")
    symbol = meta.get("symbol")
    isin = meta.get("isin")
    exchange = meta.get("exchange_name")
    asset_class = "cfd" if ownership == "cfd" else "other"
    resolved = bool(name or symbol or isin)
    instrument = {
        "instrument_id": broker_instrument,
        "issuer_id": None,
        "name": name,
        "symbol": symbol,
        "isin": isin,
        "exchange": exchange,
        "asset_class": asset_class if ownership != "cfd" else "cfd",
        "instrument_type": ownership,
        "currency": account_currency,
        "identity_resolved": resolved,
    }
    cost_currency = account_currency
    lot_id = f"etoro_position_{_account_hash(account_id)}_{position_id}"
    lot = {
        "account_id": account_id,
        "lot_id": lot_id,
        "instrument_id": broker_instrument,
        "listing_id": None,
        "issuer_id": None,
        "quantity": units,
        "cost_basis": initial if initial is not None else allocated,
        "cost_currency": cost_currency,
        "market_price": market_price,
        "market_value": market_value,
        "market_value_currency": account_currency,
        "currency": account_currency,
        "acquisition_date": acquisition_date,
        "source_kind": "etoro_portfolio_position",
        "raw_row_index": index,
        "metadata": {
            "direction": record.get("direction"),
            "leverage": leverage,
            "ownership": ownership,
            "settlement_type": record.get("settlement_type"),
            "open_rate": open_rate,
            "unrealized_pnl_usd": pnl_value,
            "mirror_references": record.get("mirror_references") or [],
            "allocated_amount_usd": allocated,
            "market_value_unavailable": market_value is None,
            "market_value_source": "etoro_pnl_exposure" if market_value is not None else None,
            "instrument_type_id": meta.get("instrument_type_id"),
            "identity_resolved": resolved,
        },
    }
    return instrument, lot


def _account_currency(pnl_payload: dict | None, default: str = "USD") -> str:
    """eToro reports an account-currency id; only USD (1) is documented, so stay conservative."""
    del pnl_payload
    return default


def _pnl_index(pnl_payload: dict | None) -> dict:
    """Index PnL positions by position id; reject malformed entries."""
    if not isinstance(pnl_payload, dict):
        return {}
    portfolio = pnl_payload.get("clientPortfolio")
    if not isinstance(portfolio, dict):
        return {}
    index = {}
    for row in portfolio.get("positions") or []:
        if isinstance(row, dict) and isinstance(row.get("positionID"), int):
            index[row["positionID"]] = row.get("unrealizedPnL")
    return index


def _closed_transactions(account_id, trade_history):
    rows = []
    for index, trade in enumerate(trade_history or []):
        if not isinstance(trade, dict):
            continue
        position_id = trade.get("positionId")
        instrument_id = trade.get("instrumentId")
        if position_id is None or instrument_id is None:
            continue
        net = _optional_number(trade.get("netProfit"))
        rows.append(
            {
                "transaction_id": f"etoro_closed_{_account_hash(account_id)}_{position_id}",
                "account_id": account_id,
                "listing_id": None,
                "symbol": None,
                "type": "close",
                "trade_date": (str(trade.get("closeTimestamp") or ""))[:10] or None,
                "quantity": _optional_number(trade.get("units")),
                "price": _optional_number(trade.get("closeRate")),
                "amount": net,
                "currency": "USD",
                "commission": _optional_number(trade.get("fees")),
                "source_batch_id": None,
                "raw_row_index": index,
                "metadata": {"instrument_id": instrument_id, "open_rate": trade.get("openRate"), "leverage": trade.get("leverage"), "is_buy": trade.get("isBuy")},
            }
        )
    return rows


def _historical_balances(account_id, balance_history):
    rows = []
    for snap in balance_history or []:
        if not isinstance(snap, dict):
            continue
        date = snap.get("date")
        total = snap.get("totalBalance") or snap.get("balance")
        if date is None or total is None:
            continue
        rows.append({"account_id": account_id, "as_of": str(date)[:10], "currency": snap.get("displayCurrency") or "USD", "total_value": _optional_number(total)})
    return rows


def normalize_portfolio(
    account_id: str,
    payload: dict,
    *,
    evidence: bytes,
    fetched_at: str,
    imported_at: str,
    demo: bool = False,
    pnl_payload: dict | None = None,
    broker_equity=None,
    trade_history=None,
    balance_history=None,
    instrument_metadata=None,
) -> dict:
    """Create one scoped snapshot; malformed inputs fail closed."""
    if not isinstance(account_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account_id):
        _invalid()
    if not isinstance(evidence, bytes) or not isinstance(payload, dict):
        _invalid()
    fetched = _timestamp(fetched_at, "fetched_at")
    imported = _timestamp(imported_at, "imported_at")
    try:
        parsed = parse_portfolio(payload)
    except EToroPayloadError:
        raise BrokerReportIncompleteError("eToro portfolio response is incomplete or invalid") from None
    digest = hashlib.sha256(evidence).hexdigest()
    day = fetched.astimezone(UTC).date().isoformat()
    account_currency = _account_currency(pnl_payload)
    pnl_by_position = _pnl_index(pnl_payload)
    result = batch("etoro", account_id, account_currency, day, "snapshot")
    result.update(
        complete=True,
        pending_orders_complete=False,
        statement_date_source="explicit",
        fetched_at=fetched_at,
        imported_at=imported_at,
        source_sha256=digest,
        import_id=f"etoro_portfolio_{_account_hash(account_id)}_{digest[:24]}",
        parser_version="etoro-portfolio-7.1.3",
        row_count=len(parsed.positions),
        environment="demo" if demo else "real",
        limitations=list(parsed.limitations),
    )
    result["cash_positions"] = _cash_position(account_id, parsed.available_trading_credit, parsed.bonus_credit, account_currency)
    seen = set()
    for index, record in enumerate(parsed.positions):
        instrument, lot = _position_row(account_id, record, index, pnl_by_position=pnl_by_position, account_currency=account_currency, instrument_metadata=instrument_metadata)
        # eToro allows several independent positions on the same instrument;
        # identity is the position, so the instrument is registered once while
        # each position becomes its own lot.
        if lot["lot_id"] in seen:
            _invalid()
        seen.add(lot["lot_id"])
        result["instruments"].setdefault(instrument["instrument_id"], instrument)
        result["lots"].append(lot)
    result["broker_totals"] = _broker_totals(account_id, day, account_currency, parsed, result["lots"], broker_equity)
    result["transactions"] = _closed_transactions(account_id, trade_history)
    result["historical_balances"] = _historical_balances(account_id, balance_history)
    result["valid_empty"] = not parsed.positions and all(not row["settled_amount"] for row in result["cash_positions"])
    del imported
    return result
