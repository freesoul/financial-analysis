"""Milestone 7.6 — portfolio intelligence for the daily briefing.

This module reconciles consecutive portfolio snapshots through the existing
authoritative accounting model, summarises risk changes by reusing the
existing risk/covariance/stress/factor engines, surfaces only
evidence-supported opportunities among current holdings and the persistent
watchlist, projects decision support through the existing decision services
(with explicit withheld states — never “do nothing” by default), and builds
concrete, deduplicated research priorities.

No trade is ever submitted, no expected return is invented, and a withheld
(diagnostic-only) valuation never becomes an authoritative opportunity.
"""

# pylint: disable=too-many-lines,too-many-branches,too-many-statements,too-many-locals,too-many-return-statements,broad-exception-caught,import-outside-toplevel,duplicate-code

from __future__ import annotations

from typing import Any

from .contracts import (
    DECISION_STATES,
    parse_datetime,
    priority_rank,
    round_or_none,
    sha256_json,
)

__all__ = [
    "assess_decisions",
    "assess_risk_changes",
    "build_research_priorities",
    "identify_opportunities",
    "portfolio_state_payload",
    "reconcile_portfolio_change",
]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _as_dict(value: Any) -> dict:
    """Return ``value`` when it is a dict, else an empty dict."""
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list:
    """Return ``value`` when it is a list, else an empty list."""
    return value if isinstance(value, list) else []


def _text(value: Any, *, limit: int = 200) -> str | None:
    """Return a bounded stripped string, or ``None``."""
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] if text else None


def _num(value: Any) -> float | None:
    """Coerce a finite non-boolean number, else ``None``."""
    return round_or_none(value, 10)


def _as_of_value(value: Any) -> str | None:
    """Return ISO text for an as_of supplied as datetime/date/str."""
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        try:
            return value.date().isoformat() if hasattr(value, "date") else value.isoformat()[:10]  # type: ignore[union-attr]
        except (AttributeError, TypeError, ValueError):  # pragma: no cover - defensive
            return str(value)[:30]
    return str(value)[:30] if str(value).strip() else None


def _compact(value: Any, *, depth: int = 0, limit: int = 8) -> Any:
    """Bound a value for compact JSON-safe outputs."""
    if isinstance(value, str):
        return value[:400]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if depth >= 3:
        return "..." if value else value
    if isinstance(value, list):
        return [_compact(item, depth=depth + 1, limit=limit) for item in value[:limit]]
    if isinstance(value, dict):
        return {str(key): _compact(val, depth=depth + 1, limit=limit) for key, val in list(value.items())[:16]}
    return str(value)[:400]


def _rel_change(current: float | None, previous: float | None) -> float | None:
    """Return fractional change, or ``None`` when unavailable."""
    if current is None or previous is None or previous == 0:
        return None
    return round_or_none(current / previous - 1.0, 6)


def _positions_by_issuer(computed: dict) -> dict[str, dict]:
    """Aggregate computed positions by issuer (value, weight, symbols)."""
    totals = _as_dict(computed.get("totals"))
    nav = _num(totals.get("total_net_assets"))
    grouped: dict[str, dict] = {}
    for position in _as_list(computed.get("positions")):
        if not isinstance(position, dict):
            continue
        issuer_id = _text(position.get("issuer_id") or position.get("symbol"), limit=80) or "unknown"
        row = grouped.setdefault(
            issuer_id,
            {
                "issuer_id": issuer_id,
                "ticker": position.get("symbol"),
                "name": position.get("issuer_name") or position.get("name"),
                "value": 0.0,
                "symbols": [],
                "restricted": False,
                "locked": False,
                "nontradable": False,
            },
        )
        value = _num(position.get("market_value_base")) or 0.0
        row["value"] = round_or_none(row["value"] + value, 6)
        if position.get("symbol") and position["symbol"] not in row["symbols"]:
            row["symbols"].append(position["symbol"])
        row["restricted"] = bool(row["restricted"] or position.get("restricted") or position.get("restricted_nontradable"))
        row["locked"] = bool(row["locked"] or position.get("locked"))
        row["nontradable"] = bool(row["nontradable"] or position.get("nontradable"))
    for row in grouped.values():
        row["weight"] = round_or_none(row["value"] / nav, 6) if nav not in (None, 0) else None
    return grouped


def _summaries_by_issuer(inventory: Any) -> dict[str, dict]:
    """Return inventory summaries keyed by issuer_id and ticker."""
    result: dict[str, dict] = {}
    if not isinstance(inventory, dict):
        return result
    companies = inventory.get("companies")
    if isinstance(companies, dict):
        for key, value in companies.items():
            if isinstance(value, dict) and "identity" in value:
                result[str(key)] = value
                issuer_id = _as_dict(value.get("identity")).get("issuer_id")
                ticker = _as_dict(value.get("identity")).get("ticker")
                if issuer_id:
                    result[str(issuer_id)] = value
                if ticker:
                    result[str(ticker)] = value
    for row in _as_list(inventory.get("issuers")):
        if isinstance(row, dict) and isinstance(row.get("summary"), dict):
            summary = row["summary"]
            identity = _as_dict(summary.get("identity"))
            for key in (row.get("issuer_id"), identity.get("issuer_id"), row.get("ticker"), identity.get("ticker")):
                if key:
                    result.setdefault(str(key), summary)
    for summary in _as_list(inventory.get("summaries")):
        if isinstance(summary, dict):
            identity = _as_dict(summary.get("identity"))
            for key in (identity.get("issuer_id"), identity.get("ticker")):
                if key:
                    result.setdefault(str(key), summary)
    return result


def _previous_companies(previous_state: Any) -> dict[str, dict]:
    """Return previous company states (company or portfolio payload shapes)."""
    if not isinstance(previous_state, dict):
        return {}
    if not previous_state.get("companies") and isinstance(previous_state.get("state_payload"), dict):
        return _previous_companies(previous_state["state_payload"])
    companies = previous_state.get("companies")
    result: dict[str, dict] = {}
    if isinstance(companies, dict):
        for key, value in companies.items():
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault("issuer_id", key)
                result[str(key)] = row
    elif isinstance(companies, list):
        for value in companies:
            if isinstance(value, dict) and value.get("issuer_id"):
                result[str(value["issuer_id"])] = value
    return result


def _is_synthetic_position(position: dict, portfolio: dict) -> bool:
    """Return whether a position is explicitly marked example/synthetic."""
    for container in (position, _as_dict(position.get("metadata")), _as_dict(position.get("instrument"))):
        for key in ("example", "synthetic", "is_example", "is_synthetic", "demo_asset"):
            if container.get(key) is True:
                return True
        kind = str(container.get("asset_kind") or container.get("source_kind") or "").casefold()
        if kind in ("example", "synthetic", "demo"):
            return True
        flags = container.get("flags")
        if isinstance(flags, list) and any(str(flag).casefold() in ("example", "synthetic", "demo") for flag in flags):
            return True
    instruments = _as_dict(portfolio.get("instruments")) if isinstance(portfolio, dict) else {}
    instrument = _as_dict(instruments.get(position.get("instrument_id")))
    if instrument:
        return _is_synthetic_position(instrument, {})
    return False


# ---------------------------------------------------------------------------
# Portfolio reconciliation & state payload
# ---------------------------------------------------------------------------


def portfolio_state_payload(snapshot: dict, computed: dict) -> dict:
    """Build the compact portfolio state persisted for the next briefing.

    Carries position weights/values, cash totals, sector/currency/geography
    exposures, restricted assets, identity and a ledger fingerprint so the
    next run can reconcile changes without re-reading broker history.
    """
    computed = _as_dict(computed)
    snapshot = _as_dict(snapshot)
    totals = _as_dict(computed.get("totals") or snapshot.get("totals"))
    grouped = _positions_by_issuer(computed)
    transactions = _as_list(snapshot.get("transactions") or computed.get("transactions"))
    ledger = {
        "transaction_count": len(transactions),
        "fingerprint": sha256_json(_compact(transactions, limit=50)) if transactions else None,
        "flow_sums": _flow_sums(transactions),
    }
    return {
        "schema": "m7_6_portfolio_state_v1",
        "portfolio_id": computed.get("portfolio_id") or snapshot.get("portfolio_id"),
        "base_currency": computed.get("base_currency") or snapshot.get("base_currency"),
        "as_of": computed.get("as_of") or snapshot.get("as_of"),
        "nav": totals.get("total_net_assets"),
        "totals": _compact(totals, limit=12),
        "positions": grouped,
        "weights": {key: row.get("weight") for key, row in grouped.items()},
        "cash": {
            "settled": totals.get("settled_cash"),
            "reserved": totals.get("reserved_cash"),
            "unsettled": totals.get("unsettled_cash"),
            "available": totals.get("available_cash"),
            "total": totals.get("total_cash"),
        },
        "exposures": {
            "currency": computed.get("currency_exposure") or snapshot.get("currency_exposure"),
            "sector": computed.get("sector_exposure") or snapshot.get("sector_exposure"),
            "geography": computed.get("geography_exposure") or snapshot.get("geography_exposure"),
            "issuer_concentration": computed.get("issuer_concentration") or snapshot.get("issuer_concentration"),
        },
        "restricted": computed.get("restricted_assets") or snapshot.get("restricted_assets"),
        "ledger": ledger,
        "snapshot_fingerprint": sha256_json({"positions": grouped, "totals": totals, "ledger": ledger["fingerprint"]}),
    }


