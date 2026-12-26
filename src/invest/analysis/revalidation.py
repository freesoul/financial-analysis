"""Production revalidation of frozen research/valuation documents (Milestone 7.5.2 WP1).

Shared by isolated component execution (``invest.dev.stages``) and, for cached full research
documents, the portfolio analysis loader. Recomputes claim bounds (including stale metrics),
currency/ADS translation treatment and eligibility from frozen upstream evidence without
launching research or paid AI.
"""

from __future__ import annotations

import copy

from .eligibility import assess_eligibility
from .reliability import _compute_claim_bounds
from .translation import build_eligibility_provenance


def revalidate_components(document: dict) -> dict:
    """Execute current production claim-bound and eligibility logic on a frozen document."""
    fp = document.get("financial_package") or {}
    profile = document.get("profile") or {}
    valuation = document.get("valuation") or {}
    peers = document.get("peers") or {}
    forecast = document.get("forecast") or {}
    stale_metrics = (fp.get("company_inputs") or {}).get("stale_metrics") or {}
    claims_bounds = _compute_claim_bounds(profile, peers, stale_metrics, valuation)
    ads = document.get("ads_ratio_estimate") or fp.get("ads_ratio") or {}
    fx_status = (fp.get("fx_translation") or {}).get("status")
    fdq = fp.get("financial_data_quality") or document.get("financial_data_quality") or {}
    market = document.get("market") or {}
    provenance, translation_treatment = build_eligibility_provenance(
        profile=profile,
        financial_package=fp,
        market=market,
        valuation=valuation,
        document=document,
    )
    # WP5 (Milestone 7.5.6): supply the frozen document evidence registry and any reconciled
    # corrections available in the document so eligibility validates adversarial challenges
    # deterministically (resolved baselines and unsupported highs do not block).
    _evidence_by_id = {record["evidence_id"]: record for record in (document.get("evidence") or []) if isinstance(record, dict) and record.get("evidence_id")}
    _revalidation_ctx = _extract_revalidation_context(document, forecast, fp)
    _adv_assumptions = forecast.get("assumptions") or (forecast.get("economic_validation") or {}).get("accepted_assumptions") or document.get("assumptions") or []
    _adv_actuals = dict((profile.get("actuals") or {}) or ((fp.get("company_inputs") or {}).get("actuals") or {}))
    # Matched-period bridge context for adversarial validation: expose each interim
    # reconciliation quadruple (annual + current YTD - prior YTD = TTM) as keyed actuals so the
    # validator can verify like-for-like period comparisons against the active model instead of
    # treating annual-vs-TTM differences as contradictions.
    _interim = fdq.get("interim_reconciliation") or {}
    if isinstance(_interim, dict):
        for _row in _interim.get("reconciliation") or []:
            if not isinstance(_row, dict) or not _row.get("metric"):
                continue
            _metric = str(_row["metric"])
            for _field, _prefix in (
                ("annual_anchor_m", "bridge_annual_"),
                ("ytd_current_m", "bridge_ytd_current_"),
                ("ytd_prior_m", "bridge_ytd_prior_"),
                ("ttm_m", "bridge_ttm_"),
            ):
                _val = _row.get(_field)
                if isinstance(_val, (int, float)) and not isinstance(_val, bool):
                    _adv_actuals[f"{_prefix}{_metric}_m"] = float(_val)
    _adv_forecast_rows = [
        {k: v for k, v in row.items() if isinstance(v, (int, float, str)) and not isinstance(v, bool)}
        for row in (((forecast.get("base_forecast") or {}).get("rows")) or [])[:3]
        if isinstance(row, dict)
    ]
    eligibility = assess_eligibility(
        evidence_count=len(document.get("evidence") or []),
        research=document.get("research") or {},
        financial_data_quality=fdq,
        valuation=valuation,
        claims_bounds=claims_bounds,
        economic_validation=forecast.get("economic_validation") or {},
        adversarial=forecast.get("adversarial_review") or {},
        peers=peers,
        confidence=document.get("confidence") or {},
        stability=document.get("ai_stability"),
        provenance=provenance,
        redflag_consequences=document.get("redflag_consequences"),
        forecast_reconciliation=(forecast.get("guidance_reconciliation") or document.get("guidance_reconciliation") or {}),
        forecast_adoption_policy=(forecast.get("final_adoption_policy") or (document.get("production_integration") or {}).get("final_adoption_policy") or {}),
        evidence_by_id=_evidence_by_id,
        assumptions=_adv_assumptions,
        actuals=_adv_actuals,
        revalidation=_revalidation_ctx,
        forecast={
            "missing_evidence": ((forecast.get("adversarial_review") or {}).get("missing_evidence") or []),
            "rows": _adv_forecast_rows,
        },
    )
    compatibility = _financial_input_compatibility(document)
    publication_blockers = _publication_blockers(eligibility, provenance, claims_bounds)
    allocation_blockers = _allocation_blockers(eligibility)
    corrected = copy.deepcopy(document)
    corrected["claim_bounds"] = claims_bounds
    corrected["eligibility"] = eligibility
    corrected["translation_treatment"] = translation_treatment
    return {
        "claims_bounds": claims_bounds,
        "adversarial_validation": eligibility.get("adversarial_validation"),
        "eligibility": eligibility,
        "provenance": {
            "fx_ads_low_confidence": provenance["fx_ads_low_confidence"],
            "short_window_beta": provenance["short_window_beta"],
            "newer_interim_filed": provenance["newer_interim_filed"],
            "bridge_conditional": bool((profile.get("claims") or {}).get("bridge_conditional")),
            "ads_ratio_confidence": ads.get("confidence"),
            "fx_translation_status": fx_status,
            "stale_metric_count": len(stale_metrics),
            "stale_metrics_used": sorted(stale_metrics) if isinstance(stale_metrics, dict) else [],
            "translation_treatment": translation_treatment.get("treatment"),
            "translation_blocking": translation_treatment.get("blocking"),
            "translation_reason": translation_treatment.get("reason"),
        },
        "compatibility": compatibility,
        "publication_blockers": publication_blockers,
        "allocation_blockers": allocation_blockers,
        "corrected_document": corrected,
    }


