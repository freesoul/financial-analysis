# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements
# ruff: noqa: E501
"""Machine-readable allocation readiness statuses derived from observed risk/report evidence."""

from __future__ import annotations


def _code(reason: str) -> str:
    """Return the explicit structured code prefix of a reason/condition string."""
    return reason.split(":", 1)[0].strip()


def _status(blocking: list[str], conditions: list[str], evidence: dict | None = None, *, dependency_permitted: bool = True) -> dict:
    """Build a readiness status using explicit dependency inheritance, not text matching.

    ``dependency_permitted`` is False when a prerequisite capability is only
    eligible-with-conditions (or ineligible); a dependent capability must then
    never permit decision use, even if its own checks pass.
    """
    if blocking:
        status = "ineligible"
    elif conditions:
        status = "eligible_with_conditions"
    else:
        status = "eligible"
    return {
        "status": status,
        "eligible": status != "ineligible",
        # Explicit permission inheritance: a condition-only prerequisite forbids
        # decision use of anything that depends on it.
        "eligible_for_decision_use": status == "eligible" and dependency_permitted,
        "blocking_reasons": blocking,
        "conditions": conditions,
        "blocking_codes": [_code(reason) for reason in blocking],
        "condition_codes": [_code(reason) for reason in conditions],
        "dependency_permitted": dependency_permitted,
        "evidence": evidence or {},
    }


def _coverage_block(report: dict) -> dict:
    """NAV-weighted coverage disclosures for each analysis engine."""
    exposure = (report.get("nav_bridge") or {}) if isinstance(report, dict) else {}
    perf = (report or {}).get("performance") or {}
    corr = (report or {}).get("correlations") or {}
    factors = (report or {}).get("factors") or {}
    lookthrough = (report or {}).get("lookthrough") or {}
    fund_cov = (lookthrough.get("fund_lookthrough") or {}).get("coverage") or {}
    company = lookthrough.get("company_analysis_coverage") or {}
    return {
        "market_data_series_coverage": (((report or {}).get("market_data") or {}).get("coverage") or {}),
        "nav_reconciliation_residual": (exposure.get("bridge") or {}).get("residual_unexplained"),
        "nav_bridge_statuses": exposure.get("statuses"),
        "unavailable_capital": (exposure.get("downstream_hint") or {}).get("unavailable_capital"),
        "acknowledged_restricted_capital": (exposure.get("downstream_hint") or {}).get("acknowledged_restricted_capital"),
        "accounting_discrepancy": (exposure.get("downstream_hint") or {}).get("accounting_discrepancy"),
        "correlation_publishable": corr.get("publishable"),
        "correlation_effective_observations": corr.get("n_obs"),
        "correlation_excluded_weight": corr.get("excluded_weight_after_covariance_exclusions") or corr.get("excluded_weight"),
        "factor_unresolved_fraction": (factors.get("coverage_block") or {}).get("unmapped_share_of_nav") or factors.get("unmapped_share_of_nav"),
        "factor_map_sources": (((report or {}).get("market_data") or {}).get("factor_map_seed") or {}).get("sources"),
        "fund_lookthrough_weight_pct_of_fund_nav": fund_cov.get("looked_through_weight_pct_of_fund_nav"),
        "company_analysis_nav_coverage_pct": company.get("nav_weight_coverage_pct"),
        "historical_performance_basis": perf.get("performance_basis"),
        "hypothetical_performance": (perf.get("performance_disclosure") or {}).get("hypothetical"),
    }


