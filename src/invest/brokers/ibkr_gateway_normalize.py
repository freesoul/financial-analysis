"""Conservative normalization of private IBKR Gateway account snapshots."""

from __future__ import annotations

import hashlib
import math
import re
from datetime import UTC, datetime

from .base import batch
from .errors import BrokerReportIncompleteError


def _invalid():
    raise BrokerReportIncompleteError("IBKR Gateway account snapshot is incomplete or invalid")


def _number(value, *, optional=False):
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        _invalid()
    return float(value)


def _currency(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z]{3}", value):
        _invalid()
    return value.upper()


def _metric(summary, key, base_currency=None):
    item = summary.get(key)
    if isinstance(item, dict):
        if item.get("currency") and base_currency and _currency(item["currency"]) != base_currency:
            _invalid()
        item = item.get("amount")
    return _number(item)


def _account_id(account_id, payload):
    if not isinstance(payload, dict):
        _invalid()
    for key in ("accountId", "accountid"):
        if key in payload and payload[key] != account_id:
            _invalid()
    if isinstance(payload.get("account"), str) and payload["account"] != account_id:
        _invalid()


def _base_currency(meta, summary):
    # The Gateway labels the aggregate ledger row "BASE"; the actual base
    # currency comes from account metadata or the summary metric.
    metric = summary.get("netliquidation")
    candidates = (meta.get("currency"), metric.get("currency") if isinstance(metric, dict) else None)
    currencies = [_currency(item) for item in candidates if item]
    if not currencies or len(set(currencies)) != 1:
        _invalid()
    return currencies[0]


def _cash_rows(account_id, ledger):
    result, currencies = [], set()
    for key, value in ledger.items():
        if not isinstance(key, str) or key.upper() == "BASE" or not re.fullmatch(r"[A-Za-z]{3}", key):
            continue
        currency = _currency(key)
        if currency in currencies or not isinstance(value, dict):
            _invalid()
        currencies.add(currency)
        if value.get("currency") and _currency(value["currency"]) != currency:
            _invalid()
        balance = _number(value.get("cashbalance"), optional=True)
        settled = _number(value.get("settledcash"), optional=True)
        unsettled = _number(value.get("unsettledcash"), optional=True)
        if balance is None and settled is None and unsettled is None:
            _invalid()
        known_settled = settled if settled is not None else 0.0
        known_unsettled = unsettled if unsettled is not None else 0.0
        unknown = balance - known_settled - known_unsettled if balance is not None else 0.0
        result.append(
            {
                "account_id": account_id,
                "cash_id": f"ibkr_{hashlib.sha256(account_id.encode()).hexdigest()[:16]}_{currency.lower()}",
                "currency": currency,
                "settled_amount": known_settled,
                "unsettled_amount": known_unsettled,
                "unclassified_amount": unknown,
                "reserved_amount": 0.0,
                "locked_amount": 0.0,
                "metadata": {"source": "ibkr_gateway_ledger", "settlement_breakdown_complete": unknown == 0.0},
            }
        )
    if not result:
        _invalid()
    return result


def _position(account_id, row, index):
    if not isinstance(row, dict):
        _invalid()
    conid = row.get("conid")
    if isinstance(conid, bool) or not isinstance(conid, int) or conid <= 0:
        _invalid()
    quantity = _number(row.get("position") if "position" in row else row.get("quantity"))
    currency = _currency(row.get("currency"))
    market_value = _number(row.get("mktValue"))
    market_price = _number(row.get("mktPrice"), optional=True)
    avg_cost = _number(row.get("avgCost"), optional=True)
    avg_price = _number(row.get("avgPrice"), optional=True)
    for field in ("multiplier", "realizedPnl", "realizedPNL", "unrealizedPnl", "unrealizedPNL"):
        if field in row:
            _number(row[field], optional=True)
    underlying = row.get("undConid")
    if underlying is not None and (isinstance(underlying, bool) or not isinstance(underlying, int) or underlying < 0):
        _invalid()
    raw_type = row.get("assetClass") or row.get("type")
    if not isinstance(raw_type, str) or not raw_type:
        _invalid()
    classes = {"STK": "equity", "ETF": "fund", "FUND": "fund", "BOND": "bond", "OPT": "option", "FUT": "future", "FOP": "option", "CFD": "cfd", "CASH": "cash", "CRYPTO": "crypto"}
    instrument_id = f"ibkr_conid_{conid}"
    venue = row.get("listingExchange") or row.get("exchange")
    if venue is not None and (not isinstance(venue, str) or len(venue) > 100):
        _invalid()
    venue_key = re.sub(r"[^a-z0-9]+", "_", (venue or "").lower()).strip("_")
    listing_id = f"ibkr_{conid}_{venue_key}_{currency.lower()}" if venue_key else None
    ticker = row.get("contractDesc") or row.get("ticker")
    if ticker is not None and (not isinstance(ticker, str) or len(ticker) > 100):
        ticker = None
    instrument = {
        "instrument_id": instrument_id,
        "issuer_id": None,
        "name": row.get("contractDesc") if isinstance(row.get("contractDesc"), str) else None,
        "symbol": ticker,
        "exchange": venue,
        "asset_class": classes.get(raw_type.upper(), "other"),
        "instrument_type": raw_type,
        "currency": currency,
        "identity_resolved": bool(ticker),
    }
    listing = {"listing_id": listing_id, "instrument_id": instrument_id, "exchange": venue, "currency": currency, "ticker": ticker}
    preserved = (
        "conid",
        "exchange",
        "listingExchange",
        "currency",
        "multiplier",
        "expiry",
        "putOrCall",
        "putCall",
        "undConid",
        "assetClass",
        "type",
        "position",
        "quantity",
        "avgCost",
        "avgPrice",
        "mktPrice",
        "mktValue",
        "realizedPnl",
        "realizedPNL",
        "unrealizedPnl",
        "unrealizedPNL",
        "ticker",
        "contractDesc",
    )
    metadata = {key: row[key] for key in preserved if key in row}
    metadata["position_is_aggregate_not_tax_lot"] = True
    cost = avg_cost if avg_cost is not None else avg_price
    lot = {
        "account_id": account_id,
        "lot_id": f"ibkr_position_{hashlib.sha256(account_id.encode()).hexdigest()[:16]}_{conid}",
        "instrument_id": instrument_id,
        "listing_id": listing_id,
        "issuer_id": None,
        "quantity": quantity,
        "cost_basis": cost * quantity if cost is not None else None,
        "cost_currency": currency,
        "market_price": market_price,
        "market_value": market_value,
        "market_value_currency": currency,
        "currency": currency,
        "acquisition_date": None,
        "source_kind": "ibkr_gateway_aggregate_position",
        "raw_row_index": index,
        "metadata": metadata,
    }
    return instrument, listing, lot


