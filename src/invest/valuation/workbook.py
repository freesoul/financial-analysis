"""Minimal dependency-free XLSX workbook export for valuation reports."""

from __future__ import annotations

import math
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape


def _col_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _sheet_name(name: str, index: int) -> str:
    cleaned = "".join(ch for ch in name if ch not in "[]:*?/\\")[:31].strip() or f"Sheet{index}"
    return cleaned


def _cell_xml(row_index: int, col_index: int, value) -> str:
    ref = f"{_col_letter(col_index)}{row_index}"
    if value is None:
        return ""
    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"><v>{1 if value else 0}</v></c>'
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not math.isfinite(value):
            return ""
        return f'<c r="{ref}"><v>{value}</v></c>'
    text = escape(str(value))
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def write_xlsx(sheets: list[dict], path: Path) -> None:
    """Write simple multi-sheet XLSX workbook using standard-library zipfile/XML."""
    if not sheets:
        raise ValueError("at least one worksheet is required")
    path.parent.mkdir(parents=True, exist_ok=True)
    names = []
    for index, sheet in enumerate(sheets):
        name = _sheet_name(str(sheet.get("name") or f"Sheet{index + 1}"), index + 1)
        if name in names:
            name = _sheet_name(f"{name}_{index + 1}", index + 1)
        names.append(name)
    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
    ]
    for index in range(len(sheets)):
        content_types.append(f'<Override PartName="/xl/worksheets/sheet{index + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
    content_types.append("</Types>")
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_sheets = "".join(f'<sheet name="{escape(name)}" sheetId="{idx + 1}" r:id="rId{idx + 1}"/>' for idx, name in enumerate(names))
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{workbook_sheets}</sheets></workbook>"
    )
    workbook_rels_items = "".join(
        f'<Relationship Id="rId{idx + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{idx + 1}.xml"/>' for idx in range(len(sheets))
    )
    workbook_rels = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{workbook_rels_items}</Relationships>'
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "".join(content_types))
        archive.writestr("_rels/.rels", rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for index, sheet in enumerate(sheets):
            rows_xml = []
            for row_index, row in enumerate(sheet.get("rows", []), start=1):
                cells = "".join(_cell_xml(row_index, col_index, value) for col_index, value in enumerate(row))
                rows_xml.append(f'<row r="{row_index}">{cells}</row>')
            sheet_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData>{''.join(rows_xml)}</sheetData></worksheet>"
            )
            archive.writestr(f"xl/worksheets/sheet{index + 1}.xml", sheet_xml)


