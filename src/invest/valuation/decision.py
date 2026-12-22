"""Scenario valuation, sensitivity, driver contribution, break-even, uncertainty and freezing."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime

from ..errors import ModelValidationError

METHOD_BASIS = {
    "consolidated_fcff_dcf": "enterprise_fcff_dcf",
    "segment_fcff_dcf": "enterprise_fcff_dcf",
    "multi_stage_fade_fcff": "enterprise_fcff_dcf",
    "high_growth_valuation": "enterprise_fcff_dcf",
    "relative_valuation_historical": "relative_multiples",
    "forward_relative_valuation": "relative_multiples",
    "peer_valuation": "relative_multiples",
    "sum_of_the_parts": "sum_of_parts",
    "bank_residual_income": "financials_equity_income",
    "insurer_valuation": "financials_equity_income",
    "reit_nav_affo": "reit_nav_affo",
    "commodity_normalized_cycle": "commodity_cycle",
    "finite_resource_valuation": "commodity_cycle",
    "regulated_utility_valuation": "regulated_rab",
    "project_finance_valuation": "project_equity",
    "distressed_recovery_valuation": "distress_recovery",
}


def _instrument_value(result: dict) -> tuple[float | None, str]:
    outputs = result.get("outputs") or result.get("calculations") or {}
    for key in ("value_per_share", "implied_value_median", "implied_value", "implied_value_per_unit", "equity_value", "enterprise_value"):
        if outputs.get(key) is not None:
            try:
                return float(outputs[key]), key
            except (TypeError, ValueError):
                continue
    return None, ""


def combine_independent_methods(results: list[dict], *, method_basis: dict[str, str] | None = None) -> dict:
    """Combine model results without mechanically averaging incompatible valuation bases."""
    mapping = {**METHOD_BASIS, **(method_basis or {})}
    applicable = []
    rejected = []
    for result in results:
        if not result.get("applicable", True):
            rejected.append({"template_id": result.get("template_id"), "reasons": result.get("refusal_reasons", [])})
            continue
        value, field = _instrument_value(result)
        if value is None or not math.isfinite(value):
            rejected.append({"template_id": result.get("template_id"), "reasons": ["no_value_per_share_or_equity_output"]})
            continue
        template_id = str(result.get("template_id") or result.get("model") or "")
        applicable.append(
            {
                "template_id": template_id,
                "version": result.get("template_version", result.get("version")),
                "basis": mapping.get(template_id, "unknown"),
                "value": value,
                "field": field,
                "status": result.get("status", "production"),
                "confidence": result.get("confidence", "medium"),
                "warnings": result.get("warnings", []),
            }
        )
    groups: dict[str, list[dict]] = {}
    for row in applicable:
        groups.setdefault(row["basis"], []).append(row)
    compatible_groups = []
    for basis, rows in sorted(groups.items()):
        values = sorted(row["value"] for row in rows)
        count = len(values)
        median = values[count // 2] if count % 2 else (values[count // 2 - 1] + values[count // 2]) / 2.0
        compatible_groups.append(
            {
                "basis": basis,
                "methods": rows,
                "count": count,
                "median": median,
                "range": [values[0], values[-1]],
                "dispersion_pct": ((values[-1] - values[0]) / abs(median) * 100.0) if median else None,
            }
        )
    basis_count = len(compatible_groups)
    consensus = None
    if basis_count == 1:
        group = compatible_groups[0]
        consensus = {
            "basis": group["basis"],
            "median": group["median"],
            "range": group["range"],
            "method_count": group["count"],
            "note": "Methods share the same valuation basis; median and range are reported without mechanical cross-basis averaging.",
        }
    elif basis_count == 0:
        consensus = None
    else:
        consensus = {
            "not_averaged": True,
            "reason": "Incompatible valuation bases present; mechanical averaging would mix enterprise DCF, financial equity income, relative multiples, NAV or recovery bases.",
            "basis_groups": [group["basis"] for group in compatible_groups],
        }
    return {
        "applicable_methods": applicable,
        "rejected_methods": rejected,
        "compatible_groups": compatible_groups,
        "consensus": consensus,
        "basis_count": basis_count,
        "mechanical_cross_basis_average_prohibited": True,
    }


def scenario_valuation_summary(
    scenario_results: dict[str, dict],
    *,
    probabilities: dict[str, float] | None = None,
    probability_supported: bool = False,
    market_price: float | None = None,
) -> dict:
    """Summarize base/bear/bull and macro shock valuations; use unweighted scenarios when probabilities lack support."""
    if not scenario_results:
        raise ModelValidationError("scenario_results required")
    rows = []
    for scenario_id, result in scenario_results.items():
        value = result.get("value_per_share", result.get("equity_value"))
        if value is None:
            raise ModelValidationError(f"scenario {scenario_id} missing value")
        rows.append({"scenario_id": scenario_id, "value_per_share": float(value), "equity_value": result.get("equity_value"), "assumptions": result.get("assumptions", {})})
    values = [row["value_per_share"] for row in rows]
    probabilities_valid = False
    weighted_value = None
    if probabilities and probability_supported:
        if set(probabilities) != set(scenario_results):
            raise ModelValidationError("probabilities must match scenario ids")
        if any(float(value) < 0 for value in probabilities.values()):
            raise ModelValidationError("probabilities cannot be negative")
        total = sum(float(value) for value in probabilities.values())
        if abs(total - 1.0) > 1e-4:
            raise ModelValidationError("probabilities must sum to 1")
        probabilities_valid = True
        weighted_value = sum(float(probabilities[row["scenario_id"]]) * row["value_per_share"] for row in rows)
    base_row = next((row for row in rows if row["scenario_id"] in ("base", "baseline")), None)
    upsides = [value - base_row["value_per_share"] for value in values] if base_row else []
    summary = {
        "scenarios": rows,
        "valuation_range": [min(values), max(values)],
        "upside_from_base": max(upsides) if upsides else None,
        "downside_from_base": min(upsides) if upsides else None,
        "weighted_value": weighted_value,
        "probabilities_used": probabilities_valid,
        "probability_basis": "explicit_supported_probabilities" if probabilities_valid else "unsupported_probabilities_presented_unweighted",
        "unweighted": not probabilities_valid,
        "scenario_count": len(rows),
    }
    if market_price is not None:
        summary["market_price"] = market_price
        summary["base_upside_pct"] = ((base_row["value_per_share"] / market_price - 1.0) * 100.0) if base_row and market_price else None
    return summary


def sensitivity_table(value_function, row_name: str, row_values: list[float], col_name: str, col_values: list[float]) -> dict:
    """Deterministic two-way sensitivity table; cells that refuse/invalid are marked with reason."""
    if not row_values or not col_values:
        raise ModelValidationError("sensitivity row/column values required")
    cells = []
    for row_value in row_values:
        row_cells = []
        for col_value in col_values:
            try:
                result = value_function({row_name: float(row_value), col_name: float(col_value)})
                value = result.get("value_per_share", result.get("equity_value", result)) if isinstance(result, dict) else result
                row_cells.append({"value": value, "error": None})
            except (ModelValidationError, ValueError, ZeroDivisionError) as exc:
                row_cells.append({"value": None, "error": str(exc)})
        cells.append({"row_value": row_value, "cells": row_cells})
    return {
        "row_parameter": row_name,
        "column_parameter": col_name,
        "row_values": row_values,
        "column_values": col_values,
        "cells": cells,
        "format": "rows x columns of value_per_share",
    }


def driver_contribution_analysis(
    base_value: float,
    driver_results: dict[str, dict | float],
    *,
    tolerance_pct: float = 1.0,
) -> dict:
    """One-at-a-time driver contributions with explicit interaction residual and order dependence note."""
    base = float(base_value)
    contributions = []
    for driver, result in driver_results.items():
        value = result.get("value_per_share", result.get("value")) if isinstance(result, dict) else result
        if value is None:
            continue
        change = float(value) - base
        contributions.append({"driver": driver, "value": float(value), "value_change": change, "contribution_pct_of_base": (change / base * 100.0) if base else None})
    contributions.sort(key=lambda item: -abs(item["value_change"]))
    total = sum(item["value_change"] for item in contributions)
    return {
        "base_value": base,
        "tolerance_pct_used": tolerance_pct,
        "drivers": contributions,
        "sum_of_one_at_a_time_changes": total,
        "note": "One-at-a-time contributions are marginal and order-dependent; they are not additive when drivers interact. Remaining scenario change is interaction/residual, not a separate fundamental driver.",
    }


def terminal_value_dependence(enterprise_value: float, pv_terminal_value: float, *, high_dependence_threshold: float = 0.80) -> dict:
    """Report terminal value share of EV and flag high dependence."""
    ev = float(enterprise_value)
    pv_tv = float(pv_terminal_value)
    share = pv_tv / ev if ev else None
    return {
        "enterprise_value": ev,
        "pv_terminal_value": pv_tv,
        "terminal_value_share": share,
        "high_terminal_dependence": share is not None and share >= high_dependence_threshold,
        "note": "Terminal value dependence is reported explicitly; high dependence increases sensitivity to terminal growth/WACC and mature-margin assumptions.",
    }


def break_even_assumptions(
    *,
    base_value_per_share: float,
    market_price: float,
    base_assumptions: dict,
    solvers: dict,
    bounds: dict | None = None,
) -> dict:
    """Compute break-even assumption values needed to justify a market price for each driver."""
    results = {}
    base = float(base_value_per_share)
    price = float(market_price)
    if price <= 0:
        raise ModelValidationError("market_price must be positive")
    for name, solver in solvers.items():
        driver_bounds = (bounds or {}).get(name)
        try:
            result = solver(price, driver_bounds)
            results[name] = {
                "base": base_assumptions.get(name),
                "break_even": result.get("implied_parameter", result.get("value")),
                "required_change_vs_base": (
                    float(result.get("implied_parameter", result.get("value"))) - float(base_assumptions.get(name))
                    if base_assumptions.get(name) is not None and result.get("implied_parameter", result.get("value")) is not None
                    else None
                ),
                "solved": result.get("solved", result.get("implied_parameter") is not None or result.get("value") is not None),
                "details": result,
            }
        except (ModelValidationError, ValueError, ZeroDivisionError) as exc:
            results[name] = {"base": base_assumptions.get(name), "break_even": None, "solved": False, "error": str(exc)}
    unsolved = [name for name, row in results.items() if not row.get("solved")]
    return {
        "base_value_per_share": base,
        "market_price": price,
        "base_over_under_pct": (base / price - 1.0) * 100.0,
        "break_even_drivers": results,
        "unsolved_drivers": unsolved,
    }


def market_implied_expectations(reverse_results: dict[str, dict], *, feasibility: dict | None = None) -> dict:
    """Summarize market-implied parameter values and feasibility flags."""
    rows = []
    for name, result in reverse_results.items():
        implied = result.get("implied_parameter")
        feasible = feasibility.get(name, None) if feasibility else None
        rows.append(
            {
                "expectation": name,
                "implied": implied,
                "solved": result.get("solved", implied is not None),
                "solutions": result.get("solutions", []),
                "feasible": feasible,
                "note": "Market-implied expectation is solved from observed price; feasibility requires comparison to historical/evidence-supported ranges.",
            }
        )
    return {"expectations": rows, "unsolved": [row["expectation"] for row in rows if not row["solved"]]}


def valuation_uncertainty_confidence(
    *,
    method_results: list[dict],
    scenario_range: list[float] | None = None,
    consistency_checks: list[dict] | None = None,
    missing_information: list[str] | None = None,
    unresolved_dependencies: list[dict] | None = None,
    data_completeness: float | None = None,
) -> dict:
    """Deterministic confidence rubric based on method agreement, checks, gaps and scenario range."""
    checks = consistency_checks or []
    failed = [check for check in checks if not check.get("passed", True) and check.get("severity") in ("error", "warning")]
    missing = missing_information or []
    unresolved = unresolved_dependencies or []
    values = []
    for result in method_results:
        if result.get("applicable", True):
            value, _ = _instrument_value(result)
            if value is not None:
                values.append(value)
    dispersion_pct = None
    if len(values) >= 2:
        median = sorted(values)[len(values) // 2]
        dispersion_pct = (max(values) - min(values)) / abs(median) * 100.0 if median else None
    scenario_dispersion_pct = None
    if scenario_range and len(scenario_range) == 2 and scenario_range[0]:
        scenario_dispersion_pct = abs(scenario_range[1] - scenario_range[0]) / abs(scenario_range[0]) * 100.0
    score = 100.0
    reasons = []
    if len(values) == 0:
        score = 0.0
        reasons.append("no_applicable_valuation_method")
    elif len(values) == 1:
        score -= 20.0
        reasons.append("single_method_only")
    if dispersion_pct is not None and dispersion_pct > 35:
        score -= 15.0
        reasons.append(f"material_method_disagreement:{dispersion_pct:.1f}%")
    if failed:
        score -= min(30.0, 8.0 * len(failed))
        reasons.append(f"{len(failed)}_consistency_checks_failed_or_warned")
    if missing:
        score -= min(20.0, 4.0 * len(missing))
        reasons.append(f"{len(missing)}_missing_information_items")
    if unresolved:
        score -= min(20.0, 4.0 * len(unresolved))
        reasons.append(f"{len(unresolved)}_unresolved_dependencies")
    if scenario_dispersion_pct is not None and scenario_dispersion_pct > 60:
        score -= 10.0
        reasons.append(f"wide_scenario_dispersion:{scenario_dispersion_pct:.1f}%")
    if data_completeness is not None and data_completeness < 0.7:
        score -= 15.0
        reasons.append(f"data_completeness_low:{data_completeness:.0%}")
    score = max(0.0, min(100.0, score))
    label = "high" if score >= 75 else "medium" if score >= 50 else "low"
    return {
        "confidence_score": score,
        "confidence_label": label,
        "method_dispersion_pct": dispersion_pct,
        "scenario_dispersion_pct": scenario_dispersion_pct,
        "failed_or_warned_checks": len(failed),
        "missing_information_count": len(missing),
        "unresolved_dependency_count": len(unresolved),
        "reasons": reasons,
        "note": "Confidence is a deterministic rubric describing evidence/model quality, not a probability of investment return.",
    }


def methodology_disagreement_reasons(method_results: list[dict]) -> list[dict]:
    """Explain observable reasons for value disagreement between methods from their inputs/status."""
    rows = []
    for result in method_results:
        if not result.get("applicable", True):
            continue
        value, field = _instrument_value(result)
        rows.append(
            {
                "template_id": result.get("template_id", result.get("model")),
                "basis": METHOD_BASIS.get(str(result.get("template_id", result.get("model"))), "unknown"),
                "value": value,
                "field": field,
                "warnings": result.get("warnings", []),
                "limitations": result.get("limitations", result.get("calculations", {}).get("limitations", [])),
            }
        )
    reasons = []
    bases = {row["basis"] for row in rows}
    if len(bases) > 1:
        reasons.append({"factor": "incompatible_valuation_basis", "detail": f"Methods span {sorted(bases)}; values are not directly comparable or mechanically averageable."})
    for row in rows:
        for warning in row.get("warnings", []):
            reasons.append({"factor": f"{row['template_id']}_warning", "detail": warning})
    return reasons


def freeze_valuation(payload: dict, *, as_of: datetime | str | None = None) -> dict:
    """Freeze an independent valuation before revealing external analyst conclusions."""
    as_of_text = as_of.isoformat().replace("+00:00", "Z") if isinstance(as_of, datetime) else (as_of or datetime.now(UTC).isoformat().replace("+00:00", "Z"))
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return {
        "frozen_at": as_of_text,
        "fingerprint": digest,
        "payload": payload,
        "freeze_rule": "Independent valuation is computed and frozen before external analyst targets/ratings are revealed; external comparisons reference this fingerprint and never modify the frozen valuation.",
    }


def verify_frozen_valuation(frozen: dict) -> bool:
    """Verify frozen valuation payload matches fingerprint."""
    payload = frozen.get("payload")
    if not isinstance(payload, dict):
        return False
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return digest == frozen.get("fingerprint")
