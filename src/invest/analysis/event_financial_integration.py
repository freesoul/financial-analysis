"""Event-to-dependency activation and authoritative valuation-bar recomputation (Milestone 7.5.4B.1).

Reuses the existing company dependency graph, disclosed sensitivities, forecast builder and DCF
engine. It never invents a generic multiplier or substitutes a market-price reaction for an
intrinsic-value change.
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,duplicate-code

from __future__ import annotations

import copy
import json

from ..valuation.forecasting import build_fcff_forecast
from ..valuation.general import consolidated_fcff_dcf
from ..valuation.methods import (
    assumption_map_first_tax,
    claims_with_modeled_dilution,
    normalized_terminal_fcff,
)


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _event_commodity(event: dict) -> tuple[str | None, str | None]:
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    text = " ".join([str(event.get("title") or ""), str(event.get("summary") or ""), str(event.get("event_category") or "")]).lower()
    commodity = str(metadata.get("commodity") or event.get("commodity") or "").lower()
    if "brent" in text or "brent" in commodity or "crude" in text or "crude" in commodity or "oil" in text:
        return "brent_crude", "USD_per_bbl"
    if "jet fuel" in text or "fuel" in text or "diesel" in text or "gasoline" in text:
        return "jet_fuel", "USD_per_gallon"
    if "natural gas" in text or "gas" in text:
        return "natural_gas", "USD_per_mmbtu"
    return (commodity or None), (str(metadata.get("unit")) if metadata.get("unit") else None)


def _filing_sensitivities(document: dict) -> list[dict]:
    dependencies = document.get("dependencies") if isinstance(document.get("dependencies"), dict) else {}
    disclosed = dependencies.get("disclosed_sensitivities") if isinstance(dependencies.get("disclosed_sensitivities"), dict) else None
    if disclosed is None:
        disclosed = document.get("disclosed_sensitivities") if isinstance(document.get("disclosed_sensitivities"), dict) else {}
    rows = disclosed.get("sensitivities") if isinstance(disclosed, dict) else []
    return [row for row in (rows or []) if isinstance(row, dict)]


def _dependency_edges(document: dict) -> list[dict]:
    dependencies = document.get("dependencies") if isinstance(document.get("dependencies"), dict) else {}
    rows = dependencies.get("dependencies")
    if not isinstance(rows, list):
        rows = dependencies.get("edges") if isinstance(dependencies.get("edges"), list) else []
    return [row for row in (rows or []) if isinstance(row, dict)]


def _edge_sensitivity_base(edge: dict) -> float | None:
    """Read the validated numeric sensitivity from either legacy or current dependency schemas."""
    sensitivity = edge.get("sensitivity")
    if isinstance(sensitivity, dict):
        value = _as_float(sensitivity.get("base"))
        if value is not None:
            return value
    uncertainty = edge.get("uncertainty")
    if isinstance(uncertainty, dict):
        value = _as_float(uncertainty.get("base"))
        if value is not None:
            return value
    for key in ("sensitivity_base", "sensitivity_per_unit", "amount"):
        value = _as_float(edge.get(key))
        if value is not None:
            return value
    return _as_float(sensitivity)


def _edge_factor_unit(edge: dict) -> str:
    explicit = str(edge.get("factor_unit") or "").strip()
    if explicit:
        return explicit
    cause = str(edge.get("cause_id") or "").lower()
    if "usd_per_gallon" in cause or "per_gallon" in cause:
        return "USD_per_gallon"
    if "usd_per_bbl" in cause or "per_bbl" in cause:
        return "USD_per_bbl"
    if "usd_per_mmbtu" in cause:
        return "USD_per_mmbtu"
    return ""


def _match_benchmark(row: dict, commodity: str | None) -> bool:
    if commodity is None:
        return False
    text = " ".join(
        str(part or "")
        for part in (
            row.get("benchmark"),
            (row.get("benchmark_factor_key") or {}).get("subject") if isinstance(row.get("benchmark_factor_key"), dict) else "",
            row.get("factor_key") if isinstance(row.get("factor_key"), str) else "",
            row.get("cause_id"),
            row.get("mechanism"),
        )
    ).lower()
    if commodity == "brent_crude":
        return any(token in text for token in ("brent", "crude oil", "crude_price", "crude.price"))
    if commodity == "jet_fuel":
        return any(token in text for token in ("jet fuel", "fuel price", "effective_aircraft_fuel"))
    return commodity.replace("_", " ") in text


def activate_company_dependencies(
    event: dict,
    document: dict,
    *,
    shock: dict,
) -> dict:
    """Activate existing company sensitivities/dependencies for an event shock.

    ``shock`` contains the factor move (for example ``delta_usd_per_bbl``), scenario name,
    horizon years, timing/duration assumptions and optional fuel translation evidence. Missing
    bridges are reported; they are never silently replaced by a naive per-barrel assumption.
    """
    event = event if isinstance(event, dict) else {}
    document = document if isinstance(document, dict) else {}
    shock = shock if isinstance(shock, dict) else {}
    commodity, unit = _event_commodity(event)
    commodity = str(shock.get("commodity") or commodity or "")
    unit = str(shock.get("factor_unit") or unit or "")
    delta = _as_float(shock.get("factor_delta"))
    if delta is None:
        for key in ("delta_usd_per_bbl", "delta_usd_per_gallon", "delta_price"):
            if _as_float(shock.get(key)) is not None:
                delta = _as_float(shock.get(key))
                break
    horizon = max(1, int(shock.get("horizon_years") or 5))
    scenario_name = str(shock.get("scenario_name") or "event_scenario")
    profile = document.get("profile") if isinstance(document.get("profile"), dict) else {}
    company_id = str(document.get("ticker") or profile.get("company_id") or event.get("company_id") or "").upper() or None
    currency = str(profile.get("valuation_currency") or document.get("valuation_currency") or "USD")
    unit_scale = str(profile.get("unit") or "USD_m")

    activations: list[dict] = []
    missing_bridges: list[dict] = []
    refused: list[dict] = []
    adjustments_by_line: dict[str, list[float]] = {}

    def _add_adjustment(line: str, values: list[float], meta: dict) -> None:
        existing = adjustments_by_line.setdefault(line, [0.0] * horizon)
        for index in range(horizon):
            existing[index] = round(existing[index] + (values[index] if index < len(values) else 0.0), 6)
        activations.append({"financial_line": line, **meta})

    # 1. Explicit disclosed sensitivity (highest evidence: filing carries scope, basis and exclusions).
    if commodity and delta is not None:
        for row in _filing_sensitivities(document):
            if not _match_benchmark(row, commodity):
                continue
            sensitivity = _as_float(row.get("sensitivity_per_unit_m"))
            risk_unit = str(row.get("factor_unit") or row.get("benchmark_factor_key", {}).get("unit") or "")
            tax_basis = str(row.get("tax_basis") or "").lower()
            metric = str(row.get("financial_metric") or "").lower()
            filing_unit = str(row.get("sensitivity_units") or "")
            if sensitivity is None:
                refused.append({"benchmark": row.get("benchmark"), "reason": "disclosed_sensitivity_missing_numeric_value", "row": row})
                continue
            if unit and risk_unit and unit != risk_unit:
                refused.append({"benchmark": row.get("benchmark"), "reason": f"unit_mismatch:{unit}_vs_{risk_unit}"})
                continue
            if "million_usd_per_usd" not in filing_unit.lower() and "usd_m" not in filing_unit.lower():
                refused.append({"benchmark": row.get("benchmark"), "reason": f"unsupported_sensitivity_units:{filing_unit}"})
                continue
            # Annual recurring effect before lag/duration; filed sensitivities are annual for the stated period.
            annual_effect = delta * sensitivity
            path = _timed_path(annual_effect, horizon=horizon, lag_months=float(shock.get("lag_months") or 0.0), duration_months=shock.get("duration_months"), scenario=scenario_name)
            after_tax = tax_basis == "after_tax" or "after_tax" in metric
            line = "after_tax_income" if after_tax else "operating_expense"
            bridge_status = (
                "after_tax_earnings_sensitivity_used_directly_as_after_tax_income_adjustment; "
                "engine applies line without second tax; assumption: no incremental D&A, capex or working-capital effect from the price move "
                "(explicitly disclosed, not hidden)"
                if after_tax
                else "pre_tax_sensitivity_applied_to_operating_expense"
            )
            _add_adjustment(
                line,
                path,
                {
                    "kind": "disclosed_sensitivity",
                    "method": "A_disclosed_company_sensitivity",
                    "source": "existing_disclosed_sensitivities",
                    "benchmark": row.get("benchmark") or row.get("benchmark_factor_key", {}).get("subject"),
                    "factor_delta": delta,
                    "factor_unit": unit or risk_unit,
                    "sensitivity_per_unit_m": sensitivity,
                    "sensitivity_units": filing_unit,
                    "tax_basis": row.get("tax_basis"),
                    "financial_metric": row.get("financial_metric"),
                    "scope": row.get("scope"),
                    "exclusions": row.get("exclusions"),
                    "quote": row.get("quote"),
                    "evidence_id": row.get("evidence_id"),
                    "source_url": row.get("source_url"),
                    "company_id": company_id,
                    "currency": currency,
                    "unit_scale": unit_scale,
                    "annual_effect_m": annual_effect,
                    "path_m": path,
                    "bridge_to_fcff": {
                        "status": "explicit_assumption_required",
                        "assumption": bridge_status,
                        "not_automatic_operating_profit": True,
                    },
                    "limitations": row.get("limitations") or [],
                    "approximate_language": bool(row.get("approximate_language")),
                },
            )

    # 2. Native quantitative company dependencies (e.g. gallons-consumed fuel cost sensitivity).
    jet_bridge = shock.get("fuel_price_translation") if isinstance(shock.get("fuel_price_translation"), dict) else {}
    edges = _dependency_edges(document)
    numeric_factor_edges = []
    for edge in edges:
        base = _edge_sensitivity_base(edge)
        edge_factor_unit = _edge_factor_unit(edge)
        factor_text = f"{edge.get('cause_id') or ''} {edge.get('factor_unit') or edge_factor_unit} {edge.get('mechanism') or ''}".lower()
        if base is None or base <= 0:
            continue
        disclosed_brent_present = any(act.get("kind") == "disclosed_sensitivity" and _match_benchmark({"benchmark": act.get("benchmark")}, "brent_crude") for act in activations)
        is_brent_edge = commodity == "brent_crude" and _match_benchmark(edge, "brent_crude")
        fuel_price_named = "effective_aircraft_fuel_price" in factor_text or "fuel price" in factor_text
        is_fuel_edge = (commodity == "brent_crude" and fuel_price_named) or (commodity == "jet_fuel" and fuel_price_named)
        if is_brent_edge and not disclosed_brent_present:
            # Quantitative graph edge already captures a validated Brent sensitivity; avoid double counting
            # a disclosed sensitivity for the same economic mechanism.
            numeric_factor_edges.append(("brent_crude", unit or edge_factor_unit or "USD_per_bbl", edge, base, 1.0))
        elif is_fuel_edge:
            numeric_factor_edges.append(("effective_fuel_price", "USD_per_gallon", edge, base, 1.0))

    for kind, factor_unit, edge, per_period_sensitivity, multiplier in numeric_factor_edges:
        financial_line = str(edge.get("financial_line") or "operating_expense")
        line = "operating_expense" if financial_line in {"operating_expense", "opex", "cogs"} else financial_line
        if kind == "effective_fuel_price":
            if not jet_bridge:
                missing_bridges.append(
                    {
                        "dependency_id": edge.get("dependency_id") or edge.get("edge_id"),
                        "missing": "verified_relationship_between_brent_shock_and_effective_jet_fuel_price",
                        "detail": (
                            "Existing Delta dependency measures fuel expense per USD/gallon of effective aircraft fuel price; "
                            "a Brent shock cannot be assumed to translate one-for-one into jet fuel. Supply an empirical "
                            "or explicitly ranged fuel-price translation to quantify this channel."
                        ),
                        "supported_dependency": {
                            "financial_line": "operating_expense",
                            "sensitivity_per_usd_per_gallon_m": per_period_sensitivity * 4.0,
                            "basis": edge.get("mechanism"),
                            "source": edge.get("source"),
                            "evidence_ids": edge.get("supporting_evidence_ids"),
                            "cautions": edge.get("estimation_methodology") or edge.get("limitations"),
                        },
                    }
                )
                continue
            beta = _as_float(jet_bridge.get("delta_fuel_usd_per_gallon_per_brent_usd_per_bbl"))
            if beta is None or not jet_bridge.get("evidence_ids"):
                refused.append({"dependency_id": edge.get("dependency_id"), "reason": "jet_fuel_translation_missing_evidence_or_coefficient"})
                continue
            fuel_delta = delta * beta
            # Native edge sensitivity is per quarter (annual consumption / 4); sustained annual effect = x4.
            annual_effect = fuel_delta * per_period_sensitivity * 4.0
            path = _timed_path(annual_effect, horizon=horizon, lag_months=float(shock.get("lag_months") or 0.0), duration_months=shock.get("duration_months"), scenario=scenario_name)
            _add_adjustment(
                line,
                path,
                {
                    "kind": "native_dependency_with_empirical_fuel_translation",
                    "method": str(jet_bridge.get("estimation_method") or "C_regression_derived_relationship"),
                    "source": "existing_dependencies",
                    "dependency_id": edge.get("dependency_id") or edge.get("edge_id"),
                    "mechanism": edge.get("mechanism"),
                    "brent_delta_usd_per_bbl": delta,
                    "fuel_price_beta_usd_per_gallon_per_usd_per_bbl": beta,
                    "fuel_delta_usd_per_gallon": fuel_delta,
                    "sensitivity_per_quarter_usd_per_gallon_m": per_period_sensitivity,
                    "annual_sensitivity_usd_per_gallon_m": per_period_sensitivity * 4.0,
                    "annual_effect_m": annual_effect,
                    "path_m": path,
                    "evidence": jet_bridge.get("evidence_ids"),
                    "evidence_quote": jet_bridge.get("evidence_quote"),
                    "regression": jet_bridge.get("regression"),
                    "limitations": jet_bridge.get("limitations") or ["observational fuel-price relationship; hedging, refinery and capacity effects may offset"],
                    "bridge_to_fcff": {
                        "status": "pre_tax_cost_to_ebit_fcff",
                        "assumption": "operating expense adjustment flows through pre-tax operating income at the engine cash tax rate; no volume or capacity response modelled",
                    },
                    "company_id": company_id,
                    "currency": currency,
                    "unit_scale": unit_scale,
                },
            )
            continue
        if delta is not None:
            annual_effect = (
                delta * per_period_sensitivity * multiplier * 4.0
                if factor_unit.startswith("USD_per_")
                and per_period_sensitivity < abs(float(edge.get("sensitivity", {}).get("high") or 0.0)) * 2
                and str(edge.get("factor_unit")) in {"USD_per_bbl", "USD_per_gallon"}
                and str(edge.get("basis_label") or "") != "disclosed"
                else delta * per_period_sensitivity
            )
            path = _timed_path(annual_effect, horizon=horizon, lag_months=float(shock.get("lag_months") or 0.0), duration_months=shock.get("duration_months"), scenario=scenario_name)
            _add_adjustment(
                line,
                path,
                {
                    "kind": "native_dependency",
                    "method": "B_derived_from_existing_validated_dependency",
                    "source": "existing_dependencies",
                    "dependency_id": edge.get("dependency_id") or edge.get("edge_id"),
                    "mechanism": edge.get("mechanism"),
                    "factor_delta": delta,
                    "sensitivity_per_unit_m": per_period_sensitivity,
                    "annual_effect_m": annual_effect,
                    "path_m": path,
                    "evidence_ids": edge.get("supporting_evidence_ids") or [],
                    "estimation_methodology": edge.get("estimation_methodology"),
                    "limitations": edge.get("limitations") or [],
                    "company_id": company_id,
                    "currency": currency,
                    "unit_scale": unit_scale,
                },
            )

    # 3. Qualitative dependencies touching the shock are recorded explicitly rather than quantified.
    qualitative = []
    if commodity:
        for edge in edges:
            if _edge_sensitivity_base(edge) is not None:
                continue
            if _match_benchmark(edge, commodity) or (commodity == "brent_crude" and "fuel" in jsonish(edge).lower()):
                qualitative.append(
                    {
                        "dependency_id": edge.get("dependency_id") or edge.get("edge_id"),
                        "financial_line": edge.get("financial_line"),
                        "mechanism": edge.get("mechanism"),
                        "status": edge.get("status"),
                        "reason_not_quantified": "existing dependency is qualitative or lacks a validated numeric sensitivity",
                    }
                )

    if not activations and not missing_bridges and not refused:
        missing_bridges.append(
            {
                "missing": "no_matching_company_dependency_or_disclosed_sensitivity",
                "detail": "Existing company dependencies and disclosed sensitivities do not expose a quantified channel for this factor.",
            }
        )

    return {
        "schema": "m7_5_4b_1_dependency_activation_v1",
        "event_id": event.get("canonical_event_id") or event.get("event_id"),
        "company_id": company_id,
        "scenario_name": scenario_name,
        "commodity": commodity,
        "factor_unit": unit,
        "factor_delta": delta,
        "horizon_years": horizon,
        "currency": currency,
        "unit_scale": unit_scale,
        "activations": activations,
        "adjustments_by_line": adjustments_by_line,
        "missing_bridges": missing_bridges,
        "refused": refused,
        "qualitative_dependencies": qualitative,
        "reused_existing_dependency_machinery": True,
        "assumptions_not_to_apply_without_bridge": [
            "every barrel of Brent translates directly into jet fuel cost without a verified relationship",
            "after-tax earnings sensitivity is automatically operating profit or FCFF without stating the bridge",
            "a disclosed partial-scope sensitivity equals consolidated company effect",
        ],
    }


def jsonish(value: object) -> str:
    """Compact JSON rendering used for dependency matching."""
    return json.dumps(value, default=str)


def _timed_path(annual_effect: float, *, horizon: int, lag_months: float, duration_months: object, scenario: str) -> list[float]:
    duration = _as_float(duration_months)
    if scenario == "ended" or (duration is not None and duration <= 0):
        return [0.0] * horizon
    return [round(annual_effect * _annual_fraction(year, lag_months=lag_months, duration_months=duration), 6) for year in range(horizon)]


def _annual_fraction(year_index: int, *, lag_months: float = 0.0, duration_months: float | None = None) -> float:
    if duration_months is None:
        start = max(0.0, lag_months / 12.0)
        if year_index + 1 <= start:
            return 0.0
        if year_index >= start:
            return min(1.0, year_index + 1 - start)
        return min(1.0, max(0.0, year_index + 1 - start))
    start = max(0.0, float(lag_months))
    end = start + max(0.0, float(duration_months))
    year_start = year_index * 12.0
    year_end = year_start + 12.0
    overlap = max(0.0, min(end, year_end) - max(start, year_start))
    return min(1.0, overlap / 12.0)


def _extract_valuation(result_or_document: dict) -> dict:
    if not isinstance(result_or_document, dict):
        return {}
    if isinstance(result_or_document.get("valuation"), dict):
        return result_or_document["valuation"]
    if isinstance(result_or_document.get("results"), list) and result_or_document["results"]:
        first = result_or_document["results"][0]
        if isinstance(first, dict) and isinstance(first.get("valuation"), dict):
            return first["valuation"]
    return result_or_document


def _extract_fixture(result_or_document: dict) -> dict:
    if isinstance(result_or_document, dict):
        if isinstance(result_or_document.get("forecast"), dict) and isinstance(result_or_document["forecast"].get("assumptions_fixture"), dict):
            return result_or_document["forecast"]["assumptions_fixture"]
        if isinstance(result_or_document.get("results"), list) and result_or_document["results"]:
            first = result_or_document["results"][0]
            if isinstance(first, dict) and isinstance(first.get("forecast"), dict):
                return first["forecast"].get("assumptions_fixture") or {}
    return {"terminal_growth": 0.025, "terminal_roi": 0.1, "terminal_margin": None}


def _schedule_from_adjustments(adjustments_by_line: dict, horizon: int) -> dict:
    lines = {}
    for line, values in (adjustments_by_line or {}).items():
        if not isinstance(values, list):
            if isinstance(values, (int, float)):
                values = [float(values)] * horizon
            else:
                continue
        padded = [float(values[index]) if index < len(values) else 0.0 for index in range(horizon)]
        lines[line] = {"values": padded}
    return {"lines": lines}


def revalue_event_scenario_via_engine(
    frozen_result: dict,
    *,
    event_id: str | None = None,
    scenario_name: str = "event_scenario",
    adjustments_by_line: dict | None = None,
    structural_terminal_change: bool = False,
    timing: dict | None = None,
    duration: dict | None = None,
    tax_treatment: dict | None = None,
    valuation_date: str | None = None,
    unrelated_assumptions_held_fixed: bool = True,
) -> dict:
    """Recompute intrinsic value using the authoritative valuation engine with dated adjustments.

    The original valuation is frozen and reproduced first. Adjustments apply only to the existing
    forecast schedule; terminal value is held at the frozen base unless a structural change is
    explicit. Currency, diluted shares, net-debt/claims bridge, WACC and all unrelated assumptions
    stay unchanged.
    """
    result = frozen_result if isinstance(frozen_result, dict) else {}
    valuation = _extract_valuation(result)
    profile = valuation.get("profile") if isinstance(valuation.get("profile"), dict) else {}
    if not profile or not valuation.get("assumptions") or not valuation.get("base_forecast") or not valuation.get("cost_of_capital"):
        return {
            "schema": "m7_5_4b_1_engine_scenario_revaluation_v1",
            "status": "refused",
            "reasons": ["frozen_valuation_inputs_missing"],
            "applied_market_price_change": False,
        }
    base_forecast = valuation["base_forecast"]
    base_rows = base_forecast.get("rows") if isinstance(base_forecast.get("rows"), list) else []
    assumptions = copy.deepcopy(valuation["assumptions"])
    horizon = len(base_rows) if base_rows else max(len((row or {}).get("values") or []) for row in assumptions if isinstance(row, dict))
    if horizon <= 0:
        return {"schema": "m7_5_4b_1_engine_scenario_revaluation_v1", "status": "refused", "reasons": ["forecast_horizon_unavailable"]}
    frozen_values = {
        "base_value_per_share": _as_float(valuation.get("base_value_per_share")),
        "base_enterprise_value": _as_float(valuation.get("base_enterprise_value")),
        "base_equity_value": _as_float(valuation.get("base_equity_value")),
        "currency": valuation.get("valuation_currency") or profile.get("valuation_currency"),
        "unit": valuation.get("unit") or profile.get("unit"),
        "shares": profile.get("shares"),
        "market_price": valuation.get("market_price"),
    }
    cost_cap = valuation["cost_of_capital"]
    claims = claims_with_modeled_dilution(profile.get("claims") or {}, base_forecast)
    fixture = _extract_fixture(result) or _extract_fixture(valuation)
    terminal_growth = _as_float(fixture.get("terminal_growth"))
    terminal_roi = _as_float(fixture.get("terminal_roi"))
    terminal_margin = _as_float(fixture.get("terminal_margin"))
    if terminal_growth is None or terminal_roi is None:
        return {"schema": "m7_5_4b_1_engine_scenario_revaluation_v1", "status": "refused", "reasons": ["terminal_assumptions_missing_from_frozen_inputs"]}
    base_terminal_fcff = normalized_terminal_fcff(
        base_rows,
        terminal_growth,
        terminal_margin=terminal_margin,
        terminal_roi=terminal_roi,
        tax_rate=float(assumption_map_first_tax(assumptions)),
    )
    base_method = consolidated_fcff_dcf(
        base_forecast,
        wacc=cost_cap["wacc"],
        terminal_growth=terminal_growth,
        claims=claims,
        currency=profile["valuation_currency"],
        terminal_fcff_override=base_terminal_fcff,
    )
    recomputed_base_ps = float(base_method["outputs"]["value_per_share"])
    if frozen_values["base_value_per_share"] is not None and abs(recomputed_base_ps - frozen_values["base_value_per_share"]) > 0.01:
        return {
            "schema": "m7_5_4b_1_engine_scenario_revaluation_v1",
            "status": "refused",
            "reasons": ["frozen_base_value_not_reproduced_by_engine"],
            "frozen_base_value_per_share": frozen_values["base_value_per_share"],
            "recomputed_base_value_per_share": recomputed_base_ps,
            "applied_market_price_change": False,
        }
    schedule = _schedule_from_adjustments(adjustments_by_line or {}, horizon)
    if not schedule["lines"]:
        return {
            "schema": "m7_5_4b_1_engine_scenario_revaluation_v1",
            "status": "refused",
            "reasons": ["no_financial_adjustments_supplied"],
            "applied_market_price_change": False,
        }
    try:
        adjusted_forecast = build_fcff_forecast(
            profile["actuals"],
            assumptions,
            horizon=horizon,
            scenario=scenario_name,
            dependency_schedule=schedule,
            evidence_by_id=valuation.get("evidence_by_id")
            or result.get("evidence_by_id")
            or {str(row.get("evidence_id")): row for row in (result.get("evidence") or []) if isinstance(row, dict) and row.get("evidence_id")},
        )
        if structural_terminal_change:
            terminal_fcff = normalized_terminal_fcff(
                adjusted_forecast["rows"],
                terminal_growth,
                terminal_margin=terminal_margin,
                terminal_roi=terminal_roi,
                tax_rate=float(assumption_map_first_tax(assumptions)),
            )
            terminal_basis = "adjusted_structural_terminal"
        else:
            terminal_fcff = base_terminal_fcff
            terminal_basis = "frozen_base_terminal_held_constant"
        adjusted_method = consolidated_fcff_dcf(
            adjusted_forecast,
            wacc=cost_cap["wacc"],
            terminal_growth=terminal_growth,
            claims=claims,
            currency=profile["valuation_currency"],
            terminal_fcff_override=terminal_fcff,
        )
    except Exception as exc:  # pylint: disable=broad-except
        return {
            "schema": "m7_5_4b_1_engine_scenario_revaluation_v1",
            "status": "refused",
            "reasons": ["valuation_engine_validation_error", f"{type(exc).__name__}: {str(exc)[:200]}"],
            "applied_market_price_change": False,
        }
    base_outputs = base_method["outputs"]
    adjusted_outputs = adjusted_method["outputs"]
    delta_ps = float(adjusted_outputs["value_per_share"]) - float(base_outputs["value_per_share"])
    delta_ev = float(adjusted_outputs["enterprise_value"]) - float(base_outputs["enterprise_value"])
    delta_eq = float(adjusted_outputs["equity_value"]) - float(base_outputs["equity_value"])
    return {
        "schema": "m7_5_4b_1_engine_scenario_revaluation_v1",
        "status": "completed",
        "event_id": event_id,
        "scenario_name": scenario_name,
        "authoritative_engine": "invest.valuation.engine.consolidated_fcff_dcf",
        "frozen_valuation_verified": True,
        "original_intrinsic_value": {
            "value_per_share": float(base_outputs["value_per_share"]),
            "enterprise_value": float(base_outputs["enterprise_value"]),
            "equity_value": float(base_outputs["equity_value"]),
            "frozen_value_per_share": frozen_values["base_value_per_share"],
            "frozen_enterprise_value": frozen_values["base_enterprise_value"],
            "frozen_equity_value": frozen_values["base_equity_value"],
            "currency": profile["valuation_currency"],
            "unit": profile.get("unit"),
            "shares": profile.get("shares"),
            "market_price": valuation.get("market_price"),
            "valuation_date": valuation_date or valuation.get("valuation_date") or valuation.get("as_of") or "not_recorded_in_frozen_input",
        },
        "adjusted_intrinsic_value": {
            "value_per_share": float(adjusted_outputs["value_per_share"]),
            "enterprise_value": float(adjusted_outputs["enterprise_value"]),
            "equity_value": float(adjusted_outputs["equity_value"]),
            "currency": profile["valuation_currency"],
            "unit": profile.get("unit"),
        },
        "intrinsic_value_change": {
            "value_per_share": round(delta_ps, 6),
            "enterprise_value": round(delta_ev, 6),
            "equity_value": round(delta_eq, 6),
            "percentage_of_original_intrinsic_value": round(delta_ps / float(base_outputs["value_per_share"]), 6) if float(base_outputs["value_per_share"]) else None,
        },
        "incremental_adjustments": {
            "schedule": schedule,
            "timing": timing or {"note": "adjustments already timed by year in schedule"},
            "duration": duration or {"note": "duration encoded in adjusted forecast rows; terminal held frozen unless structural"},
            "tax_treatment": tax_treatment or {"note": "after_tax_income line is not taxed twice; pre-tax lines use engine cash tax rate"},
        },
        "terminal_value_treatment": {
            "basis": terminal_basis,
            "base_terminal_fcff": base_terminal_fcff,
            "adjusted_terminal_fcff": terminal_fcff,
            "temporary_event_does_not_alter_terminal_value": not structural_terminal_change,
        },
        "preserved_inputs": {
            "currency": profile["valuation_currency"],
            "unit": profile.get("unit"),
            "shares": profile.get("shares"),
            "claims": copy.deepcopy(profile.get("claims") or {}),
            "wacc": cost_cap["wacc"],
            "terminal_growth": terminal_growth,
            "terminal_roi": terminal_roi,
            "terminal_margin": terminal_margin,
            "unrelated_assumptions_held_fixed": unrelated_assumptions_held_fixed,
            "forecast_assumption_fingerprint": hash(jsonish(assumptions)),
        },
        "adjusted_forecast_checks": adjusted_forecast.get("checks"),
        "valuation_checks": adjusted_method.get("checks"),
        "applied_market_price_change": False,
        "market_price_change_is_not_intrinsic_value_change": True,
        "limitations": [
            "intrinsic-value change is conditional on the stated dated financial adjustments and is not a predicted share-price move",
            "assumptions unrelated to the event are held fixed",
            "after-tax earnings sensitivity to FCFF bridge requires explicit assumption (no incremental D&A/capex/working capital unless supplied)",
        ],
    }
