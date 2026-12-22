# pylint: disable=line-too-long,duplicate-code,too-many-branches,too-many-locals,too-many-statements,consider-using-enumerate,consider-using-generator,disallowed-name,missing-function-docstring
# ruff: noqa: E501
"""Consolidated M7.1 risk report, visualizations and JSON/Markdown/Excel exports."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

from .factors import economic_factor_exposure_analysis
from .risk_market import (
    DEFAULT_RISK_CONFIG,
    _parse_date,
    market_risk_correlation_analysis,
    performance_analysis,
)
from .stress import default_stress_scenarios, liquidity_analysis, stress_test


def _safe_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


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
    import zipfile  # pylint: disable=import-outside-toplevel
    from xml.sax.saxutils import escape  # pylint: disable=import-outside-toplevel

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
        for idx, asset_id in enumerate(corr.get("asset_ids") or []):
            rc.append(
                [
                    asset_id,
                    (cov.get("weights") or [None] * (idx + 1))[idx],
                    (cov.get("marginal_risk_contribution") or [None] * (idx + 1))[idx],
                    (cov.get("component_risk_contribution") or [None] * (idx + 1))[idx],
                    (cov.get("component_risk_pct") or [None] * (idx + 1))[idx],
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

    def _cell_xml(value) -> str:
        if value is None:
            return "<c/>"
        if isinstance(value, bool):
            return f'<c t="b"><v>{1 if value else 0}</v></c>'
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
                return "<c/>"
            return f"<v>{value}</v>"
        text = escape(str(value))
        return f'<c t="inlineStr"><is><t>{text}</t></is></c>'

    def _col_name(idx: int) -> str:
        name = ""
        idx += 1
        while idx:
            idx, rem = divmod(idx - 1, 26)
            name = chr(65 + rem) + name
        return name

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        content_types = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '<Default Extension="xml" ContentType="application/xml"/>',
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        ]
        rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
        workbook_sheets = []
        workbook_rels = []
        for idx, (name, rows) in enumerate(sheets, start=1):
            content_types.append(f'<Override PartName="/xl/worksheets/sheet{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
            workbook_sheets.append(f'<sheet name="{escape(name)}" sheetId="{idx}" r:id="rId{idx}"/>')
            workbook_rels.append(f'<Relationship Id="rId{idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{idx}.xml"/>')
            xml_rows = []
            for r_idx, row in enumerate(rows, start=1):
                cells = "".join(
                    f'<c r="{_col_name(c_idx)}{r_idx}"' + _cell_xml(val)[2:] if _cell_xml(val).startswith("<c/>") else _cell_xml(val).replace("<c", f'<c r="{_col_name(c_idx)}{r_idx}"', 1)
                    for c_idx, val in enumerate(row)
                )
                xml_rows.append(f'<row r="{r_idx}">{cells}</row>')
            sheet_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                + "".join(xml_rows)
                + "</sheetData></worksheet>"
            )
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", sheet_xml)
        content_types.append("</Types>")
        zf.writestr("[Content_Types].xml", "".join(content_types))
        rels.append("</Relationships>")
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + "".join(workbook_sheets)
            + "</sheets></workbook>"
        )
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(workbook_rels) + "</Relationships>",
        )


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
        for idx, asset_id in enumerate(corr.get("asset_ids") or []):
            rc.append(
                [
                    asset_id,
                    (cov.get("weights") or [None] * (idx + 1))[idx],
                    (cov.get("marginal_risk_contribution") or [None] * (idx + 1))[idx],
                    (cov.get("component_risk_contribution") or [None] * (idx + 1))[idx],
                    (cov.get("component_risk_pct") or [None] * (idx + 1))[idx],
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
    lines.append(f"- Basis: **{perf.get('performance_basis')}**; actual_history={perf.get('actual_history')}; hypothetical_current_holdings={perf.get('hypothetical_current_holdings')}.")
    lines.append(f"- Limitation: {perf.get('limitation')}")
    lines.append(
        f"- Period {perf.get('period_start')} to {perf.get('period_end')}; TWR {_pct((perf.get('time_weighted_return') or 0) * 100 if perf.get('time_weighted_return') is not None else None)}; MWR/XIRR {_pct((perf.get('money_weighted_return_xirr') or 0) * 100 if perf.get('money_weighted_return_xirr') is not None else None)}; benchmark {_pct((perf.get('benchmark_total_return') or 0) * 100 if perf.get('benchmark_total_return') is not None else None)}; excess {_pct((perf.get('excess_return_vs_benchmark') or 0) * 100 if perf.get('excess_return_vs_benchmark') is not None else None)}."
    )
    lines.append(
        f"- Gains/flows: realized {_fmt(perf.get('realized_gains_base'), 2)}; unrealized {_fmt(perf.get('unrealized_gains_base'), 2)}; dividends/distributions {_fmt(perf.get('dividends_and_distributions_base'), 2)}; fees {_fmt(perf.get('fees_base'), 2)}; financing {_fmt(perf.get('financing_costs_base'), 2)}; contributions {_fmt(perf.get('capital_contributions_base'), 2)}; withdrawals {_fmt(perf.get('capital_withdrawals_base'), 2)}."
    )
    lines.append(
        f"- Local-currency total return {_pct((perf.get('local_currency_total_return') or 0) * 100 if perf.get('local_currency_total_return') is not None else None)}; base-currency total return {_pct((perf.get('base_currency_total_return') or 0) * 100 if perf.get('base_currency_total_return') is not None else None)}; FX contribution {_pct((perf.get('fx_contribution') or 0) * 100 if perf.get('fx_contribution') is not None else None)}."
    )
    lines.append("\n## 3. Risk metrics")
    risk = perf.get("risk") or {}
    metrics = risk.get("metrics") or {}
    lines.append(
        f"- Status {risk.get('status')}; sample {risk.get('n_obs')} observations (minimum {risk.get('minimum_required')}); volatility standard error approx {risk.get('uncertainty', {}).get('volatility_standard_error_approx')}."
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
            lines.append(f"- {label}: {_pct(value * 100 if value is not None else None)} (recovery periods: {risk.get('drawdown_recovery_periods')}; recovery: {risk.get('recovered')})")
        elif key in {"historical_var", "historical_cvar"}:
            lines.append(f"- {label}: {_pct(value * 100 if value is not None else None)} at {_pct((risk.get('confidence_level') or 0) * 100, 0)} confidence")
        elif key == "annualized_volatility":
            lines.append(f"- {label}: {_pct(value * 100 if value is not None else None)}")
        else:
            lines.append(f"- {label}: {_fmt(value, 3)}")
    lines.append("\n## 4. Economic factor look-through")
    for _factor_id, row in sorted((factors.get("factor_exposures") or {}).items(), key=lambda item: float(item[1].get("allocated_exposure_base") or 0), reverse=True):
        lines.append(
            f"- {row.get('label')}: allocated {_fmt(row.get('allocated_exposure_base'), 2)} ({_pct(row.get('share_of_nav', 0) * 100)}); verified {_fmt((row.get('by_sensitivity_status') or {}).get('verified_quantitative'), 2)}, assumption {_fmt((row.get('by_sensitivity_status') or {}).get('assumption_based'), 2)}, qualitative {_fmt((row.get('by_sensitivity_status') or {}).get('qualitative_unresolved'), 2)}; categories {row.get('by_category')}; unresolved_risk={row.get('unresolved_risk')}."
        )
    lines.append("\n## 5. Stress testing")
    stress = report.get("stress") or {}
    for sid, row in (stress.get("scenarios") or {}).items():
        lines.append(
            f"- **{row.get('label')}** [`{sid}`]: loss {_fmt(row.get('loss_base'), 2)} {report.get('base_currency')} ({_pct(row.get('loss_pct_nav'))} of NAV); scenario value {_fmt(row.get('scenario_value_base'), 2)}; methodology {row.get('methodology')}; by asset class {row.get('loss_by_asset_class')}; unresolved exposure {_fmt(row.get('unresolved_exposure_base'), 2)}."
        )
        if row.get("unresolved_stress_risks"):
            lines.append(
                f"  - Unresolved stress risks: {len(row['unresolved_stress_risks'])} items, exposure {_fmt(row.get('unresolved_exposure_base'), 2)}; unquantified exposure is NOT assumed to have zero impact."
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
    lines.append("\n## 7. Data quality and unresolved risks")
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
    correlations = market_risk_correlation_analysis(computed, market_data, as_of=as_of, config=cfg)
    factors = economic_factor_exposure_analysis(computed, portfolio, analysis_results, market_data, config=cfg)
    if stress_scenarios is None:
        stress_scenarios = list(default_stress_scenarios().keys())
    stress = stress_test(computed, portfolio, market_data, scenario_names=stress_scenarios, analysis_results=analysis_results, config=cfg, as_of=as_of)
    # Pick a representative adverse scenario for liquidity stress (worst quantified loss; configured override).
    worst_scenario = max((stress.get("scenarios") or {}).items(), key=lambda item: float(item[1].get("loss_base") or 0.0), default=(None, None))
    liquidity = liquidity_analysis(computed, portfolio, market_data, config=cfg, stress_result=stress, scenario_name=worst_scenario[0] or None)
    dq = computed.get("data_quality") or {}
    data_issues = list(dq.get("errors") or []) + list(dq.get("warnings") or []) + list(dq.get("info") or []) + list(dq.get("issues") or [])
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
        "risk": performance.get("risk"),
        "correlations": correlations,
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
    return report
