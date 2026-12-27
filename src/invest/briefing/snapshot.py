"""Authoritative portfolio snapshot loading for the daily briefing.

Reuses the existing broker consolidation, accounting and restricted-asset
services; never mutates stored broker/portfolio files on read-only loads and
never invents a portfolio when none exists (explicit ``unavailable``).
"""

from __future__ import annotations

import argparse
import copy
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ..brokers.cli import BROKER_CACHE_DIR, handle_brokers, resolve_portfolio_path
from ..brokers.consolidate import ConsolidationError, consolidate_paths
from ..portfolio.accounting import compute_portfolio, load_portfolio
from ..portfolio.restricted_assets import declare_restricted_asset
from ..portfolio.risk_market import inject_market_fx, load_market_data
from .contracts import SNAPSHOT_SCHEMA, date_text, parse_datetime, round_or_none, sha256_json

_LOT_KEYS = ("lot_id", "account_id", "instrument_id", "listing_id", "issuer_id", "quantity", "currency", "cost_basis", "market_price", "market_value")
_CASH_KEYS = ("account_id", "currency", "settled_amount", "unsettled_amount", "unclassified_amount", "reserved_amount", "locked_amount")
_ORDER_KEYS = ("order_id", "account_id", "status", "quantity", "instrument_id", "listing_id", "limit_price", "currency", "reserved_cash")
_ACTION_KEYS = ("action_id", "type", "effective_date", "ratio", "listing_id", "symbol", "new_symbol", "applied")
_TOTAL_KEYS = ("account_id", "as_of", "currency", "total_net_assets", "cash", "invested_value")
_IMPORT_KEYS = ("import_id", "broker", "statement_date", "source_sha256", "import_mode")
_POSITION_KEYS = ("lot_id", "account_id", "instrument_id", "listing_id", "issuer_id", "symbol", "quantity", "currency", "market_value_base")


def _stable_rows(rows: Any, keys: tuple[str, ...]) -> list[list[Any]]:
    """Project rows onto stable identity keys and sort deterministically."""
    projected = [[row.get(key) for key in keys] for row in rows or [] if isinstance(row, dict)]
    return sorted(projected, key=repr)


def snapshot_fingerprint(raw_portfolio: dict, computed: dict | None = None) -> str:
    """Return a deterministic fingerprint over the snapshot's economic collections.

    Volatile metadata (``updated_at`` and similar) is excluded by projecting
    lots, cash, pending orders, corporate actions, broker totals and imports
    onto stable identity keys. For computed overviews without raw lots the
    computed positions are fingerprinted instead.
    """
    raw = raw_portfolio if isinstance(raw_portfolio, dict) else {}
    lots = raw.get("lots") or []
    positions = (computed or {}).get("positions") or [] if isinstance(computed, dict) else []
    payload = {
        "portfolio_id": raw.get("portfolio_id"),
        "base_currency": raw.get("base_currency"),
        "accounts": sorted(str(key) for key in (raw.get("accounts") or {})),
        "lots": _stable_rows(lots, _LOT_KEYS),
        "cash_positions": _stable_rows(raw.get("cash_positions"), _CASH_KEYS),
        "pending_orders": _stable_rows(raw.get("pending_orders"), _ORDER_KEYS),
        "corporate_actions": _stable_rows(raw.get("corporate_actions"), _ACTION_KEYS),
        "broker_totals": _stable_rows(raw.get("broker_totals"), _TOTAL_KEYS),
        "imports": _stable_rows(raw.get("imports"), _IMPORT_KEYS),
        "restricted_assets": _stable_rows(raw.get("restricted_assets"), ("isin", "symbol", "status")),
        "computed_positions": _stable_rows(positions, _POSITION_KEYS) if not lots and positions else [],
    }
    return sha256_json(payload)


def _date_of(value: Any) -> date | None:
    """Return the calendar date of a date/timestamp value, or ``None``."""
    text = date_text(value)
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        parsed = parse_datetime(value)
        return parsed.date() if parsed else None


