# pylint: disable=line-too-long,duplicate-code,missing-function-docstring
# ruff: noqa: E501
"""Text views for portfolio inventory, breakdowns, concentration, reconciliation and data quality."""

from __future__ import annotations

from ..formatting import format_number, format_percent_points


def _fmt(value, digits=2, suffix=""):
    return format_number(value, digits, suffix)


def _pct(value, digits=2):
    # Raises on malformed input, matching the previous local implementation.
    return format_percent_points(value, digits, thousands=True, on_error="raise")


def render_portfolio_overview(report: dict) -> str:
    totals = report.get("totals") or {}
    lines = [
        f"Portfolio {report.get('portfolio_id')} overview (base currency {report.get('base_currency')}, as of {report.get('as_of')})",
        f"Total net assets: {_fmt(totals.get('total_net_assets'))} | Invested value: {_fmt(totals.get('invested_value'))} | Liquid value: {_fmt(totals.get('liquid_value'))} | Available cash: {_fmt(totals.get('available_cash'))}",
        f"Cash: settled {_fmt(totals.get('settled_cash'))}, unsettled {_fmt(totals.get('unsettled_cash'))}, unclassified {_fmt(totals.get('unclassified_cash'))}, reserved {_fmt(totals.get('reserved_cash'))}, locked {_fmt(totals.get('locked_cash'))}, total {_fmt(totals.get('total_cash'))}",
        f"Locked/restricted positions: {_fmt(totals.get('locked_or_restricted_positions_value'))} | Illiquid/restricted total: {_fmt(totals.get('illiquid_or_restricted_value'))}",
        f"Accounts: {len(report.get('accounts') or {})} | Positions/lots: {len(report.get('positions') or [])} | Cash positions: {len(report.get('cash_positions') or [])}",
        f"Broker reconciliation: {((report.get('broker_reconciliation') or {}).get('status'))} | Data quality: {((report.get('data_quality') or {}).get('status'))} | Validation: {((report.get('validation') or {}).get('status'))}",
        f"Eligibility: {report.get('eligibility_summary')}",
        "",
        "Top issuer concentration (direct positions; fund look-through excluded):",
    ]
    for row in (report.get("issuer_concentration") or [])[:10]:
        lines.append(
            f"- {row.get('issuer_name')} ({row.get('issuer_id')}): {_fmt(row.get('value'))} = {_pct(row.get('weight_pct'))} of NAV, {_pct(row.get('weight_of_invested_pct'))} of invested; listings {row.get('listing_ids')}"
        )
    return "\n".join(lines) + "\n"


def render_portfolio_accounts(report: dict) -> str:
    lines = [f"Accounts ({report.get('base_currency')}, as of {report.get('as_of')})"]
    for aid, row in (report.get("accounts") or {}).items():
        lines.append(
            f"- {aid} ({row.get('broker')}/{row.get('account_type')}, {row.get('currency')}): NAV {_fmt(row.get('total_net_assets'))}, invested {_fmt(row.get('invested_value'))}, "
            f"liquid positions {_fmt(row.get('liquid_positions_value'))}, settled cash {_fmt(row.get('settled_cash'))}, unsettled {_fmt(row.get('unsettled_cash'))}, reserved {_fmt(row.get('reserved_cash'))}, available {_fmt(row.get('available_cash'))}, positions {row.get('positions_count')}"
        )
    lines.append("Broker reconciliations:")
    for rec in (report.get("broker_reconciliation") or {}).get("accounts") or []:
        lines.append(
            f"- {rec.get('account_id')}: broker {_fmt(rec.get('broker_total_base'))} vs computed {_fmt(rec.get('computed_total_base'))}; difference {_fmt(rec.get('difference_base'))}; status {rec.get('status')}"
        )
    return "\n".join(lines) + "\n"


def render_breakdown(title: str, data: dict) -> str:
    lines = [title]
    for key, row in (data or {}).items():
        lines.append(f"- {key}: {_fmt(row.get('value'))} ({_pct(row.get('weight_pct'))}) [{row.get('count')} positions]")
    return "\n".join(lines) + "\n"


def render_portfolio_issuers(report: dict) -> str:
    lines = [f"Issuer concentration ({report.get('base_currency')}, as of {report.get('as_of')})"]
    for row in report.get("issuer_concentration") or []:
        lines.append(
            f"- {row.get('issuer_name')} ({row.get('issuer_id')}): value {_fmt(row.get('value'))}, {_pct(row.get('weight_pct'))} of NAV, {_pct(row.get('weight_of_invested_pct'))} of invested; lots {row.get('lots')}; listings {row.get('listing_ids')}"
        )
    return "\n".join(lines) + "\n"


def render_portfolio_data_quality(report: dict) -> str:
    dq = report.get("data_quality") or {}
    lines = [
        f"Portfolio data quality: {dq.get('status')}",
        f"Imports/provenance: {len(dq.get('imports') or [])} batches, {dq.get('raw_rows_preserved')} raw rows preserved",
        f"Missing information: {dq.get('missing_information')}",
    ]
    for severity in ("errors", "warnings", "info"):
        lines.append(f"{severity}: {len(dq.get(severity) or [])}")
        for issue in dq.get(severity) or []:
            lines.append(f"- [{issue.get('type')}] {issue.get('message')}")
    lines.append("Provenance:")
    for imp in dq.get("imports") or []:
        lines.append(f"- {imp.get('import_id')}: {imp.get('broker')} {imp.get('source_file')} sha256={imp.get('source_sha256')} rows={imp.get('row_count')} imported_at={imp.get('imported_at')}")
    return "\n".join(lines) + "\n"


def render_portfolio_validation(report: dict) -> str:
    validation = report.get("validation") or {}
    lines = [f"Portfolio validation: {validation.get('status')}", f"Broker reconciliation: {((report.get('broker_reconciliation') or {}).get('status'))}"]
    for rec in (report.get("broker_reconciliation") or {}).get("accounts") or []:
        lines.append(f"- {rec}")
    for issue in validation.get("issues") or []:
        lines.append(f"- [{issue.get('severity')}/{issue.get('type')}] {issue.get('message')}")
    return "\n".join(lines) + "\n"


def render_portfolio_view(report: dict, view: str) -> str:  # pylint: disable=too-many-return-statements
    """Dispatch text view for a computed portfolio report."""
    if view == "overview":
        return render_portfolio_overview(report)
    if view == "accounts":
        return render_portfolio_accounts(report)
    if view == "asset-classes":
        return render_breakdown(f"Asset-class breakdown ({report.get('base_currency')})", report.get("asset_classes") or {})
    if view == "currencies":
        return render_breakdown(f"Currency exposure ({report.get('base_currency')})", report.get("currency_exposure") or {})
    if view == "exposures":
        return render_breakdown("Sector exposure", report.get("sector_exposure") or {}) + "\n" + render_breakdown("Geographical exposure", report.get("geography_exposure") or {})
    if view == "issuers":
        return render_portfolio_issuers(report)
    if view == "data-quality":
        return render_portfolio_data_quality(report)
    if view == "validate":
        return render_portfolio_validation(report)
    raise ValueError(f"unknown portfolio view: {view}")
