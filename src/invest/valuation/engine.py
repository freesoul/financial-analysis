"""Generic production valuation engine: operating DCF, financials, REITs, scenarios, sensitivities and freeze inputs.

This module contains no company-specific routing. Model selection is based on economic archetype and
verified available inputs; fixture integration lives in ``invest.cases.valuation_case``.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable

from ..errors import ModelValidationError, ValidationError
from .archetypes import canonical_family, profile_canonical_archetype, resolve_valuation_family
from .consistency import check_balance_claims
from .decision import (
    break_even_assumptions,
    combine_independent_methods,
    driver_contribution_analysis,
    market_implied_expectations,
    methodology_disagreement_reasons,
    scenario_valuation_summary,
    sensitivity_table,
    terminal_value_dependence,
    valuation_uncertainty_confidence,
)
from .forecasting import build_fcff_forecast
from .general import consolidated_fcff_dcf, multi_stage_fade_fcff, reverse_dcf_fcff, sum_of_the_parts
from .methods import (
    _with_generic_overlay,
    _with_scenario_assumption_overrides,
    assumption_map_first_tax,
    claims_with_modeled_dilution,
    consistency_checks_for_forecast,
    normalized_terminal_fcff,
    peer_method_for_company,
    reconcile_overlay_against_schedule,
)
from .specialized import (
    actual_observation,
    bank_residual_income,
    commodity_normalized_cycle,
    high_growth_valuation,
    insurer_valuation,
    managed_care_valuation,
    regulated_utility_valuation,
    reit_leg_contract,
    reit_nav_affo,
)


def run_operating_valuation(  # pylint: disable=too-many-locals,too-many-statements
    profile: dict,
    cost_cap: dict,
    base_assumptions: list[dict],
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    evidence_by_id: dict,
    peer_metrics: dict,
    ai_validation: dict,
    horizon: int,
    *,
    dependency_schedule_provider: Callable[[str, str, int], tuple[dict | None, dict]] | None = None,
) -> dict:
    """Value an operating company with DCF, fade/reverse, scenarios, sensitivities and consistency checks."""
    cid = profile.get("company_id")
    base_forecast = build_fcff_forecast(profile["actuals"], base_assumptions, horizon=horizon, scenario="base", evidence_by_id=evidence_by_id)
    claims = claims_with_modeled_dilution(profile["claims"], base_forecast)
    terminal_growth = float(assumptions_fixture["terminal_growth"])
    terminal_roi = float(assumptions_fixture["terminal_roi"])
    terminal_margin = assumptions_fixture.get("terminal_margin")
    terminal_margin_value = float(terminal_margin) if terminal_margin is not None else None
    base_terminal_fcff = normalized_terminal_fcff(
        base_forecast["rows"],
        terminal_growth,
        terminal_margin=terminal_margin_value,
        terminal_roi=terminal_roi,
        tax_rate=float(assumption_map_first_tax(base_assumptions)),
    )
    base_method = consolidated_fcff_dcf(
        base_forecast,
        wacc=cost_cap["wacc"],
        terminal_growth=terminal_growth,
        claims=claims,
        currency=profile["valuation_currency"],
        terminal_fcff_override=base_terminal_fcff,
    )
    base_method_result = {
        "template_id": "consolidated_fcff_dcf",
        "template_version": "1.0.0",
        "status": "production",
        "applicable": True,
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "outputs": base_method["outputs"],
        "calculations": base_method,
        "checks": base_method["checks"],
        "confidence": "medium",
        "warnings": [],
        "evidence_ids": [],
        "assumptions": base_assumptions,
    }
    methods = [base_method_result]
    # Multi-stage fade
    assumption_map = {row["metric"]: row["values"] for row in base_assumptions}
    missing_named = [metric for metric in ("revenue_growth", "ebit_margin") if metric not in assumption_map or len(assumption_map[metric] or []) < horizon]
    if missing_named:
        raise ValidationError(f"{profile.get('company_id')}: operating valuation is missing/unresolved named assumptions: {', '.join(missing_named)}")
    starting_growth = float(assumption_map["revenue_growth"][0])
    starting_margin = float(assumption_map["ebit_margin"][0])
    mature_margin = float(terminal_margin) if terminal_margin is not None else max(0.05, float(assumption_map["ebit_margin"][-1]))
    if starting_growth >= terminal_growth:
        fade = multi_stage_fade_fcff(
            profile["actuals"],
            horizon=horizon,
            starting_growth=starting_growth,
            mature_growth=terminal_growth,
            fade_years=max(1, horizon - 1),
            starting_margin=starting_margin,
            mature_margin=mature_margin,
            margin_fade_years=max(1, horizon - 1),
            cash_tax_rate=float(assumption_map["cash_tax_rate"][0]),
            dep_amort_pct_revenue=float(assumption_map["dep_amort_pct_revenue"][-1]),
            capex_pct_revenue=float(assumption_map["capex_pct_revenue"][-1]),
            nwc_pct_incremental_revenue=float(assumption_map["nwc_pct_incremental_revenue"][-1]),
            wacc=cost_cap["wacc"],
            terminal_growth=terminal_growth,
            claims=claims,
            currency=profile["valuation_currency"],
            terminal_roic=terminal_roi,
        )
        methods.append(
            {
                "template_id": "multi_stage_fade_fcff",
                "template_version": "1.0.0",
                "status": "production",
                "applicable": True,
                "currency": profile["valuation_currency"],
                "unit": profile["unit"],
                "outputs": fade["outputs"],
                "calculations": fade,
                "checks": fade.get("checks", []),
                "confidence": "medium",
                "warnings": [],
                "evidence_ids": [],
            }
        )
    # High-growth template is selected from economic characteristics and verified gross-margin inputs;
    # no hard-coded gross margin or company-id branch is used.
    archetype_lower = str(profile.get("archetype", "")).lower()
    high_growth_applicable = ("high-growth" in archetype_lower or "high growth" in archetype_lower) and bool(assumptions_fixture.get("gross_margin_path") or assumptions_fixture.get("gross_margin"))
    if high_growth_applicable:
        gross_margin_path = assumptions_fixture.get("gross_margin_path") or [assumptions_fixture.get("gross_margin")] * horizon
        if len(gross_margin_path) == 1:
            gross_margin_path = gross_margin_path * horizon
        expense_path = [float(gross_margin_path[i]) - float(assumption_map["ebit_margin"][i]) for i in range(horizon)]
        high_growth = high_growth_valuation(
            actuals=profile["actuals"],
            horizon=horizon,
            revenue_growth=list(assumption_map["revenue_growth"]),
            gross_margin=[float(v) for v in gross_margin_path[:horizon]],
            operating_expense_pct_revenue=expense_path,
            cash_tax_rate=float(assumption_map["cash_tax_rate"][0]),
            dep_amort_pct_revenue=float(assumption_map["dep_amort_pct_revenue"][-1]),
            capex_pct_revenue=float(assumption_map["capex_pct_revenue"][-1]),
            nwc_pct_incremental_revenue=float(assumption_map["nwc_pct_incremental_revenue"][-1]),
            wacc=cost_cap["wacc"],
            terminal_growth=terminal_growth,
            terminal_margin=mature_margin,
            claims=claims,
            funding_rounds=None,
            currency=profile["valuation_currency"],
        )
        if high_growth.get("applicable", True):
            methods.append(
                {
                    "template_id": "high_growth_valuation",
                    "template_version": "1.0.0",
                    "status": "production",
                    "applicable": True,
                    "currency": profile["valuation_currency"],
                    "unit": profile["unit"],
                    "outputs": {
                        "enterprise_value": high_growth["enterprise_value"],
                        "equity_value": high_growth["equity_value"],
                        "value_per_share": high_growth["value_per_share"],
                        "terminal_value_share": high_growth["terminal_value_share"],
                    },
                    "calculations": high_growth,
                    "checks": high_growth.get("checks", []),
                    "confidence": "low",
                    "warnings": ["high-growth model requires explicit gross-margin assumptions from verified inputs"],
                    "evidence_ids": [],
                }
            )
    peer = peer_method_for_company(profile, base_forecast, cost_cap, peer_metrics)
    if peer is not None:
        methods.append(peer)
    # Reverse DCF / market-implied expectations: each candidate rebuilds the full forecast/DCF.
    base_tax_rate = assumption_map_first_tax(base_assumptions)

    def _valuation_for_param(unknown: str, param: float) -> float:
        rows = copy.deepcopy(base_assumptions)
        if unknown == "growth_shift":
            for row in rows:
                if row["metric"] == "revenue_growth":
                    row["values"] = [float(v) + param for v in row["values"]]
            variant = build_fcff_forecast(profile["actuals"], rows, horizon=horizon, evidence_by_id=evidence_by_id)
            override = normalized_terminal_fcff(variant["rows"], terminal_growth, terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=base_tax_rate)
            return consolidated_fcff_dcf(variant, wacc=cost_cap["wacc"], terminal_growth=terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=override)[
                "outputs"
            ]["value_per_share"]
        if unknown == "margin_shift":
            for row in rows:
                if row["metric"] == "ebit_margin":
                    row["values"] = [min(0.95, max(0.001, float(v) + param)) for v in row["values"]]
            variant = build_fcff_forecast(profile["actuals"], rows, horizon=horizon, evidence_by_id=evidence_by_id)
            margin_for_terminal = min(0.95, max(0.001, terminal_margin_value + param)) if terminal_margin_value is not None else None
            override = normalized_terminal_fcff(variant["rows"], terminal_growth, terminal_margin=margin_for_terminal, terminal_roi=terminal_roi, tax_rate=base_tax_rate)
            return consolidated_fcff_dcf(variant, wacc=cost_cap["wacc"], terminal_growth=terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=override)[
                "outputs"
            ]["value_per_share"]
        if unknown == "terminal_growth":
            override = normalized_terminal_fcff(base_forecast["rows"], param, terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=base_tax_rate)
            return consolidated_fcff_dcf(base_forecast, wacc=cost_cap["wacc"], terminal_growth=param, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=override)[
                "outputs"
            ]["value_per_share"]
        override = normalized_terminal_fcff(base_forecast["rows"], terminal_growth, terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=base_tax_rate)
        return consolidated_fcff_dcf(base_forecast, wacc=param, terminal_growth=terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=override)["outputs"][
            "value_per_share"
        ]

    reverse_results = {}
    for unknown, bounds in (
        ("growth_shift", (-0.15, 0.15)),
        ("margin_shift", (-0.35, 0.50)),
        ("terminal_growth", (0.0, max(0.01, cost_cap["wacc"] - 0.005))),
        ("wacc", (max(terminal_growth + 0.005, 0.03), 0.20)),
    ):
        try:
            reverse_results[unknown] = reverse_dcf_fcff(
                base_forecast,
                wacc=cost_cap["wacc"],
                terminal_growth=terminal_growth,
                claims=claims,
                target_value_per_share=profile["price"],
                unknown=unknown,
                bounds=bounds,
                currency=profile["valuation_currency"],
                valuation_callback=lambda param, _u=unknown: _valuation_for_param(_u, param),
            )
        except (ModelValidationError, ValidationError, ZeroDivisionError) as exc:
            reverse_results[unknown] = {"solved": False, "unknown": unknown, "error": str(exc)}
    implied = market_implied_expectations(reverse_results, feasibility={"terminal_growth": "must be below WACC and long-run nominal growth", "wacc": "compare with cost-of-capital range"})
    # Sensitivity tables
    base_wacc = cost_cap["wacc"]
    wacc_values = [round(base_wacc - 0.01, 4), round(base_wacc, 4), round(base_wacc + 0.01, 4)]
    growth_values = [round(max(0.0, terminal_growth - 0.005), 4), round(terminal_growth, 4), round(terminal_growth + 0.005, 4)]

    def _wacc_growth_value(params):
        override = normalized_terminal_fcff(
            base_forecast["rows"], params["growth"], terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=assumption_map_first_tax(base_assumptions)
        )
        return consolidated_fcff_dcf(base_forecast, wacc=params["wacc"], terminal_growth=params["growth"], claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=override)[
            "outputs"
        ]["value_per_share"]

    wacc_growth_table = sensitivity_table(_wacc_growth_value, "wacc", wacc_values, "growth", growth_values)

    def _growth_margin_value(params):
        rows = copy.deepcopy(base_assumptions)
        for row in rows:
            if row["metric"] == "revenue_growth":
                row["values"] = [max(-0.9, float(v) + params["growth"]) for v in row["values"]]
            if row["metric"] == "ebit_margin":
                row["values"] = [min(0.95, max(0.001, float(v) + params["margin"])) for v in row["values"]]
        variant = build_fcff_forecast(profile["actuals"], rows, horizon=horizon, evidence_by_id=evidence_by_id)
        margin_for_terminal = min(0.95, max(0.001, terminal_margin_value + params.get("margin", 0.0))) if terminal_margin_value is not None else None
        override = normalized_terminal_fcff(variant["rows"], terminal_growth, terminal_margin=margin_for_terminal, terminal_roi=terminal_roi, tax_rate=assumption_map_first_tax(base_assumptions))
        return consolidated_fcff_dcf(variant, wacc=cost_cap["wacc"], terminal_growth=terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=override)[
            "outputs"
        ]["value_per_share"]

    growth_margin_table = sensitivity_table(_growth_margin_value, "growth", [-0.01, 0.0, 0.01], "margin", [-0.01, 0.0, 0.01])

    # Driver contribution (one at a time)
    base_ps = base_method["outputs"]["value_per_share"]
    driver_variants = {
        "revenue_growth_plus_1pp": _growth_margin_value({"growth": 0.01, "margin": 0.0}),
        "ebit_margin_plus_1pp": _growth_margin_value({"growth": 0.0, "margin": 0.01}),
        "wacc_plus_1pp": _wacc_growth_value({"wacc": base_wacc + 0.01, "growth": terminal_growth}),
        "terminal_growth_plus_50bp": _wacc_growth_value({"wacc": base_wacc, "growth": terminal_growth + 0.005}),
    }
    capex_assump = copy.deepcopy(base_assumptions)
    for row in capex_assump:
        if row["metric"] == "capex_pct_revenue":
            row["values"] = [max(0.0, float(v) - 0.01) for v in row["values"]]
    capex_variant = build_fcff_forecast(profile["actuals"], capex_assump, horizon=horizon, evidence_by_id=evidence_by_id)
    capex_override = normalized_terminal_fcff(
        capex_variant["rows"], terminal_growth, terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=assumption_map_first_tax(base_assumptions)
    )
    driver_variants["capex_minus_1pct_revenue"] = consolidated_fcff_dcf(
        capex_variant, wacc=base_wacc, terminal_growth=terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=capex_override
    )["outputs"]["value_per_share"]
    contributions = driver_contribution_analysis(base_ps, {name: {"value_per_share": value} for name, value in driver_variants.items()})
    reliance = terminal_value_dependence(base_method["outputs"]["enterprise_value"], base_method["discounting"]["pv_terminal_value"])
    # Scenarios
    scenario_results = {}
    scenario_audit = {}

    def _value_from(
        sc_rows,
        schedule,
        scenario_id,
        *,
        sc_terminal_growth=None,
        sc_terminal_roi=None,
        sc_terminal_margin=None,
        sc_wacc=None,
    ):
        scenario_terminal_growth = terminal_growth if sc_terminal_growth is None else float(sc_terminal_growth)
        scenario_terminal_roi = terminal_roi if sc_terminal_roi is None else float(sc_terminal_roi)
        scenario_terminal_margin = terminal_margin_value if sc_terminal_margin is None else float(sc_terminal_margin)
        scenario_wacc = cost_cap["wacc"] if sc_wacc is None else float(sc_wacc)
        fc = build_fcff_forecast(profile["actuals"], sc_rows, horizon=horizon, scenario=scenario_id, dependency_schedule=schedule, evidence_by_id=evidence_by_id)
        override = normalized_terminal_fcff(
            fc["rows"],
            scenario_terminal_growth,
            terminal_margin=scenario_terminal_margin,
            terminal_roi=scenario_terminal_roi,
            tax_rate=assumption_map_first_tax(base_assumptions),
        )
        val = consolidated_fcff_dcf(fc, wacc=scenario_wacc, terminal_growth=scenario_terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=override)
        return fc, val

    _base_terminal = normalized_terminal_fcff(
        base_forecast["rows"], terminal_growth, terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=assumption_map_first_tax(base_assumptions)
    )
    _base_value = consolidated_fcff_dcf(
        base_forecast, wacc=cost_cap["wacc"], terminal_growth=terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=_base_terminal
    )["outputs"]["value_per_share"]
    for scenario_id, scenario in valuation_assumptions_all["scenarios"].items():
        try:
            sc_overrides = []
            reconciliation = None
            schedule = None
            generic_applied = False
            overlay = (scenario.get("generic_overlay") or {}) if scenario_id != "base" else {}
            scenario_type_declared = str(scenario.get("scenario_type") or "").lower()
            is_company_specific = scenario_id != "base" and (scenario_type_declared in {"company_specific", "company_scenario"} or bool(scenario.get("is_company_specific")))
            terminal_override_input = scenario.get("terminal_assumption_overrides") or {}
            scenario_terminal_growth = terminal_override_input.get("terminal_growth")
            scenario_terminal_roi = terminal_override_input.get("terminal_roi")
            scenario_terminal_margin = terminal_override_input.get("terminal_margin")
            if scenario_terminal_growth is not None:
                scenario_terminal_growth = max(0.0, float(scenario_terminal_growth))
            if scenario_terminal_roi is not None:
                scenario_terminal_roi = max(0.0, float(scenario_terminal_roi))
            if scenario_terminal_margin is not None:
                scenario_terminal_margin = min(0.95, max(0.001, float(scenario_terminal_margin)))
            scenario_wacc = cost_cap["wacc"] + float(scenario.get("wacc_shift") or 0.0) if scenario_id != "base" else cost_cap["wacc"]
            if scenario_terminal_growth is not None:
                scenario_wacc = max(scenario_wacc, scenario_terminal_growth + 0.005)
            if scenario_id == "base":
                sc_forecast = base_forecast
                sc_val = base_method
            else:
                if is_company_specific and not scenario.get("use_dependency_schedule"):
                    schedule, schedule_audit = None, {"source": "company_specific_scenario_no_shared_macro_dependency_schedule"}
                elif dependency_schedule_provider is not None:
                    schedule, schedule_audit = dependency_schedule_provider(cid, scenario_id, horizon)
                else:
                    schedule, schedule_audit = None, {"source": "no_dependency_schedule_provider"}
                sc_rows = copy.deepcopy(base_assumptions)
                if scenario.get("assumption_overrides"):
                    sc_rows, sc_overrides = _with_scenario_assumption_overrides(sc_rows, scenario, scenario_id, horizon)
                if overlay:
                    sc_rows, generic_overrides = _with_generic_overlay(sc_rows, overlay, scenario_id, scenario.get("description", ""), horizon)
                    sc_overrides = [*sc_overrides, *generic_overrides]
                    generic_applied = True
                scenario_audit[scenario_id] = {
                    "dependency_schedule": schedule_audit,
                    "generic_overlay_applied": generic_applied,
                    "assumption_overrides": sc_overrides,
                    "scenario_assumption_overrides": scenario.get("assumption_overrides") or {},
                    "terminal_assumption_overrides": terminal_override_input,
                    "wacc_used": scenario_wacc,
                    "schedule": schedule,
                }
                if overlay:
                    # Mechanism-level reconciliation (review #1 follow-up). The generic overlay is a
                    # macro *assumption* (revenue-growth and margin shifts); the dependency schedule is
                    # line-level researched *dollar* transmission. Rather than winner-takes-all on the
                    # aggregate value, reconcile per financial line so independent economic mechanisms
                    # are both retained and only genuinely overlapping lines are de-duplicated:
                    #   - revenue-growth overlay -> revenue line
                    #   - margin overlay -> ebit/operating-income/net-income lines
                    # When the researched dependency schedule evidences a line, that researched channel is
                    # authoritative for the line (evidence beats a labeled assumption, and no size
                    # threshold is used), so the overlay's shift on that line is dropped; overlay shifts
                    # are kept for every line the dependency does not evidence. Independent mechanisms
                    # (e.g. macro margin move + researched demand revenue move) therefore both survive.
                    reconciled_overlay, recon_meta = reconcile_overlay_against_schedule(overlay, schedule)
                    dep_lines = recon_meta["dependency_lines"]
                    overlay_revenue_overlaps = recon_meta["overlay_revenue_overlap"]
                    overlay_margin_overlaps = recon_meta["overlay_margin_overlap"]
                    reconciled_rows = copy.deepcopy(base_assumptions)
                    if scenario.get("assumption_overrides"):
                        reconciled_rows, _scenario_base_overrides = _with_scenario_assumption_overrides(reconciled_rows, scenario, scenario_id, horizon)
                    if reconciled_overlay:
                        reconciled_rows, _recon_overrides = _with_generic_overlay(reconciled_rows, reconciled_overlay, scenario_id, scenario.get("description", ""), horizon)
                    # Decomposition: base, overlay-only, dependency-only, combined (naive), and the
                    # reconciled (mechanism-level) valuation actually used.
                    _overlay_fc, overlay_val = _value_from(
                        copy.deepcopy(sc_rows),
                        None,
                        scenario_id,
                        sc_terminal_growth=scenario_terminal_growth,
                        sc_terminal_roi=scenario_terminal_roi,
                        sc_terminal_margin=scenario_terminal_margin,
                        sc_wacc=scenario_wacc,
                    )
                    _dep_fc, dep_val = _value_from(
                        copy.deepcopy(base_assumptions),
                        schedule,
                        scenario_id,
                        sc_terminal_growth=scenario_terminal_growth,
                        sc_terminal_roi=scenario_terminal_roi,
                        sc_terminal_margin=scenario_terminal_margin,
                        sc_wacc=scenario_wacc,
                    )
                    _combined_fc, combined_val = _value_from(
                        sc_rows,
                        schedule,
                        scenario_id,
                        sc_terminal_growth=scenario_terminal_growth,
                        sc_terminal_roi=scenario_terminal_roi,
                        sc_terminal_margin=scenario_terminal_margin,
                        sc_wacc=scenario_wacc,
                    )
                    reconciled_fc, reconciled_val = _value_from(
                        copy.deepcopy(reconciled_rows),
                        schedule,
                        scenario_id,
                        sc_terminal_growth=scenario_terminal_growth,
                        sc_terminal_roi=scenario_terminal_roi,
                        sc_terminal_margin=scenario_terminal_margin,
                        sc_wacc=scenario_wacc,
                    )
                    base_v = float(_base_value)
                    overlay_effect = float(overlay_val["outputs"]["value_per_share"]) - base_v
                    dep_effect = float(dep_val["outputs"]["value_per_share"]) - base_v
                    combined_effect = float(combined_val["outputs"]["value_per_share"]) - base_v
                    reconciled_effect = float(reconciled_val["outputs"]["value_per_share"]) - base_v
                    sc_forecast, sc_val = reconciled_fc, reconciled_val
                    overlap = recon_meta["overlap_resolution"]
                    reconciliation = {
                        "method": "mechanism_level_line_reconciliation",
                        "base_value_per_share": base_v,
                        "overlay_only_value_per_share": float(overlay_val["outputs"]["value_per_share"]),
                        "dependency_only_value_per_share": float(dep_val["outputs"]["value_per_share"]),
                        "combined_naive_value_per_share": float(combined_val["outputs"]["value_per_share"]),
                        "reconciled_value_per_share": float(reconciled_val["outputs"]["value_per_share"]),
                        "overlay_effect_per_share": overlay_effect,
                        "dependency_effect_per_share": dep_effect,
                        "combined_additive_or_interaction_effect_per_share": combined_effect,
                        "reconciled_effect_per_share": reconciled_effect,
                        "double_count_eliminated_per_share": combined_effect - reconciled_effect,
                        "overlap_resolution": overlap,
                        "overlay_revenue_overlap": bool(overlay_revenue_overlaps),
                        "overlay_margin_overlap": bool(overlay_margin_overlaps),
                        "dependency_lines": dep_lines,
                        "dependency_material": bool(recon_meta.get("dependency_material")),
                        "overlay_channels": [item.get("metric") for item in sc_overrides],
                        "overlay_channels_retained": [k for k in reconciled_overlay],
                        # 7.2G R1: canonical-factor channel reconciliation. When identity is insufficient to
                        # prove independence or coincidence, the overlap is disclosed as unresolved (with both
                        # the independent and de-duplicated deltas) instead of claiming proven elimination.
                        "double_count_status": recon_meta.get("double_count_status", "resolved"),
                        "channels_overlay": recon_meta.get("channels_overlay", []),
                        "channels_dependency": recon_meta.get("channels_dependency", []),
                        "overlaps_resolved": recon_meta.get("overlaps_resolved", []),
                        "independent_preserved": recon_meta.get("independent_preserved", []),
                        "unresolved_overlaps": recon_meta.get("unresolved_overlaps", []),
                        "double_count_eliminated_proven": bool(recon_meta.get("double_count_status") == "resolved"),
                        "note": (
                            "Dependency schedule is line-level researched transmission; overlay is a labeled macro assumption retained only "
                            "on lines the dependency does not evidence. No aggregate materiality threshold is used to discard mechanisms."
                        ),
                    }
                    scenario_audit[scenario_id]["reconciliation"] = reconciliation
                elif (
                    scenario.get("assumption_overrides")
                    or scenario_terminal_growth is not None
                    or scenario_terminal_roi is not None
                    or scenario_terminal_margin is not None
                    or scenario.get("wacc_shift")
                ):
                    sc_forecast, sc_val = _value_from(
                        sc_rows,
                        schedule,
                        scenario_id,
                        sc_terminal_growth=scenario_terminal_growth,
                        sc_terminal_roi=scenario_terminal_roi,
                        sc_terminal_margin=scenario_terminal_margin,
                        sc_wacc=scenario_wacc,
                    )
                else:
                    sc_forecast, sc_val = _value_from(
                        copy.deepcopy(base_assumptions),
                        schedule,
                        scenario_id,
                        sc_terminal_growth=scenario_terminal_growth,
                        sc_terminal_roi=scenario_terminal_roi,
                        sc_terminal_margin=scenario_terminal_margin,
                        sc_wacc=scenario_wacc,
                    )
            if scenario_id == "base":
                scenario_type = "base"
            elif is_company_specific:
                scenario_type = scenario.get("scenario_type") or "company_specific"
            elif generic_applied and schedule is not None:
                scenario_type = "generic_macro_overlay+dependency_schedule"
            elif generic_applied:
                scenario_type = "generic_macro_overlay"
            else:
                scenario_type = "named_factor_shock"
            overlay_channels = [item.get("metric") for item in sc_overrides]
            schedule_channels = list((schedule or {}).get("applied_lines", []))
            company_case = scenario_id == "base" or (is_company_specific and bool(scenario.get("comprehensive_adverse_base_favorable_case", True)))
            scenario_results[scenario_id] = {
                "value_per_share": sc_val["outputs"]["value_per_share"],
                "equity_value": sc_val["outputs"]["equity_value"],
                "enterprise_value": sc_val["outputs"]["enterprise_value"],
                "scenario_type": scenario_type,
                "is_company_specific": is_company_specific,
                "scenario_label": scenario.get("label") or scenario.get("description") or scenario_id,
                "shared_scenario_id": scenario.get("shared_scenario_id") or scenario_id,
                "factor_direction": scenario.get("factor_direction"),
                "scenario_semantics": scenario.get("scenario_semantics") or ("base" if scenario_id == "base" else "factor_or_generic_scenario_not_company_level_bear_bull"),
                "comprehensive_adverse_base_favorable_case": company_case,
                "channels_modeled": [] if scenario_id == "base" else list(dict.fromkeys([*overlay_channels, *schedule_channels])),
                "channels_omitted": []
                if scenario_id == "base"
                else list(scenario.get("channels_omitted") or (
                    ["balance-sheet/financing feedback", "management mitigation beyond explicit scenario assumptions"]
                    if is_company_specific
                    else ["demand/volume response beyond explicitly mapped factor", "competitive response", "management mitigation", "balance-sheet/financing feedback"]
                )),
                "interpretation_note": (
                    "Base case."
                    if scenario_id == "base"
                    else (
                        scenario.get("interpretation_note")
                        or (
                            "Company-specific joint scenario with explicit stress assumptions; evidence and opposing evidence are recorded."
                            if is_company_specific
                            else (
                                "Shared macro / factor scenario reconciled across researched dependency transmission and labeled macro overlay; "
                                "not a comprehensive integrated bear/bull path and may invert relative to base when the mapped factor is economically favorable."
                            )
                        )
                    )
                ),
                "channel_reconciliation": reconciliation,
                "scenario_evidence": {
                    "evidence_ids": list(scenario.get("evidence_ids") or []),
                    "supporting_evidence_ids": list(scenario.get("supporting_evidence_ids") or scenario.get("evidence_ids") or []),
                    "opposing_evidence_ids": list(scenario.get("opposing_evidence_ids") or []),
                    "stress_assumptions": list(scenario.get("stress_assumptions") or []),
                    "observable_indicators": list(scenario.get("observable_indicators") or []),
                    "evidence_basis": scenario.get("evidence_basis"),
                },
                "assumption_changes": sc_overrides if scenario_id != "base" else [],
                "terminal_assumptions": {
                    "terminal_growth": terminal_growth if scenario_terminal_growth is None else scenario_terminal_growth,
                    "terminal_roi": terminal_roi if scenario_terminal_roi is None else scenario_terminal_roi,
                    "terminal_margin": terminal_margin_value if scenario_terminal_margin is None else scenario_terminal_margin,
                    "wacc": cost_cap["wacc"] if scenario_id == "base" else scenario_wacc,
                },
                "financial_estimates": {
                    "revenue": {"year1": sc_forecast["rows"][0]["adjusted_revenue"], "year5": sc_forecast["rows"][-1]["adjusted_revenue"]},
                    "ebit": {"year1": sc_forecast["rows"][0]["ebit"], "year5": sc_forecast["rows"][-1]["ebit"]},
                    "fcff": {"year1": sc_forecast["rows"][0]["fcff"], "year5": sc_forecast["rows"][-1]["fcff"]},
                },
                "qualitative_dependencies": sc_forecast.get("qualitative_dependencies", []),
                "extrapolation_events": sc_forecast.get("extrapolation_events", []),
            }

        except (ModelValidationError, ValidationError) as exc:
            scenario_results[scenario_id] = {"applicable": False, "refusal_reasons": [str(exc)]}
    scenario_summary = scenario_valuation_summary(
        {sid: data for sid, data in scenario_results.items() if data.get("value_per_share") is not None},
        probabilities=None,
        probability_supported=False,
        market_price=profile["price"],
    )
    # Break-even assumptions via reverse results
    solvers = {}
    base_tax_rate = assumption_map_first_tax(base_assumptions)
    for unknown in ("growth_shift", "margin_shift", "terminal_growth", "wacc"):

        def solver(target, bounds, _u=unknown):
            default_bounds = {
                "growth_shift": (-0.15, 0.15),
                "margin_shift": (-0.35, 0.50),
                "terminal_growth": (0.0, max(0.01, cost_cap["wacc"] - 0.005)),
                "wacc": (max(terminal_growth + 0.005, 0.03), 0.20),
            }.get(_u, (-0.2, 0.3))
            return reverse_dcf_fcff(
                base_forecast,
                wacc=cost_cap["wacc"],
                terminal_growth=terminal_growth,
                claims=claims,
                target_value_per_share=target,
                unknown=_u,
                bounds=bounds or default_bounds,
                currency=profile["valuation_currency"],
                valuation_callback=lambda param, _u=_u: _valuation_for_param(_u, param),
            )

        solvers[unknown] = solver
    break_even = break_even_assumptions(
        base_value_per_share=base_ps,
        market_price=profile["price"],
        base_assumptions={"growth_shift": 0.0, "margin_shift": 0.0, "terminal_growth": terminal_growth, "wacc": base_wacc},
        solvers=solvers,
    )
    checks = consistency_checks_for_forecast(profile, base_forecast, assumption_map, cost_cap, assumptions_fixture)
    # Balance bridge check on base EV/equity
    bridge_check = check_balance_claims(
        enterprise_value=base_method["outputs"]["enterprise_value"],
        excess_cash=claims["excess_cash"],
        nonoperating_assets=claims["nonoperating_assets"],
        total_debt=claims["total_debt"],
        leases=claims["leases"],
        minority_interest=claims["minority_interest"],
        preferred_stock=claims.get("preferred_stock", 0.0),
        other_claims=claims["other_claims"],
        equity_value=base_method["outputs"]["equity_value"],
    )
    checks.extend(bridge_check)
    method_combination = combine_independent_methods(methods)
    disagreement = methodology_disagreement_reasons(methods)
    confidence = valuation_uncertainty_confidence(
        method_results=methods,
        scenario_range=scenario_summary.get("valuation_range"),
        consistency_checks=checks,
        missing_information=ai_validation.get("missing_information", []) + profile.get("derived_notes", []),
        unresolved_dependencies=scenario_results.get("TARIFF_ESCALATION_PARTIAL_YEAR", {}).get("qualitative_dependencies", []),
        data_completeness=1.0 - min(1.0, 0.08 * len(ai_validation.get("missing_information", []))),
    )
    bridge_status = claims.get("valuation_status", "complete_claims_observed")
    if claims.get("bridge_conditional"):
        confidence["confidence_label"] = "low"
        existing_reasons = list(confidence.get("reasons", []))
        existing_reasons.append("conditional_claim_bridge:" + ",".join(claims.get("unresolved_claims", [])))
        confidence["reasons"] = list(dict.fromkeys(existing_reasons))
    return {
        "company_id": cid,
        "archetype": profile["archetype"],
        "valuation_currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "valuation_status": bridge_status,
        "claim_bridge_conditional": bool(claims.get("bridge_conditional")),
        "unresolved_claims": claims.get("unresolved_claims", []),
        "price": profile["price"],
        "price_currency": profile["price_currency"],
        "shares": profile["shares"],
        "market_cap": profile["market_cap"],
        "market_cap_provider": profile["market_cap_provider"],
        "claims": claims,
        "base_forecast": {
            "scenario": "base",
            "rows": base_forecast["rows"],
            "provenance_counts": base_forecast["provenance_counts"],
            "sbc_treatment": base_forecast["sbc_treatment"],
            "metric_safeguards": base_forecast["metric_safeguards"],
        },
        "assumptions": base_assumptions,
        "ai_validation": ai_validation,
        "methods": methods,
        "method_combination": method_combination,
        "method_disagreement": disagreement,
        "base_value_per_share": base_ps,
        "base_enterprise_value": base_method["outputs"]["enterprise_value"],
        "base_equity_value": base_method["outputs"]["equity_value"],
        "market_price": profile["price"],
        "base_upside_downside_pct": (base_ps / profile["price"] - 1.0) * 100.0,
        "scenarios": scenario_results,
        "scenario_audit": scenario_audit,
        "scenario_summary": scenario_summary,
        "reverse_dcf": reverse_results,
        "market_implied_expectations": implied,
        "break_even": break_even,
        "sensitivity": {
            "wacc_terminal_growth": wacc_growth_table,
            "revenue_growth_ebit_margin": growth_margin_table,
        },
        "driver_contributions": contributions,
        "terminal_value_dependence": reliance,
        "consistency_checks": checks,
        "confidence": confidence,
        "missing_information": [
            *ai_validation.get("missing_information", []),
            *profile.get("derived_notes", []),
            *profile.get("claims", {}).get("warnings", []),
        ],
        "data_gaps": [
            "Historical own-multiple time series not acquired for historical relative valuation; peer/forward multiple template used where peer metrics available.",
            "Capacity/demand and segment-level utilization disclosures are incomplete; some consistency checks remain warnings.",
        ],
        "profile_notes": profile.get("notes", ""),
        "fx_notes": profile.get("fx_notes", []),
        "derived_notes": profile.get("derived_notes", []),
    }


def run_bank_valuation(
    profile: dict,
    cost_cap: dict,
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    ai_validation: dict,
) -> dict:
    """Value a bank with residual income and a common-equity bridge."""
    cid = profile.get("company_id")
    actuals = profile["actuals"]
    preferred = float(profile["claims"].get("preferred_stock", actuals.get("preferred_stock", 0.0)) or 0.0)
    minority = float(profile["claims"].get("minority_interest", actuals.get("minority_interest", 0.0)) or 0.0)
    book_equity = float(actuals.get("stockholders_equity", 0.0)) - preferred - minority
    shares = profile["shares"]
    price = profile["price"]
    coe = float(cost_cap["cost_of_equity"])
    bank_assumptions = (assumptions_fixture or {}).get("assumptions") or {}
    missing_named = [metric for metric in ("roe_path", "terminal_roe", "terminal_growth") if metric not in bank_assumptions or bank_assumptions.get(metric) in (None, [], ())]
    if missing_named:
        raise ValidationError(f"{cid}: bank valuation is missing/unresolved named assumptions: {', '.join(missing_named)}")
    roe_path = [float(item) for item in bank_assumptions["roe_path"]]
    terminal_roe = float(bank_assumptions["terminal_roe"])
    terminal_growth = float(bank_assumptions["terminal_growth"])
    payout = float(bank_assumptions.get("payout_ratio", 0.5))
    base = bank_residual_income(
        book_value_common_equity=book_equity,
        shares=shares,
        cost_of_equity=coe,
        roe_path=roe_path,
        terminal_roe=terminal_roe,
        terminal_growth=terminal_growth,
        payout_ratio=payout,
        currency=profile["valuation_currency"],
    )
    base_result = {
        "template_id": "bank_residual_income",
        "template_version": "1.0.0",
        "status": "production",
        "applicable": True,
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "outputs": {
            "value_per_share": base["value_per_share"],
            "equity_value": base["equity_value"],
            "justified_pb_multiple": base["justified_pb_multiple"],
        },
        "calculations": base,
        "checks": base["checks"],
        "confidence": "medium",
        "warnings": ["Historical average common equity, RWA/CET1 and reserve/loan-loss disclosures not acquired; capital/asset-quality checks limited."],
        "evidence_ids": [],
    }

    def _bank_sensitivity(params):
        shifted = [value + params["roe_shift"] for value in roe_path]
        shifted_terminal = terminal_roe + params["roe_shift"]
        coe_shifted = coe + params["coe_shift"]
        result = bank_residual_income(
            book_value_common_equity=book_equity,
            shares=shares,
            cost_of_equity=coe_shifted,
            roe_path=shifted,
            terminal_roe=shifted_terminal,
            terminal_growth=terminal_growth,
            payout_ratio=payout,
            currency=profile["valuation_currency"],
        )
        return {"value_per_share": result["value_per_share"]}

    sensitivity = sensitivity_table(_bank_sensitivity, "roe_shift", [-0.02, 0.0, 0.02], "coe_shift", [-0.01, 0.0, 0.01])
    scenario_results = {}
    for scenario_id, scenario in valuation_assumptions_all["scenarios"].items():
        overlay = scenario.get("generic_overlay", {}) if scenario_id != "base" else {}
        roe_shift = float(overlay.get("roe_shift", 0.0))
        shifted = [value + roe_shift for value in roe_path]
        shifted_terminal = terminal_roe + roe_shift * 0.5
        try:
            sc = bank_residual_income(
                book_value_common_equity=book_equity,
                shares=shares,
                cost_of_equity=coe,
                roe_path=shifted,
                terminal_roe=shifted_terminal,
                terminal_growth=terminal_growth,
                payout_ratio=payout,
                currency=profile["valuation_currency"],
            )
            scenario_results[scenario_id] = {
                "value_per_share": sc["value_per_share"],
                "equity_value": sc["equity_value"],
                "roe_shift": roe_shift,
                "basis": "explicit scenario overlay on ROE path; probabilities unsupported",
            }
        except (ModelValidationError, ValidationError) as exc:
            scenario_results[scenario_id] = {"applicable": False, "refusal_reasons": [str(exc)]}
    scenario_summary = scenario_valuation_summary({sid: data for sid, data in scenario_results.items() if data.get("value_per_share") is not None}, market_price=price)
    market_pb = profile["market_cap"] / book_equity
    implied_roe = terminal_growth + market_pb * (coe - terminal_growth)
    implied_pb = base["equity_value"] / book_equity

    # Solve the five-year residual-income model itself for the terminal ROE that reprices to market.
    def _bank_ps_for_terminal_roe(candidate_terminal_roe: float) -> float:
        return bank_residual_income(
            book_value_common_equity=book_equity,
            shares=shares,
            cost_of_equity=coe,
            roe_path=roe_path,
            terminal_roe=candidate_terminal_roe,
            terminal_growth=terminal_growth,
            payout_ratio=payout,
            currency=profile["valuation_currency"],
        )["value_per_share"]

    low_roe = terminal_growth + 0.001
    high_roe = 0.60
    break_even_roe = None
    low_value = _bank_ps_for_terminal_roe(low_roe)
    high_value = _bank_ps_for_terminal_roe(high_roe)
    if (low_value - price) * (high_value - price) <= 0:
        lo, hi = low_roe, high_roe
        for _ in range(80):
            mid = (lo + hi) / 2.0
            if (_bank_ps_for_terminal_roe(mid) - price) > 0:
                hi = mid
            else:
                lo = mid
        break_even_roe = (lo + hi) / 2.0
    checks = [
        {
            "name": "cost_of_equity_above_growth",
            "status": "passed" if coe > terminal_growth else "error",
            "passed": coe > terminal_growth,
            "severity": "info" if coe > terminal_growth else "error",
            "message": f"COE {coe:.2%} > terminal growth {terminal_growth:.2%}",
        },
        {
            "name": "bank_capital_and_asset_quality_data",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": "CET1/capital ratio, NPL/coverage and reserve development inputs not acquired; template residual income is applied with those gaps explicit.",
        },
        {
            "name": "terminal_roe_above_coe",
            "status": "passed" if terminal_roe >= coe else "warning",
            "passed": terminal_roe >= coe,
            "severity": "info" if terminal_roe >= coe else "warning",
            "message": f"Terminal ROE {terminal_roe:.2%} vs COE {coe:.2%}",
        },
    ]
    confidence = valuation_uncertainty_confidence(
        method_results=[base_result],
        scenario_range=scenario_summary["valuation_range"],
        consistency_checks=checks,
        missing_information=ai_validation.get("missing_information", [])
        + profile.get("derived_notes", [])
        + profile.get("claims", {}).get("warnings", [])
        + ["Average equity, RWA/CET1, NPL/coverage and reserve development not acquired"],
        data_completeness=0.65,
    )
    claims = profile["claims"]
    if claims.get("bridge_conditional"):
        confidence["confidence_label"] = "low"
        existing_reasons = list(confidence.get("reasons", []))
        existing_reasons.append("conditional_claim_bridge:" + ",".join(claims.get("unresolved_claims", [])))
        confidence["reasons"] = list(dict.fromkeys(existing_reasons))
    return {
        "company_id": cid,
        "archetype": profile["archetype"],
        "valuation_currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "valuation_status": claims.get("valuation_status", "complete_claims_observed"),
        "claim_bridge_conditional": bool(claims.get("bridge_conditional")),
        "unresolved_claims": claims.get("unresolved_claims", []),
        "price": price,
        "price_currency": profile["price_currency"],
        "shares": shares,
        "market_cap": profile["market_cap"],
        "market_cap_provider": profile["market_cap_provider"],
        "claims": profile["claims"],
        "book_value_common_equity": book_equity,
        "net_income": float(actuals.get("net_income", 0.0)),
        "actual_roe": float(actuals.get("net_income", 0.0)) / book_equity if book_equity else None,
        "assumptions": {
            "roe_path": roe_path,
            "terminal_roe": terminal_roe,
            "terminal_growth": terminal_growth,
            "payout_ratio": payout,
            "provenance": "independent_forecast",
            "rationale": "Fallback normalized bank ROE path anchored to reported FY2025 ROE; scenario overlays explicit.",
        },
        "ai_validation": ai_validation,
        "methods": [base_result],
        "method_combination": combine_independent_methods([base_result]),
        "base_value_per_share": base["value_per_share"],
        "base_equity_value": base["equity_value"],
        "market_price": price,
        "base_upside_downside_pct": (base["value_per_share"] / price - 1.0) * 100.0,
        "scenarios": scenario_results,
        "scenario_summary": scenario_summary,
        "market_implied": {
            "market_pb": market_pb,
            "implied_sustainable_roe_at_market_pb": implied_roe,
            "model_implied_pb": implied_pb,
            "justified_pb_at_terminal_roe": base["justified_pb_multiple"],
            "break_even_roe": break_even_roe,
            "break_even_roe_model": "Solved by bisection on the same five-year residual-income model (terminal ROE unknown), not a constant-growth P/B shortcut.",
            "implied_roe_constant_growth_shortcut": implied_roe,
            "note": "The shortcut ROE = g + market P/B*(COE-g) is shown separately and assumes constant growth/sustainable clean-surplus ROE; break_even_roe solves the five-year model.",
        },
        "sensitivity": {"roe_vs_coe": sensitivity},
        "consistency_checks": checks,
        "confidence": confidence,
        "missing_information": ai_validation.get("missing_information", [])
        + profile.get("derived_notes", [])
        + profile.get("claims", {}).get("warnings", [])
        + ["Average common equity, RWA/CET1, NPL/coverage, reserve development, net interest margin and deposit/loan mix not acquired."],
        "data_gaps": [
            "Bank regulatory capital/asset-quality details not acquired; template status production but real case inputs lack reserve/capital details.",
            "Historical/forward relative bank P/B peer multiples not acquired; residual income and implied P/B used.",
        ],
        "profile_notes": profile.get("notes", ""),
        "derived_notes": profile.get("derived_notes", []),
        "fx_notes": profile.get("fx_notes", []),
    }


def _first_assumption_value(assumptions_fixture: dict, metric: str) -> float | None:
    """Return the first explicit value for ``metric`` from an assumptions fixture, or None."""
    values = ((assumptions_fixture or {}).get("assumptions") or {}).get(metric)
    if isinstance(values, (list, tuple)):
        for value in values:
            if value is not None:
                try:
                    return float(value)
                except (TypeError, ValueError):
                    continue
    elif values is not None:
        try:
            return float(values)
        except (TypeError, ValueError):
            return None
    return None


def _run_reit_valuation_full(
    profile: dict,
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    ai_validation: dict,
    *,
    noi_value: float | None = None,
) -> dict:
    """Full REIT valuation (both legs); NAV segment uses validated actual NOI.

    Adjusted EBITDA is never substituted for NOI here: callers must pass the
    contract-validated actual NOI (``noi_value``). Proxy-only inputs take the
    AFFO-only route in ``run_reit_valuation`` instead.
    """
    cid = profile.get("company_id")
    actuals = profile["actuals"]
    reit = profile.get("reit_inputs") or {}
    # Named-input validation: a missing assumption must surface as a structured missing-input
    # refusal naming the absent inputs, never as an unhandled KeyError/IndexError.
    invalid_assumptions = []
    affo_multiple = _first_assumption_value(assumptions_fixture, "affo_multiple")
    cap_rate = _first_assumption_value(assumptions_fixture, "noi_cap_rate")
    if affo_multiple is None or not math.isfinite(affo_multiple) or affo_multiple <= 0 or affo_multiple > 60:
        invalid_assumptions.append("affo_multiple")
    if cap_rate is None or not math.isfinite(cap_rate) or cap_rate <= 0 or cap_rate >= 0.5:
        invalid_assumptions.append("noi_cap_rate")
    if invalid_assumptions:
        raise ValidationError(
            f"{cid}: REIT valuation is missing/unresolved named assumptions: {', '.join(invalid_assumptions)} (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))"
        )
    if noi_value is None or not math.isfinite(noi_value) or noi_value < 0:
        raise ValidationError(
            f"{cid}: REIT valuation is missing/unresolved named assumptions: actual_noi (full NAV leg requires validated actual NOI; Adjusted EBITDA proxy is not NOI)"
        )
    _net_income_obs = actual_observation(reit, "net_income_common")
    _net_income_value = _net_income_obs["value"] if _net_income_obs["is_actual"] else None
    net_income_raw = _net_income_value if _net_income_value is not None else actuals.get("net_income")
    if net_income_raw is None:
        raise ValidationError(f"{cid}: REIT FFO requires reported FFO or real-estate depreciation; net_income_common is missing")
    net_income = float(net_income_raw)
    _reported_affo_obs = actual_observation(reit, "reported_affo", aliases=("actual_affo", "affo"))
    reported_affo_raw = _reported_affo_obs["value"] if _reported_affo_obs["is_actual"] else None
    _reported_ffo_obs = actual_observation(reit, "reported_ffo", aliases=("actual_ffo", "ffo"))
    reported_ffo = _reported_ffo_obs["value"] if _reported_ffo_obs["is_actual"] else None
    _depreciation_obs = actual_observation(reit, "depreciation_amortization", aliases=("other_depreciation",))
    _depreciation_value = _depreciation_obs["value"] if _depreciation_obs["is_actual"] else 0.0
    _recurring_capex_obs = actual_observation(reit, "recurring_capex")
    # FFO from the sourced figures: use reported FFO when disclosed, else derive it
    # from net income plus real-estate depreciation less property-sale gains. Never
    # assume FFO == net income (which would ignore depreciation for every REIT).
    gains_on_re_sales = float(reit.get("gains_on_real_estate_sales", 0.0) or 0.0)
    if reported_ffo is not None:
        computed_ffo = float(reported_ffo)
        ffo_basis = "issuer_reported_ffo"
    else:
        depreciation_amortization = float(_depreciation_value or 0.0)
        if depreciation_amortization <= 0:
            raise ValidationError(f"{cid}: REIT FFO requires reported FFO or real-estate depreciation; refusing FFO == net income assumption")
        computed_ffo = net_income + depreciation_amortization - gains_on_re_sales
        ffo_basis = "net_income_plus_depreciation_less_gains"
    # AFFO anchor: prefer the issuer-reported AFFO, which does not need recurring capex.
    # Only when deriving AFFO from FFO is the sourced recurring capex required; never a
    # fabricated default and never a silent zero.
    if reported_affo_raw is not None:
        reported_affo = float(reported_affo_raw)
        affo_basis = "issuer_reported_affo"
        # Guidance recurring capex is never subtracted; with reported AFFO the
        # capex input is disclosure-only and only actuals are used.
        recurring_capex = float(_recurring_capex_obs["value"]) if _recurring_capex_obs["is_actual"] else 0.0
    else:
        if not _recurring_capex_obs["is_actual"]:
            raise ValidationError(f"{cid}: REIT AFFO derived from FFO requires sourced recurring/maintenance capex; supply the issuer's AFFO reconciliation or actual recurring capex (or run NAV-only)")
        recurring_capex = float(_recurring_capex_obs["value"])
        reported_affo = computed_ffo - recurring_capex
        affo_basis = "computed_from_sourced_ffo_less_capex"
    cash = float(profile["claims"]["excess_cash"])
    total_debt = float(profile["claims"]["total_debt"])
    leases = float(profile["claims"]["leases"])
    minority_interest = float(profile["claims"].get("minority_interest", 0.0))
    shares = profile["shares"]

    def _run_reit(noi: float, affo: float, cap: float, multiple: float) -> dict:
        # Derive the D&A / gains figures passed to the bridge so that
        # net_income + D&A - gains == computed_ffo for this FFO basis.
        if ffo_basis == "issuer_reported_ffo":
            bridge_dep = computed_ffo - net_income + gains_on_re_sales
            bridge_gains = gains_on_re_sales
            if bridge_dep < 0:  # reported FFO below NI: reconcile via gains instead
                bridge_dep, bridge_gains = 0.0, net_income - computed_ffo
        else:
            bridge_dep = float(_depreciation_value or 0.0)
            bridge_gains = gains_on_re_sales
        # Residual between reported AFFO and (FFO - recurring capex) is an
        # UNEXPLAINED reconciliation adjustment, not attributed to depreciation.
        dynamic_other_adjustments = affo - (computed_ffo - recurring_capex)
        result = reit_nav_affo(
            property_segments=[{"name": "Property portfolio (validated actual NOI)", "noi": noi, "cap_rate": cap}],
            cash=cash,
            other_assets=0.0,
            total_debt=total_debt,
            leases=leases,
            minority_interest=minority_interest,
            shares=shares,
            net_income=net_income,
            depreciation_amortization=bridge_dep,
            gains_on_real_estate_sales=bridge_gains,
            recurring_capex=recurring_capex,
            straight_line_rent_adjustment=0.0,
            other_adjustments=dynamic_other_adjustments,
            affo_multiple=multiple,
            occupancy=None,
            currency=profile["valuation_currency"],
        )
        # Ensure AFFO matches reported AFFO via reconciliation adjustment.
        result["ffo_affo"]["affo_override_applied"] = True
        result["ffo_affo"]["reported_affo"] = affo
        result["ffo_affo"]["ffo_basis"] = ffo_basis
        result["ffo_affo"]["affo_basis"] = affo_basis
        result["ffo_affo"]["unexplained_reconciliation_adjustment"] = dynamic_other_adjustments
        result["ffo_affo"]["reconciliation_adjustments"] = dynamic_other_adjustments
        return result

    base = _run_reit(float(noi_value), reported_affo, cap_rate, affo_multiple)
    affo_ps = base["affo_valuation"]["value_per_share"]
    nav_ps = base["nav_per_share"]
    base_result = {
        "template_id": "reit_nav_affo",
        "template_version": "1.0.0",
        "status": "production",
        "applicable": True,
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "outputs": {
            "value_per_share": affo_ps,
            "affo_value_per_share": affo_ps,
            "nav_per_share": nav_ps,
            "nav_equity_value": base["nav_equity_value"],
            "affo_equity_value": base["affo_valuation"]["equity_value"],
        },
        "calculations": base,
        "checks": base.get("checks", []),
        "confidence": "low",
        "warnings": ["NAV uses validated actual NOI with an explicit cap-rate assumption; independent cap-rate evidence and property-level occupancy/tenant data not acquired. Adjusted EBITDA proxy is not used as NOI."],
        "evidence_ids": reit.get("evidence_ids", []),
    }

    nav_cap_rows = []
    for cap_value in [0.065, 0.07, 0.075]:
        res = _run_reit(float(noi_value), reported_affo, cap_value, affo_multiple)
        nav_cap_rows.append({"row_value": cap_value, "cells": [{"value": res["nav_per_share"], "error": None}]})
    affo_mult_rows = []
    for multiple_value in [10.0, 12.0, 14.0]:
        res = _run_reit(float(noi_value), reported_affo, cap_rate, multiple_value)
        affo_mult_rows.append({"row_value": multiple_value, "cells": [{"value": res["affo_valuation"]["value_per_share"], "error": None}]})
    sensitivity = {
        "nav_cap_rate": {
            "row_parameter": "noi_cap_rate",
            "column_parameter": "basis",
            "row_values": [0.065, 0.07, 0.075],
            "column_values": ["nav_per_share"],
            "cells": nav_cap_rows,
            "format": "one-way sensitivity of NAV per share to cap rate on validated actual NOI",
            "note": "NAV uses validated actual NOI; cap rate does not change AFFO-multiple value.",
        },
        "affo_multiple": {
            "row_parameter": "affo_multiple",
            "column_parameter": "basis",
            "row_values": [10.0, 12.0, 14.0],
            "column_values": ["affo_value_per_share"],
            "cells": affo_mult_rows,
            "format": "one-way sensitivity of AFFO-multiple value per share to multiple",
            "note": "AFFO value treats issuer-reported AFFO as an input; multiple does not change NAV.",
        },
    }
    scenario_results = {}
    for scenario_id, scenario in valuation_assumptions_all["scenarios"].items():
        overlay = scenario.get("generic_overlay", {}) if scenario_id != "base" else {}
        affo_shift = float(overlay.get("affo_shift", 0.0))
        cap_shift = float(overlay.get("cap_rate_shift", 0.0))
        try:
            res = _run_reit(float(noi_value) * (1.0 + affo_shift), reported_affo * (1.0 + affo_shift), cap_rate + cap_shift, affo_multiple)
            scenario_results[scenario_id] = {
                "value_per_share": res["affo_valuation"]["value_per_share"],
                "affo_value_per_share": res["affo_valuation"]["value_per_share"],
                "nav_per_share": res["nav_per_share"],
                "affo_shift": affo_shift,
                "cap_rate_shift": cap_shift,
                "basis": "explicit scenario overlay on AFFO/NOI and cap rate; probabilities unsupported",
            }
        except (ModelValidationError, ValidationError) as exc:
            scenario_results[scenario_id] = {"applicable": False, "refusal_reasons": [str(exc)]}
    scenario_summary = scenario_valuation_summary({sid: data for sid, data in scenario_results.items() if data.get("value_per_share") is not None}, market_price=profile["price"])
    market_cap = profile["market_cap"]
    implied_affo_multiple = market_cap / reported_affo if reported_affo else None
    implied_cap_rate = float(noi_value) / (market_cap + total_debt + leases - cash) if (market_cap + total_debt + leases - cash) > 0 else None
    checks = [
        {
            "name": "affo_vs_reported_input",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": (
                f"Reported AFFO {reported_affo:.3f} is used as an input; implied reconciliation adjustment "
                f"{base['ffo_affo'].get('reconciliation_adjustments', 0.0):.3f} is not independently verified line-by-line"
            ),
        },
        {
            "name": "actual_noi_and_cap_rate_basis",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": "NAV uses validated actual NOI; cap rate remains an explicit assumption without independent cap-rate evidence. Adjusted EBITDA proxy is not used as NOI.",
        },
        {
            "name": "occupancy_and_tenant_concentration",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": "Occupancy, tenant concentration and lease escalator data not acquired.",
        },
    ]
    confidence = valuation_uncertainty_confidence(
        method_results=[base_result],
        scenario_range=scenario_summary["valuation_range"],
        consistency_checks=checks,
        missing_information=ai_validation.get("missing_information", [])
        + profile.get("derived_notes", [])
        + profile.get("claims", {}).get("warnings", [])
        + ["Independent cap-rate evidence, occupancy, tenant concentration and financing terms not acquired"],
        data_completeness=0.6,
    )
    claims = profile["claims"]
    if claims.get("bridge_conditional"):
        confidence["confidence_label"] = "low"
        existing_reasons = list(confidence.get("reasons", []))
        existing_reasons.append("conditional_claim_bridge:" + ",".join(claims.get("unresolved_claims", [])))
        confidence["reasons"] = list(dict.fromkeys(existing_reasons))
    return {
        "company_id": cid,
        "archetype": profile["archetype"],
        "valuation_currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "valuation_status": claims.get("valuation_status", "complete_claims_observed"),
        "claim_bridge_conditional": bool(claims.get("bridge_conditional")),
        "unresolved_claims": claims.get("unresolved_claims", []),
        "price": profile["price"],
        "price_currency": profile["price_currency"],
        "shares": shares,
        "market_cap": market_cap,
        "market_cap_provider": profile["market_cap_provider"],
        "claims": profile["claims"],
        "reit_inputs": reit,
        "reit_leg_contract": reit_leg_contract(reit, actuals, affo_multiple=affo_multiple, cap_rate=cap_rate, claims=profile.get("claims")),
        "domain_signoff_outstanding": True,
        "assumptions": {
            "affo_multiple": affo_multiple,
            "noi_cap_rate": cap_rate,
            "noi_basis": "issuer_reconciled_actual_noi",
            "provenance": "explicit_assumption_anchored_on_reported_AFFO/actual_NOI",
        },
        "ai_validation": ai_validation,
        "methods": [base_result],
        "method_combination": combine_independent_methods([base_result]),
        "base_value_per_share": affo_ps,
        "base_nav_per_share": nav_ps,
        "base_equity_value": base["affo_valuation"]["equity_value"],
        "market_price": profile["price"],
        "base_upside_downside_pct": (affo_ps / profile["price"] - 1.0) * 100.0,
        "nav_upside_downside_pct": (nav_ps / profile["price"] - 1.0) * 100.0,
        "scenarios": scenario_results,
        "scenario_summary": scenario_summary,
        "market_implied": {
            "implied_affo_multiple": implied_affo_multiple,
            "implied_cap_rate": implied_cap_rate,
            "assumed_affo_multiple": affo_multiple,
            "assumed_cap_rate": cap_rate,
            "break_even_affo_multiple": implied_affo_multiple,
            "break_even_cap_rate": implied_cap_rate,
            "note": "Market-implied AFFO multiple = market cap/reported AFFO; implied cap rate = actual NOI/(market cap+debt+leases-cash).",
        },
        "sensitivity": sensitivity,
        "consistency_checks": checks,
        "confidence": confidence,
        "missing_information": ai_validation.get("missing_information", [])
        + profile.get("derived_notes", [])
        + profile.get("claims", {}).get("warnings", [])
        + ["Independent cap-rate evidence, occupancy, tenant concentration, lease escalators, debt maturities/rates and equity issuance plans not acquired."],
        "data_gaps": [
            (
                "REIT real estate depreciation is reported as zero in 10-K FFO reconciliation; AFFO uses reported reconciliation and other adjustments. "
                "NAV uses validated actual NOI with an explicit cap-rate assumption; independent cap-rate evidence absent."
            ),
            "AFFO multiple/cap rate assumptions are explicit and market-implied values are provided for comparison.",
        ],
        "profile_notes": profile.get("notes", ""),
        "derived_notes": profile.get("derived_notes", []),
        "fx_notes": profile.get("fx_notes", []),
    }


def _reit_cap_rate_range(assumptions_fixture: dict) -> tuple[float, float] | None:
    raw = ((assumptions_fixture or {}).get("assumptions") or {}).get("noi_cap_rate_range")
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        try:
            low, high = float(raw[0]), float(raw[1])
        except (TypeError, ValueError):
            return None
        if 0 < low < 0.5 and 0 < high < 0.5 and low != high:
            return (min(low, high), max(low, high))
    return None


def _reit_affo_value(reit: dict, actuals: dict) -> tuple[float, float, float, str, str, float]:
    """Return (actual AFFO, actual FFO, recurring capex, ffo_basis, affo_basis, unexplained adj)."""
    reported_affo = actual_observation(reit, "reported_affo", aliases=("actual_affo", "affo"))
    reported_ffo = actual_observation(reit, "reported_ffo", aliases=("actual_ffo", "ffo"))
    gains = float(reit.get("gains_on_real_estate_sales", 0.0) or 0.0)
    if reported_ffo["is_actual"]:
        ffo, ffo_basis = float(reported_ffo["value"]), "issuer_reported_ffo"
    else:
        _net_obs = actual_observation(reit, "net_income_common")
        net_income = _net_obs["value"] if _net_obs["is_actual"] else None
        if net_income is None:
            _actuals_net_obs = actual_observation(actuals, "net_income")
            net_income = _actuals_net_obs["value"] if _actuals_net_obs["is_actual"] else None
        _dep_obs = actual_observation(reit, "depreciation_amortization", aliases=("other_depreciation",))
        dep = (_dep_obs["value"] if _dep_obs["is_actual"] else 0.0) or 0.0
        ffo, ffo_basis = float(net_income or 0.0) + float(dep) - gains, "net_income_plus_depreciation_less_gains"
    recurring_obs = actual_observation(reit, "recurring_capex")
    recurring = float(recurring_obs["value"]) if recurring_obs["is_actual"] else 0.0
    if reported_affo["is_actual"]:
        affo, affo_basis = float(reported_affo["value"]), "issuer_reported_affo"
    else:
        affo, affo_basis = ffo - recurring, "computed_from_sourced_ffo_less_capex"
    return affo, ffo, recurring, ffo_basis, affo_basis, affo - (ffo - recurring)


def _reit_affo_only_valuation(profile, assumptions_fixture, valuation_assumptions_all, ai_validation, *, affo_multiple, contract) -> dict:
    """REIT result with only the AFFO leg supportable (actual AFFO + sourced multiple)."""
    cid = profile.get("company_id")
    actuals = profile["actuals"]
    reit = profile.get("reit_inputs") or {}
    claims = profile["claims"]
    shares = profile["shares"]
    affo, ffo, recurring, ffo_basis, affo_basis, unexplained = _reit_affo_value(reit, actuals)
    affo_equity = affo * float(affo_multiple)
    affo_ps = affo_equity / shares
    calculations = {
        "model": "reit_nav_affo",
        "currency": profile["valuation_currency"],
        "ffo_affo": {
            "ffo": ffo,
            "affo": affo,
            "adjustments": {"recurring_capex": recurring},
            "ffo_basis": ffo_basis,
            "affo_basis": affo_basis,
            "unexplained_reconciliation_adjustment": unexplained,
            "reconciliation_adjustments": unexplained,
        },
        "affo_per_share": affo / shares,
        "affo_valuation": {"multiple": float(affo_multiple), "equity_value": affo_equity, "value_per_share": affo_ps},
        "nav_per_share": None,
        "legs": {"affo": contract["affo_leg"]["applicable"], "nav": contract["nav_leg"]["applicable"], "nav_missing_inputs": contract["nav_leg"]["missing_inputs"]},
    }
    base_result = {
        "template_id": "reit_nav_affo",
        "template_version": "1.0.0",
        "status": "production",
        "applicable": True,
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "outputs": {"value_per_share": affo_ps, "affo_value_per_share": affo_ps, "nav_per_share": None},
        "calculations": calculations,
        "checks": [],
        "confidence": "low",
        "warnings": [f"NAV leg not supportable (missing: {contract['nav_leg']['missing_inputs']}); AFFO leg only. Guidance values are never used as actual AFFO/NOI."],
        "evidence_ids": reit.get("evidence_ids", []),
    }
    scenario_results = {}
    for scenario_id, scenario in (valuation_assumptions_all or {}).get("scenarios", {}).items():
        overlay = scenario.get("generic_overlay", {}) if scenario_id != "base" else {}
        affo_shift = float(overlay.get("affo_shift", 0.0))
        scenario_results[scenario_id] = {
            "value_per_share": affo * (1.0 + affo_shift) * float(affo_multiple) / shares,
            "affo_value_per_share": affo * (1.0 + affo_shift) * float(affo_multiple) / shares,
            "nav_per_share": None,
            "basis": "AFFO leg only; NAV leg missing",
        }
    filtered = {sid: d for sid, d in scenario_results.items() if d.get("value_per_share") is not None}
    scenario_summary = (
        scenario_valuation_summary(filtered, market_price=profile["price"])
        if filtered
        else {"scenarios": [], "valuation_range": [affo_ps, affo_ps], "unweighted": True, "scenario_count": 0, "market_price": profile["price"]}
    )
    checks = [
        {
            "name": "affo_vs_reported_input",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": f"AFFO basis {affo_basis}; unexplained reconciliation adjustment {unexplained:.3f} is not independently verified line-by-line",
        },
        {
            "name": "nav_leg_missing",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": f"NAV leg missing inputs: {contract['nav_leg']['missing_inputs']}",
        },
    ]
    confidence = valuation_uncertainty_confidence(
        method_results=[base_result],
        scenario_range=scenario_summary["valuation_range"],
        consistency_checks=checks,
        missing_information=list(ai_validation.get("missing_information", [])) + [f"REIT NAV leg missing: {contract['nav_leg']['missing_inputs']}"],
        data_completeness=0.6,
    )
    if claims.get("bridge_conditional"):
        confidence["confidence_label"] = "low"
        confidence["reasons"] = list(dict.fromkeys([*confidence.get("reasons", []), "conditional_claim_bridge:" + ",".join(claims.get("unresolved_claims", []))]))
    return {
        "company_id": cid,
        "archetype": profile["archetype"],
        "valuation_currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "valuation_status": claims.get("valuation_status", "complete_claims_observed"),
        "claim_bridge_conditional": bool(claims.get("bridge_conditional")),
        "unresolved_claims": claims.get("unresolved_claims", []),
        "price": profile["price"],
        "price_currency": profile["price_currency"],
        "shares": shares,
        "market_cap": profile["market_cap"],
        "market_cap_provider": profile["market_cap_provider"],
        "claims": claims,
        "reit_inputs": reit,
        "reit_leg_contract": contract,
        "domain_signoff_outstanding": True,
        "assumptions": {"affo_multiple": float(affo_multiple), "noi_cap_rate": None, "provenance": "actual_affo_leg_only"},
        "ai_validation": ai_validation,
        "methods": [base_result],
        "method_combination": combine_independent_methods([base_result]),
        "base_value_per_share": affo_ps,
        "base_nav_per_share": None,
        "base_equity_value": affo_equity,
        "market_price": profile["price"],
        "base_upside_downside_pct": (affo_ps / profile["price"] - 1.0) * 100.0 if profile.get("price") else None,
        "nav_upside_downside_pct": None,
        "scenarios": scenario_results,
        "scenario_summary": scenario_summary,
        "market_implied": {"implied_affo_multiple": profile["market_cap"] / affo if affo else None, "assumed_affo_multiple": float(affo_multiple)},
        "sensitivity": {
            "affo_multiple": {
                "row_parameter": "affo_multiple",
                "column_parameter": "basis",
                "row_values": [10.0, 12.0, 14.0],
                "column_values": ["affo_value_per_share"],
                "cells": [{"row_value": m, "cells": [{"value": affo * m / shares, "error": None}]} for m in (10.0, 12.0, 14.0)],
                "format": "one-way sensitivity of AFFO-multiple value per share to multiple",
            }
        },
        "consistency_checks": checks,
        "confidence": confidence,
        "missing_information": list(ai_validation.get("missing_information", [])) + [f"REIT NAV leg missing: {contract['nav_leg']['missing_inputs']}"],
        "data_gaps": ["AFFO leg only; NAV leg not supportable with actual NOI and sourced cap rate."],
        "profile_notes": profile.get("notes", ""),
        "derived_notes": profile.get("derived_notes", []),
        "fx_notes": profile.get("fx_notes", []),
    }


def _reit_nav_range_only_valuation(profile, assumptions_fixture, valuation_assumptions_all, ai_validation, *, cap_rate, cap_range, contract) -> dict:
    """REIT result with only a defensible NAV range (actual NOI + cap rate[s]); no point estimate."""
    cid = profile.get("company_id")
    reit = profile.get("reit_inputs") or {}
    claims = profile["claims"]
    shares = profile["shares"]
    noi = float(contract["nav_leg"]["actual_noi"]["value"])
    caps = list(cap_range) if cap_range else [float(cap_rate)]
    cash = float(claims["excess_cash"])
    total_debt = float(claims["total_debt"])
    leases = float(claims["leases"])
    minority = float(claims.get("minority_interest", 0.0) or 0.0)
    other_assets = float(reit.get("other_assets", 0.0) or 0.0)

    def _nav_ps(cap: float) -> float:
        return (noi / cap + cash + other_assets - total_debt - leases - minority) / shares

    range_ps = [min(_nav_ps(c) for c in caps), max(_nav_ps(c) for c in caps)]
    primary = reit_nav_affo(
        property_segments=[{"name": "Actual NOI (issuer-reconciled)", "noi": noi, "cap_rate": caps[0]}],
        cash=cash,
        other_assets=other_assets,
        total_debt=total_debt,
        leases=leases,
        minority_interest=minority,
        shares=shares,
        currency=profile["valuation_currency"],
    )
    calculations = {
        **primary,
        "actual_noi": noi,
        "noi_basis": "actual_noi",
        "nav_range_scenarios": [{"cap_rate": c, "nav_per_share": _nav_ps(c)} for c in caps],
        "legs": {"affo": contract["affo_leg"]["applicable"], "nav": True, "affo_missing_inputs": contract["affo_leg"]["missing_inputs"]},
    }
    base_result = {
        "template_id": "reit_nav_affo",
        "template_version": "1.0.0",
        "status": "production",
        "applicable": True,
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "outputs": {"value_range_per_share": range_ps, "nav_range_per_share": range_ps},
        "calculations": calculations,
        "checks": [],
        "confidence": "low",
        "warnings": [f"AFFO leg not supportable (missing: {contract['affo_leg']['missing_inputs']}); NAV range only, no point estimate is published from this leg."],
        "evidence_ids": reit.get("evidence_ids", []),
    }
    checks = [
        {"name": "actual_noi_basis", "status": "passed", "passed": True, "severity": "info", "message": "NAV uses issuer-reconciled actual NOI (guidance/Adjusted-EBITDA proxy not used)"},
        {"name": "affo_leg_missing", "status": "warning", "passed": False, "severity": "warning", "message": f"AFFO leg missing inputs: {contract['affo_leg']['missing_inputs']}"},
        {"name": "domain_signoff_outstanding", "status": "warning", "passed": False, "severity": "warning", "message": "REIT AFFO adjustments, comparable cap rates and NOI scope require independent domain sign-off before authoritative publication"},
    ]
    scenario_summary = {
        "scenarios": [{"scenario_id": "base", "value_per_share": None, "value_range_per_share": range_ps}],
        "valuation_range": range_ps,
        "upside_from_base": None,
        "downside_from_base": None,
        "weighted_value": None,
        "probabilities_used": False,
        "probability_basis": "unsupported_probabilities_presented_unweighted",
        "unweighted": True,
        "scenario_count": 1,
        "market_price": profile.get("price"),
        "base_upside_pct": None,
        "note": "NAV-only range; no NAV point estimate is asserted (range endpoints use the supplied cap rate(s)).",
    }
    confidence = valuation_uncertainty_confidence(
        method_results=[base_result],
        scenario_range=range_ps,
        consistency_checks=checks,
        missing_information=list(ai_validation.get("missing_information", [])) + [f"REIT AFFO leg missing: {contract['affo_leg']['missing_inputs']}"],
        data_completeness=0.5,
    )
    confidence["confidence_label"] = "low"
    confidence["reasons"] = list(dict.fromkeys([*confidence.get("reasons", []), "nav_only_range_no_point_estimate", "domain_signoff_outstanding"]))
    denom = profile["market_cap"] + total_debt + leases - cash
    return {
        "company_id": cid,
        "archetype": profile["archetype"],
        "valuation_currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "valuation_status": claims.get("valuation_status", "complete_claims_observed"),
        "claim_bridge_conditional": bool(claims.get("bridge_conditional")),
        "unresolved_claims": claims.get("unresolved_claims", []),
        "price": profile["price"],
        "price_currency": profile["price_currency"],
        "shares": shares,
        "market_cap": profile["market_cap"],
        "market_cap_provider": profile["market_cap_provider"],
        "claims": claims,
        "reit_inputs": reit,
        "reit_leg_contract": contract,
        "domain_signoff_outstanding": True,
        "nav_only_range": True,
        "value_range_per_share": range_ps,
        "assumptions": {"affo_multiple": None, "noi_cap_rate": cap_rate, "noi_cap_rate_range": list(cap_range) if cap_range else None, "provenance": "actual_noi_range_only"},
        "ai_validation": ai_validation,
        "methods": [base_result],
        "method_combination": combine_independent_methods([base_result]),
        "base_value_per_share": None,
        "base_nav_per_share": None,
        "base_equity_value": None,
        "market_price": profile["price"],
        "base_upside_downside_pct": None,
        "nav_upside_downside_pct": None,
        "scenarios": {"base": {"value_range_per_share": range_ps, "applicable": True, "basis": "NAV range only; no point estimate"}},
        "scenario_summary": scenario_summary,
        "market_implied": {"implied_cap_rate": noi / denom if denom > 0 else None, "assumed_cap_rate": cap_rate, "assumed_cap_rate_range": list(cap_range) if cap_range else None},
        "sensitivity": {
            "nav_cap_rate": {
                "row_parameter": "noi_cap_rate",
                "column_parameter": "basis",
                "row_values": caps,
                "column_values": ["nav_per_share"],
                "cells": [{"row_value": c, "cells": [{"value": _nav_ps(c), "error": None}]} for c in caps],
                "format": "NAV per share at each supplied cap rate (range endpoints)",
            }
        },
        "consistency_checks": checks,
        "confidence": confidence,
        "missing_information": list(ai_validation.get("missing_information", [])) + [f"REIT AFFO leg missing: {contract['affo_leg']['missing_inputs']}"],
        "data_gaps": ["NAV range only; no actual AFFO leg supportable."],
        "profile_notes": profile.get("notes", ""),
        "derived_notes": profile.get("derived_notes", []),
        "fx_notes": profile.get("fx_notes", []),
    }


def run_reit_valuation(
    profile: dict,
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    ai_validation: dict,
) -> dict:
    """Value a REIT by independent AFFO/NAV legs under the WP3 actual-evidence contract.

    Both legs supportable with compatible period/scope -> full result using
    validated actual NOI in the existing ``reit_nav_affo`` calculator (never
    an Adjusted EBITDA proxy). AFFO leg only (incl. proxy-only NOI) -> AFFO
    point value with NAV named missing. Defensible NAV only (actual NOI) ->
    range only with no point estimate. Neither leg -> named-input refusal
    raised as ``ValidationError`` (direct-call compatibility; ``value_company``
    converts it to a typed refusal). Guidance AFFO/FFO/NOI/recurring-capex
    never satisfies a leg.
    """
    cid = profile.get("company_id")
    actuals = profile["actuals"]
    reit = profile.get("reit_inputs") or {}
    affo_multiple = _first_assumption_value(assumptions_fixture, "affo_multiple")
    cap_rate = _first_assumption_value(assumptions_fixture, "noi_cap_rate")
    cap_range = _reit_cap_rate_range(assumptions_fixture)
    claims = profile.get("claims") or {}
    contract = reit_leg_contract(reit, actuals, affo_multiple=affo_multiple, cap_rate=cap_rate, cap_rate_range=cap_range, claims=claims)
    affo_ok = contract["affo_leg"]["applicable"]
    nav_defensible = contract["nav_leg"]["applicable"]
    if affo_ok and nav_defensible and contract.get("cross_leg_compatible", True):
        return _run_reit_valuation_full(
            profile,
            assumptions_fixture,
            valuation_assumptions_all,
            ai_validation,
            noi_value=float(contract["nav_leg"]["actual_noi"]["value"]),
        )
    if affo_ok:
        return _reit_affo_only_valuation(profile, assumptions_fixture, valuation_assumptions_all, ai_validation, affo_multiple=affo_multiple, contract=contract)
    if nav_defensible:
        return _reit_nav_range_only_valuation(profile, assumptions_fixture, valuation_assumptions_all, ai_validation, cap_rate=cap_rate, cap_range=cap_range, contract=contract)
    invalid_assumptions = []
    if affo_multiple is None or not math.isfinite(affo_multiple) or affo_multiple <= 0 or affo_multiple > 60:
        invalid_assumptions.append("affo_multiple")
    if (cap_rate is None or not math.isfinite(cap_rate) or cap_rate <= 0 or cap_rate >= 0.5) and cap_range is None:
        invalid_assumptions.append("noi_cap_rate")
    if invalid_assumptions:
        raise ValidationError(
            f"{cid}: REIT valuation is missing/unresolved named assumptions: {', '.join(invalid_assumptions)} (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))"
        )
    if not contract["affo_leg"]["reported_ffo"]["is_actual"]:
        if not contract["affo_leg"]["net_income"]["present"]:
            raise ValidationError(f"{cid}: REIT FFO requires reported FFO or real-estate depreciation; net_income_common is missing")
        dep_obs = contract["affo_leg"]["depreciation_amortization"]
        if not dep_obs["present"] or (dep_obs["value"] or 0.0) <= 0:
            raise ValidationError(f"{cid}: REIT FFO requires reported FFO or real-estate depreciation; refusing FFO == net income assumption")
    if not contract["affo_leg"]["reported_affo"]["is_actual"] and not contract["affo_leg"]["recurring_capex"]["is_actual"]:
        raise ValidationError(f"{cid}: REIT AFFO derived from FFO requires sourced recurring/maintenance capex; supply the issuer's AFFO reconciliation or recurring capex (or run NAV-only)")
    raise ValidationError(
        f"{cid}: REIT valuation is missing/unresolved named assumptions: {', '.join(contract['missing_inputs'])} "
        "(actual AFFO/NOI required; guidance values are not actual evidence)"
    )


def _specialized_refusal(cid, template_id: str, missing: list[str], inputs: dict) -> dict:
    """Explicit refusal result for a specialized template lacking essential inputs.

    Never fabricate the missing inputs; surface exactly what is needed so the
    caller's acquisition loop can try to obtain them.
    """
    return {
        "template_id": template_id,
        "template_version": "1.0.0",
        "status": "refused",
        "applicable": False,
        "refused": True,
        "refusal_reason": f"template_refused:{template_id}:missing_inputs:" + ",".join(missing),
        "missing_inputs": missing,
        "currency": inputs.get("currency"),
        # Contract-compatible keys so the orchestrator aggregates without crashing.
        "base_value_per_share": None,
        "base_upside_downside_pct": None,
        "base_equity_value": None,
        "outputs": {},
        "methods": [],
        "method_combination": {"methods_used": [], "note": "specialized template refused; no arbitrary default substituted"},
        "scenarios": {},
        "calculations": {},
        "checks": [],
        "confidence": "n/a",
        "warnings": [f"specialized valuation refused: missing essential inputs {missing}; supply sourced values via profile['specialized_inputs']"],
        "evidence_ids": [],
    }


def _run_specialized_if_applicable(  # pylint: disable=too-many-arguments
    profile: dict, tags: set, cost_cap: dict, assumptions_fixture: dict, valuation_assumptions_all: dict, ai_validation: dict, *, family: str | None = None
) -> dict | None:
    """Route insurer / commodity / regulated-utility / high-growth archetypes.

    Returns ``None`` when the archetype is not specialized (caller falls through to
    the operating DCF). When specialized but essential inputs are missing, returns
    an explicit refusal — never an operating fallback silently substituting data.
    """
    cid = profile.get("company_id")
    inputs = dict(profile.get("specialized_inputs") or {})
    inputs.setdefault("shares", profile.get("shares"))
    inputs.setdefault("currency", profile.get("valuation_currency"))
    cost_cap = cost_cap or {}
    assumptions = (assumptions_fixture or {}).get("assumptions", {})

    def _is(kind: str, tagset: set) -> bool:
        return (family == kind) or bool(tags & tagset)

    if _is("insurer", {"insurer", "insurance", "property/casualty insurer", "life insurer", "reinsurance"}):
        required = ["book_value_common_equity", "normalized_roe", "growth"]
        missing = [k for k in required if inputs.get(k) is None]
        coe = cost_cap.get("cost_of_equity")
        if coe is None:
            missing.append("cost_of_equity")
        if missing:
            return _specialized_refusal(cid, "insurer_valuation", missing, inputs)
        result = insurer_valuation(
            book_value_common_equity=float(inputs["book_value_common_equity"]),
            shares=float(inputs["shares"]),
            normalized_roe=float(inputs["normalized_roe"]),
            cost_of_equity=float(coe),
            growth=float(inputs["growth"]),
            combined_ratio=inputs.get("combined_ratio"),
            reserve_development_ratio=inputs.get("reserve_development_ratio"),
            solvency_ratio=inputs.get("solvency_ratio"),
            currency=inputs.get("currency") or "USD",
        )
        return _wrap_specialized("insurer_valuation", result, profile)

    if _is("commodity", {"commodity producer", "oil and gas upstream", "mining", "commodity"}):
        required = ["normalized_volume", "normalized_price", "normalized_unit_cost", "royalty_rate", "sustaining_capex", "tax_rate"]
        missing = [k for k in required if inputs.get(k) is None]
        if cost_cap.get("wacc") is None:
            missing.append("discount_rate")
        if missing:
            return _specialized_refusal(cid, "commodity_normalized_cycle", missing, inputs)
        # The calculator reads ``net_debt``; supply it explicitly so enterprise value
        # is not silently reported as equity value when net debt is non-zero.
        net_debt_claims = {"net_debt": float(profile["claims"]["total_debt"]) - float(profile["claims"].get("excess_cash", 0.0) or 0.0)}
        result = commodity_normalized_cycle(
            normalized_volume=float(inputs["normalized_volume"]),
            normalized_price=float(inputs["normalized_price"]),
            normalized_unit_cost=float(inputs["normalized_unit_cost"]),
            royalty_rate=float(inputs["royalty_rate"]),
            sustaining_capex=float(inputs["sustaining_capex"]),
            tax_rate=float(inputs["tax_rate"]),
            discount_rate=float(cost_cap["wacc"]),
            horizon=int(inputs.get("horizon", 5)),
            net_debt_claims=net_debt_claims,
            shares=float(inputs["shares"]),
            currency=inputs.get("currency") or "USD",
        )
        return _wrap_specialized("commodity_normalized_cycle", result, profile)

    if _is("utility", {"regulated utility", "utility", "water/gas/electric network"}):
        required = ["rab_opening", "capex_path", "depreciation_path", "allowed_return", "regulatory_lag_years", "disallowance_rate", "opex", "tax_rate"]
        missing = [k for k in required if inputs.get(k) is None]
        if cost_cap.get("wacc") is None:
            missing.append("wacc")
        if missing:
            return _specialized_refusal(cid, "regulated_utility_valuation", missing, inputs)
        result = regulated_utility_valuation(
            rab_opening=float(inputs["rab_opening"]),
            capex_path=[float(x) for x in inputs["capex_path"]],
            depreciation_path=[float(x) for x in inputs["depreciation_path"]],
            allowed_return=float(inputs["allowed_return"]),
            regulatory_lag_years=int(inputs["regulatory_lag_years"]),
            disallowance_rate=float(inputs["disallowance_rate"]),
            opex=float(inputs["opex"]),
            tax_rate=float(inputs["tax_rate"]),
            wacc=float(cost_cap["wacc"]),
            terminal_growth=float(inputs.get("terminal_growth", assumptions.get("terminal_growth") or 0.02)),
            net_debt=float(profile["claims"]["total_debt"] - profile["claims"].get("excess_cash", 0.0)),
            shares=float(inputs["shares"]),
            currency=inputs.get("currency") or "USD",
        )
        return _wrap_specialized("regulated_utility_valuation", result, profile)
    return None


def _wp3_diagnostic_envelope(profile: dict, template_id: str, result: dict, *, value_per_share, equity_value=None) -> dict:
    """Wrap a WP3 specialized result as diagnostic-only (never authoritative pre-sign-off)."""
    method = {
        "template_id": template_id,
        "template_version": "1.0.0",
        "status": "diagnostic_pending_domain_signoff",
        "applicable": True,
        "currency": profile.get("valuation_currency"),
        "unit": profile.get("unit"),
        "outputs": {"value_per_share": value_per_share, **(result.get("outputs") or {})},
        "calculations": result,
        "checks": result.get("checks", []),
        "confidence": "low",
        "warnings": ["diagnostic_pending_domain_signoff: independent domain review outstanding; not authoritative for publication or allocation"],
        "evidence_ids": result.get("evidence_ids", []),
    }
    return {
        "template_id": template_id,
        "template_version": "1.0.0",
        "status": "diagnostic_pending_domain_signoff",
        "applicable": True,
        "authoritative": False,
        "diagnostic_only": True,
        "domain_signoff_outstanding": True,
        "archetype": profile.get("archetype"),
        "canonical_archetype": profile_canonical_archetype(profile),
        "currency": profile.get("valuation_currency"),
        "unit": profile.get("unit"),
        "base_value_per_share": value_per_share,
        "base_equity_value": equity_value,
        "outputs": {"value_per_share": value_per_share, **(result.get("outputs") or {})},
        "methods": [method],
        "method_combination": {"methods_used": [template_id], "note": "WP3 diagnostic specialized template; domain sign-off outstanding"},
        "scenarios": {},
        "calculations": result,
        "checks": result.get("checks", []),
        "confidence": "low",
        "warnings": method["warnings"],
        "evidence_ids": result.get("evidence_ids", []),
        "missing_inputs": result.get("missing_inputs", []),
        "missing_information": result.get("missing_inputs", []),
    }


def _wp3_typed_refusal(cid, template_id: str, missing: list[str], inputs: dict, *, detail: str | None = None, extra: dict | None = None) -> dict:
    refusal = _specialized_refusal(cid, template_id, missing, inputs)
    refusal.update({"authoritative": False, "diagnostic_only": True, "domain_signoff_outstanding": True})
    if detail:
        refusal["refusal_detail"] = detail
    if extra:
        refusal.update(extra)
    return refusal


def _run_managed_care_valuation(profile: dict, cost_cap: dict, assumptions_fixture: dict, ai_validation: dict) -> dict:
    """Managed-care route (WP3): reconciled segment scopes only, never P&C P/B.

    Required contract (typed missing fields when absent): scoped
    underwriting+services ``segments`` with book values,
    ``consolidated_book_value_common_equity``, explicit ``eliminations`` and
    explicit ``regulated_capital``. No consolidated book/ROE substitute is
    derived from actuals. Without segment equity values the result is a
    reconciliation-only diagnostic with no point value.
    """
    cid = profile.get("company_id")
    inputs = {**(profile.get("managed_care_inputs") or {}), **dict(profile.get("specialized_inputs") or {})}
    missing: list[str] = []
    segments = inputs.get("segments")
    if not segments:
        missing.append("segments")
    if inputs.get("consolidated_book_value_common_equity") is None:
        missing.append("consolidated_book_value_common_equity")
    if inputs.get("eliminations") is None:
        missing.append("eliminations")
    if inputs.get("regulated_capital") is None:
        missing.append("regulated_capital")
    if missing:
        refusal = _wp3_typed_refusal(cid, "managed_care_valuation", missing, inputs)
        refusal["exposed_optional_inputs"] = ["medical_loss_ratio", "segment_equity_values"]
        return refusal
    try:
        result = managed_care_valuation(
            segments=list(segments),
            consolidated_book_value_common_equity=float(inputs["consolidated_book_value_common_equity"]),
            eliminations=inputs.get("eliminations"),
            regulated_capital=inputs.get("regulated_capital"),
            medical_loss_ratio=inputs.get("medical_loss_ratio"),
            shares=inputs.get("shares", profile.get("shares")),
            currency=inputs.get("currency") or profile.get("valuation_currency") or "USD",
        )
    except ModelValidationError as exc:
        message = str(exc)
        if "segment_reconciliation_failed" in message or "does not reconcile" in message:
            typed_missing = ["segment_reconciliation_to_consolidated_book_equity"]
        elif "segment kinds incomplete" in message:
            typed_missing = [f"segments.{kind}" for kind in ("underwriting", "services") if kind in message]
        elif "local_net_claims" in message:
            typed_missing = ["segment_local_net_claims_bridge"]
        elif "regulated_capital" in message:
            typed_missing = ["regulated_capital"]
        elif "eliminations" in message:
            typed_missing = ["eliminations"]
        else:
            typed_missing = ["managed_care_segment_inputs"]
        return _wp3_typed_refusal(cid, "managed_care_valuation", typed_missing, inputs, detail=message)
    envelope = _wp3_diagnostic_envelope(profile, "managed_care_valuation", result, value_per_share=result["value_per_share"], equity_value=result["equity_value"])
    envelope["reconciliation_only"] = not result["all_segments_valued"]
    return envelope

_PARENT_BRIDGE_KEYS = ("parent_debt", "leases", "minority_claims", "other_claims", "corporate_cost_capitalized", "tax_leakage", "excess_cash", "nonoperating_assets")


def _run_mixed_holding_valuation(profile: dict, ai_validation: dict) -> dict:
    """Mixed-holding route (WP3): genuinely valued parts + explicit parent bridge.

    Incomplete parts produce a typed refusal naming each missing part field;
    there is no insurer or generic-DCF fallback. Subsidiary debt already
    reflected in equity-basis parts is never deducted again at the parent
    level: ``parent_debt`` must be parent-only debt.
    """
    cid = profile.get("company_id")
    inputs = {**(profile.get("holding_inputs") or {}), **dict(profile.get("specialized_inputs") or {})}
    segmentation = profile.get("segmentation") if isinstance(profile.get("segmentation"), dict) else {}
    parts_src = inputs.get("parts")
    if not parts_src and segmentation.get("valued_parts"):
        parts_src = segmentation.get("valued_parts")
    bridge = inputs.get("parent_bridge") if isinstance(inputs.get("parent_bridge"), dict) else None
    missing: list[str] = []
    risks: list[str] = []
    parts_detail: list[dict] = []
    normalized: list[dict] = []
    seen: set[str] = set()
    if not parts_src:
        missing.append("valued_parts")
        for entry in segmentation.get("missing_parts") or []:
            parts_detail.append({"name": entry.get("name"), "missing": list(entry.get("missing") or ["value", "basis", "ownership", "method"])})
            for field in entry.get("missing") or ["value", "basis", "ownership", "method"]:
                missing.append(f"valued_parts.{entry.get('name')}.{field}")
    for part in parts_src or []:
        if not isinstance(part, dict):
            missing.append("valued_parts")
            continue
        name = str(part.get("name") or "").strip()
        part_missing: list[str] = []
        if not name:
            part_missing.append("name")
            name = "<unnamed>"
        if name in seen:
            part_missing.append("duplicate")
        seen.add(name)
        value = None
        try:
            value = float(part.get("value"))
            if not math.isfinite(value):
                value = None
        except (TypeError, ValueError):
            value = None
        if value is None:
            part_missing.append("value")
        basis = str(part.get("basis") or "")
        if basis not in {"enterprise_value", "equity_value"}:
            part_missing.append("basis")
        ownership = None
        try:
            ownership = float(part.get("ownership"))
            if not math.isfinite(ownership) or not 0 < ownership <= 1:
                ownership = None
        except (TypeError, ValueError):
            ownership = None
        if ownership is None:
            part_missing.append("ownership")
        if not str(part.get("method") or "").strip():
            part_missing.append("method")
        if basis == "equity_value" and part.get("subsidiary_debt_reflected") is not True and part.get("debt_reflected") is not True:
            part_missing.append("subsidiary_debt_reflected")
        if basis == "enterprise_value":
            # EV becomes equity only after an explicit local net-claims bridge.
            local_bridge = part.get("local_net_claims")
            if not isinstance(local_bridge, dict):
                part_missing.append("local_net_claims")
            else:
                for _key in ("excess_cash", "total_debt", "leases", "minority_interest"):
                    if local_bridge.get(_key) is None:
                        part_missing.append(f"local_net_claims.{_key}")
        if part.get("also_included_in_nonoperating_assets"):
            part_missing.append("also_included_in_nonoperating_assets")
            risks.append(f"part {name} also included in nonoperating assets/investments")
        parts_detail.append({"name": name, "missing": part_missing})
        missing.extend(f"parts.{name}.{field}" for field in part_missing)
        if not part_missing:
            normalized.append({
                "name": name,
                "basis": basis,
                "value": float(value),
                "ownership": float(ownership),
                "method": part.get("method"),
                "source": part.get("source"),
                "subsidiary_debt_reflected": part.get("subsidiary_debt_reflected", part.get("debt_reflected")),
                "kind": part.get("kind"),
                "local_net_claims": part.get("local_net_claims"),
            })
    eliminations = inputs.get("eliminations") or []
    eliminations_total = 0.0
    for elim in eliminations:
        try:
            amount = float((elim or {}).get("amount"))
            if not math.isfinite(amount) or amount < 0:
                raise ValueError
            eliminations_total += amount
        except (TypeError, ValueError, AttributeError):
            missing.append("eliminations.amount")
    if bridge is None:
        missing.append("parent_bridge")
        missing.extend(f"parent_bridge.{key}" for key in _PARENT_BRIDGE_KEYS)
    else:
        for key in _PARENT_BRIDGE_KEYS:
            if bridge.get(key) is None:
                missing.append(f"parent_bridge.{key}")
        parent_debt = bridge.get("parent_debt")
        try:
            parent_debt_value = float(parent_debt) if parent_debt is not None else None
        except (TypeError, ValueError):
            parent_debt_value = None
            missing.append("parent_bridge.parent_debt")
        basis_declared = str(bridge.get("parent_debt_basis") or "")
        has_equity_parts = any(str(p.get("basis") or "") == "equity_value" for p in (parts_src or []) if isinstance(p, dict))
        if basis_declared.lower() == "consolidated":
            risks.append("parent_debt_basis=consolidated would double-count subsidiary debt already reflected in equity-basis parts")
            if has_equity_parts or (parent_debt_value or 0) > 0:
                missing.append("parent_bridge.parent_debt_basis_parent_only_required")
        elif basis_declared.lower() not in {"parent_only", "parent"} and ((parent_debt_value or 0) > 0 or has_equity_parts):
            missing.append("parent_bridge.parent_debt_basis")
        nonoperating = bridge.get("nonoperating_assets")
        try:
            nonoperating_value = float(nonoperating) if nonoperating is not None else 0.0
        except (TypeError, ValueError):
            nonoperating_value = 0.0
        if nonoperating_value > 0:
            for part in parts_src or []:
                if isinstance(part, dict) and str(part.get("kind") or "").lower() == "investment_portfolio" and part.get("disjoint_from_nonoperating_assets") is not True:
                    pname = str(part.get("name") or "<unnamed>")
                    missing.append(f"parts.{pname}.nonoperating_assets_overlap_unresolved")
                    risks.append(f"investment portfolio part {pname} may overlap nonoperating_assets/investments bridge line")
    if missing:
        refusal = _wp3_typed_refusal(
            cid,
            "sum_of_the_parts",
            list(dict.fromkeys(missing)),
            inputs,
            extra={"missing_parts": parts_detail, "double_count_risks": risks, "eliminations_total": eliminations_total},
        )
        return refusal
    try:
        result = sum_of_the_parts(
            parts=normalized,
            currency=profile.get("valuation_currency") or "USD",
            shares_or_units=float(profile["shares"]),
            excess_cash=float(bridge["excess_cash"]),
            nonoperating_assets=float(bridge["nonoperating_assets"]),
            parent_debt=float(bridge["parent_debt"]),
            leases=float(bridge["leases"]),
            minority_claims=float(bridge["minority_claims"]),
            other_claims=float(bridge["other_claims"]) + eliminations_total,
            corporate_cost_capitalized=float(bridge["corporate_cost_capitalized"]),
            tax_leakage=float(bridge["tax_leakage"]),
            parent_debt_basis=bridge.get("parent_debt_basis"),
        )
    except ModelValidationError as exc:
        return _wp3_typed_refusal(cid, "sum_of_the_parts", ["sum_of_the_parts_inputs"], inputs, detail=str(exc), extra={"double_count_risks": risks})
    result = {**result, "eliminations": {"items": eliminations, "total_deducted_once": eliminations_total}}
    return _wp3_diagnostic_envelope(profile, "sum_of_the_parts", result, value_per_share=result["value_per_share"], equity_value=result["equity_value"])


def _wrap_specialized(template_id: str, result: dict, profile: dict) -> dict:
    """Wrap a raw specialized calculator result in the orchestrator valuation envelope."""
    from .library import build_template_registry

    try:
        status = build_template_registry().get(template_id).spec.status
    except (ValidationError, KeyError):
        status = "production"
    value_per_share = result.get("value_per_share", result.get("outputs", {}).get("value_per_share"))
    method = {
        "template_id": template_id,
        "template_version": "1.0.0",
        "status": status,
        "applicable": True,
        "currency": profile.get("valuation_currency"),
        "unit": profile.get("unit"),
        "outputs": {"value_per_share": value_per_share, **(result.get("outputs") or {})},
        "calculations": result,
        "checks": result.get("checks", []),
        "confidence": result.get("confidence", "medium"),
        "warnings": result.get("warnings", []),
        "evidence_ids": result.get("evidence_ids", []),
    }
    return {
        "template_id": template_id,
        "template_version": "1.0.0",
        # Never upgrade an experimental template to production.
        "status": status,
        "applicable": True,
        "archetype": profile.get("archetype"),
        "currency": profile.get("valuation_currency"),
        "unit": profile.get("unit"),
        "base_value_per_share": value_per_share,
        "outputs": {"value_per_share": value_per_share, **(result.get("outputs") or {})},
        "methods": [method],
        "method_combination": {"methods_used": [template_id], "note": "single specialized template"},
        "scenarios": {},
        "calculations": result,
        "checks": result.get("checks", []),
        "confidence": result.get("confidence", "medium"),
        "warnings": result.get("warnings", []),
        "evidence_ids": result.get("evidence_ids", []),
    }


def _methodology_audit(result: dict, *, family: str, profile: dict, selected_template: str) -> dict:
    """Expose selected vs executed methodology and named input availability for every result."""
    executed_methods = [str(item.get("template_id")) for item in (result.get("methods") or []) if isinstance(item, dict) and item.get("template_id")]
    refused = bool(result.get("refused") or result.get("valuation_status") == "refused")
    executed_template = str(result.get("template_id") or (executed_methods[0] if executed_methods else selected_template))
    if refused and not executed_methods:
        executed_template = selected_template
    required_inputs: list[str] = []
    try:
        from .library import build_template_registry  # pylint: disable=import-outside-toplevel

        spec = build_template_registry().get(selected_template).spec
        required_inputs = list(spec.required_inputs or [])
    except (ValidationError, KeyError, AttributeError, TypeError):
        required_inputs = list(_WP3_FALLBACK_REQUIRED_INPUTS.get(selected_template, []))
    missing_inputs = list(result.get("missing_inputs") or [])
    if not missing_inputs and result.get("refused") and result.get("refusal_reason"):
        reason_text = str(result.get("refusal_reason"))
        if "missing_inputs:" in reason_text:
            missing_inputs = [part for part in reason_text.split("missing_inputs:", 1)[1].split(",") if part]
        elif "missing/unresolved named assumptions:" in reason_text:
            missing_inputs = [part.strip() for part in reason_text.split("missing/unresolved named assumptions:", 1)[1].split(",") if part.strip()]
    available_inputs = [item for item in required_inputs if item not in missing_inputs]
    audit = {
        "canonical_family": family,
        "selected_methodology": selected_template,
        "executed_methodology": executed_template,
        "selected_equals_executed": bool(selected_template == executed_template or selected_template in executed_methods),
        "selection_reason": (
            f"canonical economic family '{family}' routes to specialized template '{selected_template}'"
            if family != "operating"
            else "canonical economic family 'operating' routes to consolidated FCFF DCF"
        ),
        "required_inputs": required_inputs,
        "available_inputs": available_inputs,
        "missing_inputs": missing_inputs,
        "calculation_status": "refused_missing_inputs" if refused else ("computed_with_warnings" if result.get("warnings") else "computed"),
        "defensible_fallback": None if not refused else "none: a missing named input produces an explicit refusal rather than a silent conventional DCF substitution",
        "executed_methods": executed_methods,
    }
    return audit


_SPECIALIZED_TEMPLATE_BY_FAMILY = {
    "bank": "bank_residual_income",
    "reit": "reit_nav_affo",
    "insurer": "insurer_valuation",
    "commodity": "commodity_normalized_cycle",
    "utility": "regulated_utility_valuation",
    "managed_care": "managed_care_valuation",
    "mixed_holding": "sum_of_the_parts",
}

# WP3 templates not (yet) in the registry library: explicit required-input contracts.
_WP3_FALLBACK_REQUIRED_INPUTS = {
    "managed_care_valuation": ["segments", "consolidated_book_value_common_equity", "eliminations", "regulated_capital"],
    "sum_of_the_parts": ["parts", "shares_or_units", "parent_bridge"],
}


def methodology_audit_for(profile: dict, result: dict) -> dict:
    """Build the dispatch audit for any valuation result (including refusal envelopes)."""
    family = resolve_valuation_family(profile)
    selected = _SPECIALIZED_TEMPLATE_BY_FAMILY.get(family, "consolidated_fcff_dcf")
    return _methodology_audit(result, family=family, profile=profile, selected_template=selected)


def value_company(
    profile: dict,
    cost_cap: dict,
    *,
    base_assumptions: list[dict] | None = None,
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    evidence_by_id: dict | None = None,
    peer_metrics: dict | None = None,
    ai_validation: dict | None = None,
    horizon: int = 5,
    dependency_schedule_provider: Callable[[str, str, int], tuple[dict | None, dict]] | None = None,
) -> dict:
    """Dispatch valuation by economic archetype and verified inputs, never by company identifier."""
    archetype = str(profile.get("archetype", "operating company")).strip()
    evidence_by_id = evidence_by_id or {}
    peer_metrics = peer_metrics or {"metrics": {}}
    ai_validation = ai_validation or {"accepted": [], "rejected": [], "warnings": [], "missing_information": [], "scenario_differences": {}, "forecasting_requirements": []}
    # Canonical-first family resolution (WP3): a taxonomy-valid canonical
    # archetype on the profile determines routing independently of free-text
    # descriptions/tags; free-text matching is fallback only. Shared with the
    # orchestrator via archetypes.resolve_valuation_family.
    family = resolve_valuation_family(profile)

    def _audited(result: dict) -> dict:
        result = dict(result)
        result["methodology_audit"] = methodology_audit_for(profile, result)
        return result

    def _typed_refusal_from_error(template_id: str, exc: Exception, inputs: dict) -> dict:
        message = str(exc)
        missing: list[str] = []
        if "missing/unresolved named assumptions:" in message:
            suffix = message.split("missing/unresolved named assumptions:", 1)[1].split(" (", 1)[0]
            missing = [part.strip() for part in suffix.split(",") if part.strip()]
        refusal = _specialized_refusal(profile.get("company_id"), template_id, missing or [f"{template_id}_inputs"], inputs)
        refusal["refusal_detail"] = message
        return refusal

    if family == "bank":
        bank_missing: list[str] = []
        if (profile.get("actuals") or {}).get("stockholders_equity") is None:
            bank_missing.append("book_value_common_equity")
        bank_assumptions = (assumptions_fixture or {}).get("assumptions", {})
        for _metric in ("roe_path", "terminal_roe", "terminal_growth"):
            if _metric not in bank_assumptions or bank_assumptions.get(_metric) in (None, [], ()):
                bank_missing.append(_metric)
        if bank_missing:
            return _audited(_specialized_refusal(profile.get("company_id"), "bank_residual_income", bank_missing, dict(profile.get("specialized_inputs") or {})))
        try:
            return _audited(run_bank_valuation(profile, cost_cap, assumptions_fixture, valuation_assumptions_all, ai_validation))
        except ValidationError as exc:
            return _audited(_typed_refusal_from_error("bank_residual_income", exc, dict(profile.get("specialized_inputs") or {})))
    if family == "reit":
        _affo_multiple = _first_assumption_value(assumptions_fixture, "affo_multiple")
        _cap_rate = _first_assumption_value(assumptions_fixture, "noi_cap_rate")
        _cap_range = _reit_cap_rate_range(assumptions_fixture)
        _contract = reit_leg_contract(
            profile.get("reit_inputs") or {},
            profile.get("actuals") or {},
            affo_multiple=_affo_multiple,
            cap_rate=_cap_rate,
            cap_rate_range=_cap_range,
            claims=profile.get("claims") or {},
        )
        if not _contract["either_leg_applicable"]:
            _missing = list(_contract["missing_inputs"])
            if _affo_multiple is None or not math.isfinite(_affo_multiple) or _affo_multiple <= 0 or _affo_multiple > 60:
                if "affo_multiple" not in _missing:
                    _missing.insert(0, "affo_multiple")
            if _cap_range is None and (_cap_rate is None or not math.isfinite(_cap_rate) or _cap_rate <= 0 or _cap_rate >= 0.5):
                if "noi_cap_rate" not in _missing:
                    _missing.append("noi_cap_rate")
            refusal = _specialized_refusal(profile.get("company_id"), "reit_nav_affo", list(dict.fromkeys(_missing)), dict(profile.get("specialized_inputs") or {}))
            refusal.update({
                "reit_leg_contract": {"affo_leg_missing": _contract["affo_leg"]["missing_inputs"], "nav_leg_missing": _contract["nav_leg"]["missing_inputs"]},
                "guidance_only_inputs": _contract["guidance_only_inputs"],
                "domain_signoff_outstanding": True,
            })
            return _audited(refusal)
        try:
            return _audited(run_reit_valuation(profile, assumptions_fixture, valuation_assumptions_all, ai_validation))
        except ValidationError as exc:
            return _audited(_typed_refusal_from_error("reit_nav_affo", exc, dict(profile.get("specialized_inputs") or {})))
    if family == "managed_care":
        return _audited(_run_managed_care_valuation(profile, cost_cap, assumptions_fixture, ai_validation))
    if family == "mixed_holding":
        return _audited(_run_mixed_holding_valuation(profile, ai_validation))
    tags = {family}
    if profile.get("require_specialized"):
        # Caller opted into specialized routing (analyze path). If the family is
        # specialized but no handler fits, refuse explicitly rather than silently
        # running an operating DCF on a specialized business.
        specialized = _run_specialized_if_applicable(profile, tags, cost_cap, assumptions_fixture, valuation_assumptions_all, ai_validation, family=family)
        if specialized is not None:
            return _audited(specialized)
        refusal = _specialized_refusal(profile.get("company_id"), f"{family}_specialized", ["applicable_specialized_inputs"], dict(profile.get("specialized_inputs") or {}))
        return _audited(refusal)
    # Not opted in (e.g. the valuation-case demo intentionally models a commodity
    # producer with a consolidated DCF): run the operating DCF, but disclose that a
    # specialized family was present.
    if family in {"insurer", "commodity", "utility"} and not base_assumptions:
        raise ValidationError(f"{family} valuation requires either specialized inputs or validated operating forecast assumptions")
    if not base_assumptions:
        raise ValidationError("operating company valuation requires validated forecast assumptions")
    return _audited(
        run_operating_valuation(
            profile,
            cost_cap,
            base_assumptions,
            assumptions_fixture,
            valuation_assumptions_all,
            evidence_by_id,
            peer_metrics,
            ai_validation,
            horizon,
            dependency_schedule_provider=dependency_schedule_provider,
        )
    )
