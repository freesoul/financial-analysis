# pylint: disable=line-too-long,duplicate-code,missing-function-docstring,too-many-lines
"""Canonical portfolio assembly, corporate actions, FX translation, exposures, reconciliation and validation."""

from __future__ import annotations

import copy
import json
from datetime import UTC, date, datetime
from pathlib import Path

from .importers import norm_id, parse_date_value

SCHEMA_VERSION = "7.0"
_TERMINAL_ORDER_STATUSES = {"filled", "cancelled", "canceled", "rejected"}


def new_portfolio(base_currency: str = "EUR", portfolio_id: str = "default") -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "portfolio_id": portfolio_id,
        "base_currency": base_currency.upper(),
        "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "updated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "imports": [],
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
        "snapshots": [],
        "fx_rates": {},
        "import_issues": [],
    }


def merge_fx_rates(portfolio: dict, rates: dict | None) -> None:
    if not rates:
        return
    target = portfolio.setdefault("fx_rates", {})
    for currency, value in rates.items():
        if isinstance(value, dict) and value.get("rate") is not None:
            target[str(currency).upper()] = value
        elif value is not None:
            target[str(currency).upper()] = {"rate": float(value), "as_of": None, "source": "supplied_fx_rates"}


def _is_pending_order_active(order: dict) -> bool:
    return str(order.get("status") or "pending").lower() not in _TERMINAL_ORDER_STATUSES


def _resolve_import_statement_date(imported: dict, *, statement_date=None, as_of=None) -> tuple[str, str]:
    explicit = parse_date_value(statement_date)
    if explicit:
        return explicit, "explicit"
    imported_date = parse_date_value(imported.get("statement_date"))
    source = imported.get("statement_date_source")
    if imported_date and source in {"explicit", "content", None}:
        return imported_date, source or "imported"
    as_of_date = parse_date_value(as_of)
    if as_of_date:
        return as_of_date, "as_of"
    if imported_date:
        return imported_date, source or "imported"
    fallback = parse_date_value(imported.get("imported_at")) or parse_date_value(datetime.now(UTC))
    return fallback, "import_date"


def _infer_import_mode(imported: dict) -> str:
    mode = str(imported.get("import_mode") or "").lower()
    if mode in {"snapshot", "transactions"}:
        return mode
    broker = str(imported.get("broker") or "").lower()
    if broker in {"ibkr", "etoro", "manual"}:
        return "snapshot"
    if any(imported.get(key) for key in ("lots", "cash_positions", "pending_orders", "broker_totals")):
        return "snapshot"
    return "transactions"


def _snapshot_sort_key(index: int, snapshot: dict) -> tuple[str, str, int]:
    return (
        parse_date_value(snapshot.get("statement_date")) or "",
        str(snapshot.get("imported_at") or ""),
        index,
    )