def _as_of_date(as_of: Any) -> date | None:
    """Coerce an ``as_of`` argument to a date."""
    if isinstance(as_of, datetime):
        return as_of.date()
    if isinstance(as_of, date):
        return as_of
    return _date_of(as_of)


def _fx_status(raw: dict, market_data: dict | None) -> dict:
    """Summarise FX availability from injected market data or portfolio rates."""
    currencies: set[str] = set()
    latest: date | None = None
    market_fx = (market_data or {}).get("fx") or {}
    for currency, rows in market_fx.items():
        currencies.add(str(currency).upper())
        for row in rows or []:
            row_date = _date_of(row.get("date") or row.get("as_of"))
            if row_date and (latest is None or row_date > latest):
                latest = row_date
    portfolio_fx = raw.get("fx_rates") or {}
    currencies.update(str(key).upper() for key in portfolio_fx)
    for row in raw.get("fx_rate_history") or []:
        row_date = _date_of(row.get("as_of"))
        if row_date and (latest is None or row_date > latest):
            latest = row_date
    return {
        "status": "available" if currencies else "missing",
        "currencies": sorted(currencies),
        "latest_date": latest.isoformat() if latest else None,
        "source": "market_data" if market_fx else ("portfolio_fx_rates" if portfolio_fx else None),
    }


def _broker_snapshot_dates(raw: dict) -> dict[str, date]:
    """Return the latest statement date per broker from imports/snapshots/totals."""
    accounts = raw.get("accounts") or {}
    account_broker = {str(account_id): str(row.get("broker") or "") for account_id, row in accounts.items() if isinstance(row, dict)}
    latest: dict[str, date] = {}

    def offer(broker: str, value: Any) -> None:
        day = _date_of(value)
        broker = (broker or "").strip().lower()
        if day and broker and (broker not in latest or day > latest[broker]):
            latest[broker] = day

    for row in raw.get("imports") or []:
        if isinstance(row, dict):
            offer(str(row.get("broker") or ""), row.get("statement_date") or row.get("imported_at"))
    for row in raw.get("snapshots") or []:
        if isinstance(row, dict):
            offer(str(row.get("broker") or account_broker.get(str(row.get("account_id")), "")), row.get("statement_date"))
    for row in raw.get("broker_totals") or []:
        if isinstance(row, dict):
            offer(account_broker.get(str(row.get("account_id")), ""), row.get("as_of") or row.get("_snapshot_statement_date"))
    return latest


def _restricted_summary(raw: dict, computed: dict | None) -> dict:
    """Summarise restricted declarations and NAVs from a computed overview."""
    computed_restricted = (computed or {}).get("restricted_assets") or {}
    totals = (computed or {}).get("totals") or {}
    declarations = computed_restricted.get("declarations") or raw.get("restricted_assets") or []
    accounting_nav = computed_restricted.get("accounting_nav", totals.get("total_net_assets"))
    return {
        "declarations_count": len(declarations),
        "declarations": declarations,
        "restricted_positions": computed_restricted.get("restricted_positions") or [],
        "restricted_value_base": computed_restricted.get("restricted_value_base"),
        "accounting_nav": round_or_none(accounting_nav, 2),
        "investable_nav": round_or_none(computed_restricted.get("investable_nav"), 2),
        "conservative_recovery_adjusted_nav": round_or_none(computed_restricted.get("conservative_recovery_adjusted_nav"), 2),
        "restricted_share_of_accounting_nav": computed_restricted.get("restricted_share_of_accounting_nav"),
    }


