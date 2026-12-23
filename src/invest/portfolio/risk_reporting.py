# pylint: disable=line-too-long,duplicate-code,too-many-branches,too-many-locals,too-many-statements,consider-using-enumerate,consider-using-generator,disallowed-name,missing-function-docstring
# ruff: noqa: E501
"""Consolidated M7.1 risk report, visualizations and JSON/Markdown/Excel exports."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from ..brokers.nav_bridge import build_nav_bridge
from ..valuation.workbook import write_xlsx
from .accounting import compute_portfolio
from .factors import economic_factor_exposure_analysis
from .readiness import assess_allocation_readiness
from .risk_market import (
    DEFAULT_RISK_CONFIG,
    _parse_date,
    current_holdings_risk_metrics,
    market_risk_correlation_analysis,
    performance_analysis,
)
from .stress import default_stress_scenarios, liquidity_analysis, stress_test


def _fmt(value, precision=2, suffix=""):
    if value is None:
        return "n/a"
    try:
        return f"{float(value):,.{precision}f}{suffix}"
    except (TypeError, ValueError):
        return str(value)


def _pct(value, precision=2):
    if value is None:
        return "n/a"
    try:
        return f"{float(value):,.{precision}f}%"
    except (TypeError, ValueError):
        return str(value)


def visualizations_svg(report: dict) -> dict:
    """Generate dependency-free SVG charts for correlation, drawdown, risk contribution and scenarios."""
    svgs = {}
    # Correlation heatmap
    corr = report.get("correlations") or {}
    asset_ids = corr.get("asset_ids") or []
    matrix = corr.get("correlation_matrix") or []
    cell = 34
    left = 170
    top = 80
    width = left + cell * max(1, len(asset_ids)) + 20
    height = top + cell * max(1, len(asset_ids)) + 20
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}"><rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="20" y="30" font-family="Arial" font-size="16" font-weight="bold">Portfolio correlation heatmap</text>',
    ]
    for j, label in enumerate(asset_ids):
        parts.append(
            f'<text x="{left + j * cell + cell / 2}" y="{top - 8}" font-family="Arial" font-size="9" text-anchor="end" transform="rotate(-55 {left + j * cell + cell / 2} {top - 8})">{label[:12]}</text>'
        )
    for i, row_label in enumerate(asset_ids):
        parts.append(f'<text x="{left - 8}" y="{top + i * cell + cell / 2 + 4}" font-family="Arial" font-size="9" text-anchor="end">{row_label[:16]}</text>')
        for j in range(len(asset_ids)):
            value = matrix[i][j] if i < len(matrix) and j < len(matrix[i]) else None
            if value is None:
                color = "#dddddd"
            elif value >= 0:
                intensity = min(1.0, float(value))
                color = f"rgb({255 - int(180 * intensity)},{120 + int(50 * (1 - intensity))},{110})"
            else:
                intensity = min(1.0, abs(float(value)))
                color = f"rgb({120},{150 + int(60 * (1 - intensity))},{255 - int(50 * intensity)})"
            parts.append(f'<rect x="{left + j * cell}" y="{top + i * cell}" width="{cell - 1}" height="{cell - 1}" fill="{color}"><title>{row_label} / {asset_ids[j]}: {value}</title></rect>')
            label = "" if value is None else f"{value:.2f}"
            parts.append(f'<text x="{left + j * cell + cell / 2}" y="{top + i * cell + cell / 2 + 3}" font-family="Arial" font-size="8" text-anchor="middle" fill="#111">{label}</text>')
    parts.append("</svg>")
    svgs["correlation_heatmap.svg"] = "".join(parts)
    # Drawdown chart
    perf = report.get("performance") or {}
    dd = (perf.get("risk") or {}).get("drawdown_series") or []
    w, h = 760, 260
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><rect width="100%" height="100%" fill="#ffffff"/><text x="20" y="28" font-family="Arial" font-size="16" font-weight="bold">Drawdown path</text>'
    ]
    if len(dd) >= 2:
        min_dd = min(float(v) for v in dd)
        min_dd = min(min_dd, -0.001)
        points = []
        for idx, value in enumerate(dd):
            x = 50 + idx * (w - 80) / max(1, len(dd) - 1)
            y = 50 + (float(value) / min_dd) * (h - 100)
            points.append(f"{x:.1f},{y:.1f}")
        parts.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="#b02a2a" stroke-width="2"/>')
        for level in (0.0, min_dd / 2, min_dd):
            y = 50 + (level / min_dd) * (h - 100)
            parts.append(f'<line x1="50" y1="{y:.1f}" x2="{w - 30}" y2="{y:.1f}" stroke="#e5e5e5"/><text x="8" y="{y + 4:.1f}" font-family="Arial" font-size="9">{level * 100:.1f}%</text>')
    else:
        parts.append('<text x="50" y="130" font-family="Arial" font-size="12">Insufficient return history for drawdown chart</text>')
    parts.append("</svg>")
    svgs["drawdown_chart.svg"] = "".join(parts)
    # Risk contributions bar chart
    stabilized = corr.get("stabilized_covariance") or {}
    contrib = stabilized.get("component_risk_pct") or []
    ids = corr.get("asset_ids") or []
    w, h = 760, max(220, 60 + 28 * max(1, len(ids)))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><rect width="100%" height="100%" fill="#ffffff"/><text x="20" y="28" font-family="Arial" font-size="16" font-weight="bold">Risk contributions (% of portfolio volatility)</text>'
    ]
    max_contrib = max([abs(float(v)) for v in contrib], default=0.0) or 1.0
    for idx, asset_id in enumerate(ids):
        value = float(contrib[idx]) if idx < len(contrib) else 0.0
        y = 48 + idx * 28
        bar_width = abs(value) / max_contrib * 500
        color = "#2a6fb0" if value >= 0 else "#b02a2a"
        x = 200 if value >= 0 else 200 - bar_width
        parts.append(
            f'<text x="190" y="{y + 15}" font-family="Arial" font-size="10" text-anchor="end">{asset_id[:20]}</text><rect x="{x:.1f}" y="{y}" width="{bar_width:.1f}" height="18" fill="{color}"/><text x="{210 + bar_width:.1f}" y="{y + 14}" font-family="Arial" font-size="10">{value * 100:.1f}%</text>'
        )
    parts.append("</svg>")
    svgs["risk_contributions.svg"] = "".join(parts)
    # Scenario comparison bar chart
    scenarios = (report.get("stress") or {}).get("scenario_comparison") or []
    w, h = 760, max(220, 70 + 26 * max(1, len(scenarios)))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><rect width="100%" height="100%" fill="#ffffff"/><text x="20" y="28" font-family="Arial" font-size="16" font-weight="bold">Scenario loss comparison (% of NAV)</text>'
    ]
    max_loss = max([abs(float(row.get("loss_pct_nav") or 0.0)) for row in scenarios], default=0.0) or 1.0
    for idx, row in enumerate(scenarios):
        loss_pct = float(row.get("loss_pct_nav") or 0.0)
        y = 46 + idx * 26
        bar = abs(loss_pct) / max_loss * 460
        color = "#b02a2a" if loss_pct >= 0 else "#2a8a55"
        parts.append(
            f'<text x="250" y="{y + 14}" font-family="Arial" font-size="10" text-anchor="end">{str(row.get("label") or row.get("scenario"))[:36]}</text><rect x="260" y="{y}" width="{bar:.1f}" height="17" fill="{color}"/><text x="{268 + bar:.1f}" y="{y + 13}" font-family="Arial" font-size="10">{loss_pct:.2f}%</text>'
        )
    parts.append("</svg>")
    svgs["scenario_comparison.svg"] = "".join(parts)
    return svgs


def _write_minimal_xlsx(report: dict, path: Path) -> None:
    """Write a valid XLSX workbook using only the standard library when openpyxl is unavailable."""
    sheets: list[tuple[str, list[list]]] = []
    totals = report.get("overview", {}).get("totals", {})
    sheets.append(
        ("Summary", [["Metric", "Value"], ["base_currency", report.get("base_currency")], ["as_of", report.get("as_of")], *[[k, v] for k, v in totals.items() if isinstance(v, (int, float, str))]])
    )
    perf = report.get("performance") or {}
    perf_rows = [["Metric", "Value"]]
    for key in (
        "performance_basis",
        "actual_history",
        "hypothetical_current_holdings",
        "time_weighted_return",
        "money_weighted_return_xirr",
        "realized_gains_base",
        "unrealized_gains_base",
        "dividends_and_distributions_base",
        "fees_base",
        "financing_costs_base",
        "fx_contribution",
        "local_currency_total_return",
        "benchmark_total_return",
        "excess_return_vs_benchmark",
    ):
        perf_rows.append([key, perf.get(key)])
    perf_rows.append([])
    perf_rows.append(["Period", "Portfolio return", "Benchmark return"])
    for idx, ret in enumerate(perf.get("period_returns") or []):
        b = (perf.get("benchmark_returns") or [None] * (idx + 1))[idx] if idx < len(perf.get("benchmark_returns") or []) else None
        perf_rows.append([idx + 1, ret, b])
    sheets.append(("Performance", perf_rows))
    risk = perf.get("risk") or {}
    sheets.append(
        (
            "RiskMetrics",
            [
                ["Metric", "Value"],
                *[[k, v] for k, v in (risk.get("metrics") or {}).items()],
                ["n_obs", risk.get("n_obs")],
                ["status", risk.get("status")],
                ["periods_per_year", risk.get("periods_per_year")],
            ],
        )
    )
    corr = report.get("correlations") or {}
    corr_rows = [["Asset", *(corr.get("asset_ids") or [])]]
    for idx, row in enumerate(corr.get("correlation_matrix") or []):
        corr_rows.append([(corr.get("asset_ids") or [])[idx] if idx < len(corr.get("asset_ids") or []) else idx, *row])
    sheets.append(("Correlations", corr_rows))
    cov = corr.get("stabilized_covariance") or {}
    if cov:
        rc = [["Asset", "Weight", "Marginal risk contribution", "Component risk contribution", "Percent of risk"]]
        # The covariance is estimated over its own eligible asset subset, which can be a
        # subset of the full correlation asset_ids; index by the covariance's asset ids.
        cov_ids = cov.get("asset_ids") or corr.get("asset_ids") or []
        weights = cov.get("weights") or []
        marginal = cov.get("marginal_risk_contribution") or []
        component = cov.get("component_risk_contribution") or []
        component_pct = cov.get("component_risk_pct") or []
        for idx, asset_id in enumerate(cov_ids):
            rc.append(
                [
                    asset_id,
                    weights[idx] if idx < len(weights) else None,
                    marginal[idx] if idx < len(marginal) else None,
                    component[idx] if idx < len(component) else None,
                    component_pct[idx] if idx < len(component_pct) else None,
                ]
            )
        sheets.append(("RiskContributions", rc))
    fe = [["Factor", "Allocated exposure base", "Share of NAV", "Verified quant base", "Assumption base", "Qualitative base", "Unresolved risk"]]
    for factor_id, row in (report.get("factors") or {}).get("factor_exposures", {}).items():
        fe.append(
            [
                factor_id,
                row.get("allocated_exposure_base"),
                row.get("share_of_nav"),
                (row.get("by_sensitivity_status") or {}).get("verified_quantitative"),
                (row.get("by_sensitivity_status") or {}).get("assumption_based"),
                (row.get("by_sensitivity_status") or {}).get("qualitative_unresolved"),
                row.get("unresolved_risk"),
            ]
        )
    sheets.append(("FactorExposures", fe))
    st = [["Scenario", "Label", "Loss base", "Loss % NAV", "Scenario value", "Unresolved exposure"]]
    for sid, row in (report.get("stress") or {}).get("scenarios", {}).items():
        st.append([sid, row.get("label"), row.get("loss_base"), row.get("loss_pct_nav"), row.get("scenario_value_base"), row.get("unresolved_exposure_base")])
    sheets.append(("StressScenarios", st))
    liq = report.get("liquidity") or {}
    lr = [["Liquidity metric", "Value"]]
    for key in (
        "immediately_available_cash_base",
        "settled_cash_base",
        "unsettled_cash_base",
        "reserved_cash_base",
        "locked_cash_base",
        "immediately_available_total_including_1d_assets_base",
        "effectively_liquid_value_base",
        "locked_or_restricted_position_value_base",
        "combined_requirement_base",
        "forced_sale_exposure_base",
        "shortfall_after_forced_sale_base",
        "cash_remaining_after_requirement_base",
        "can_meet_planned_withdrawal_and_requirement",
    ):
        lr.append([key, liq.get(key)])
    sheets.append(("Liquidity", lr))
    ar = [["Capability", "Status", "Eligible", "Decision use", "Blocking reasons", "Conditions"]]
    for name, entry in ((report.get("allocation_readiness") or {}).get("statuses") or {}).items():
        ar.append([name, entry.get("status"), entry.get("eligible"), entry.get("eligible_for_decision_use"), "; ".join(entry.get("blocking_reasons") or []), "; ".join(entry.get("conditions") or [])])
    sheets.append(("AllocationReadiness", ar))
    write_xlsx([{"name": name, "rows": rows} for name, rows in sheets], path)


def write_risk_excel(report: dict, path: Path) -> None:  # pylint: disable=too-many-branches,protected-access
    """Write a multi-sheet Excel workbook for the risk report, using openpyxl or standard-library fallback."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from openpyxl import Workbook  # pylint: disable=import-outside-toplevel
        from openpyxl.chart import BarChart, LineChart, Reference  # pylint: disable=import-outside-toplevel
    except ImportError:
        _write_minimal_xlsx(report, path)
        return
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Metric", "Value"])
    totals = report.get("overview", {}).get("totals", {})
    for key, value in totals.items():
        if isinstance(value, (int, float)):
            ws.append([key, value])
    ws.append(["base_currency", report.get("overview", {}).get("base_currency")])
    ws.append(["as_of", report.get("as_of")])
    perf = report.get("performance") or {}
    if perf:
        psheet = wb.create_sheet("Performance")
        psheet.append(["Metric", "Value"])
        for key in (
            "performance_basis",
            "actual_history",
            "hypothetical_current_holdings",
            "time_weighted_return",
            "money_weighted_return_xirr",
            "realized_gains_base",
            "unrealized_gains_base",
            "dividends_and_distributions_base",
            "fees_base",
            "financing_costs_base",
            "fx_contribution",
            "local_currency_total_return",
            "benchmark_total_return",
            "excess_return_vs_benchmark",
        ):
            psheet.append([key, perf.get(key)])
        psheet.append([])
        psheet.append(["Date", "Portfolio return", "Benchmark return"])
        for idx, ret in enumerate(perf.get("period_returns") or []):
            b = (perf.get("benchmark_returns") or [None] * (idx + 1))[idx] if idx < len(perf.get("benchmark_returns") or []) else None
            psheet.append([idx + 1, ret, b])
        if len(perf.get("period_returns") or []) > 1:
            chart = LineChart()
            chart.title = "Portfolio vs benchmark returns"
            data = Reference(psheet, min_col=2, max_col=3, min_row=len(getattr(psheet, "_cells", {})) - len(perf.get("period_returns") or []) - 1, max_row=psheet.max_row)
            chart.add_data(data, titles_from_data=True)
            psheet.add_chart(chart, "E5")
    risk = perf.get("risk") or {}
    rsheet = wb.create_sheet("RiskMetrics")
    rsheet.append(["Metric", "Value"])
    for key, value in (risk.get("metrics") or {}).items():
        rsheet.append([key, value])
    for key in ("n_obs", "status", "periods_per_year"):
        rsheet.append([key, risk.get(key)])
    corr = report.get("correlations") or {}
    csheet = wb.create_sheet("Correlations")
    csheet.append(["Asset", *(corr.get("asset_ids") or [])])
    for idx, row in enumerate(corr.get("correlation_matrix") or []):
        csheet.append([(corr.get("asset_ids") or [])[idx] if idx < len(corr.get("asset_ids") or []) else idx, *row])
    cov = corr.get("stabilized_covariance") or {}
    if cov:
        rc = wb.create_sheet("RiskContributions")
        rc.append(["Asset", "Weight", "Marginal risk contribution", "Component risk contribution", "Percent of risk"])
        # The covariance is estimated over its own eligible asset subset, which can be a
        # subset of the full correlation asset_ids; index by the covariance's asset ids.
        cov_ids = cov.get("asset_ids") or corr.get("asset_ids") or []
        weights = cov.get("weights") or []
        marginal = cov.get("marginal_risk_contribution") or []
        component = cov.get("component_risk_contribution") or []
        component_pct = cov.get("component_risk_pct") or []
        for idx, asset_id in enumerate(cov_ids):
            rc.append(
                [
                    asset_id,
                    weights[idx] if idx < len(weights) else None,
                    marginal[idx] if idx < len(marginal) else None,
                    component[idx] if idx < len(component) else None,
                    component_pct[idx] if idx < len(component_pct) else None,
                ]
            )
    fsheet = wb.create_sheet("FactorExposures")
    fsheet.append(["Factor", "Allocated exposure base", "Share of NAV", "Verified quant base", "Assumption base", "Qualitative base", "Unresolved risk"])
    for factor_id, row in (report.get("factors") or {}).get("factor_exposures", {}).items():
        fsheet.append(
            [
                factor_id,
                row.get("allocated_exposure_base"),
                row.get("share_of_nav"),
                (row.get("by_sensitivity_status") or {}).get("verified_quantitative"),
                (row.get("by_sensitivity_status") or {}).get("assumption_based"),
                (row.get("by_sensitivity_status") or {}).get("qualitative_unresolved"),
                row.get("unresolved_risk"),
            ]
        )
    ssheet = wb.create_sheet("StressScenarios")
    ssheet.append(["Scenario", "Label", "Loss base", "Loss % NAV", "Scenario value", "Unresolved exposure"])
    for sid, row in (report.get("stress") or {}).get("scenarios", {}).items():
        ssheet.append([sid, row.get("label"), row.get("loss_base"), row.get("loss_pct_nav"), row.get("scenario_value_base"), row.get("unresolved_exposure_base")])
    if len(getattr(ssheet, "_cells", {})) > 1:
        chart = BarChart()
        chart.title = "Scenario losses"
        data = Reference(ssheet, min_col=3, min_row=1, max_row=ssheet.max_row)
        cats = Reference(ssheet, min_col=1, min_row=2, max_row=ssheet.max_row)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        ssheet.add_chart(chart, "H2")
    lsheet = wb.create_sheet("Liquidity")
    liq = report.get("liquidity") or {}
    lsheet.append(["Liquidity metric", "Value"])
    for key in (
        "immediately_available_cash_base",
        "settled_cash_base",
        "unsettled_cash_base",
        "reserved_cash_base",
        "locked_cash_base",
        "immediately_available_total_including_1d_assets_base",
        "effectively_liquid_value_base",
        "locked_or_restricted_position_value_base",
        "combined_requirement_base",
        "forced_sale_exposure_base",
        "shortfall_after_forced_sale_base",
        "cash_remaining_after_requirement_base",
        "can_meet_planned_withdrawal_and_requirement",
    ):
        lsheet.append([key, liq.get(key)])
    if report.get("allocation_readiness"):
        ar_sheet = wb.create_sheet("AllocationReadiness")
        ar_sheet.append(["Capability", "Status", "Eligible", "Decision use", "Blocking reasons", "Conditions"])
        for name, entry in (report["allocation_readiness"].get("statuses") or {}).items():
            ar_sheet.append(
                [name, entry.get("status"), entry.get("eligible"), entry.get("eligible_for_decision_use"), "; ".join(entry.get("blocking_reasons") or []), "; ".join(entry.get("conditions") or [])]
            )
    wb.save(path)


