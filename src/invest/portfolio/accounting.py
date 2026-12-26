# ruff: noqa: E501
# pylint: disable=line-too-long,too-many-return-statements,too-many-locals,too-many-branches,too-many-statements,line-too-long,duplicate-code,missing-function-docstring,too-many-lines
"""Canonical portfolio assembly, corporate actions, FX translation, exposures, reconciliation and validation."""

from __future__ import annotations

import copy
import json
import re
from datetime import UTC, date, datetime
from pathlib import Path

from .classification_apply import classify_portfolio
from .currency_model import currency_exposure_bridge
from .importers import empty_collections, norm_id, parse_date_value
from .lookthrough import aggregate_issuer_exposure, build_lookthrough, company_analysis_envelope
from .restricted_assets import apply_restricted_assets, match_declaration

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
        **empty_collections(),
        "snapshots": [],
        "fx_rate_history": [],
        "market_price_history": [],
        "import_issues": [],
    }


def _fx_history_add(portfolio: dict, currency: str, rate: float, as_of, source: str, seen: dict | None = None) -> None:
    history = portfolio.setdefault("fx_rate_history", [])
    date_text = parse_date_value(as_of)
    record = {"currency": currency.upper(), "rate": float(rate), "as_of": date_text, "source": source or "supplied_fx_rates"}
    key = (record["currency"], record["as_of"])
    # A shared ``seen`` index (built once per merge) makes dedupe O(1); a standalone call
    # falls back to a scan of the matching bucket only.
    candidates = [row for row in history if (row.get("currency"), row.get("as_of")) == key] if seen is None else seen.get(key, [])
    for existing in candidates:
        if abs(float(existing.get("rate") or 0.0) - record["rate"]) <= 1e-12:
            existing["source"] = existing.get("source") or record["source"]
            return
    if seen is not None:
        seen.setdefault(key, []).append(record)
    history.append(record)


def _merge_fx_rates_impl(portfolio: dict, payload: dict | list | None) -> None:
    """Merge direct or dated FX rates while preserving point-in-time history.

    Accepts legacy ``{currency: rate_or_entry}`` maps, CLI payloads with ``fx_rates``/``rates`` and
    top-level ``as_of``/``source``, or an entry containing a ``history`` list. The latest rate by
    ``as_of`` remains in ``portfolio['fx_rates']`` for current views, and every dated observation is
    retained in ``fx_rate_history`` for historical reconstruction.
    """
    if not payload:
        return
    seen: dict = {}
    for row in portfolio.setdefault("fx_rate_history", []):
        seen.setdefault((row.get("currency"), row.get("as_of")), []).append(row)
    default_date = None
    default_source = None
    entries = payload
    if isinstance(payload, dict) and ("fx_rates" in payload or "rates" in payload):
        default_date = payload.get("as_of")
        default_source = payload.get("source")
        entries = payload.get("fx_rates") if payload.get("fx_rates") is not None else payload.get("rates")
    if isinstance(entries, list):
        for row in entries:
            if not isinstance(row, dict) or not row.get("currency") or row.get("rate") is None:
                continue
            currency = str(row["currency"]).upper()
            rate = float(row["rate"])
            as_of = row.get("as_of") or row.get("date") or default_date
            source = row.get("source") or default_source or "supplied_fx_rates"
            _fx_history_add(portfolio, currency, rate, as_of, source, seen)
            target = portfolio.setdefault("fx_rates", {})
            existing = target.get(currency)
            if isinstance(existing, dict):
                existing_date = parse_date_value(existing.get("as_of")) or ""
                if as_of and str(as_of)[:10] < existing_date:
                    continue
            target[currency] = {"rate": rate, "as_of": parse_date_value(as_of), "source": source}
        return
    if not isinstance(entries, dict):
        return
    target = portfolio.setdefault("fx_rates", {})
    for currency, value in entries.items():
        currency_up = str(currency).upper()
        if isinstance(value, dict):
            history_rows = value.get("history") or []
            for item in history_rows:
                rate_value = item.get("rate")
                if rate_value is None:
                    continue
                _fx_history_add(
                    portfolio,
                    currency_up,
                    float(rate_value),
                    item.get("as_of") or item.get("date") or default_date,
                    item.get("source") or value.get("source") or default_source or "supplied_fx_rates",
                    seen,
                )
            rate = value.get("rate")
            if rate is None and history_rows:
                latest_history = max((row for row in (portfolio.get("fx_rate_history") or []) if row.get("currency") == currency_up), key=lambda row: row.get("as_of") or "")
                rate = latest_history.get("rate")
                value = {**value, "as_of": value.get("as_of") or latest_history.get("as_of"), "source": value.get("source") or latest_history.get("source")}
            if rate is not None:
                as_of = value.get("as_of") or default_date
                source = value.get("source") or default_source or "supplied_fx_rates"
                _fx_history_add(portfolio, currency_up, float(rate), as_of, source, seen)
                existing = target.get(currency_up)
                if isinstance(existing, dict) and parse_date_value(existing.get("as_of")) and parse_date_value(as_of) and parse_date_value(as_of) < parse_date_value(existing.get("as_of")):
                    continue
                target[currency_up] = {"rate": float(rate), "as_of": parse_date_value(as_of), "source": source}
        elif value is not None:
            rate = float(value)
            as_of = default_date
            source = default_source or "supplied_fx_rates"
            _fx_history_add(portfolio, currency_up, rate, as_of, source, seen)
            existing = target.get(currency_up)
            if isinstance(existing, dict) and parse_date_value(existing.get("as_of")) and parse_date_value(as_of) and parse_date_value(as_of) < parse_date_value(existing.get("as_of")):
                continue
            target[currency_up] = {"rate": rate, "as_of": parse_date_value(as_of), "source": source}