def snapshot_metadata(
    raw_portfolio: dict,
    computed: dict | None = None,
    *,
    as_of: Any = None,
    source: str | None = None,
    market_data: dict | None = None,
    warnings: list[str] | None = None,
    stale_after_days: int = 3,
) -> dict:
    """Build identity, freshness and provenance metadata for one snapshot."""
    raw = raw_portfolio if isinstance(raw_portfolio, dict) else {}
    reference = _as_of_date(as_of) or datetime.now(UTC).date()
    broker_dates = _broker_snapshot_dates(raw)
    # Broker statement/import dates are authoritative for snapshot age. A consolidated
    # portfolio's updated_at is the consolidation timestamp (now), not the age of the
    # underlying broker statements, so only use it when no broker date exists. When
    # broker ages differ, use the oldest date so a freshly refreshed broker cannot mask
    # another stale broker's data.
    snapshot_day = min(broker_dates.values()) if broker_dates else (_date_of(raw.get("updated_at")) or _date_of(raw.get("as_of")) or _date_of(raw.get("snapshot_as_of")))
    latest_broker_day = max(broker_dates.values()) if broker_dates else snapshot_day
    age_days = (reference - snapshot_day).days if snapshot_day else None
    broker_ages = {
        broker: {
            "snapshot_date": day.isoformat(),
            "age_days": (reference - day).days,
            "stale": (reference - day).days > stale_after_days,
        }
        for broker, day in sorted(broker_dates.items())
    }
    any_broker_stale = any(info["stale"] for info in broker_ages.values())
    any_broker_fresh = any(not info["stale"] for info in broker_ages.values())
    mixed_age = bool(len(broker_ages) > 1 and any_broker_stale and any_broker_fresh)
    if mixed_age and isinstance(warnings, list):
        warning = "mixed-age broker snapshots: " + ", ".join(f"{broker} {info['snapshot_date']} ({info['age_days']}d)" for broker, info in sorted(broker_ages.items()))
        if warning not in warnings:
            warnings.append(warning)
    positions = (computed or {}).get("positions") or []
    computed_restricted = (computed or {}).get("restricted_assets") or {}
    fingerprint = snapshot_fingerprint(raw, computed)
    return {
        "schema": SNAPSHOT_SCHEMA,
        "source": source,
        "snapshot_fingerprint": fingerprint,
        "fingerprint": fingerprint,
        "as_of": reference.isoformat(),
        "snapshot_as_of": snapshot_day.isoformat() if snapshot_day else None,
        "age_days": age_days,
        "stale": bool((age_days is not None and age_days > stale_after_days) or any_broker_stale),
        "stale_after_days": int(stale_after_days),
        "broker_snapshot_dates": {broker: day.isoformat() for broker, day in sorted(broker_dates.items())},
        "latest_broker_date": latest_broker_day.isoformat() if latest_broker_day else None,
        "mixed_age": mixed_age,
        "broker_ages": broker_ages,
        "positions_count": len(positions) if positions else len(raw.get("lots") or []),
        "lots_count": len(raw.get("lots") or []),
        "fx_status": _fx_status(raw, market_data),
        "restricted": _restricted_summary(raw, computed),
        "accounting_nav": round_or_none(computed_restricted.get("accounting_nav", ((computed or {}).get("totals") or {}).get("total_net_assets")), 2),
        "investable_nav": round_or_none(computed_restricted.get("investable_nav"), 2),
        "warnings": list(warnings or []),
    }


def _restricted_path(portfolio_id: str, explicit: Any, cache_dir: Any) -> Path:
    """Resolve the persisted restricted-asset declarations path."""
    if explicit:
        return Path(explicit).expanduser()
    if cache_dir:
        return Path(cache_dir) / "brokers" / f"restricted-assets-{portfolio_id}.json"
    return BROKER_CACHE_DIR / f"restricted-assets-{portfolio_id}.json"


def _attach_restricted(raw: dict, path: Path, warnings: list[str]) -> None:
    """Attach persisted restricted declarations to an in-memory portfolio copy."""
    if not path.is_file():
        return
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        warnings.append(f"restricted asset declarations unreadable: {path}")
        return
    entries = payload.get("restricted_assets") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        warnings.append(f"restricted asset declarations malformed (expected a list): {path}")
        return
    for entry in entries:
        if not isinstance(entry, dict):
            warnings.append("skipped a non-object restricted asset declaration")
            continue
        try:
            declare_restricted_asset(raw, entry)
        except (TypeError, ValueError) as exc:
            warnings.append(f"skipped invalid restricted asset declaration: {exc}")