def _extract_revalidation_context(document: dict, forecast: dict, financial_package: dict) -> dict | None:
    """Return {corrections:[...]} from wherever a frozen document recorded reconciled corrections."""
    candidates = [
        forecast.get("revalidation"),
        document.get("revalidation"),
        (document.get("financial_evidence_recovery") or {}),
        (financial_package.get("financial_evidence_recovery") or {}),
        forecast.get("financial_evidence_recovery"),
        document.get("financial_evidence_recovery"),
    ]
    for candidate in candidates:
        if isinstance(candidate, dict) and isinstance(candidate.get("corrections"), list) and candidate["corrections"]:
            return {"corrections": [row for row in candidate["corrections"] if isinstance(row, dict)]}
        if isinstance(candidate, list) and candidate:
            rows = [row for row in candidate if isinstance(row, dict)]
            if rows:
                return {"corrections": rows}
    return None


def _financial_input_compatibility(document: dict) -> dict:
    fp = document.get("financial_package") or {}
    inputs = fp.get("company_inputs") or {}
    actuals = inputs.get("actuals") or {}
    required = ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares")
    missing_required = [key for key in required if actuals.get(key) is None]
    fx_status = (fp.get("fx_translation") or {}).get("status")
    checks = [
        {"check": "identity_present", "status": "pass" if document.get("identity") else "fail", "detail": "identity block present" if document.get("identity") else "identity block missing"},
        {"check": "market_present", "status": "pass" if document.get("market") else "fail", "detail": "market block present" if document.get("market") else "market block missing"},
        {"check": "financial_package_present", "status": "pass" if fp else "fail", "detail": "financial_package present" if fp else "financial_package missing"},
        {
            "check": "required_actuals_present",
            "status": "pass" if not missing_required else "fail",
            "detail": "all required bridge actuals present" if not missing_required else f"missing required actuals: {', '.join(missing_required)}",
        },
        {
            "check": "currency_scale_present",
            "status": "pass" if fp.get("reporting_currency") and (document.get("profile") or {}).get("valuation_currency") else "warning",
            "detail": f"reporting={fp.get('reporting_currency')} valuation={(document.get('profile') or {}).get('valuation_currency')}",
        },
        {"check": "fx_translation", "status": "pass" if (fp.get("fx_translation") or {}).get("status") == "verified" else "warning", "detail": f"fx_translation.status={fx_status}"},
        {"check": "annual_history", "status": "pass" if inputs.get("history") else "warning", "detail": f"{len(inputs.get('history') or [])} historical periods"},
        {
            "check": "valuation_methods",
            "status": "pass" if (document.get("valuation") or {}).get("methods") else "warning",
            "detail": f"{len((document.get('valuation') or {}).get('methods') or [])} valuation methods",
        },
    ]
    failures = [row["check"] for row in checks if row["status"] == "fail"]
    return {"compatible": not failures, "checks": checks, "missing_required_actuals": missing_required}