def _flow_kind(transaction: dict) -> str:
    """Classify a transaction into a reconciliation flow bucket."""
    text = " ".join(str(transaction.get(key) or "") for key in ("type", "kind", "transaction_type", "description", "action")).casefold()
    if any(word in text for word in ("deposit", "contribution")):
        return "contributions"
    if "withdraw" in text:
        return "withdrawals"
    if "internal" in text and "transfer" in text:
        return "internal_transfers"
    if "dividend" in text:
        return "dividends"
    if "fee" in text or "commission" in text or "interest charge" in text:
        return "fees"
    if any(word in text for word in ("buy", "sell", "trade", "purchase")):
        return "trades"
    if "transfer" in text:
        return "internal_transfers"
    explicit = str(transaction.get("flow") or transaction.get("bucket") or "").casefold()
    return explicit if explicit in ("contributions", "withdrawals", "internal_transfers", "dividends", "fees", "trades") else "other"


def _flow_sums(transactions: list | None) -> dict:
    """Sum transaction flows by bucket (base-currency amounts when present)."""
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    for transaction in _as_list(transactions):
        if not isinstance(transaction, dict):
            continue
        bucket = _flow_kind(transaction)
        amount = _num(transaction.get("amount_base") or transaction.get("amount") or transaction.get("value_base") or transaction.get("net_amount"))
        if amount is None:
            continue
        sign = -1.0 if bucket == "withdrawals" and amount > 0 else 1.0
        sums[bucket] = round_or_none(sums.get(bucket, 0.0) + sign * amount, 6)
        counts[bucket] = counts.get(bucket, 0) + 1
    return {"sums": sums, "counts": counts}


def _previous_portfolio_view(previous_state: dict | None) -> dict:
    """Extract nav/positions/exposures from flexible previous payload shapes."""
    state = _as_dict(previous_state)
    portfolio_block = _as_dict(state.get("portfolio")) or state
    totals = _as_dict(portfolio_block.get("totals"))
    nav = _num(portfolio_block.get("nav") or totals.get("total_net_assets"))
    positions: dict[str, dict] = {}
    raw_positions = portfolio_block.get("positions")
    if isinstance(raw_positions, dict):
        for key, value in raw_positions.items():
            if isinstance(value, dict):
                positions[str(key)] = value
    elif isinstance(raw_positions, list):
        for value in raw_positions:
            if isinstance(value, dict):
                key = value.get("issuer_id") or value.get("symbol") or value.get("ticker")
                if key:
                    positions[str(key)] = value
    weights = portfolio_block.get("weights")
    if isinstance(weights, dict):
        for key, value in weights.items():
            if _num(value) is not None:
                positions.setdefault(str(key), {"issuer_id": key, "weight": value})
    exposures = _as_dict(portfolio_block.get("exposures") or _as_dict(portfolio_block.get("portfolio")).get("exposures"))
    return {
        "nav": nav,
        "positions": positions,
        "exposures": exposures or _as_dict(portfolio_block.get("exposure")),
        "totals": totals,
        "ledger": _as_dict(portfolio_block.get("ledger")),
        "raw": portfolio_block,
    }