def _normalize_market_data(market_data: Any, warnings: list[str]) -> dict | None:
    """Normalize market data supplied as a dict or path; failures degrade to ``None``."""
    if market_data is None:
        return None
    try:
        return load_market_data(market_data)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        # Malformed/absent market data must not crash snapshot loading; the
        # portfolio is still accounted for with its stored FX rates.
        warnings.append(f"market data unavailable ({exc}); using stored portfolio FX rates only")
        return None


def _attempt_refresh(portfolio_id: str, base_currency: str, refresh_fn: Any, selected_brokers: Any = None) -> tuple[str, str | None, int]:
    """Attempt one bounded broker refresh per selected broker; failures preserve the stored snapshot.

    Dispatches the production ``sync`` command with explicit broker selection and base
    currency (the legacy ``snapshot`` alias unconditionally forces both brokers and EUR).
    Returns ``(status, error_summary, attempts)``.
    """
    if refresh_fn is not None:
        try:
            refresh_fn()
            return "ok", None, 1
        except Exception as exc:  # pylint: disable=broad-exception-caught
            return "failed", f"{type(exc).__name__}: {exc}", 1
    chosen = [str(b).strip() for b in (selected_brokers or []) if str(b).strip()]
    if not chosen:
        chosen = ["ibkr", "etoro"]
    errors: list[str] = []
    attempts = 0
    for broker in chosen:
        attempts += 1
        broker_args = argparse.Namespace(
            brokers_command="sync",
            broker=broker,
            all_brokers=False,
            dry_run=False,
            portfolio=None,
            portfolio_id=portfolio_id,
            base_currency=base_currency,
            profile=None,
            output_format="json",
            output=None,
        )
        try:
            handle_brokers(broker_args)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # Refresh is best-effort by contract: any broker failure leaves the
            # last valid stored snapshot authoritative and is reported, not raised.
            errors.append(f"{broker}: {type(exc).__name__}")
    if errors:
        return "failed", "; ".join(errors), attempts
    return "ok", None, attempts


def _consolidation_paths(brokers: Any, portfolio_id: str) -> list[Path]:
    """Resolve broker portfolio paths plus the manual portfolio, mirroring the CLI."""
    selected = [str(broker).strip() for broker in (brokers or ("ibkr", "etoro")) if str(broker).strip()]
    paths = [resolve_portfolio_path(None, broker, portfolio_id) for broker in selected]
    manual_path = resolve_portfolio_path(None, "manual", portfolio_id)
    if manual_path.is_file():
        paths.append(manual_path)
    return paths


def _unavailable(
    reasons: list[str],
    *,
    warnings: list[str],
    refresh_status: str,
    refresh_error: str | None,
    portfolio_id: str,
    base_currency: str,
) -> dict:
    """Build the explicit unavailable snapshot (never an invented portfolio)."""
    return {
        "schema": SNAPSHOT_SCHEMA,
        "status": "unavailable",
        "reasons": list(reasons),
        "warnings": list(warnings),
        "refresh_status": refresh_status,
        "refresh_error": refresh_error,
        "portfolio_id": portfolio_id,
        "base_currency": base_currency,
        "source": None,
        "snapshot_fingerprint": None,
        "fingerprint": None,
        "snapshot_as_of": None,
        "as_of": None,
        "age_days": None,
        "stale": True,
        "broker_snapshot_dates": {},
        "broker_ages": {},
        "positions_count": 0,
        "lots_count": 0,
        "fx_status": {"status": "missing", "currencies": [], "latest_date": None, "source": None},
        "restricted": {"declarations_count": 0, "declarations": [], "restricted_positions": []},
        "data_quality": None,
        "broker_reconciliation": None,
        "accounting_nav": None,
        "investable_nav": None,
        "totals": None,
        "portfolio": None,
        "computed": None,
        "positions": [],
    }


