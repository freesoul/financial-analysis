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
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        _invalid()
    if parsed.utcoffset() is None:
        _invalid()
    del label
    return parsed


def _account_hash(account_id: str) -> str:
    return hashlib.sha256(account_id.encode()).hexdigest()[:16]


def _cash_position(account_id: str, credit, bonus_credit):
    credit_value = _optional_number(credit)
    bonus_value = _optional_number(bonus_credit)
    if credit_value is None and bonus_value is None:
        return []
    settled = (credit_value or 0.0) + (bonus_value or 0.0)
    return [
        {
            "account_id": account_id,
            "cash_id": f"etoro_{_account_hash(account_id)}_usd",
            "currency": "USD",
            "settled_amount": settled,
            "unsettled_amount": 0.0,
            "unclassified_amount": 0.0,
            "reserved_amount": 0.0,
            "locked_amount": 0.0,
            "metadata": {"source": "etoro_portfolio_credit", "credit_and_bonus_only": True, "settlement_breakdown_complete": False},
        }
    ]


def _position_row(account_id: str, record: dict, index: int):
    """Map one parsed position to registry rows without fabricating market value."""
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
    if isinstance(pnl, dict):
        pnl_value = _optional_number(pnl.get("pnL"))
    elif pnl is not None:
        _optional_number(pnl)
    opened_at = record.get("opened_at")
    acquisition_date = None
    if isinstance(opened_at, str) and opened_at:
        try:
            acquisition_date = datetime.fromisoformat(opened_at.replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            acquisition_date = None
    instrument = {
        "instrument_id": broker_instrument,
        "issuer_id": None,
        "name": None,
        "asset_class": "other",
        "instrument_type": ownership,
        "currency": "USD",
    }
    lot_id = f"etoro_position_{_account_hash(account_id)}_{position_id}"
    lot = {
        "account_id": account_id,
        "lot_id": lot_id,
        "instrument_id": broker_instrument,
        "listing_id": None,
        "issuer_id": None,
        "quantity": units,
        "cost_basis": initial if initial is not None else allocated,
        "cost_currency": "USD",
        "market_price": None,
        "market_value": None,
        "market_value_currency": "USD",
        "currency": "USD",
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
            "market_value_unavailable": True,
        },
    }
    return instrument, lot


def normalize_portfolio(account_id: str, payload: dict, *, evidence: bytes, fetched_at: str, imported_at: str, demo: bool = False) -> dict:
    """Create one scoped, incomplete-by-design snapshot; malformed inputs fail closed."""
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
    result = batch("etoro", account_id, "USD", day, "snapshot")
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
    result["cash_positions"] = _cash_position(account_id, parsed.available_trading_credit, parsed.bonus_credit)
    seen = set()
    for index, record in enumerate(parsed.positions):
        instrument, lot = _position_row(account_id, record, index)
        # eToro allows several independent positions on the same instrument;
        # identity is the position, so the instrument is registered once while
        # each position becomes its own lot.
        if lot["lot_id"] in seen:
            _invalid()
        seen.add(lot["lot_id"])
        result["instruments"].setdefault(instrument["instrument_id"], instrument)
        result["lots"].append(lot)
    # No position market value or account equity is available from this
    # endpoint; totals are intentionally omitted rather than guessed.
    result["broker_totals"] = []
    result["valid_empty"] = not parsed.positions and all(not row["settled_amount"] for row in result["cash_positions"])
    del imported
    return result
