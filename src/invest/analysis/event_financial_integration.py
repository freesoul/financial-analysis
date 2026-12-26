"""Event-to-dependency activation and authoritative valuation-bar recomputation (Milestone 7.5.4B.1).

Reuses the existing company dependency graph, disclosed sensitivities, forecast builder and DCF
engine. It never invents a generic multiplier or substitutes a market-price reaction for an
intrinsic-value change.
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,duplicate-code

from __future__ import annotations

import copy
import json

from ..dependencies.model import MODEL_PERIOD_BASIS, PERIOD_BASIS_PERIODS_PER_YEAR, normalize_period_basis
from ..errors import ValidationError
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


def _basis_token(value: object) -> str | None:
    """Return a short explicit basis token, ignoring legacy free-text notes."""
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("period_basis", "model_period_basis", "source_period_basis", "basis", "period_type", "type"):
            token = _basis_token(value.get(key))
            if token is not None:
                return token
        return None
    text = str(value).strip()
    if not text or len(text) > 40 or len(text.split()) > 3:
        return None
    return text


def _resolve_explicit_basis(candidates: list[tuple[object, str]]) -> tuple[str | None, str | None, str | None]:
    """Resolve ``(canonical_basis, source, unsupported_token)`` from explicit candidates.

    Only explicitly supplied, supported bases (annual/quarterly/semi-annual/
    monthly) are honoured.  An explicitly supplied but unsupported basis is
    reported via the third element so the caller can refuse rather than guess.
    """
    for value, source in candidates:
        token = _basis_token(value)
        if token is None:
            continue
        try:
            return normalize_period_basis(token), source, None
        except ValidationError:
            return None, source, token
    return None, None, None


def _disclosed_row_basis(row: dict) -> tuple[str, str, str | None]:
    """Period basis of a disclosed-sensitivity row (annual by parser contract)."""
    applicability = row.get("period_applicability") if isinstance(row.get("period_applicability"), dict) else {}
    basis, source, unsupported = _resolve_explicit_basis(
        [
            (row.get("period_basis"), "disclosed_row_period_basis"),
            (row.get("period_type"), "disclosed_row_period_type"),
            (applicability.get("supported_period_type"), "disclosed_row_supported_period_type"),
        ]
    )
    if unsupported is not None:
        return "", source or "", unsupported
    if basis is None:
        # ``parse_disclosed_sensitivities`` only emits annual sensitivities
        # ("annual ... effect"), so annual is the disclosed-row schema
        # contract for legacy rows that predate the explicit field.
        return "annual", "disclosed_sensitivity_schema_annual_default", None
    return basis, source or "", None


def _edge_period_bases(edge: dict) -> tuple[str, str | None, str, str | None]:
    """Explicit period bases of a native edge: ``(basis, source_basis, basis_source, unsupported)``."""
    audit = edge.get("calculation_audit") if isinstance(edge.get("calculation_audit"), dict) else {}
    audit_info = audit.get("period_basis_info") if isinstance(audit.get("period_basis_info"), dict) else {}
    sensitivity = edge.get("sensitivity") if isinstance(edge.get("sensitivity"), dict) else {}
    period = edge.get("period") if isinstance(edge.get("period"), dict) else {}
    basis, source, unsupported = _resolve_explicit_basis(
        [
            (edge.get("period_basis"), "edge_period_basis"),
            (sensitivity.get("period_basis"), "edge_sensitivity_period_basis"),
            (audit_info.get("period_basis") or audit_info.get("model_period_basis"), "edge_calculation_audit_period_basis_info"),
            (audit.get("period_basis"), "edge_calculation_audit_period_basis"),
            (period.get("model_period_basis"), "edge_period_model_period_basis"),
        ]
    )
    if unsupported is not None:
        return "", None, source or "", unsupported
    if basis is None:
        # Native edges are computed for the quarterly model graph; the
        # model-period basis is their schema contract (recorded explicitly
        # as the source so the assumption is never hidden).  This is a
        # schema default, never a magnitude heuristic.
        basis, source = MODEL_PERIOD_BASIS, "model_period_schema_default_quarterly"
    disclosed = audit.get("disclosed_sensitivity") if isinstance(audit.get("disclosed_sensitivity"), dict) else {}
    source_basis, _src, source_unsupported = _resolve_explicit_basis(
        [
            (edge.get("source_period_basis"), "edge_source_period_basis"),
            (audit_info.get("source_period_basis") or audit_info.get("source_basis"), "edge_calculation_audit_source_period_basis"),
            (audit.get("source_period_basis"), "edge_calculation_audit_source_period_basis"),
            (disclosed.get("source_period_basis") or disclosed.get("period_basis") or disclosed.get("period_type"), "edge_disclosed_sensitivity_source_period_basis"),
            (period.get("source_period_basis") or period.get("period_type"), "edge_period_source_period_basis"),
        ]
    )
    if source_unsupported is not None:
        return basis, None, source or "", source_unsupported
    return basis, source_basis, source or "", None


_MONTHS_PER_BASIS_PERIOD = {"annual": 12.0, "quarterly": 3.0, "semi-annual": 6.0, "monthly": 1.0}


def _period_applicability(
    *,
    supported_duration_months: float | None,
    supported_period_type: str | None = None,
    supported_period_year: object = None,
    lag_months: float = 0.0,
    duration_months: object = None,
    horizon_years: int = 5,
) -> dict:
    """Classify whether a timed application stays within the supported period.

    ``extrapolation_beyond_supported_period`` is True when the scenario's
    lag+duration (or the full forecast horizon when no duration is given)
    extends past the period the sensitivity was disclosed/estimated for.
    The application is labelled, never silently presented as permanent.
    """
    duration = _as_float(duration_months)
    end_month = (max(0.0, float(lag_months)) + duration) if duration is not None else float(horizon_years) * 12.0
    supported = float(supported_duration_months) if supported_duration_months is not None else None
    extrapolation_months = max(0.0, end_month - supported) if supported is not None else 0.0
    beyond = supported is not None and extrapolation_months > 0
    return {
        "period_applicability": "extrapolation_beyond_supported_period" if beyond else "within_supported_period" if supported is not None else "not_specified_by_source",
        "extrapolation_beyond_supported_period": bool(beyond),
        "supported_period_type": supported_period_type,
        "supported_period_year": supported_period_year,
        "supported_duration_months": supported,
        "application_end_month": end_month,
        "extrapolation_months": extrapolation_months,
        "note": (
            "Sensitivity is supported only for the disclosed period; applying it beyond that period is extrapolation, not disclosed permanent validity."
            if beyond
            else "Timed application stays within the supported period of the sensitivity."
            if supported is not None
            else "Source does not specify a supported period; duration is a scenario assumption."
        ),
    }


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
            # Annual recurring effect before lag/duration, annualised with the
            # row's explicit period basis (annual x1, quarterly x4, ...).
            disclosed_basis, disclosed_basis_source, disclosed_unsupported = _disclosed_row_basis(row)
            if disclosed_unsupported is not None:
                refused.append({"benchmark": row.get("benchmark"), "reason": f"unsupported_period_basis:{disclosed_unsupported}", "period_basis_source": disclosed_basis_source})
                continue
            annualization_factor = PERIOD_BASIS_PERIODS_PER_YEAR[disclosed_basis]
            annual_sensitivity = sensitivity * annualization_factor
            annual_effect = delta * annual_sensitivity
            path = _timed_path(annual_effect, horizon=horizon, lag_months=float(shock.get("lag_months") or 0.0), duration_months=shock.get("duration_months"), scenario=scenario_name)
            row_applicability = row.get("period_applicability") if isinstance(row.get("period_applicability"), dict) else {}
            supported_months = _as_float(row.get("supported_duration_months"))
            if supported_months is None:
                supported_months = _as_float(row_applicability.get("supported_duration_months"))
            if supported_months is None:
                supported_months = _MONTHS_PER_BASIS_PERIOD.get(disclosed_basis)
            applicability = _period_applicability(
                supported_duration_months=supported_months,
                supported_period_type=str(row_applicability.get("supported_period_type") or row.get("supported_period_type") or disclosed_basis),
                supported_period_year=row.get("period_year") if row.get("period_year") is not None else row_applicability.get("supported_period_year"),
                lag_months=float(shock.get("lag_months") or 0.0),
                duration_months=shock.get("duration_months"),
                horizon_years=horizon,
            )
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
                    "period_basis": disclosed_basis,
                    "source_period_basis": disclosed_basis,
                    "period_basis_source": disclosed_basis_source,
                    "annualization_factor": annualization_factor,
                    "annual_sensitivity_per_unit_m": annual_sensitivity,
                    "period_applicability": applicability["period_applicability"],
                    "extrapolation_beyond_supported_period": applicability["extrapolation_beyond_supported_period"],
                    "supported_period": {
                        "period_type": applicability["supported_period_type"],
                        "period_year": applicability["supported_period_year"],
                        "supported_duration_months": applicability["supported_duration_months"],
                    },
                    "period_applicability_detail": applicability,
                    "filing_year": row.get("period_year"),
                    "period_year": row.get("period_year"),
                    "sensitivity_currency": (row.get("benchmark_factor_key") or {}).get("currency") if isinstance(row.get("benchmark_factor_key"), dict) else None,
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
            numeric_factor_edges.append(("brent_crude", unit or edge_factor_unit or "USD_per_bbl", edge, base))
        elif is_fuel_edge:
            numeric_factor_edges.append(("effective_fuel_price", "USD_per_gallon", edge, base))

    for kind, factor_unit, edge, per_period_sensitivity in numeric_factor_edges:
        financial_line = str(edge.get("financial_line") or "operating_expense")
        line = "operating_expense" if financial_line in {"operating_expense", "opex", "cogs"} else financial_line
        # Annualise with the edge's explicit period basis only (annual x1,
        # quarterly x4, semi-annual x2, monthly x12); never a magnitude guess.
        edge_basis, edge_source_basis, edge_basis_source, edge_basis_unsupported = _edge_period_bases(edge)
        if edge_basis_unsupported is not None:
            refused.append(
                {
                    "dependency_id": edge.get("dependency_id") or edge.get("edge_id"),
                    "reason": f"unsupported_period_basis:{edge_basis_unsupported}",
                    "period_basis_source": edge_basis_source,
                }
            )
            continue
        annualization_factor = PERIOD_BASIS_PERIODS_PER_YEAR[edge_basis]
        annual_sensitivity = per_period_sensitivity * annualization_factor
        edge_audit = edge.get("calculation_audit") if isinstance(edge.get("calculation_audit"), dict) else {}
        _disclosed_row = edge_audit.get("disclosed_sensitivity") if isinstance(edge_audit.get("disclosed_sensitivity"), dict) else {}
        _edge_applicability_src = edge_audit.get("period_applicability") if isinstance(edge_audit.get("period_applicability"), dict) else {}
        _is_disclosed_edge = (
            str(edge.get("estimation_method") or "").upper().startswith("A") or "disclosed" in str(edge.get("basis_label") or "").lower() or bool(_disclosed_row) or edge_source_basis == "annual"
        )
        _supported_months = _as_float(_edge_applicability_src.get("supported_duration_months")) or _as_float(_disclosed_row.get("supported_duration_months"))
        if _supported_months is None and _is_disclosed_edge and edge_source_basis == "annual":
            _supported_months = 12.0
        _edge_period = edge_audit.get("period") if isinstance(edge_audit.get("period"), dict) else {}
        edge_applicability = _period_applicability(
            supported_duration_months=_supported_months if _is_disclosed_edge else None,
            supported_period_type=str(_edge_applicability_src.get("supported_period_type") or _disclosed_row.get("supported_period_type") or edge_source_basis or edge_basis),
            supported_period_year=_disclosed_row.get("period_year") or _edge_period.get("year"),
            lag_months=float(shock.get("lag_months") or 0.0),
            duration_months=shock.get("duration_months"),
            horizon_years=horizon,
        )
        _filing_year = _disclosed_row.get("period_year") or edge_audit.get("filing_year")
        _edge_tax_basis = edge.get("tax_basis") or edge_audit.get("tax_basis") or _disclosed_row.get("tax_basis")
        _edge_scope = edge.get("scope") or edge_audit.get("scope") or _disclosed_row.get("scope")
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
                            "sensitivity_per_usd_per_gallon_m": annual_sensitivity,
                            "period_basis": edge_basis,
                            "source_period_basis": edge_source_basis,
                            "annualization_factor": annualization_factor,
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
            # Annualise the native per-period sensitivity by its explicit
            # period basis (quarterly edges: sustained annual effect = x4).
            annual_effect = fuel_delta * annual_sensitivity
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
                    "sensitivity_per_quarter_usd_per_gallon_m": per_period_sensitivity * annualization_factor / 4.0,
                    "sensitivity_per_period_usd_per_gallon_m": per_period_sensitivity,
                    "period_basis": edge_basis,
                    "source_period_basis": edge_source_basis,
                    "period_basis_source": edge_basis_source,
                    "annualization_factor": annualization_factor,
                    "annual_sensitivity_usd_per_gallon_m": annual_sensitivity,
                    "annual_sensitivity_per_unit_m": annual_sensitivity,
                    "period_applicability": edge_applicability["period_applicability"],
                    "extrapolation_beyond_supported_period": edge_applicability["extrapolation_beyond_supported_period"],
                    "filing_year": _filing_year,
                    "tax_basis": _edge_tax_basis,
                    "scope": _edge_scope,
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
            # Explicit period basis only: annual x1, quarterly x4,
            # semi-annual x2, monthly x12.  No magnitude heuristic.
            annual_effect = delta * annual_sensitivity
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
                    "factor_unit": factor_unit,
                    "sensitivity_per_unit_m": per_period_sensitivity,
                    "sensitivity_per_period_m": per_period_sensitivity,
                    "period_basis": edge_basis,
                    "source_period_basis": edge_source_basis,
                    "period_basis_source": edge_basis_source,
                    "annualization_factor": annualization_factor,
                    "annual_sensitivity_per_unit_m": annual_sensitivity,
                    "period_applicability": edge_applicability["period_applicability"],
                    "extrapolation_beyond_supported_period": edge_applicability["extrapolation_beyond_supported_period"],
                    "supported_period": {
                        "period_type": edge_applicability["supported_period_type"],
                        "period_year": edge_applicability["supported_period_year"],
                        "supported_duration_months": edge_applicability["supported_duration_months"],
                    },
                    "period_applicability_detail": edge_applicability,
                    "filing_year": _filing_year,
                    "tax_basis": _edge_tax_basis,
                    "scope": _edge_scope,
                    "annual_effect_m": annual_effect,
                    "path_m": path,
                    "evidence_ids": edge.get("supporting_evidence_ids") or [],
                    "estimation_method": edge.get("estimation_method"),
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