def _reflected_flag(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text == "":
        return default
    return text in {"1", "true", "yes", "y"}


def _transaction_fingerprint(tx: dict) -> tuple:
    fields = (
        "account_id",
        "type",
        "trade_date",
        "settlement_date",
        "listing_id",
        "symbol",
        "quantity",
        "price",
        "amount",
        "currency",
        "commission",
        "withholding_tax",
    )
    return tuple(tx.get(field) for field in fields)


def _merge_transactions(portfolio: dict, imported: dict, batch_id: str) -> None:
    transactions = portfolio.setdefault("transactions", [])
    seen_tx = {tx.get("transaction_id") for tx in transactions}
    prior_fingerprints = {_transaction_fingerprint(tx) for tx in transactions if tx.get("transaction_id_generated")}
    for tx in imported.get("transactions", []) or []:
        row = copy.deepcopy(tx)
        row.setdefault("source_batch_id", batch_id)
        tx_id = row.get("transaction_id")
        if tx_id in seen_tx:
            continue
        if row.get("transaction_id_generated") and _transaction_fingerprint(row) in prior_fingerprints:
            seen_tx.add(tx_id)
            continue
        seen_tx.add(tx_id)
        transactions.append(row)


def _merge_corporate_actions(portfolio: dict, imported: dict, *, batch_id: str, mode: str, statement_date: str) -> None:
    actions = portfolio.setdefault("corporate_actions", [])
    existing = {row.get("action_id"): row for row in actions}
    for idx, action in enumerate(imported.get("corporate_actions", []) or []):
        row = copy.deepcopy(action)
        row.setdefault("source_batch_id", batch_id)
        row["source_import_mode"] = mode
        row["source_statement_date"] = statement_date
        effective = parse_date_value(row.get("effective_date"))
        if mode == "snapshot":
            default_reflected = bool(effective and effective <= statement_date)
            reflected = _reflected_flag(row.get("reflected_in_statement"), default_reflected)
            row["reflected_in_statement"] = reflected
            row["reflected_in_snapshot"] = reflected
            if reflected:
                row["applied"] = True
                row["application_basis"] = "already_reflected_in_statement_snapshot"
        else:
            row["reflected_in_statement"] = False
            row["reflected_in_snapshot"] = False
        action_id = row.get("action_id") or norm_id(f"{batch_id}_ca_{idx}")
        row["action_id"] = action_id
        current = existing.get(action_id)
        if current is not None:
            if row.get("reflected_in_statement") and not current.get("reflected_in_statement"):
                current["reflected_in_statement"] = True
                current["reflected_in_snapshot"] = True
                current["applied"] = True
                current["application_basis"] = "already_reflected_in_statement_snapshot"
                current["source_statement_date"] = statement_date
                current["source_import_mode"] = mode
            continue
        existing[action_id] = row
        actions.append(row)


def _merge_lookthrough(portfolio: dict, imported: dict, batch_id: str) -> None:
    rows = portfolio.setdefault("lookthrough_holdings", [])
    existing_ids = {row.get("lookthrough_id") for row in rows}
    for raw in imported.get("lookthrough_holdings", []) or []:
        row = copy.deepcopy(raw)
        row.setdefault("source_batch_id", batch_id)
        ident = row.get("lookthrough_id")
        if ident in existing_ids:
            continue
        existing_ids.add(ident)
        rows.append(row)


def _snapshot_account_ids(imported: dict) -> list[str]:
    accounts = {str(aid) for aid in (imported.get("accounts") or {}) if aid}
    for key in ("lots", "cash_positions", "pending_orders", "broker_totals"):
        for row in imported.get(key, []) or []:
            aid = row.get("account_id")
            if aid:
                accounts.add(str(aid))
    return sorted(accounts)


def _account_snapshot_rows(imported: dict, account_id: str, batch_id: str) -> dict:
    def collect(key: str) -> list[dict]:
        rows = []
        for raw in imported.get(key, []) or []:
            if str(raw.get("account_id")) != str(account_id):
                continue
            row = copy.deepcopy(raw)
            row.setdefault("source_batch_id", batch_id)
            rows.append(row)
        return rows

    cash_deduped = {}
    for row in collect("cash_positions"):
        cash_deduped[(row.get("account_id"), str(row.get("currency") or "").upper())] = row
    return {
        "lots": collect("lots"),
        "cash_positions": list(cash_deduped.values()),
        "pending_orders": collect("pending_orders"),
        "broker_totals": collect("broker_totals"),
    }


def _replace_account_active(portfolio: dict, account_id: str, rows: dict) -> None:
    for key in ("lots", "cash_positions", "pending_orders", "broker_totals"):
        existing = [row for row in portfolio.get(key, []) if str(row.get("account_id")) != str(account_id)]
        incoming = copy.deepcopy(rows.get(key, []))
        if key == "pending_orders":
            incoming = [row for row in incoming if _is_pending_order_active(row)]
        portfolio[key] = existing + incoming


def _merge_snapshot(portfolio: dict, imported: dict, *, batch_id: str, statement_date: str, statement_date_source: str, imported_at: str) -> dict:
    snapshots = portfolio.setdefault("snapshots", [])
    latest = {}
    for idx, snapshot in enumerate(snapshots):
        aid = snapshot.get("account_id")
        key = _snapshot_sort_key(idx, snapshot)
        if aid not in latest or key > latest[aid][0]:
            latest[aid] = (key, snapshot)
    snapshot_ids = []
    updated_accounts = []
    stale_accounts = []
    for account_id in _snapshot_account_ids(imported):
        rows = _account_snapshot_rows(imported, account_id, batch_id)
        record = {
            "snapshot_id": norm_id(f"snapshot_{account_id}_{statement_date}_{batch_id}"),
            "import_id": batch_id,
            "account_id": account_id,
            "broker": imported.get("broker"),
            "import_mode": "snapshot",
            "statement_date": statement_date,
            "statement_date_source": statement_date_source,
            "imported_at": imported_at,
            "source_file": imported.get("source_file"),
            "source_sha256": imported.get("source_sha256"),
            "parser_version": imported.get("parser_version"),
            "raw_row_count": imported.get("row_count"),
            "raw_rows": copy.deepcopy(imported.get("raw_rows", [])),
            **rows,
        }
        new_index = len(snapshots)
        snapshots.append(record)
        new_key = _snapshot_sort_key(new_index, record)
        snapshot_ids.append(record["snapshot_id"])
        prior = latest.get(account_id)
        if prior is not None and new_key < prior[0]:
            stale_accounts.append(account_id)
            active_date = parse_date_value(prior[1].get("statement_date")) or prior[1].get("statement_date")
            portfolio.setdefault("import_issues", []).append(
                {
                    "severity": "info",
                    "type": "older_snapshot_preserved",
                    "message": (
                        f"Statement snapshot for account {account_id} dated {statement_date} is older than active snapshot dated {active_date}; "
                        "preserved in history without overriding active state"
                    ),
                    "account_id": account_id,
                    "statement_date": statement_date,
                    "active_statement_date": active_date,
                    "source_batch_id": batch_id,
                }
            )
            continue
        updated_accounts.append(account_id)
        _replace_account_active(portfolio, account_id, rows)
        latest[account_id] = (new_key, record)
    return {"snapshot_ids": snapshot_ids, "updated_accounts": updated_accounts, "stale_accounts": stale_accounts}


def merge_import(portfolio: dict, imported: dict, *, fx_rates: dict | None = None, statement_date=None, as_of=None) -> dict:
    """Merge one parsed statement into a portfolio document idempotently and retain raw provenance."""
    merge_fx_rates(portfolio, imported.get("fx_rates"))
    merge_fx_rates(portfolio, fx_rates)
    batch_id = imported["import_id"]
    imports = portfolio.setdefault("imports", [])
    if any(row.get("import_id") == batch_id for row in imports):
        return {"imported": False, "reason": "duplicate_import_batch", "import_id": batch_id}
    imported_at = imported.get("imported_at") or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    resolved_statement_date, date_source = _resolve_import_statement_date(imported, statement_date=statement_date, as_of=as_of)
    mode = _infer_import_mode(imported)
    portfolio.setdefault("import_issues", [])
    portfolio.setdefault("snapshots", [])
    imports.append(
        {
            "import_id": batch_id,
            "broker": imported.get("broker"),
            "source_file": imported.get("source_file"),
            "source_sha256": imported.get("source_sha256"),
            "parser_version": imported.get("parser_version"),
            "imported_at": imported_at,
            "statement_date": resolved_statement_date,
            "statement_date_source": date_source,
            "import_mode": mode,
            "row_count": imported.get("row_count"),
            "raw_rows": copy.deepcopy(imported.get("raw_rows", [])),
        }
    )
    portfolio["import_issues"].extend([{**issue, "source_batch_id": batch_id} for issue in imported.get("issues", [])])
    for key in ("accounts", "issuers", "instruments", "listings"):
        for ident, row in (imported.get(key) or {}).items():
            existing = portfolio.setdefault(key, {}).get(ident)
            if existing is None:
                portfolio[key][ident] = copy.deepcopy(row)
            else:
                # Merge missing metadata without overwriting stronger explicit identity fields.
                for field, value in row.items():
                    if value not in (None, "", [], {}) and existing.get(field) in (None, "", [], {}):
                        existing[field] = value
    _merge_transactions(portfolio, imported, batch_id)
    _merge_corporate_actions(portfolio, imported, batch_id=batch_id, mode=mode, statement_date=resolved_statement_date)
    _merge_lookthrough(portfolio, imported, batch_id)
    result = {
        "imported": True,
        "import_id": batch_id,
        "import_mode": mode,
        "statement_date": resolved_statement_date,
        "statement_date_source": date_source,
        "lots": len(imported.get("lots", [])),
        "transactions": len(imported.get("transactions", [])),
        "accounts": sorted((imported.get("accounts") or {}).keys()),
    }
    if mode == "snapshot":
        snapshot_summary = _merge_snapshot(
            portfolio,
            imported,
            batch_id=batch_id,
            statement_date=resolved_statement_date,
            statement_date_source=date_source,
            imported_at=imported_at,
        )
        result.update(snapshot_summary)
        result["active_state_updated"] = bool(snapshot_summary["updated_accounts"])
        result["stale"] = bool(snapshot_summary["stale_accounts"])
    else:
        result["active_state_updated"] = False
        result["stale"] = False
    portfolio["updated_at"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    return result

def load_portfolio(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_portfolio(portfolio: dict, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(portfolio, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _fx_rate(portfolio: dict, currency: str) -> tuple[float | None, dict | None]:
    base = str(portfolio.get("base_currency") or "EUR").upper()
    currency = str(currency or base).upper()
    if currency == base:
        return 1.0, {"rate": 1.0, "source": "base_currency"}
    raw = (portfolio.get("fx_rates") or {}).get(currency)
    if raw is None:
        return None, None
    if isinstance(raw, dict):
        rate = raw.get("rate")
        return (float(rate) if rate is not None else None), raw
    return float(raw), {"rate": float(raw), "source": "fx_rates"}


def _to_base(amount, currency: str, portfolio: dict, issues: list, context: str):
    if amount is None:
        return None
    rate, _source = _fx_rate(portfolio, currency)
    if rate is None:
        issues.append(
            {
                "severity": "error",
                "type": "missing_fx_rate",
                "message": f"No FX rate {currency}->{portfolio.get('base_currency')} for {context}; value excluded from base-currency totals.",
                "currency": currency,
            }
        )
        return None
    return float(amount) * rate


def _parse_date(value) -> date | None:
    if not value:
        return None
    text = str(value)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _corporate_action_reflected_in_lot(action: dict, lot: dict) -> bool:
    if action.get("source_import_mode") != "snapshot":
        return False
    effective = _parse_date(action.get("effective_date"))
    lot_statement_date = _parse_date(lot.get("_snapshot_statement_date"))
    if effective and lot_statement_date:
        return lot_statement_date >= effective
    return bool(action.get("reflected_in_statement"))


def _apply_corporate_actions(portfolio: dict, lots: list[dict], as_of: date | None, issues: list) -> tuple[list[dict], list[dict]]:
    applied = []
    current = copy.deepcopy(lots)
    actions = sorted((copy.deepcopy(row) for row in portfolio.get("corporate_actions", [])), key=lambda row: str(row.get("effective_date") or ""))
    for action in actions:
        eff = _parse_date(action.get("effective_date"))
        if as_of and eff and eff > as_of:
            continue
        atype = str(action.get("type") or "").lower()
        target_listing = action.get("listing_id")
        target_symbol = str(action.get("symbol") or action.get("new_symbol") or "").upper()
        matched = []
        for lot in current:
            listing = portfolio["listings"].get(lot.get("listing_id"), {})
            instrument = portfolio["instruments"].get(lot.get("instrument_id"), {})
            if (target_listing and lot.get("listing_id") == target_listing) or (
                target_symbol and (str(listing.get("ticker") or "").upper() == target_symbol or norm_id(instrument.get("name") or "") == norm_id(target_symbol))
            ):
                matched.append(lot)
        if not matched:
            issues.append(
                {
                    "severity": "warning",
                    "type": "corporate_action_no_holding_match",
                    "message": f"Corporate action {action.get('action_id')} ({atype}) did not match any holding",
                    "action_id": action.get("action_id"),
                }
            )
            continue
        actionable = [lot for lot in matched if not _corporate_action_reflected_in_lot(action, lot)]
        if not actionable:
            action["applied"] = True
            action["application_basis"] = "reflected_in_imported_statement_snapshot"
            continue
        matched = actionable
        ratio = action.get("ratio")
        if atype in {"split", "reverse_split"}:
            if not ratio or float(ratio) <= 0:
                issues.append({"severity": "error", "type": "invalid_split_ratio", "message": f"Split action {action.get('action_id')} has invalid ratio", "action_id": action.get("action_id")})
                continue
            split_ratio = float(ratio)
            for lot in matched:
                before_qty, before_cost, _before_price, before_value = lot["quantity"], lot["cost_basis"], lot["market_price"], lot["market_value"]
                lot["quantity"] = lot["quantity"] * split_ratio
                if lot.get("market_price") is not None:
                    lot["market_price"] = lot["market_price"] / split_ratio
                # total cost basis and total market value unchanged by a split
                lot.setdefault("corporate_action_history", []).append(
                    {
                        "action_id": action.get("action_id"),
                        "type": atype,
                        "ratio": split_ratio,
                        "before_quantity": before_qty,
                        "after_quantity": lot["quantity"],
                        "cost_basis_before": before_cost,
                        "market_value_before": before_value,
                    }
                )
            action["applied"] = True
            applied.append({"action_id": action.get("action_id"), "type": atype, "ratio": split_ratio, "affected_lots": [lot["lot_id"] for lot in matched]})
        elif atype in {"ticker_change", "merger"}:
            new_symbol = action.get("new_symbol")
            new_exchange = action.get("new_exchange")
            if not new_symbol:
                issues.append(
                    {
                        "severity": "warning",
                        "type": "ticker_action_missing_new_symbol",
                        "message": f"Action {action.get('action_id')} lacks new symbol; flagged for manual review",
                        "action_id": action.get("action_id"),
                    }
                )
                continue
            for lot in matched:
                old_listing = lot.get("listing_id")
                old_listing_row = portfolio["listings"].get(old_listing, {})
                currency = old_listing_row.get("currency") or lot.get("currency")
                new_listing_id = norm_id(f"{new_exchange or old_listing_row.get('exchange') or 'UNKNOWN'}_{new_symbol}_{currency}")
                portfolio["listings"].setdefault(
                    new_listing_id, {**old_listing_row, "listing_id": new_listing_id, "ticker": new_symbol, "exchange": new_exchange or old_listing_row.get("exchange"), "currency": currency}
                )
                lot["listing_id"] = new_listing_id
                lot.setdefault("corporate_action_history", []).append(
                    {"action_id": action.get("action_id"), "type": atype, "old_listing_id": old_listing, "new_listing_id": new_listing_id, "old_symbol": target_symbol, "new_symbol": new_symbol}
                )
            action["applied"] = True
            applied.append({"action_id": action.get("action_id"), "type": atype, "new_symbol": new_symbol, "affected_lots": [lot["lot_id"] for lot in matched]})
        else:
            issues.append(
                {
                    "severity": "warning",
                    "type": "corporate_action_manual_review",
                    "message": f"Corporate action {action.get('action_id')} type {atype!r} requires manual review and was not auto-applied",
                    "action_id": action.get("action_id"),
                }
            )
    return current, applied


def load_analysis_results(paths: list[Path] | None) -> dict:
    """Load existing company analysis results for optional enrichment; no valuation completeness required."""
    lookup = {}
    for path in paths or []:
        p = Path(path)
        if not p.exists():
            continue
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        items = []
        if isinstance(payload, dict) and isinstance(payload.get("results"), list):
            items = payload["results"]
        elif isinstance(payload, dict) and isinstance(payload.get("companies"), dict):
            for company in payload["companies"].values():
                items.append(company)
        elif isinstance(payload, dict) and payload.get("ticker"):
            items.append(payload)
        for item in items:
            if not isinstance(item, dict):
                continue
            identity = item.get("identity") or {}
            profile = item.get("profile") or {}
            market = item.get("market") or {}
            ticker = str(item.get("ticker") or identity.get("ticker") or profile.get("ticker") or item.get("ticker") or "").upper()
            company_id = item.get("company_id") or profile.get("company_id") or identity.get("ticker") or ticker.lower()
            valuation = item.get("valuation") or {}
            eligibility = item.get("eligibility") or {}
            key = ticker or str(company_id).upper()
            record = {
                "ticker": key,
                "company_id": norm_id(company_id),
                "name": identity.get("name") or profile.get("name") or item.get("company_name"),
                "price": market.get("price") or profile.get("price"),
                "price_currency": market.get("price_currency") or profile.get("price_currency") or profile.get("valuation_currency"),
                "sector": market.get("sector") or profile.get("sector") or item.get("sector"),
                "country": market.get("country") or profile.get("country") or item.get("country"),
                "base_value_per_share": valuation.get("base_value_per_share") if valuation else item.get("base_value_per_share"),
                "valuation_available": eligibility.get("valuation_available", valuation.get("base_value_per_share") is not None if valuation else None),
                "research_available": eligibility.get("research_available", True),
                "conditional_valuation": eligibility.get("conditional_valuation"),
                "eligible_for_portfolio_risk_analysis": eligibility.get("eligible_for_portfolio_risk_analysis"),
                "eligible_for_valuation_driven_allocation": eligibility.get("eligible_for_valuation_driven_allocation"),
                "manual_review_required": eligibility.get("manual_review_required"),
                "confidence": (item.get("confidence") or {}).get("confidence_label"),
                "source_file": str(p),
                "as_of": item.get("as_of"),
            }
            lookup[key] = record
            lookup[norm_id(company_id).upper()] = record
            if ticker:
                lookup[norm_id(ticker).upper()] = record
    return lookup


def _match_analysis(portfolio: dict, lot: dict, analysis: dict) -> dict | None:
    if not analysis:
        return None
    listing = portfolio["listings"].get(lot.get("listing_id"), {})
    issuer = portfolio["issuers"].get(lot.get("issuer_id"), {})
    candidates = {str(listing.get("ticker") or "").upper(), str(lot.get("issuer_id") or "").upper()}
    for tick in issuer.get("tickers", []) or []:
        candidates.add(str(tick).upper())
    for key in candidates:
        if not key:
            continue
        for candidate in (key, norm_id(key).upper(), key.replace(" ", "").replace("-", "_")):
            if candidate in analysis:
                return analysis[candidate]
    return None


def _state_as_of(portfolio: dict, as_of: date) -> dict:
    snapshots = portfolio.get("snapshots") or []
    if not snapshots:
        return {
            "lots": copy.deepcopy(portfolio.get("lots", [])),
            "cash_positions": copy.deepcopy(portfolio.get("cash_positions", [])),
            "pending_orders": copy.deepcopy(portfolio.get("pending_orders", [])),
            "broker_totals": copy.deepcopy(portfolio.get("broker_totals", [])),
        }
    as_of_text = as_of.isoformat()
    grouped = {}
    for idx, snapshot in enumerate(snapshots):
        grouped.setdefault(snapshot.get("account_id"), []).append((idx, snapshot))
    covered = set(grouped)
    selected = {}
    for account_id, entries in grouped.items():
        candidates = []
        for idx, snapshot in entries:
            snapshot_date = parse_date_value(snapshot.get("statement_date"))
            if not snapshot_date or snapshot_date <= as_of_text:
                candidates.append((_snapshot_sort_key(idx, snapshot), snapshot))
        if candidates:
            candidates.sort(key=lambda item: item[0])
            selected[account_id] = candidates[-1][1]
    state = {"lots": [], "cash_positions": [], "pending_orders": [], "broker_totals": []}
    for snapshot in selected.values():
        snapshot_date = parse_date_value(snapshot.get("statement_date"))
        for raw in snapshot.get("lots", []) or []:
            row = copy.deepcopy(raw)
            row["_snapshot_statement_date"] = snapshot_date
            row["_snapshot_id"] = snapshot.get("snapshot_id")
            state["lots"].append(row)
        for key in ("cash_positions", "pending_orders", "broker_totals"):
            for raw in snapshot.get(key, []) or []:
                row = copy.deepcopy(raw)
                if key == "broker_totals":
                    row["_snapshot_statement_date"] = snapshot_date
                state[key].append(row)
    for key in ("lots", "cash_positions", "pending_orders", "broker_totals"):
        for raw in portfolio.get(key, []) or []:
            if raw.get("account_id") not in covered:
                state[key].append(copy.deepcopy(raw))
    return state


def _dedupe_cash_positions(rows: list[dict]) -> list[dict]:
    keyed = {}
    for row in rows:
        keyed[(row.get("account_id"), str(row.get("currency") or "").upper())] = row
    return list(keyed.values())


def _latest_pending_orders(rows: list[dict]) -> list[dict]:
    keyed = {}
    for idx, row in enumerate(rows):
        key = row.get("order_id") or ("__row__", idx)
        keyed[key] = row
    return [row for row in keyed.values() if _is_pending_order_active(row)]


def _latest_broker_totals(rows: list[dict], as_of: date) -> list[dict]:
    as_of_text = as_of.isoformat()
    latest = {}
    for idx, row in enumerate(rows):
        row_date = parse_date_value(row.get("as_of")) or parse_date_value(row.get("_snapshot_statement_date"))
        if row_date and row_date > as_of_text:
            continue
        aid = row.get("account_id")
        key = (row_date or "", idx)
        if aid not in latest or key >= latest[aid][0]:
            latest[aid] = (key, row)
    return [row for _, row in sorted(latest.values(), key=lambda item: str(item[1].get("account_id")))]


def compute_portfolio(portfolio: dict, *, as_of: date | None = None, analysis_results: dict | None = None, tolerance: float = 1.0, include_lookthrough: bool = False) -> dict:  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    """Compute read-only inventory totals, exposures, reconciliation and validation issues."""
    as_of = as_of or datetime.now(UTC).date()
    issues = list(portfolio.get("import_issues", []))
    base_currency = portfolio.get("base_currency", "EUR")
    state = _state_as_of(portfolio, as_of)
    pending_orders = _latest_pending_orders(state["pending_orders"])
    cash_positions = _dedupe_cash_positions(state["cash_positions"])
    broker_totals = _latest_broker_totals(state["broker_totals"], as_of)
    lots, applied_actions = _apply_corporate_actions(portfolio, state["lots"], as_of, issues)
    analysis_results = analysis_results or {}
    positions = []
    for lot in lots:
        instrument = portfolio["instruments"].get(lot.get("instrument_id"), {})
        issuer_id = instrument.get("issuer_id") or lot.get("issuer_id")
        issuer = portfolio["issuers"].get(issuer_id, {})
        listing = portfolio["listings"].get(lot.get("listing_id"), {})
        analysis = _match_analysis(portfolio, lot, analysis_results)
        qty = float(lot.get("quantity") or 0.0)
        currency = str(lot.get("market_value_currency") or lot.get("currency") or listing.get("currency") or instrument.get("currency") or base_currency).upper()
        price = lot.get("market_price")
        market_value = lot.get("market_value")
        valuation_basis = "statement_market_value" if market_value is not None else ("statement_price" if price is not None else None)
        if (market_value is None or price is None) and analysis and analysis.get("price") is not None:
            if price is None:
                price = float(analysis["price"])
            if market_value is None:
                market_value = price * qty
            valuation_basis = "analysis_market_price_fallback"
        if market_value is None and price is not None:
            market_value = price * qty
        if market_value is None and lot.get("cost_basis") is not None:
            market_value = lot.get("cost_basis")
            valuation_basis = "cost_basis_fallback"
            issues.append(
                {
                    "severity": "warning",
                    "type": "missing_market_price_cost_fallback",
                    "message": f"Lot {lot.get('lot_id')} missing price/value; cost basis used for inventory value.",
                    "lot_id": lot.get("lot_id"),
                }
            )
        if market_value is None:
            valuation_basis = "missing"
            issues.append(
                {
                    "severity": "error",
                    "type": "missing_position_value",
                    "message": f"Lot {lot.get('lot_id')} has no price, market value or cost basis; excluded from base-currency totals.",
                    "lot_id": lot.get("lot_id"),
                }
            )
        mv_base = _to_base(market_value, currency, portfolio, issues, f"lot {lot.get('lot_id')} market value")
        cost_base = _to_base(lot.get("cost_basis"), str(lot.get("cost_currency") or currency), portfolio, issues, f"lot {lot.get('lot_id')} cost basis")
        sector = issuer.get("sector") or instrument.get("sector") or (analysis or {}).get("sector") or "Unknown"
        country = issuer.get("country") or instrument.get("country") or (analysis or {}).get("country") or "Unknown"
        asset_class = instrument.get("asset_class") or "other"
        locked = bool(lot.get("locked"))
        restricted = bool(lot.get("restricted"))
        nontradable = bool(lot.get("nontradable") or locked or restricted or instrument.get("tradable") is False or listing.get("tradable") is False)
        positions.append(
            {
                "lot_id": lot.get("lot_id"),
                "account_id": lot.get("account_id"),
                "listing_id": lot.get("listing_id"),
                "instrument_id": lot.get("instrument_id"),
                "issuer_id": issuer_id,
                "issuer_name": issuer.get("name") or issuer_id,
                "symbol": listing.get("ticker") or instrument.get("name"),
                "exchange": listing.get("exchange"),
                "name": instrument.get("name") or listing.get("ticker"),
                "asset_class": asset_class,
                "instrument_type": instrument.get("instrument_type"),
                "currency": currency,
                "quantity": qty,
                "market_price": price,
                "market_value_local": market_value,
                "market_value_base": mv_base,
                "cost_basis_base": cost_base,
                "unrealized_pnl_base": (mv_base - cost_base) if mv_base is not None and cost_base is not None else None,
                "valuation_basis": valuation_basis,
                "locked": locked,
                "restricted": restricted,
                "nontradable": nontradable,
                "external_asset": bool(lot.get("external_asset")),
                "sector": sector,
                "country": country,
                "adr_ratio": listing.get("adr_ratio"),
                "acquisition_date": lot.get("acquisition_date"),
                "analysis": {
                    "status": "linked" if analysis else "not_available",
                    "valuation_available": analysis.get("valuation_available") if analysis else None,
                    "base_value_per_share": analysis.get("base_value_per_share") if analysis else None,
                    "research_available": analysis.get("research_available") if analysis else None,
                    "conditional_valuation": analysis.get("conditional_valuation") if analysis else None,
                    "eligible_for_portfolio_risk_analysis": analysis.get("eligible_for_portfolio_risk_analysis") if analysis else None,
                    "eligible_for_valuation_driven_allocation": analysis.get("eligible_for_valuation_driven_allocation") if analysis else None,
                    "manual_review_required": analysis.get("manual_review_required") if analysis else None,
                    "confidence": analysis.get("confidence") if analysis else None,
                    "as_of": analysis.get("as_of") if analysis else None,
                }
                if analysis
                else {"status": "not_available"},
                "corporate_action_history": lot.get("corporate_action_history", []),
                "source_batch_id": lot.get("source_batch_id"),
            }
        )
    # Cash and reserved amounts.
    cash_rows = []
    order_reserved = {}
    for order in pending_orders:
        if str(order.get("status") or "pending").lower() not in {"filled", "cancelled", "canceled", "rejected"}:
            key = (order.get("account_id"), str(order.get("currency") or base_currency).upper())
            order_reserved[key] = order_reserved.get(key, 0.0) + float(order.get("reserved_cash") or 0.0)
    cash_by_key = {}
    for cash in cash_positions:
        key = (cash.get("account_id"), str(cash.get("currency") or base_currency).upper())
        cash_by_key[key] = cash
    for key, cash in cash_by_key.items():
        currency = key[1]
        settled = float(cash.get("settled_amount") or 0.0)
        unsettled = float(cash.get("unsettled_amount") or 0.0)
        reserved_cash = float(cash.get("reserved_amount") or 0.0)
        locked = float(cash.get("locked_amount") or 0.0)
        reserved = reserved_cash if reserved_cash > 0 else min(settled, order_reserved.get(key, 0.0))
        available_local = settled - reserved - locked
        cash_rows.append(
            {
                "cash_id": cash.get("cash_id"),
                "account_id": key[0],
                "currency": currency,
                "settled_amount": settled,
                "unsettled_amount": unsettled,
                "reserved_amount": reserved,
                "locked_amount": locked,
                "available_amount": available_local,
                "settled_base": _to_base(settled, currency, portfolio, issues, f"cash/account {key[0]}"),
                "unsettled_base": _to_base(unsettled, currency, portfolio, issues, f"cash/account {key[0]}"),
                "reserved_base": _to_base(reserved, currency, portfolio, issues, f"cash/account {key[0]}"),
                "locked_base": _to_base(locked, currency, portfolio, issues, f"cash/account {key[0]}"),
                "available_base": _to_base(available_local, currency, portfolio, issues, f"cash/account {key[0]}"),
                "source_batch_id": cash.get("source_batch_id"),
            }
        )
    for key, reserved_amount in order_reserved.items():
        if key not in cash_by_key:
            issues.append(
                {
                    "severity": "warning",
                    "type": "pending_order_reserved_cash_without_cash_balance",
                    "message": f"Pending order reserved cash {reserved_amount} {key[1]} for account {key[0]} has no cash position; not added to cash but reserved amount is reported.",
                    "account_id": key[0],
                    "currency": key[1],
                }
            )

    def _sum(rows, field):
        return sum(float(row.get(field) or 0.0) for row in rows)

    invested_value = _sum([p for p in positions if p["market_value_base"] is not None], "market_value_base")
    liquid_positions = _sum([p for p in positions if p["market_value_base"] is not None and not p["nontradable"]], "market_value_base")
    locked_positions = invested_value - liquid_positions
    settled_cash = _sum([r for r in cash_rows if r["settled_base"] is not None], "settled_base")
    unsettled_cash = _sum([r for r in cash_rows if r["unsettled_base"] is not None], "unsettled_base")
    reserved_cash = _sum([r for r in cash_rows if r["reserved_base"] is not None], "reserved_base")
    locked_cash = _sum([r for r in cash_rows if r["locked_base"] is not None], "locked_base")
    available_cash = _sum([r for r in cash_rows if r["available_base"] is not None], "available_base")
    total_cash = settled_cash + unsettled_cash
    total_net_assets = invested_value + total_cash
    liquid_value = liquid_positions + available_cash
    illiquid_value = total_net_assets - liquid_value
    # Account breakdown.
    accounts_summary = {}
    account_ids = set(portfolio.get("accounts", {}).keys()) | {p["account_id"] for p in positions} | {r["account_id"] for r in cash_rows}
    for aid in sorted(account_ids):
        acct = portfolio.get("accounts", {}).get(aid, {})
        apos = [p for p in positions if p["account_id"] == aid and p["market_value_base"] is not None]
        acash = [r for r in cash_rows if r["account_id"] == aid]
        invested = _sum(apos, "market_value_base")
        cash_settled = _sum([r for r in acash if r.get("settled_base") is not None], "settled_base")
        cash_unsettled = _sum([r for r in acash if r.get("unsettled_base") is not None], "unsettled_base")
        cash_reserved = _sum([r for r in acash if r.get("reserved_base") is not None], "reserved_base")
        accounts_summary[aid] = {
            "account_id": aid,
            "broker": acct.get("broker") or (portfolio["imports"][0]["broker"] if portfolio.get("imports") else None),
            "name": acct.get("name") or aid,
            "account_type": acct.get("account_type") or "general",
            "currency": acct.get("base_currency") or base_currency,
            "positions_count": len(apos),
            "invested_value": invested,
            "liquid_positions_value": _sum([p for p in apos if not p["nontradable"]], "market_value_base"),
            "settled_cash": cash_settled,
            "unsettled_cash": cash_unsettled,
            "reserved_cash": cash_reserved,
            "available_cash": _sum([r for r in acash if r.get("available_base") is not None], "available_base"),
            "total_cash": cash_settled + cash_unsettled,
            "total_net_assets": invested + cash_settled + cash_unsettled,
        }

    # Breakdowns helper.
    def _breakdown(rows, key_field, value_field="market_value_base"):
        result = {}
        for row in rows:
            value = row.get(value_field)
            if value is None:
                continue
            key = str(row.get(key_field) or "Unknown")
            bucket = result.setdefault(key, {"value": 0.0, "count": 0})
            bucket["value"] += float(value)
            bucket["count"] += 1
        for bucket in result.values():
            bucket["weight_pct"] = (bucket["value"] / total_net_assets * 100.0) if total_net_assets else 0.0
        return dict(sorted(result.items(), key=lambda item: abs(item[1]["value"]), reverse=True))

    asset_rows = [
        *positions,
        *[{"asset_class": "cash", "market_value_base": r["settled_base"] + r["unsettled_base"] if r["settled_base"] is not None and r["unsettled_base"] is not None else None} for r in cash_rows],
    ]
    asset_classes = _breakdown(asset_rows, "asset_class")
    currency_rows = [
        *positions,
        *[{"currency": r["currency"], "market_value_base": r["settled_base"] + r["unsettled_base"] if r["settled_base"] is not None and r["unsettled_base"] is not None else None} for r in cash_rows],
    ]
    currency_exposure = _breakdown(currency_rows, "currency")
    sector_exposure = _breakdown([p for p in positions if not p["external_asset"]], "sector")
    geography_exposure = _breakdown([p for p in positions if not p["external_asset"]], "country")
    issuer_detail = {}
    for p in positions:
        if p["external_asset"] or p["market_value_base"] is None:
            continue
        row = issuer_detail.setdefault(p["issuer_id"], {"issuer_id": p["issuer_id"], "issuer_name": p["issuer_name"], "value": 0.0, "listing_ids": set(), "lots": []})
        row["value"] += float(p["market_value_base"])
        row["listing_ids"].add(p["listing_id"])
        row["lots"].append(p["lot_id"])
    for row in issuer_detail.values():
        row["listing_ids"] = sorted(row["listing_ids"])
        row["weight_pct"] = (row["value"] / total_net_assets * 100.0) if total_net_assets else 0.0
        row["weight_of_invested_pct"] = (row["value"] / invested_value * 100.0) if invested_value else 0.0
    issuer_concentration = sorted(issuer_detail.values(), key=lambda row: row["value"], reverse=True)
    # Fund look-through: exposure only, never added to NAV.
    lookthrough_rows = []
    for row in portfolio.get("lookthrough_holdings", []):
        value_base = _to_base(row.get("exposure_value"), row.get("currency") or base_currency, portfolio, issues, f"lookthrough {row.get('lookthrough_id')}")
        lookthrough_rows.append({**row, "exposure_value_base": value_base, "weight_of_nav_pct": (value_base / total_net_assets * 100.0) if value_base is not None and total_net_assets else None})
    # Reconciliation against broker statement totals.
    reconciliations = []
    for total in broker_totals:
        aid = total.get("account_id")
        computed_total = accounts_summary.get(aid, {}).get("total_net_assets")
        broker_total_base = _to_base(total.get("total_net_assets"), total.get("currency") or base_currency, portfolio, issues, f"broker total account {aid}")
        difference = (computed_total - broker_total_base) if computed_total is not None and broker_total_base is not None else None
        threshold = max(tolerance, abs(broker_total_base or 0.0) * 0.005)
        status = "missing_computed_or_broker_total" if difference is None else ("pass" if abs(difference) <= threshold else "discrepancy")
        if status == "discrepancy":
            issues.append(
                {
                    "severity": "error",
                    "type": "broker_reconciliation_discrepancy",
                    "message": f"Account {aid} computed total {computed_total} vs broker total {broker_total_base} ({total.get('currency')}); difference {difference}",
                    "account_id": aid,
                    "difference_base": difference,
                }
            )
        reconciliations.append(
            {
                "account_id": aid,
                "as_of": total.get("as_of"),
                "currency": total.get("currency"),
                "broker_total_net_assets": total.get("total_net_assets"),
                "broker_total_base": broker_total_base,
                "computed_total_base": computed_total,
                "difference_base": difference,
                "tolerance_base": threshold,
                "status": status,
                "source_batch_id": total.get("source_batch_id"),
            }
        )
    # Validation and data quality.
    duplicate_lot_ids = []
    seen_ids = set()
    for lot in state["lots"]:
        if lot.get("lot_id") in seen_ids:
            duplicate_lot_ids.append(lot.get("lot_id"))
        seen_ids.add(lot.get("lot_id"))
    if duplicate_lot_ids:
        issues.append({"severity": "error", "type": "duplicate_lot_ids", "message": f"Duplicate canonical lot IDs: {sorted(set(duplicate_lot_ids))}", "lot_ids": sorted(set(duplicate_lot_ids))})
    missing_identity = [p["lot_id"] for p in positions if not p.get("issuer_id") or not p.get("instrument_id") or not p.get("listing_id")]
    if missing_identity:
        issues.append({"severity": "warning", "type": "missing_identity_fields", "message": f"Positions missing issuer/instrument/listing identity: {missing_identity}", "lot_ids": missing_identity})
    missing_isin = [p["lot_id"] for p in positions if p["asset_class"] in {"equity", "fund", "bond"} and not portfolio["instruments"].get(p["instrument_id"], {}).get("isin")]
    if missing_isin:
        issues.append({"severity": "info", "type": "missing_isin", "message": f"{len(missing_isin)} listed/fund/bond positions lack ISIN", "lot_ids": missing_isin})
    not_analyzed = sorted({p["symbol"] for p in positions if not p["external_asset"] and p["analysis"].get("status") != "linked"})
    if not_analyzed:
        issues.append(
            {
                "severity": "info",
                "type": "analysis_not_available",
                "message": f"Company analysis not linked for {len(not_analyzed)} tickers (not required for inventory): {not_analyzed}",
                "tickers": not_analyzed,
            }
        )
    applied_ids = {row["action_id"] for row in applied_actions}
    unapplied_actions = [row.get("action_id") for row in portfolio.get("corporate_actions", []) if not row.get("applied") and row.get("action_id") not in applied_ids]
    if unapplied_actions:
        issues.append(
            {
                "severity": "warning",
                "type": "corporate_actions_requiring_review",
                "message": f"Corporate actions not auto-applied or requiring manual review: {unapplied_actions}",
                "action_ids": unapplied_actions,
            }
        )
    data_quality = {
        "status": "error" if any(issue.get("severity") == "error" for issue in issues) else ("warning" if any(issue.get("severity") == "warning" for issue in issues) else "ok"),
        "errors": [issue for issue in issues if issue.get("severity") == "error"],
        "warnings": [issue for issue in issues if issue.get("severity") == "warning"],
        "info": [issue for issue in issues if issue.get("severity") == "info"],
        "missing_information": {
            "missing_fx": [issue for issue in issues if issue.get("type") == "missing_fx_rate"],
            "missing_prices": [issue for issue in issues if issue.get("type") in {"missing_market_price_cost_fallback", "missing_position_value"}],
            "missing_identity": missing_identity,
            "missing_isin": missing_isin,
            "unavailable_analysis_tickers": not_analyzed,
            "missing_broker_totals_accounts": sorted({aid for aid in accounts_summary if not any(rec["account_id"] == aid for rec in reconciliations)}),
        },
        "imports": [
            {
                "import_id": row.get("import_id"),
                "broker": row.get("broker"),
                "source_file": row.get("source_file"),
                "source_sha256": row.get("source_sha256"),
                "row_count": row.get("row_count"),
                "imported_at": row.get("imported_at"),
                "statement_date": row.get("statement_date"),
                "import_mode": row.get("import_mode"),
            }
            for row in portfolio.get("imports", [])
        ],
        "raw_rows_preserved": sum(int(row.get("row_count") or 0) for row in portfolio.get("imports", [])),
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "portfolio_id": portfolio.get("portfolio_id"),
        "as_of": as_of.isoformat(),
        "base_currency": base_currency,
        "totals": {
            "invested_value": invested_value,
            "liquid_positions_value": liquid_positions,
            "locked_or_restricted_positions_value": locked_positions,
            "settled_cash": settled_cash,
            "unsettled_cash": unsettled_cash,
            "reserved_cash": reserved_cash,
            "locked_cash": locked_cash,
            "available_cash": available_cash,
            "total_cash": total_cash,
            "liquid_value": liquid_value,
            "illiquid_or_restricted_value": illiquid_value,
            "total_net_assets": total_net_assets,
            "definitions": {
                "invested_value": "Market value in base currency of all non-cash positions/lots including external/physical assets and locked positions.",
                "liquid_positions_value": "Market value of non-cash positions that are not locked/restricted/nontradable.",
                "available_cash": "Settled cash minus reserved cash (pending orders) minus locked cash, converted to base currency.",
                "total_cash": "Settled + unsettled cash including reserved and locked cash; reserved/locked cash is not spendable but is part of net assets.",
                "liquid_value": "Liquid non-cash positions + available cash.",
                "illiquid_or_restricted_value": "Total net assets minus liquid value (locked/restricted positions, reserved/locked cash, unsettled cash).",
                "total_net_assets": "Invested value (all non-cash positions) + total cash; fund-lookthrough rows are excluded to avoid double counting.",
            },
        },
        "positions": positions,
        "cash_positions": cash_rows,
        "pending_orders": pending_orders,
        "applied_corporate_actions": applied_actions,
        "accounts": accounts_summary,
        "asset_classes": asset_classes,
        "currency_exposure": currency_exposure,
        "sector_exposure": sector_exposure,
        "geography_exposure": geography_exposure,
        "issuer_concentration": issuer_concentration,
        "lookthrough_exposure": {
            "included_in_nav": False,
            "include_lookthrough_requested": include_lookthrough,
            "rows": lookthrough_rows,
            "note": "Look-through holdings are exposure-only and never added to NAV; fund positions are counted once in NAV.",
        },
        "broker_reconciliation": {
            "status": "pass" if all(row["status"] == "pass" for row in reconciliations) and reconciliations else ("no_broker_totals" if not reconciliations else "discrepancy"),
            "accounts": reconciliations,
        },
        "eligibility_summary": {
            "positions_with_analysis": sum(1 for p in positions if p["analysis"].get("status") == "linked"),
            "positions_without_analysis": sum(1 for p in positions if p["analysis"].get("status") != "linked"),
            "valuation_available_tickers": sorted({p["symbol"] for p in positions if p["analysis"].get("valuation_available")}),
            "research_only_tickers": sorted({p["symbol"] for p in positions if p["analysis"].get("status") == "linked" and not p["analysis"].get("valuation_available")}),
            "manual_review_tickers": sorted({p["symbol"] for p in positions if p["analysis"].get("manual_review_required")}),
            "eligible_for_portfolio_risk_tickers": sorted({p["symbol"] for p in positions if p["analysis"].get("eligible_for_portfolio_risk_analysis")}),
            "eligible_for_allocation_tickers": sorted({p["symbol"] for p in positions if p["analysis"].get("eligible_for_valuation_driven_allocation")}),
            "note": "Missing company analysis or missing valuation never removes a position from inventory accounting; it only limits enrichment/eligibility metadata.",
        },
        "validation": {"status": data_quality["status"], "issues": issues},
        "data_quality": data_quality,
        "provenance": {"imports": data_quality["imports"], "raw_rows_preserved": data_quality["raw_rows_preserved"], "read_only": True, "no_trading_or_broker_writes": True},
    }
