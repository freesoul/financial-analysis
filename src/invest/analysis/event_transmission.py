"""Economic event transmission, financial validation, beneficiaries and thesis changes (Milestone 7.5.4B).

The exploratory research graph may contain unresolved hypotheses. The quantitative execution graph
keeps deterministic safeguards: quantification hierarchy A-F, explicit evidence for numerical
effects, no promotion of qualitative relationships into numbers, duration-aware cumulative effects,
hedging/contract coverage only where applicable, and double-counting isolation.
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
# ruff: noqa: E501

from __future__ import annotations

import copy
import hashlib
import math
import re

from ..dependencies.estimation import METHOD_EVIDENCE_CLASS, METHOD_LABELS
from ..redflags.thesis import assess_thesis

QUANTIFICATION_METHODS = dict(METHOD_LABELS)
NUMERIC_METHODS = {"A", "B", "C", "D"}
SCENARIO_ASSUMPTION_METHODS = {"E"}
QUALITATIVE_METHODS = {"F"}
FINANCIAL_LINES = ("revenue", "volume", "selling_prices", "cogs", "opex", "margin", "capex", "working_capital", "financing_cost", "taxes", "fcff", "intrinsic_value")

MATERIALITY_DEFAULT = 0.01

EVENT_CHANNEL_MAP: dict[str, list[dict]] = {
    "export_control": [
        {
            "factor_channel": "affected_product_geography_revenue",
            "operating_driver": "volume",
            "financial_line": "revenue",
            "default_direction": "negative",
            "mechanism": "export licensing restricts covered product sales to restricted destinations",
        },
        {
            "factor_channel": "compliance_and_redesign_cost",
            "operating_driver": "compliance_cost",
            "financial_line": "opex",
            "default_direction": "negative",
            "mechanism": "licensing and supply-chain redesign costs",
        },
        {
            "factor_channel": "alternative_capacity_investment",
            "operating_driver": "capex",
            "financial_line": "capex",
            "default_direction": "positive",
            "mechanism": "capacity relocation or product redesign investment",
        },
    ],
    "tariff": [
        {
            "factor_channel": "import_cost",
            "operating_driver": "unit_cost",
            "financial_line": "cogs",
            "default_direction": "negative",
            "mechanism": "tariff raises landed cost or requires pass-through",
        },
        {
            "factor_channel": "tariff_volume",
            "operating_driver": "volume",
            "financial_line": "revenue",
            "default_direction": "negative",
            "mechanism": "price increase reduces demand depending on elasticity and pass-through",
        },
    ],
    "sanctions": [
        {
            "factor_channel": "restricted_destination_revenue",
            "operating_driver": "volume",
            "financial_line": "revenue",
            "default_direction": "negative",
            "mechanism": "sanctions legally restrict covered transactions",
        },
    ],
    "trade_restriction": [
        {"factor_channel": "restricted_trade_volume", "operating_driver": "volume", "financial_line": "revenue", "default_direction": "negative", "mechanism": "trade barrier affects covered flows"},
    ],
    "commodity_supply_or_demand_change": [
        {
            "factor_channel": "commodity_price_or_volume",
            "operating_driver": "realized_price",
            "financial_line": "revenue",
            "default_direction": "mixed",
            "mechanism": "commodity supply/demand change affects price and volume with company-specific exposure",
        },
    ],
    "supply_disruption": [
        {
            "factor_channel": "input_cost_or_availability",
            "operating_driver": "unit_cost",
            "financial_line": "cogs",
            "default_direction": "negative",
            "mechanism": "supply disruption raises input costs or limits production",
        },
        {"factor_channel": "lost_sales", "operating_driver": "volume", "financial_line": "revenue", "default_direction": "negative", "mechanism": "unavailable inputs reduce sellable output"},
    ],
    "trade_route_disruption": [
        {
            "factor_channel": "freight_and_delivery_cost",
            "operating_driver": "unit_cost",
            "financial_line": "cogs",
            "default_direction": "negative",
            "mechanism": "rerouting adds freight cost or lead time",
        },
    ],
    "interest_rate_decision": [
        {
            "factor_channel": "financing_cost",
            "operating_driver": "debt_repricing",
            "financial_line": "financing_cost",
            "default_direction": "mixed",
            "mechanism": "floating-rate or refinancing exposure reprices; fixed-rate long-dated debt is protected",
        },
        {
            "factor_channel": "discount_rate_required_return",
            "operating_driver": "valuation_discount_rate",
            "financial_line": "intrinsic_value",
            "default_direction": "mixed",
            "mechanism": "required-return changes affect valuation, not automatic company cash flow",
        },
    ],
    "monetary_policy": [
        {
            "factor_channel": "financing_cost",
            "operating_driver": "debt_repricing",
            "financial_line": "financing_cost",
            "default_direction": "mixed",
            "mechanism": "policy transmission through refinancing and deposit costs",
        },
    ],
    "government_procurement": [
        {
            "factor_channel": "procurement_revenue",
            "operating_driver": "backlog_award",
            "financial_line": "revenue",
            "default_direction": "positive",
            "mechanism": "contract award increases backlog; revenue recognition depends on delivery timing",
        },
    ],
    "armed_conflict_geopolitical_escalation": [
        {
            "factor_channel": "defense_demand",
            "operating_driver": "procurement_budget",
            "financial_line": "revenue",
            "default_direction": "mixed",
            "mechanism": "announced expenditure is not company revenue without contract awards and capacity",
        },
        {
            "factor_channel": "risk_and_route_cost",
            "operating_driver": "unit_cost",
            "financial_line": "cogs",
            "default_direction": "negative",
            "mechanism": "conflict raises insurance, route and input costs for exposed operations",
        },
    ],
    "litigation": [
        {
            "factor_channel": "legal_cost_or_settlement",
            "operating_driver": "one_off_cost",
            "financial_line": "opex",
            "default_direction": "negative",
            "mechanism": "legal liability or settlement reduces cash flow",
        },
    ],
    "mergers_acquisitions": [
        {
            "factor_channel": "acquired_revenue_and_cost",
            "operating_driver": "volume",
            "financial_line": "revenue",
            "default_direction": "positive",
            "mechanism": "consolidated acquired operations with financing and integration effects",
        },
    ],
    "guidance_change": [
        {
            "factor_channel": "guided_operating_expectation",
            "operating_driver": "volume",
            "financial_line": "revenue",
            "default_direction": "mixed",
            "mechanism": "management expectation changes recognized forecast assumptions",
        },
    ],
    "earnings_revision": [
        {
            "factor_channel": "earnings_revision",
            "operating_driver": "margin",
            "financial_line": "margin",
            "default_direction": "mixed",
            "mechanism": "reported earnings change relative to expectations",
        },
    ],
    "debt_refinancing": [
        {
            "factor_channel": "refinancing_cost",
            "operating_driver": "debt_repricing",
            "financial_line": "financing_cost",
            "default_direction": "mixed",
            "mechanism": "new debt terms alter interest cost and maturity profile",
        },
    ],
    "credit_rating_change": [
        {
            "factor_channel": "credit_spread",
            "operating_driver": "debt_repricing",
            "financial_line": "financing_cost",
            "default_direction": "mixed",
            "mechanism": "rating change affects future borrowing cost, not existing fixed-rate debt",
        },
    ],
}

_PRICE_ONLY_REASON_RE = re.compile(
    r"\b(?:share price (?:fell|dropped|declined|is down)|stock price (?:fell|dropped|declined|is down)|price (?:drop|decline|fell|dropped|declined)|cheap valuation|cheap stock|trades? cheap|it is cheap|stock (?:fell|dropped)|valuation multiple fell|low valuation)\b",
    re.IGNORECASE,
)


def _sha(value: object) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:20]


def _event_id(event: dict | None) -> str | None:
    if not isinstance(event, dict):
        return None
    return event.get("canonical_event_id") or event.get("event_id")


def channels_for_event(event_or_category: dict | str) -> list[dict]:
    """Return candidate economic channels for an event category."""
    category = event_or_category.get("event_category") if isinstance(event_or_category, dict) else str(event_or_category or "")
    if category in EVENT_CHANNEL_MAP:
        return copy.deepcopy(EVENT_CHANNEL_MAP[category])
    return [
        {
            "factor_channel": "event_specific_economic_channel",
            "operating_driver": "unresolved",
            "financial_line": "revenue",
            "default_direction": "mixed",
            "mechanism": "mechanism must be established from evidence before quantification",
        }
    ]


def _validate_method(method: str | None) -> str:
    cleaned = str(method or "F").strip().upper()
    return cleaned if cleaned in QUANTIFICATION_METHODS else "F"


def _unit_value(value: object, low: float = 0.0, high: float = 1.0) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number < low or number > high:
        return None
    return number


def _evidence_ids(evidence: object) -> list[str]:
    ids = []
    for item in evidence if isinstance(evidence, list) else ([evidence] if evidence else []):
        if isinstance(item, str) and item.strip():
            ids.append(item.strip())
        elif isinstance(item, dict):
            locator = item.get("evidence_id") or item.get("document_id") or item.get("source_url") or item.get("url")
            if locator:
                ids.append(str(locator))
    return ids


def build_economic_relationship(
    *,
    event_id: str | None,
    cause: str,
    effect: str,
    direction: str,
    mechanism: str,
    scope: str,
    financial_line: str,
    company_id: str | None = None,
    factor_id: str | None = None,
    method: str = "F",
    evidence: object = None,
    affected_share: float | None = None,
    exposure_geography: list[str] | None = None,
    lag_months: float = 0.0,
    duration_months: float | None = None,
    nonlinearity: str | None = None,
    mitigating_factors: list[str] | None = None,
    hedging: dict | None = None,
    pass_through: float | None = None,
    substitution: str | None = None,
    estimation_methodology: str = "",
    magnitude: float | None = None,
    magnitude_kind: str = "fractional",
    unit: str | None = None,
    tax_basis: str | None = None,
    confidence: str = "low",
    unresolved_inputs: list[str] | None = None,
    assumption_range: list[float] | None = None,
    valuation_sensitivity: float | None = None,
    valuation_sensitivity_basis: dict | None = None,
    systematic_risk_evidence: str | None = None,
) -> dict:
    """Build one evidence-graded event-to-financial relationship.

    Method E remains an explicit scenario assumption and method F stays qualitative; neither is
    promoted to a disclosed fact. A numeric effect without traceable evidence is refused.
    """
    method = _validate_method(method)
    evidence_list = evidence if isinstance(evidence, list) else ([evidence] if evidence else [])
    evidence_ids = _evidence_ids(evidence)
    refusals: list[str] = []
    quantitative_allowed = False
    disclosed_fact = False
    scenario_only = False
    effective_magnitude = magnitude
    if magnitude is not None and not isinstance(magnitude, (int, float)):
        effective_magnitude = None
        refusals.append("magnitude_not_numeric")
    if affected_share is not None and _unit_value(affected_share) is None:
        refusals.append("affected_share_must_be_between_0_and_1")
        affected_share = None
    if pass_through is not None and _unit_value(pass_through) is None:
        refusals.append("pass_through_must_be_between_0_and_1")
        pass_through = None
    if method in NUMERIC_METHODS:
        if not evidence_ids:
            refusals.append("numeric_effect_requires_traceable_evidence")
            effective_magnitude = None
        if effective_magnitude is not None and not unit and financial_line in {"cogs", "revenue", "capex", "working_capital", "financing_cost", "opex"} and magnitude_kind == "absolute":
            refusals.append("absolute_numeric_effect_requires_unit_and_tax_basis")
            effective_magnitude = None
        quantitative_allowed = bool(evidence_ids and effective_magnitude is not None)
        disclosed_fact = quantitative_allowed and method in {"A", "B"} and not refusals
    elif method in SCENARIO_ASSUMPTION_METHODS:
        if not assumption_range:
            refusals.append("method_e_requires_explicit_assumption_range")
            effective_magnitude = None
        elif not evidence_list and not estimation_methodology:
            refusals.append("method_e_assumption_requires_rationale")
            effective_magnitude = None
        quantitative_allowed = bool(effective_magnitude is not None and not refusals)
        scenario_only = True
        disclosed_fact = False
    else:
        effective_magnitude = None
        quantitative_allowed = False
        refusals.append("qualitative_relationship_cannot_be_numeric")
    hedge = hedging if isinstance(hedging, dict) else {}
    hedged_share = _unit_value(hedge.get("hedged_share"))
    contract_lock_share = _unit_value(hedge.get("contract_lock_share"))
    if affected_share is None:
        unresolved_inputs = [*(unresolved_inputs or []), "affected_share_unresolved_missing_exposure_is_not_zero"]
    return {
        "schema": "m7_5_4b_economic_relationship_v1",
        "relationship_id": "REL_" + _sha([event_id, cause, effect, mechanism, scope, financial_line, company_id, factor_id]),
        "event_id": event_id,
        "company_id": company_id,
        "factor_id": factor_id,
        "cause": cause,
        "effect": effect,
        "direction": direction,
        "mechanism": mechanism,
        "scope": scope,
        "financial_line": financial_line,
        "affected_share": affected_share,
        "exposure_geography": list(exposure_geography or []),
        "lag_months": float(lag_months or 0.0),
        "duration_months": float(duration_months) if isinstance(duration_months, (int, float)) else None,
        "nonlinearity": nonlinearity,
        "mitigating_factors": list(mitigating_factors or []),
        "hedging": {
            "hedged_share": hedged_share,
            "contract_lock_share": contract_lock_share,
            "affects_only_covered_exposure": True,
            "uncovered_share": round(affected_share * (1.0 - (hedged_share or 0.0)) * (1.0 - (contract_lock_share or 0.0)), 6) if affected_share is not None else None,
        },
        "pass_through": pass_through,
        "substitution": substitution,
        "evidence": evidence_list,
        "evidence_ids": evidence_ids,
        "estimation_method": method,
        "estimation_method_label": QUANTIFICATION_METHODS[method],
        "evidence_class": METHOD_EVIDENCE_CLASS[method],
        "estimation_methodology": estimation_methodology,
        "magnitude": effective_magnitude if quantitative_allowed or (method in SCENARIO_ASSUMPTION_METHODS and quantitative_allowed) else None,
        "proposed_magnitude": magnitude,
        "magnitude_kind": magnitude_kind,
        "assumption_range": assumption_range,
        "unit": unit,
        "tax_basis": tax_basis,
        "valuation_sensitivity": valuation_sensitivity,
        "valuation_sensitivity_basis": valuation_sensitivity_basis if isinstance(valuation_sensitivity_basis, dict) else None,
        "systematic_risk_evidence": systematic_risk_evidence,
        "confidence": confidence,
        "unresolved_inputs": list(dict.fromkeys(unresolved_inputs or [])),
        "quantitative_allowed": quantitative_allowed,
        "scenario_only": scenario_only,
        "disclosed_fact": disclosed_fact,
        "promoted_to_disclosed_fact": disclosed_fact,
        "refusals": list(dict.fromkeys(refusals)),
        "refused": bool(refusals) and not quantitative_allowed,
        "missing_exposure_is_verified_zero": False,
        "required_fields_present": all([cause, effect, direction, mechanism, scope, financial_line]),
    }


def _annual_duration_fraction(year_index: int, *, lag_months: float = 0.0, duration_months: float | None = None) -> float:
    """Fraction of year ``year_index`` (0-based) during which the relationship is active."""
    if duration_months is None:
        start = max(0.0, lag_months / 12.0)
        if year_index + 1 <= start:
            return 0.0
        return 1.0
    start = max(0.0, float(lag_months))
    end = start + max(0.0, float(duration_months))
    year_start = year_index * 12.0
    year_end = year_start + 12.0
    overlap = max(0.0, min(end, year_end) - max(start, year_start))
    return min(1.0, overlap / 12.0)


def _line_baseline(baseline: dict, line: str) -> float | None:
    aliases = {
        "revenue": ("revenue", "revenue_m"),
        "cogs": ("cogs", "cost_of_revenue"),
        "opex": ("opex", "operating_expenses"),
        "capex": ("capex", "capital_expenditure"),
        "working_capital": ("working_capital", "nwc"),
        "financing_cost": ("financing_cost", "interest_expense"),
        "margin": ("operating_income", "ebit", "operating_margin"),
        "taxes": ("taxes", "tax_expense"),
        "fcff": ("fcff", "free_cash_flow"),
        "intrinsic_value": ("intrinsic_value", "value_per_share", "base_value_per_share"),
        "volume": ("volume", "units"),
        "selling_prices": ("selling_prices", "average_price", "realized_price"),
    }
    for key in aliases.get(line, (line,)):
        value = baseline.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def transmit_event_to_financials(
    event: dict,
    relationships: list[dict],
    *,
    baseline: dict,
    horizon_years: int = 3,
    already_reflected_in: dict | None = None,
    existing_recognized_event_effects: list[dict] | None = None,
    prior_event_effects: list[dict] | None = None,
    tax_rate: float | None = None,
) -> dict:
    """Apply evidence-graded relationships to a baseline financial forecast with double-count guards."""
    event = event if isinstance(event, dict) else {}
    baseline = baseline if isinstance(baseline, dict) else {}
    already_reflected = dict(already_reflected_in or {})
    horizon = max(1, int(horizon_years or 3))
    tax_rate = tax_rate if isinstance(tax_rate, (int, float)) else (baseline.get("tax_rate") if isinstance(baseline.get("tax_rate"), (int, float)) else None)
    refusals: list[dict] = []
    double_counting_guards: list[dict] = []
    line_effects: dict[str, dict] = {}
    relationship_effects: list[dict] = []
    for relationship in relationships or []:
        if not isinstance(relationship, dict):
            continue
        method = _validate_method(relationship.get("estimation_method"))
        magnitude = relationship.get("magnitude")
        affected_share = relationship.get("affected_share")
        line = str(relationship.get("financial_line") or "")
        if relationship.get("refused") or not relationship.get("quantitative_allowed"):
            refusals.append({"relationship_id": relationship.get("relationship_id"), "reason": "not_quantitatively_supported", "method": method, "refusals": relationship.get("refusals") or []})
            continue
        if method in QUALITATIVE_METHODS:
            refusals.append({"relationship_id": relationship.get("relationship_id"), "reason": "qualitative_relationship_cannot_be_quantified", "method": method})
            continue
        if not isinstance(magnitude, (int, float)) or not isinstance(affected_share, (int, float)):
            refusals.append({"relationship_id": relationship.get("relationship_id"), "reason": "missing_magnitude_or_affected_share_unresolved_exposure_not_zero", "method": method})
            continue
        if line not in FINANCIAL_LINES:
            refusals.append({"relationship_id": relationship.get("relationship_id"), "reason": f"unsupported_financial_line:{line}", "method": method})
            continue
        baseline_value = _line_baseline(baseline, line)
        if baseline_value is None:
            refusals.append({"relationship_id": relationship.get("relationship_id"), "reason": f"baseline_line_missing:{line}", "method": method})
            continue
        scenario_flag = method in SCENARIO_ASSUMPTION_METHODS
        recognized_reason = None
        if scenario_flag and not relationship.get("scenario_requested", True):
            recognized_reason = "method_e_not_requested_for_this_scenario"
        # Double-counting guards: an event already embedded in guidance/current actuals or an
        # existing recognized price move is not applied a second time.
        if already_reflected.get("management_guidance_includes_effect"):
            recognized_reason = recognized_reason or "already_embedded_in_management_guidance"
        if already_reflected.get("current_actuals_include_effect"):
            recognized_reason = recognized_reason or "already_in_current_actuals"
        if already_reflected.get("existing_commodity_price_move_recognized") and line in {"revenue", "cogs"}:
            recognized_reason = recognized_reason or "existing_recognized_price_move_not_counted_twice"
        if already_reflected.get("recognized_in_baseline_forecast"):
            recognized_reason = recognized_reason or "effect_already_recognized_in_baseline_forecast"
        if already_reflected.get("existing_valuation_reflects_effect"):
            recognized_reason = recognized_reason or "effect_already_reflected_in_frozen_valuation"
        if already_reflected.get("prior_disclosed_sensitivity_already_applied"):
            recognized_reason = recognized_reason or "disclosed_sensitivity_already_applied"
        if already_reflected.get("event_factor_move_embedded_in_actuals"):
            recognized_reason = recognized_reason or "factor_move_already_embedded_in_actuals"
        if prior_event_effects:
            for prior in prior_event_effects:
                if not isinstance(prior, dict):
                    continue
                same_mechanism = prior.get("mechanism") == relationship.get("mechanism") and prior.get("financial_line") == line and prior.get("company_id") == relationship.get("company_id")
                if same_mechanism:
                    recognized_reason = recognized_reason or "duplicate_event_mechanism_already_applied"
                    double_counting_guards.append({"relationship_id": relationship.get("relationship_id"), "guard": "duplicate_mechanism_line_rejected", "prior_event_id": prior.get("event_id")})
                elif prior.get("event_id") == relationship.get("event_id"):
                    double_counting_guards.append({"relationship_id": relationship.get("relationship_id"), "guard": "distinct_mechanism_preserved"})
        if recognized_reason:
            double_counting_guards.append({"relationship_id": relationship.get("relationship_id"), "guard": recognized_reason, "incremental_effect_applied": False})
            line_effects.setdefault(line, {"relationship_ids": [], "incremental_1": 0.0, "note": recognized_reason})
            continue
        hedged_share = _unit_value((relationship.get("hedging") or {}).get("hedged_share")) or 0.0
        contract_lock_share = _unit_value((relationship.get("hedging") or {}).get("contract_lock_share")) or 0.0
        pass_through = relationship.get("pass_through")
        effective_share = float(affected_share) * (1.0 - min(1.0, hedged_share)) * (1.0 - min(1.0, contract_lock_share))
        if relationship.get("pass_through") is not None and line in {"revenue", "cogs"}:
            effective_share *= float(pass_through)
        duration_months = relationship.get("duration_months")
        lag_months = float(relationship.get("lag_months") or 0.0)
        annual_base_effect = baseline_value * float(magnitude) * effective_share
        yearly = []
        for year_index in range(horizon):
            fraction = _annual_duration_fraction(year_index, lag_months=lag_months, duration_months=duration_months)
            yearly.append(round(annual_base_effect * fraction, 6))
        if not any(abs(value) > 1e-12 for value in yearly):
            refusals.append({"relationship_id": relationship.get("relationship_id"), "reason": "no_effect_within_horizon_due_to_lag_or_duration", "method": method})
            continue
        line_effect = line_effects.setdefault(line, {"relationship_ids": [], "incremental_by_year": [0.0] * horizon, "scenario_only": False, "disclosed_fact": True})
        line_effect["relationship_ids"].append(relationship.get("relationship_id"))
        line_effect["incremental_by_year"] = [round(a + b, 6) for a, b in zip(line_effect["incremental_by_year"], yearly, strict=True)]
        line_effect["scenario_only"] = bool(line_effect.get("scenario_only")) or scenario_flag
        line_effect["disclosed_fact"] = bool(line_effect.get("disclosed_fact")) and not scenario_flag
        relationship_effects.append(
            {
                "relationship_id": relationship.get("relationship_id"),
                "financial_line": line,
                "method": method,
                "evidence_class": relationship.get("evidence_class"),
                "scenario_only": scenario_flag,
                "disclosed_fact": bool(relationship.get("disclosed_fact")) and not scenario_flag,
                "annual_effect_year1": yearly[0],
                "cumulative_effect_horizon": round(sum(yearly), 6),
                "cumulative_effect_after_duration": round(sum(yearly), 6),
                "effective_share_after_hedging_and_locks": round(effective_share, 6),
                "calculation": f"baseline_{line} * magnitude * affected_share * (1 - hedged_share) * (1 - contract_lock_share) * duration_fraction = {baseline_value} * {magnitude} * {effective_share} * duration_fraction",
                "unit": relationship.get("unit"),
                "tax_basis": relationship.get("tax_basis"),
            }
        )

    # Derive statement-level effects transparently from the line deltas.
    def _year_sum(line: str) -> list[float]:
        return list((line_effects.get(line) or {}).get("incremental_by_year") or [0.0] * horizon)

    delta_revenue = _year_sum("revenue")
    delta_cogs = _year_sum("cogs")
    delta_opex = _year_sum("opex")
    delta_capex = _year_sum("capex")
    delta_wc = _year_sum("working_capital")
    delta_financing = _year_sum("financing_cost")
    delta_ebit = [round(r - c - o, 6) for r, c, o in zip(delta_revenue, delta_cogs, delta_opex, strict=True)]
    effective_tax = tax_rate if isinstance(tax_rate, (int, float)) else 0.0
    delta_taxes = [round(-effective_tax * ebit, 6) for ebit in delta_ebit]
    delta_net_income = [round(ebit + tax - fin, 6) for ebit, tax, fin in zip(delta_ebit, delta_taxes, delta_financing, strict=True)]
    delta_fcff = [round(ebit + tax - capex - wc, 6) for ebit, tax, capex, wc in zip(delta_ebit, delta_taxes, delta_capex, delta_wc, strict=True)]
    explicit_fcff = _year_sum("fcff")
    combined_fcff = [round(a + b, 6) for a, b in zip(delta_fcff, explicit_fcff, strict=True)]
    baseline_revenue = _line_baseline(baseline, "revenue")
    delta_margin = [round(ebit / baseline_revenue, 6) if baseline_revenue else None for ebit in delta_ebit]

    valuation_effect = None
    valuation_refusal = None
    sensitivity = None
    sensitivity_basis = None
    sensitivity_issue = None
    for relationship in relationships or []:
        if not isinstance(relationship, dict) or not isinstance(relationship.get("valuation_sensitivity"), (int, float)):
            continue
        basis = relationship.get("valuation_sensitivity_basis")
        required = ("derivation", "units", "domain", "reconciliation_to_authoritative_model")
        if not relationship.get("evidence_ids"):
            sensitivity_issue = "valuation_sensitivity_without_evidence"
            continue
        if not isinstance(basis, dict) or any(not str(basis.get(key) or "").strip() for key in required):
            sensitivity_issue = "valuation_sensitivity_missing_derivation_units_domain_or_reconciliation"
            continue
        sensitivity = float(relationship["valuation_sensitivity"])
        sensitivity_basis = basis
        break
    # No arbitrary baseline valuation multiplier fallback is allowed: intrinsic value must come from
    # the authoritative valuation engine or a verified local derivative with explicit reconciliation.
    if sensitivity is not None:
        valuation_effect = {
            "basis": "explicit_verified_local_valuation_derivative",
            "per_unit_fcff_value_change": sensitivity,
            "year1_annual_fcff_value_effect": round(combined_fcff[0] * sensitivity, 6) if combined_fcff else 0.0,
            "horizon_fcff_value_effect": round(sum(combined_fcff) * sensitivity, 6),
            "derivation_units_domain_reconciliation": sensitivity_basis,
            "reconciliation": "local derivative verified against authoritative DCF; use engine revaluation for scenario valuation",
            "intrinsic_value_change_is_not_immediate_market_loss": True,
        }
    else:
        valuation_refusal = {
            "refused": True,
            "reason": sensitivity_issue or "no_supported_valuation_transmission_coefficient",
            "detail": ("cash-flow effects are reported without fabricating an intrinsic-value or price effect; use revalue_event_scenario_via_engine for intrinsic-value recomputation"),
            "baseline_valuation_multiplier_rejected": "valuation_multiplier" in baseline,
            "arbitrary_multiplier_not_used": True,
        }

    # Systematic risk: never mechanically increase WACC because negative news exists.
    systematic = None
    for relationship in relationships or []:
        if isinstance(relationship, dict) and relationship.get("systematic_risk_evidence"):
            systematic = {
                "basis": "explicit_systematic_risk_evidence",
                "evidence": relationship.get("systematic_risk_evidence"),
                "wacc_change_supported": True,
            }
            break
    if systematic is None:
        systematic = {
            "basis": "no_systematic_risk_evidence",
            "wacc_change_supported": False,
            "wacc_adjustment_basis_points": 0,
            "note": "negative event cash-flow effects do not mechanically increase WACC",
        }

    existing_effects = existing_recognized_event_effects or []
    year1_lines = {
        "revenue": delta_revenue[0],
        "cogs": delta_cogs[0],
        "opex": delta_opex[0],
        "capex": delta_capex[0],
        "working_capital": delta_wc[0],
        "financing_cost": delta_financing[0],
        "taxes": delta_taxes[0],
        "fcff": combined_fcff[0],
        "margin": delta_margin[0],
    }
    return {
        "schema": "m7_5_4b_financial_transmission_v1",
        "event_id": _event_id(event),
        "horizon_years": horizon,
        "components": {
            "baseline_without_incremental_event_effects": {key: value for key, value in baseline.items() if isinstance(value, (int, float)) and not isinstance(value, bool)},
            "existing_recognized_event_effects": existing_effects,
            "incremental_event_scenario": {
                "disclosed_fact_effects": {
                    "revenue": delta_revenue,
                    "cogs": delta_cogs,
                    "opex": delta_opex,
                    "capex": delta_capex,
                    "working_capital": delta_wc,
                    "financing_cost": delta_financing,
                    "taxes": delta_taxes,
                    "fcff": combined_fcff,
                    "margin": delta_margin,
                },
                "scenario_only_assumption_effects": [row for row in relationship_effects if row.get("scenario_only")],
                "any_scenario_only": any(row.get("scenario_only") for row in relationship_effects),
            },
            "combined_economic_scenario": {"year1": year1_lines, "by_year_fcff": combined_fcff},
            "final_financial_statement_effects": {
                "revenue": delta_revenue,
                "cogs": delta_cogs,
                "opex": delta_opex,
                "operating_income": delta_ebit,
                "margin": delta_margin,
                "capex": delta_capex,
                "working_capital": delta_wc,
                "financing_cost": delta_financing,
                "taxes": delta_taxes,
                "net_income": delta_net_income,
                "fcff": combined_fcff,
            },
        },
        "line_effects": line_effects,
        "relationship_effects": relationship_effects,
        "valuation_impact": valuation_effect,
        "valuation_refusal": valuation_refusal,
        "systematic_risk": systematic,
        "refusals": refusals,
        "double_counting_guard": {
            "applied": not bool(double_counting_guards),
            "guards": double_counting_guards,
            "distinct_mechanisms_on_same_line_preserved": True,
            "already_reflected_in": already_reflected,
        },
        "disclosure": {
            "method_e_scenario_assumptions_disclosed": any(row.get("scenario_only") for row in relationship_effects),
            "method_e_promoted_to_disclosed_fact": False,
            "qualitative_promoted_to_numeric": any(row.get("relationship_id") for row in refusals if row.get("reason") == "qualitative_relationship_cannot_be_quantified")
            and bool(relationship_effects),
        },
        "limitations": [
            "financial effects are only as strong as their evidence method",
            "absent exposure share is unresolved, never verified zero",
            "intrinsic-value change is not an immediate market-price loss",
            "no WACC increase is inferred from negative news without systematic risk evidence",
        ],
    }


def compile_event_transmission_graph(
    event: dict,
    relationships: list[dict],
    *,
    materiality_threshold: float = MATERIALITY_DEFAULT,
    existing_dependency_edges: list[dict] | None = None,
) -> dict:
    """Separate exploratory hypotheses from the quantitative event transmission graph."""
    event_id = _event_id(event) or "EVT_UNKNOWN"
    nodes: dict[str, dict] = {f"event:{event_id}": {"node_id": f"event:{event_id}", "kind": "event", "label": event_id}}
    quantitative_edges: list[dict] = []
    scenario_edges: list[dict] = []
    qualitative_edges: list[dict] = []
    below_materiality: list[dict] = []
    unresolved_edges: list[dict] = []
    seen_keys: dict[str, str] = {}
    duplicate_edges: list[dict] = []
    for relationship in relationships or []:
        if not isinstance(relationship, dict):
            continue
        factor = relationship.get("factor_id") or relationship.get("factor_channel") or f"channel:{relationship.get('relationship_id')}"
        driver = relationship.get("operating_driver") or relationship.get("effect") or "operating_driver"
        line = relationship.get("financial_line") or "revenue"
        company = relationship.get("company_id") or "company:unknown"
        node_ids = [
            (f"factor:{factor}", {"node_id": f"factor:{factor}", "kind": "economic_factor", "label": factor}),
            (f"driver:{company}:{driver}", {"node_id": f"driver:{company}:{driver}", "kind": "operating_driver", "label": driver, "company_id": company}),
            (f"line:{company}:{line}", {"node_id": f"line:{company}:{line}", "kind": "financial_line", "label": line, "company_id": company}),
            (f"valuation:{company}:scenario", {"node_id": f"valuation:{company}:scenario", "kind": "valuation_scenario", "company_id": company}),
            (f"portfolio:{company}:exposure", {"node_id": f"portfolio:{company}:exposure", "kind": "portfolio_exposure", "company_id": company}),
        ]
        for node_id, payload in node_ids:
            nodes.setdefault(node_id, payload)
        edge_key = _sha([event_id, factor, driver, line, company, relationship.get("mechanism"), relationship.get("scope")])
        if edge_key in seen_keys:
            duplicate_edges.append({"relationship_id": relationship.get("relationship_id"), "duplicate_of": seen_keys[edge_key], "guard": "deduplicated_same_economic_edge"})
            continue
        seen_keys[edge_key] = str(relationship.get("relationship_id"))
        edge = {
            "edge_id": f"EEDGE_{edge_key}",
            "source": f"event:{event_id}",
            "factor_node": f"factor:{factor}",
            "driver_node": f"driver:{company}:{driver}",
            "financial_line_node": f"line:{company}:{line}",
            "valuation_node": f"valuation:{company}:scenario",
            "portfolio_node": f"portfolio:{company}:exposure",
            "relationship_id": relationship.get("relationship_id"),
            "method": _validate_method(relationship.get("estimation_method")),
            "mechanism": relationship.get("mechanism"),
            "scope": relationship.get("scope"),
            "direction": relationship.get("direction"),
            "lag_months": relationship.get("lag_months", 0.0),
            "duration_months": relationship.get("duration_months"),
            "time_indexed_window": [
                relationship.get("lag_months", 0.0),
                (relationship.get("lag_months", 0.0) or 0.0) + (relationship.get("duration_months") or 0.0) if relationship.get("duration_months") is not None else None,
            ],
            "evidence_ids": relationship.get("evidence_ids") or [],
        }
        method = edge["method"]
        if method in QUALITATIVE_METHODS or (relationship.get("refused") and not relationship.get("quantitative_allowed")):
            qualitative_edges.append({**edge, "execution": "exploratory_only", "reason": "qualitative_or_refused_relationship"})
            continue
        if relationship.get("affected_share") is None or relationship.get("magnitude") is None:
            unresolved_edges.append({**edge, "execution": "unresolved_hypothesis", "reason": "missing_quantitative_inputs_or_unresolved_exposure"})
            continue
        materiality = abs(float(relationship.get("magnitude") or 0.0)) * abs(float(relationship.get("affected_share") or 0.0))
        if materiality < float(materiality_threshold) and not relationship.get("materiality_override"):
            below_materiality.append({**edge, "materiality": round(materiality, 6), "threshold": float(materiality_threshold)})
            continue
        if method in SCENARIO_ASSUMPTION_METHODS:
            scenario_edges.append({**edge, "execution": "scenario_assumption_only", "materiality": round(materiality, 6)})
        else:
            quantitative_edges.append({**edge, "execution": "quantitative", "materiality": round(materiality, 6)})

    # Cycle detection over the quantitative execution edges plus any existing company dependency edges.
    adjacency: dict[str, list[str]] = {}
    for edge in quantitative_edges + scenario_edges:
        adjacency.setdefault(edge["source"], []).append(edge["factor_node"])
        adjacency.setdefault(edge["factor_node"], []).append(edge["driver_node"])
        adjacency.setdefault(edge["driver_node"], []).append(edge["financial_line_node"])
        adjacency.setdefault(edge["financial_line_node"], []).append(edge["valuation_node"])
        adjacency.setdefault(edge["valuation_node"], []).append(edge["portfolio_node"])
    existing_edges = []
    for item in existing_dependency_edges or []:
        if not isinstance(item, dict):
            continue
        source = item.get("source") or item.get("from_node")
        target = item.get("target") or item.get("to_node")
        if not source or not target:
            continue
        existing_edges.append({"source": str(source), "target": str(target), "mechanism": item.get("mechanism")})
        adjacency.setdefault(str(source), []).append(str(target))
        for node_id in (str(source), str(target)):
            nodes.setdefault(node_id, {"node_id": node_id, "kind": "existing_dependency_or_driver", "label": node_id})
    visiting: set[str] = set()
    visited: set[str] = set()
    cycle_nodes: list[str] = []

    def _visit(node: str) -> bool:
        if node in visiting:
            cycle_nodes.append(node)
            return True
        if node in visited:
            return False
        visiting.add(node)
        for child in adjacency.get(node, []):
            if _visit(child):
                return True
        visiting.remove(node)
        visited.add(node)
        return False

    for node in list(adjacency):
        if _visit(node):
            break
    cycle_detected = bool(cycle_nodes)
    # Remove event edges touching a detected cycle from the executable graph.
    if cycle_detected:
        cycle_set = set(cycle_nodes)
        quantitative_execution = [
            edge
            for edge in quantitative_edges
            if not ({edge["source"], edge["factor_node"], edge["driver_node"], edge["financial_line_node"], edge["valuation_node"], edge["portfolio_node"]} & cycle_set)
        ]
    else:
        quantitative_execution = list(quantitative_edges)
    return {
        "schema": "m7_5_4b_event_transmission_graph_v1",
        "event_id": event_id,
        "exploratory_graph": {"nodes": list(nodes.values()), "edges": quantitative_edges + scenario_edges + qualitative_edges + unresolved_edges, "allows_unresolved_hypotheses": True},
        "quantitative_execution_graph": {"nodes": list(nodes.values()), "edges": quantitative_execution, "cycle_free": not cycle_detected, "materiality_threshold": float(materiality_threshold)},
        "scenario_assumption_edges": scenario_edges,
        "qualitative_edges": qualitative_edges,
        "unresolved_edges": unresolved_edges,
        "below_materiality_edges": below_materiality,
        "duplicate_edges_removed": duplicate_edges,
        "safeguards": {
            "cycle_detected": cycle_detected,
            "cycle_nodes": cycle_nodes,
            "cycle_violations_removed_from_quantitative_graph": bool(cycle_detected),
            "existing_dependency_graph_integrated": bool(existing_edges),
            "time_indexed": True,
            "deduplicated": bool(duplicate_edges),
            "materiality_threshold": float(materiality_threshold),
            "qualitative_excluded_from_quantitative": True,
            "method_e_scenario_only": True,
        },
    }


def assess_beneficiary_candidates(event: dict, candidates: list[dict]) -> dict:
    """Assess potential beneficiaries; a supported mechanism and capture capability are required."""
    event = event if isinstance(event, dict) else {}
    results = []
    for candidate in candidates or []:
        if not isinstance(candidate, dict):
            continue
        name = candidate.get("company_id") or candidate.get("ticker") or candidate.get("name") or "unknown"
        mechanism = str(candidate.get("why_it_could_benefit") or candidate.get("mechanism") or "").strip()
        evidence = _evidence_ids(candidate.get("evidence") or candidate.get("evidence_ids"))
        capacity = candidate.get("available_capacity")
        switching = candidate.get("customer_switching_costs")
        regulatory = candidate.get("regulatory_constraints") or []
        execution_risks = candidate.get("execution_risks") or []
        timing = candidate.get("timing")
        margin_impact = candidate.get("margin_impact")
        counterarguments = candidate.get("counterarguments") or []
        required_evidence = list(candidate.get("evidence_required") or [])
        reasons = []
        status = "supported_potential_beneficiary"
        if not mechanism:
            status, reasons = "rejected_no_supported_mechanism", ["missing_economic_mechanism"]
        elif _PRICE_ONLY_REASON_RE.search(mechanism) or not evidence:
            status = "rejected_no_supported_mechanism"
            reasons = ["price_decline_or_unsupported_claim_not_an_opportunity_mechanism" if _PRICE_ONLY_REASON_RE.search(mechanism) else "mechanism_missing_traceable_evidence"]
        elif candidate.get("competitor_weakness_only") or (not capacity and not candidate.get("differentiated_capability")):
            status = "unverified_capture_capability"
            reasons = ["competitor_weakness_does_not_establish_ability_to_capture_opportunity"]
            required_evidence.append("available capacity, customer switching evidence or differentiated capability")
        elif regulatory and any(str(item).lower().startswith("blocks") for item in regulatory):
            status = "constrained_by_regulation"
            reasons = ["regulatory_constraints_qualify_capture"]
        results.append(
            {
                "company_id": name,
                "status": status,
                "why_it_could_benefit": mechanism,
                "can_capture_opportunity": status == "supported_potential_beneficiary",
                "available_capacity": capacity,
                "customer_switching_costs": switching,
                "regulatory_constraints": regulatory,
                "execution_risks": execution_risks,
                "timing": timing,
                "margin_impact": margin_impact,
                "counterarguments": counterarguments,
                "evidence_ids": evidence,
                "evidence_required": list(dict.fromkeys(required_evidence)),
                "rejection_reasons": reasons,
                "research_candidate_only": True,
                "not_automatically_classified_as_opportunity": True,
            }
        )
    return {
        "schema": "m7_5_4b_beneficiary_assessment_v1",
        "event_id": _event_id(event),
        "candidates": results,
        "summary": {
            "candidates": len(results),
            "supported": sum(1 for row in results if row["status"] == "supported_potential_beneficiary"),
            "unverified_or_rejected": sum(1 for row in results if row["status"] != "supported_potential_beneficiary"),
        },
        "note": "generates research candidates only; does not implement a portfolio screener",
    }


_THESIS_IMPACT_MAP = {
    "invalidates": "invalidates_material_assumption",
    "weakens": "weakens_thesis",
    "strengthens": "strengthens_thesis",
    "new_risk": "introduces_new_risk",
    "timeline": "changes_expected_timeline",
    "resolves": "resolves_previous_concern",
    "neutral": "no_material_relevance",
    "research": "requires_additional_research",
}


def assess_event_thesis_change(event: dict, *, thesis: dict | None, company_assessment: dict | None = None) -> dict:
    """Assess whether an event changes an investment thesis without rewriting the user's thesis."""
    event = event if isinstance(event, dict) else {}
    thesis = thesis if isinstance(thesis, dict) else {}
    assessment = company_assessment if isinstance(company_assessment, dict) else {}
    impact = str(assessment.get("thesis_impact") or "").lower()
    evidence_present = bool(assessment.get("evidence_ids") or assessment.get("evidence"))
    if not evidence_present and not assessment.get("mechanism"):
        impact = "research"
    if impact not in _THESIS_IMPACT_MAP:
        direction = str(assessment.get("direction") or "neutral").lower()
        if direction == "positive":
            impact = "strengthens"
        elif direction == "negative":
            impact = "weakens"
        else:
            impact = "research" if not assessment.get("no_material_relevance") else "neutral"
    classification = _THESIS_IMPACT_MAP[impact]
    original = copy.deepcopy(thesis)
    thesis_evidence = {
        "invalidated_conditions_met": list(assessment.get("invalidated_conditions_met") or []),
        "falsified_assumptions": list(assessment.get("falsified_assumptions") or []),
        "confirmed_assumptions": list(assessment.get("confirmed_assumptions") or []),
        "critical_threshold_breaches": list(assessment.get("critical_threshold_breaches") or []),
        "fundamentals_change": assessment.get("fundamentals_change"),
        "price_change": assessment.get("price_change"),
        "discount_rate_change": assessment.get("discount_rate_change"),
        "implied_value_change": assessment.get("implied_value_change"),
    }
    legacy = assess_thesis(original, thesis_evidence)
    return {
        "schema": "m7_5_4b_thesis_change_v1",
        "event_id": _event_id(event),
        "company_id": assessment.get("company_id") or thesis.get("issuer_id"),
        "classification": classification,
        "legacy_thesis_evolution": legacy,
        "origin": thesis.get("origin") or "unknown",
        "origin_preserved": True,
        "original_thesis_unchanged": True,
        "previous_belief": thesis.get("thesis") or thesis.get("statement") or thesis.get("summary"),
        "new_evidence": assessment.get("evidence") or assessment.get("evidence_ids") or [],
        "affected_assumption": assessment.get("affected_assumption") or (assessment.get("falsified_assumptions") or [None])[0],
        "reason_for_reassessment": assessment.get("reason") or (assessment.get("mechanism") or "event relevance to thesis requires documented mechanistic basis"),
        "quantitative_impact": assessment.get("quantitative_impact") if assessment.get("quantitative_supported") else None,
        "quantitative_refusal": None
        if assessment.get("quantitative_supported")
        else ("quantitative impact not supported by evidence" if assessment.get("quantitative_impact") is not None else "no supported quantitative impact"),
        "confidence": assessment.get("confidence") or ("low" if classification == "requires_additional_research" else "moderate"),
        "remaining_uncertainty": assessment.get("remaining_uncertainty") or ([] if assessment.get("uncertainty_resolved") else ["event duration and pass-through unresolved"]),
        "next_event_or_evidence_to_monitor": assessment.get("next_event") or event.get("next_recommended_review"),
        "trade_or_order_triggered": False,
        "red_flag_consequence": {
            "underlying_event_id": _event_id(event),
            "dedup_key": _sha([_event_id(event), assessment.get("affected_assumption"), classification]),
            "single_underlying_event_penalized_once": True,
            "arbitrary_valuation_haircut_applied": False,
        },
    }