def reconcile_portfolio_change(
    previous_portfolio_state: dict | None,
    current_snapshot: dict,
    *,
    portfolio: dict,
    computed: dict,
    transactions: list | None = None,
    as_of=None,
) -> dict:
    """Reconcile the current accounting snapshot against the previous state.

    Uses the authoritative ``computed`` accounting model.  Market returns,
    contributions, withdrawals, internal transfers, trades, dividends, fees
    and FX are distinguished only when transaction evidence supports it;
    otherwise performance is reported as unavailable with an explicit
    reason rather than claimed.  Material reconciliation failure (missing
    FX, broker discrepancy, synthetic/example assets, look-through counted
    in NAV) sets ``downstream_restricted`` so the orchestrator visibly
    restricts conclusions.
    """
    computed = _as_dict(computed)
    snapshot = _as_dict(current_snapshot)
    portfolio = _as_dict(portfolio)
    totals = _as_dict(computed.get("totals") or snapshot.get("totals"))
    nav = _num(totals.get("total_net_assets"))
    if nav is None:
        nav = _num(snapshot.get("nav"))
    prev = _previous_portfolio_view(previous_portfolio_state)
    is_baseline = previous_portfolio_state is None or (prev.get("nav") is None and not prev.get("positions"))
    restricted_block = _as_dict(computed.get("restricted_assets") or snapshot.get("restricted_assets"))
    investable_nav = _num(restricted_block.get("investable_nav"))
    lookthrough = _as_dict(computed.get("lookthrough_exposure") or snapshot.get("lookthrough_exposure"))
    downstream_reasons: list[str] = []

    synthetic_positions = []
    synthetic_value = 0.0
    for position in _as_list(computed.get("positions")):
        if isinstance(position, dict) and _is_synthetic_position(position, portfolio):
            synthetic_positions.append(
                {
                    "issuer_id": position.get("issuer_id"),
                    "symbol": position.get("symbol"),
                    "value": position.get("market_value_base"),
                    "reason": "explicitly marked example/synthetic; excluded from real-portfolio totals",
                }
            )
            synthetic_value += _num(position.get("market_value_base")) or 0.0
    if synthetic_positions:
        downstream_reasons.append("synthetic_or_example_assets_excluded_from_real_portfolio")

    data_quality = _as_dict(computed.get("data_quality"))
    missing_fx = _as_list(data_quality.get("missing_fx")) or [
        issue for issue in _as_list(_as_dict(computed.get("validation")).get("issues")) if isinstance(issue, dict) and issue.get("type") == "missing_fx_rate"
    ]
    if missing_fx:
        downstream_reasons.append("missing_fx_rates")

    broker = _as_dict(computed.get("broker_reconciliation"))
    if broker.get("status") == "discrepancy":
        downstream_reasons.append("broker_reconciliation_discrepancy")

    validation_status = _as_dict(computed.get("validation")).get("status")
    # Only hard-fail statuses restrict; warnings are reported, not hidden.
    if str(validation_status).casefold() in ("error", "failed", "fail"):
        downstream_reasons.append(f"accounting_validation_{validation_status}")

    lookthrough_in_nav = lookthrough.get("included_in_nav") is True
    if lookthrough_in_nav:
        downstream_reasons.append("lookthrough_double_counted_in_nav")

    # Flow reconciliation (only with transaction evidence; absence stays None, never zero).
    raw_transactions = transactions if transactions is not None else snapshot.get("transactions")
    if raw_transactions is None:
        raw_transactions = portfolio.get("transactions")
    txn_rows = None if raw_transactions is None else _as_list(raw_transactions)
    flows = _flow_sums(txn_rows or [])
    flow_sums = flows.get("sums") or {}
    reconciliation: dict[str, Any] = {
        "previous_nav": prev.get("nav"),
        "current_nav": nav,
        "nav_change": round_or_none(nav - prev["nav"], 6) if nav is not None and prev.get("nav") is not None else None,
        "contributions": flow_sums.get("contributions", 0.0) if txn_rows is not None else None,
        "withdrawals": flow_sums.get("withdrawals", 0.0) if txn_rows is not None else None,
        "internal_transfers": flow_sums.get("internal_transfers", 0.0) if txn_rows is not None else None,
        "trades_net": flow_sums.get("trades", 0.0) if txn_rows is not None else None,
        "dividends": flow_sums.get("dividends", 0.0) if txn_rows is not None else None,
        "fees": flow_sums.get("fees", 0.0) if txn_rows is not None else None,
        "fx_effect": None,
        "market_return": None,
        "unexplained_residual": None,
        "performance_status": "unavailable",
        "performance_reason": None,
        "transaction_count": len(txn_rows or []),
    }
    if is_baseline:
        reconciliation["performance_reason"] = "baseline: no previous portfolio state; no performance claimed"
    elif reconciliation["nav_change"] is None:
        reconciliation["performance_reason"] = "unavailable: previous or current NAV missing"
    elif not txn_rows:
        reconciliation["performance_reason"] = (
            "unavailable: transaction history insufficient to separate market returns from deposits, "
            "contributions, withdrawals, trades, dividends, fees and FX; actual investment performance not claimed"
        )
        reconciliation["unexplained_residual"] = reconciliation["nav_change"]
    else:
        known_flows = (reconciliation["contributions"] or 0.0) + (reconciliation["withdrawals"] or 0.0) + (reconciliation["dividends"] or 0.0) - abs(reconciliation["fees"] or 0.0)
        residual = round_or_none(reconciliation["nav_change"] - known_flows, 6)
        reconciliation["unexplained_residual"] = residual
        reconciliation["performance_reason"] = (
            "residual after recorded external flows; labelled unexplained (market/FX/trade effects not separately evidenced) rather than claimed as investment performance"
        )
        reconciliation["market_return"] = None

    current_grouped = _positions_by_issuer(computed)
    position_changes: list[dict] = []
    if not is_baseline:
        all_keys = sorted(set(current_grouped) | set(prev.get("positions") or {}))
        for key in all_keys:
            curr = current_grouped.get(key)
            prev_pos = (prev.get("positions") or {}).get(key) or {}
            prev_value = _num(prev_pos.get("value") or prev_pos.get("market_value_base"))
            prev_weight = _num(prev_pos.get("weight"))
            curr_value = curr.get("value") if curr else None
            curr_weight = curr.get("weight") if curr else None
            if curr and prev_value is None and prev_weight is None and key in current_grouped:
                kind = "new_holding"
            elif not curr and (prev_value or prev_weight):
                kind = "closed_or_reduced_to_zero"
            elif curr and prev_value is not None and _num(curr_value) is not None and abs(curr_value - prev_value) > 0.01:
                kind = "position_increased" if curr_value > prev_value else "position_reduced"
            else:
                continue
            position_changes.append(
                {
                    "issuer_id": key,
                    "ticker": (curr or {}).get("ticker") or prev_pos.get("ticker") or prev_pos.get("symbol"),
                    "kind": kind,
                    "previous_value": prev_value,
                    "current_value": curr_value,
                    "previous_weight": prev_weight,
                    "current_weight": curr_weight,
                    "weight_change": round_or_none(curr_weight - prev_weight, 6) if curr_weight is not None and prev_weight is not None else None,
                }
            )

    def _exposure_diff(current_value: Any, previous_value: Any) -> dict:
        curr_map = current_value if isinstance(current_value, dict) else {}
        prev_map = previous_value if isinstance(previous_value, dict) else {}
        diffs = {}
        for key in sorted(set(curr_map) | set(prev_map)):
            curr_val = curr_map.get(key)
            prev_val = prev_map.get(key)
            curr_weight = curr_val.get("weight_pct") if isinstance(curr_val, dict) else _num(curr_val)
            prev_weight = prev_val.get("weight_pct") if isinstance(prev_val, dict) else _num(prev_val)
            if curr_weight is not None and prev_weight is not None:
                diffs[key] = round_or_none(curr_weight - prev_weight, 6)
            elif curr_weight is not None or prev_weight is not None:
                diffs[key] = {"current": curr_weight, "previous": prev_weight}
        return diffs

    exposures = {
        "currency": computed.get("currency_exposure") or snapshot.get("currency_exposure"),
        "sector": computed.get("sector_exposure") or snapshot.get("sector_exposure"),
        "geography": computed.get("geography_exposure") or snapshot.get("geography_exposure"),
        "issuer_concentration": computed.get("issuer_concentration") or snapshot.get("issuer_concentration"),
    }
    prev_exposures = prev.get("exposures") or {}
    concentration_changes = (
        {
            "currency": _exposure_diff(exposures.get("currency"), prev_exposures.get("currency")),
            "sector": _exposure_diff(exposures.get("sector"), prev_exposures.get("sector")),
            "geography": _exposure_diff(exposures.get("geography"), prev_exposures.get("geography")),
        }
        if not is_baseline
        else {}
    )

    combined = lookthrough.get("combined_issuer_exposure")
    return {
        "status": "baseline" if is_baseline else "reconciled",
        "baseline": bool(is_baseline),
        "as_of": _as_of_value(as_of) or computed.get("as_of") or snapshot.get("as_of"),
        "base_currency": computed.get("base_currency") or snapshot.get("base_currency") or portfolio.get("base_currency"),
        "accounting_nav": nav,
        "investable_nav": investable_nav,
        "conservative_nav": _num(restricted_block.get("conservative_recovery_adjusted_nav")),
        "available_capital": totals.get("available_cash"),
        "settled_cash": totals.get("settled_cash"),
        "reserved_cash": totals.get("reserved_cash"),
        "unsettled_cash": totals.get("unsettled_cash"),
        "broker_liquidity": {
            "available_cash": totals.get("available_cash"),
            "liquid_value": totals.get("liquid_value"),
            "broker_reconciliation_status": broker.get("status"),
        },
        "restricted_assets": _compact(restricted_block, limit=8),
        "restricted_value": restricted_block.get("restricted_value_base"),
        "synthetic_assets_excluded": synthetic_positions,
        "synthetic_value_excluded": round_or_none(synthetic_value, 6) if synthetic_positions else 0.0,
        "real_accounting_nav": round_or_none(nav - synthetic_value, 6) if synthetic_positions and nav is not None else nav,
        "exposures": _compact(exposures, limit=10),
        "factor_concentration": _compact(prev_exposures.get("factor"), limit=6) if prev_exposures.get("factor") else None,
        "lookthrough": {
            "verified": bool(lookthrough),
            "included_in_nav": bool(lookthrough_in_nav),
            "combined_exposure": _compact(combined, limit=8),
            "note": "Look-through is exposure-only and never added to NAV; fund holdings are counted once (no double count).",
        },
        "position_changes": position_changes,
        "concentration_changes": concentration_changes,
        "reconciliation": reconciliation,
        "unresolved_exposure": {
            "missing_fx_count": len(missing_fx),
            "broker_status": broker.get("status"),
            "validation_status": validation_status,
        },
        "downstream_restricted": bool(downstream_reasons),
        "downstream_reasons": downstream_reasons,
        "restrictions": downstream_reasons,
        "note": "Baseline establishes current state without invented performance." if is_baseline else "Performance is claimed only to the extent transaction evidence supports it.",
    }


# ---------------------------------------------------------------------------
# Risk changes
# ---------------------------------------------------------------------------


def _top_risk_contributors(computed: dict, factor_analysis: dict | None, risk_report: dict | None) -> list[dict]:
    """Return top holdings by weight / supplied risk contribution."""
    grouped = _positions_by_issuer(computed)
    rows = []
    contributions: dict[str, Any] = {}
    for source in (factor_analysis or {}, risk_report or {}):
        raw = source.get("risk_contributions") or source.get("contributions") or {}
        if isinstance(raw, dict):
            contributions.update(raw)
        rows_raw = source.get("marginal_risk") or source.get("risk_contribution_rows") or []
        for row in _as_list(rows_raw):
            if isinstance(row, dict) and row.get("issuer_id"):
                contributions[str(row["issuer_id"])] = row.get("risk_contribution") or row.get("contribution")
    for issuer_id, row in grouped.items():
        contribution = _num(contributions.get(issuer_id) or contributions.get(str(row.get("ticker"))))
        rows.append(
            {
                "issuer_id": issuer_id,
                "ticker": row.get("ticker"),
                "weight": row.get("weight"),
                "risk_contribution": contribution,
                "value": row.get("value"),
            }
        )
    rows.sort(key=lambda item: (-abs(item.get("risk_contribution") or item.get("weight") or 0.0), str(item.get("issuer_id"))))
    return rows[:10]