def _publication_blockers(eligibility: dict, provenance: dict, claims_bounds: dict) -> list[str]:
    blockers: list[str] = []
    for blocker in eligibility.get("analytical_blockers") or []:
        if blocker not in blockers:
            blockers.append(str(blocker))
    if not eligibility.get("point_estimate_publishable"):
        if eligibility.get("conditional_valuation"):
            if provenance.get("fx_ads_low_confidence"):
                blockers.append("low_confidence_fx_ads_translation")
            validation = eligibility.get("claim_bounds_validation") or {}
            if validation.get("blockers"):
                blockers.extend(f"claim_bounds:{item}" for item in validation["blockers"])
            if claims_bounds.get("claim_bounds_material"):
                blockers.append("material_claim_bound")
            if not any(item.startswith("claim_bounds:") or item in {"material_claim_bound", "low_confidence_fx_ads_translation"} for item in blockers):
                blockers.append("conditional_valuation")
        if not eligibility.get("research_available"):
            blockers.append("research_insufficient")
        if not eligibility.get("financial_statements_reconciled"):
            blockers.append("financial_statements_not_reconciled")
        if not eligibility.get("forecast_economically_supported"):
            blockers.append("forecast_economically_unsupported")
        if not eligibility.get("valuation_available"):
            blockers.append("valuation_unavailable")
        if not eligibility.get("valuation_financially_defensible"):
            blockers.append("valuation_not_financially_defensible")
    return sorted(dict.fromkeys(blockers))


def _allocation_blockers(eligibility: dict) -> list[str]:
    if eligibility.get("eligible_for_valuation_driven_allocation"):
        return []
    blockers: list[str] = []
    if not eligibility.get("point_estimate_publishable"):
        blockers.append("valuation_not_publishable")
    if eligibility.get("manual_review_required"):
        blockers.append("manual_review_required")
    flags = list(eligibility.get("flags") or [])
    for flag in flags:
        if (
            flag.startswith("adversarial_high_challenges")
            or flag.startswith("adversarial_credible_unresolved")
            or flag
            in {
                "redflag_coverage_insufficient",
                "inadequate_peer_sample",
                "high_model_uncertainty",
                "low_financial_data_quality",
                "short_window_beta",
                "cost_of_capital_valuation_reliability_refused",
                "primary_outside_stability_range",
                "material_ai_instability",
                "unresolved_forecast_disagreement",
                "forecast_manual_review_required",
                "economic_validation_revisions",
                "material_bounded_claim_uncertainty",
                "bounded_optional_claim_uncertainty",
            }
        ):
            blockers.append(flag)
    if eligibility.get("conditional_valuation"):
        blockers.append("conditional_valuation")
    return sorted(dict.fromkeys(blockers))
