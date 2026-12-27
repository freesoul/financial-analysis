"""Financial metric taxonomy and accounting-propagation consistency checks."""

from __future__ import annotations

from ..resources import data_json

METRIC_DEFINITIONS = data_json("valuation/valuation_metric_definitions.json")


def classify_metric(line: str) -> str:
    """Classify a financial line label into a canonical metric class."""
    normalized = str(line or "").strip().lower()
    if not normalized:
        return "uncategorized"
    for name, definition in METRIC_DEFINITIONS.items():
        if normalized == name or normalized in definition["aliases"]:
            return name
    # Recognise common suffixes/prefixes without forcing unknown labels.
    for alias in sorted(
        (alias for definition in METRIC_DEFINITIONS.values() for alias in definition["aliases"]),
        key=len,
        reverse=True,
    ):
        if normalized.endswith(alias) or normalized.endswith("." + alias):
            for name, definition in METRIC_DEFINITIONS.items():
                if alias in definition["aliases"]:
                    return name
    return "uncategorized"


def metric_definition(line: str) -> dict:
    """Return canonical definition metadata for a line label."""
    name = classify_metric(line)
    return {"metric": name, **METRIC_DEFINITIONS.get(name, {"statement": "unknown", "tax_basis": "unknown", "flow": None, "aliases": []})}


def tax_basis(line: str) -> str:
    """Return pre_tax, after_tax, tax, none or unknown for a line label."""
    return metric_definition(line)["tax_basis"]


def validate_metric_propagation(edges: list, companies: dict | None = None) -> list[dict]:
    """Detect incompatible metric/tax-basis propagation and currency/unit mismatches along edges."""
    issues: list[dict] = []
    for edge in edges:
        source = metric_definition(edge.cause_id.split(".")[-1] if "." in edge.cause_id else edge.cause_id)
        target = metric_definition(edge.financial_line)
        source_basis = source["tax_basis"]
        target_basis = target["tax_basis"]
        source_metric = source["metric"]
        target_metric = target["metric"]
        # A direct after-tax earnings sensitivity must never be added to pre-tax EBIT/EBITDA/revenue and then taxed again.
        if source_basis == "after_tax" and target_basis == "pre_tax" and target_metric in {"revenue", "operating_expense", "ebitda", "ebit", "pretax_income"}:
            issues.append(
                {
                    "edge_id": edge.edge_id,
                    "code": "after_tax_to_pre_tax_incompatible",
                    "severity": "error",
                    "message": f"After-tax source {edge.cause_id} cannot propagate into pre-tax {target_metric} ({edge.financial_line}) without explicit tax-basis reversal.",
                }
            )
        if source_basis == "pre_tax" and target_basis == "after_tax":
            audit = getattr(edge, "calculation_audit", {}) or {}
            explicit_tax = bool(audit.get("tax_treatment") or audit.get("tax_basis_conversion") or "tax" in str(getattr(edge, "route_note", "")).lower())
            if not explicit_tax:
                issues.append(
                    {
                        "edge_id": edge.edge_id,
                        "code": "pre_tax_to_after_tax_without_explicit_tax",
                        "severity": "error",
                        "message": f"Pre-tax {source_metric} -> after-tax {target_metric} requires an explicit deterministic tax conversion; none recorded.",
                    }
                )
        if source["metric"] == "operating_margin" and target_metric not in {"operating_margin", "ebit", "ebitda", "after_tax_income", "uncategorized"}:
            issues.append(
                {
                    "edge_id": edge.edge_id,
                    "code": "margin_to_incompatible_metric",
                    "severity": "error",
                    "message": f"Margin edge {edge.edge_id} targets incompatible metric class {target_metric}.",
                }
            )
        if companies and edge.company_id in companies:
            company = companies[edge.company_id]
            if target_metric not in {"uncategorized", "operating_margin"} and edge.effect_unit != company.unit:
                issues.append(
                    {
                        "edge_id": edge.edge_id,
                        "code": "currency_unit_mismatch",
                        "severity": "error",
                        "message": f"Edge effect unit {edge.effect_unit} does not match company reporting unit {company.unit}.",
                    }
                )
        if source_basis == "after_tax" and target_basis == "after_tax" and target_metric in {"fcff", "operating_cash_flow"}:
            audit = getattr(edge, "calculation_audit", {}) or {}
            if not (audit.get("tax_treatment") or audit.get("no_second_tax") or "after_tax" in str(getattr(edge, "route_note", "")).lower()):
                issues.append(
                    {
                        "edge_id": edge.edge_id,
                        "code": "double_tax_risk_after_tax_to_cash_flow",
                        "severity": "warning",
                        "message": "After-tax earnings -> after-tax cash flow edge must carry an explicit no-second-tax marker in valuation mapping.",
                    }
                )
    return issues