def assess_risk_changes(
    computed: dict,
    portfolio: dict,
    *,
    previous_state: dict | None = None,
    market_data: dict | None = None,
    analysis_map: dict | None = None,
    as_of=None,
    factor_analysis: dict | None = None,
    risk_report: dict | None = None,
) -> dict:
    """Summarise portfolio risk changes reusing existing risk engines.

    Supplied ``risk_report`` / ``factor_analysis`` results are reused as-is;
    otherwise the existing factor-exposure and market-risk engines run only
    when their inputs exist.  Missing market data is reported as
    unavailable with a reason.  Immediate price stress, fundamental
    intrinsic-value stress and multi-period cash-flow stress are kept in
    separate buckets and never summed into an incompatible combined loss.
    """
    computed = _as_dict(computed)
    portfolio = _as_dict(portfolio)
    results: dict[str, Any] = {}
    limitations: list[str] = []
    if factor_analysis is not None:
        results["factor_analysis"] = _compact(factor_analysis, limit=10)
    elif analysis_map or computed.get("positions"):
        try:
            from ..portfolio.factors import economic_factor_exposure_analysis  # pylint: disable=import-outside-toplevel

            factor_result = economic_factor_exposure_analysis(computed, portfolio, analysis_map or {}, market_data or {})
            results["factor_analysis"] = _compact(factor_result, limit=10)
        except Exception as exc:  # pragma: no cover - engine guards its own inputs
            limitations.append(f"factor analysis unavailable: {type(exc).__name__}: {exc}")
    if risk_report is not None:
        results["risk_report"] = _compact(risk_report, limit=10)
    elif market_data:
        try:
            from ..portfolio.risk_market import current_holdings_risk_metrics

            risk_result = current_holdings_risk_metrics(computed, market_data, as_of=parse_datetime(as_of).date() if parse_datetime(as_of) else None)
            results["risk_report"] = _compact(risk_result, limit=10)
        except Exception as exc:  # pragma: no cover - engine guards its own inputs
            limitations.append(f"market risk metrics unavailable: {type(exc).__name__}: {exc}")
    else:
        limitations.append("market risk metrics unavailable: no market_data supplied")

    # Stress only with existing factor/analysis inputs; never fabricate.
    stress_result = None
    stress_raw = None
    supplied_stress = _as_dict((risk_report or {}).get("stress")) if isinstance(risk_report, dict) else {}
    if supplied_stress:
        stress_result = supplied_stress
        stress_raw = supplied_stress
    elif analysis_map and computed.get("positions"):
        try:
            from ..portfolio.stress import stress_test

            stress_raw = stress_test(computed, portfolio, market_data or {}, analysis_results=analysis_map)
            stress_result = _compact(stress_raw, limit=10)
        except Exception as exc:  # pragma: no cover - engine guards its own inputs
            limitations.append(f"stress test unavailable: {type(exc).__name__}: {exc}")
    else:
        limitations.append("stress test unavailable: no analysis/factor inputs supplied to the existing stress engine")

    grouped = _positions_by_issuer(computed)
    top_weights = sorted((row for row in grouped.values() if row.get("value")), key=lambda row: -row["value"])[:5]
    prev = _previous_portfolio_view(previous_state)
    weight_changes = []
    for issuer_id, row in grouped.items():
        prev_pos = (prev.get("positions") or {}).get(issuer_id) or {}
        prev_weight = _num(prev_pos.get("weight"))
        if prev_weight is not None and row.get("weight") is not None:
            weight_changes.append(
                {
                    "issuer_id": issuer_id,
                    "ticker": row.get("ticker"),
                    "previous_weight": prev_weight,
                    "current_weight": row.get("weight"),
                    "change": round_or_none(row["weight"] - prev_weight, 6),
                }
            )
    factor_block = _as_dict(results.get("factor_analysis"))
    return {
        "status": "available" if (factor_block or results.get("risk_report")) else "unavailable",
        "as_of": _as_of_value(as_of) or computed.get("as_of"),
        "baseline": previous_state is None,
        "top_holdings_by_weight": _compact(top_weights, limit=5),
        "top_risk_contributors": _top_risk_contributors(computed, factor_analysis, risk_report),
        "weight_changes": weight_changes,
        "concentration": _compact(computed.get("issuer_concentration"), limit=8),
        "sector_exposure": _compact(computed.get("sector_exposure"), limit=8),
        "currency_exposure": _compact(computed.get("currency_exposure"), limit=8),
        "geography_exposure": _compact(computed.get("geography_exposure"), limit=8),
        "restricted_value": _as_dict(computed.get("restricted_assets")).get("restricted_value_base"),
        "factor_analysis": factor_block or None,
        "risk_report": results.get("risk_report"),
        "correlated_clusters": _compact(_first_factor_clusters(factor_block), limit=8),
        "stress": {
            "immediate_market_price_stress": _stress_bucket(stress_raw or stress_result, "immediate", "market_price"),
            "fundamental_intrinsic_value_stress": _stress_bucket(stress_raw or stress_result, "fundamental", "intrinsic"),
            "multi_period_cash_flow_stress": _stress_bucket(stress_raw or stress_result, "cash_flow", "multi_period"),
            "raw": _compact(stress_result, limit=8),
            "note": "Buckets are kept separate and never summed; incompatible losses are not combined or double counted.",
        },
        "diversification": {
            "assessment": _diversification_note(factor_block, risk_report),
            "apparent_diversification_under_stress": _as_dict((risk_report or {}).get("correlation")).get("stress_note") if isinstance(risk_report, dict) else None,
        },
        "unquantifiable_exposures": _unquantifiable(computed, factor_block),
        "limitations": limitations,
        "note": "Existing engines are reused; missing inputs are unavailable with reasons, never zero risk.",
    }


def _first_factor_clusters(factor_block: dict) -> Any:
    """Return shared-factor clusters from a factor-analysis result."""
    for key in ("factor_exposures", "shared_factors", "clusters", "exposures"):
        value = factor_block.get(key)
        if value:
            return value
    return None


def _stress_bucket(stress_result: Any, *tokens: str) -> Any:
    """Extract one separated stress bucket from production stress-engine output.

    The production engine returns scenarios keyed by market event (``equity_decline_20``,
    ``global_recession`` ...) with per-scenario ``methodology_results`` named
    ``A_immediate_mark_to_market``, ``B_fundamental_intrinsic_value`` and
    ``C_multi_period_cashflow``. Buckets stay separated and are never summed.
    """
    if not isinstance(stress_result, dict):
        return None

    def _norm(value: Any) -> str:
        return str(value or "").casefold().replace("_", "").replace(" ", "")

    token_norms = [_norm(token) for token in tokens]
    scenarios = stress_result.get("scenarios") or stress_result.get("results")
    if isinstance(scenarios, dict):
        rows: list[dict] = []
        for scenario_id, scenario in scenarios.items():
            if not isinstance(scenario, dict):
                continue
            methodology_results = scenario.get("methodology_results")
            if isinstance(methodology_results, dict):
                for method_key, method_value in methodology_results.items():
                    if any(token in _norm(method_key) for token in token_norms):
                        rows.append(
                            {
                                "scenario": scenario.get("label") or scenario.get("scenario_name") or scenario_id,
                                "scenario_id": scenario_id,
                                "methodology": method_key,
                                "summary": f"{method_key} stress result for {scenario.get('label') or scenario_id}; separated bucket, not summed",
                                "loss_pct_nav": scenario.get("loss_pct_nav"),
                                "result": _compact(method_value, limit=6),
                            }
                        )
        if rows:
            return rows[:10]
        for key, value in scenarios.items():
            if any(token in _norm(key) for token in token_norms):
                return _compact(value, limit=6)
        return None
    for key, value in stress_result.items():
        if any(token in _norm(key) for token in token_norms):
            return _compact(value, limit=6)
    return None


def _diversification_note(factor_block: dict, risk_report: dict | None) -> str:
    """Summarise diversification evidence without inventing correlations."""
    if isinstance(risk_report, dict) and risk_report.get("correlation"):
        return "Correlation/diversification evidence supplied by the existing risk engine; see risk_report."
    if factor_block:
        return "Shared economic-factor exposure is reported in factor_analysis; issuer-count diversification alone is not treated as genuine diversification."
    return "unavailable: no correlation or factor evidence supplied; genuine diversification cannot be asserted"


def _unquantifiable(computed: dict, factor_block: dict) -> list[dict]:
    """List exposures that cannot currently be quantified."""
    items: list[dict] = []
    unmapped = factor_block.get("unmapped") or factor_block.get("unmapped_exposures") if factor_block else None
    if unmapped:
        items.append({"kind": "unmapped_factor_exposure", "detail": _compact(unmapped, limit=5)})
    eligibility = _as_dict(computed.get("eligibility_summary"))
    without = eligibility.get("positions_without_analysis")
    if without:
        items.append({"kind": "positions_without_analysis", "count": without, "detail": "Issuer-level fundamental stress unavailable without company research"})
    missing_fx = _as_list(_as_dict(computed.get("data_quality")).get("missing_fx"))
    if missing_fx:
        items.append({"kind": "missing_fx", "count": len(missing_fx)})
    if not factor_block:
        items.append({"kind": "factor_exposure", "detail": "unavailable: no factor analysis available"})
    return items


# ---------------------------------------------------------------------------
# Opportunities
# ---------------------------------------------------------------------------


def _fundamentals_deteriorated(previous_latest: dict, current_latest: dict) -> bool:
    """Return whether revenue/operating income deteriorated materially."""
    for field in ("revenue", "operating_income"):
        change = _rel_change(_num(current_latest.get(field)), _num(previous_latest.get(field)))
        if change is not None and change <= -0.05:
            return True
    curr_margin = _num(current_latest.get("operating_margin"))
    prev_margin = _num(previous_latest.get("operating_margin"))
    return curr_margin is not None and prev_margin is not None and curr_margin - prev_margin <= -0.02


def _assessment_by_issuer(assessments: list | None) -> dict[str, dict]:
    """Index assessments by issuer_id and ticker."""
    result: dict[str, dict] = {}
    for row in _as_list(assessments):
        if isinstance(row, dict):
            for key in (row.get("issuer_id"), row.get("ticker")):
                if key:
                    result.setdefault(str(key), row)
    return result