def merge_fx_rates(portfolio: dict, payload: dict | list | None) -> None:
    """Merge direct or dated FX rates while preserving point-in-time history.

    Delegates the merge then sorts the retained history once (the per-row sort the previous
    implementation did after every insert is O(N^2 log N) for long histories; the final
    ordering is identical).
    """
    _merge_fx_rates_impl(portfolio, payload)
    history = portfolio.get("fx_rate_history")
    if history:
        history.sort(key=lambda row: (row.get("currency") or "", row.get("as_of") or ""))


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
                        f"Statement snapshot for account {account_id} dated {statement_date} is older than active snapshot dated {active_date}; preserved in history without overriding active state"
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


def _merge_historical_balances(portfolio: dict, imported: dict, batch_id: str) -> None:
    """Append end-of-day balance observations idempotently, retaining revisions.

    Identity is (account_id, as_of, currency). A newer observation for the same
    key supersedes the value but preserves prior values in ``revisions`` so a
    corrected figure is auditable rather than silently overwritten.
    """
    rows = imported.get("historical_balances") or []
    if not rows:
        return
    existing = portfolio.setdefault("historical_balances", [])
    index = {(row.get("account_id"), row.get("as_of"), str(row.get("currency") or "").upper()): row for row in existing}
    for row in rows:
        key = (row.get("account_id"), row.get("as_of"), str(row.get("currency") or "").upper())
        if key[0] is None or key[1] is None:
            continue
        record = copy.deepcopy(row)
        record["currency"] = key[2]
        record["source_batch_id"] = batch_id
        prior = index.get(key)
        if prior is None:
            existing.append(record)
            index[key] = record
        elif prior.get("total_value") != record.get("total_value"):
            prior.setdefault("revisions", []).append({"total_value": prior.get("total_value"), "source_batch_id": prior.get("source_batch_id")})
            prior["total_value"] = record.get("total_value")
            prior["source_batch_id"] = batch_id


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
    _merge_historical_balances(portfolio, imported, batch_id)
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


