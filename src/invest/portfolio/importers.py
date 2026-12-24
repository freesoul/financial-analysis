# pylint: disable=line-too-long,duplicate-code,missing-function-docstring,too-many-arguments
"""Read-only portfolio statement importers: broker CSV/XML, generic CSV/JSON and manual entries."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path

PARSER_VERSION = "portfolio-importer-7.0"

_ISO_DATE_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:$|[T\sZ])")
_COMPACT_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})(?:[T\s]|$)")
ASSET_CLASS_MAP = {
    "stk": "equity",
    "stock": "equity",
    "equity": "equity",
    "shares": "equity",
    "etf": "fund",
    "fund": "fund",
    "mutual fund": "fund",
    "mutual_fund": "fund",
    "fund/etf": "fund",
    "bond": "bond",
    "corp bond": "bond",
    "treasury": "bond",
    "government bond": "bond",
    "money market": "money_market",
    "money_market": "money_market",
    "mmf": "money_market",
    "cash": "cash",
    "forex": "cash",
    "physical gold": "physical_precious_metal",
    "physical silver": "physical_precious_metal",
    "physical_precious_metal": "physical_precious_metal",
    "precious metal": "physical_precious_metal",
    "gold etf": "listed_precious_metal",
    "silver etf": "listed_precious_metal",
    "listed_precious_metal": "listed_precious_metal",
    "crypto": "crypto",
    "cryptocurrency": "crypto",
    "digital asset": "crypto",
    "adr": "equity",
    "ads": "equity",
    "reit": "equity",
}


def norm_id(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").strip().lower()).strip("_")


@lru_cache(maxsize=65536)
def _parse_date_text(text: str) -> str | None:
    if not text:
        return None
    match = _ISO_DATE_RE.match(text)
    if not match:
        match = _COMPACT_DATE_RE.match(text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    except ValueError:
        return None


def parse_date_value(value) -> str | None:
    """Normalize common statement date representations to ISO YYYY-MM-DD (pure; text memoised)."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return _parse_date_text(str(value).strip())


def _latest_date(values) -> str | None:
    parsed = [parse_date_value(value) for value in values]
    valid = [value for value in parsed if value]
    return max(valid) if valid else None


def _stable_row_id(prefix: str, row: dict, index: int) -> str:
    payload = json.dumps(row, sort_keys=True, default=str, ensure_ascii=False)
    digest = hashlib.sha256(f"{prefix}:{index}:{payload}".encode()).hexdigest()[:16]
    return norm_id(f"{prefix}_{digest}_{index}")


def _float(value, default=None):
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("€", "").replace("$", "").replace("£", "").replace("%", "")
    if text in {"", "-", "—", "N/A", "n/a", "NaN"}:
        return default
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        return float(text)
    except ValueError:
        return default


def _bool(value) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "locked", "restricted"}


def _asset_class(raw: str, _symbol: str = "", instrument_type: str = "") -> str:
    combined = f"{raw or ''} {instrument_type or ''}".lower().strip()
    for key, value in sorted(ASSET_CLASS_MAP.items(), key=lambda item: -len(item[0])):
        if key and key in combined:
            return value
    if any(term in combined for term in ("btc", "eth", "bitcoin", "ethereum", "crypto")):
        return "crypto"
    if "etf" in combined or "fund" in combined:
        return "fund"
    return "equity"