def identify_opportunities(
    inventory,
    *,
    portfolio_exposure=None,
    watchlist=None,
    previous_state=None,
    conditions=None,
    assessments=None,
) -> list[dict]:
    """Surface evidence-supported opportunities in holdings/watchlist only.

    No global screening is performed.  A candidate needs a publishable
    (non-withheld) valuation or stored publishable expected return, price
    below intrinsic value, and no material fundamental deterioration.
    Withheld diagnostic valuations are never opportunities, and a quiet
    day correctly returns an empty list.
    """
    summaries = _summaries_by_issuer(inventory)
    assessment_map = _assessment_by_issuer(assessments)
    previous = _previous_companies(previous_state)
    scope_supplied = portfolio_exposure is not None or watchlist is not None
    exposure_map = portfolio_exposure if isinstance(portfolio_exposure, dict) else {}
    watch_keys = {str(row.get("ticker") or row.get("issuer_id")) for row in _as_list(watchlist) if isinstance(row, dict) and (row.get("ticker") or row.get("issuer_id"))} | {
        str(row) for row in _as_list(watchlist) if isinstance(row, str)
    }
    opportunities: list[dict] = []
    seen: set[str] = set()
    for key, summary in summaries.items():
        identity = _as_dict(summary.get("identity"))
        issuer_id = str(identity.get("issuer_id") or key)
        if issuer_id in seen:
            continue
        seen.add(issuer_id)
        ticker = identity.get("ticker")
        in_portfolio = issuer_id in exposure_map or str(ticker) in exposure_map if ticker else issuer_id in exposure_map
        on_watchlist = issuer_id in watch_keys or (ticker is not None and str(ticker) in watch_keys)
        # Stay inside the supplied portfolio/watchlist scope; no global screening. An
        # explicitly empty scope (empty dict/list) must fail closed, not open.
        if scope_supplied and not in_portfolio and not on_watchlist:
            continue
        valuation = _as_dict(summary.get("valuation"))
        publication = _as_dict(valuation.get("publication"))
        if publication.get("withheld") or valuation.get("diagnostic_only"):
            continue
        base_value = _num(valuation.get("base_value_per_share"))
        price = _num(valuation.get("market_price"))
        upside = _num(valuation.get("upside_downside"))
        assessment = assessment_map.get(issuer_id) or assessment_map.get(str(ticker or ""))
        expected = _as_dict((assessment or {}).get("expected_return_bounded")) if assessment else _as_dict(summary.get("expected_returns"))
        if expected.get("diagnostic_only") or expected.get("provisional") or expected.get("publishable") is False:
            expected = {}
        publishable = bool(publication.get("publishable") or _as_dict(summary.get("eligibility")).get("publishable"))
        prev_row = previous.get(issuer_id) or previous.get(str(ticker or ""))
        prev_summary = (prev_row or {}).get("summary") if isinstance(prev_row, dict) else None
        prev_latest = _as_dict(_as_dict((prev_summary or {}).get("fundamentals")).get("latest")) if isinstance(prev_summary, dict) else {}
        curr_latest = _as_dict(_as_dict(summary.get("fundamentals")).get("latest"))
        deteriorated = _fundamentals_deteriorated(prev_latest, curr_latest) if prev_latest else False
        price_decline_stable = False
        value_improvement = False
        if isinstance(prev_summary, dict):
            prev_valuation = _as_dict(prev_summary.get("valuation"))
            prev_price = _num(prev_valuation.get("market_price"))
            prev_base = _num(prev_valuation.get("base_value_per_share"))
            price_change = _rel_change(price, prev_price)
            price_decline_stable = bool(price_change is not None and price_change <= -0.05 and not deteriorated)
            value_improvement = bool(prev_base is not None and base_value is not None and base_value > prev_base and (price_change is None or price_change <= 0.02))
        qualifies = bool(publishable and base_value is not None and price not in (None, 0) and upside is not None and upside > 0.05 and not deteriorated)
        if not qualifies and not (price_decline_stable and publishable and base_value is not None):
            continue
        # Red flags that are currently critical/high block an opportunity claim.
        active_severe = [flag for flag in _as_list(summary.get("red_flags")) if isinstance(flag, dict) and str(flag.get("severity")).casefold() in ("critical", "high")]
        if active_severe and deteriorated:
            continue
        why: list[str] = []
        if upside is not None and upside > 0.05:
            why.append(f"publishable intrinsic value implies {upside:+.1%} upside/downside")
        if price_decline_stable:
            why.append("price decline with stable fundamentals vs previous briefing")
        if value_improvement:
            why.append("intrinsic value improved without a matching price rise")
        dependencies = [dep.get("factor_id") or dep.get("factor_label") for dep in _as_list(summary.get("dependencies")) if isinstance(dep, dict)]
        opportunities.append(
            {
                "issuer_id": issuer_id,
                "ticker": ticker,
                "issuer_name": identity.get("name"),
                "why_attention": "; ".join(why) or "publishable valuation below market price",
                "evidence": _compact(
                    {
                        "base_value_per_share": base_value,
                        "market_price": price,
                        "upside_downside": upside,
                        "currency": valuation.get("valuation_currency"),
                        "fundamentals_latest": curr_latest,
                        "expected_return": expected if expected.get("available") else "unavailable",
                    },
                    limit=8,
                ),
                "market_expectation": "unavailable: no market-expectation evidence supplied; price below intrinsic estimate is not an expectation claim",
                "what_could_invalidate": _compact(_as_list(_as_dict(summary.get("thesis")).get("evidence_basis")), limit=4) or "unavailable: stored invalidation conditions not present in summary",
                "principal_downside_risks": _compact([f.get("statement") for f in active_severe if isinstance(f, dict)], limit=4)
                or "unavailable: no active severe red flags stored; thesis risks require research",
                "already_in_portfolio": bool(in_portfolio),
                "redundancy": {
                    "shared_factors": dependencies,
                    "note": "unavailable: portfolio factor overlap requires factor analysis; shared factors listed from company dependencies",
                }
                if not in_portfolio
                else {"shared_factors": dependencies, "already_represented": True},
                "further_research_required": _compact(_as_list(_as_dict(summary.get("eligibility")).get("minimum_additional_evidence")), limit=5)
                or ["None stored; verify thesis invalidation conditions before any allocation decision"],
                "expected_return": expected if expected.get("available") and publishable else None,
                "allocation_eligible": _as_dict(summary.get("eligibility")).get("allocation_eligible"),
                "research_attractive_separate_from_allocation": True,
                "conditions": _compact(conditions or {}, limit=4),
                "classification": "investigate",
                "trade_submitted": False,
            }
        )
    return opportunities


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------


def _decision_state_from_classification(classification: str, *, inadequate: bool, restricted: bool, manual: bool) -> str:
    """Map legacy decision classifications onto DECISION_STATES."""
    lowered = str(classification or "").casefold()
    if restricted:
        return "manual_review_required"
    if lowered == "increase":
        return "investigate_increase"
    if lowered in ("reduce", "exit"):
        return "investigate_reduction"
    if lowered in ("maintain", "monitor"):
        return "no_change_justified"
    if manual:
        return "manual_review_required"
    if inadequate or lowered in ("insufficient evidence", "insufficient_evidence", ""):
        return "inadequate_research"
    return "await_information"


def _project_decision_report(decision_report: dict, computed: dict, constraints: dict | None) -> dict:
    """Project an existing decision-engine/integrated report without rerunning it."""
    grouped = _positions_by_issuer(computed)
    rows: list[dict] = []
    withheld: list[dict] = []
    decisions_raw = decision_report.get("decisions")
    decision_rows: list[dict] = []
    if isinstance(decisions_raw, dict):
        decision_rows = [row for row in _as_list(decisions_raw.get("decisions")) if isinstance(row, dict)]
    elif isinstance(decisions_raw, list):
        decision_rows = [row for row in decisions_raw if isinstance(row, dict)]
    if not decision_rows and isinstance(decision_report.get("rebalance"), dict):
        pass
    for row in decision_rows:
        issuer_id = str(row.get("issuer_id") or row.get("ticker") or "")
        classification = str(row.get("classification") or row.get("state") or "")
        restricted = bool(_as_dict(grouped.get(issuer_id)).get("restricted"))
        manual = classification.casefold() == "investigate"
        inadequate = classification.casefold() in ("insufficient evidence", "insufficient_evidence")
        state = _decision_state_from_classification(classification, inadequate=inadequate, restricted=restricted, manual=manual)
        if state in DECISION_STATES and classification.casefold() in ("increase", "reduce", "exit"):
            pass
        evidence = _compact(row.get("evidence") or row.get("rationale") or row.get("reason"), limit=5)
        item = {
            "issuer_id": issuer_id or None,
            "ticker": row.get("ticker") or _as_dict(grouped.get(issuer_id)).get("ticker"),
            "classification": classification,
            "state": state,
            "reason": _text(row.get("reason") or row.get("rationale"), limit=400),
            "evidence": evidence,
            "constraints": _compact(constraints or {}, limit=5),
            "prerequisites": _compact(row.get("blockers") or row.get("prerequisites") or [], limit=5),
            "action": "investigate" if state != "no_change_justified" else "none",
            "trade_submitted": False,
        }
        rows.append(item)
        if state in ("inadequate_research", "manual_review_required", "await_information", "infeasible_mandate"):
            withheld.append(item)
    states = [row["state"] for row in rows]
    if rows and all(state == "inadequate_research" for state in states):
        overall = "inadequate_research"
    elif any(state == "manual_review_required" for state in states):
        overall = "manual_review_required"
    elif any(state == "infeasible_mandate" for state in states):
        overall = "infeasible_mandate"
    elif rows and all(state == "no_change_justified" for state in states):
        overall = "no_change_justified"
    elif rows:
        overall = "await_information"
    else:
        overall = "inadequate_research"
    distinctions = {state: states.count(state) for state in sorted(set(states))}
    return {
        "status": overall,
        "overall_assessment": overall,
        "items": rows,
        "withheld": withheld,
        "distinctions": distinctions,
        "source": "existing_decision_report_projected_without_rerun",
        "note": "Projected from the supplied compatible decision report without rerun; no optimisation was rerun and no trade is submitted.",
    }