def render_risk_markdown(report: dict, *, visualizations_dir: str | None = None) -> str:  # pylint: disable=too-many-branches,line-too-long
    """Render the consolidated risk report as Markdown."""
    lines = [f"# Portfolio Risk Report — {report.get('portfolio_id', 'portfolio')}"]
    overview = report.get("overview") or {}
    totals = overview.get("totals") or {}
    lines.append(
        f"- As of: **{report.get('as_of')}**; base currency **{report.get('base_currency')}**; current portfolio value **{_fmt(totals.get('total_net_assets'), 2)} {report.get('base_currency')}**."
    )
    lines.append("- Read-only risk analysis only. No optimization, allocation recommendation, or trade execution is produced.")
    lines.append("\n## 1. Current allocation and hidden concentration")
    asset_classes = overview.get("asset_classes") or {}
    if isinstance(asset_classes, dict):
        for asset_class, row in asset_classes.items():
            lines.append(f"- {asset_class}: {_fmt(row.get('value'), 2)} ({_pct(row.get('weight_pct'))})")
    else:
        for row in asset_classes:
            lines.append(f"- {row.get('asset_class')}: {_fmt(row.get('value_base', row.get('value')), 2)} ({_pct(row.get('share_pct', row.get('weight_pct')))})")
    factors = report.get("factors") or {}
    lines.append(
        f"- Economic factor concentration HHI: {_fmt((factors.get('economic_factor_concentration') or {}).get('hhi'), 4)}; effective factors: {_fmt((factors.get('economic_factor_concentration') or {}).get('effective_number_of_factors'), 2)}; issuer HHI: {_fmt((factors.get('issuer_concentration') or {}).get('hhi'), 4)}."
    )
    lines.append(
        f"- Unmapped economic exposure: {_fmt(factors.get('unmapped_exposure_base'), 2)} ({_pct((factors.get('unmapped_share_of_nav') or 0) * 100 if factors.get('unmapped_share_of_nav') is not None else None)}); unmapped is explicit and not assumed zero risk."
    )
    corr = report.get("correlations") or {}
    lines.append(
        f"- Diversification quality: diversification ratio {_fmt((corr.get('effective_diversification') or {}).get('diversification_ratio'), 3)}; effective number of bets {_fmt((corr.get('effective_diversification') or {}).get('effective_number_of_bets'), 2)}; correlation coverage {corr.get('n_obs')} observations; excluded weight {_fmt(corr.get('excluded_weight'), 4)}."
    )
    cov = corr.get("stabilized_covariance") or {}
    if cov and corr.get("asset_ids"):
        lines.append("- Largest risk contributors (component risk contributions reconcile to portfolio volatility):")
        contrib = sorted(zip(corr.get("asset_ids", []), cov.get("component_risk_pct") or [], strict=False), key=lambda item: abs(float(item[1] or 0)), reverse=True)[:8]
        for asset_id, pct in contrib:
            lines.append(f"  - {asset_id}: {_pct(float(pct) * 100 if pct is not None else None)} of portfolio volatility")
        lines.append(f"  - Reconciliation sum: {_fmt(cov.get('component_reconciliation_sum'), 6)} (target 1.0).")
    if corr.get("diversification_breakdown_in_stress"):
        lines.append("- Stress-period correlation increases (diversification benefits weakening):")
        for row in corr["diversification_breakdown_in_stress"]:
            top = (row.get("largest_correlation_increases") or [])[:2]
            lines.append(
                f"  - {row.get('stress_period')}: "
                + "; ".join(
                    f"{item['pair']} {item['full_sample_correlation']:.2f}→{item['stress_correlation']:.2f}"
                    for item in top
                    if item.get("full_sample_correlation") is not None and item.get("stress_correlation") is not None
                )
            )
    lines.append("\n## 2. Historical portfolio performance")
    perf = report.get("performance") or {}
    lines.append(
        f"- Basis: **{perf.get('performance_basis')}**; classification: **{perf.get('performance_classification')}**; actual_history={perf.get('actual_history')}; actual_investor_history={perf.get('actual_investor_history')}; hypothetical_current_holdings={perf.get('hypothetical_current_holdings')}; data_classification={perf.get('data_classification')}."
    )
    disclosure = perf.get("performance_disclosure") or {}
    if disclosure.get("hypothetical"):
        lines.append(f"- **NOT REALIZED INVESTOR PERFORMANCE.** {disclosure.get('excess_return_disclaimer')}")
        for note in disclosure.get("hypothetical_performance_disclosures") or []:
            lines.append(f"  - {note}")
    elif disclosure.get("excess_return_disclaimer"):
        lines.append(f"- Classified result: {disclosure.get('excess_return_disclaimer')}")
    lines.append(f"- Limitation: {perf.get('limitation')}")
    xirr_solution = perf.get("xirr_solution") or {}
    lines.append(
        f"- Period {perf.get('period_start')} to {perf.get('period_end')}; TWR {_pct((perf.get('time_weighted_return') or 0) * 100 if perf.get('time_weighted_return') is not None else None)} [{perf.get('twr_method')}]; MWR/XIRR {_pct((perf.get('money_weighted_return_xirr') or 0) * 100 if perf.get('money_weighted_return_xirr') is not None else None)} [status={xirr_solution.get('status')}, sign_changes={xirr_solution.get('sign_changes')}]; benchmark {_pct((perf.get('benchmark_total_return') or 0) * 100 if perf.get('benchmark_total_return') is not None else None)}; excess {_pct((perf.get('excess_return_vs_benchmark') or 0) * 100 if perf.get('excess_return_vs_benchmark') is not None else None)}."
    )
    lines.append(f"- TWR flow handling: {perf.get('flow_timing_assumption')}")
    lines.append(
        f"- Investor cash-flow convention: {perf.get('xirr_cashflow_convention')}; xirr basis {perf.get('xirr_basis')}; capital flows {perf.get('capital_flows')}; internal transfers excluded {perf.get('internal_transfers_excluded')}."
    )
    lines.append(
        f"- Gains/flows (period-restricted to cutoff): realized {_fmt(perf.get('realized_gains_base'), 2)}; unrealized {_fmt(perf.get('unrealized_gains_base'), 2)}; dividends/distributions {_fmt(perf.get('dividends_and_distributions_base'), 2)}; interest {_fmt(perf.get('interest_base'), 2)}; fees {_fmt(perf.get('fees_base'), 2)}; financing {_fmt(perf.get('financing_costs_base'), 2)}; taxes {_fmt(perf.get('taxes_base'), 2)}; contributions {_fmt(perf.get('capital_contributions_base'), 2)}; withdrawals {_fmt(perf.get('capital_withdrawals_base'), 2)}."
    )
    lines.append(
        f"- Local-currency price total return {_pct((perf.get('local_currency_total_return') or 0) * 100 if perf.get('local_currency_total_return') is not None else None)}; base-currency TWR {_pct((perf.get('base_currency_total_return') or 0) * 100 if perf.get('base_currency_total_return') is not None else None)}; fx contribution (translation+interaction) {_pct((perf.get('fx_contribution') or 0) * 100 if perf.get('fx_contribution') is not None else None)}; compounded FX difference {_pct((perf.get('fx_contribution_compounded_difference') or 0) * 100 if perf.get('fx_contribution_compounded_difference') is not None else None)}."
    )
    ca = perf.get("currency_attribution") or {}
    lines.append(
        f"- Currency attribution: historical_weights_used={ca.get('historical_weights_used')}; weight basis {ca.get('weight_basis')}; component sums {ca.get('component_sums_arithmetic')}; sum of period returns {_fmt(ca.get('sum_of_period_returns_arithmetic'), 6)}; compounded {_fmt(ca.get('compounded_twr_return'), 6)}; compounding/timing effect {_fmt(ca.get('compounding_timing_effect'), 6)}; reconciliation difference {_fmt(ca.get('reconciliation_check'), 10)}."
    )
    lines.append(f"- Distribution double-count control: {ca.get('distribution_double_count_control')}")
    nav_bridge = report.get("nav_bridge") or {}
    if nav_bridge:
        lines.append("\n## 2a. NAV reconciliation (broker-accounted vs independent market revaluation)")
        broker_side = nav_bridge.get("broker_accounted_nav") or {}
        market_side = nav_bridge.get("independent_market_revalued_nav") or {}
        br = nav_bridge.get("bridge") or {}
        lines.append(f"- Status {nav_bridge.get('status')}; broker-accounted NAV {_fmt(broker_side.get('nav'))} vs independent market-revalued NAV {_fmt(market_side.get('nav'))}.")
        statuses = nav_bridge.get("statuses") or {}
        if statuses:
            lines.append("- Status detail: " + ", ".join(f"{name}={value}" for name, value in statuses.items()) + ".")
        hint = nav_bridge.get("downstream_hint") or {}
        if hint:
            lines.append(
                f"- Downstream: unavailable_capital {_fmt(hint.get('unavailable_capital'))} vs accounting_discrepancy {_fmt(hint.get('accounting_discrepancy'))} (distinct); "
                f"acknowledged restricted exposure {_fmt(hint.get('acknowledged_restricted_capital'))}."
            )
        restricted = report.get("restricted_assets") or {}
        if restricted:
            lines.append(
                f"- Restricted/frozen assets: accounting NAV {_fmt(restricted.get('accounting_nav'))}, investable NAV {_fmt(restricted.get('investable_nav'))}, "
                f"conservative recovery-adjusted NAV {_fmt(restricted.get('conservative_recovery_adjusted_nav'))}; restricted value {_fmt(restricted.get('restricted_value_base'))} "
                "(carried at accounting value, excluded from investable capital and rebalancing, no probability fabricated)."
            )
        lines.append(
            f"- Bridge: start {_fmt(br.get('start_broker_accounted_nav'))} + positions revaluation {_fmt(br.get('positions_revaluation'))} + cash FX {_fmt(br.get('cash_fx_conversion'))} = {_fmt(br.get('computed_bridge_nav'))}; residual unexplained {_fmt(br.get('residual_unexplained'))} (no balancing adjustment applied)."
        )
        for mechanism, row in (nav_bridge.get("by_mechanism") or {}).items():
            lines.append(f"  - {mechanism}: {row.get('positions')} positions, {_fmt(row.get('difference_base'))}")
        for note in nav_bridge.get("notes") or []:
            lines.append(f"  - NOTE: {note}")
    lines.append("\n## 3. Risk metrics")
    risk = perf.get("risk") or {}
    metrics = risk.get("metrics") or {}
    uncertainty = risk.get("uncertainty") or {}
    lines.append(
        f"- Status {risk.get('status')}; publishable={risk.get('publishable')}; coverage_status={risk.get('coverage_status')}; sample {risk.get('n_obs')} observations (minimum {risk.get('minimum_required')}); periods/year {risk.get('periods_per_year')}; volatility standard error approx {uncertainty.get('volatility_standard_error_approx')}."
    )
    lines.append(
        f"- Benchmark alignment: {risk.get('benchmark_alignment_status')}; risk-free alignment: {risk.get('risk_free_alignment_status')}; VaR method {risk.get('var_method')}; effective tail observations {uncertainty.get('var_effective_tail_observation_count')} (minimum for CVaR {uncertainty.get('min_tail_observations_for_cvar')}); CVaR reliable={uncertainty.get('cvar_reliable')}."
    )
    for key, label in (
        ("annualized_volatility", "Annualized volatility"),
        ("downside_volatility", "Downside volatility"),
        ("max_drawdown", "Maximum drawdown"),
        ("historical_var", "Historical VaR"),
        ("historical_cvar", "CVaR/Expected Shortfall"),
        ("beta", "Beta vs benchmark"),
        ("sharpe_ratio", "Sharpe ratio"),
        ("sortino_ratio", "Sortino ratio"),
        ("calmar_ratio", "Calmar ratio"),
        ("tracking_error", "Tracking error"),
        ("information_ratio", "Information ratio"),
    ):
        value = metrics.get(key)
        if "drawdown" in key:
            lines.append(
                f"- {label}: {_pct(value * 100 if value is not None else None)} (to trough: {risk.get('drawdown_duration_to_trough_periods')} periods; trough-to-recovery: {risk.get('drawdown_recovery_periods')}; total duration: {risk.get('drawdown_total_duration_periods')}; recovered: {risk.get('recovered')})"
            )
        elif key in {"historical_var", "historical_cvar"}:
            lines.append(
                f"- {label}: {_pct(value * 100 if value is not None else None)} at {_pct((risk.get('confidence_level') or 0) * 100, 0)} confidence"
                + (" — NOT RELIABLE: tail sample below configured minimum" if key == "historical_cvar" and not uncertainty.get("cvar_reliable", True) else "")
            )
        elif key == "annualized_volatility":
            lines.append(f"- {label}: {_pct(value * 100 if value is not None else None)}")
        else:
            lines.append(f"- {label}: {_fmt(value, 3)}")
    rbf = report.get("risk_by_frequency") or {}
    if rbf:
        lines.append("- Risk calculations by available frequency:")
        for freq, bundle in rbf.items():
            freq_risk = (bundle.get("risk") or {}).get("metrics") or {}
            freq_corr = bundle.get("correlations") or {}
            lines.append(
                f"  - {freq}: basis={bundle.get('basis')}; n_obs={(bundle.get('risk') or {}).get('n_obs')}; periods/year={(bundle.get('risk') or {}).get('periods_per_year')}; annualized vol {_pct((freq_risk.get('annualized_volatility') or 0) * 100 if freq_risk.get('annualized_volatility') is not None else None)}; max drawdown {_pct((freq_risk.get('max_drawdown') or 0) * 100 if freq_risk.get('max_drawdown') is not None else None)}; correlation status {freq_corr.get('status')}; covariance observations {freq_corr.get('n_obs')}; coverage requirement met {freq_corr.get('coverage_requirement_met')}."
            )
    lines.append("\n## 4. Economic factor look-through")
    for _factor_id, row in sorted((factors.get("factor_exposures") or {}).items(), key=lambda item: float(item[1].get("allocated_exposure_base") or 0), reverse=True):
        lines.append(
            f"- {row.get('label')}: allocated {_fmt(row.get('allocated_exposure_base'), 2)} ({_pct(row.get('share_of_nav', 0) * 100)}); verified {_fmt((row.get('by_sensitivity_status') or {}).get('verified_quantitative'), 2)}, assumption {_fmt((row.get('by_sensitivity_status') or {}).get('assumption_based'), 2)}, qualitative {_fmt((row.get('by_sensitivity_status') or {}).get('qualitative_unresolved'), 2)}; categories {row.get('by_category')}; unresolved_risk={row.get('unresolved_risk')}."
        )
    lines.append("\n## 5. Stress testing")
    stress = report.get("stress") or {}
    for sid, row in (stress.get("scenarios") or {}).items():
        lines.append(
            f"- **{row.get('label')}** [`{sid}`]: headline_status={row.get('headline_status')}; headline loss {_fmt(row.get('loss_base'), 2)} {report.get('base_currency')} ({_pct(row.get('loss_pct_nav'))} of NAV); scenario value {_fmt(row.get('scenario_value_base'), 2)}; methodology {row.get('methodology')}; methodology losses {row.get('loss_by_methodology')}; gross losses {_fmt(row.get('gross_losses_base'), 2)}, gross gains {_fmt(row.get('gross_gains_base'), 2)}."
        )
        lines.append(
            f"  - Headline attribution: by asset class {row.get('loss_by_asset_class')}; by factor {row.get('loss_by_factor')}; by currency {row.get('loss_by_currency')}; by account {row.get('loss_by_account')}; reconciliation {row.get('reconciliation')}."
        )
        for method_key, section in (row.get("methodology_results") or {}).items():
            if not section.get("applicable"):
                continue
            extra = ""
            if method_key == "B_fundamental_intrinsic_value":
                extra = (
                    f"; intrinsic value change reference {_fmt(section.get('intrinsic_value_change_reference_base'), 2)}; transmission assumption {section.get('fundamental_transmission_assumption')}"
                )
            lines.append(
                f"  - Methodology {method_key}: loss {_fmt(section.get('loss_base'), 2)} ({_pct(section.get('loss_pct_nav'))}); by factor {section.get('loss_by_factor')}; by currency {section.get('loss_by_currency')}; by account {section.get('loss_by_account')}; by asset class {section.get('loss_by_asset_class')}; row reconciliation diff {_fmt(section.get('reconciliation_difference'), 10)}; factor attribution diff {_fmt(section.get('factor_attribution_difference'), 10)}{extra}."
            )
            for br in section.get("positions") or []:
                if method_key == "B_fundamental_intrinsic_value" and br.get("dependency_chain"):
                    lines.append(
                        f"    - Chain {br.get('symbol')}: factor intrinsic {br.get('factor_intrinsic_contributions_pct')}; market loss {_fmt(br.get('loss_base'), 2)}; transmission {br.get('fundamental_transmission')}; chain edges {[e.get('factor') for e in br.get('dependency_chain') or []]}"
                    )
        lines.append(f"  - Methodology separation: {row.get('methodology_separation')}; shock units {row.get('shock_unit_interpretation')}.")
        if row.get("unresolved_stress_risks"):
            lines.append(
                f"  - Unresolved stress risks: {len(row['unresolved_stress_risks'])} items, unique exposure {_fmt(row.get('unresolved_exposure_base'), 2)}; by methodology {row.get('unresolved_by_methodology')}; NOT assumed to have zero impact."
            )
    lines.append("\n## 6. Liquidity and survivability")
    liq = report.get("liquidity") or {}
    lines.append(
        f"- Immediately available cash {_fmt(liq.get('immediately_available_cash_base'), 2)}; settled {_fmt(liq.get('settled_cash_base'), 2)}; unsettled {_fmt(liq.get('unsettled_cash_base'), 2)}; reserved {_fmt(liq.get('reserved_cash_base'), 2)}; locked {_fmt(liq.get('locked_cash_base'), 2)}; by broker {liq.get('cash_by_broker')}; by currency {liq.get('cash_by_currency')}."
    )
    lines.append(
        "- Liquidatable horizons: "
        + "; ".join(f"{k}d net {_fmt(v.get('estimated_net_proceeds_base'), 2)} (cost {_fmt(v.get('estimated_liquidation_cost_base'), 2)})" for k, v in (liq.get("liquidation_horizons") or {}).items())
        + "."
    )
    lines.append(
        f"- Locked/restricted positions {_fmt(liq.get('locked_or_restricted_position_value_base'), 2)}; forced-sale exposure {_fmt(liq.get('forced_sale_exposure_base'), 2)}; penalty {_fmt(liq.get('forced_sale_liquidation_penalty_base'), 2)}; requirement {_fmt(liq.get('combined_requirement_base'), 2)}; shortfall after forced sale {_fmt(liq.get('shortfall_after_forced_sale_base'), 2)}; can meet requirement/withdrawal={liq.get('can_meet_planned_withdrawal_and_requirement')}."
    )
    stress_liq = liq.get("stress_liquidity") or {}
    lines.append(
        f"- Liquidity under stress ({stress_liq.get('scenario_name')}): stress drawdown {_pct((stress_liq.get('stress_drawdown_pct') or 0) if stress_liq.get('stress_drawdown_pct') is not None else None)} vs configured max tolerable {_pct((stress_liq.get('max_tolerable_drawdown') or 0) * 100 if stress_liq.get('max_tolerable_drawdown') is not None else None)}; breached={stress_liq.get('max_tolerable_drawdown_breached')}; stress cash remaining {_fmt(stress_liq.get('stress_cash_remaining_base'), 2)}; stress forced-sale exposure {_fmt(stress_liq.get('stress_forced_sale_exposure_base'), 2)}."
    )
    lines.append("- Max tolerable drawdown is a configurable test preference, not a universal preference or hardcoded rule.")
    readiness = report.get("allocation_readiness") or {}
    lines.append("\n## 7. Allocation readiness (machine-readable eligibility)")
    for name, entry in (readiness.get("statuses") or {}).items():
        lines.append(
            f"- **{name}**: status={entry.get('status')}; eligible={entry.get('eligible')}; decision_use={entry.get('eligible_for_decision_use')}; blocking={entry.get('blocking_reasons')}; conditions={entry.get('conditions')}; evidence={entry.get('evidence')}."
        )
    lines.append("- " + str(readiness.get("note")))
    lines.append("\n## 8. Data quality and unresolved risks")
    for issue in (report.get("data_quality") or {}).get("issues", [])[:40]:
        lines.append(f"- [{issue.get('severity')}] {issue.get('type')}: {issue.get('message')}")
    if report.get("risk_notes"):
        for note in report["risk_notes"]:
            lines.append(f"- {note}")
    if visualizations_dir:
        lines.append("\n## Visualizations")
        for name in ("correlation_heatmap.svg", "drawdown_chart.svg", "risk_contributions.svg", "scenario_comparison.svg"):
            lines.append(f"- ![${name}]({visualizations_dir.rstrip('/')}/{name})")
    return "\n".join(lines) + "\n"


