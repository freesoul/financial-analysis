"""Explicit research capability and portfolio eligibility statuses based on evidence and model quality."""

from __future__ import annotations


def assess_eligibility(  # pylint: disable=too-many-locals
    *,
    evidence_count: int,
    research: dict,
    financial_data_quality: dict,
    valuation: dict,
    claims_bounds: dict,
    economic_validation: dict,
    adversarial: dict,
    peers: dict,
    confidence: dict,
    stability: dict | None,
    provenance: dict,
    redflag_consequences: dict | None = None,
) -> dict:
    """Compute transparent eligibility flags without requiring optional external consensus."""
    actuals = provenance.get("actuals") or {}
    required_actuals_present = all(actuals.get(key) is not None for key in ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares"))
    unresolved_required = [key for key in ("cash_and_equivalents", "total_debt", "diluted_shares") if (actuals.get("claim_statuses") or {}).get(key) in {"missing_unresolved", "missing_immaterial"}]
    interim = financial_data_quality.get("interim_reconciliation") or {}
    annual = financial_data_quality.get("annual_filing") or {}
    has_annual = bool(annual)
    interim_gap = (not interim.get("available")) and provenance.get("newer_interim_filed")
    annual_recon = financial_data_quality.get("annual_reconciliation") or {}
    reconciliation_warnings = [row for row in (annual_recon.get("warnings") or []) if row.get("status") == "warning"]
    research_available = evidence_count >= 8 and bool(research.get("business_model") and (research.get("financial_position") or {}).get("facts"))
    financially_reconciled = bool(has_annual and required_actuals_present and not unresolved_required and not interim_gap)
    valuation_available = bool(valuation.get("base_value_per_share") is not None and valuation.get("methods"))
    point_refused = bool(claims_bounds.get("point_estimate_refused"))
    valuation_reliability = valuation.get("valuation_reliability") or {}
    cost_cap_refused = bool(valuation_reliability.get("central_estimate_refused"))
    bridge_conditional = bool((provenance.get("claims") or {}).get("bridge_conditional"))
    material_claim = bool(claims_bounds.get("claim_bounds_material"))
    # WP5 (Milestone 7.5): an unresolved optional claim is only a conditional publication
    # blocker when its bridge is material or unbounded. When the claim-bridge layer explicitly
    # bounded every unresolved optional claim to an immaterial upper bound (below the materiality
    # threshold, no unbounded items, point estimate not refused), the point estimate remains
    # publishable with an explicit bounded-claim disclosure and manual-review flag rather than
    # being withheld outright. Required-claim refusals arrive as point_estimate_refused/refused
    # and are unaffected.
    claim_bounds_evaluated = "unresolved_items" in claims_bounds and "point_estimate_refused" in claims_bounds
    bounded_optional_claims = bool(
        bridge_conditional
        and claim_bounds_evaluated
        and not material_claim
        and not point_refused
    )
    conditional_valuation = bool(
        (bridge_conditional and not bounded_optional_claims)
        or material_claim
        or point_refused
        or provenance.get("fx_ads_low_confidence")
        or cost_cap_refused
    )
    short_window_beta = provenance.get("short_window_beta", False)
    material_ai_instability = bool(stability and stability.get("material_instability_detected"))
    primary_outside = bool(stability and (stability.get("primary_comparison") or {}).get("within_observed_range") is False)
    high_challenges = [c for c in adversarial.get("material_challenges", []) if str(c.get("severity", "")).lower() == "high"]
    peer_baskets = peers.get("baskets") or {}
    adequate_peer = any(row.get("adequate") for row in peer_baskets.values())
    peer_inadequate = not adequate_peer
    model_uncertainty = ((confidence.get("category_assessment") or {}).get("model_uncertainty") or {}).get("label")
    data_quality = ((confidence.get("category_assessment") or {}).get("financial_data_quality") or {}).get("label")
    business_risk = ((confidence.get("category_assessment") or {}).get("company_business_risk") or {}).get("label")
    economic_revisions = economic_validation.get("revisions") or []
    economic_failures = [str(item) for item in (economic_validation.get("material_validation_failures") or [])]
    material_valuation_rebuild_failure = bool(economic_failures)
    forecast_checks = economic_validation.get("forecast_checks") or []
    forecast_material_failure = any(
        isinstance(check, dict) and (check.get("status") == "material_failure" or check.get("material") is True)
        for check in forecast_checks
    )
    forecast_economically_supported = not (material_valuation_rebuild_failure or forecast_material_failure)
    missing_core = not (research_available and financially_reconciled)
    valuation_mathematically_computed = bool(valuation_available)
    valuation_financially_defensible = bool(
        valuation_mathematically_computed
        and financially_reconciled
        and forecast_economically_supported
        and not point_refused
        and not cost_cap_refused
        and not valuation.get("refused")
    )
    analytical_blockers = []
    if point_refused:
        analytical_blockers.append("unbounded_senior_claims_point_estimate_refused")
    if cost_cap_refused:
        analytical_blockers.append("cost_of_capital_reliability_refused")
    if valuation.get("refused"):
        analytical_blockers.append(f"valuation_refused:{valuation.get('refusal_reason') or 'unspecified'}")
    for failure in economic_failures:
        analytical_blockers.append(f"economic_validation:{failure}")
    if forecast_material_failure:
        analytical_blockers.append("forecast_material_validation_failure")
    if not financially_reconciled:
        analytical_blockers.append("financial_statements_not_reconciled")
    if not research_available:
        analytical_blockers.append("research_insufficient")
    point_estimate_publishable = bool(
        valuation_mathematically_computed and valuation_financially_defensible and not analytical_blockers and not conditional_valuation
    )
    eligible_risk = bool(valuation_financially_defensible and not missing_core)
    flags_for_review = []
    redflags = redflag_consequences or {}
    critical_causes = redflags.get("critical_causes") or []
    review_causes = redflags.get("manual_review_causes") or []
    coverage = redflags.get("coverage") or {}
    purchase = redflags.get("issuer_purchase_eligibility")
    coverage_incomplete = bool(
        redflag_consequences is not None
        and (coverage.get("overall") in {"unassessed", "insufficient_evidence", "not_applicable"} or purchase in {"unassessed", "insufficient_evidence", "partial_coverage"})
    )
    restrictions = ["investment_initiation_blocked"] if critical_causes else []
    conditions = ["redflag_coverage_insufficient"] if coverage_incomplete else []
    if critical_causes:
        flags_for_review.append("investment_initiation_blocked")
    if review_causes or purchase == "manual_review":
        flags_for_review.append("redflag_manual_review_required")
    if coverage_incomplete:
        flags_for_review.append("redflag_coverage_insufficient")
    if point_refused:
        flags_for_review.append("point_estimate_refused_unbounded_claims")
    if cost_cap_refused:
        flags_for_review.append("cost_of_capital_valuation_reliability_refusal")
    if bounded_optional_claims:
        flags_for_review.append("bounded_optional_claim_uncertainty")
    elif bridge_conditional:
        flags_for_review.append("conditional_claim_bridge")
    if material_claim:
        flags_for_review.append("material_bounded_claim_uncertainty")
    if interim_gap:
        flags_for_review.append("newer_interim_filing_missing_from_anchor")
    if short_window_beta:
        flags_for_review.append("short_window_fallback_beta")
    if material_ai_instability:
        flags_for_review.append("material_ai_instability")
    if primary_outside:
        flags_for_review.append("primary_outside_stability_range")
    if high_challenges:
        flags_for_review.append(f"adversarial_high_challenges:{len(high_challenges)}")
    if peer_inadequate:
        flags_for_review.append("inadequate_peer_sample")
    if data_quality == "low":
        flags_for_review.append("low_financial_data_quality")
    if model_uncertainty == "high":
        flags_for_review.append("high_model_uncertainty")
    if reconciliation_warnings:
        flags_for_review.append("reconciliation_warnings")
    if economic_revisions:
        flags_for_review.append("economic_validation_revisions")
    for blocker in analytical_blockers:
        if blocker.startswith("economic_validation:") or blocker == "forecast_material_validation_failure":
            flags_for_review.append(blocker)
    # External analyst consensus is intentionally NOT required here.
    eligible_allocation = bool(
        eligible_risk
        and point_estimate_publishable
        and not valuation.get("refused")
        and not economic_failures
        and not forecast_material_failure
        and not conditional_valuation
        and not material_claim
        and not point_refused
        and not cost_cap_refused
        and not material_ai_instability
        and not primary_outside
        and not short_window_beta
        and not high_challenges
        and adequate_peer
        and model_uncertainty != "high"
        and data_quality != "low"
        and not reconciliation_warnings
    )
    manual_review = bool((not eligible_risk) or flags_for_review or business_risk == "high")
    return {
        "execution_completed": True,
        "research_available": research_available,
        "financially_reconciled": financially_reconciled,
        "financial_statements_reconciled": financially_reconciled,
        "research_sufficient": bool(research_available),
        "forecast_economically_supported": forecast_economically_supported,
        "valuation_available": valuation_available,
        "valuation_mathematically_computed": valuation_mathematically_computed,
        "valuation_financially_defensible": valuation_financially_defensible,
        "point_estimate_publishable": point_estimate_publishable,
        "diagnostic_value_available": bool(valuation_mathematically_computed and not point_estimate_publishable),
        "conditional_valuation": conditional_valuation,
        "bounded_claim_uncertainty": bounded_optional_claims,
        "bounded_claim_uncertainty_details": {
            "unresolved_items": list(claims_bounds.get("unresolved_items") or []),
            "total_claim_bound": claims_bounds.get("total_claim_bound"),
            "base_equity_value": claims_bounds.get("base_equity_value"),
            "claim_bounds_material": material_claim,
            "unbounded": bool(claims_bounds.get("unbounded_items")),
            "bounded_range_low_per_share": claims_bounds.get("low_value_per_share"),
            "bounded_range_high_per_share": claims_bounds.get("high_value_per_share"),
        }
        if bounded_optional_claims
        else None,
        "analytical_blockers": analytical_blockers,
        "analytical_validity": {
            "execution_completed": True,
            "financial_statements_reconciled": financially_reconciled,
            "research_sufficient": bool(research_available),
            "forecast_economically_supported": forecast_economically_supported,
            "valuation_mathematically_computed": valuation_mathematically_computed,
            "valuation_financially_defensible": valuation_financially_defensible,
            "point_estimate_publishable": point_estimate_publishable,
            "diagnostic_calculation_visible_with_warnings": bool(valuation_mathematically_computed and not point_estimate_publishable),
            "manual_review_required": bool(manual_review),
            "blockers": analytical_blockers,
        },
        "eligible_for_portfolio_risk_analysis": eligible_risk,
        # ``eligible`` is investment-initiation eligibility: a serious finding (manual review)
        # or incomplete red-flag coverage must never read as eligible even when the risk-inventory
        # eligibility holds. Portfolio-risk eligibility stays separate via
        # ``eligible_for_portfolio_risk_analysis``.
        "eligible": bool(eligible_risk and not restrictions and not conditions and not manual_review),
        "restrictions": restrictions,
        "conditions": conditions,
        "eligible_for_valuation_driven_allocation": bool(
            eligible_allocation and point_estimate_publishable and not manual_review and not valuation.get("refused")
        ),
        "eligibility_invariants": {
            "allocation_implies_point_estimate_publishable": True,
            "refused_valuation_implies_not_publishable": True,
            "material_economic_failure_implies_not_publishable": True,
            "risk_analysis_independent_of_publication": True,
        },
        "manual_review_required": bool(manual_review),
        "flags": flags_for_review,
        "basis": {
            "required_actuals_present": required_actuals_present,
            "unresolved_required_claims": unresolved_required,
            "interim_available": bool(interim.get("available")),
            "interim_source": interim.get("source"),
            "interim_gap_with_newer_filing": interim_gap,
            "annual_reconciliation_warnings": len(reconciliation_warnings),
            "adequate_peer_basket": adequate_peer,
            "model_uncertainty": model_uncertainty,
            "financial_data_quality": data_quality,
            "company_business_risk": business_risk,
            "external_analyst_consensus_required": False,
            "external_analyst_consensus_note": "Missing analyst consensus does not invalidate an independent valuation; it only removes an external cross-check.",
            "material_ai_instability": material_ai_instability,
            "primary_outside_stability_range": primary_outside,
            "short_window_beta": short_window_beta,
            "cost_of_capital_valuation_reliability_refused": cost_cap_refused,
            "cost_of_capital_reliability": valuation_reliability,
            "high_adversarial_challenges": len(high_challenges),
            "economic_validation_revisions": len(economic_revisions),
            "provenance": provenance,
        },
        "definitions": {
            "research_available": "Sufficient public evidence and basic financial facts exist to research the company.",
            "financial_statements_reconciled": "Annual anchor exists, required bridge facts are present, and newer interim disclosures are reconciled into the TTM anchor when available.",
            "forecast_economically_supported": "Accepted forecast inputs passed economic/reinvestment consistency validation with no material unresolved failure.",
            "valuation_available": "At least one applicable independent valuation method produced a value.",
            "valuation_mathematically_computed": "A valuation value was computed by the selected method(s); this alone does not establish financial defensibility.",
            "valuation_financially_defensible": (
                "Valuation is computed on reconciled financials with an economically supported forecast "
                "and no unbounded/unreliable-input refusal."
            ),
            "point_estimate_publishable": "A central point estimate may be published as an authoritative conclusion; false means any computed value is diagnostic only.",
            "conditional_valuation": "Value remains conditional on material/unbounded claims or low-confidence FX/ADS translation.",
            "bounded_claim_uncertainty": (
                "Unresolved optional claims are fully bounded to an immaterial upper bound (no unbounded items, "
                "point estimate not refused); the estimate is publishable with disclosure and manual review rather "
                "than withheld."
            ),
            "eligible_for_portfolio_risk_analysis": (
                "Valuation is financially defensible on reconciled financials (material economic inconsistencies "
                "block risk eligibility); usable for risk inventory with flags."
            ),
            "eligible_for_valuation_driven_allocation": (
                "Stricter gate: no material conditional claims, beta/AI/peer/adversarial reliability flags, "
                "and clean reconciliation."
            ),
            "manual_review_required": "An analyst must review flagged limitations before downstream portfolio decisions.",
        },
    }