def _instrument_record(
    row: dict,
    *,
    account_id: str,
    broker: str,
    default_currency: str,
    raw_row: dict,
    import_id: str,
    row_index: int,
    issuer_default: str | None = None,
    issuer_country: str | None = None,
    issuer_sector: str | None = None,
    underlying: str | None = None,
    adr_ratio: float | None = None,
    locked: bool = False,
    restricted: bool = False,
    lot_id: str | None = None,
    external_asset: bool = False,
    source_kind: str = "statement",
) -> dict:
    symbol = str(row.get("symbol") or row.get("ticker") or row.get("instrument") or row.get("description") or row.get("details") or "").strip()
    name = str(row.get("name") or row.get("security_name") or row.get("description") or row.get("details") or symbol).strip()
    isin = str(row.get("isin") or "").strip().upper() or None
    exchange = str(row.get("exchange") or row.get("market") or "").strip().upper() or broker.upper()
    currency = str(row.get("currency") or default_currency or "").strip().upper()
    asset_class = row.get("asset_class") or _asset_class(row.get("asset_type") or row.get("category") or row.get("type") or "", symbol, row.get("instrument_type") or "")
    if external_asset:
        asset_class = _asset_class(row.get("asset_type") or row.get("category") or asset_class, symbol)
    issuer_id = norm_id(row.get("issuer_id") or issuer_default or row.get("issuer") or row.get("issuer_name") or symbol)
    instrument_id = norm_id(row.get("instrument_id") or underlying or isin or f"{issuer_id}_{asset_class}")
    listing_id = norm_id(row.get("listing_id") or f"{exchange}_{symbol}_{currency}")
    qty = _float(row.get("quantity") if row.get("quantity") is not None else row.get("units"), 0.0) or 0.0
    price = _float(row.get("price") or row.get("close_price") or row.get("trade_price"))
    market_value = _float(row.get("market_value") or row.get("position_value") or row.get("value") or row.get("amount") if row.get("row_type") != "transaction" else None)
    if market_value is None and price is not None:
        market_value = price * qty
    cost_basis = _float(row.get("cost_basis") or row.get("cost") or row.get("average_cost"))
    cost_price = _float(row.get("cost_price") or row.get("cost_per_unit"))
    if cost_basis is None and cost_price is not None:
        cost_basis = cost_price * qty
    if cost_basis is None and market_value is not None:
        cost_basis = market_value
    if market_value is None and cost_basis is not None:
        market_value = cost_basis
    if price is None and market_value is not None and qty:
        price = market_value / qty
    acq_date = str(row.get("acquisition_date") or row.get("open_date") or row.get("date") or "")[:10] or None
    resolved_lot_id = norm_id(lot_id or row.get("lot_id") or f"{account_id}_{listing_id}_{acq_date or 'na'}_{qty}_{cost_basis or 0}")
    if external_asset or "external" in str(row.get("account_type") or "").lower() or str(row.get("source_kind") or "").lower() == "external_wallet":
        account_id = str(row.get("account_id") or "external_wallet")
    issuer = {
        "issuer_id": issuer_id,
        "name": str(row.get("issuer_name") or row.get("issuer") or issuer_default or name),
        "tickers": sorted({t for t in [symbol] if t}),
        "country": row.get("country") or issuer_country or row.get("issuer_country"),
        "sector": row.get("sector") or issuer_sector or row.get("issuer_sector"),
        "issuer_type": str(row.get("issuer_type") or "operating_company"),
    }
    instrument = {
        "instrument_id": instrument_id,
        "issuer_id": issuer_id,
        "name": name,
        "asset_class": asset_class,
        "instrument_type": str(row.get("instrument_type") or asset_class),
        "isin": isin,
        "currency": currency,
        "maturity": row.get("maturity"),
        "coupon": _float(row.get("coupon")),
        "underlying_instrument_id": norm_id(underlying) if underlying else None,
        "external_asset": bool(external_asset),
        "tradable": not (locked or restricted),
    }
    listing = {
        "listing_id": listing_id,
        "instrument_id": instrument_id,
        "ticker": symbol,
        "exchange": exchange,
        "currency": currency,
        "isin": isin,
        "adr_ratio": _float(adr_ratio if adr_ratio is not None else row.get("adr_ratio")),
        "underlying_listing_id": row.get("underlying_listing_id"),
        "tradable": not (locked or restricted),
    }
    lot = {
        "lot_id": resolved_lot_id,
        "account_id": account_id,
        "listing_id": listing_id,
        "instrument_id": instrument_id,
        "issuer_id": issuer_id,
        "quantity": qty,
        "cost_basis": cost_basis,
        "cost_currency": str(row.get("cost_currency") or currency),
        "market_price": price,
        "market_price_currency": currency,
        "market_value": market_value,
        "market_value_currency": currency,
        "currency": currency,
        "acquisition_date": acq_date,
        "locked": bool(locked or _bool(row.get("locked"))),
        "restricted": bool(restricted or _bool(row.get("restricted"))),
        "nontradable": bool(locked or restricted or _bool(row.get("nontradable"))),
        "source_kind": source_kind,
        "source_batch_id": import_id,
        "raw_row_index": row_index,
        "external_asset": bool(external_asset),
        "metadata": {"raw": raw_row, "parse_note": row.get("parse_note")},
    }
    return {"issuer": issuer, "instrument": instrument, "listing": listing, "lot": lot}


def empty_collections() -> dict:
    """Return fresh empty portfolio collections."""
    return {
        "accounts": {},
        "issuers": {},
        "instruments": {},
        "listings": {},
        "lots": [],
        "transactions": [],
        "cash_positions": [],
        "pending_orders": [],
        "corporate_actions": [],
        "broker_totals": [],
        "lookthrough_holdings": [],
        "historical_balances": [],
        "fx_rates": {},
    }


def _empty_normalized(broker: str, account_id: str | None, base_currency: str, raw_rows: list[dict], import_id: str) -> dict:  # pylint: disable=unused-argument
    return {
        "broker": broker,
        "account_ids": [account_id] if account_id else [],
        "base_currency": base_currency.upper(),
        **empty_collections(),
        "raw_rows": raw_rows,
        "issues": [],
        "source_kind": "statement",
        "statement_date": None,
        "import_mode": "snapshot",
    }