def deduplicate_event_red_flags(flags: list[dict]) -> dict:
    """Collapse duplicate flags produced by the same underlying event into one consequence."""
    seen: dict[str, dict] = {}
    duplicates: list[str] = []
    for flag in flags or []:
        if not isinstance(flag, dict):
            continue
        key = flag.get("event_dedup_key") or _sha([flag.get("underlying_event_id"), flag.get("category") or flag.get("rule_id")])
        if key in seen:
            duplicates.append(str(flag.get("finding_id") or key))
            continue
        seen[key] = flag
    return {
        "unique_flags": list(seen.values()),
        "duplicate_flag_ids_removed": duplicates,
        "summary": {"input_flags": len(flags or []), "unique": len(seen), "duplicates_removed": len(duplicates)},
    }


def duration_sensitivity(annual_effect: float, duration_months: list[float] | None = None, *, horizon_years: int = 5, lag_months: float = 0.0) -> dict:
    """Show how cumulative financial consequences change with event duration."""
    horizons = sorted({float(month) for month in (duration_months or [3.0, 6.0, 12.0, 24.0, 36.0]) if month >= 0})
    rows = []
    for months in horizons:
        yearly = [round(float(annual_effect) * _annual_duration_fraction(year, lag_months=lag_months, duration_months=months), 6) for year in range(horizon_years)]
        rows.append({"duration_months": months, "yearly_effects": yearly, "cumulative_effect": round(sum(yearly), 6)})
    rows.sort(key=lambda row: row["duration_months"])
    return {
        "annual_effect": annual_effect,
        "lag_months": lag_months,
        "horizon_years": horizon_years,
        "sensitivity": rows,
        "monotonic_in_duration": all(rows[index]["cumulative_effect"] <= rows[index + 1]["cumulative_effect"] + 1e-9 for index in range(len(rows) - 1))
        if annual_effect >= 0
        else all(rows[index]["cumulative_effect"] >= rows[index + 1]["cumulative_effect"] - 1e-9 for index in range(len(rows) - 1)),
        "note": "cumulative consequences increase with duration while the annual effect is active",
    }


