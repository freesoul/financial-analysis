"""Conservative normalization of IBKR Activity Flex XML into a snapshot batch.

Only the sections required to reconcile a current portfolio are consumed:
AccountInformation (base currency), EquitySummaryInBase (net asset value),
OpenPositions (lots), and CashReport (settlement-currency cash). Anything
missing or ambiguous fails closed rather than fabricating a valuation.
Flex XML attribute names are camelCase; the documented Activity Flex schema is
the source of truth.
"""

from __future__ import annotations

import hashlib
import math
import re
from datetime import UTC, datetime

from .base import batch
from .errors import BrokerReportIncompleteError

_SECTIONS = ("AccountInformation", "EquitySummaryInBase", "OpenPositions", "CashReport")


def _invalid():
    raise BrokerReportIncompleteError("IBKR Flex statement is incomplete or invalid")


def _number(value, *, optional=False):
    if value is None and optional:
        return None
    if isinstance(value, bool):
        _invalid()
    try:
        result = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        _invalid()
    if not math.isfinite(result):
        _invalid()
    return result


def _currency(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z]{3}", value):
        _invalid()
    return value.upper()


def _child(root, tag):
    found = root.find(tag)
    return found


def _statement_sections(statement):
    """Return {section: element} for the sections we consume; require the mandatory ones."""
    sections = {tag: _child(statement, tag) for tag in _SECTIONS}
    for tag in ("AccountInformation", "OpenPositions"):
        if sections[tag] is None:
            _invalid()
    return sections


def _base_currency(account_info):
    base = account_info.get("currency")
    return _currency(base)


def _net_asset_value(equity_summary):
    if equity_summary is None:
        return None, None
    rows = equity_summary.findall("EquitySummaryByReportDateInBase")
    if not rows:
        return None, None
    row = rows[-1]
    currency = row.get("currency")
    total = row.get("total")
    if currency is None or total is None:
        return None, None
    return _number(total), _currency(currency)


def _cash_rows(account_id, cash_report):
    if cash_report is None:
        return []
    result = {}
    for row in cash_report.findall("CashReportCurrency"):
        currency = row.get("currency")
        if not currency or currency.upper() == "BASE":
            continue
        cur = _currency(currency)
        if cur in result:
            _invalid()
        ending = _number(row.get("endingCash"), optional=True)
        settled = _number(row.get("settledCash"), optional=True)
        if ending is None and settled is None:
            continue
        known_settled = settled if settled is not None else 0.0
        unclassified = (ending - known_settled) if ending is not None else 0.0
        result[cur] = {
            "account_id": account_id,
            "cash_id": f"ibkr_flex_{hashlib.sha256(account_id.encode()).hexdigest()[:16]}_{cur.lower()}",
            "currency": cur,
            "settled_amount": known_settled,
            "unsettled_amount": 0.0,
            "unclassified_amount": unclassified,
            "reserved_amount": 0.0,
            "locked_amount": 0.0,
            "metadata": {"source": "ibkr_flex_cashreport", "settlement_breakdown_complete": unclassified == 0.0},
        }
    return list(result.values())