def _reconstruct_analysis(summary: dict) -> dict:
    """Reconstruct a minimal engine-shaped analysis from a compact summary."""
    valuation = _as_dict(summary.get("valuation"))
    market_price = valuation.get("market_price")
    return {
        "as_of": summary.get("as_of"),
        "ticker": _as_dict(summary.get("identity")).get("ticker"),
        "identity": summary.get("identity") or {},
        "profile": summary.get("identity") or {},
        "market": {"price": market_price, "price_currency": valuation.get("valuation_currency")},
        "valuation": {
            "base_value_per_share": valuation.get("base_value_per_share"),
            "price": market_price,
            "valuation_status": valuation.get("status"),
            "valuation_currency": valuation.get("valuation_currency"),
            "cost_of_capital": {"wacc": valuation.get("wacc"), "terminal_growth": valuation.get("terminal_growth")},
            "missing_information": valuation.get("missing_information"),
            "unresolved_claims": valuation.get("unresolved_claims"),
            "forecast": valuation.get("base_forecast"),
        },
        "eligibility": {
            "valuation_available": _as_dict(summary.get("eligibility")).get("valuation_available"),
            "point_estimate_publishable": _as_dict(summary.get("eligibility")).get("publishable"),
            "eligible_for_valuation_driven_allocation": _as_dict(summary.get("eligibility")).get("allocation_eligible"),
            "eligible_for_portfolio_risk_analysis": _as_dict(summary.get("eligibility")).get("eligible_for_portfolio_risk_analysis"),
            "manual_review_required": _as_dict(summary.get("eligibility")).get("manual_review_required"),
            "flags": _as_dict(summary.get("eligibility")).get("flags"),
        },
        "publication": {
            "point_estimate_publishable": _as_dict(valuation.get("publication")).get("publishable"),
            "authoritative_valuation_fields_withheld": _as_dict(valuation.get("publication")).get("withheld") or None,
        },
        "financial_package": {"company_inputs": {}},
    }


def assess_decisions(
    *,
    inventory,
    computed,
    portfolio,
    assessments=None,
    previous_state=None,
    research_coverage=None,
    constraints=None,
    eligibility=None,
    decision_report: dict | None = None,
    as_of=None,
) -> dict:
    """Assess whether positions warrant investigation, with withheld states.

    A compatible supplied ``decision_report`` is projected without
    rerunning optimisation.  Otherwise lightweight assessments are built
    through the existing ``build_security_assessment`` /
    ``market_baseline_assessment`` services, gated by eligibility
    permissions and research-plan blockers.  Insufficient research is
    reported as ``inadequate_research`` — never as an optimal do-nothing.
    """
    computed = _as_dict(computed)
    constraints = _as_dict(constraints)
    if isinstance(decision_report, dict) and decision_report:
        projected = _project_decision_report(decision_report, computed, constraints)
        projected["research_coverage"] = _compact(research_coverage, limit=6)
        return projected
    summaries = _summaries_by_issuer(inventory)
    grouped = _positions_by_issuer(computed)
    supplied = [row for row in _as_list(assessments) if isinstance(row, dict)]
    assessment_map = _assessment_by_issuer(supplied)
    eligibility_map = eligibility if isinstance(eligibility, dict) else {}

    # Build assessments through existing services when not supplied.
    built: list[dict] = []
    try:
        from ..portfolio.security_assessment import build_security_assessment, market_baseline_assessment
    except Exception:  # pragma: no cover - in-tree service must exist
        build_security_assessment = None  # type: ignore[assignment]
        market_baseline_assessment = None  # type: ignore[assignment]
    issuer_ids = sorted(set(grouped) | {str(row.get("issuer_id")) for row in supplied if row.get("issuer_id")})
    if not issuer_ids:
        issuer_ids = sorted({_as_dict(s.get("identity")).get("issuer_id") or "" for s in summaries.values() if _as_dict(s.get("identity")).get("issuer_id")})
    for issuer_id in issuer_ids:
        if not issuer_id or issuer_id == "unknown":
            continue
        if issuer_id in assessment_map:
            built.append(assessment_map[issuer_id])
            continue
        summary = summaries.get(issuer_id)
        position_row = grouped.get(issuer_id) or {}
        issuer_row = {
            "issuer_id": issuer_id,
            "ticker": position_row.get("ticker") or _as_dict((summary or {}).get("identity")).get("ticker"),
            "name": position_row.get("name") or _as_dict((summary or {}).get("identity")).get("name"),
        }
        positions = [row for row in _as_list(computed.get("positions")) if isinstance(row, dict) and str(row.get("issuer_id")) == issuer_id]
        if summary is not None and build_security_assessment is not None:
            try:
                built.append(build_security_assessment(issuer_row, _reconstruct_analysis(summary), None, positions))
                continue
            except Exception:  # pragma: no cover - fall through to baseline below
                pass
        if market_baseline_assessment is not None:
            try:
                built.append(
                    market_baseline_assessment(
                        issuer_row,
                        positions,
                        baseline_return=0.0,
                        base_currency=str(computed.get("base_currency") or _as_dict(portfolio).get("base_currency") or "EUR"),
                        reason="no_company_analysis_in_briefing_inventory",
                    )
                )
            except Exception:  # pragma: no cover - defensive
                built.append({"issuer_id": issuer_id, "ticker": issuer_row["ticker"], "status": "insufficient_evidence", "components": {}})

    # Research-plan blockers + eligibility permissions (existing services).
    blockers_by_issuer: dict[str, list[dict]] = {}
    try:
        from ..portfolio.research_plan import research_plan

        plan = research_plan(built, portfolio_nav=_num(_as_dict(computed.get("totals")).get("total_net_assets")) or 0.0)
        for row in _as_list(plan.get("research_priority")):
            if isinstance(row, dict) and row.get("issuer_id"):
                blockers_by_issuer[str(row["issuer_id"])] = _as_list(row.get("blocked_decisions"))
    except Exception:  # pragma: no cover - blocking is also derived below
        blockers_by_issuer = {}

    items: list[dict] = []
    withheld: list[dict] = []
    seen: set[str] = set()
    for assessment in built:
        issuer_id = str(assessment.get("issuer_id") or "")
        if not issuer_id or issuer_id in seen:
            continue
        seen.add(issuer_id)
        position_row = grouped.get(issuer_id) or {}
        summary = summaries.get(issuer_id) or summaries.get(str(assessment.get("ticker") or ""))
        restricted = bool(position_row.get("restricted") or position_row.get("nontradable"))
        # Permissions via the existing eligibility service when practical.
        permissions: dict = {}
        supplied_perm = eligibility_map.get(issuer_id) or eligibility_map.get(str(assessment.get("ticker") or ""))
        if isinstance(supplied_perm, dict):
            permissions = supplied_perm
        else:
            try:
                from ..portfolio.eligibility import action_permissions

                permissions = action_permissions(assessment, restricted=restricted)
            except Exception:  # pragma: no cover - fall back to assessment flags
                permissions = {}
        blockers = blockers_by_issuer.get(issuer_id) or _as_list(assessment.get("blocker_explanations"))
        expected = _as_dict(assessment.get("expected_return_bounded"))
        publishable = bool(_as_dict(assessment.get("eligibility")).get("point_estimate_publishable"))
        # Stored publishable expected returns in the summary are report values
        # from the existing engine; reuse them when the lightweight rebuilt
        # assessment could not recompute a bounded return from compact rows.
        summary_expected = _as_dict((summary or {}).get("expected_returns"))
        if not expected.get("available") and summary_expected.get("available") and not summary_expected.get("diagnostic_only"):
            expected = {
                "available": True,
                "expected_return_annual": summary_expected.get("expected_return_annual"),
                "source": "stored_in_analysis_summary",
            }
            publishable = publishable or bool(_as_dict((summary or {}).get("eligibility")).get("publishable"))
        inadequate = not (expected.get("available") and publishable)
        manual = bool(_as_dict(assessment.get("eligibility")).get("manual_review_required")) or any(
            isinstance(item, dict) and item.get("permission") == "requires_manual_review" for item in _as_list(_as_dict(permissions).get("actions", {}).values()) if isinstance(item, dict)
        )
        summary_flags = [f for f in _as_list((summary or {}).get("red_flags")) if isinstance(f, dict)]
        deteriorating = any(str(f.get("severity")).casefold() in ("critical", "high") for f in summary_flags)
        max_single = _num(constraints.get("max_single_position"))
        weight = _num(position_row.get("weight"))
        over_concentration = bool(max_single is not None and weight is not None and weight > max_single)
        if restricted:
            state = "manual_review_required"
            reason = "Restricted/inaccessible holding; never traded or used as funding. Manual review required."
            action_word = "none"
        elif deteriorating:
            state = "review_deteriorating_position"
            reason = "Active severe red-flag evidence requires investigation of the deteriorating position."
            action_word = "investigate"
        elif over_concentration:
            state = "rebalance_concentration"
            reason = f"Position weight {weight:.1%} exceeds the supplied constraint {max_single:.1%}."
            action_word = "investigate"
        elif inadequate:
            state = "inadequate_research"
            reason = "Insufficient publishable research/expected-return evidence; maintaining by default is not a justified no-change conclusion."
            action_word = "investigate"
        elif manual:
            state = "manual_review_required"
            reason = "Eligibility requires manual review before any change."
            action_word = "investigate"
        elif expected.get("available") and publishable and _num(expected.get("expected_return_annual")) is not None and (_num(expected.get("expected_return_annual")) or 0) > 0:
            state = "investigate_increase"
            reason = "Publishable expected-return evidence supports investigating an increase (allocation eligibility separately gated)."
            action_word = "investigate"
        else:
            state = "no_change_justified"
            reason = "Publishable evidence supports maintaining the position; no implementable improvement evidenced."
            action_word = "none"
        item = {
            "issuer_id": issuer_id,
            "ticker": assessment.get("ticker") or position_row.get("ticker"),
            "classification": state,
            "state": state,
            "reason": reason,
            "evidence": _compact(
                {
                    "assessment_status": assessment.get("status"),
                    "publishable": publishable,
                    "expected_return_available": bool(expected.get("available")),
                    "weight": weight,
                    "blockers": blockers,
                },
                limit=6,
            ),
            "constraints": _compact({"restricted": restricted, **constraints}, limit=6),
            "prerequisites": _compact(blockers, limit=6) or _compact(_as_list(assessment.get("minimum_additional_evidence")), limit=5),
            "action": action_word,
            "trade_submitted": False,
        }
        items.append(item)
        if state in ("inadequate_research", "manual_review_required", "await_information", "infeasible_mandate"):
            withheld.append(item)
    states = [row["state"] for row in items]
    if items and all(state == "inadequate_research" for state in states):
        overall = "inadequate_research"
    elif any(state == "manual_review_required" for state in states) and all(state in ("manual_review_required", "inadequate_research") for state in states):
        overall = "manual_review_required"
    elif any(state == "infeasible_mandate" for state in states):
        overall = "infeasible_mandate"
    elif items and all(state == "no_change_justified" for state in states):
        overall = "no_change_justified"
    elif not items:
        overall = "inadequate_research"
    else:
        overall = "await_information" if "await_information" in states else states[0]
    distinctions = {state: states.count(state) for state in sorted(set(states))}
    distinctions["note"] = (
        "no_change_justified (evidence supports holding) is distinct from no_implementable_improvement, "
        "inadequate_research (insufficient evidence — not a justified no-change conclusion), infeasible_mandate and manual_review_required."
    )
    if not items:
        distinctions["no_implementable_improvement"] = 0
    return {
        "status": overall,
        "overall_assessment": overall,
        "items": items,
        "withheld": withheld,
        "distinctions": distinctions,
        "research_coverage": _compact(research_coverage, limit=6),
        "previous_state_present": previous_state is not None,
        "as_of": _as_of_value(as_of) or computed.get("as_of"),
        "note": "Decision support only; no trades or orders are submitted. Insufficient research is never presented as a justified no-change conclusion.",
    }