def _parse_ibkr_csv(_path: Path, text: str, *, broker: str, base_currency: str, import_id: str, account_id_override: str | None) -> dict:  # pylint: disable=too-many-branches,too-many-statements
    rows = list(csv.reader(io.StringIO(text)))
    sections: dict[str, list[list[str]]] = {}
    for row in rows:
        if len(row) >= 2 and row[1] in {"Header", "Data"}:
            sections.setdefault(row[0].strip(), []).append(row[2:])
    # Account IDs from Account Information rows (field/value pairs).
    account_values = {}
    for row in sections.get("Account Information", []):
        if len(row) >= 2:
            for idx in range(0, len(row) - 1, 2):
                account_values[str(row[idx]).strip()] = row[idx + 1].strip()
    account_id = account_id_override or account_values.get("Account") or "IBKR_UNKNOWN"
    default_currency = account_values.get("Base Currency") or base_currency
    raw_rows = [{"section": row[0], "kind": row[1], "fields": row[2:]} for row in rows if len(row) >= 2 and row[1] in {"Header", "Data"}]
    result = _empty_normalized(broker, account_id, default_currency, raw_rows, import_id)
    result["accounts"][account_id] = {
        "account_id": account_id,
        "broker": broker,
        "name": account_values.get("Name") or account_id,
        "base_currency": default_currency,
        "account_type": "brokerage",
        "metadata": account_values,
    }

    def _records(section: str) -> list[dict]:
        block = sections.get(section, [])
        if not block:
            return []
        header = [str(v).strip() for v in block[0]]
        records = []
        for data in block[1:]:
            rec = {header[i] if i < len(header) else f"col_{i}": data[i] for i in range(len(data))}
            rec.update({str(key).lower(): value for key, value in list(rec.items())})
            rec.update({str(key).lower().replace(" ", "_"): value for key, value in list(rec.items())})
            records.append(rec)
        return records

    # Open Positions -> lots (support tax lots if separate rows/lot id).
    for idx, rec in enumerate(_records("Open Positions")):
        symbol = rec.get("Symbol") or rec.get("Ticker") or ""
        if not symbol:
            continue
        rec = dict(rec)
        rec["symbol"] = symbol
        rec["quantity"] = rec.get("Quantity")
        rec["cost_basis"] = rec.get("Cost Basis")
        rec["cost_price"] = rec.get("Cost Price")
        rec["close_price"] = rec.get("Close Price")
        rec["market_value"] = rec.get("Value")
        rec["locked"] = _bool(rec.get("Locked")) or _bool(rec.get("Restricted"))
        rec["restricted"] = _bool(rec.get("Restricted"))
        rec["asset_class"] = _asset_class(rec.get("Asset Class") or rec.get("Asset Category") or "STK", symbol)
        rec["currency"] = rec.get("Currency") or rec.get("currency") or default_currency
        rec["instrument_type"] = str(rec.get("Asset Category") or "").lower()
        rec["underlying"] = rec.get("Underlying") or None
        rec["issuer_id"] = rec.get("Issuer") or None
        rec["issuer_name"] = rec.get("Issuer") or rec.get("Description") or symbol
        rec["country"] = rec.get("Country") or rec.get("Issuer Country")
        rec["sector"] = rec.get("Sector") or rec.get("Issuer Sector")
        rec["name"] = rec.get("Description") or symbol
        rec["acquisition_date"] = rec.get("Open Date") or rec.get("Acquisition Date") or rec.get("Date")
        rec["lot_id"] = rec.get("Lot ID") or None
        parsed = _instrument_record(
            rec,
            account_id=account_id,
            broker=broker,
            default_currency=default_currency,
            raw_row=raw_row_for(raw_rows, "Open Positions", idx),
            import_id=import_id,
            row_index=idx,
            adr_ratio=_float(rec.get("ADS Ratio")),
        )
        for key in ("issuer", "instrument", "listing"):
            result[key + "s"][parsed[key][key + "_id"]] = parsed[key]
        result["lots"].append(parsed["lot"])
    activity_dates = []
    for row in rows:
        if len(row) >= 2 and row[1] in {"Header", "Data"} and row[0].strip().lower() in {"statement", "account information"}:
            fields = row[2:]
            for field_idx in range(0, len(fields) - 1, 2):
                key = str(fields[field_idx]).strip().lower()
                if key in {"statement date", "report date", "as of", "as of date", "period end", "to date", "period"}:
                    activity_dates.append(fields[field_idx + 1])
    # Trades -> transactions (for provenance/cash/lot reconciliation; imported lots remain statement-position authority).
    for idx, rec in enumerate(_records("Trades")):
        symbol = rec.get("Symbol") or rec.get("Ticker")
        if not symbol:
            continue
        qty = _float(rec.get("Quantity"), 0.0) or 0.0
        price = _float(rec.get("Trade Price") or rec.get("Price"))
        amount = _float(rec.get("Amount")) or (qty * price if price is not None else None)
        side = str(rec.get("Buy/Sell") or rec.get("Side") or "BUY").upper()
        tx_type = "sell" if side.startswith("S") or _float(rec.get("Quantity"), 0) < 0 else "buy"
        currency = str(rec.get("Currency") or default_currency).upper()
        listing_id = norm_id(f"{str(rec.get('Exchange') or broker).upper()}_{symbol}_{currency}")
        activity_dates.append(rec.get("Trade Date") or rec.get("Date"))
        trade_ref = rec.get("Trade ID") or rec.get("Transaction ID")
        tx = {
            "transaction_id": norm_id(trade_ref or _stable_row_id(f"trade_{account_id}", rec, idx)),
            "transaction_id_generated": not trade_ref,
            "account_id": account_id,
            "listing_id": listing_id,
            "symbol": symbol,
            "type": tx_type,
            "trade_date": rec.get("Trade Date") or rec.get("Date"),
            "settlement_date": rec.get("Settle Date") or rec.get("Settlement Date"),
            "quantity": abs(qty),
            "price": price,
            "amount": abs(amount) if amount is not None else None,
            "currency": currency,
            "commission": _float(rec.get("Commission") or rec.get("Comm/Fee"), 0.0),
            "source_batch_id": import_id,
            "raw_row_index": idx,
            "metadata": rec,
        }
        result["transactions"].append(tx)
    # Cash Report.
    for idx, rec in enumerate(_records("Cash Report")):
        currency = str(rec.get("Currency") or default_currency).upper()
        cash = {
            "cash_id": norm_id(f"{account_id}_{currency}"),
            "account_id": account_id,
            "currency": currency,
            "settled_amount": _float(rec.get("Settled Cash") or rec.get("Settled"), 0.0),
            "unsettled_amount": _float(rec.get("Unsettled Cash") or rec.get("Unsettled"), 0.0),
            "reserved_amount": _float(rec.get("Reserved Cash") or rec.get("Reserved"), 0.0),
            "locked_amount": _float(rec.get("Locked Cash") or rec.get("Locked"), 0.0),
            "source_batch_id": import_id,
            "raw_row_index": idx,
            "metadata": rec,
        }
        result["cash_positions"].append(cash)
    # Cash Transactions -> dividends/fees/deposits/withdrawals/interest.
    type_map = {
        "dividend": "dividend",
        "withholding tax": "withholding_tax",
        "fee": "fee",
        "commission": "fee",
        "deposit": "deposit",
        "withdrawal": "withdrawal",
        "interest": "interest",
        "transfer": "transfer",
    }
    for idx, rec in enumerate(_records("Cash Transactions")):
        raw_type = str(rec.get("Type") or rec.get("Description") or "").lower()
        tx_type = next((value for key, value in type_map.items() if key in raw_type), "cash_adjustment")
        currency = str(rec.get("Currency") or default_currency).upper()
        activity_dates.append(rec.get("Date") or rec.get("Trade Date"))
        cash_tx_ref = rec.get("Transaction ID")
        tx = {
            "transaction_id": norm_id(cash_tx_ref or _stable_row_id(f"cash_{account_id}", rec, idx)),
            "transaction_id_generated": not cash_tx_ref,
            "account_id": account_id,
            "listing_id": None,
            "symbol": rec.get("Symbol"),
            "type": tx_type,
            "trade_date": rec.get("Date") or rec.get("Trade Date"),
            "settlement_date": rec.get("Settle Date"),
            "quantity": None,
            "price": None,
            "amount": _float(rec.get("Amount"), 0.0),
            "currency": currency,
            "commission": 0.0,
            "source_batch_id": import_id,
            "raw_row_index": idx,
            "metadata": rec,
        }
        result["transactions"].append(tx)
    # Corporate actions.
    for idx, rec in enumerate(_records("Corporate Actions")):
        action_type = str(rec.get("Type") or "").lower()
        if "split" in action_type:
            atype = "reverse_split" if "reverse" in action_type else "split"
        elif "merger" in action_type or "ticker" in action_type or "symbol" in action_type:
            atype = "ticker_change"
        elif "spin" in action_type:
            atype = "spin_off"
        else:
            atype = action_type or "other"
        result["corporate_actions"].append(
            {
                "action_id": norm_id(rec.get("Action ID") or _stable_row_id(f"ca_{account_id}", rec, idx)),
                "type": atype,
                "symbol": rec.get("Symbol") or rec.get("Ticker"),
                "listing_id": norm_id(f"{str(rec.get('Exchange') or broker).upper()}_{rec.get('Symbol')}_{str(rec.get('Currency') or default_currency).upper()}") if rec.get("Symbol") else None,
                "effective_date": rec.get("Date") or rec.get("Effective Date"),
                "ratio": _float(rec.get("Ratio") or rec.get("New Quantity")),
                "new_symbol": rec.get("New Symbol") or rec.get("New Ticker"),
                "new_exchange": rec.get("New Exchange"),
                "terms": rec,
                "source_batch_id": import_id,
                "raw_row_index": idx,
                "applied": False,
            }
        )
    # Open Orders / pending.
    for idx, rec in enumerate(_records("Open Orders")):
        result["pending_orders"].append(
            {
                "order_id": norm_id(rec.get("Order ID") or _stable_row_id(f"order_{account_id}", rec, idx)),
                "account_id": account_id,
                "symbol": rec.get("Symbol"),
                "side": rec.get("Side") or rec.get("Buy/Sell"),
                "quantity": _float(rec.get("Quantity")),
                "reserved_cash": _float(rec.get("Reserved Cash"), 0.0),
                "currency": str(rec.get("Currency") or default_currency).upper(),
                "status": rec.get("Status") or "pending",
                "locked": _bool(rec.get("Locked")),
                "source_batch_id": import_id,
                "raw_row_index": idx,
                "metadata": rec,
            }
        )
    # Broker totals.
    nav_dates = []
    for idx, rec in enumerate(_records("Net Asset Value")):
        value = _float(rec.get("Value") or rec.get("Total") or rec.get("Amount"))
        if value is not None:
            nav_dates.append(rec.get("Date") or rec.get("As Of"))
            result["broker_totals"].append(
                {
                    "account_id": account_id,
                    "as_of": rec.get("Date") or rec.get("As Of"),
                    "currency": str(rec.get("Currency") or default_currency).upper(),
                    "total_net_assets": value,
                    "cash": _float(rec.get("Cash")),
                    "positions_market_value": _float(rec.get("Positions") or rec.get("Securities")),
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "metadata": rec,
                }
            )
    result["statement_date"] = _latest_date(nav_dates) or _latest_date(activity_dates)
    return result