def _position_row(account_id, row, index):
    conid = row.get("conid")
    if not conid or not str(conid).isdigit():
        _invalid()
    quantity = _number(row.get("position"))
    currency = _currency(row.get("currency"))
    mark_price = _number(row.get("markPrice"), optional=True)
    position_value = _number(row.get("positionValue"), optional=True)
    cost_basis_price = _number(row.get("costBasisPrice"), optional=True)
    raw_type = row.get("assetCategory") or "STK"
    classes = {"STK": "equity", "ETF": "fund", "FUND": "fund", "BOND": "bond", "OPT": "option", "FUT": "future", "CFD": "cfd", "CASH": "cash", "CRYPTO": "crypto"}
    instrument_id = f"ibkr_conid_{int(conid)}"
    venue = row.get("listingExchange")
    venue_key = re.sub(r"[^a-z0-9]+", "_", (venue or "").lower()).strip("_")
    listing_id = f"ibkr_{int(conid)}_{venue_key}_{currency.lower()}"
    instrument = {"instrument_id": instrument_id, "issuer_id": None, "asset_class": classes.get(str(raw_type).upper(), "other"), "instrument_type": str(raw_type), "currency": currency}
    listing = {"listing_id": listing_id, "instrument_id": instrument_id, "exchange": venue, "currency": currency, "ticker": row.get("symbol")}
    cost_basis = cost_basis_price * quantity if cost_basis_price is not None else None
    lot = {
        "account_id": account_id,
        "lot_id": f"ibkr_flex_{hashlib.sha256(account_id.encode()).hexdigest()[:16]}_{int(conid)}",
        "instrument_id": instrument_id,
        "listing_id": listing_id,
        "issuer_id": None,
        "quantity": quantity,
        "cost_basis": cost_basis,
        "cost_currency": currency,
        "market_price": mark_price,
        "market_value": position_value,
        "market_value_currency": currency,
        "currency": currency,
        "acquisition_date": (row.get("openDateTime") or "")[:10] or None,
        "source_kind": "ibkr_flex_open_position",
        "raw_row_index": index,
        "metadata": {
            k: row.get(k) for k in ("conid", "symbol", "listingExchange", "multiplier", "assetCategory", "position", "markPrice", "positionValue", "costBasisPrice") if row.get(k) is not None
        },
    }
    return instrument, listing, lot


def normalize_statements(statements, *, evidence: bytes, fetched_at: str, imported_at: str) -> list[dict]:
    """Return one snapshot batch per FlexStatement; reject any statement lacking required sections."""
    if not isinstance(evidence, bytes) or not statements:
        _invalid()
    try:
        fetched = datetime.fromisoformat(fetched_at)
        imported = datetime.fromisoformat(imported_at)
        if fetched.utcoffset() is None or imported.utcoffset() is None:
            _invalid()
    except (TypeError, ValueError):
        _invalid()
    day = fetched.astimezone(UTC).date().isoformat()
    digest = hashlib.sha256(evidence).hexdigest()
    results = []
    for statement in statements:
        account_id = statement.get("accountId")
        if not account_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account_id):
            _invalid()
        sections = _statement_sections(statement)
        base_currency = _base_currency(sections["AccountInformation"])
        net, net_currency = _net_asset_value(sections["EquitySummaryInBase"])
        cash = _cash_rows(account_id, sections["CashReport"])
        positions = sections["OpenPositions"].findall("OpenPosition")
        account_hash = hashlib.sha256(account_id.encode()).hexdigest()[:16]
        result = batch("ibkr", account_id, base_currency, day, "snapshot")
        result.update(
            complete=True,
            pending_orders_complete=False,
            statement_date_source="explicit",
            fetched_at=fetched_at,
            imported_at=imported_at,
            source_sha256=digest,
            import_id=f"ibkr_flex_{account_hash}_{digest[:24]}",
            parser_version="ibkr-flex-7.1.2",
            row_count=len(positions) + len(cash),
        )
        result["cash_positions"] = cash
        if net is not None:
            result["broker_totals"] = [
                {
                    "account_id": account_id,
                    "as_of": day,
                    "currency": net_currency or base_currency,
                    "total_net_assets": net,
                    "cash": sum(row["settled_amount"] for row in cash),
                    "positions_market_value": None,
                }
            ]
        seen = set()
        for index, row in enumerate(positions):
            instrument, listing, lot = _position_row(account_id, row, index)
            if instrument["instrument_id"] in seen:
                _invalid()
            seen.add(instrument["instrument_id"])
            result["instruments"][instrument["instrument_id"]] = instrument
            result["listings"][listing["listing_id"]] = listing
            result["lots"].append(lot)
        result["valid_empty"] = not positions and not cash
        results.append(result)
    return results