# ---------------------------------------------------------------------------
# Research priorities
# ---------------------------------------------------------------------------


_QUESTION_TEMPLATES = (
    (
        "valuation",
        "Acquire or complete a publishable independent valuation for {ticker}: base value, scenarios, WACC/terminal assumptions and publication evidence are missing.",
    ),
    (
        "expected_returns",
        "Compute a publishable bounded expected return for {ticker} from the existing expected-return engine once valuation evidence is complete.",
    ),
    (
        "guidance",
        "Acquire current management guidance (metrics, periods, revisions/withdrawals and credibility) for {ticker}.",
    ),
    (
        "financials",
        "Acquire the latest reconciled financial statements for {ticker} (revenue, margins, cash flow, capex, debt/leases and diluted shares).",
    ),
    (
        "debt",
        "Acquire the latest debt/refinancing maturity schedule for {ticker} and reconcile it to stored debt/lease balances.",
    ),
    (
        "distributions",
        "Reconcile dividend/distribution disclosures for {ticker} (DPS, cadence, ex/pay dates and payer state).",
    ),
    (
        "red_flags",
        "Investigate the active red-flag evidence for {ticker}: {detail}",
    ),
    (
        "thesis",
        "Investigate whether deteriorating evidence for {ticker} reflects temporary investment/cycle effects versus structural competition or thesis-assumption failure.",
    ),
    (
        "events",
        "Verify whether the unresolved event applying to {ticker} applies to its current operations/equipment generations and quantify transmission evidence.",
    ),
)


def _research_age_days(summary: dict, as_of_text: str | None) -> int | None:
    """Return research age in days relative to the briefing cutoff."""
    summary_dt = parse_datetime(summary.get("as_of"))
    cutoff = parse_datetime(as_of_text) if as_of_text else summary_dt
    if summary_dt is None or cutoff is None:
        return None
    return max(0, (cutoff.date() - summary_dt.date()).days)