def _fx_rate(portfolio: dict, currency: str, as_of: date | None = None) -> tuple[float | None, dict | None]:
    base = str(portfolio.get("base_currency") or "EUR").upper()
    currency = str(currency or base).upper()
    if currency == base:
        return 1.0, {"rate": 1.0, "source": "base_currency", "as_of": as_of.isoformat() if as_of else None}
    cutoff = as_of.isoformat() if as_of else None
    if portfolio.get("fx_rate_history") and currency not in {str(k).upper() for k in (portfolio.get("fx_rates") or {})}:
        return None, {"rejected_reason": f"currency_{currency}_missing_from_active_fx_rates_even_though_history_exists"}
    # Single pass tracking the latest eligible date; the last row wins a date tie, exactly as
    # the previous stable sort-then-take-last did.
    best_date: str | None = None
    best_row: dict | None = None
    for row in portfolio.get("fx_rate_history") or []:
        if str(row.get("currency") or "").upper() != currency or row.get("rate") is None:
            continue
        row_date = parse_date_value(row.get("as_of"))
        if cutoff and not row_date:
            # Undated rate cannot be proven available at a historical cutoff.
            continue
        if cutoff and row_date and row_date > cutoff:
            continue
        sort_key = row_date or ""
        if best_row is None or sort_key >= best_date:
            best_date = sort_key
            best_row = row
    if best_row is not None:
        chosen = dict(best_row)
        chosen["selection_basis"] = "latest_fx_rate_available_at_or_before_as_of"
        return float(chosen["rate"]), chosen
    raw = (portfolio.get("fx_rates") or {}).get(currency)
    if raw is None:
        return None, None
    if isinstance(raw, dict):
        rate = raw.get("rate")
        raw_date = parse_date_value(raw.get("as_of"))
        if rate is None:
            return None, raw
        if cutoff and raw_date and raw_date > cutoff:
            return None, {**raw, "rejected_reason": f"fx_rate_as_of_{raw_date}_after_cutoff_{cutoff}"}
        return float(rate), raw
    return float(raw), {"rate": float(raw), "source": "fx_rates"}


def _recover_cash_currency(cash: dict, accounts: dict, base_currency: str) -> tuple[str | None, str, bool]:
    """Recover a missing cash-row currency from permitted broker metadata (Milestone 7.5 WP2).

    Returns ``(currency, source, verified)``. Explicit currency wins. A missing currency is
    recovered from a corroborated cash-id suffix and/or the account's base currency (single-currency
    brokers such as eToro). Unknown currencies are never silently assumed to be the portfolio base
    currency; the caller applies an explicit conditional accounting treatment and excludes the
    amount from deployable cash.
    """
    explicit = str(cash.get("currency") or "").strip().upper()
    if explicit:
        return explicit, "explicit", True
    accounts = accounts if isinstance(accounts, dict) else {}
    account = accounts.get(str(cash.get("account_id") or "")) or {}
    account_currency = str(account.get("base_currency") or "").strip().upper() or None
    broker = str(account.get("broker") or "").strip().lower()
    cash_id = str(cash.get("cash_id") or "").strip().lower()
    match = re.search(r"_([a-z]{3})$", cash_id)
    id_currency = match.group(1).upper() if match else None
    if id_currency and account_currency and id_currency == account_currency:
        return id_currency, "cash_id_suffix+account_base_currency", True
    if id_currency and not account_currency:
        return id_currency, "cash_id_suffix", True
    if account_currency and broker == "etoro":
        # eToro accounts are single-currency; the account base currency is authoritative metadata.
        return account_currency, "etoro_single_currency_account_base_currency", True
    return None, "unrecovered", False