def _pending_orders(account_id, orders, default_currency):
    """Map Gateway order rows to pending-order records; reserved cash is left conservative (0)."""
    if not isinstance(orders, list):
        _invalid()
    mapped = []
    for index, row in enumerate(orders):
        if not isinstance(row, dict):
            _invalid()
        order_id = row.get("orderId") or row.get("order_id")
        if order_id is None or isinstance(order_id, bool):
            _invalid()
        currency = default_currency
        raw_currency = row.get("currency") or (row.get("orderDesc") or "")[:3]
        if isinstance(raw_currency, str) and re.fullmatch(r"[A-Za-z]{3}", raw_currency):
            currency = raw_currency.upper()
        status = str(row.get("status") or row.get("order_status") or "pending")
        mapped.append(
            {
                "account_id": account_id,
                "order_id": str(order_id),
                "currency": currency,
                "status": status,
                "side": row.get("side"),
                "quantity": row.get("totalSize") or row.get("remainingQuantity"),
                "reserved_cash": 0.0,
                "raw_row_index": index,
                "metadata": {k: row.get(k) for k in ("orderType", "price", "tif", "remainingQuantity", "filledQuantity") if row.get(k) is not None},
            }
        )
    return mapped


def normalize_account(account_id, meta, summary, ledger, positions, *, evidence: bytes, fetched_at: str, imported_at: str, orders: list | None = None) -> dict:
    """Create one scoped snapshot; malformed or incomplete inputs fail closed."""
    _account_id(account_id, meta)
    _account_id(account_id, summary)
    _account_id(account_id, ledger)
    if not isinstance(positions, list) or not isinstance(evidence, bytes):
        _invalid()
    try:
        fetched = datetime.fromisoformat(fetched_at)
        imported = datetime.fromisoformat(imported_at)
        if fetched.utcoffset() is None or imported.utcoffset() is None:
            _invalid()
    except (TypeError, ValueError):
        _invalid()
    currency = _base_currency(meta, summary)
    net = _metric(summary, "netliquidation", currency)
    total_cash = _metric(summary, "totalcashvalue", currency)
    gross = _metric(summary, "grosspositionvalue", currency)
    cash = _cash_rows(account_id, ledger)
    if not positions and gross != 0:
        _invalid()
    if not any(row["settled_amount"] or row["unsettled_amount"] or row["unclassified_amount"] for row in cash) and total_cash != 0:
        _invalid()
    digest = hashlib.sha256(evidence).hexdigest()
    account_hash = hashlib.sha256(account_id.encode()).hexdigest()[:16]
    day = fetched.astimezone(UTC).date().isoformat()
    result = batch("ibkr", account_id, currency, day, "snapshot")
    pending_orders = _pending_orders(account_id, orders or [], currency)
    orders_complete = orders is not None
    result.update(
        complete=True,
        pending_orders_complete=orders_complete,
        statement_date_source="explicit",
        fetched_at=fetched_at,
        imported_at=imported_at,
        source_sha256=digest,
        import_id=f"ibkr_gateway_{account_hash}_{digest[:24]}",
        parser_version="ibkr-gateway-7.1.2",
        row_count=len(positions) + len(cash),
    )
    result["cash_positions"] = cash
    result["pending_orders"] = pending_orders
    result["broker_totals"] = [{"account_id": account_id, "as_of": day, "currency": currency, "total_net_assets": net, "cash": total_cash, "positions_market_value": gross}]
    seen = set()
    for index, row in enumerate(positions):
        instrument, listing, lot = _position(account_id, row, index)
        if instrument["instrument_id"] in seen:
            _invalid()
        seen.add(instrument["instrument_id"])
        result["instruments"][instrument["instrument_id"]] = instrument
        if listing["listing_id"]:
            result["listings"][listing["listing_id"]] = listing
        result["lots"].append(lot)
    result["valid_empty"] = (
        not positions and all(not row["settled_amount"] and not row["unsettled_amount"] and not row["unclassified_amount"] for row in cash) and net == 0 and total_cash == 0 and gross == 0
    )
    return result