def build_research_priorities(
    *,
    inventory,
    portfolio_exposure=None,
    previous_state=None,
    events=None,
    conditions=None,
    constraints=None,
    plan_only: bool = False,
    decision_report=None,
) -> list[dict]:
    """Build highest-value missing-research priorities with concrete questions.

    Reuses the existing research-plan/blocker concepts where assessments are
    available through the inventory summaries, deduplicates attempted/failed
    research keys from the previous state (failed attempts are not repeated
    without new information), and never spends or acquires anything —
    ``plan_only`` previews the plan at zero cost.
    """
    summaries = _summaries_by_issuer(inventory)
    exposure_map = portfolio_exposure if isinstance(portfolio_exposure, dict) else {}
    previous = _previous_companies(previous_state)
    attempted: set[str] = set()
    if isinstance(previous_state, dict):
        raw_attempts = previous_state.get("research_attempts") or previous_state.get("attempted_research_keys")
        if isinstance(raw_attempts, (list, set)):
            attempted.update(str(item) for item in raw_attempts)
        elif isinstance(raw_attempts, dict):
            # Orchestrator persists {issuer_id: attempt_key} mappings.
            for item in raw_attempts.values():
                if isinstance(item, str):
                    attempted.add(item)
                elif isinstance(item, list):
                    attempted.update(str(entry) for entry in item)
    for row in previous.values():
        for key in _as_list(row.get("research_attempt_keys")):
            attempted.add(str(key))
    as_of_text = inventory.get("as_of") if isinstance(inventory, dict) else None
    event_by_issuer: dict[str, list[dict]] = {}
    for event in _as_list(events):
        if isinstance(event, dict):
            key = str(event.get("issuer_id") or event.get("ticker") or "")
            if key:
                event_by_issuer.setdefault(key, []).append(event)

    candidates: list[dict] = []

    def _add(
        issuer_id: str,
        ticker: str | None,
        kind: str,
        question: str,
        *,
        why: str,
        sensitivity: str,
        uncertainty: str,
        feasibility: str,
        gain: str,
        score: float,
        age_days: int | None,
        extra: dict | None = None,
    ):
        attempt_key = sha256_json({"issuer_id": issuer_id, "kind": kind, "question": question})[:24]
        if attempt_key in attempted:
            return
        exposure = exposure_map.get(issuer_id) or exposure_map.get(str(ticker or "")) or {}
        weight = _num(exposure.get("weight")) if isinstance(exposure, dict) else _num(exposure)
        candidates.append(
            {
                "issuer_id": issuer_id,
                "ticker": ticker,
                "kind": kind,
                "question": question,
                "why": why,
                "materiality": why,
                "decision_sensitivity": sensitivity,
                "research_age_days": age_days,
                "uncertainty": uncertainty,
                "feasibility": feasibility,
                "expected_information_gain": gain,
                "estimated_cost_eur": 0.0 if plan_only else None,
                "estimated_cost_note": "plan_only preview: no acquisition or expenditure" if plan_only else "unavailable: provider/AI cost not evidenced; no cost invented",
                "action": "preview_only_no_acquisition" if plan_only else "bounded_investigation_required_before_acquisition",
                "bounded_investigation_plan": question,
                "blocked": sensitivity != "none",
                "attempted": False,
                "attempt_key": attempt_key,
                "priority_score": round_or_none(score * (1.0 + (weight or 0.0) * 10.0), 6),
                "exposure_weight": weight,
                **(extra or {}),
            }
        )

    seen: set[str] = set()
    for key, summary in summaries.items():
        identity = _as_dict(summary.get("identity"))
        issuer_id = str(identity.get("issuer_id") or key)
        if issuer_id in seen:
            continue
        seen.add(issuer_id)
        ticker = _text(identity.get("ticker"), limit=20) or issuer_id
        exposure = exposure_map.get(issuer_id) or exposure_map.get(str(ticker)) or {}
        weight = _num(_as_dict(exposure).get("weight")) if isinstance(exposure, dict) else _num(exposure)
        material = 1.0 + (weight or 0.0) * 10.0
        age_days = _research_age_days(summary, as_of_text)
        valuation = _as_dict(summary.get("valuation"))
        eligibility = _as_dict(summary.get("eligibility"))
        publication = _as_dict(valuation.get("publication"))
        missing_bits = _as_list(valuation.get("missing_information")) + _as_list(eligibility.get("minimum_additional_evidence"))
        if not publication.get("publishable"):
            _add(
                issuer_id,
                ticker,
                "valuation",
                _QUESTION_TEMPLATES[0][1].format(ticker=ticker),
                why=f"Publication status {publication.get('status') or 'unavailable'} blocks authoritative valuation use; missing: {_compact(missing_bits, limit=3)}",
                sensitivity="increase_existing_position; valuation_driven_optimization",
                uncertainty="high",
                feasibility="medium",
                gain="high",
                score=material * 2.0,
                age_days=age_days,
            )
        guidance = _as_dict(summary.get("guidance"))
        if not guidance.get("available"):
            _add(
                issuer_id,
                ticker,
                "guidance",
                _QUESTION_TEMPLATES[2][1].format(ticker=ticker),
                why="No stored guidance/commitments to measure delivery against",
                sensitivity="maintain_existing_position monitoring",
                uncertainty="high",
                feasibility="high",
                gain="medium",
                score=material,
                age_days=age_days,
            )
        if guidance.get("withdrawals"):
            _add(
                issuer_id,
                ticker,
                "guidance_withdrawal",
                f"Determine why guidance was withdrawn for {ticker} and whether reissued guidance or results disclosure replaces it.",
                why=f"Withdrawn guidance stored: {_compact(guidance.get('withdrawals'), limit=2)}",
                sensitivity="thesis monitoring; maintain_existing_position",
                uncertainty="high",
                feasibility="medium",
                gain="high",
                score=material * 1.5,
                age_days=age_days,
            )
        fundamentals = _as_dict(summary.get("fundamentals"))
        latest = _as_dict(fundamentals.get("latest"))
        if not fundamentals.get("available"):
            _add(
                issuer_id,
                ticker,
                "financials",
                _QUESTION_TEMPLATES[3][1].format(ticker=ticker),
                why="No stored financial period rows for fundamentals monitoring",
                sensitivity="all valuation/reduction decisions",
                uncertainty="high",
                feasibility="high",
                gain="high",
                score=material * 2.0,
                age_days=age_days,
            )
        elif age_days is not None and age_days > 90:
            _add(
                issuer_id,
                ticker,
                "stale_financials",
                f"Update stale operating/financial evidence for {ticker} following the latest quarterly results (research age {age_days} days).",
                why=f"Stored research is {age_days} days old relative to the briefing cutoff",
                sensitivity="maintain_existing_position; thesis monitoring",
                uncertainty="medium",
                feasibility="high",
                gain="high",
                score=material * (1.0 + age_days / 365.0),
                age_days=age_days,
            )
        if latest.get("debt") is not None and not summary.get("debt_maturities"):
            _add(
                issuer_id,
                ticker,
                "debt",
                _QUESTION_TEMPLATES[4][1].format(ticker=ticker),
                why=f"Stored debt {latest.get('debt')} without a maturity/refinancing schedule",
                sensitivity="liquidity; reduce_for_risk_management assessment",
                uncertainty="medium",
                feasibility="high",
                gain="medium",
                score=material * 1.2,
                age_days=age_days,
            )
        distributions = _as_dict(summary.get("distributions"))
        if not distributions.get("available"):
            _add(
                issuer_id,
                ticker,
                "distributions",
                _QUESTION_TEMPLATES[5][1].format(ticker=ticker),
                why="No stored DPS/cadence/ex-pay evidence; distribution income cannot be monitored",
                sensitivity="maintain_existing_position income monitoring",
                uncertainty="medium",
                feasibility="high",
                gain="low",
                score=material * 0.5,
                age_days=age_days,
            )
        for flag in _as_list(summary.get("red_flags")):
            if isinstance(flag, dict) and str(flag.get("status")).casefold() not in ("clear", "resolved", "none", ""):
                _add(
                    issuer_id,
                    ticker,
                    "red_flags",
                    _QUESTION_TEMPLATES[6][1].format(ticker=ticker, detail=_text(flag.get("statement"), limit=200) or flag.get("id")),
                    why=f"Active red flag {flag.get('id')} severity {flag.get('severity')}",
                    sensitivity="increase_existing_position blocked pending review",
                    uncertainty="high",
                    feasibility="medium",
                    gain="high",
                    score=material * 1.8,
                    age_days=age_days,
                )
        for event in event_by_issuer.get(issuer_id, []) + event_by_issuer.get(str(ticker), []):
            lifecycle = str(event.get("lifecycle") or event.get("status") or "").casefold()
            if lifecycle in ("resolved", "disproved", "implemented"):
                continue
            _add(
                issuer_id,
                ticker,
                "events",
                (
                    f"Verify whether the unresolved event '{_text(event.get('title') or event.get('what_happened'), limit=160)}' "
                    f"applies to {ticker}'s current operations and what transmission evidence quantifies it."
                ),
                why="Unresolved event applicability blocks quantified transmission",
                sensitivity="thesis monitoring; maintain_existing_position",
                uncertainty="high",
                feasibility="medium",
                gain="high",
                score=material * 1.6,
                age_days=age_days,
            )
        for item in missing_bits[:5]:
            text = _text(item, limit=300)
            if text:
                _add(
                    issuer_id,
                    ticker,
                    "missing_information",
                    f"Verify and acquire: {text}",
                    why="Stored missing-information item blocks decision-grade research",
                    sensitivity="valuation/publication gate",
                    uncertainty="high",
                    feasibility="medium",
                    gain="high",
                    score=material * 1.4,
                    age_days=age_days,
                )

    # Decision-report research rows, when supplied, become concrete items.
    if isinstance(decision_report, dict):
        plan_block = decision_report.get("research_plan") or decision_report.get("research") or {}
        rows = _as_list(_as_dict(plan_block).get("research_priority") or _as_dict(plan_block).get("rows"))
        for row in rows:
            if not isinstance(row, dict):
                continue
            issuer_id = str(row.get("issuer_id") or "")
            ticker = _text(row.get("ticker"), limit=20) or issuer_id
            if not issuer_id:
                continue
            missing = row.get("missing_components") or []
            _add(
                issuer_id,
                ticker,
                "decision_report",
                f"Complete missing research components {missing} for {ticker} before dependent decisions.",
                why=f"Decision-report research priority score {row.get('priority_score')}",
                sensitivity="blocked_decisions in decision report",
                uncertainty=str(row.get("uncertainty") or "high"),
                feasibility="medium",
                gain="high",
                score=float(_num(row.get("priority_score")) or 1.0) * 10.0,
                age_days=None,
            )

    candidates.sort(key=lambda row: (-(row.get("priority_score") or 0.0), priority_rank("medium"), str(row.get("issuer_id"))))
    deduped: list[dict] = []
    seen_keys: set[str] = set()
    for index, row in enumerate(candidates, start=1):
        if row["attempt_key"] in seen_keys or row["question"] in seen_keys:
            continue
        seen_keys.add(row["attempt_key"])
        seen_keys.add(row["question"])
        row["rank"] = index
        row["constraints"] = _compact(constraints or {}, limit=4)
        row["conditions"] = _compact(conditions or {}, limit=4)
        deduped.append(row)
    return deduped