def _to_base(amount, currency: str, portfolio: dict, issues: list, context: str, as_of: date | None = None):
    if amount is None:
        return None
    rate, source = _fx_rate(portfolio, currency, as_of=as_of)
    if rate is None:
        issues.append(
            {
                "severity": "error",
                "type": "missing_fx_rate",
                "message": f"No FX rate {currency}->{portfolio.get('base_currency')} available at {as_of or 'requested cutoff'} for {context}; future rates are not used and value is excluded from base-currency totals.",
                "currency": currency,
                "as_of": as_of.isoformat() if as_of else None,
                "rejected_source": source,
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
                "confidence": (item.get("confidence") if isinstance(item.get("confidence"), dict) else {}).get("confidence_label")
                or (item.get("confidence") if isinstance(item.get("confidence"), str) else None),
                "point_estimate_justified": item.get("point_estimate_justified"),
                "base_value_per_share_published": item.get("base_value_per_share_published"),
                "valuation_reliability": item.get("valuation_reliability") or valuation.get("valuation_reliability"),
                "dependencies": item.get("dependencies"),
                "isolated_factor_valuations": item.get("isolated_factor_valuations"),
                "disclosed_sensitivities": item.get("disclosed_sensitivities"),
                "cost_of_capital": item.get("cost_of_capital") or valuation.get("cost_of_capital"),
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
    instrument = portfolio["instruments"].get(lot.get("instrument_id"), {})
    candidates = {
        str(listing.get("ticker") or "").upper(),
        str(lot.get("issuer_id") or "").upper(),
        str(instrument.get("symbol") or "").upper(),
        str(instrument.get("isin") or "").upper(),
    }
    for tick in issuer.get("tickers", []) or []:
        candidates.add(str(tick).upper())
    # The broker import stores an issuer record keyed by the instrument symbol for every
    # held security (even when the lot's issuer_id is null); use those tickers too.
    instrument_symbol = str(instrument.get("symbol") or "").upper()
    if instrument_symbol:
        symbol_issuer = portfolio["issuers"].get(norm_id(instrument_symbol), {})
        for tick in symbol_issuer.get("tickers", []) or []:
            candidates.add(str(tick).upper())
    # eToro-style qualified symbols (e.g. "AVGO.EUR", "MU.RTH") match the base ticker.
    for key in list(candidates):
        if "." in key:
            candidates.add(key.split(".", 1)[0])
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
    for snapshot in snapshots:
        covered.update(snapshot.get("account_ids") or [])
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


def _market_series_lookup(market_data: dict | None, lot: dict, listing: dict, instrument: dict) -> list[dict]:
    if not market_data:
        return []
    prices = market_data.get("prices") if isinstance(market_data, dict) else None
    if prices is None:
        prices = market_data if isinstance(market_data, dict) else {}
    if isinstance(prices, list):
        rows = prices
        identifiers = {
            str(lot.get("lot_id") or ""),
            str(lot.get("instrument_id") or ""),
            str(lot.get("listing_id") or ""),
            str(listing.get("ticker") or "").upper(),
            str(instrument.get("isin") or "").upper(),
        }
        return [row for row in rows if row.get("listing_id") in identifiers or str(row.get("symbol") or "").upper() in identifiers or str(row.get("ticker") or "").upper() in identifiers]
    for key in (
        lot.get("listing_id"),
        listing.get("listing_id"),
        listing.get("ticker"),
        str(listing.get("ticker") or "").upper(),
        instrument.get("isin"),
        str(instrument.get("isin") or "").upper(),
        lot.get("instrument_id"),
    ):
        if key and key in prices:
            return list(prices.get(key) or [])
    return []


def _point_in_time_price(market_data: dict | None, lot: dict, listing: dict, instrument: dict, currency: str, as_of: date, issues: list) -> dict | None:
    rows = _market_series_lookup(market_data, lot, listing, instrument)
    cutoff = as_of.isoformat()
    eligible = []
    for row in rows:
        row_date = parse_date_value(row.get("date") or row.get("as_of"))
        row_currency = str(row.get("currency") or currency).upper()
        if row_currency != currency:
            continue
        if row_date and row_date > cutoff:
            continue
        price = row.get("close")
        if price is None:
            price = row.get("price")
        if price is None and row.get("adjusted_close") is not None:
            price = row.get("adjusted_close")
        if price is None:
            continue
        eligible.append((row_date or "", float(price), row))
    if not eligible:
        return None
    eligible.sort(key=lambda item: item[0])
    price_date, price, raw = eligible[-1]
    age_days = None
    if price_date:
        try:
            age_days = (as_of - date.fromisoformat(price_date)).days
        except ValueError:
            age_days = None
    if age_days is not None and age_days > 45:
        issues.append(
            {
                "severity": "warning",
                "type": "stale_historical_market_price",
                "message": f"Lot {lot.get('lot_id')} historical price {price_date} is {age_days} days before requested cutoff {cutoff}.",
                "lot_id": lot.get("lot_id"),
                "price_date": price_date,
                "age_days": age_days,
            }
        )
    return {
        "price": price,
        "price_date": price_date,
        "currency": currency,
        "source": raw.get("source") or "point_in_time_market_data",
        "age_days": age_days,
    }


def _analysis_price_fallback(analysis: dict, lot: dict, listing: dict, currency: str, as_of: date, issues: list) -> dict | None:
    if not analysis or analysis.get("price") is None:
        return None
    cutoff = as_of.isoformat()
    analysis_date = parse_date_value(analysis.get("as_of"))
    listing_id = lot.get("listing_id") or listing.get("listing_id")
    ticker = str(listing.get("ticker") or "").upper()
    analysis_ticker = str(analysis.get("ticker") or "").upper()
    analysis_currency = str(analysis.get("price_currency") or (analysis.get("market") or {}).get("price_currency") or (analysis.get("profile") or {}).get("price_currency") or "").upper()
    if analysis_date and analysis_date > cutoff:
        issues.append(
            {
                "severity": "warning",
                "type": "analysis_price_after_cutoff_blocked",
                "message": f"Analysis price for {analysis_ticker or ticker} is dated {analysis_date}, after requested cutoff {cutoff}; current/subsequent price is not used for historical lot {lot.get('lot_id')}.",
                "lot_id": lot.get("lot_id"),
            }
        )
        return None
    listing_prices = analysis.get("listing_prices") if isinstance(analysis.get("listing_prices"), dict) else {}
    for key in (listing_id, ticker, analysis_ticker, str(listing.get("exchange") or "").upper()):
        if key and key in listing_prices:
            row = listing_prices[key]
            if isinstance(row, dict) and row.get("price") is not None and str(row.get("currency") or analysis_currency).upper() == currency:
                return {"price": float(row["price"]), "currency": currency, "source": "analysis_listing_price_exact_match"}
    if not analysis_currency or analysis_currency != currency:
        issues.append(
            {
                "severity": "warning",
                "type": "cross_listing_price_transfer_blocked",
                "message": f"Blocked analysis price fallback for lot {lot.get('lot_id')} ({ticker}/{currency}): analysis price currency {analysis_currency or 'unknown'} does not match listing currency. Issuer research may be reused, but price must not be transferred across currencies/share classes/ADRs without verified conversion and listing identity.",
                "lot_id": lot.get("lot_id"),
            }
        )
        return None
    if analysis_ticker and ticker and analysis_ticker != ticker:
        issues.append(
            {
                "severity": "warning",
                "type": "cross_listing_price_transfer_blocked",
                "message": f"Blocked analysis price fallback for lot {lot.get('lot_id')} ({ticker}): analysis ticker {analysis_ticker} does not match listing ticker.",
                "lot_id": lot.get("lot_id"),
            }
        )
        return None
    analysis_exchange = str(analysis.get("exchange") or (analysis.get("identity") or {}).get("exchange") or "").upper()
    listing_exchange = str(listing.get("exchange") or "").upper()
    if analysis_exchange and listing_exchange and analysis_exchange != listing_exchange:
        issues.append(
            {
                "severity": "warning",
                "type": "cross_listing_price_transfer_blocked",
                "message": f"Blocked analysis price fallback for lot {lot.get('lot_id')} ({listing_exchange}): analysis exchange {analysis_exchange} does not match listing identity.",
                "lot_id": lot.get("lot_id"),
            }
        )
        return None
    return {"price": float(analysis["price"]), "currency": currency, "source": "analysis_exact_listing_identity_price"}


def compute_portfolio(
    portfolio: dict, *, as_of: date | None = None, analysis_results: dict | None = None, market_data: dict | None = None, tolerance: float = 1.0, include_lookthrough: bool = False
) -> dict:  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    """Compute read-only inventory totals, exposures, reconciliation and validation issues."""
    as_of = as_of or datetime.now(UTC).date()
    # Deterministic economic classification is applied once, persisted on the
    # instruments, and reused by sector/geography exposure and risk factors.
    classify_portfolio(portfolio)
    issues = list(portfolio.get("import_issues", []))
    base_currency = portfolio.get("base_currency", "EUR")
    state = _state_as_of(portfolio, as_of)
    if not portfolio.get("snapshots"):
        issues.append(
            {
                "severity": "info",
                "type": "legacy_active_state_used_for_as_of",
                "message": f"Portfolio has no statement snapshot history; active lots/cash are used for requested as_of {as_of.isoformat()}. This is a hypothetical historical view of current holdings, not actual historical portfolio reconstruction.",
                "as_of": as_of.isoformat(),
            }
        )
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
        price_date = parse_date_value(lot.get("_snapshot_statement_date"))
        price_source = "statement"
        valuation_basis = "statement_market_value" if market_value is not None else ("statement_price" if price is not None else None)
        historical_price = _point_in_time_price(market_data, lot, listing, instrument, currency, as_of, issues)
        if historical_price is not None:
            price = float(historical_price["price"])
            market_value = price * qty
            price_date = historical_price["price_date"]
            price_source = historical_price["source"]
            valuation_basis = "point_in_time_market_price"
        elif market_value is None or price is None:
            fallback = _analysis_price_fallback(analysis, lot, listing, currency, as_of, issues)
            if fallback is not None:
                if price is None:
                    price = float(fallback["price"])
                if market_value is None:
                    market_value = price * qty
                valuation_basis = "analysis_market_price_fallback"
                price_source = fallback["source"]
            elif analysis is not None:
                issues.append(
                    {
                        "severity": "info",
                        "type": "research_reused_price_not_transferred",
                        "message": f"Issuer research for {issuer_id or listing.get('ticker')} is linked for lot {lot.get('lot_id')}, but its price was not used; listing-specific price remains required.",
                        "lot_id": lot.get("lot_id"),
                    }
                )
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
        mv_base = _to_base(market_value, currency, portfolio, issues, f"lot {lot.get('lot_id')} market value", as_of)
        cost_base = _to_base(lot.get("cost_basis"), str(lot.get("cost_currency") or currency), portfolio, issues, f"lot {lot.get('lot_id')} cost basis", as_of)
        classification = instrument.get("classification") or {}
        sector = issuer.get("sector") or instrument.get("sector") or classification.get("sector") or (analysis or {}).get("sector") or "Unknown"
        country = issuer.get("country") or instrument.get("country") or classification.get("country") or (analysis or {}).get("country") or "Unknown"
        # Deterministic classification refines the broker's coarse asset class (e.g. listed
        # funds and ETCs arrive as generic equities) without changing identity.
        asset_class = instrument.get("asset_class") or classification.get("asset_class") or "other"
        locked = bool(lot.get("locked"))
        restricted = bool(lot.get("restricted"))
        # A user-declared restricted/frozen/stranded asset is non-tradable even when the broker
        # does not flag the lot, so it is excluded from investable capital and rebalancing.
        restricted_declaration = match_declaration({"instrument_id": lot.get("instrument_id"), "symbol": instrument.get("symbol") or listing.get("ticker"), "isin": instrument.get("isin")}, portfolio)
        nontradable = bool(lot.get("nontradable") or locked or restricted or restricted_declaration is not None or instrument.get("tradable") is False or listing.get("tradable") is False)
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
                "price_date": price_date,
                "price_source": price_source,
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
                "classification_source": classification.get("source"),
                "classification_confidence": classification.get("confidence"),
                "adr_ratio": listing.get("adr_ratio"),
                "acquisition_date": lot.get("acquisition_date"),
                "analysis_record": analysis,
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
        recovered_currency, recovery_source, currency_verified = _recover_cash_currency(cash, portfolio.get("accounts") or {}, base_currency)
        key = (cash.get("account_id"), recovered_currency or "__unknown__")
        cash_by_key[key] = (cash, recovered_currency, recovery_source, currency_verified)
    for key, (cash, currency, recovery_source, currency_verified) in cash_by_key.items():
        if not str(cash.get("currency") or "").strip():
            if currency_verified and currency:
                issues.append(
                    {
                        "severity": "info",
                        "type": "cash_currency_recovered",
                        "account_id": key[0],
                        "cash_id": cash.get("cash_id"),
                        "currency": currency,
                        "recovered_from": recovery_source,
                        "message": f"Cash row on account {key[0]} had no currency; recovered {currency} from {recovery_source}.",
                    }
                )
            elif any(abs(float(cash.get(field) or 0.0)) > 0 for field in ("settled_amount", "unsettled_amount", "unclassified_amount", "reserved_amount", "locked_amount")):
                issues.append(
                    {
                        "severity": "warning",
                        "type": "missing_cash_currency",
                        "account_id": key[0],
                        "cash_id": cash.get("cash_id"),
                        "message": f"Cash row on account {key[0]} has no currency and none could be recovered; treated under explicit conditional base-currency accounting (excluded from deployable cash until verified).",
                    }
                )
        settled = float(cash.get("settled_amount") or 0.0)
        unsettled = float(cash.get("unsettled_amount") or 0.0)
        unclassified = float(cash.get("unclassified_amount") or 0.0)
        reserved_cash = float(cash.get("reserved_amount") or 0.0)
        locked = float(cash.get("locked_amount") or 0.0)
        reserved = reserved_cash if reserved_cash > 0 else min(settled, order_reserved.get(key, 0.0))
        # An unclassified positive cash balance is not verified spendable;
        # a negative balance still reduces conservatively available cash.
        available_local = settled - reserved - locked + min(unclassified, 0.0)
        conditional_currency = not (currency_verified and currency)
        if conditional_currency:
            # Explicit conditional accounting treatment: nominal base-currency inclusion in cash
            # totals (flagged), but NOT deployable until the currency is verified. Never silently
            # assumed as base currency without this flag.
            converted = {
                "settled_base": settled,
                "unsettled_base": unsettled,
                "unclassified_base": unclassified,
                "reserved_base": reserved,
                "locked_base": locked,
                "available_base": 0.0,
            }
            available_local = 0.0
        else:
            converted = {
                "settled_base": _to_base(settled, currency, portfolio, issues, f"cash/account {key[0]}", as_of),
                "unsettled_base": _to_base(unsettled, currency, portfolio, issues, f"cash/account {key[0]}", as_of),
                "unclassified_base": _to_base(unclassified, currency, portfolio, issues, f"cash/account {key[0]}", as_of),
                "reserved_base": _to_base(reserved, currency, portfolio, issues, f"cash/account {key[0]}", as_of),
                "locked_base": _to_base(locked, currency, portfolio, issues, f"cash/account {key[0]}", as_of),
                "available_base": _to_base(available_local, currency, portfolio, issues, f"cash/account {key[0]}", as_of),
            }
        cash_rows.append(
            {
                "cash_id": cash.get("cash_id"),
                "account_id": key[0],
                "currency": currency,
                "currency_verified": not conditional_currency,
                "currency_recovered_from": recovery_source,
                "conditional_base_currency_treatment": conditional_currency,
                "settled_amount": settled,
                "unsettled_amount": unsettled,
                "unclassified_amount": unclassified,
                "reserved_amount": reserved,
                "locked_amount": locked,
                "available_amount": available_local,
                **converted,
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
    unclassified_cash = _sum([r for r in cash_rows if r["unclassified_base"] is not None], "unclassified_base")
    if any(r["unclassified_amount"] for r in cash_rows):
        issues.append(
            {"severity": "warning", "type": "unclassified_cash_settlement", "message": "Some cash balances have unknown settlement status and positive amounts are not treated as available cash."}
        )
    reserved_cash = _sum([r for r in cash_rows if r["reserved_base"] is not None], "reserved_base")
    locked_cash = _sum([r for r in cash_rows if r["locked_base"] is not None], "locked_base")
    available_cash = _sum([r for r in cash_rows if r["available_base"] is not None], "available_base")
    total_cash = settled_cash + unsettled_cash + unclassified_cash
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
        cash_unclassified = _sum([r for r in acash if r.get("unclassified_base") is not None], "unclassified_base")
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
            "unclassified_cash": cash_unclassified,
            "reserved_cash": cash_reserved,
            "available_cash": _sum([r for r in acash if r.get("available_base") is not None], "available_base"),
            "total_cash": cash_settled + cash_unsettled + cash_unclassified,
            "total_net_assets": invested + cash_settled + cash_unsettled + cash_unclassified,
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
        *[
            {
                "asset_class": "cash",
                "market_value_base": r["settled_base"] + r["unsettled_base"] + r["unclassified_base"]
                if all(r[k] is not None for k in ("settled_base", "unsettled_base", "unclassified_base"))
                else None,
            }
            for r in cash_rows
        ],
    ]
    asset_classes = _breakdown(asset_rows, "asset_class")
    currency_rows = [
        *positions,
        *[
            {
                "currency": r["currency"],
                "market_value_base": r["settled_base"] + r["unsettled_base"] + r["unclassified_base"]
                if all(r[k] is not None for k in ("settled_base", "unsettled_base", "unclassified_base"))
                else None,
            }
            for r in cash_rows
        ],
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
        row["listing_ids"] = sorted(row["listing_ids"], key=lambda value: (value is None, value or ""))
        row["weight_pct"] = (row["value"] / total_net_assets * 100.0) if total_net_assets else 0.0
        row["weight_of_invested_pct"] = (row["value"] / invested_value * 100.0) if invested_value else 0.0
    issuer_concentration = sorted(issuer_detail.values(), key=lambda row: row["value"], reverse=True)
    # Fund look-through: exposure only, never added to NAV. Funds reported by the
    # brokers (or classified as ETFs) are attributed to underlying issuers via
    # persisted/curated holdings; coverage is disclosed per fund.
    fund_positions = []
    for position in positions:
        instrument = portfolio["instruments"].get(position.get("instrument_id")) or {}
        classification = instrument.get("classification") or {}
        structure = classification.get("fund_structure")
        if structure == "etf" or position.get("classification_asset_class") in {"equity_etf", "government_bond", "corporate_bond"}:
            fund_positions.append(
                {
                    "ticker": position.get("symbol"),
                    "isin": instrument.get("isin") or classification.get("isin"),
                    "fund_structure": "etf",
                    "value_base": position.get("market_value_base") or 0.0,
                    "nav_weight": ((position.get("market_value_base") or 0.0) / total_net_assets) if total_net_assets else None,
                    "name": instrument.get("name") or classification.get("name"),
                }
            )
        elif structure == "etc":
            fund_positions.append(
                {
                    "ticker": position.get("symbol"),
                    "isin": instrument.get("isin") or classification.get("isin"),
                    "fund_structure": "etc",
                    "value_base": position.get("market_value_base") or 0.0,
                    "nav_weight": ((position.get("market_value_base") or 0.0) / total_net_assets) if total_net_assets else None,
                    "name": instrument.get("name") or classification.get("name"),
                }
            )
    computed_lookthrough = build_lookthrough(fund_positions, cache_dir=(market_data or {}).get("lookthrough_cache_dir") if isinstance(market_data, dict) else None)
    combined_issuer_exposure = aggregate_issuer_exposure(positions, computed_lookthrough)
    # Coverage uses each position's resolved analysis record (which includes instrument
    # symbol matching), not the raw lookup, so it reflects the lots that actually matched.
    company_envelope = company_analysis_envelope(analysis_results or {}, positions, key_field="instrument_id", positions_hold_record=True, total_nav=total_net_assets)
    lookthrough_rows = []
    for row in portfolio.get("lookthrough_holdings", []):
        value_base = _to_base(row.get("exposure_value"), row.get("currency") or base_currency, portfolio, issues, f"lookthrough {row.get('lookthrough_id')}", as_of)
        lookthrough_rows.append({**row, "exposure_value_base": value_base, "weight_of_nav_pct": (value_base / total_net_assets * 100.0) if value_base is not None and total_net_assets else None})
    # Reconciliation against broker statement totals.
    reconciliations = []
    for total in broker_totals:
        aid = total.get("account_id")
        computed_total = accounts_summary.get(aid, {}).get("total_net_assets")
        broker_total_base = _to_base(total.get("total_net_assets"), total.get("currency") or base_currency, portfolio, issues, f"broker total account {aid}", as_of)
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
            "unclassified_cash": unclassified_cash,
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
                "total_cash": "Settled + unsettled + unclassified cash including reserved and locked cash; unclassified positive cash is not assumed spendable.",
                "liquid_value": "Liquid non-cash positions + available cash.",
                "illiquid_or_restricted_value": "Total net assets minus liquid value (locked/restricted positions, reserved/locked cash, unsettled cash).",
                "total_net_assets": "Invested value (all non-cash positions) + total cash; fund-lookthrough rows are excluded to avoid double counting.",
            },
        },
        "restricted_assets": apply_restricted_assets(
            portfolio,
            positions,
            {
                "total_net_assets": total_net_assets,
                "invested_value": invested_value,
                "liquid_value": liquid_value,
                "illiquid_or_restricted_value": illiquid_value,
            },
        ),
        "positions": positions,
        "cash_positions": cash_rows,
        "pending_orders": pending_orders,
        "applied_corporate_actions": applied_actions,
        "accounts": accounts_summary,
        "asset_classes": asset_classes,
        "currency_exposure": currency_exposure,
        "currency_exposure_bridge": currency_exposure_bridge(positions, portfolio),
        "sector_exposure": sector_exposure,
        "geography_exposure": geography_exposure,
        "issuer_concentration": issuer_concentration,
        "lookthrough_exposure": {
            "included_in_nav": False,
            "include_lookthrough_requested": include_lookthrough,
            "rows": lookthrough_rows,
            "fund_lookthrough": computed_lookthrough,
            "combined_issuer_exposure": combined_issuer_exposure,
            "company_analysis_coverage": company_envelope,
            "note": "Look-through holdings are exposure-only and never added to NAV; fund positions are counted once in NAV. Combined issuer exposure separates direct and look-through value so overlaps are visible rather than netted silently.",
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