def _resolve_source(
    *,
    brokers: Any,
    portfolio_id: str,
    base_currency: str,
    portfolio_path: Any,
    warnings: list[str],
    refresh_status: str,
    refresh_error: str | None,
) -> tuple[dict | None, dict | None, str | None, dict | None]:
    """Load the raw portfolio (and overview when supplied) or build an unavailable result."""
    common = {"warnings": warnings, "refresh_status": refresh_status, "refresh_error": refresh_error, "portfolio_id": portfolio_id, "base_currency": base_currency}
    if not portfolio_path:
        paths = _consolidation_paths(brokers, portfolio_id)
        try:
            return consolidate_paths(paths, base_currency=base_currency), None, "consolidated_broker_files", None
        except ConsolidationError as exc:
            existing = [str(path) for path in paths if path.is_file()]
            reason = f"no_consolidatable_broker_portfolio: {exc}"
            if existing:
                reason += f" (files present: {', '.join(existing)})"
            return None, None, None, _unavailable([reason], **common)
    return _resolve_path_source(portfolio_path, common)


def _resolve_path_source(portfolio_path: Any, common: dict) -> tuple[dict | None, dict | None, str | None, dict | None]:
    """Load an explicit portfolio path (computed overview or raw canonical document)."""
    path = Path(portfolio_path).expanduser()
    if not path.is_file():
        return None, None, None, _unavailable([f"portfolio_path_not_found: {path}"], **common)
    try:
        document = load_portfolio(path)
    except (OSError, ValueError) as exc:
        return None, None, None, _unavailable([f"portfolio_path_unreadable: {exc}"], **common)
    if not isinstance(document, dict):
        return None, None, None, _unavailable(["portfolio_path_invalid: expected a JSON object"], **common)
    if "positions" in document and "totals" in document:
        return document, document, "portfolio_path_overview", None
    return document, None, "portfolio_path", None