def assess_allocation_readiness(computed: dict, report: dict, *, config: dict | None = None) -> dict:
    """Assess whether analysis outputs are sufficiently reliable for different allocation decision uses.

    These are eligibility statuses only; they do not authorize, recommend or execute any allocation/trade.
    """
    cfg = {
        "min_observations": 24,
        "min_coverage_fraction": 0.8,
        "covariance_min_observations": 24,
        "max_unresolved_factor_fraction": 0.25,
        "min_validated_analysis_nav_share": 0.8,
        "min_asset_classes_for_saa": 4,
    }
    cfg.update(config or {})
    perf = report.get("performance") or {}
    risk = perf.get("risk") or report.get("risk") or {}
    corr = report.get("correlations") or {}
    factors = report.get("factors") or {}
    stress = report.get("stress") or {}
    liquidity = report.get("liquidity") or {}
    dq = report.get("data_quality") or {}
    history_class = perf.get("history_classification") or "unknown"
    data_class = perf.get("data_classification") or corr.get("data_classification") or "unknown"
    data_is_real = "real" in str(data_class).lower() or "actual" in str(data_class).lower()
    synthetic_data = "synthetic" in str(data_class).lower() or "synthetic" in str(history_class).lower() or history_class == "synthetic_mathematical_demo"
    n_obs = int(risk.get("n_obs") or corr.get("n_obs") or perf.get("coverage", {}).get("observations") or 0)
    min_obs = int(cfg["min_observations"])
    min_cov = float(cfg["min_coverage_fraction"])
    cov_min = int(cfg["covariance_min_observations"])
    issues = list(dq.get("issues") or [])
    dq_counts = dq.get("counts") or {}
    currency_issues = [
        issue for issue in issues if "fx" in str(issue.get("type") or "").lower() or "currency" in str(issue.get("message") or "").lower() or "cross_listing" in str(issue.get("type") or "").lower()
    ]
    missing_fx_blocking = [issue for issue in currency_issues if issue.get("type") in {"missing_fx_rate", "unpriced_period_transaction"} or "missing_fx" in str(issue.get("type"))]
    cov = corr.get("stabilized_covariance") or {}
    corr_coverage_ok = bool(corr.get("coverage_requirement_met")) and float(corr.get("excluded_weight") or 0.0) <= (1.0 - min_cov) + 1e-9
    psd_ok = bool(cov.get("covariance_positive_semidefinite")) if cov else False
    corr_obs_ok = int(corr.get("n_obs") or 0) >= cov_min
    # Fail-closed: absent coverage evidence must not be treated as full coverage.
    perf_coverage_ok = bool((perf.get("coverage") or {}).get("coverage_requirement_met", False))
    risk_ok = risk.get("status") == "ok" and bool(risk.get("publishable", risk.get("status") == "ok")) and perf_coverage_ok
    factor_entries = list((factors.get("factor_exposures") or {}).values())
    total_nav = float(computed.get("totals", {}).get("total_net_assets") or report.get("overview", {}).get("totals", {}).get("total_net_assets") or 0.0)
    unresolved_factor_value = sum(
        float(row.get("by_sensitivity_status", {}).get("qualitative_unresolved") or 0.0) + float(row.get("by_sensitivity_status", {}).get("assumption_based") or 0.0) for row in factor_entries
    ) + float(factors.get("unmapped_exposure_base") or 0.0)
    unresolved_factor_fraction = (unresolved_factor_value / total_nav) if total_nav else None
    analysis_cov = factors.get("analysis_coverage") or {}
    validated_share = float(analysis_cov.get("validated_analysis_nav_share") or 0.0)
    asset_classes = len((report.get("overview") or {}).get("asset_classes") or {})
    b_scenarios = [name for name, row in (stress.get("scenarios") or {}).items() if (row.get("methodology_results") or {}).get("B_fundamental_intrinsic_value", {}).get("applicable")]
    b_market_available = any(
        (stress.get("scenarios") or {}).get(name, {}).get("methodology_results", {}).get("B_fundamental_intrinsic_value", {}).get("headline_market_loss_available") for name in b_scenarios
    )
    liquidity_shortfall = float(liquidity.get("shortfall_after_forced_sale_base") or 0.0)
    forced_sale = float(liquidity.get("forced_sale_exposure_base") or 0.0)

    # Historical performance analysis
    hp_block, hp_cond = [], []
    if n_obs < min_obs or not perf_coverage_ok or perf.get("status") not in {"ok", "insufficient_observations"}:
        if n_obs < min_obs:
            hp_block.append(f"insufficient_observations:{n_obs}<{min_obs}")
        if not perf_coverage_ok:
            hp_block.append("portfolio_weight_coverage_below_minimum")
    if perf.get("status") == "insufficient_history":
        hp_block.append("insufficient_history")
    if perf.get("hypothetical_current_holdings"):
        hp_cond.append("hypothetical_current_holdings_performance_not_actual_investor_history")
    if perf.get("performance_classification") == "reconstructed_portfolio_real_market_data":
        hp_cond.append("reconstructed_portfolio_with_real_market_data_not_actual_investor_statements")
    if synthetic_data:
        hp_cond.append("synthetic_mathematical_demo_prices_not_observed_history")
    if perf.get("twr_method") == "modified_dietz_between_valuations":
        hp_cond.append("twr_modified_dietz_no_pre_flow_valuations")
    if currency_issues:
        hp_cond.append("currency_or_cross_listing_integrity_warnings_present")
    historical_performance = _status(
        hp_block,
        hp_cond,
        {
            "n_obs": n_obs,
            "min_observations": min_obs,
            "performance_basis": perf.get("performance_basis"),
            "twr_method": perf.get("twr_method"),
            "xirr_status": (perf.get("xirr_solution") or {}).get("status"),
            "coverage": perf.get("coverage"),
        },
    )

    # Portfolio risk analysis
    pr_block, pr_cond = [], []
    if not risk_ok:
        pr_block.append(f"risk_metrics_not_publishable:{risk.get('status')}")
    if not corr_coverage_ok:
        pr_block.append("correlation_coverage_below_minimum")
    if not corr_obs_ok:
        pr_block.append(f"correlation_observations_insufficient:{int(corr.get('n_obs') or 0)}<{cov_min}")
    if not psd_ok:
        pr_block.append("covariance_not_psd_or_not_estimated")
    if missing_fx_blocking:
        pr_block.append("currency_conversion_integrity_failure")
    if synthetic_data:
        pr_cond.append("synthetic_mathematical_demo_prices")
    if (risk.get("uncertainty") or {}).get("cvar_reliable") is False:
        pr_cond.append("historical_cvar_tail_sample_insufficient")
    if currency_issues:
        pr_cond.append("currency_integrity_warnings")
    if unresolved_factor_fraction is not None and unresolved_factor_fraction > 0:
        pr_cond.append("qualitative_or_assumption_factor_exposure_exists")
    portfolio_risk = _status(
        pr_block,
        pr_cond,
        {
            "risk_status": risk.get("status"),
            "risk_publishable": risk.get("publishable"),
            "n_obs": n_obs,
            "min_observations": min_obs,
            "correlation_status": corr.get("status"),
            "excluded_weight": corr.get("excluded_weight"),
            "min_coverage_fraction": min_cov,
            "covariance_observations": corr.get("n_obs"),
            "covariance_psd": psd_ok,
            "cv_ar_tail_obs": (risk.get("uncertainty") or {}).get("var_effective_tail_observation_count"),
            "cv_ar_reliable": (risk.get("uncertainty") or {}).get("cvar_reliable"),
        },
    )

    # Covariance-based allocation (risk-model eligibility only)
    ca_block, ca_cond = [], []
    if not data_is_real:
        ca_block.append("market_data_not_classified_as_real_observed_data_for_allocation")
    if synthetic_data:
        ca_block.append("synthetic_mathematical_demo_not_for_allocation")
    if not corr_coverage_ok or not corr_obs_ok or not psd_ok:
        ca_block.append("covariance_model_not_publishable_or_insufficient")
    if missing_fx_blocking:
        ca_block.append("currency_integrity_failure_for_covariance")
    if risk.get("status") != "ok":
        ca_block.append("risk_metrics_not_publishable")
    if perf.get("performance_classification") == "reconstructed_portfolio_real_market_data":
        ca_cond.append("risk_model_based_on_reconstructed_reference_portfolio_not_actual_investor_holdings_history")
    if unresolved_factor_fraction is not None and unresolved_factor_fraction > 0:
        ca_cond.append("economic_factor_exposures_partially_qualitative_or_assumption_based")
    if (risk.get("uncertainty") or {}).get("cvar_reliable") is False:
        ca_cond.append("short_tail_sample_cvar_not_reliable")
    if corr.get("stress_correlations"):
        ca_cond.append("stress_correlation_diversification_breakdown_must_be_considered")
    covariance_based = _status(
        ca_block,
        ca_cond,
        {
            "data_classification": data_class,
            "history_classification": history_class,
            "correlation_status": corr.get("status"),
            "covariance_psd": psd_ok,
            "covariance_observations": corr.get("n_obs"),
            "min_observations": cov_min,
            "excluded_weight": corr.get("excluded_weight"),
            "unresolved_factor_fraction": unresolved_factor_fraction,
            "diversification_ratio": (corr.get("effective_diversification") or {}).get("diversification_ratio"),
            "effective_number_of_bets": (corr.get("effective_diversification") or {}).get("effective_number_of_bets"),
        },
    )

    # Fundamental scenario analysis
    fs_block, fs_cond = [], []
    if not b_scenarios:
        fs_block.append("no_fundamental_scenario_sensitivity_results")
    if not b_market_available:
        fs_block.append("no_fundamental_market_transmission_assumption_or_validated_coverage")
    if not data_is_real:
        fs_block.append("market_data_not_real_observed_for_fundamental_scenario_decisions")
    if validated_share < float(cfg["min_validated_analysis_nav_share"]):
        fs_block.append(f"validated_company_analysis_nav_share_below_threshold:{validated_share:.3f}<{float(cfg['min_validated_analysis_nav_share']):.3f}")
    if unresolved_factor_fraction is not None and unresolved_factor_fraction > float(cfg["max_unresolved_factor_fraction"]):
        fs_block.append(f"unresolved_factor_exposure_share_above_threshold:{unresolved_factor_fraction:.3f}>{float(cfg['max_unresolved_factor_fraction']):.3f}")
    if b_scenarios and b_market_available and any((stress.get("scenarios") or {}).get(name, {}).get("unresolved_exposure_base") for name in b_scenarios):
        fs_cond.append("fundamental_scenarios_include_unresolved_exposures_not_assumed_zero")
    if analysis_cov.get("rejected_valuation_inputs_count", 0) > 0:
        fs_cond.append("some_unreliable_intrinsic_valuations_excluded")
    fundamental_scenarios = _status(
        fs_block,
        fs_cond,
        {
            "fundamental_scenarios": b_scenarios,
            "market_transmission_results_available": b_market_available,
            "validated_analysis_nav_share": validated_share,
            "unresolved_factor_fraction": unresolved_factor_fraction,
            "max_unresolved_factor_fraction": float(cfg["max_unresolved_factor_fraction"]),
            "rejected_valuation_inputs": analysis_cov.get("rejected_valuation_inputs_count", 0),
        },
    )

    # Strategic asset allocation
    saa_block, saa_cond = [], []
    if covariance_based["status"] == "ineligible":
        saa_block.append("covariance_based_risk_model_ineligible")
    if not data_is_real:
        saa_block.append("market_data_not_real_observed")
    if asset_classes < int(cfg["min_asset_classes_for_saa"]):
        saa_block.append(f"insufficient_asset_class_diversification:{asset_classes}<{int(cfg['min_asset_classes_for_saa'])}")
    if liquidity_shortfall > 1e-6:
        saa_cond.append(f"liquidity_requirement_shortfall:{liquidity_shortfall:.2f}")
    if forced_sale > 1e-6:
        saa_cond.append(f"forced_sale_exposure_present:{forced_sale:.2f}")
    if (risk.get("uncertainty") or {}).get("cvar_reliable") is False:
        saa_cond.append("historical_cvar_tail_sample_insufficient")
    saa_cond.append("strategic_asset_class_risk_analysis_does_not_authorize_valuation_driven_stock_selection_or_trades")
    strategic = _status(
        saa_block,
        saa_cond,
        {
            "asset_classes": asset_classes,
            "covariance_based_allocation_status": covariance_based["status"],
            "data_classification": data_class,
            "liquidity_shortfall": liquidity_shortfall,
            "forced_sale_exposure": forced_sale,
            "unresolved_factor_fraction": unresolved_factor_fraction,
        },
        dependency_permitted=covariance_based["eligible_for_decision_use"],
    )

    # Valuation-driven optimization
    vo_block, vo_cond = [], []
    if fundamental_scenarios["status"] == "ineligible":
        vo_block.append("fundamental_scenario_analysis_ineligible_or_unresolved_coverage")
    if covariance_based["status"] == "ineligible":
        vo_block.append("covariance_based_allocation_ineligible")
    if validated_share < float(cfg["min_validated_analysis_nav_share"]):
        vo_block.append(f"validated_analysis_nav_share_below_threshold:{validated_share:.3f}<{float(cfg['min_validated_analysis_nav_share']):.3f}")
    if not data_is_real:
        vo_block.append("market_data_not_real_observed")
    if not stress.get("scenarios"):
        vo_block.append("no_stress_scenarios_available")
    if analysis_cov.get("rejected_valuation_inputs_count", 0) > 0:
        vo_block.append("rejected_unreliable_valuation_inputs_present")
    if any((issue.get("type") or "").startswith("cost_of_capital_valuation_reliability") for issue in issues):
        vo_block.append("cost_of_capital_valuation_reliability_refusal_present")
    valuation_opt = _status(
        vo_block,
        vo_cond,
        {
            "validated_analysis_nav_share": validated_share,
            "min_validated_analysis_nav_share": float(cfg["min_validated_analysis_nav_share"]),
            "fundamental_scenario_status": fundamental_scenarios["status"],
            "covariance_based_allocation_status": covariance_based["status"],
            "rejected_valuation_inputs": analysis_cov.get("rejected_valuation_inputs_count", 0),
            "stress_scenarios_available": len(stress.get("scenarios") or {}),
        },
        dependency_permitted=fundamental_scenarios["eligible_for_decision_use"] and covariance_based["eligible_for_decision_use"],
    )

    statuses = {
        "historical_performance_analysis": historical_performance,
        "portfolio_risk_analysis": portfolio_risk,
        "covariance_based_allocation": covariance_based,
        "fundamental_scenario_analysis": fundamental_scenarios,
        "strategic_asset_allocation": strategic,
        "valuation_driven_optimization": valuation_opt,
    }
    return {
        "statuses": statuses,
        "summary": {key: value["status"] for key, value in statuses.items()},
        "decision_use_permitted": {key: bool(value["eligible_for_decision_use"]) for key, value in statuses.items()},
        "data_quality": {
            "data_classification": data_class,
            "history_classification": history_class,
            "data_is_real_observed": data_is_real,
            "synthetic_data": synthetic_data,
            "issue_counts": dq_counts,
            "currency_issues": len(currency_issues),
            "missing_fx_blocking": len(missing_fx_blocking),
        },
        "coverage": _coverage_block(report),
        "not_an_allocation_or_trade_authorization": True,
        "note": "Eligibility statuses reflect actual data coverage, sample size, currency integrity, unresolved exposures and valuation reliability. A portfolio can be eligible for strategic asset-class risk analysis while remaining ineligible for valuation-driven stock selection/optimization.",
    }