def raw_row_for(raw_rows: list[dict], section: str, index: int) -> dict:
    matches = [row for row in raw_rows if row.get("section") == section and row.get("kind") == "Data"]
    return matches[index] if index < len(matches) else {}


def _parse_etoro_csv(_path: Path, text: str, *, broker: str, base_currency: str, import_id: str, account_id_override: str | None) -> dict:
    reader = csv.DictReader(io.StringIO(text))
    raw_rows = [dict(row) for row in reader]
    account_id = account_id_override or "ETORO_UNKNOWN"
    result = _empty_normalized(broker, account_id, base_currency, raw_rows, import_id)
    result["accounts"][account_id] = {"account_id": account_id, "broker": broker, "name": account_id, "base_currency": base_currency, "account_type": "brokerage", "metadata": {}}
    for idx, row in enumerate(raw_rows):
        raw_type = str(row.get("Type") or row.get("type") or "").strip()
        lower = raw_type.lower()
        currency = str(row.get("Currency") or row.get("currency") or base_currency).upper()
        if lower in {"open position", "position", "open positions", "buy"} or ("position" in lower and "close" not in lower and "partial" not in lower):
            symbol = str(row.get("Symbol") or row.get("symbol") or row.get("Details") or row.get("details") or "").strip().split()[0].split("/")[0]
            if not symbol:
                continue
            rec = {
                "symbol": symbol,
                "name": row.get("Details") or symbol,
                "asset_type": row.get("Asset type") or row.get("asset_type") or row.get("Asset Type") or "Stock",
                "isin": row.get("ISIN") or row.get("isin"),
                "currency": currency,
                "quantity": _float(row.get("Units") or row.get("units")),
                "amount": _float(row.get("Amount") or row.get("amount")),
                "price": _float(row.get("Price") or row.get("price")),
                "cost_basis": _float(row.get("Cost Basis") or row.get("cost_basis") or row.get("Invested Amount")),
                "acquisition_date": row.get("Date") or row.get("date"),
                "exchange": row.get("Exchange") or row.get("exchange") or broker.upper(),
                "lot_id": row.get("Position ID") or row.get("position_id"),
                "locked": _bool(row.get("Locked") or row.get("locked")),
                "underlying": row.get("Underlying") or row.get("underlying"),
            }
            rec["market_value"] = rec["amount"]
            parsed = _instrument_record(rec, account_id=account_id, broker=broker, default_currency=currency, raw_row=row, import_id=import_id, row_index=idx)
            for key in ("issuer", "instrument", "listing"):
                result[key + "s"][parsed[key][key + "_id"]] = parsed[key]
            result["lots"].append(parsed["lot"])
            result["transactions"].append(
                {
                    "transaction_id": _stable_row_id(f"etoro_open_{account_id}", row, idx),
                    "transaction_id_generated": True,
                    "account_id": account_id,
                    "listing_id": parsed["listing"]["listing_id"],
                    "symbol": symbol,
                    "type": "buy",
                    "trade_date": rec["acquisition_date"],
                    "quantity": rec["quantity"],
                    "price": rec["price"],
                    "amount": rec["amount"],
                    "currency": currency,
                    "commission": 0.0,
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "metadata": row,
                }
            )
        elif any(term in lower for term in ("deposit", "withdrawal", "dividend", "fee", "interest", "transfer")):
            type_map = {"deposit": "deposit", "withdrawal": "withdrawal", "dividend": "dividend", "fee": "fee", "interest": "interest", "transfer": "transfer"}
            tx_type = next(value for key, value in type_map.items() if key in lower)
            result["transactions"].append(
                {
                    "transaction_id": _stable_row_id(f"etoro_tx_{account_id}", row, idx),
                    "transaction_id_generated": True,
                    "account_id": account_id,
                    "listing_id": None,
                    "symbol": row.get("Symbol") or row.get("Details"),
                    "type": tx_type,
                    "trade_date": row.get("Date") or row.get("date"),
                    "quantity": None,
                    "price": None,
                    "amount": _float(row.get("Amount") or row.get("amount"), 0.0),
                    "currency": currency,
                    "commission": _float(row.get("Fee")) or 0.0,
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "metadata": row,
                }
            )
    # Cash Balance snapshot rows.
    for idx, row in enumerate(raw_rows):
        if "cash balance" in str(row.get("Type") or "").lower() or str(row.get("Type") or "").strip().lower() == "cash":
            currency = str(row.get("Currency") or base_currency).upper()
            result["cash_positions"].append(
                {
                    "cash_id": norm_id(f"{account_id}_{currency}"),
                    "account_id": account_id,
                    "currency": currency,
                    "settled_amount": _float(row.get("Amount"), 0.0),
                    "unsettled_amount": _float(row.get("Unsettled") or row.get("Unsettled Amount"), 0.0),
                    "reserved_amount": _float(row.get("Reserved") or row.get("Reserved Amount"), 0.0),
                    "locked_amount": _float(row.get("Locked"), 0.0),
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "metadata": row,
                }
            )
    # eToro may provide a summary row; extract broker total / cash if present.
    for idx, row in enumerate(raw_rows):
        if "total" in str(row.get("Type") or "").lower() or "cash" in str(row.get("Details") or "").lower():
            amount = _float(row.get("Amount"))
            if (
                amount is not None
                and "cash" in str(row.get("Details") or "").lower()
                and "cash balance" not in str(row.get("Type") or "").lower()
                and str(row.get("Type") or "").strip().lower() != "cash"
            ):
                result["cash_positions"].append(
                    {
                        "cash_id": norm_id(f"{account_id}_{str(row.get('Currency') or base_currency).upper()}"),
                        "account_id": account_id,
                        "currency": str(row.get("Currency") or base_currency).upper(),
                        "settled_amount": amount,
                        "unsettled_amount": 0.0,
                        "reserved_amount": 0.0,
                        "locked_amount": 0.0,
                        "source_batch_id": import_id,
                        "raw_row_index": idx,
                        "metadata": row,
                    }
                )
            elif amount is not None and "total" in str(row.get("Type") or "").lower():
                result["broker_totals"].append(
                    {
                        "account_id": account_id,
                        "as_of": row.get("Date"),
                        "currency": str(row.get("Currency") or base_currency).upper(),
                        "total_net_assets": amount,
                        "cash": None,
                        "positions_market_value": None,
                        "source_batch_id": import_id,
                        "raw_row_index": idx,
                        "metadata": row,
                    }
                )
    result["statement_date"] = _latest_date([row.get("Date") or row.get("date") for row in raw_rows])
    return result


