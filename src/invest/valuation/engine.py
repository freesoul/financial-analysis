"""Generic production valuation engine: operating DCF, financials, REITs, scenarios, sensitivities and freeze inputs.

This module contains no company-specific routing. Model selection is based on economic archetype and
verified available inputs; fixture integration lives in ``invest.cases.valuation_case``.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable

from ..errors import ModelValidationError, ValidationError
from .archetypes import canonical_family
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
from .general import consolidated_fcff_dcf, multi_stage_fade_fcff, reverse_dcf_fcff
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
from .specialized import bank_residual_income, commodity_normalized_cycle, high_growth_valuation, insurer_valuation, regulated_utility_valuation, reit_nav_affo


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


def run_reit_valuation(
    profile: dict,
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    ai_validation: dict,
) -> dict:
    """Value a REIT using explicit NAV/AFFO assumptions and a reported-AFFO warning."""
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
    net_income_raw = reit.get("net_income_common")
    if net_income_raw is None:
        net_income_raw = actuals.get("net_income")
    if net_income_raw is None:
        raise ValidationError(f"{cid}: REIT FFO requires reported FFO or real-estate depreciation; net_income_common is missing")
    net_income = float(net_income_raw)
    reported_affo_raw = reit.get("reported_affo")
    reported_ffo = reit.get("reported_ffo")
    adjusted_ebitda_raw = reit.get("adjusted_ebitda")
    adjusted_ebitda = float(adjusted_ebitda_raw) if adjusted_ebitda_raw is not None else 0.0
    # FFO from the sourced figures: use reported FFO when disclosed, else derive it
    # from net income plus real-estate depreciation less property-sale gains. Never
    # assume FFO == net income (which would ignore depreciation for every REIT).
    gains_on_re_sales = float(reit.get("gains_on_real_estate_sales", 0.0) or 0.0)
    if reported_ffo is not None:
        computed_ffo = float(reported_ffo)
        ffo_basis = "issuer_reported_ffo"
    else:
        depreciation_amortization = float(reit.get("depreciation_amortization", reit.get("other_depreciation", 0.0)) or 0.0)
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
        recurring_capex = float(reit["recurring_capex"]) if reit.get("recurring_capex") is not None else 0.0
    else:
        if reit.get("recurring_capex") is None:
            raise ValidationError(f"{cid}: REIT AFFO derived from FFO requires sourced recurring/maintenance capex; supply the issuer's AFFO reconciliation or recurring capex (or run NAV-only)")
        recurring_capex = float(reit["recurring_capex"])
        reported_affo = computed_ffo - recurring_capex
        affo_basis = "computed_from_sourced_ffo_less_capex"
    cash = float(profile["claims"]["excess_cash"])
    total_debt = float(profile["claims"]["total_debt"])
    leases = float(profile["claims"]["leases"])
    minority_interest = float(profile["claims"].get("minority_interest", 0.0))
    shares = profile["shares"]

    def _run_reit(noi_proxy: float, affo: float, cap: float, multiple: float) -> dict:
        # Derive the D&A / gains figures passed to the bridge so that
        # net_income + D&A - gains == computed_ffo for this FFO basis.
        if ffo_basis == "issuer_reported_ffo":
            bridge_dep = computed_ffo - net_income + gains_on_re_sales
            bridge_gains = gains_on_re_sales
            if bridge_dep < 0:  # reported FFO below NI: reconcile via gains instead
                bridge_dep, bridge_gains = 0.0, net_income - computed_ffo
        else:
            bridge_dep = float(reit.get("depreciation_amortization", reit.get("other_depreciation", 0.0)) or 0.0)
            bridge_gains = gains_on_re_sales
        # Residual between reported AFFO and (FFO - recurring capex) is an
        # UNEXPLAINED reconciliation adjustment, not attributed to depreciation.
        dynamic_other_adjustments = affo - (computed_ffo - recurring_capex)
        result = reit_nav_affo(
            property_segments=[{"name": "Net-lease property portfolio (NOI proxy: Adjusted EBITDA)", "noi": noi_proxy, "cap_rate": cap}],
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

    base = _run_reit(adjusted_ebitda, reported_affo, cap_rate, affo_multiple)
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
        "warnings": ["Property-level NOI and cap rates not disclosed in acquired excerpts; single-segment Adjusted EBITDA NOI proxy and explicit cap-rate assumption used."],
        "evidence_ids": reit.get("evidence_ids", []),
    }

    nav_cap_rows = []
    for cap_value in [0.065, 0.07, 0.075]:
        res = _run_reit(adjusted_ebitda, reported_affo, cap_value, affo_multiple)
        nav_cap_rows.append({"row_value": cap_value, "cells": [{"value": res["nav_per_share"], "error": None}]})
    affo_mult_rows = []
    for multiple_value in [10.0, 12.0, 14.0]:
        res = _run_reit(adjusted_ebitda, reported_affo, cap_rate, multiple_value)
        affo_mult_rows.append({"row_value": multiple_value, "cells": [{"value": res["affo_valuation"]["value_per_share"], "error": None}]})
    sensitivity = {
        "nav_cap_rate": {
            "row_parameter": "noi_cap_rate",
            "column_parameter": "basis",
            "row_values": [0.065, 0.07, 0.075],
            "column_values": ["nav_per_share"],
            "cells": nav_cap_rows,
            "format": "one-way sensitivity of NAV per share to proxy NOI cap rate",
            "note": "NAV uses Adjusted EBITDA as NOI proxy; cap rate does not change AFFO-multiple value.",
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
            res = _run_reit(adjusted_ebitda * (1.0 + affo_shift), reported_affo * (1.0 + affo_shift), cap_rate + cap_shift, affo_multiple)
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
    implied_cap_rate = adjusted_ebitda / (market_cap + total_debt + leases - cash) if (market_cap + total_debt + leases - cash) > 0 else None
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
            "name": "property_level_noi_cap_rate_data",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": "Property-level NOI and cap rates not acquired; Adjusted EBITDA used as NOI proxy and cap rate is explicit assumption.",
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
        + ["Property-level NOI/cap rates, occupancy, tenant concentration and financing terms not acquired"],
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
        "assumptions": {
            "affo_multiple": affo_multiple,
            "noi_cap_rate": cap_rate,
            "noi_proxy_basis": "Adjusted EBITDA used as NOI proxy; property-level NOI not disclosed in acquired excerpts",
            "provenance": "explicit_assumption_anchored_on_reported_AFFO/Adjusted_EBITDA",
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
            "note": "Market-implied AFFO multiple = market cap/reported AFFO; implied cap rate = Adjusted EBITDA/(market cap+debt+leases-cash) using NOI proxy.",
        },
        "sensitivity": sensitivity,
        "consistency_checks": checks,
        "confidence": confidence,
        "missing_information": ai_validation.get("missing_information", [])
        + profile.get("derived_notes", [])
        + profile.get("claims", {}).get("warnings", [])
        + ["Property-level NOI/cap rates, occupancy, tenant concentration, lease escalators, debt maturities/rates and equity issuance plans not acquired."],
        "data_gaps": [
            (
                "REIT real estate depreciation is reported as zero in 10-K FFO reconciliation; AFFO uses reported reconciliation and other adjustments. "
                "Property-level NOI/cap rates absent; NAV experimental/assumption-based."
            ),
            "AFFO multiple/cap rate assumptions are explicit and market-implied values are provided for comparison.",
        ],
        "profile_notes": profile.get("notes", ""),
        "derived_notes": profile.get("derived_notes", []),
        "fx_notes": profile.get("fx_notes", []),
    }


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
        required_inputs = []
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
}


def methodology_audit_for(profile: dict, result: dict) -> dict:
    """Build the dispatch audit for any valuation result (including refusal envelopes)."""
    archetype = str(profile.get("archetype") or "operating company")
    family = canonical_family(archetype)
    for extra in profile.get("archetype_tags") or []:
        if family == "operating":
            family = canonical_family(extra)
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
    # Canonical family resolution shared with the orchestrator, so a free-text
    # archetype ("regional bank", "diversified insurer") routes identically here.
    family = canonical_family(archetype)
    for extra in profile.get("archetype_tags") or []:
        if family == "operating":
            family = canonical_family(extra)

    def _audited(result: dict) -> dict:
        result = dict(result)
        result["methodology_audit"] = methodology_audit_for(profile, result)
        return result

    if family == "bank":
        if "stockholders_equity" not in profile.get("actuals", {}) or "roe_path" not in assumptions_fixture.get("assumptions", {}):
            raise ValidationError("bank archetype requires common equity and an explicit ROE path; refusing generic DCF fallback")
        return _audited(run_bank_valuation(profile, cost_cap, assumptions_fixture, valuation_assumptions_all, ai_validation))
    if family == "reit":
        return _audited(run_reit_valuation(profile, assumptions_fixture, valuation_assumptions_all, ai_validation))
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
