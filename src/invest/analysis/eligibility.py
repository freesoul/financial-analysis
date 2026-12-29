"""Explicit research capability and portfolio eligibility statuses based on evidence and model quality."""

from __future__ import annotations

import math

from ..resources import data_json

_ELIGIBILITY_CLAIM_RULES = data_json("analysis/financial_claim_rules.json")
_OPTIONAL_CLAIM_ITEMS = frozenset(_ELIGIBILITY_CLAIM_RULES["optional_claim_items"])
_ASSET_CLAIM_ITEMS = frozenset(_ELIGIBILITY_CLAIM_RULES["asset_claim_items"])
_REQUIRED_CLAIM_ITEMS = frozenset(_ELIGIBILITY_CLAIM_RULES["required_claim_items"])
_UNRESOLVED_CLAIM_STATUSES = frozenset(_ELIGIBILITY_CLAIM_RULES["eligibility_unresolved_statuses"])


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
    evidence_by_id=None,
    adversarial_validation: dict | None = None,
    adversarial_context: dict | None = None,
    assumptions=None,
    actuals=None,
    revalidation=None,
    forecast=None,
) -> dict:
    """Compute transparent eligibility flags without requiring optional external consensus."""
    _adversarial_actuals_param = actuals
    actuals = provenance.get("actuals") or {}
    required_actuals_present = all(actuals.get(key) is not None for key in ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares"))
    unresolved_statuses = set(_ELIGIBILITY_CLAIM_RULES["required_claim_unresolved_statuses"])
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
    raw_high_challenges = [c for c in (adversarial.get("material_challenges") or []) if isinstance(c, dict) and str(c.get("severity", "")).lower() == "high"]
    # WP5 (Milestone 7.5.6): allocation gating uses deterministically validated blocking highs
    # (precomputed validation, adversarial["validation"] from the production adversarial pass, or
    # validator computed here from supplied context / challenge content). Raw counts stay visible.
    _ctx = adversarial_context if isinstance(adversarial_context, dict) else {}
    _evidence = evidence_by_id if evidence_by_id is not None else _ctx.get("evidence_by_id", _ctx.get("evidence"))
    _assumptions = assumptions if assumptions is not None else _ctx.get("assumptions")
    _actuals_ctx = _adversarial_actuals_param if _adversarial_actuals_param is not None else _ctx.get("actuals", actuals)
    _revalidation_ctx = revalidation if revalidation is not None else _ctx.get("revalidation")
    _forecast_ctx = forecast
    if _forecast_ctx is None:
        if isinstance(_ctx.get("forecast"), dict):
            _forecast_ctx = _ctx["forecast"]
        else:
            _forecast_ctx = {}
            if _ctx.get("forecast_warnings"):
                _forecast_ctx["forecast_warnings"] = _ctx["forecast_warnings"]
            if _ctx.get("missing_evidence"):
                _forecast_ctx["missing_evidence"] = _ctx["missing_evidence"]
    validation = None
    validation_source = "legacy_raw"
    _provided = adversarial_validation if isinstance(adversarial_validation, dict) else None
    _embedded = adversarial.get("validation") if isinstance(adversarial.get("validation"), dict) else None
    for _candidate, _source in ((_provided, "provided"), (_embedded, "adversarial_validation")):
        if _candidate and _candidate.get("schema") == "adversarial_review_validation_v1":
            validation = _candidate
            validation_source = _source
            break
    if validation is None:
        # Deterministic content-based validation always runs; supplied context (evidence registry,
        # assumptions, actuals, revalidation corrections) corroborates it when available. A legacy
        # caller without context therefore still downgrades content-unsupported highs, while
        # quantified material highs validated from content alone remain blocking.
        from .economic_validation import validate_adversarial_review  # pylint: disable=import-outside-toplevel

        validation = validate_adversarial_review(
            adversarial,
            evidence_by_id=_evidence,
            assumptions=_assumptions,
            actuals=_actuals_ctx if _actuals_ctx is not None else actuals,
            revalidation=_revalidation_ctx,
            forecast=_forecast_ctx or None,
        )
        validation_source = "computed_from_context"
    if validation is not None:
        _vrows = validation.get("challenges") if isinstance(validation.get("challenges"), list) else []
        blocking_high_challenges = [row for row in _vrows if isinstance(row, dict) and row.get("blocking")]
        blocking_high_count = len(blocking_high_challenges) if _vrows else int(validation.get("blocking_high_count") or 0)
        validated_high_count = int(validation.get("validated_high_count") or blocking_high_count)
        # Credible-but-unproven challenges (WP5 fix): validated medium rows the validator flags for
        # manual review/sensitivity. They are not blocking highs, but they must never read as
        # harmless: allocation is blocked and manual review is required until resolved with evidence.
        credible_challenges = [row for row in _vrows if isinstance(row, dict) and row.get("credible_unresolved")]
        credible_count = len(credible_challenges) if _vrows else int(validation.get("credible_unresolved_count") or 0)
    else:
        blocking_high_challenges = raw_high_challenges
        blocking_high_count = len(raw_high_challenges)
        validated_high_count = blocking_high_count
        credible_challenges = []
        credible_count = 0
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
    domain_signoff_outstanding = bool(valuation.get("domain_signoff_outstanding"))
    valuation_financially_defensible = bool(
        valuation_mathematically_computed and financially_reconciled and forecast_economically_supported and not point_refused and not cost_cap_refused and not valuation.get("refused")
        and not domain_signoff_outstanding
    )
    analytical_blockers = []
    if point_refused:
        analytical_blockers.append("unbounded_senior_claims_point_estimate_refused")
    if cost_cap_refused:
        analytical_blockers.append("cost_of_capital_reliability_refused")
    if valuation.get("refused"):
        analytical_blockers.append(f"valuation_refused:{valuation.get('refusal_reason') or 'unspecified'}")
    if domain_signoff_outstanding:
        analytical_blockers.append("domain_signoff_outstanding")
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
    if blocking_high_count:
        flags_for_review.append(f"adversarial_high_challenges:{blocking_high_count}")
    if credible_count:
        flags_for_review.append(f"adversarial_credible_unresolved:{credible_count}")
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
        and not blocking_high_count
        and not credible_count
        and adequate_peer
        and model_uncertainty != "high"
        and data_quality != "low"
        and not reconciliation_warnings
    )
    manual_review = bool((not eligible_risk) or flags_for_review or business_risk == "high")

    # WP7 (Milestone 7.5.6): structured, actionable blocker explanations. Publication, risk/manual
    # review, expected-return availability and allocation eligibility are reported as separate
    # decision dimensions and are never conflated into a single flag.
    blocker_explanations: list[dict] = []

    def _add_blocker(code, category, summary, why_it_blocks, minimum_additional_evidence, affected_decisions):
        blocker_explanations.append(
            {
                "code": str(code),
                "category": str(category),
                "summary": str(summary),
                "why_it_blocks": str(why_it_blocks),
                "minimum_additional_evidence": list(minimum_additional_evidence or []),
                "affected_decisions": list(affected_decisions or []),
            }
        )

    if not research_available:
        _research_missing = []
        if evidence_count < 8:
            _research_missing.append(f"evidence records: at least 8 required, currently {evidence_count}")
        if not (research.get("business_model") or {}):
            _research_missing.append("business_model research section from issuer evidence")
        if not ((research.get("financial_position") or {}).get("facts")):
            _research_missing.append("financial_position facts derived from issuer financial evidence")
        _add_blocker(
            "research_insufficient",
            "evidence_gap",
            "Research evidence is insufficient for a defensible valuation.",
            "Without sufficient issuer research the valuation cannot be financially defensible or publishable, and allocation is blocked.",
            _research_missing or ["at least 8 evidence records plus business_model and financial_position facts"],
            ["publication", "expected_return", "allocation", "risk_analysis"],
        )
    if not financially_reconciled:
        _fin_missing = []
        _missing_actuals = [key for key in ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares") if actuals.get(key) is None]
        if _missing_actuals:
            _fin_missing.append("verified actuals for: " + ", ".join(_missing_actuals))
        if unresolved_required:
            _fin_missing.append("resolution of required claims currently unresolved: " + ", ".join(unresolved_required))
        if interim_gap:
            _fin_missing.append("newer interim filing reconciled into the TTM anchor")
        if not has_annual:
            _fin_missing.append("annual filing anchor (10-K/annual statements) reconciled to the bridge actuals")
        _add_blocker(
            "financial_statements_not_reconciled",
            "evidence_gap",
            "Financial statements are not reconciled to the valuation bridge.",
            "An unreconciled anchor undermines every downstream input; publication and allocation are blocked until the statements reconcile.",
            _fin_missing or ["reconciled annual/interim statements with all required bridge actuals verified"],
            ["publication", "expected_return", "allocation", "risk_analysis"],
        )
    if interim_gap:
        _add_blocker(
            "newer_interim_filing_missing_from_anchor",
            "evidence_gap",
            "A newer interim filing exists but is not reflected in the anchor.",
            "The valuation anchor may be stale relative to filed interim statements; manual review is required before allocation.",
            ["interim reconciliation incorporating the newer filed interim period into the TTM anchor"],
            ["manual_review", "allocation"],
        )
    if point_refused:
        _claim_items = list(claims_bounds.get("unresolved_items") or [])
        _add_blocker(
            "unbounded_senior_claims_point_estimate_refused",
            "claim_uncertainty",
            "The point estimate is refused because senior claims are unbounded.",
            "Assuming an unresolved senior claim is zero would fabricate equity value; no authoritative point estimate or allocation is permitted.",
            [f"issuer-specific corroborated bound or verified value for each unresolved claim: {', '.join(_claim_items) if _claim_items else 'see claim_bounds.unresolved_items'}"],
            ["publication", "expected_return", "allocation"],
        )
    if material_claim:
        _claim_items = list(claims_bounds.get("unresolved_items") or [])
        _add_blocker(
            "material_bounded_claim_uncertainty",
            "claim_uncertainty",
            "Bounded unresolved claims are material relative to equity value.",
            "A material claim bound can move the equity value enough that a single point estimate and valuation-driven allocation are not defensible.",
            [
                f"resolution or immaterial corroborated bounds for unresolved claims: {', '.join(_claim_items) if _claim_items else 'unresolved claim items'}",
                f"current total claim bound {claims_bounds.get('total_claim_bound')} against the materiality threshold in claim_bounds_validation",
            ],
            ["publication", "allocation", "manual_review"],
        )
    if bridge_conditional and not bounded_optional_claims:
        _add_blocker(
            "conditional_claim_bridge",
            "claim_uncertainty",
            "The EV-to-equity claim bridge is conditional and not affirmatively bounded as immaterial.",
            "Publication as an authoritative point estimate requires validated complete bounds; a conditional bridge keeps the valuation conditional.",
            [
                f"complete validated claim bounds satisfying claim_bounds_validation; outstanding blockers: {', '.join(claim_bounds_validation['blockers'][:8]) if claim_bounds_validation['blockers'] else 'claim bridge evidence'}"  # noqa: E501
            ],
            ["publication", "allocation", "manual_review"],
        )
    if unassessed_unresolved_claims and not (bridge_conditional and not bounded_optional_claims):
        _add_blocker(
            "unassessed_unresolved_claims",
            "claim_uncertainty",
            "Unresolved claims have no explicit materiality assessment.",
            "Missing materiality evidence never implies immateriality; the valuation stays conditional until materiality is assessed.",
            [f"explicit materiality assessment (threshold, basis and computed materiality) for unresolved claims: {', '.join(claims_bounds.get('unresolved_items') or [])}"],
            ["publication", "allocation"],
        )
    if bounded_optional_claims:
        _add_blocker(
            "bounded_optional_claim_uncertainty",
            "claim_uncertainty",
            "Optional claims are validated as completely and immaterially bounded.",
            "The estimate is publishable with disclosure, but manual review is required and valuation-driven allocation is not automatic.",
            [f"analyst confirmation of the bounded range for: {', '.join(claims_bounds.get('unresolved_items') or [])}"],
            ["manual_review", "allocation"],
        )
    if provenance.get("fx_ads_low_confidence"):
        _add_blocker(
            "low_confidence_fx_ads_translation",
            "evidence_gap",
            "FX/ADS translation confidence is low.",
            "A low-confidence currency or depositary-receipt translation makes the per-share value conditional and blocks allocation.",
            ["verified FX rate and, for depositary receipts, a verified ADS conversion ratio in the valuation currency"],
            ["publication", "allocation"],
        )
    if cost_cap_refused:
        _add_blocker(
            "cost_of_capital_reliability_refused",
            "model_uncertainty",
            "The cost-of-capital reliability check refuses a central estimate.",
            "Narrow WACC/terminal spreads or excessive terminal sensitivity make a single central value unreliable; only conditional scenarios remain.",
            ["WACC/terminal-growth sensitivity within reliability thresholds (spread, terminal share and beta reliability), or an explicitly reviewed conditional-scenario treatment"],
            ["publication", "expected_return", "allocation"],
        )
    if valuation.get("refused"):
        _add_blocker(
            f"valuation_refused:{valuation.get('refusal_reason') or 'unspecified'}",
            "intrinsic_valuation",
            "The intrinsic valuation was refused.",
            "No authoritative value exists to publish or allocate from until the refusal reason is resolved.",
            [f"resolution of valuation refusal: {valuation.get('refusal_reason') or 'unspecified'}"],
            ["publication", "expected_return", "allocation", "risk_analysis"],
        )
    elif not valuation_available:
        _add_blocker(
            "valuation_unavailable",
            "intrinsic_valuation",
            "No usable intrinsic valuation method produced a value.",
            "Expected returns and allocation require an independently computed valuation; its absence blocks both.",
            ["at least one applicable independent valuation method producing a value from reconciled actuals"],
            ["publication", "expected_return", "allocation"],
        )
    if domain_signoff_outstanding:
        _add_blocker(
            "domain_signoff_outstanding",
            "intrinsic_valuation",
            "The specialized valuation remains diagnostic pending independent domain sign-off.",
            "A computed value does not establish that the method and source inputs are suitable for publication.",
            ["independent written approval of the method and source sufficiency for this specialized valuation"],
            ["publication", "expected_return", "allocation", "risk_analysis"],
        )
    for _failure in economic_failures:
        _add_blocker(
            f"economic_validation:{_failure}",
            "model_uncertainty",
            f"Economic validation failed: {_failure}.",
            "A material economic inconsistency in the forecast means the accepted inputs cannot support an authoritative valuation.",
            [f"evidence-backed mechanism resolving the material validation failure '{_failure}' (historical/peer-consistent assumption with cited evidence)"],
            ["publication", "expected_return", "allocation"],
        )
    if forecast_material_failure:
        _add_blocker(
            "forecast_material_validation_failure",
            "model_uncertainty",
            "The forecast could not be reconstructed/re-validated.",
            "A rebuild failure is a material validation failure; publication is conditional/refused rather than authoritative.",
            ["a forecast that rebuilds and passes deterministic economic validation with evidence-backed mechanisms"],
            ["publication", "expected_return", "allocation"],
        )
    if unresolved_forecast_disagreement:
        _add_blocker(
            "unresolved_forecast_disagreement",
            "forecast_disagreement",
            "A material independent-vs-guidance forecast disagreement is unresolved.",
            "Automatic valuation-driven allocation is not permitted until the disagreement is explicitly reviewed; research remains available.",
            ["explicit analyst review reconciling the independent forecast against guidance/evidence for the disagreeing metrics"],
            ["allocation", "manual_review"],
        )
    elif forecast_manual_review:
        _add_blocker(
            "forecast_manual_review_required",
            "forecast_disagreement",
            "Forecast adoption requires explicit manual review.",
            "Automatic valuation-driven allocation is not permitted until the forecast review is completed.",
            ["explicit forecast adoption review addressing: " + (", ".join(forecast_review_reasons) if forecast_review_reasons else "forecast_manual_review_required")],
            ["allocation", "manual_review"],
        )
    if blocking_high_count:
        if validation is not None and isinstance(validation.get("challenges"), list) and validation["challenges"]:
            _adv_rows = [
                {
                    "challenge_index": row.get("challenge_index"),
                    "assumption_metric": row.get("assumption_metric"),
                    "effective_severity": row.get("effective_severity"),
                    "basis_summary": row.get("materiality_basis") or str((row.get("raw") or {}).get("challenge") or "")[:300],
                    "suggested_review": row.get("suggested_review"),
                    "evidence_ids_valid": list(row.get("evidence_ids_valid") or []),
                }
                for row in validation["challenges"]
                if isinstance(row, dict) and row.get("blocking")
            ]
        else:
            _adv_rows = [
                {
                    "challenge_index": idx,
                    "assumption_metric": row.get("assumption_metric") or row.get("metric"),
                    "effective_severity": str(row.get("severity") or "high").lower(),
                    "basis_summary": str(row.get("challenge") or "")[:300],
                    "suggested_review": row.get("suggested_review"),
                    "evidence_ids_valid": list(row.get("evidence_ids") or []),
                }
                for idx, row in enumerate(raw_high_challenges)
            ]
        _add_blocker(
            f"adversarial_blocking_high_challenges:{blocking_high_count}",
            "model_uncertainty",
            f"{blocking_high_count} validated material high-severity adversarial challenge(s) remain blocking.",
            "A validated material challenge to a forecast assumption requires manual review and blocks valuation-driven allocation until resolved with evidence.",
            _adv_rows,
            ["allocation", "manual_review"],
        )
    if credible_count:
        _credible_rows = [
            {
                "challenge_index": row.get("challenge_index"),
                "assumption_metric": row.get("assumption_metric"),
                "effective_severity": row.get("effective_severity"),
                "basis_summary": row.get("materiality_basis") or str((row.get("raw") or {}).get("challenge") or "")[:300],
                "suggested_review": row.get("suggested_review"),
                "evidence_ids_valid": list(row.get("evidence_ids_valid") or []),
            }
            for row in credible_challenges
            if isinstance(row, dict)
        ] or [{"challenge_index": None, "basis_summary": f"{credible_count} credible unresolved adversarial challenge(s)"}]
        _add_blocker(
            f"adversarial_credible_unresolved_challenges:{credible_count}",
            "model_uncertainty",
            f"{credible_count} credible but unproven adversarial challenge(s) require manual review/sensitivity.",
            "The challenge is specific and evidence/context-linked but lacks sufficient proof for a blocking high; it must be resolved with evidence or explicit sensitivity before valuation-driven allocation, never silently cleared.",  # noqa: E501
            _credible_rows,
            ["allocation", "manual_review"],
        )
    if peer_inadequate:
        _peer_parts = []
        for _bname, _basket in peer_baskets.items():
            if isinstance(_basket, dict):
                _rows = _basket.get("peers") if isinstance(_basket.get("peers"), list) else []
                _included = sum(1 for _r in _rows if isinstance(_r, dict) and _r.get("included", True)) if _rows else _basket.get("included_count", 0)
                _peer_parts.append(f"{_bname}: {_included} included peer(s), adequate={bool(_basket.get('adequate'))}")
        _add_blocker(
            "inadequate_peer_sample",
            "peer_coverage",
            "No adequate peer basket supports relative valuation.",
            "Without an adequate peer basket the relative-valuation cross-check is unreliable and allocation is blocked.",
            ["an adequate peer basket under the existing basket adequacy criteria (actual: " + ("; ".join(_peer_parts) if _peer_parts else "no peer baskets") + ")"],
            ["allocation", "manual_review"],
        )
    if critical_causes:
        _add_blocker(
            "investment_initiation_blocked",
            "risk_governance",
            "Critical red-flag causes block investment initiation.",
            "A model cannot clear its own critical finding; purchase actions remain blocked pending analyst review.",
            [f"analyst review resolving critical red-flag causes: {', '.join(str(c) for c in critical_causes)}"],
            ["allocation", "manual_review", "risk_analysis"],
        )
    if review_causes or purchase == "manual_review":
        _add_blocker(
            "redflag_manual_review_required",
            "manual_review",
            "Red-flag assessment requires manual review before adding capital.",
            "Manual-review red-flag causes must be reviewed by an analyst before any purchase or allocation increase.",
            [f"analyst review of red-flag manual-review causes: {', '.join(str(c) for c in (review_causes or [])) or purchase}"],
            ["allocation", "manual_review"],
        )
    if coverage_incomplete:
        _add_blocker(
            "redflag_coverage_insufficient",
            "redflag_coverage",
            "Red-flag coverage is incomplete or unassessed.",
            "Incomplete risk coverage cannot be read as healthy; allocation is restricted until coverage is sufficient.",
            [
                f"sufficient red-flag coverage (current overall={coverage.get('overall')}, purchase={purchase}, assessed_fraction={coverage.get('assessed_fraction')}); unassessed categories must be assessed from evidence, not assumed clear"  # noqa: E501
            ],
            ["allocation", "manual_review", "risk_analysis"],
        )
    if material_ai_instability:
        _add_blocker(
            "material_ai_instability",
            "model_uncertainty",
            "Material AI generation instability was detected.",
            "Unstable AI inputs cannot support automatic allocation until the unstable metrics are reconciled on evidence.",
            [
                "evidence-based reconciliation of unstable AI-generated metrics: " + ", ".join(stability.get("material_unstable_metrics") or [])
                if stability
                else "evidence-based reconciliation of unstable AI metrics"
            ],
            ["allocation", "manual_review"],
        )
    if primary_outside:
        _add_blocker(
            "primary_outside_stability_range",
            "model_uncertainty",
            "The primary estimate lies outside the observed stability range.",
            "An out-of-range primary estimate requires evidence-based reconciliation before allocation.",
            ["evidence-based reconciliation explaining why the primary estimate sits outside the independent-generation range"],
            ["allocation", "manual_review"],
        )
    if short_window_beta:
        _add_blocker(
            "short_window_fallback_beta",
            "model_uncertainty",
            "A short-window fallback beta was used.",
            "The fallback beta is low reliability for valuation-driven sizing; allocation requires a verified beta or explicit review.",
            ["verified beta (full-window/provider beta) or explicit analyst acceptance of the short-window fallback with sensitivity"],
            ["allocation", "manual_review"],
        )
    if data_quality == "low":
        _add_blocker(
            "low_financial_data_quality",
            "evidence_gap",
            "Financial data quality is assessed low.",
            "Low-quality financial data undermines the valuation anchor and blocks allocation.",
            ["reconciled financial data of at least medium assessed quality (complete annual/interim statements)"],
            ["allocation", "manual_review", "risk_analysis"],
        )
    if model_uncertainty == "high":
        _add_blocker(
            "high_model_uncertainty",
            "model_uncertainty",
            "Model uncertainty is assessed high.",
            "High model uncertainty blocks valuation-driven allocation until the dominant uncertainty drivers are reduced or explicitly reviewed.",
            ["reduced or explicitly reviewed dominant model-uncertainty drivers (see confidence.category_assessment.model_uncertainty.issues)"],
            ["allocation", "manual_review"],
        )
    if business_risk == "high":
        _add_blocker(
            "high_company_business_risk",
            "risk_governance",
            "Company business risk is assessed high.",
            "High business risk requires manual review before any allocation decision.",
            ["explicit analyst review of high business-risk drivers (see confidence.category_assessment.company_business_risk.issues)"],
            ["manual_review", "allocation"],
        )
    if reconciliation_warnings:
        _add_blocker(
            "reconciliation_warnings",
            "evidence_gap",
            f"{len(reconciliation_warnings)} annual reconciliation warning(s) are present.",
            "Unresolved reconciliation warnings keep the anchor from being clean; allocation requires their resolution or explicit review.",
            [f"resolution of {len(reconciliation_warnings)} reconciliation warning(s) between SEC filings and provider data"],
            ["allocation", "manual_review"],
        )
    if economic_revisions:
        _rev_metrics = sorted({str(row.get("metric")) for row in economic_revisions if isinstance(row, dict) and row.get("metric")})
        _add_blocker(
            "economic_validation_revisions",
            "model_uncertainty",
            "Economic validation revised forecast assumptions.",
            "Revised assumptions require manual review of the revision basis before valuation-driven allocation.",
            ["analyst review of economic-validation revisions" + (f" for metrics: {', '.join(_rev_metrics)}" if _rev_metrics else "")],
            ["allocation", "manual_review"],
        )
    _allocation_eligible_final = bool(eligible_allocation and point_estimate_publishable and not manual_review and not valuation.get("refused"))
    _codes_for = lambda decision: [b["code"] for b in blocker_explanations if decision in b["affected_decisions"]]  # noqa: E731
    decision_dimensions = {
        "publication_decision": {
            "status": "publishable" if point_estimate_publishable else "withheld",
            "point_estimate_publishable": bool(point_estimate_publishable),
            "conditional_valuation": bool(conditional_valuation),
            "reasons": _codes_for("publication"),
            "analytical_blockers": list(analytical_blockers),
        },
        "risk_and_manual_review": {
            "manual_review_required": bool(manual_review),
            "eligible_for_portfolio_risk_analysis": bool(eligible_risk),
            "reasons": _codes_for("manual_review") or _codes_for("risk_analysis"),
        },
        "expected_return_availability": {
            "status": "publishable_valuation_available" if point_estimate_publishable else ("diagnostic_only" if valuation_mathematically_computed else "unavailable"),
            "valuation_available": bool(valuation_available),
            "point_estimate_publishable": bool(point_estimate_publishable),
            "limits": _codes_for("expected_return") or _codes_for("publication"),
        },
        "allocation_eligibility": {
            "eligible_for_valuation_driven_allocation": bool(_allocation_eligible_final),
            "blocking_codes": _codes_for("allocation"),
        },
    }
    _minimum_all: list = []
    for _blocker in blocker_explanations:
        for _item in _blocker["minimum_additional_evidence"]:
            if _item not in _minimum_all:
                _minimum_all.append(_item)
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
        "blocker_explanations": blocker_explanations,
        "decision_dimensions": decision_dimensions,
        "minimum_additional_evidence": _minimum_all,
        "adversarial_validation": validation,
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
            "high_adversarial_challenges": len(raw_high_challenges),
            "raw_high_adversarial_challenges": len(raw_high_challenges),
            "validated_high_adversarial_challenges": validated_high_count,
            "blocking_high_adversarial_challenges": blocking_high_count,
            "credible_unresolved_adversarial_challenges": credible_count,
            "manual_review_adversarial_challenges": int((validation or {}).get("manual_review_challenge_count") or (blocking_high_count + credible_count)) if validation else blocking_high_count,
            "material_high_adversarial_challenges": int((validation or {}).get("material_high_count") or validated_high_count) if validation else blocking_high_count,
            "adversarial_validation_source": validation_source,
            "adversarial_validation_summary": (
                {
                    "schema": validation.get("schema"),
                    "raw_verdict": validation.get("raw_verdict"),
                    "verdict": validation.get("verdict"),
                    "raw_challenge_count": validation.get("raw_challenge_count"),
                    "raw_high_count": validation.get("raw_high_count"),
                    "validated_high_count": validation.get("validated_high_count"),
                    "blocking_high_count": validation.get("blocking_high_count"),
                    "credible_unresolved_count": validation.get("credible_unresolved_count", credible_count),
                    "material_high_count": validation.get("material_high_count"),
                    "no_material_challenge_justified": validation.get("no_material_challenge_justified"),
                }
                if validation
                else None
            ),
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