def _parse_generic(_path: Path, _text: str, raw_rows: list[dict], *, broker: str, base_currency: str, import_id: str, account_id_override: str | None) -> dict:  # pylint: disable=too-many-branches,too-many-statements
    result = _empty_normalized(broker, account_id_override, base_currency, raw_rows, import_id)
    snapshot_types = {"position", "holding", "asset", "external_asset", "manual_asset", "cash", "cash_balance", "pending_order", "order", "broker_total"}
    snapshot_dates = []
    all_dates = []
    for idx, row in enumerate(raw_rows):
        row_type = str(row.get("row_type") or row.get("type") or "position").strip().lower()
        account_ref = str(row.get("account_ref") or row.get("account_id") or account_id_override or "MANUAL")
        row_date = row.get("statement_date") or row.get("as_of") or row.get("date") or row.get("position_date") or row.get("cash_date")
        if row_date:
            all_dates.append(row_date)
            if row_type in snapshot_types:
                snapshot_dates.append(row_date)
        # Record aliases/account declarations if present.
        if row.get("fx_currency") and row.get("fx_rate"):
            result["fx_rates"][str(row["fx_currency"]).upper()] = {"rate": _float(row["fx_rate"]), "as_of": row.get("fx_as_of") or row.get("date"), "source": row.get("source") or "manual/fx"}
        if row.get("account_name") or row.get("account_currency"):
            result["accounts"][account_ref] = {
                "account_id": account_ref,
                "broker": broker,
                "name": row.get("account_name") or account_ref,
                "base_currency": str(row.get("account_currency") or base_currency).upper(),
                "account_type": row.get("account_type") or "general",
                "metadata": row,
            }
        if row_type in {"position", "holding", "asset", "external_asset", "manual_asset"}:
            external_flag = str(row.get("external_asset") or "").lower() in {"1", "true", "yes"} or row_type == "external_asset" or str(row.get("source_kind") or "").lower() == "external_wallet"
            account_id = "external_wallet" if external_flag and not row.get("account_id") else account_ref
            rec = dict(row)
            rec["symbol"] = row.get("symbol") or row.get("ticker") or row.get("instrument") or row.get("name")
            rec["name"] = row.get("name") or row.get("description") or rec["symbol"]
            rec["asset_type"] = row.get("asset_class") or row.get("asset_type") or row.get("category") or "equity"
            rec["currency"] = row.get("currency") or row.get("account_currency") or base_currency
            rec["quantity"] = row.get("quantity") or row.get("units")
            rec["market_value"] = row.get("market_value") or row.get("value")
            rec["cost_basis"] = row.get("cost_basis") or row.get("cost")
            rec["price"] = row.get("price")
            rec["exchange"] = row.get("exchange") or broker.upper()
            rec["underlying"] = row.get("underlying_instrument_id") or row.get("underlying")
            rec["issuer_id"] = row.get("issuer_id") or row.get("issuer")
            rec["issuer_name"] = row.get("issuer_name") or row.get("issuer") or rec["name"]
            rec["sector"] = row.get("sector") or row.get("issuer_sector")
            rec["country"] = row.get("country") or row.get("issuer_country")
            rec["row_type"] = "position"
            external = str(row.get("external_asset") or "").lower() in {"1", "true", "yes"} or row_type == "external_asset" or str(row.get("source_kind") or "").lower() == "external_wallet"
            parsed = _instrument_record(
                rec,
                account_id=account_id,
                broker=broker,
                default_currency=base_currency,
                raw_row=row,
                import_id=import_id,
                row_index=idx,
                underlying=rec["underlying"],
                adr_ratio=_float(row.get("adr_ratio")),
                locked=_bool(row.get("locked")),
                restricted=_bool(row.get("restricted")),
                lot_id=row.get("lot_id"),
                external_asset=external,
                source_kind=str(row.get("source_kind") or ("external_wallet" if external else "manual_or_generic")),
            )
            for key in ("issuer", "instrument", "listing"):
                result[key + "s"][parsed[key][key + "_id"]] = parsed[key]
            result["lots"].append(parsed["lot"])
            if not account_id or account_id not in result["accounts"]:
                result["accounts"][account_id] = {
                    "account_id": account_id,
                    "broker": broker,
                    "name": row.get("account_name") or account_id,
                    "base_currency": str(row.get("account_currency") or base_currency).upper(),
                    "account_type": row.get("account_type") or ("external_wallet" if external else "general"),
                    "metadata": {},
                }
        elif row_type in {"transaction", "cash_transaction", "dividend", "fee", "deposit", "withdrawal", "interest", "withholding_tax", "buy", "sell", "transfer"}:
            tx_type = row_type if row_type not in {"transaction", "cash_transaction"} else str(row.get("transaction_type") or row.get("tx_type") or "cash_adjustment").lower()
            listing_id = norm_id(row.get("listing_id")) if row.get("listing_id") else None
            if not listing_id and row.get("symbol"):
                listing_id = norm_id(f"{str(row.get('exchange') or broker).upper()}_{row.get('symbol')}_{str(row.get('currency') or base_currency).upper()}")
            tx_ref = row.get("transaction_id")
            result["transactions"].append(
                {
                    "transaction_id": norm_id(tx_ref or _stable_row_id(f"tx_{account_ref}", row, idx)),
                    "transaction_id_generated": not tx_ref,
                    "account_id": account_ref,
                    "listing_id": listing_id,
                    "symbol": row.get("symbol"),
                    "type": tx_type,
                    "trade_date": row.get("date") or row.get("trade_date"),
                    "settlement_date": row.get("settlement_date"),
                    "quantity": _float(row.get("quantity") or row.get("units")),
                    "price": _float(row.get("price")),
                    "amount": _float(row.get("amount") or row.get("value"), 0.0),
                    "currency": str(row.get("currency") or base_currency).upper(),
                    "commission": _float(row.get("commission") or row.get("fee"), 0.0),
                    "withholding_tax": _float(row.get("withholding_tax"), 0.0),
                    "status": row.get("status") or "settled",
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "metadata": row,
                }
            )
        elif row_type in {"cash", "cash_balance"}:
            currency = str(row.get("currency") or base_currency).upper()
            result["cash_positions"].append(
                {
                    "cash_id": norm_id(row.get("cash_id") or f"{account_ref}_{currency}"),
                    "account_id": account_ref,
                    "currency": currency,
                    "settled_amount": _float(row.get("settled_amount") or row.get("settled"), 0.0),
                    "unsettled_amount": _float(row.get("unsettled_amount") or row.get("unsettled"), 0.0),
                    "reserved_amount": _float(row.get("reserved_amount") or row.get("reserved"), 0.0),
                    "locked_amount": _float(row.get("locked_amount") or row.get("locked"), 0.0),
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "metadata": row,
                }
            )
        elif row_type in {"pending_order", "order"}:
            result["pending_orders"].append(
                {
                    "order_id": norm_id(row.get("order_id") or _stable_row_id(f"order_{account_ref}", row, idx)),
                    "account_id": account_ref,
                    "symbol": row.get("symbol"),
                    "side": row.get("side"),
                    "quantity": _float(row.get("quantity")),
                    "reserved_cash": _float(row.get("reserved_cash"), 0.0),
                    "currency": str(row.get("currency") or base_currency).upper(),
                    "status": row.get("status") or "pending",
                    "locked": _bool(row.get("locked")),
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "metadata": row,
                }
            )
        elif row_type == "corporate_action":
            result["corporate_actions"].append(
                {
                    "action_id": norm_id(row.get("action_id") or _stable_row_id(f"ca_{account_ref}", row, idx)),
                    "type": str(row.get("action_type") or "other").lower(),
                    "listing_id": norm_id(row.get("listing_id")) if row.get("listing_id") else None,
                    "symbol": row.get("symbol"),
                    "effective_date": row.get("effective_date") or row.get("date"),
                    "ratio": _float(row.get("ratio")),
                    "new_symbol": row.get("new_symbol"),
                    "new_exchange": row.get("new_exchange"),
                    "terms": row,
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "source_kind": str(row.get("source_kind") or "generic"),
                    "reflected_in_statement": row.get("reflected_in_statement"),
                    "applied": False,
                }
            )
        elif row_type == "broker_total":
            result["broker_totals"].append(
                {
                    "account_id": account_ref,
                    "as_of": row.get("as_of") or row.get("date"),
                    "currency": str(row.get("currency") or base_currency).upper(),
                    "total_net_assets": _float(row.get("total_net_assets") or row.get("total")),
                    "cash": _float(row.get("cash")),
                    "positions_market_value": _float(row.get("positions_market_value")),
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "metadata": row,
                }
            )
        elif row_type in {"lookthrough", "lookthrough_holding", "fund_lookthrough"}:
            result["lookthrough_holdings"].append(
                {
                    "lookthrough_id": norm_id(row.get("lookthrough_id") or _stable_row_id(f"lt_{account_ref}", row, idx)),
                    "account_id": account_ref,
                    "fund_instrument_id": norm_id(row.get("fund_instrument_id") or row.get("fund_symbol")),
                    "underlying_instrument_id": norm_id(row.get("underlying_instrument_id") or row.get("underlying_symbol")),
                    "issuer_id": norm_id(row.get("issuer_id") or row.get("underlying_symbol")),
                    "sector": row.get("sector"),
                    "country": row.get("country"),
                    "currency": str(row.get("currency") or base_currency).upper(),
                    "exposure_value": _float(row.get("exposure_value") or row.get("market_value") or row.get("value")),
                    "weight": _float(row.get("weight")),
                    "counted_in_nav": False,
                    "source_batch_id": import_id,
                    "raw_row_index": idx,
                    "metadata": row,
                }
            )
        elif row_type in {"account", "fx_rate"}:
            continue
        else:
            result["issues"].append(
                {"severity": "warning", "type": "unknown_row_type", "message": f"row {idx + 2} has unsupported row_type {row_type!r}; preserved raw row only", "row_index": idx, "raw": row}
            )
    result["statement_date"] = _latest_date(snapshot_dates) or _latest_date(all_dates)
    return result