def load_portfolio_snapshot(
    *,
    brokers: Any = ("ibkr", "etoro"),
    portfolio_id: str = "default",
    base_currency: str = "EUR",
    portfolio_path: Any = None,
    market_data: Any = None,
    offline: bool = True,
    refresh: bool = False,
    as_of: Any = None,
    cache_dir: Any = None,
    restricted_assets_path: Any = None,
    refresh_fn: Any = None,
    stale_after_days: int = 3,
) -> dict:
    """Load the authoritative portfolio snapshot without mutating stored files.

    With ``portfolio_path`` pointing at a computed overview the overview is
    returned with identity attached; a raw canonical document is recomputed.
    Otherwise saved broker files are consolidated exactly like the CLI
    ``--latest`` path. ``refresh=True`` while online makes one bounded refresh
    attempt first; its failure is reported and the last valid stored snapshot
    is preserved. Missing snapshots return ``status="unavailable"``.
    """
    warnings: list[str] = []
    refresh_status, refresh_error, refresh_attempts = "not_requested", None, 0
    if refresh and offline:
        warnings.append("refresh requested while offline; using the last valid stored snapshot")
    elif refresh:
        refresh_status, refresh_error, refresh_attempts = _attempt_refresh(portfolio_id, base_currency, refresh_fn, selected_brokers=brokers)
        if refresh_status == "failed":
            warnings.append("broker refresh failed; preserved the last valid stored snapshot")
    market = _normalize_market_data(market_data, warnings)
    as_of_date = _as_of_date(as_of)
    resolved = _resolve_source(
        brokers=brokers,
        portfolio_id=portfolio_id,
        base_currency=base_currency,
        portfolio_path=portfolio_path,
        warnings=warnings,
        refresh_status=refresh_status,
        refresh_error=refresh_error,
    )
    if resolved[3] is not None:
        resolved[3]["refresh_attempts"] = refresh_attempts
        resolved[3]["provider_requests"] = refresh_attempts
        return resolved[3]
    raw, computed, source, _failure = resolved
    # Historical point-in-time eligibility: never let a snapshot statement dated after
    # the analytical cutoff stand in as historical evidence.
    raw_dates = list(_broker_snapshot_dates(raw).values()) if isinstance(raw, dict) else []
    raw_snapshot_day = max(raw_dates) if raw_dates else (_date_of(raw.get("updated_at")) or _date_of(raw.get("as_of")) or _date_of(raw.get("snapshot_as_of")) if isinstance(raw, dict) else None)
    if raw_snapshot_day is not None and raw_snapshot_day > as_of_date:
        unavailable = _unavailable(
            [f"snapshot_postdates_as_of: snapshot date {raw_snapshot_day.isoformat()} is after analytical cutoff {as_of_date.isoformat()}"],
            warnings=warnings,
            refresh_status=refresh_status,
            refresh_error=refresh_error,
            portfolio_id=portfolio_id,
            base_currency=base_currency,
        )
        unavailable["refresh_attempts"] = refresh_attempts
        unavailable["provider_requests"] = refresh_attempts
        return unavailable
    if computed is None:
        working = copy.deepcopy(raw)
        _attach_restricted(working, _restricted_path(portfolio_id, restricted_assets_path, cache_dir), warnings)
        if market:
            working = inject_market_fx(working, market)
        try:
            computed = compute_portfolio(working, as_of=as_of_date, market_data=market)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # Accounting failure on a malformed document degrades to an
            # explicit unavailable snapshot instead of crashing the briefing.
            return _unavailable(
                [f"portfolio_accounting_failed: {exc}"],
                warnings=warnings,
                refresh_status=refresh_status,
                refresh_error=refresh_error,
                portfolio_id=portfolio_id,
                base_currency=base_currency,
            )
        raw = working
    meta = snapshot_metadata(raw, computed, as_of=as_of_date, source=source, market_data=market, warnings=warnings, stale_after_days=stale_after_days)
    if meta.get("latest_broker_date") and parse_datetime(meta["latest_broker_date"]) and parse_datetime(meta["latest_broker_date"]).date() > as_of_date:
        unavailable = _unavailable(
            [f"snapshot_postdates_as_of: broker statement dated {meta['latest_broker_date']} is after analytical cutoff {as_of_date.isoformat()}"],
            warnings=warnings,
            refresh_status=refresh_status,
            refresh_error=refresh_error,
            portfolio_id=portfolio_id,
            base_currency=base_currency,
        )
        unavailable["refresh_attempts"] = refresh_attempts
        unavailable["provider_requests"] = refresh_attempts
        return unavailable
    restricted = meta["restricted"]
    return {
        "schema": SNAPSHOT_SCHEMA,
        "status": "available",
        "reasons": [],
        "warnings": warnings,
        "refresh_status": refresh_status,
        "refresh_error": refresh_error,
        "refresh_attempts": refresh_attempts,
        "provider_requests": refresh_attempts,
        "source": source,
        "portfolio_id": raw.get("portfolio_id") or computed.get("portfolio_id") or portfolio_id,
        "base_currency": computed.get("base_currency") or raw.get("base_currency") or base_currency,
        "snapshot_fingerprint": meta["snapshot_fingerprint"],
        "fingerprint": meta["fingerprint"],
        "as_of": meta["as_of"],
        "snapshot_as_of": meta["snapshot_as_of"],
        "age_days": meta["age_days"],
        "stale": meta["stale"],
        "stale_after_days": meta["stale_after_days"],
        "broker_snapshot_dates": meta["broker_snapshot_dates"],
        "broker_ages": meta["broker_ages"],
        "latest_broker_date": meta.get("latest_broker_date"),
        "mixed_age": meta.get("mixed_age", False),
        "fx_status": meta["fx_status"],
        "restricted": restricted,
        "positions_count": meta["positions_count"],
        "lots_count": meta["lots_count"],
        "data_quality": computed.get("data_quality"),
        "broker_reconciliation": computed.get("broker_reconciliation"),
        "accounting_nav": meta["accounting_nav"],
        "investable_nav": meta["investable_nav"],
        "totals": computed.get("totals"),
        "portfolio": raw,
        "computed": computed,
        "positions": computed.get("positions") or [],
    }


__all__ = [
    "load_portfolio_snapshot",
    "snapshot_fingerprint",
    "snapshot_metadata",
]