def export_valuation_workbook(report: dict, path: Path) -> None:
    """Export a practical multi-sheet Excel workbook for the valuation report."""
    summary_rows = [
        ["Company", "Ticker", "Currency", "Market Price", "Base Value/Share", "Upside/Downside %", "Scenario Low", "Scenario High", "External Target Consensus", "Frozen Fingerprint", "Confidence"]
    ]
    cost_rows = [
        [
            "Company",
            "Currency",
            "Risk-free",
            "ERP",
            "Selected Beta",
            "Bottom-up Beta",
            "Cost of Equity",
            "Pre-tax Cost of Debt",
            "Tax Rate",
            "WACC",
            "Debt Weight",
            "Equity Weight",
            "Weighted Country CRP",
        ]
    ]
    assumption_rows = [["Company", "Assumption ID", "Metric", "Provenance", "Values", "Rationale", "Evidence IDs", "Confidence"]]
    forecast_rows = [["Company", "Year", "Revenue", "EBIT", "Cash Taxes", "NOPAT", "D&A", "Capex", "NWC Change", "SBC", "After-tax Adj", "FCFF", "Reinvestment Rate"]]
    scenario_rows = [["Company", "Scenario", "Value/Share", "Equity Value", "Upside/Downside %", "Dependency Shared Scenario", "Applied Lines", "Generic Overlay"]]
    sensitivity_rows = [["Company", "Table", "Row Parameter", "Row Value", "Column Values", "Value/Share Cells"]]
    source_rows = [["Company", "Evidence ID", "Kind", "Provider", "Source URL", "Locator", "Available At", "Retrieved At", "Rights", "Excerpt"]]
    check_rows = [["Company", "Check", "Status", "Severity", "Message"]]
    external_rows = [
        [
            "Company",
            "Frozen Before External Verified",
            "Frozen Fingerprint",
            "Internal Value/Share",
            "External Target Consensus",
            "Internal vs External %",
            "Difference Per Share",
            "Direction",
            "Explanation",
        ]
    ]
    for cid in report.get("company_order", list(report["companies"])):
        company = report["companies"][cid]
        cost = company.get("cost_of_capital", {})
        external = company.get("external_crosscheck") or {}
        diff = external.get("comparison", {}).get("difference", {}) if isinstance(external, dict) else {}
        summary_rows.append(
            [
                company.get("profile", {}).get("name", cid),
                company.get("profile", {}).get("ticker"),
                company.get("valuation_currency"),
                company.get("market_price"),
                company.get("base_value_per_share"),
                company.get("base_upside_downside_pct"),
                (company.get("scenario_summary") or {}).get("valuation_range", [None, None])[0],
                (company.get("scenario_summary") or {}).get("valuation_range", [None, None])[1],
                diff.get("external_target_consensus"),
                company.get("frozen_valuation", {}).get("fingerprint"),
                (company.get("confidence") if isinstance(company.get("confidence"), dict) else {}).get("confidence_label")
                or (company.get("confidence") if isinstance(company.get("confidence"), str) else None),
            ]
        )
        cost_rows.append(
            [
                cid,
                cost.get("currency"),
                cost.get("risk_free_rate"),
                cost.get("equity_risk_premium"),
                cost.get("selected_beta"),
                (cost.get("bottom_up_beta") or {}).get("relevered_beta"),
                cost.get("cost_of_equity"),
                (cost.get("cost_of_debt") or {}).get("selected_pre_tax_cost_of_debt"),
                cost.get("tax_rate"),
                cost.get("wacc"),
                (cost.get("capital_structure") or {}).get("debt_weight"),
                (cost.get("capital_structure") or {}).get("equity_weight"),
                cost.get("country_risk_premium_weighted"),
            ]
        )
        for assumption in company.get("assumptions", []) if isinstance(company.get("assumptions"), list) else []:
            assumption_rows.append(
                [
                    cid,
                    assumption.get("assumption_id"),
                    assumption.get("metric"),
                    assumption.get("provenance"),
                    assumption.get("values"),
                    assumption.get("rationale"),
                    ",".join(assumption.get("evidence_ids", [])),
                    assumption.get("confidence"),
                ]
            )
        base_forecast = company.get("base_forecast") or {}
        for row in base_forecast.get("rows", []):
            forecast_rows.append(
                [
                    cid,
                    row.get("year"),
                    row.get("adjusted_revenue"),
                    row.get("ebit"),
                    row.get("cash_taxes"),
                    row.get("nopat"),
                    row.get("depreciation_amortization"),
                    row.get("capex"),
                    row.get("nwc_change"),
                    row.get("sbc"),
                    row.get("after_tax_earnings_adjustment"),
                    row.get("fcff"),
                    row.get("reinvestment_rate"),
                ]
            )
        for scenario_id, scenario in (company.get("scenarios") or {}).items():
            audit = (company.get("scenario_audit") or {}).get(scenario_id, {})
            schedule = audit.get("schedule") or {}
            scenario_rows.append(
                [
                    cid,
                    scenario_id,
                    scenario.get("value_per_share"),
                    scenario.get("equity_value"),
                    ((scenario.get("value_per_share") / company["market_price"] - 1.0) * 100.0) if scenario.get("value_per_share") is not None and company.get("market_price") else None,
                    schedule.get("shared_scenario"),
                    ",".join(schedule.get("applied_lines", [])),
                    bool(audit.get("generic_overlay_applied")),
                ]
            )
        for table_name, table in (company.get("sensitivity") or {}).items():
            if not isinstance(table, dict) or "cells" not in table:
                continue
            for row in table["cells"]:
                sensitivity_rows.append([cid, table_name, table.get("row_parameter"), row.get("row_value"), table.get("column_values"), [cell.get("value") for cell in row.get("cells", [])]])
        for source in company.get("sources", []):
            source_rows.append(
                [
                    cid,
                    source.get("evidence_id"),
                    source.get("kind"),
                    source.get("provider"),
                    source.get("source_url"),
                    source.get("locator"),
                    source.get("available_at"),
                    source.get("retrieved_at"),
                    source.get("rights"),
                    (source.get("text_excerpt") or source.get("text") or "")[:500],
                ]
            )
        for check in company.get("consistency_checks", []):
            check_rows.append([cid, check.get("name"), check.get("status"), check.get("severity"), check.get("message")])
        external_rows.append(
            [
                cid,
                external.get("frozen_before_external_verified"),
                company.get("frozen_valuation", {}).get("fingerprint"),
                diff.get("internal_value_per_share"),
                diff.get("external_target_consensus"),
                diff.get("internal_vs_external_pct"),
                diff.get("difference_per_share"),
                diff.get("direction"),
                " ".join(external.get("comparison", {}).get("explanation", {}).get("observable_differences", [])),
            ]
        )
    sheets = [
        {"name": "Summary", "rows": summary_rows},
        {"name": "Cost_of_Capital", "rows": cost_rows},
        {"name": "Assumptions", "rows": assumption_rows},
        {"name": "Forecast_Base", "rows": forecast_rows},
        {"name": "Scenarios", "rows": scenario_rows},
        {"name": "Sensitivities", "rows": sensitivity_rows},
        {"name": "Evidence_Sources", "rows": source_rows},
        {"name": "Checks", "rows": check_rows},
        {"name": "Freeze_External", "rows": external_rows},
    ]
    write_xlsx(sheets, path)