def read_statement_rows(path: Path) -> tuple[list[dict], str]:
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    suffix = path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(raw.decode("utf-8"))
        rows = payload if isinstance(payload, list) else payload.get("rows", payload.get("records", []))
        if not isinstance(rows, list):
            raise ValueError("JSON statement must be a list or object with rows/records")
        return [row if isinstance(row, dict) else {"value": row} for row in rows], sha
    text = raw.decode("utf-8-sig", errors="replace")
    if suffix in {".csv", ".txt"}:
        reader = csv.DictReader(io.StringIO(text))
        return [dict(row) for row in reader], sha
    raise ValueError(f"unsupported statement file type: {path.suffix}")


def parse_statement(
    path: Path,
    *,
    broker: str,
    base_currency: str = "EUR",
    account_id: str | None = None,
    import_id: str | None = None,
    statement_date: str | date | None = None,
    as_of: str | date | None = None,
) -> dict:
    """Parse a statement file into normalized import records + preserved raw rows."""
    broker = broker.lower().strip()
    raw_rows, sha = read_statement_rows(path)
    batch_id = import_id or norm_id(f"{broker}_{sha[:16]}_{account_id or 'auto'}")
    if broker == "ibkr":
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        parsed = _parse_ibkr_csv(path, text, broker=broker, base_currency=base_currency, import_id=batch_id, account_id_override=account_id)
    elif broker == "etoro":
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        parsed = _parse_etoro_csv(path, text, broker=broker, base_currency=base_currency, import_id=batch_id, account_id_override=account_id)
    else:
        parsed = _parse_generic(path, "", raw_rows, broker=broker, base_currency=base_currency, import_id=batch_id, account_id_override=account_id)
    content_date = parse_date_value(parsed.get("statement_date"))
    explicit_date = parse_date_value(statement_date)
    as_of_date = parse_date_value(as_of)
    if explicit_date:
        resolved_date, date_source = explicit_date, "explicit"
    elif content_date:
        resolved_date, date_source = content_date, "content"
    elif as_of_date:
        resolved_date, date_source = as_of_date, "as_of"
    else:
        resolved_date, date_source = parse_date_value(datetime.now(UTC)), "import_date"
    mode = "snapshot" if broker in {"ibkr", "etoro", "manual"} or any(parsed.get(key) for key in ("lots", "cash_positions", "pending_orders", "broker_totals")) else "transactions"
    parsed["import_id"] = batch_id
    parsed["source_file"] = path.name
    parsed["source_sha256"] = sha
    parsed["parser_version"] = PARSER_VERSION
    parsed["imported_at"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    parsed["row_count"] = len(raw_rows)
    parsed["import_mode"] = mode
    parsed["statement_date"] = resolved_date
    parsed["statement_date_source"] = date_source
    return parsed
