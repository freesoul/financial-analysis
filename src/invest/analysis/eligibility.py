"""Explicit research capability and portfolio eligibility statuses based on evidence and model quality."""

from __future__ import annotations

import math

_OPTIONAL_CLAIM_ITEMS = frozenset(
    {
        "lease_claim",
        "finance_lease_liabilities",
        "operating_lease_liabilities",
        "short_term_investments",
        "minority_interest",
        "preferred_stock",
        "nonoperating_assets",
        "other_claims",
    }
)
_ASSET_CLAIM_ITEMS = frozenset({"short_term_investments", "nonoperating_assets"})
_REQUIRED_CLAIM_ITEMS = frozenset({"cash_and_equivalents", "total_debt", "diluted_shares"})
_UNRESOLVED_CLAIM_STATUSES = frozenset({"missing_unresolved", "missing_immaterial"})


def _is_finite_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _close_enough(left: float, right: float, *, rel: float = 1e-4, absolute: float = 1e-6) -> bool:
    return abs(left - right) <= max(absolute, rel * max(abs(left), abs(right), 1.0))


def validate_bounded_claim_evidence(
    claims_bounds: dict | None,
    *,
    valuation: dict | None = None,
    provenance: dict | None = None,
    unresolved_required_claims: list[str] | None = None,
) -> dict:
    """Validate affirmative evidence that unresolved claims are completely and immaterially bounded.

    Publication of an unfavourable optional-claim bridge requires positive evidence for: valid
    claim identities, one complete applicable bound per unresolved claim, finite and correctly
    ordered bounds/equity/per-share ranges, compatible valuation currency and millions scale,
    an explicit materiality assessment with a finite threshold and base equity, no unresolved
    required claims, and no unbounded claims. Missing legacy fields are never treated as
    immaterial or ordered.
    """
    valuation = valuation or {}
    provenance = provenance or {}
    blockers: list[str] = []
    checks: dict = {
        "claim_identity_valid": False,
        "applicable_bounds_complete": False,
        "bounds_finite_nonnegative": False,
        "bounds_correctly_ordered": False,
        "currency_compatible": False,
        "scale_compatible": False,
        "materiality_explicit": False,
        "no_unresolved_required_claims": False,
        "no_unbounded_claims": False,
    }
    result = {
        "valid": False,
        "blockers": blockers,
        "checks": checks,
        "unresolved_items": [],
        "total_claim_bound": None,
        "material": True,
        "bounded_range": None,
    }
    if not isinstance(claims_bounds, dict) or not claims_bounds:
        blockers.append("claim_bounds_missing_or_legacy")
        return result

    unresolved_raw = claims_bounds.get("unresolved_items")
    if not isinstance(unresolved_raw, list) or not unresolved_raw:
        blockers.append("unresolved_items_missing_or_empty")
        unresolved: list[str] = []
    else:
        unresolved = [item for item in unresolved_raw if isinstance(item, str) and item.strip()]
        if len(unresolved) != len(unresolved_raw):
            blockers.append("invalid_claim_identity_non_string_or_empty")
        duplicates = sorted({item for item in unresolved if unresolved.count(item) > 1})
        if duplicates:
            blockers.append("duplicate_claim_identity:" + ",".join(duplicates))
        invalid_items = sorted({item for item in unresolved if item not in _OPTIONAL_CLAIM_ITEMS or item in _REQUIRED_CLAIM_ITEMS})
        if invalid_items:
            blockers.append("invalid_or_required_claim_identity:" + ",".join(invalid_items))
        checks["claim_identity_valid"] = bool(unresolved) and not invalid_items and not duplicates and len(unresolved) == len(unresolved_raw)
    result["unresolved_items"] = unresolved

    # No unresolved required claims: explicit required-claim argument plus claim statuses.
    required_unresolved = sorted(set(unresolved_required_claims or []) & _REQUIRED_CLAIM_ITEMS)
    actuals_statuses = ((provenance.get("actuals") or {}).get("claim_statuses") or {}) if isinstance(provenance, dict) else {}
    if isinstance(actuals_statuses, dict):
        for key in _REQUIRED_CLAIM_ITEMS:
            if key in actuals_statuses and str(actuals_statuses.get(key)) in _UNRESOLVED_CLAIM_STATUSES:
                required_unresolved.append(key)
    required_unresolved = sorted(set(required_unresolved))
    if required_unresolved:
        blockers.append("unresolved_required_claims:" + ",".join(required_unresolved))
    else:
        checks["no_unresolved_required_claims"] = True

    # No unbounded claims at all (a materiality verdict for an unbounded claim is impossible).
    unbounded_items = claims_bounds.get("unbounded_items")
    if unbounded_items:
        blockers.append("unbounded_claims_present")
    else:
        checks["no_unbounded_claims"] = True

    # Validate complete applicable bounds records.
    claim_records = claims_bounds.get("claim_bounds")
    asset_records = claims_bounds.get("asset_bounds")
    if not isinstance(claim_records, list) or not isinstance(asset_records, list):
        blockers.append("bound_lists_missing_or_malformed")
        claim_records = claim_records if isinstance(claim_records, list) else []
        asset_records = asset_records if isinstance(asset_records, list) else []
    bounds_currency = str(claims_bounds.get("currency") or "").strip().upper() or None
    bounds_unit = str(claims_bounds.get("unit") or "").strip() or None
    bounds_scale = str(claims_bounds.get("scale") or "").strip().lower() or None
    seen: dict[str, str] = {}
    record_errors: list[str] = []
    all_finite_nonnegative = True
    claim_total = 0.0
    asset_total = 0.0
    for list_name, records, expected_role in (("claim_bounds", claim_records, "claim"), ("asset_bounds", asset_records, "asset")):
        for index, record in enumerate(records):
            if not isinstance(record, dict):
                record_errors.append(f"{list_name}[{index}]:not_a_record")
                all_finite_nonnegative = False
                continue
            item = record.get("item")
            if not isinstance(item, str) or not item.strip() or item not in _OPTIONAL_CLAIM_ITEMS:
                record_errors.append(f"{list_name}[{index}]:invalid_claim_identity")
                continue
            if item in seen:
                record_errors.append(f"duplicate_bound:{item}")
                continue
            seen[item] = expected_role
            expected_item_role = "asset" if item in _ASSET_CLAIM_ITEMS else "claim"
            if expected_item_role != expected_role:
                record_errors.append(f"role_mismatch:{item}:{list_name}")
            bound = record.get("bound")
            if not _is_finite_number(bound) or float(bound) < 0:
                record_errors.append(f"non_finite_or_negative_bound:{item}")
                all_finite_nonnegative = False
            else:
                if expected_role == "asset":
                    asset_total += float(bound)
                else:
                    claim_total += float(bound)
            method = str(record.get("method") or "").strip()
            status = str(record.get("status") or "").strip()
            if method == "unbounded" or status == "unbounded":
                record_errors.append(f"unbounded_bound_item:{item}")
            if not method and status != "not_a_claim":
                record_errors.append(f"missing_bound_method:{item}")
            if not str(record.get("basis") or "").strip():
                record_errors.append(f"missing_bound_basis:{item}")
            record_currency = str(record.get("currency") or "").strip().upper() or None
            record_unit = str(record.get("unit") or "").strip() or None
            if not record_currency or (bounds_currency and record_currency != bounds_currency):
                record_errors.append(f"record_currency_mismatch:{item}")
            if not record_unit or (bounds_unit and record_unit != bounds_unit):
                record_errors.append(f"record_unit_mismatch:{item}")
    if any(err.startswith("unbounded_bound_item:") for err in record_errors) and checks["no_unbounded_claims"]:
        checks["no_unbounded_claims"] = False
        if "unbounded_claims_present" not in blockers:
            blockers.append("unbounded_claims_present")
    expected_items = set(unresolved)
    seen_items = set(seen)
    missing_bounds = sorted(expected_items - seen_items)
    extra_bounds = sorted(seen_items - expected_items)
    if missing_bounds:
        record_errors.append("missing_bounds:" + ",".join(missing_bounds))
    if extra_bounds:
        record_errors.append("unexpected_bounds:" + ",".join(extra_bounds))
    checks["applicable_bounds_complete"] = not missing_bounds and not extra_bounds and bool(unresolved)
    checks["bounds_finite_nonnegative"] = all_finite_nonnegative and not any(
        err.startswith(("non_finite_or_negative_bound", "bound", "missing_bound")) and "basis" not in err for err in record_errors if "non_finite" in err or "negative_bound" in err
    )
    blockers.extend(record_errors)
    if not checks["applicable_bounds_complete"]:
        blockers.append("applicable_bounds_incomplete")

    # Totals, finiteness and ordering / scale consistency.
    total_claim = claims_bounds.get("total_claim_bound")
    total_asset = claims_bounds.get("total_asset_bound")
    base_equity = claims_bounds.get("base_equity_value")
    low_equity = claims_bounds.get("low_equity_value")
    high_equity = claims_bounds.get("high_equity_value")
    low_ps = claims_bounds.get("low_value_per_share")
    high_ps = claims_bounds.get("high_value_per_share")
    shares = claims_bounds.get("shares")
    numeric_fields = {
        "total_claim_bound": total_claim,
        "total_asset_bound": total_asset,
        "base_equity_value": base_equity,
        "low_equity_value": low_equity,
        "high_equity_value": high_equity,
        "low_value_per_share": low_ps,
        "high_value_per_share": high_ps,
        "shares": shares,
    }
    non_finite_fields = [name for name, value in numeric_fields.items() if not _is_finite_number(value)]
    if non_finite_fields:
        blockers.append("non_finite_or_missing_bounds_fields:" + ",".join(sorted(non_finite_fields)))
    else:
        result["total_claim_bound"] = float(total_claim)
        if float(total_claim) < 0 or float(total_asset) < 0:
            blockers.append("negative_bound_total")
        if not _close_enough(float(total_claim), claim_total):
            blockers.append("total_claim_bound_mismatch")
        if not _close_enough(float(total_asset), asset_total):
            blockers.append("total_asset_bound_mismatch")
        if float(base_equity) <= 0 or float(shares) <= 0:
            blockers.append("base_equity_or_shares_non_positive")
        ordered = float(low_equity) <= float(base_equity) + 1e-6 and float(base_equity) <= float(high_equity) + 1e-6 and float(low_ps) <= float(high_ps) + 1e-9
        scale_consistent = _close_enough(float(low_equity), float(low_ps) * float(shares)) and _close_enough(float(high_equity), float(high_ps) * float(shares))
        base_ps = valuation.get("base_value_per_share")
        if _is_finite_number(base_ps):
            scale_consistent = scale_consistent and _close_enough(float(base_equity), float(base_ps) * float(shares))
            ordered = ordered and float(low_ps) <= float(base_ps) + 1e-6 and float(base_ps) <= float(high_ps) + 1e-6
        if not ordered:
            blockers.append("bounds_not_correctly_ordered")
        if not scale_consistent:
            blockers.append("bounds_scale_inconsistent_with_equity_or_shares")
        checks["bounds_correctly_ordered"] = ordered and scale_consistent
        result["bounded_range"] = {
            "low_value_per_share": float(low_ps),
            "base_value_per_share": float(base_ps) if _is_finite_number(base_ps) else None,
            "high_value_per_share": float(high_ps),
            "low_equity_value": float(low_equity),
            "high_equity_value": float(high_equity),
        }

    # Currency and scale compatibility with the valuation.
    valuation_currency = str(valuation.get("valuation_currency") or valuation.get("currency") or "").strip().upper() or None
    valuation_unit = str(valuation.get("unit") or "").strip() or None
    expected_unit = valuation_unit or (f"{valuation_currency}_m" if valuation_currency else None)
    currency_ok = bool(bounds_currency and valuation_currency and bounds_currency == valuation_currency)
    if not bounds_currency:
        blockers.append("bounds_currency_missing")
    if not valuation_currency:
        blockers.append("valuation_currency_missing")
    if bounds_currency and valuation_currency and bounds_currency != valuation_currency:
        blockers.append(f"bounds_currency_mismatch:{bounds_currency}!={valuation_currency}")
    checks["currency_compatible"] = currency_ok
    scale_ok = bool(bounds_unit and expected_unit and bounds_unit == expected_unit and bounds_scale in {"million", "millions", "m"})
    if not bounds_unit or not expected_unit:
        blockers.append("bounds_unit_missing")
    if bounds_scale not in {"million", "millions", "m"}:
        blockers.append("bounds_scale_not_millions")
    if bounds_unit and expected_unit and bounds_unit != expected_unit:
        blockers.append(f"bounds_unit_mismatch:{bounds_unit}!={expected_unit}")
    checks["scale_compatible"] = scale_ok

    # Explicit materiality assessment (missing must never imply immaterial).
    materiality_assessed = claims_bounds.get("materiality_assessed")
    threshold = claims_bounds.get("materiality_threshold")
    materiality_basis = str(claims_bounds.get("materiality_basis") or "").strip()
    material_flag = claims_bounds.get("claim_bounds_material")
    materiality_problems: list[str] = []
    if materiality_assessed is not True:
        materiality_problems.append("materiality_assessed_missing")
    if not _is_finite_number(threshold) or not (0 < float(threshold) < 1):
        materiality_problems.append("materiality_threshold_invalid")
    if not materiality_basis:
        materiality_problems.append("materiality_basis_missing")
    if not isinstance(material_flag, bool):
        materiality_problems.append("claim_bounds_material_missing_or_non_boolean")
    explicit_materiality = not materiality_problems
    if explicit_materiality and _is_finite_number(base_equity) and _is_finite_number(total_claim):
        computed_material = abs(float(total_claim)) > max(1e-6, float(threshold) * abs(float(base_equity)))
        if material_flag is not computed_material:
            materiality_problems.append("claim_bounds_material_inconsistent_with_threshold")
            explicit_materiality = False
        material = bool(computed_material)
    else:
        material = True
    result["material"] = material
    checks["materiality_explicit"] = explicit_materiality
    blockers.extend(materiality_problems)
    if explicit_materiality and material:
        blockers.append("material_claim_bound")

    result["valid"] = bool(not blockers and all(checks.values()))
    return result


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
    forecast_reconciliation: dict | None = None,
    forecast_adoption_policy: dict | None = None,
) -> dict:
    """Compute transparent eligibility flags without requiring optional external consensus."""
    actuals = provenance.get("actuals") or {}
    required_actuals_present = all(actuals.get(key) is not None for key in ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares"))
    unresolved_statuses = {
        "missing_unresolved",
        "missing_immaterial",
        "no_disclosure_detected",
        "incomplete_document_extraction",
        "unresolved_material_uncertainty",
        "conflicting",
        "stale",
    }
    unresolved_required = [key for key in ("cash_and_equivalents", "total_debt", "diluted_shares") if (actuals.get("claim_statuses") or {}).get(key) in unresolved_statuses]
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
    # WP5 (Milestone 7.5, hardened): bounded-claim publication requires affirmative, validated
    # evidence (valid identities, complete finite ordered bounds, compatible currency/scale,
    # explicit materiality assessment, no unresolved required or unbounded claims). Missing
    # materiality/bound fields never imply immateriality. Required-claim refusals arrive as
    # point_estimate_refused/refused and are unaffected.
    claim_bounds_validation = validate_bounded_claim_evidence(
        claims_bounds,
        valuation=valuation,
        provenance=provenance,
        unresolved_required_claims=unresolved_required,
    )
    bounded_optional_claims = bool(bridge_conditional and claim_bounds_validation["valid"])
    unresolved_claim_inputs = bool(claims_bounds.get("unresolved_items"))
    unassessed_unresolved_claims = bool(unresolved_claim_inputs and not claim_bounds_validation["checks"].get("materiality_explicit"))
    conditional_valuation = bool(
        (bridge_conditional and not bounded_optional_claims) or material_claim or point_refused or unassessed_unresolved_claims or provenance.get("fx_ads_low_confidence") or cost_cap_refused
    )
    short_window_beta = provenance.get("short_window_beta", False)
    material_ai_instability = bool(stability and stability.get("material_instability_detected"))
    primary_outside = bool(stability and (stability.get("primary_comparison") or {}).get("within_observed_range") is False)
    forecast_reconciliation = forecast_reconciliation or {}
    forecast_adoption_policy = forecast_adoption_policy or {}
    reconciliation_outcomes = set(forecast_reconciliation.get("outcomes") or [])
    unresolved_forecast_disagreement = bool(forecast_reconciliation.get("material_unresolved_disagreement") or "unresolved_disagreement" in reconciliation_outcomes)
    forecast_manual_review = bool(
        unresolved_forecast_disagreement
        or forecast_reconciliation.get("manual_review_required")
        or forecast_adoption_policy.get("manual_review_required")
        or "guidance_more_credible" in reconciliation_outcomes
    )
    forecast_review_reasons = []
    if unresolved_forecast_disagreement:
        forecast_review_reasons.append("material_unresolved_forecast_disagreement")
    if forecast_adoption_policy.get("guidance_recommended_for_revenue") or forecast_adoption_policy.get("guidance_recommended_for_margin"):
        forecast_review_reasons.append("guidance_more_credible_requires_explicit_review")
    if forecast_reconciliation.get("material_unresolved_disagreement") is False and not forecast_review_reasons and forecast_manual_review:
        forecast_review_reasons.append("forecast_manual_review_required")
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
    forecast_material_failure = any(isinstance(check, dict) and (check.get("status") == "material_failure" or check.get("material") is True) for check in forecast_checks)
    forecast_economically_supported = not (material_valuation_rebuild_failure or forecast_material_failure)
    missing_core = not (research_available and financially_reconciled)
    valuation_mathematically_computed = bool(valuation_available)
    valuation_financially_defensible = bool(
        valuation_mathematically_computed and financially_reconciled and forecast_economically_supported and not point_refused and not cost_cap_refused and not valuation.get("refused")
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
    point_estimate_publishable = bool(valuation_mathematically_computed and valuation_financially_defensible and not analytical_blockers and not conditional_valuation)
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
        if claim_bounds_validation["blockers"]:
            flags_for_review.append("claim_bounds_validation_incomplete")
    if material_claim:
        flags_for_review.append("material_bounded_claim_uncertainty")
    if interim_gap:
        flags_for_review.append("newer_interim_filing_missing_from_anchor")
    if short_window_beta:
        flags_for_review.append("short_window_fallback_beta")
    if material_ai_instability:
        flags_for_review.append("material_ai_instability")
    # One primary forecast-review flag for the same underlying unresolved/review condition so
    # downstream allocation is restricted once without double-penalising the same issue.
    if unresolved_forecast_disagreement:
        flags_for_review.append("unresolved_forecast_disagreement")
    elif forecast_manual_review:
        flags_for_review.append("forecast_manual_review_required")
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
        and not unresolved_forecast_disagreement
        and not forecast_manual_review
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
        "claim_bounds_validation": {
            "valid": claim_bounds_validation["valid"],
            "blockers": list(claim_bounds_validation["blockers"]),
            "checks": dict(claim_bounds_validation["checks"]),
            "unresolved_items": list(claim_bounds_validation["unresolved_items"]),
            "total_claim_bound": claim_bounds_validation["total_claim_bound"],
            "material": claim_bounds_validation["material"],
            "bounded_range": claim_bounds_validation["bounded_range"],
        },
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
        "eligible_for_valuation_driven_allocation": bool(eligible_allocation and point_estimate_publishable and not manual_review and not valuation.get("refused")),
        "eligibility_invariants": {
            "allocation_implies_point_estimate_publishable": True,
            "refused_valuation_implies_not_publishable": True,
            "material_economic_failure_implies_not_publishable": True,
            "risk_analysis_independent_of_publication": True,
        },
        "manual_review_required": bool(manual_review),
        "forecast_review_required": forecast_manual_review,
        "forecast_review_reasons": forecast_review_reasons,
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
            "forecast_review_required": forecast_manual_review,
            "forecast_review_reasons": forecast_review_reasons,
            "forecast_reconciliation_outcomes": sorted(reconciliation_outcomes),
            "forecast_adoption_manual_review": bool(forecast_adoption_policy.get("manual_review_required")),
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
            "valuation_financially_defensible": ("Valuation is computed on reconciled financials with an economically supported forecast and no unbounded/unreliable-input refusal."),
            "point_estimate_publishable": "A central point estimate may be published as an authoritative conclusion; false means any computed value is diagnostic only.",
            "conditional_valuation": "Value remains conditional on material/unbounded claims or low-confidence FX/ADS translation.",
            "bounded_claim_uncertainty": (
                "Unresolved optional claims are validated as completely and immaterially bounded (valid identities, "
                "complete finite ordered bounds, compatible currency/scale, explicit materiality assessment, no "
                "unresolved required/unbounded claims); the estimate is publishable with disclosure and manual "
                "review rather than withheld."
            ),
            "claim_bounds_validation": ("Structured affirmative validation evidence for bounded optional claims; missing materiality or bound fields never imply immateriality."),
            "eligible_for_portfolio_risk_analysis": (
                "Valuation is financially defensible on reconciled financials (material economic inconsistencies block risk eligibility); usable for risk inventory with flags."
            ),
            "eligible_for_valuation_driven_allocation": ("Stricter gate: no material conditional claims, beta/AI/peer/adversarial reliability flags, and clean reconciliation."),
            "manual_review_required": "An analyst must review flagged limitations before downstream portfolio decisions.",
            "forecast_review_required": (
                "A material unresolved independent-vs-guidance forecast disagreement or an explicit forecast adoption-review "
                "requirement exists; research remains available and valuation remains diagnostic/conditional, but automatic "
                "valuation-driven allocation is not permitted until reviewed."
            ),
        },
    }