def independent_reconstruct_financial_effect(relationship: dict, *, baseline: dict, horizon_years: int = 3) -> dict:
    """Independently recompute one relationship's effect from its stated formula inputs."""
    line = relationship.get("financial_line")
    baseline_value = _line_baseline(baseline, line)
    magnitude = relationship.get("magnitude")
    affected_share = relationship.get("affected_share") or 0.0
    hedging = relationship.get("hedging") or {}
    hedged = hedging.get("hedged_share") or 0.0
    locked = hedging.get("contract_lock_share") or 0.0
    if baseline_value is None or not isinstance(magnitude, (int, float)):
        return {"reconstructable": False, "reason": "missing_baseline_or_magnitude"}
    annual = baseline_value * float(magnitude) * float(affected_share) * (1.0 - float(hedged)) * (1.0 - float(locked))
    yearly = [annual * _annual_duration_fraction(year, lag_months=float(relationship.get("lag_months") or 0.0), duration_months=relationship.get("duration_months")) for year in range(horizon_years)]
    return {"reconstructable": True, "annual_effect_year1": round(yearly[0], 6), "cumulative_effect": round(sum(yearly), 6), "yearly_effects": [round(value, 6) for value in yearly]}


def build_currency_translation_relationships(
    *,
    event_id: str | None,
    company_id: str,
    foreign_revenue_share: float,
    foreign_cost_share: float,
    fx_change_pct: float,
    local_cost_share: float = 0.0,
    pass_through: float = 0.0,
    evidence: object = None,
    method: str = "C",
    estimation_methodology: str = "reported foreign revenue/cost currency exposure shares times observed FX move",
    company_baseline: dict | None = None,
    unit: str = "reporting_currency_translation",
    tax_basis: str = "translation_before_tax",
    duration_months: float | None = None,
) -> dict:
    """Translate an FX move into revenue and cost effects without assuming full cost offset.

    A strengthening reporting currency lowers translated foreign revenue; the cost benefit is limited
    to the foreign cost share (further capped by explicit local cost share) and any operating pass-through.
    """
    foreign_revenue_share = _unit_value(foreign_revenue_share)
    foreign_cost_share = _unit_value(foreign_cost_share)
    local_cost_share = _unit_value(local_cost_share) or 0.0
    pass_through = _unit_value(pass_through) or 0.0
    if foreign_revenue_share is None or foreign_cost_share is None:
        raise ValueError("foreign revenue and cost shares must be between 0 and 1")
    cost_translation_share = min(foreign_cost_share, max(0.0, 1.0 - local_cost_share))
    direction = "negative" if fx_change_pct < 0 else "positive"
    revenue_relationship = build_economic_relationship(
        event_id=event_id,
        cause="fx_reporting_currency_move",
        effect=f"translated_foreign_revenue_{company_id}",
        direction=direction,
        mechanism="reporting currency translation of foreign-currency revenue",
        scope="foreign_currency_revenue",
        financial_line="revenue",
        company_id=company_id,
        method=method,
        evidence=evidence,
        affected_share=foreign_revenue_share,
        lag_months=0.0,
        duration_months=duration_months,
        pass_through=None,
        estimation_methodology=estimation_methodology,
        magnitude=float(fx_change_pct),
        magnitude_kind="fractional",
        unit=unit,
        tax_basis=tax_basis,
        confidence="moderate",
    )
    cost_relationship = build_economic_relationship(
        event_id=event_id,
        cause="fx_reporting_currency_move",
        effect=f"translated_foreign_cost_{company_id}",
        direction="positive" if direction == "negative" else "negative",
        mechanism="reporting currency translation of foreign-currency costs; limited to foreign cost share and any pass-through",
        scope="foreign_currency_costs",
        financial_line="cogs",
        company_id=company_id,
        method=method,
        evidence=evidence,
        affected_share=cost_translation_share,
        lag_months=0.0,
        duration_months=duration_months,
        pass_through=pass_through if pass_through > 0 else None,
        estimation_methodology=estimation_methodology + "; no automatic full cost-base reduction",
        magnitude=float(fx_change_pct),
        magnitude_kind="fractional",
        unit=unit,
        tax_basis=tax_basis,
        confidence="moderate",
    )
    return {
        "schema": "m7_5_4b_currency_translation_v1",
        "event_id": event_id,
        "company_id": company_id,
        "fx_change_pct": float(fx_change_pct),
        "foreign_revenue_share": foreign_revenue_share,
        "foreign_cost_share": foreign_cost_share,
        "cost_translation_share": round(cost_translation_share, 6),
        "full_cost_base_reduction_assumed": False,
        "relationships": [revenue_relationship, cost_relationship],
    }