def build_full_risk_report(  # pylint: disable=too-many-locals
    portfolio: dict,
    computed: dict,
    market_data: dict,
    analysis_results: dict | None = None,
    *,
    config: dict | None = None,
    as_of: date | None = None,
    stress_scenarios: list[str] | None = None,
) -> dict:
    cfg = {**DEFAULT_RISK_CONFIG, **(config or {})}
    as_of = as_of or _parse_date(computed.get("as_of")) or date.today()
    performance = performance_analysis(portfolio, computed, market_data, as_of=as_of, config=cfg)
    # NAV reconciliation bridge: broker-accounted NAV vs independent revaluation.
    # The broker-accounted figure is computed without injected market data; the
    # market-revalued figure is ``computed`` (computed downstream with market data).
    broker_computed = compute_portfolio(portfolio, as_of=as_of, analysis_results=analysis_results)
    _restricted_ids = {row.get("instrument_id") for row in ((computed.get("restricted_assets") or {}).get("restricted_positions") or [])}
    nav_bridge = build_nav_bridge(broker_computed, computed, market_data, as_of=as_of, restricted_instrument_ids=_restricted_ids)
    correlations = market_risk_correlation_analysis(computed, market_data, as_of=as_of, config=cfg)
    risk_by_frequency = {"monthly": {"basis": "historical_performance_nav_returns", "risk": performance.get("risk"), "correlations": correlations}}
    benchmark_obj = market_data.get("benchmark") or {}
    if benchmark_obj.get("daily_series") and len(benchmark_obj.get("daily_series") or []) > 100:
        daily_corr = market_risk_correlation_analysis(
            computed,
            market_data,
            as_of=as_of,
            config={
                **cfg,
                "data_frequency": "daily",
                "periods_per_year": 252,
                "observation_window": int(cfg.get("daily_observation_window") or 252),
                "rolling_window": int(cfg.get("daily_rolling_window") or 63),
            },
        )
        daily_risk = current_holdings_risk_metrics(computed, market_data, as_of=as_of, config=cfg, frequency="daily")
        risk_by_frequency["daily"] = {
            "basis": "current_holdings_daily_asset_returns_constant_weights_rebalanced",
            "risk": daily_risk.get("risk"),
            "correlations": daily_corr,
            "coverage": daily_risk.get("coverage"),
            "note": daily_risk.get("note"),
        }
    factors = economic_factor_exposure_analysis(computed, portfolio, analysis_results, market_data, config=cfg)
    if stress_scenarios is None:
        stress_scenarios = list(default_stress_scenarios().keys())
    stress = stress_test(computed, portfolio, market_data, scenario_names=stress_scenarios, analysis_results=analysis_results, config=cfg, as_of=as_of)
    # Pick a representative adverse scenario for liquidity stress (worst quantified loss; configured override).
    worst_scenario = max((stress.get("scenarios") or {}).items(), key=lambda item: float(item[1].get("loss_base") or 0.0), default=(None, None))
    liquidity = liquidity_analysis(computed, portfolio, market_data, config=cfg, stress_result=stress, scenario_name=worst_scenario[0] or None)
    dq = computed.get("data_quality") or {}
    data_issues = list(dq.get("errors") or []) + list(dq.get("warnings") or []) + list(dq.get("info") or []) + list(dq.get("issues") or []) + list(performance.get("data_quality_issues") or [])
    for scenario_name, scenario in (stress.get("scenarios") or {}).items():
        if scenario.get("unresolved_stress_risks"):
            data_issues.append(
                {
                    "severity": "warning",
                    "type": "unresolved_stress_risk",
                    "message": f"{scenario_name}: {len(scenario['unresolved_stress_risks'])} unresolved stress exposures totaling {scenario.get('unresolved_exposure_base')} {computed.get('base_currency')}; not assumed zero impact.",
                }
            )
    for factor_id, row in (factors.get("factor_exposures") or {}).items():
        if row.get("unresolved_risk"):
            data_issues.append(
                {
                    "severity": "warning",
                    "type": "qualitative_or_assumption_factor_exposure",
                    "message": f"{factor_id}: exposure {row.get('allocated_exposure_base')} includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.",
                }
            )
    report = {
        "milestone": "7.1",
        "mode": "portfolio_risk_analysis_read_only",
        "portfolio_id": computed.get("portfolio_id") or portfolio.get("portfolio_id"),
        "as_of": as_of.isoformat(),
        "base_currency": computed.get("base_currency") or portfolio.get("base_currency"),
        "overview": {
            "totals": computed.get("totals"),
            "asset_classes": computed.get("asset_classes"),
            "accounts": computed.get("accounts"),
            "currency_exposure": computed.get("currency_exposure"),
            "issuer_concentration": computed.get("issuer_concentration"),
            "eligibility_summary": computed.get("eligibility_summary"),
        },
        "performance": performance,
        "nav_bridge": nav_bridge,
        "restricted_assets": computed.get("restricted_assets"),
        "lookthrough": {
            "fund_lookthrough": (computed.get("lookthrough_exposure") or {}).get("fund_lookthrough"),
            "company_analysis_coverage": (computed.get("lookthrough_exposure") or {}).get("company_analysis_coverage"),
        },
        "market_data": {"coverage": (market_data or {}).get("coverage"), "factor_map_seed": (market_data or {}).get("factor_map_seed")},
        "risk": performance.get("risk"),
        "correlations": correlations,
        "risk_by_frequency": risk_by_frequency,
        "factors": factors,
        "stress": stress,
        "liquidity": liquidity,
        "data_quality": {"issues": data_issues, "counts": {sev: sum(1 for row in data_issues if row.get("severity") == sev) for sev in ("error", "warning", "info")}},
        "risk_notes": [
            "Read-only portfolio risk and stress analysis; no portfolio optimization, allocation recommendation or trade execution.",
            "Historical portfolio performance is actual only when imported snapshot history supports reconstruction; otherwise it is explicitly labelled hypothetical current-holdings performance.",
            "Stress outputs distinguish immediate mark-to-market (A), fundamental intrinsic-value (B) and multi-period cash-flow (C) effects and reconcile methodologies rather than blindly adding them.",
            "Unreliable/refused intrinsic valuations are excluded from authoritative fundamental risk inputs; unquantified exposures are reported as unresolved and never assumed to have zero impact.",
        ],
        "no_trading_or_allocation_recommendation": True,
    }
    report["allocation_readiness"] = assess_allocation_readiness(computed, report, config=cfg)
    return report
