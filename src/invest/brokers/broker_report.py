"""Offline audit views over synced broker portfolios: reconcile, history, diagnostics.

These commands never contact a broker. They read the private per-broker portfolio
documents, reuse the accounting reconciliation, and summarize snapshot ages and
configured capabilities so a human can review the sync state.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from ..portfolio.accounting import compute_portfolio, merge_fx_rates
from .capability_matrix import matrix
from .consolidate import ConsolidationError, consolidate_paths


def _load(paths: list[Path]) -> tuple[dict | None, list[Path]]:
    """Return a consolidated portfolio and the list of files that existed."""
    existing = [path for path in paths if Path(path).is_file()]
    if not existing:
        return None, []
    portfolio = consolidate_paths(existing)
    return portfolio, existing


def _reconcile_rows(computed: dict) -> list[dict]:
    rows = []
    for row in (computed.get("broker_reconciliation") or {}).get("accounts", []):
        net = row.get("broker_total_net_assets")
        computed_base = row.get("computed_total_base")
        diff = row.get("difference_base")
        pct = None
        if isinstance(diff, (int, float)) and isinstance(computed_base, (int, float)) and computed_base:
            pct = round(abs(diff) / abs(computed_base) * 100.0, 4)
        rows.append(
            {
                "account_id": row.get("account_id"),
                "currency": row.get("currency"),
                "broker_total": net,
                "computed_total_base": computed_base,
                "difference_base": diff,
                "difference_pct": pct,
                "tolerance_base": row.get("tolerance_base"),
                "status": row.get("status"),
                "evidence": row.get("source_batch_id"),
            }
        )
    return rows


def build_reconciliation(paths: list[Path], *, base_currency: str = "EUR", fx_rates: dict | None = None, tolerance: float = 1.0) -> dict:
    """Reconcile broker-reported totals against computed values for every account."""
    portfolio, existing = _load(paths)
    if portfolio is None:
        raise ConsolidationError("no synced broker portfolios are available to reconcile")
    if fx_rates:
        merge_fx_rates(portfolio, fx_rates)
    computed = compute_portfolio(portfolio, tolerance=tolerance)
    rows = _reconcile_rows(computed)
    # Attach broker-side cash / positions components from stored broker_totals.
    totals = {t.get("source_batch_id"): t for t in portfolio.get("broker_totals", []) if isinstance(t, dict)}
    for row in rows:
        total = totals.get(row.get("evidence"))
        if total:
            row["broker_cash"] = total.get("cash")
            row["broker_positions"] = total.get("positions_market_value")
            broker_value = total.get("total_net_assets")
            if isinstance(broker_value, (int, float)) and isinstance(total.get("cash"), (int, float)):
                cash_value = total.get("cash") or 0.0
                positions_value = total.get("positions_market_value")
                within = None
                if positions_value is not None:
                    within = abs(cash_value + positions_value - broker_value) <= max(0.5, abs(broker_value) * 0.0005)
                row["bridge_check"] = {"cash_plus_positions_equals_total": within}
    return {
        "status": (computed.get("broker_reconciliation") or {}).get("status"),
        "base_currency": base_currency,
        "files": [path.name for path in existing],
        "accounts": rows,
        "explanation": (
            "Residuals are timing/rounding/FX and independent-vs-broker valuation (bid/ask, base-currency "
            "conversion); not balancing adjustments. Broker cash + broker positions should sum to the broker "
            "total within rounding."
        ),
    }


def build_history(paths: list[Path]) -> dict:
    """Summarize snapshot coverage and effective dates per broker/account."""
    portfolio, existing = _load(paths)
    snapshots = (portfolio or {}).get("snapshots", [])
    by_account: dict[str, list[dict]] = {}
    for snapshot in snapshots:
        key = f"{snapshot.get('broker')}/{snapshot.get('account_id')}"
        by_account.setdefault(key, []).append(snapshot)
    now = datetime.now(UTC)
    accounts = []
    for key, rows in sorted(by_account.items()):
        dates = sorted(row.get("statement_date") for row in rows if row.get("statement_date"))
        latest = max(rows, key=lambda row: str(row.get("imported_at") or "")) if rows else None
        age_hours = None
        if latest and latest.get("imported_at"):
            try:
                age_hours = round((now - datetime.fromisoformat(str(latest["imported_at"]))).total_seconds() / 3600.0, 2)
            except ValueError:
                age_hours = None
        accounts.append(
            {
                "account": key,
                "snapshots": len(rows),
                "first_statement_date": dates[0] if dates else None,
                "latest_statement_date": dates[-1] if dates else None,
                "latest_retrieved_at": latest.get("imported_at") if latest else None,
                "age_hours": age_hours,
                "stale": (age_hours is not None and age_hours > 24.0),
                "eod_snapshot_id": latest.get("snapshot_id") if latest else None,
                "limitations": ["Gateway provides current snapshots; deep historical transaction ledger is not exposed read-only."],
            }
        )
    return {"files": [path.name for path in existing], "accounts": accounts}


def build_diagnostics(providers: tuple[str, ...] = ("ibkr_gateway", "etoro")) -> dict:
    """Report configured capabilities and what is not yet implemented."""
    report = {}
    for provider in providers:
        rows = matrix(provider)
        documented = [name for name, row in rows.items() if row.get("officially_documented")]
        implemented = [name for name, row in rows.items() if row.get("implemented")]
        missing = [name for name, row in rows.items() if row.get("officially_documented") and not row.get("implemented")]
        report[provider] = {"documented": documented, "implemented": implemented, "documented_not_implemented": missing}
    return report


def build_identity_coverage(paths: list[Path], *, base_currency: str = "EUR", fx_rates: dict | None = None) -> dict:
    """Report how many positions (count and NAV share) have resolved instrument identity."""
    portfolio, existing = _load(paths)
    if portfolio is None:
        return {"files": [], "brokers": {}, "note": "no synced broker portfolios"}
    if fx_rates:
        merge_fx_rates(portfolio, fx_rates)
    rates = {}
    for row in portfolio.get("fx_rates", []) if isinstance(portfolio.get("fx_rates"), list) else []:
        if isinstance(row, dict) and row.get("currency"):
            rates[str(row["currency"]).upper()] = row.get("rate")
    for currency, payload in (portfolio.get("fx_rates") if isinstance(portfolio.get("fx_rates"), dict) else {}).items():
        if isinstance(payload, dict):
            rates[str(currency).upper()] = payload.get("rate")
    instruments = portfolio.get("instruments", {})
    broker_stats = {}
    for lot in portfolio.get("lots", []):
        account_id = lot.get("account_id")
        account = portfolio.get("accounts", {}).get(account_id, {})
        broker = account.get("broker") or "unknown"
        stats = broker_stats.setdefault(broker, {"positions": 0, "resolved": 0, "value_total": 0.0, "value_resolved": 0.0})
        stats["positions"] += 1
        inst = instruments.get(lot.get("instrument_id"), {})
        resolved = bool(inst.get("identity_resolved") or inst.get("isin") or inst.get("symbol"))
        if resolved:
            stats["resolved"] += 1
        value = lot.get("market_value")
        if isinstance(value, (int, float)):
            currency = str(lot.get("market_value_currency") or account.get("base_currency") or base_currency).upper()
            rate = 1.0 if currency == base_currency.upper() else rates.get(currency)
            if rate:
                stats["value_total"] += value * rate
                if resolved:
                    stats["value_resolved"] += value * rate
    result = {}
    for broker, stats in broker_stats.items():
        count_pct = round(stats["resolved"] / stats["positions"] * 100.0, 2) if stats["positions"] else 0.0
        nav_pct = round(stats["value_resolved"] / stats["value_total"] * 100.0, 2) if stats["value_total"] else None
        result[broker] = {"positions": stats["positions"], "resolved": stats["resolved"], "count_pct": count_pct, "nav_pct": nav_pct}
    return {"files": [p.name for p in existing], "brokers": result}


def render_reconciliation_text(report: dict) -> str:
    """Render reconciliation rows as aligned text."""
    lines = [f"Broker reconciliation: {report['status']} (base {report['base_currency']})", f"files: {', '.join(report['files'])}"]
    for row in report["accounts"]:
        cash = row.get("broker_cash")
        positions = row.get("broker_positions")
        lines.append(
            f"- {row['account_id']} [{row['currency']}]: broker={row['broker_total']} (cash={cash}, positions={positions}) "
            f"computed_base={row['computed_total_base']} diff={row['difference_base']} pct={row['difference_pct']} status={row['status']}"
        )
    if report.get("explanation"):
        lines.append(f"note: {report['explanation']}")
    return "\n".join(lines) + "\n"


def render_history_text(report: dict) -> str:
    """Render history coverage as text."""
    lines = [f"Broker history coverage (files: {', '.join(report['files'])})"]
    for row in report["accounts"]:
        lines.append(
            f"- {row['account']}: snapshots={row['snapshots']} first={row['first_statement_date']} latest={row['latest_statement_date']} age_hours={row.get('age_hours')} stale={row.get('stale')}"
        )
        for note in row["limitations"]:
            lines.append(f"    note: {note}")
    return "\n".join(lines) + "\n"


def render_diagnostics_text(report: dict) -> str:
    """Render capability diagnostics as text."""
    lines = ["Broker diagnostics (documented vs implemented)"]
    for provider, item in report.items():
        lines.append(f"{provider}: implemented {len(item['implemented'])}/{len(item['documented'])} documented")
        if item["documented_not_implemented"]:
            lines.append(f"  documented_not_implemented: {', '.join(item['documented_not_implemented'])}")
    return "\n".join(lines) + "\n"
